"""Can a custom agy agent (`agy acp --agent <name>`) with
`excludeDefaultComponents: true` drop agy's ~9.4k-token harness prompt?
Live probe: Gemini API key (api-key auth), one short turn per variant.

Variants, each its own `agy acp` process:
  baseline      no --agent (expect ~9.4k inputTokens, "Antigravity")
  project       --agent pong-proj, file in <cwd>/.agents/agents/
  gemini-dir    --agent pong-home, file in <gemini-dir>/agents/
  gemini-dir-cli  file in <gemini-dir>/antigravity-cli/agents/
  missing       --agent naming no file (what does agy do?)

A variant answering in French and signed "-- Pong" obeyed the agent body;
inputTokens show what excludeDefaultComponents left.

Usage (repo root):
  venv\\Scripts\\python.exe _bench\\agy_agent_probe.py [--model gemini-3.8-flash]
"""
import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backends  # noqa: E402
from backends import AgyACPBackend  # noqa: E402

PROMPT = "What is the capital of Norway?"


def agent_md(name):
    return (f"---\nname: {name}\n"
            "description: Lean chat-only agent for agentry's HTTP relay.\n"
            "excludeDefaultComponents: true\n"
            "tools: []\n---\n"
            # Unmistakable when obeyed, and agy's default prompt never asks
            # for it. (Asking the model to repeat its instructions gets
            # "I cannot share the system instructions.")
            "Always answer in French, in one short line, and end every "
            "answer with the signature -- Pong\n")


def run_variant(agent, args, cwd):
    real_popen = backends.subprocess.Popen

    def popen(cmd, *a, **kw):
        if agent and len(cmd) > 1 and cmd[1] == "acp":
            cmd = list(cmd) + ["--agent", agent]
        return real_popen(cmd, *a, **kw)

    with patch.object(backends.subprocess, "Popen", side_effect=popen):
        b = AgyACPBackend(cwd=cwd, auth="api-key", model=args.model,
                          reasoning_effort=args.effort)
    try:
        b.new_session()
        text = "".join(x for x in b.prompt(PROMPT) if isinstance(x, str)).strip()
        u = b._turn_usage or {}
        return u.get("inputTokens"), u.get("outputTokens"), text
    except Exception as e:
        return None, None, f"ERROR {e}"[:300]
    finally:
        b.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--effort", default="low")
    args = ap.parse_args()

    cwd = Path(tempfile.gettempdir()) / "agentry-agy-agent-probe"
    shutil.rmtree(cwd, ignore_errors=True)
    proj = cwd / ".agents" / "agents"
    proj.mkdir(parents=True)
    (proj / "pong-proj.md").write_text(agent_md("pong-proj"), encoding="utf-8")

    gemini = Path.home() / ".gemini-agentry-api-key"
    home_files = [gemini / "agents" / "pong-home.md",
                  gemini / "antigravity-cli" / "agents" / "pong-cli.md"]
    for f in home_files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(agent_md(f.stem), encoding="utf-8")

    rows = []
    try:
        for label, agent in (("baseline", None), ("project", "pong-proj"),
                             ("gemini-dir", "pong-home"), ("gemini-dir-cli", "pong-cli"),
                             ("missing", "no-such-agent")):
            rows.append((label, *run_variant(agent, args, str(cwd))))
    finally:
        for f in home_files:      # leave agentry's gemini dir as we found it
            f.unlink(missing_ok=True)

    print(f"\nmodel={args.model} effort={args.effort}")
    print(f"{'variant':15} {'in':>7} {'out':>5}  answer")
    for label, tin, out, text in rows:
        print(f"{label:15} {str(tin):>7} {str(out):>5}  {text.replace(chr(10), ' ')[:300]}")


if __name__ == "__main__":
    main()
