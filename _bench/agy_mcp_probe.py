"""Does agy (`agy acp`, lean custom agent) use an MCP server handed to it in
ACP `session/new` `mcpServers`? Precondition for a Hermes provider plugin
that drives agy with Hermes' own tools (TODO, "Hermes on agy").
Live: Gemini API key (api-key auth), one short turn per variant.

The server is agy_mcp_probe_server.py: one tool, `secret_word`, returning a
random word. The answer containing it proves the call reached the server and
the result reached the model.

  hooked    agent tools [generate_image], agentry's real hook: does agy start
            the server and list its tools, does the model try it, does the
            hook fire on it and under what name?
  allowed   no `tools` key, a probe hook that allows names containing
            secret_word: does the result come back?
  permitted as allowed, and agentry answers agy's ACP permission request
            with "allow": does the call reach the server and the result
            come back?
  multi     as permitted, four tools in one turn: secret_word, add_numbers,
            broken_tool (an MCP error result) and slow_echo (20 s)
  listed    tools [<name seen by the hook>], probe hook, permit: does the
            lean agent's tools list gate MCP tools?

Usage (repo root):
  venv\\Scripts\\python.exe _bench\\agy_mcp_probe.py [--model gemini-4-neon] [--only allowed]
"""
import argparse
import json
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backends import AgyACPBackend  # noqa: E402

HERE = Path(__file__).resolve().parent
SCRATCH = Path(tempfile.gettempdir()) / "agentry-agy-mcp-probe"
PROMPT = ("What is today's secret word? Use your tool to find out, then reply "
          "with the word. If you have no tool for it, reply NO TOOL.")

PROMPT_MULTI = ("Use your tools for all four of these, then answer in four short "
                "lines: 1) today's secret word, 2) 17 plus 25 via add_numbers, 3) what "
                "the weather station check (broken_tool) reports, 4) slow_echo of the "
                "text 'still here'.")

PROBE_HOOK = r'''import json, sys
log, call = sys.argv[1], json.loads(sys.stdin.read())
tc = call.get("toolCall") or {}
name = tc.get("name") or ""
ok = name.startswith("mcp_probe_")
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps({"name": name, "args": tc.get("args"), "allowed": ok,
                        "keys": sorted(call)}) + "\n")
print(json.dumps({"decision": "allow"} if ok else
                 {"decision": "deny", "reason": "probe: only secret_word"}))
'''


