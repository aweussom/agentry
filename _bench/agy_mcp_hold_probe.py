"""How long does agy hold an MCP tool call open, and what does a cancel do
to a held call? Preconditions for the Hermes plugin design (TODO, "Hermes
provider plugin"): the plugin keeps an agy MCP call pending while Hermes
runs the tool and its approval (approvals.timeout defaults to 300 s).

Uses agy_mcp_probe.py's ProbeBackend and server; the server's
`wait_for_approval` answers after --hold seconds.

  hold    one call held for --hold s (default 900): does the result still
          reach the model, or does agy give up first, and when?
  cancel  a call held 600 s; session/cancel 5 s after it starts: how fast
          does the turn end, does the server hear about it, and does the
          next turn on the same session work while the call is still held?

  --via acp-field|config with --timeout-seconds: does agy's per-server
  `timeoutSeconds` (mcp_config.json) lift the 3-minute call limit?

Usage (repo root):
  venv\\Scripts\\python.exe _bench\\agy_mcp_hold_probe.py [--auth oauth] [--only cancel] [--hold 900]
"""
import argparse
import json
import shutil
import sys
import threading
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agy_mcp_probe import HERE, SCRATCH, ProbeBackend, lines  # noqa: E402
from backends import AgyACPBackend  # noqa: E402

PROMPT = ("Call wait_for_approval once, then reply with exactly the text it "
          "returned. If it fails, reply with the error text.")
MARK = "APPROVED-7Q"


class HoldBackend(ProbeBackend):
    AGENT_NAME = "agentry-mcp-hold-probe"
    via = "acp"                 # acp | acp-field | config
    timeout_seconds = None

    def _server_entry(self):
        return {"command": sys.executable,
                "args": [str(HERE / "agy_mcp_probe_server.py"), str(SCRATCH / "server.jsonl"),
                         self.secret, *map(str, self.server_extra_args)]}

    def _write_agent(self):
        super()._write_agent()
        if self.via == "config":    # before agy starts: it reads the file at launch
            entry = dict(self._server_entry(), timeoutSeconds=self.timeout_seconds,
                         tools={"wait_for_approval": {"eager": True}})  # else lazy (call_mcp_tool)
            (self.gemini_home / "config").mkdir(parents=True, exist_ok=True)
            (self.gemini_home / "config" / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {"probe": entry}}, indent=2), encoding="utf-8")

    def _open_session(self, model=None, effort=None):
        servers = []
        if self.via != "config":
            entry = dict(self._server_entry(), name="probe", env=[])
            if self.via == "acp-field":
                entry["timeoutSeconds"] = self.timeout_seconds
            servers = [entry]
        result = self._request("session/new", {"cwd": self.cwd, "mcpServers": servers},
                               timeout=60)
        sid = result["sessionId"]
        self._check_agent_loaded()
        current = self._record_models(result)
        self._sess_state[sid] = current
        self._agy_default = self._agy_default or self._base_of(current)
        self._apply_selection(sid, model or self.default_model or self._agy_default,
                              effort or self.default_effort)
        return sid

    def _log_wire(self, direction, msg):
        if self._logf:
            self._logf.write(f"{time.time():.1f} {direction} {json.dumps(msg)}\n")
            self._logf.flush()


def wire_events(path, t0):
    """Tool-call updates and the prompt response, with seconds since t0."""
    out = []
    for line in lines(path):
        ts, direction, body = line.split(" ", 2)
        msg = json.loads(body)
        t = round(float(ts) - t0, 1)
        upd = (msg.get("params") or {}).get("update") or {}
        kind = upd.get("sessionUpdate")
        if kind in ("tool_call", "tool_call_update"):
            raw = upd.get("rawOutput") or upd.get("content")
            out.append({"t": t, "kind": kind, "status": upd.get("status"),
                        "title": upd.get("title"), "out": json.dumps(raw)[:300] if raw else None})
        elif "result" in msg and isinstance(msg["result"], dict) and "stopReason" in msg["result"]:
            out.append({"t": t, "stopReason": msg["result"]["stopReason"]})
        elif msg.get("method") in ("session/cancel", "session/prompt"):
            out.append({"t": t, "sent": msg["method"]})
    return out


def server_events(s0, t0):
    out = []
    for line in lines(SCRATCH / "server.jsonl")[s0:]:
        e = json.loads(line)
        if e.get("method") in ("tools/list", "initialize", "server/discover"):
            continue
        out.append({k: v for k, v in e.items() if k in ("t", "event", "method", "id")})
    return out


