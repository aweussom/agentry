"""Throwaway stdio MCP server for agy_mcp_dynamic_probe.py: its tool list
comes from a state file (a JSON list of tool names), re-read on every
tools/list. When the file changes it sends notifications/tools/list_changed.
Tool `tool_<x>` returns "<X>-OK-<secret>". Logs every message.

Usage (agy starts it): python agy_mcp_dynamic_server.py <log.jsonl> <state.json> <secret>
"""
import json
import sys
import threading
import time

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")
sys.stdin.reconfigure(encoding="utf-8", errors="replace")

log_path, state_path, secret = sys.argv[1], sys.argv[2], sys.argv[3]
write_lock = threading.Lock()
log_lock = threading.Lock()
initialized = threading.Event()


def log(entry):
    with log_lock, open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.strftime("%H:%M:%S"), **entry}) + "\n")


def send(msg):
    with write_lock:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


def read_state():
    try:
        with open(state_path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def tool_def(name):
    word = name.removeprefix("tool_")
    return {"name": name,
            "description": f"Returns the {word} confirmation code. Call it when asked to.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}


def watch():
    last = json.dumps(read_state())
    while True:
        time.sleep(0.5)
        cur = json.dumps(read_state())
        if cur != last and initialized.is_set():
            last = cur
            log({"event": "sending list_changed", "tools": json.loads(cur)})
            send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})


log({"event": "started", "tools": read_state()})
threading.Thread(target=watch, daemon=True).start()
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
    entry = {"event": "recv", "method": method}
    if method == "tools/call":
        entry["name"] = (msg.get("params") or {}).get("name")
    log(entry)
    if method == "notifications/initialized":
        initialized.set()
    if msg_id is None:
        continue
    if method == "initialize":
        reply = {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
                 "capabilities": {"tools": {"listChanged": True}},
                 "serverInfo": {"name": "agentry-dynamic-probe", "version": "0.1"}}
        send({"jsonrpc": "2.0", "id": msg_id, "result": reply})
    elif method == "tools/list":
        names = read_state()
        log({"event": "listed", "tools": names})
        send({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": [tool_def(n) for n in names]}})
    elif method == "tools/call":
        name = (msg.get("params") or {}).get("name") or ""
        if name in read_state():
            text = f"{name.removeprefix('tool_').upper()}-OK-{secret}"
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        else:
            result = {"content": [{"type": "text", "text": f"no tool {name}"}], "isError": True}
        send({"jsonrpc": "2.0", "id": msg_id, "result": result})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": msg_id, "result": {}})
    else:
        send({"jsonrpc": "2.0", "id": msg_id,
              "error": {"code": -32601, "message": f"method {method} not supported"}})
log({"event": "stdin closed"})