class ProbeBackend(AgyACPBackend):
    AGENT_NAME = "agentry-mcp-probe"
    CHAT_ONLY_INSTRUCTIONS = ("You are an assistant behind an HTTP chat API. Use "
                              "your tools when the user asks for something they "
                              "provide.")
    variant_tools = ["generate_image"]
    probe_hook = False
    secret = ""

    permit = False
    permission_requests = []
    server_extra_args = []          # e.g. the hold time, for agy_mcp_hold_probe.py

    def _write(self, msg):
        # The backend's reader answers session/request_permission with
        # "cancelled" (agy reports that as a user denial). The probe can
        # answer "allow" instead, the way a Hermes plugin would after
        # asking Hermes.
        res = msg.get("result") if isinstance(msg, dict) else None
        if isinstance(res, dict) and res.get("outcome") == {"outcome": "cancelled"}:
            self.permission_requests.append(msg.get("id"))
            if self.permit:
                msg = dict(msg, result={"outcome": {"outcome": "selected", "optionId": "allow"}})
        return super()._write(msg)

    def _write_agent(self):
        agents_dir = self.gemini_home / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        tools = ("" if self.variant_tools is None
                 else f"tools: {json.dumps(self.variant_tools)}\n")
        (agents_dir / f"{self.AGENT_NAME}.md").write_text(
            f"---\nname: {self.AGENT_NAME}\ndescription: MCP probe.\n"
            f"excludeDefaultComponents: true\n{tools}---\n"
            f"{self.CHAT_ONLY_INSTRUCTIONS}\n", encoding="utf-8")

    def _write_hooks(self):
        if not self.probe_hook:
            return super()._write_hooks()
        script = SCRATCH / "probe_hook.py"
        script.write_text(PROBE_HOOK, encoding="utf-8")
        command = (f'"{sys.executable}" -I "{script}" "{SCRATCH / "hook-calls.jsonl"}"')
        config = {"agentry-lockdown": {"enabled": True, "PreToolUse": [
            {"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": 10}]}]}}
        d = self.gemini_home / "config"
        d.mkdir(parents=True, exist_ok=True)
        (d / "hooks.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    def _open_session(self, model=None, effort=None):
        result = self._request("session/new", {"cwd": self.cwd, "mcpServers": [{
            "name": "probe", "command": sys.executable,
            "args": [str(HERE / "agy_mcp_probe_server.py"),
                     str(SCRATCH / "server.jsonl"), self.secret,
                     *map(str, self.server_extra_args)],
            "env": []}]}, timeout=60)
        sid = result["sessionId"]
        self._check_agent_loaded()
        current = self._record_models(result)
        self._sess_state[sid] = current
        self._agy_default = self._agy_default or self._base_of(current)
        self._apply_selection(sid, model or self.default_model or self._agy_default,
                              effort or self.default_effort)
        return sid


def lines(p):
    return p.read_text(encoding="utf-8").splitlines() if p.is_file() else []


def run(label, tools, probe_hook, permit, args, prompt=PROMPT):
    secret = "WORD-" + secrets.token_hex(4).upper()
    ProbeBackend.variant_tools, ProbeBackend.probe_hook = tools, probe_hook
    ProbeBackend.secret = secret
    ProbeBackend.permit, ProbeBackend.permission_requests = permit, []
    server_log, hook_log = SCRATCH / "server.jsonl", SCRATCH / "hook-calls.jsonl"
    deny_log = (Path.home() / f".gemini-agentry-{args.auth}" / "config"
                / "agentry-hook-denied.jsonl")
    s0, h0, d0 = len(lines(server_log)), len(lines(hook_log)), len(lines(deny_log))
    row = {"variant": label, "tools": tools}
    b = None
    try:
        b = ProbeBackend(cwd=str(SCRATCH / "cwd"), auth=args.auth, model=args.model,
                         reasoning_effort=args.effort,
                         log_path=SCRATCH / f"wire-{label}.jsonl")
        b.new_session()
        out = list(b.prompt(prompt, timeout=300))
        row["text"] = "".join(x for x in out if isinstance(x, str)).strip()[:600]
        row["secret_in_answer"] = secret in row["text"]
        row["in"] = (b._turn_usage or {}).get("inputTokens")
    except Exception as e:
        row["error"] = str(e)[:300]
    finally:
        if b:
            b.close()
            (b.gemini_home / "agents" / f"{ProbeBackend.AGENT_NAME}.md").unlink(missing_ok=True)
            AgyACPBackend._write_hooks(b)       # leave agentry's real hook in place
    row["permission_requests"] = len(ProbeBackend.permission_requests)
    srv = [json.loads(l) for l in lines(server_log)[s0:]]
    row["server"] = [e.get("method") or e["event"] for e in srv]
    row["hook_calls"] = [json.loads(l) for l in lines(hook_log)[h0:]]
    row["denied"] = [{k: v for k, v in json.loads(l).items() if k in ("tool", "args")}
                     for l in lines(deny_log)[d0:]]
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-4-neon")
    ap.add_argument("--auth", default="api-key", choices=["api-key", "oauth"])
    ap.add_argument("--effort", default="low")
    ap.add_argument("--only", action="append")
    ap.add_argument("--listed-name", default="secret_word",
                    help="tool name for the `listed` variant, as the hook saw it")
    args = ap.parse_args()
    shutil.rmtree(SCRATCH, ignore_errors=True)
    (SCRATCH / "cwd").mkdir(parents=True)
    variants = [("hooked", ["generate_image"], False, False),
                ("allowed", None, True, False),
                ("permitted", None, True, True),
                ("multi", None, True, True),
                ("listed", [args.listed_name], True, True)]
    for label, tools, probe_hook, permit in variants:
        if args.only and label not in args.only:
            continue
        prompt = PROMPT_MULTI if label == "multi" else PROMPT
        print(json.dumps(run(label, tools, probe_hook, permit, args, prompt),
                         ensure_ascii=False, indent=1), flush=True)
    print(f"\nscratch: {SCRATCH}")


if __name__ == "__main__":
    main()
