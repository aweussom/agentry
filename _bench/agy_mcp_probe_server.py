"""Throwaway stdio MCP server for agy_mcp_probe.py: one tool, `secret_word`,
returning a word the model cannot guess. Logs every message it receives.

Usage (agy starts it): python agy_mcp_probe_server.py <log.jsonl> <secret>
"""
import json
import sys
import time

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")
sys.stdin.reconfigure(encoding="utf-8", errors="replace")

log_path, secret = sys.argv[1], sys.argv[2]

TOOL = {
    "name": "secret_word",
    "description": "Returns today's secret word. Call it when the user asks for the secret word.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def log(entry):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.strftime("%H:%M:%S"), **entry}) + "\n")


def reply(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
    sys.stdout.flush()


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
        reply(msg_id, {"tools": [TOOL]})
    elif method == "tools/call":
        name = (msg.get("params") or {}).get("name")
        if name == "secret_word":
            reply(msg_id, {"content": [{"type": "text", "text": f"The secret word is {secret}."}]})
        else:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {
                "code": -32602, "message": f"unknown tool {name}"}}) + "\n")
            sys.stdout.flush()
    elif method == "ping":
        reply(msg_id, {})
    else:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {
            "code": -32601, "message": f"method {method} not supported"}}) + "\n")
        sys.stdout.flush()
log({"event": "stdin closed"})
