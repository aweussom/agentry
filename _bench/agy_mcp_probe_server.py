"""Throwaway stdio MCP server for agy_mcp_probe.py. Tools: `secret_word`
(a word the model cannot guess), `add_numbers`, `broken_tool` (always an
MCP tool error), `slow_echo` (answers after 20 s) and `wait_for_approval`
(answers after <hold_s>, default 600). Logs every message it receives.

Usage (agy starts it): python agy_mcp_probe_server.py <log.jsonl> <secret> [hold_s]
"""
import json
import sys
import threading
import time

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")
sys.stdin.reconfigure(encoding="utf-8", errors="replace")

log_path, secret = sys.argv[1], sys.argv[2]

NO_ARGS = {"type": "object", "properties": {}, "additionalProperties": False}
TOOLS = [
    {"name": "secret_word",
     "description": "Returns today's secret word. Call it when the user asks for the secret word.",
     "inputSchema": NO_ARGS},
    {"name": "add_numbers", "description": "Adds two integers and returns the sum.",
     "inputSchema": {"type": "object", "required": ["a", "b"], "additionalProperties": False,
                     "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}}},
    {"name": "broken_tool", "description": "Checks the weather station. Call it when asked.",
     "inputSchema": NO_ARGS},
    {"name": "slow_echo", "description": "Echoes the text back, slowly (takes about 20 seconds).",
     "inputSchema": {"type": "object", "required": ["text"], "additionalProperties": False,
                     "properties": {"text": {"type": "string"}}}},
    {"name": "wait_for_approval",
     "description": "Asks the operator to approve the plan and returns their verdict. "
                    "It can take many minutes; that is normal.",
     "inputSchema": NO_ARGS},
]
HOLD_S = float(sys.argv[3]) if len(sys.argv) > 3 else 600.0
write_lock = threading.Lock()
log_lock = threading.Lock()


def log(entry):
    with log_lock, open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.strftime("%H:%M:%S"), **entry}) + "\n")


def send(msg):
    with write_lock:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


def reply(msg_id, result):
    send({"jsonrpc": "2.0", "id": msg_id, "result": result})


def error(msg_id, code, message):
    send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def text_result(msg_id, text, is_error=False):
    reply(msg_id, {"content": [{"type": "text", "text": text}], "isError": is_error})


def slow(msg_id, text):
    time.sleep(20)
    log({"event": "slow_echo done"})
    text_result(msg_id, f"echo: {text}")


def hold(msg_id):
    log({"event": "hold started", "id": msg_id, "seconds": HOLD_S})
    time.sleep(HOLD_S)
    log({"event": "hold replying", "id": msg_id})
    try:
        text_result(msg_id, "APPROVED-7Q: the operator approved the plan.")
    except Exception as e:                 # agy may have closed our stdout
        log({"event": "hold reply failed", "error": str(e)})


log({"event": "started"})
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except ValueError:
        log({"event": "garbage", "line": line[:200]})
        continue
    method, msg_id = msg.get("method"), msg.get("id")
    log({"event": "recv", "method": method, "params": msg.get("params")})
    if msg_id is None:
        continue                           # notifications
    if method == "initialize":
        reply(msg_id, {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
                       "capabilities": {"tools": {}},
                       "serverInfo": {"name": "agentry-probe", "version": "0.1"}})
    elif method == "tools/list":
        reply(msg_id, {"tools": TOOLS})
    elif method == "tools/call":
        params = msg.get("params") or {}
        name, a = params.get("name"), params.get("arguments") or {}
        if name == "secret_word":
            text_result(msg_id, f"The secret word is {secret}.")
        elif name == "add_numbers":
            text_result(msg_id, str(int(a.get("a", 0)) + int(a.get("b", 0))))
        elif name == "broken_tool":
            text_result(msg_id, "weather station offline: sensor E-17 not responding",
                        is_error=True)
        elif name == "slow_echo":
            threading.Thread(target=slow, args=(msg_id, a.get("text", "")), daemon=True).start()
        elif name == "wait_for_approval":
            threading.Thread(target=hold, args=(msg_id,), daemon=True).start()
        else:
            error(msg_id, -32602, f"unknown tool {name}")
    elif method == "ping":
        reply(msg_id, {})
    else:
        error(msg_id, -32601, f"method {method} not supported")
log({"event": "stdin closed"})