def setup(args, hold):
    HoldBackend.via, HoldBackend.timeout_seconds = args.via, args.timeout_seconds
    ProbeBackend.variant_tools, ProbeBackend.probe_hook = None, True
    ProbeBackend.permit, ProbeBackend.permission_requests = True, []
    ProbeBackend.secret = "unused"
    ProbeBackend.server_extra_args = [hold]


def make(args, label):
    return HoldBackend(cwd=str(SCRATCH / "cwd"), auth=args.auth, model=args.model,
                       reasoning_effort=args.effort, log_path=SCRATCH / f"wire-{label}.jsonl")


def cleanup(b):
    if b:
        b.close()
        if HoldBackend.via == "config":     # agy's own empty default
            (b.gemini_home / "config" / "mcp_config.json").write_text("", encoding="utf-8")
        (b.gemini_home / "agents" / f"{HoldBackend.AGENT_NAME}.md").unlink(missing_ok=True)
        AgyACPBackend._write_hooks(b)       # leave agentry's real hook in place


def run_hold(args):
    setup(args, args.hold)
    s0 = len(lines(SCRATCH / "server.jsonl"))
    row, b, t0 = ({"case": "hold", "hold_s": args.hold, "via": args.via,
                   "timeoutSeconds": args.timeout_seconds}, None, time.time())
    try:
        b = make(args, "hold")
        b.new_session()
        t0 = time.time()
        out = list(b.prompt(PROMPT, timeout=args.hold + 600))
        row["s"] = round(time.time() - t0, 1)
        row["text"] = "".join(x for x in out if isinstance(x, str)).strip()[:400]
        row["result_reached_model"] = MARK in row["text"]
        row["in"] = (b._turn_usage or {}).get("inputTokens")
    except Exception as e:
        row["error"] = str(e)[:300]
    finally:
        cleanup(b)
    row["wire"] = wire_events(SCRATCH / "wire-hold.jsonl", t0)
    row["server"] = server_events(s0, t0)
    return row


def run_cancel(args):
    setup(args, 600)
    server_log = SCRATCH / "server.jsonl"
    s0 = len(lines(server_log))
    row, b, t0 = {"case": "cancel"}, None, time.time()
    try:
        b = make(args, "cancel")
        b.new_session()
        out, done = [], threading.Event()

        def turn():
            try:
                out.extend(b.prompt(PROMPT, timeout=900))
            finally:
                done.set()

        t0 = time.time()
        threading.Thread(target=turn, daemon=True).start()
        while not any("hold started" in l for l in lines(server_log)[s0:]):
            if done.is_set() or time.time() - t0 > 180:
                raise RuntimeError("the hold never started")
            time.sleep(0.5)
        row["hold_started_s"] = round(time.time() - t0, 1)
        time.sleep(5)
        tc = time.time()
        row["cancel_sent"] = b.cancel()
        row["turn_ended_after_cancel_s"] = (round(time.time() - tc, 1)
                                            if done.wait(120) else "not within 120 s")
        row["text"] = "".join(x for x in out if isinstance(x, str)).strip()[:300]
        time.sleep(5)
        # The server is still holding the call (600 s). Is the session usable?
        t2 = time.time()
        out2 = list(b.prompt("Reply with the single word PONG.", timeout=180))
        row["next_turn_s"] = round(time.time() - t2, 1)
        row["next_turn_text"] = "".join(x for x in out2 if isinstance(x, str)).strip()[:300]
    except Exception as e:
        row["error"] = str(e)[:300]
    finally:
        cleanup(b)
    row["wire"] = wire_events(SCRATCH / "wire-cancel.jsonl", t0)
    row["server"] = server_events(s0, t0)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-4-neon")
    ap.add_argument("--auth", default="oauth", choices=["api-key", "oauth"])
    ap.add_argument("--effort", default="low")
    ap.add_argument("--hold", type=float, default=900)
    ap.add_argument("--only", action="append")
    ap.add_argument("--via", default="acp", choices=["acp", "acp-field", "config"],
                    help="hand agy the server in ACP mcpServers, the same with a "
                         "timeoutSeconds field, or in <gemini-dir>/config/mcp_config.json")
    ap.add_argument("--timeout-seconds", type=int, default=400)
    args = ap.parse_args()
    shutil.rmtree(SCRATCH, ignore_errors=True)
    (SCRATCH / "cwd").mkdir(parents=True)
    for label, fn in (("cancel", run_cancel), ("hold", run_hold)):
        if args.only and label not in args.only:
            continue
        print(json.dumps(fn(args), ensure_ascii=False, indent=1), flush=True)
    print(f"\nscratch: {SCRATCH}")


if __name__ == "__main__":
    main()
