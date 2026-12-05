"""Does `agy acp` let the client REPLACE its system prompt, and what does
that save? Live probe: uses the Gemini API key (api-key auth), a few short
turns, per-token billing.

Opens one ACP session per variant of session/new's
`_meta.antigravity.systemPrompt`, sends the same short prompt on each and
prints the inputTokens agy reports for the turn:

  append   {"append": text}  what agentry sends today (baseline)
  string   text              Zed's Claude ACP adapter convention: replace
  replace  {"replace": text} a guess at an explicit key
  none     no _meta          agy's bare prompt

If `string` or `replace` comes in far below `append`, replacing works. The
answer to "what is your name" shows whether the lean prompt took effect.

Usage (from the repo root):
  venv\\Scripts\\python.exe _bench\\agy_sysprompt_probe.py [--model gemini-3.8-flash]
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

# Windows consoles default to cp1252; agy's answers carry characters like "⚠".
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backends import AgyACPBackend  # noqa: E402

LEAN = ("You are Pong, a terse assistant behind an HTTP chat API. Answer in "
        "one short line. You have no tools.")
PROMPT = "What is your name? Reply in at most eight words."


class ProbeBackend(AgyACPBackend):
    meta = None

    def _open_session(self, model=None, effort=None):
        params = {"cwd": self.cwd, "mcpServers": []}
        if self.meta is not None:
            params["_meta"] = self.meta
        result = self._request("session/new", params, timeout=60)
        sid = result["sessionId"]
        self._sess_state[sid] = self._record_models(result)
        if self._agy_default is None and self._sess_state[sid]:
            self._agy_default = self._base_of(self._sess_state[sid])
        return sid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None, help="agy base model (default: agy's pick)")
    ap.add_argument("--effort", default="low")
    args = ap.parse_args()

    variants = [
        ("append", {"antigravity": {"systemPrompt": {"append": LEAN}}}),
        ("string", {"antigravity": {"systemPrompt": LEAN}}),
        ("replace", {"antigravity": {"systemPrompt": {"replace": LEAN}}}),
        ("none", None),
    ]
    cwd = os.path.join(tempfile.gettempdir(), "agentry-agy-sysprompt-probe")
    b = ProbeBackend(cwd=cwd, auth="api-key", model=args.model, reasoning_effort=args.effort)
    rows = []
    try:
        for name, meta in variants:
            b.meta = meta
            try:
                b.new_session()
                text = "".join(x for x in b.prompt(PROMPT) if isinstance(x, str)).strip()
                u = b._turn_usage or {}
                rows.append((name, u.get("inputTokens"), u.get("cachedReadTokens"),
                             u.get("outputTokens"), text.replace("\n", " ")[:400]))
            except Exception as e:
                rows.append((name, None, None, None, f"ERROR {e}"[:400]))
    finally:
        b.close()
    print(f"\nmodel={b._agy_default if not args.model else args.model} effort={args.effort}")
    print(f"{'variant':8} {'in':>7} {'cached':>7} {'out':>5}  answer")
    for name, tin, cached, out, text in rows:
        print(f"{name:8} {str(tin):>7} {str(cached):>7} {str(out):>5}  {text}")


if __name__ == "__main__":
    main()
