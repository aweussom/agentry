"""Which `tools` must a lean custom agy agent (excludeDefaultComponents) list
for image generation to keep working, and what does each cost in tokens?
Live probe: Gemini API key (api-key auth); each variant generates at most
one image (billed), plus one short turn.

Each variant is its own `agy acp --agent <name>` process with agentry's
real lockdown hook (agy_hook.py) in place. After the turn, this script
watches brain/<session>/ itself for a new image, because AgyACPBackend only
waits when it sees the image-generator subagent dispatched, and a direct
generate_image call would not trigger that wait.

  direct    tools: [generate_image]
  subagent  tools: [invoke_subagent]  (does the built-in image-generator
            survive excludeDefaultComponents?)
  both      tools: [invoke_subagent, generate_image, send_message]
  --edit IMG  the direct agent edits IMG (attached as an image block, the way
            agentry's prompt() attaches references) instead of generating

Usage (repo root):
  venv\\Scripts\\python.exe _bench\\agy_lean_image_probe.py [--model gemini-3.8-flash] [--only direct]
"""
import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backends  # noqa: E402
from backends import AgyACPBackend  # noqa: E402

PROMPT = ("Make an image: a single red apple on a plain white table, studio "
          "light. Then reply with one short sentence.")
EDIT_PROMPT = ("Make the apple in the attached image green; keep everything "
               "else. Then reply with one short sentence.")
WAIT_S = 180

VARIANTS = {
    "direct": (["generate_image"],
               "When the user asks for an image, call generate_image yourself."),
    "subagent": (["invoke_subagent"],
                 "When the user asks for an image, dispatch the image-generator "
                 "subagent with the image prompt."),
    "both": (["invoke_subagent", "generate_image", "send_message"],
             "When the user asks for an image, dispatch the image-generator "
             "subagent with the image prompt."),
}


def agent_md(name, tools, how):
    return (f"---\nname: {name}\n"
            "description: Lean chat agent for agentry's HTTP relay.\n"
            "excludeDefaultComponents: true\n"
            f"tools: {json.dumps(tools)}\n---\n"
            "You are a question-answering assistant behind an HTTP chat API. "
            "Answer directly from your own knowledge. There is no workspace. "
            f"{how}\n")


def tool_titles(wire_log):
    titles = []
    if not wire_log.is_file():
        return titles
    for line in wire_log.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("<< "):
            continue
        try:
            msg = json.loads(line[3:])
        except ValueError:
            continue
        upd = (msg.get("params") or {}).get("update") or {}
        if upd.get("sessionUpdate") == "tool_call":
            raw = upd.get("rawInput") or {}
            titles.append(f"{upd.get('title')!s}"
                          + (f" [{raw.get('TypeName')}]" if raw.get("TypeName") else ""))
    return titles


def run_variant(label, args, cwd, gemini, scratch):
    tools, how = VARIANTS[label]
    agent = f"lean-{label}"
    agents_dir = gemini / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    agent_file = agents_dir / f"{agent}.md"
    agent_file.write_text(agent_md(agent, tools, how), encoding="utf-8")
    deny_log = gemini / "config" / "agentry-hook-denied.jsonl"
    deny_before = deny_log.read_text(encoding="utf-8").splitlines() if deny_log.is_file() else []
    wire = scratch / f"wire-{label}.jsonl"
    real_popen = backends.subprocess.Popen

    def popen(cmd, *a, **kw):
        if len(cmd) > 1 and cmd[1] == "acp":
            cmd = list(cmd) + ["--agent", agent]
        return real_popen(cmd, *a, **kw)

    row = {"variant": label, "tools": tools}
    try:
        with patch.object(backends.subprocess, "Popen", side_effect=popen):
            b = AgyACPBackend(cwd=cwd, auth="api-key", model=args.model,
                              reasoning_effort=args.effort, log_path=wire)
        try:
            b.new_session()
            sid = b.session_id
            before = set(b._brain_images(sid))
            t0 = time.time()
            if args.edit:
                import base64
                mime = "image/png" if args.edit.suffix.lower() == ".png" else "image/jpeg"
                ref = (mime, base64.b64encode(args.edit.read_bytes()).decode("ascii"))
                out = list(b.prompt(EDIT_PROMPT, images=[ref]))
            else:
                out = list(b.prompt(PROMPT))
            row["text"] = "".join(x for x in out if isinstance(x, str)).strip()
            row["backend_images"] = sum(1 for x in out if isinstance(x, tuple) and x[0] == "image")
            u = b._turn_usage or {}
            row["in"], row["out"] = u.get("inputTokens"), u.get("outputTokens")
            new = set()
            while time.time() - t0 < WAIT_S:
                new = set(b._brain_images(sid)) - before
                if new:
                    break
                time.sleep(2)
            row["brain_images"] = len(new)
            row["image_s"] = round(time.time() - t0, 1) if new else None
            row["sizes"] = [Path(p).stat().st_size for p in new]
        finally:
            b.close()
    except Exception as e:
        row["error"] = str(e)[:300]
    finally:
        agent_file.unlink(missing_ok=True)
    row["tool_calls"] = tool_titles(wire)
    deny_after = deny_log.read_text(encoding="utf-8").splitlines() if deny_log.is_file() else []
    row["denied"] = [json.loads(l).get("tool") for l in deny_after[len(deny_before):]]
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--only", choices=sorted(VARIANTS), action="append")
    ap.add_argument("--edit", type=Path, help="reference image: run the edit check")
    args = ap.parse_args()

    scratch = Path(tempfile.gettempdir()) / "agentry-agy-lean-image-probe"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    cwd = scratch / "cwd"
    cwd.mkdir()
    gemini = Path.home() / ".gemini-agentry-api-key"

    for label in (["direct"] if args.edit else args.only or ["direct", "subagent", "both"]):
        row = run_variant(label, args, str(cwd), gemini, scratch)
        print(json.dumps(row, ensure_ascii=False, indent=1), flush=True)
    print(f"\nwire logs: {scratch}")


if __name__ == "__main__":
    main()
