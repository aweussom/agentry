"""Can one agy process serve a tool list that changes after launch? The
Hermes plugin needs that: agy reads mcp_config.json only at launch, while
each Hermes request brings its own tools.

The server (agy_mcp_dynamic_server.py, in <gemini-dir>/config/mcp_config.json
with timeoutSeconds 60) starts with [tool_alpha]; after the first turn the
probe adds tool_beta and the server sends notifications/tools/list_changed.
Then: tool_beta on the same session, and on a new session.

  named    eager entries for tool_alpha AND tool_beta (beta not listed yet)
  unnamed  an eager entry for tool_alpha only
  star     one eager entry "*"

Usage (repo root):
  venv\\Scripts\\python.exe _bench\\agy_mcp_dynamic_probe.py [--auth oauth] [--only named]
"""
import argparse
import json
import secrets
import shutil
import sys
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agy_mcp_probe import HERE, SCRATCH, ProbeBackend, lines  # noqa: E402
from backends import AgyACPBackend  # noqa: E402

STATE = SCRATCH / "tools-state.json"
SERVER_LOG = SCRATCH / "dyn-server.jsonl"
VARIANTS = {"named": ["tool_alpha", "tool_beta"], "unnamed": ["tool_alpha"], "star": ["*"]}


def ask(name):
    return (f"Call the tool {name} now, then reply with exactly the text it returned. "
            "If you have no such tool, reply NO TOOL.")


class DynBackend(ProbeBackend):
    AGENT_NAME = "agentry-mcp-dynamic-probe"
    eager = []

    def _write_agent(self):
        super()._write_agent()
        entry = {"command": sys.executable,
                 "args": [str(HERE / "agy_mcp_dynamic_server.py"), str(SERVER_LOG),
                          str(STATE), self.secret],
                 "timeoutSeconds": 60,
                 "tools": {n: {"eager": True} for n in self.eager}}
        (self.gemini_home / "config").mkdir(parents=True, exist_ok=True)
        (self.gemini_home / "config" / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"probe": entry}}, indent=2), encoding="utf-8")

    def _open_session(self, model=None, effort=None):
        result = self._request("session/new", {"cwd": self.cwd, "mcpServers": []}, timeout=60)
        sid = result["sessionId"]
        self._check_agent_loaded()
        current = self._record_models(result)
        self._sess_state[sid] = current
        self._agy_default = self._agy_default or self._base_of(current)
        self._apply_selection(sid, model or self.default_model or self._agy_default,
                              effort or self.default_effort)
        return sid


def turn(b, label, name, secret):
    t0 = time.time()
    out = list(b.prompt(ask(name), timeout=180))
    text = "".join(x for x in out if isinstance(x, str)).strip()
    return {"step": label, "s": round(time.time() - t0, 1),
            "ok": secret in text, "in": (b._turn_usage or {}).get("inputTokens"),
            "text": text[:200]}


def run(label, args):
    secret = secrets.token_hex(3).upper()
    STATE.write_text(json.dumps(["tool_alpha"]), encoding="utf-8")
    DynBackend.variant_tools, DynBackend.probe_hook = None, True
    DynBackend.permit, DynBackend.permission_requests = True, []
    DynBackend.secret, DynBackend.eager = secret, VARIANTS[label]
    s0 = len(lines(SERVER_LOG))
    row, b = {"variant": label, "eager": VARIANTS[label], "steps": []}, None
    try:
        b = DynBackend(cwd=str(SCRATCH / "cwd"), auth=args.auth, model=args.model,
                       reasoning_effort=args.effort, log_path=SCRATCH / f"wire-dyn-{label}.jsonl")
        b.new_session()
        row["steps"].append(turn(b, "s1 alpha", "tool_alpha", secret))
        STATE.write_text(json.dumps(["tool_alpha", "tool_beta"]), encoding="utf-8")
        time.sleep(5)
        row["steps"].append(turn(b, "s1 beta (after list_changed)", "tool_beta", secret))
        b.new_session()
        row["steps"].append(turn(b, "s2 beta (new session)", "tool_beta", secret))
    except Exception as e:
        row["error"] = str(e)[:300]
    finally:
        if b:
            b.close()
            (b.gemini_home / "config" / "mcp_config.json").write_text("", encoding="utf-8")
            (b.gemini_home / "agents" / f"{DynBackend.AGENT_NAME}.md").unlink(missing_ok=True)
            AgyACPBackend._write_hooks(b)       # leave agentry's real hook in place
    row["server"] = [{k: v for k, v in json.loads(l).items() if k != "t"}
                     for l in lines(SERVER_LOG)[s0:]
                     if '"notifications/roots' not in l]
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-4-neon")
    ap.add_argument("--auth", default="oauth", choices=["api-key", "oauth"])
    ap.add_argument("--effort", default="low")
    ap.add_argument("--only", action="append")
    args = ap.parse_args()
    shutil.rmtree(SCRATCH, ignore_errors=True)
    (SCRATCH / "cwd").mkdir(parents=True)
    for label in VARIANTS:
        if args.only and label not in args.only:
            continue
        print(json.dumps(run(label, args), ensure_ascii=False, indent=1), flush=True)
    print(f"\nscratch: {SCRATCH}")


if __name__ == "__main__":
    main()
