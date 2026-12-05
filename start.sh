#!/usr/bin/env bash
# Launch agentry. Run from a shell where the chosen backend's CLI is already
# authenticated (`copilot login`, `codex login`, `grok login`, or the Claude
# Code CLI's own login; agy: GEMINI_API_KEY or keys.ini, or --agy-auth oauth
# after `agy acp --gemini-dir .gemini-agentry-oauth --login`).
# Mirrors start.ps1 — same flag names, same defaults.
#
# Run a test instance on a different --port than a running prod instance to
# avoid an "address already in use" collision (agentry-vs-agentry).
set -euo pipefail

PORT=8765
BACKEND="copilot"
MODEL=""
REASONING_EFFORT=""
AGY_AUTH=""

usage() {
    cat <<EOF
Usage: ./start.sh [options]
  --port N                HTTP port (default: ${PORT})
  --backend NAME          copilot | codex | claude | grok | agy (default: ${BACKEND})
  --model NAME            Model override (copilot default: gpt-5.6-luna;
                          codex default: whatever codex itself is
                          configured for (last TUI selection);
                          claude default: claude-sonnet-4-6;
                          grok default: grok-4.7;
                          agy default: gemini-4-neon)
  --reasoning-effort X    none|minimal|low|medium|high|xhigh|max|ultra
                          (default: low, grok: high; what applies is
                          per model; not yet forwarded to claude)
  --agy-auth MODE         agy only: api-key (default) | oauth (personal
                          Google login; Google's terms forbid third-party use)
  -h, --help              Show this help

Examples:
  ./start.sh
  ./start.sh --backend codex
  ./start.sh --backend codex --model gpt-5.6-luna --reasoning-effort low
  ./start.sh --backend claude
  ./start.sh --backend grok
  ./start.sh --port 9000
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --port) PORT="$2"; shift 2 ;;
        --backend) BACKEND="$2"; shift 2 ;;
        --model) MODEL="$2"; shift 2 ;;
        --reasoning-effort) REASONING_EFFORT="$2"; shift 2 ;;
        --agy-auth) AGY_AUTH="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; usage >&2; exit 1 ;;
    esac
done

cd "$(dirname "$(readlink -f "$0")")"

# Backend defaults: copilot pins gpt-5.6-luna — cheapest current AI-credit
# tier ($0.20/M input, ~10x below terra), benchmarked 2026-08; codex follows
# its own configured model (last selected in the codex TUI) unless overridden.
if [[ -z "$MODEL" && "$BACKEND" == "copilot" ]]; then MODEL="gpt-5.6-luna"; fi
# agy pins gemini-4-neon: agy's own pick on an API key is gemini-3.1-pro,
# which is not good enough to use, and Google lists it only as a model
# to upgrade from, with Neon as the target. Neon is the mid tier ($3/$15
# per M on the API, 2026-12); Carbon ($4/$20) is the top, Hydrogen
# ($1.50/$7.50) the cheap one.
if [[ -z "$MODEL" && "$BACKEND" == "agy" ]]; then MODEL="gemini-4-neon"; fi
# Effort default is per backend: low everywhere except grok, whose models are
# weak enough that high (the CLI's own default) is the sensible floor.
if [[ -z "$REASONING_EFFORT" ]]; then
    if [[ "$BACKEND" == "grok" ]]; then REASONING_EFFORT="high"; else REASONING_EFFORT="low"; fi
fi

if [[ ! -x venv/bin/python ]]; then
    echo "Creating venv..."
    # github-copilot-sdk needs Python 3.11+; prefer the newest available.
    PY=""
    for v in python3.13 python3.12 python3.11; do
        command -v "$v" >/dev/null 2>&1 && PY="$v" && break
    done
    if [[ -z "$PY" ]]; then
        if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
            PY=python3
        else
            echo "ERROR: Python 3.11+ not found (required by github-copilot-sdk)." >&2
            exit 1
        fi
    fi
    "$PY" -m venv venv
    venv/bin/python -m pip install --quiet --upgrade pip
    venv/bin/python -m pip install --quiet -r requirements.txt
fi

# The copilot backend runs on the SDK's own downloaded runtime — no CLI on
# PATH needed — but it reads the ~/.copilot credential store, so a one-time
# `copilot login` (from any installed Copilot CLI) must have happened.
if [[ "$BACKEND" == "copilot" ]]; then
    if [[ ! -d "$HOME/.copilot" ]]; then
        echo "ERROR: no ~/.copilot found. Log in once first: npm i -g @github/copilot && copilot login" >&2
        exit 1
    fi
else
    case "$BACKEND" in codex) CLI=codex ;; grok) CLI=grok ;; agy) CLI=agy ;; *) CLI=claude ;; esac
    # grok's installer puts the binary in ~/.grok/bin; accept it off PATH too.
    if ! command -v "$CLI" >/dev/null 2>&1 && ! [[ "$BACKEND" == "grok" && -x "$HOME/.grok/bin/grok" ]]; then
        echo "ERROR: '$CLI' not found on PATH (needed for the $BACKEND backend)." >&2
        exit 1
    fi
fi

# Optional: the claude backend shows real 5h/weekly quota if the claude-code-quota
# tool's cache exists. Point the user at it if it's missing — agentry works fine
# without it (falls back to a coarse per-turn signal).
if [[ "$BACKEND" == "claude" && ! -f "$HOME/.claude/quota-data.json" ]]; then
    echo "  (i) claude quota display off: no ~/.claude/quota-data.json found."
    echo "      Optional — install https://github.com/aweussom/claude-code-quota for 5h/weekly %."
    echo "      Caveat: that cache is refreshed by an ACTIVE/interactive claude-code session's"
    echo "      status line, NOT by agentry's headless 'claude -p' — keep a claude session"
    echo "      running elsewhere to keep the numbers fresh."
fi

ARGS=(agentry.py --port "$PORT" --backend "$BACKEND")
[[ -n "$MODEL" ]]            && ARGS+=(--model "$MODEL")
[[ -n "$REASONING_EFFORT" ]] && ARGS+=(--reasoning-effort "$REASONING_EFFORT")
[[ -n "$AGY_AUTH" ]]         && ARGS+=(--agy-auth "$AGY_AUTH")

exec venv/bin/python "${ARGS[@]}"
