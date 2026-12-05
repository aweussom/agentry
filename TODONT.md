# TODONT

Things that work but aren't worth doing. Each entry explains *why not* so we
don't re-litigate.

## `--instructions <markdown>` flag on agentry

Idea: let agentry pin a system prompt from a markdown file (with `--port`
required when `--instructions` is set, so it's a deliberate choice). One
agentry instance per "enrichment" type, hardcoded instructions per server.

**Verdict:** functional but pointless.

**Why not:**
- No backend caching benefit on Copilot. 2026-05-28 bench (`_bench/`)
  compared a 101 B vs 29 651 B `.github/copilot-instructions.md` across
  5 `session/new` + `session/prompt` cycles each, identical prefix every
  turn. Median TTFB: 7.56s vs 15.12s — long prefix is ~2× slower with no
  amortization across calls. The backend re-processes the prefix every
  turn rather than caching it.
- Adds server complexity (CLI flag, file plumbing, port-required
  validation, swapping `.github/copilot-instructions.md`) for an
  ergonomic win that belongs *client-side*: the client orchestrating
  enrichment already knows which prompt to send and is the right place
  to version it.
- If a use case ever needs server-side instruction pinning (multiple
  consumers sharing one config), the existing
  `.github/copilot-instructions.md` already covers it — just edit that
  file in the cwd agentry runs from.

**Update 2026-05-30 (codex backend):** the *caching* objection above is
Copilot-specific. A bench (`_bench/codex_cache_bench.py`) found codex pays
NO TTFB penalty for a 28 KB instruction prefix (median 6.52s vs 8.69s for a
101 B prefix) — the OpenAI Responses API caches the static prefix
server-side. So "static prefix is dead weight" is false on codex. The entry
still stands, but now on the *second* reason only: instruction pinning
belongs client-side (the client orchestrating enrichment already knows which
prompt to send and is the right place to version it). Latency is no longer a
reason to avoid it on codex.

Re-evaluate if: a use case genuinely needs server-side instruction pinning
shared across multiple consumers AND runs on the codex backend — then the
caching win makes it cheap, and only the client-side-ownership argument
remains.

## Multi-backend support — NARROWED 2026-05-30 (codex landed)

This entry originally deferred *all* additional backends indefinitely. That
was the right call when every candidate was either `-p`-per-turn
(`claude-code`) or parser-fragile (`agy`). It changed when codex shipped
`codex app-server`: a persistent stdio JSON-RPC protocol, a near-direct
structural match for Copilot's ACP. **Codex is now a landed backend** (see
TODO.md "Done"; `archive/CODEX-PLAN.md`). The `Backend` ABC in `backends.py` is the
plugin interface this entry said wasn't worth building — it was, once a
second backend justified it.

**Still deferred (the original reasoning, scoped to the rest):**
- `claude-code` (Anthropic) — `--output-format stream-json` is still
  `-p`-per-turn, NOT a persistent protocol. Wrapping it gives no spawn-cost
  win, which was the whole point of the persistent backend. Skip.
  **Update 2026-09-11:** REVERSED on the isolation point. `claude -p
  --input-format stream-json` is a persistent process, and sending `/clear`
  as a user message resets the conversation on that process: Claude Code
  2.1.268 emits a `conversation_reset` frame (added ~2.1.224), the reset
  took 125 ms at $0.00, and the next turn had no memory of a planted
  codeword (`_bench/claude_clear_probe.py`). That is the "new session on
  the same process" primitive `archive/CLAUDE-PLAN.md` said was missing, so
  per-task isolation no longer requires a ~2.5 s respawn. Still no native
  ACP or app-server; the Zed adapter (`agentclientprotocol/claude-agent-acp`,
  2.5k★) is the Agent SDK, one claude process per ACP session, so it adds
  nothing agentry can't do directly. See TODO for the persistent-claude item.
- `qwen3-code` — DECLINED (2026-07-28), not merely deferred. Qwen's models
  are sold as a plain OpenAI-compatible API (DashScope / qwen.ai) that any
  client can call directly with a subscription — there is no
  subscription-locked model for agentry to liberate, and unlocking
  agent-subscription models behind CLIs is this project's entire reason to
  exist. Wrapping the qwen CLI would add auth surface and a support tail to
  reach a model you can already `curl`. (The earlier note — unknown
  automation surface, no demand — remains true but is now moot.)
- `antigravity` / `agy` — DECLINED (2026-07-28) after three evaluation
  rounds, and NOT for technical reasons. By July 2026 it cleared every
  technical bar: SDK 0.1.8 ships Windows wheels; `agy -p` 1.0.2 grew
  `--output-format stream-json`, `--effort low|medium|high`, per-step
  usage (incl. cached tokens), and headless auto-deny of tool permissions
  (validated live: `run_command` → "User denied permission", clean ERROR
  step, no stall). Declined on economics and risk:
    1. The SDK can't reach the subscription quota at all — API-key/Vertex
       billing only, i.e. the plain Gemini API any client can buy. Fails
       the qwen3-code test.
    2. The sponsored CLI quota was gutted in March 2026: free "Starter
       Quota" is ~20 requests/day inside a weekly refresh window —
       unusable for enrichment. The only liberal paid pool (Flash on a
       5h refresh, Pro $20/mo) buys roughly what Copilot's free tier
       already provides for $0.
    3. Ban risk is asymmetric: Google suspended entire Google accounts —
       including paid Ultra subscribers — for driving subscriptions
       through third-party tools (Feb 2026 ban wave), and a personal
       Gmail account is attached here. GitHub and Anthropic tolerate the
       gray zone; Google demonstrably does not.
  The former watch items (SDK #20 credential reuse, CLI #31 `--acp`) are
  dropped: even if they land, (2) and (3) stand.
  **Revised 2026-11-16: landed as backend #5 (`AgyACPBackend`), API key by
  default.** agy 1.5.9 ships `agy acp`, a real ACP stdio server with image
  input and an `authMethods` list that includes `gemini-api-key`. On a key
  the economics objection is moot (per-token, Google's own recommended path
  for third-party tools) and the ban risk does not apply. The personal login
  is `--agy-auth oauth`, opt-in, with a startup warning: (3) still stands,
  and forum reports from 2026-11 include a suspension of an account that ran
  only the official binary from a parent process. Probed with the key
  [OBSERVED 2026-11-15/16]: tool lockdown works only via a PreToolUse hook
  (no ACP permission request ever arrives; without the hook agy read a
  canary file unasked); the hook fails CLOSED on missing/slow/garbage
  handlers; image output comes from an async subagent and is collected from
  brain/<session>/; the subagent cannot find agy's own upload copy, so
  references are written under brain/<session>/refs/ and named.
  Not taken: `search_web`. Search grounding over snippets, 1 of 3 factual
  checks right (altered a "verbatim" quote, reported a stale version).
- General caution still holds: each backend adds CLI surface, auth
  gotchas, and a support tail. Add a backend only when it clears the bar
  codex did — a clean persistent JSON/streaming protocol AND a distinct
  audience (codex's: the paid-cheap ChatGPT Go/Plus tier vs Copilot's free
  tier).

Re-evaluate a specific candidate if it ships a persistent stdio protocol on
par with ACP / codex app-server.

**Update 2026-10-04:** Grok Build (`grok agent stdio`, real ACP) cleared that
bar and landed as backend #4 (`GrokACPBackend`, `archive/GROK-PLAN.md`).
Distinct audience: SuperGrok / X Premium+ subscribers. The "each backend adds
auth gotchas and a support tail" caution proved right in miniature: its
headless tool flags do not apply to ACP mode, so the lockdown is an agent
profile, and it silently loads Claude Code's skills and hooks.

## Polling `account/getQuota` on a TTL from a long-lived Copilot runtime

Idea (landed 2026-09-01, 888fa7a/92528dd): drive the heartbeat's
`Copilot credits N/5,000 used this month` line by re-calling
`client.rpc.account.get_quota` every 120 s from the console's own runtime.

**Verdict:** does not refresh. The Copilot runtime caches the quota answer
for the **lifetime of its process**; agentry's TTL only re-reads that cache.

**Why not** (measured 2026-09-11):
- The console runtime started 2026-09-08 09:32 and read 190/5,000 then. It
  printed `190/5,000 used · 4,810 left` at 06:55 on 09-11 while its own
  `this run` counter stood at 4,809.53, the local ledger at 4,922.85 for the
  month, copilot-cli's statusline at `Plan: 100% used`, and a *fresh*
  process's `getQuota` at 5,000/5,000. The refresh RPC ran cleanly every
  two minutes the whole time (`logs/copilot_sdk.log`) — it just returned
  the day-old snapshot.
- Same-process re-fetch 40 s apart returned a byte-identical `resetDate`
  (`05:03:07.217Z` both times). `resetDate` is the runtime's *fetch*
  timestamp, so identical stamps = served from cache. The 2026-09-01
  "moves within seconds of a turn" observation came from `_bench/quota_probe.py`,
  which spawns a fresh runtime per run — that is why it looked live.
- Passing `git_hub_token` in the request DOES hit the network (fresh stamp
  5 s later) but needs the Copilot OAuth token, which lives in the OS keyring
  under `tommyl_qfree`; `gh auth token` is the `aweussom` account with no
  Copilot plan and answers 0/0. Digging the runtime's token out of the
  keyring is not a fix worth owning.

What landed instead (2026-09-11): the snapshot is a baseline and the local
ledger supplies everything billed since its fetch stamp; the periodic re-fetch
spawns a throwaway runtime so it observes the account for real. See TODO
("Copilot plan quota went stale") and `_plan_quota_line` in `backends.py`.
Reported upstream as [github/copilot-sdk#2619](https://github.com/github/copilot-sdk/issues/2619) (2026-09-11); repro in
`_bench/quota_cache_probe.py`.

## Honoring `size` / `quality` / `n` on `/v1/images/generations`

Idea: make agentry's Images endpoint a faithful OpenAI Images API — pass
`size`, `quality`, `background`, `n` through to codex's image tool.

**Verdict:** the *tool parameters* are unreachable; the *aspect ratio* is
steerable through the prompt and agentry now does that (see the final
update). Exact pixel dimensions and quality remain out of reach.

**Why not** (2026-09-12, codex-cli 0.154.0, `codex-rs/ext/image-generation/src/tool.rs`):
- The tool's model-facing arguments are exactly `prompt`,
  `referenced_image_paths` (≤5) and `num_last_images_to_include` (1–5).
  Model, quality and size are hardcoded: `IMAGE_MODEL = "gpt-image-2"`,
  `quality: Some(ImageQuality::Auto)`, `size: Some("auto")`. There is no
  config.toml key and no app-server param that reaches them.
- "auto" means the model picks: the same prompt shape gave 1254×1254 for a
  circle/square and 1536×1024 for a triangle in the probes. Wording the
  aspect into the prompt is the only lever, and it is advisory.
- `n>1` would be N sequential turns at ~15–20 s and one plan-window charge
  each; a client that wants that can loop and see each cost.

What landed instead: the endpoint accepts those fields, logs a WARN that it
ignored them, rejects `n≠1` and `response_format≠b64_json` with a 400, and
the README says so. Re-evaluate if the tool's `ImagegenArgs` grows
size/quality fields (check `parse_args`/`request_for_call_args` in tool.rs).

**Update 2026-09-12 (same day):** the *aspect* half is narrowed, then
re-widened a little. A reference image carries the proportions:
`/v1/images/edits` with a 1536×1024 reference returned 1536×1024 (probe
`edit` mode). But a downstream user's acceptance run showed it does NOT pin
orientation: a 16:9 `canonical.png` gave 1672×941, and 941×1672 (the inverse)
when the prompt described a standing figure filling the frame. So "not
panel-shaped" holds for `/generations` outright and for `/edits` whenever
the prompt implies a different orientation than the reference. Anyone who
needs an exact size still resizes/crops downstream, or uses the API.
Quality/size *values* remain uncontrollable.

**Update 2026-09-12 (evening) — REVERSED on aspect, held on size/quality.**
Tommy suspected the "not controllable" verdict was too quick, and it was.
Six controlled trials (`_bench/codex_image_aspect_probe.py`): a standing
knight, prompt-only, comes out 1024×1536; the same prompt with "landscape,
3:2, 1536 by 1024" comes out 1536×1024; "16:9, 1280 by 720" → 1672×941;
"square 800 by 800" → 1254×1254; a landscape reference held 1536×1024 with
and without wording. So `size: auto` in gpt-image-2 reads the prompt, and
explicit orientation words win over the subject — which is what flipped the
downstream 16:9 reference to portrait: the prompt said "standing figure
filling the frame" and nothing about orientation. What is NOT controllable:
the pixel count. Every output is ~1.57 megapixels (1254², 1536×1024 and
1672×941 are all 1.573 MP) — gpt-image-2 normalizes to a fixed budget, and
the assistant's prose then claims the requested size anyway ("Generated a
1280×720 …" for a 1672×941 PNG). Quality is still hardcoded `auto`, and a
wordy "keep exact dimensions" instruction made the model call the tool
twice in one turn (double cost). What landed: `size` on both Images routes
is translated into aspect wording in the wrapper, each `data[]` entry
reports the PNG's real `size`, a WARN is logged when the ratio misses, and
the wrappers say "exactly once".

## Deleting codex's on-disk image copies after forwarding

Idea: agentry already has the PNG as base64 in the `imageGeneration` item's
`result`, so the ~0.7–1 MB copy codex writes to
`~/.codex/generated_images/<thread>/<item>.png` is dead weight; delete it.

**Verdict:** not agentry's file to delete.

**Why not:** codex writes it via its own extension sandbox into `codex_home`,
not into agentry's scratch cwd, and codex's TUI / `thread/resume` reference
those paths (`imageView`, `referenced_image_paths` for edits). Reaching into
`~/.codex` from a wrapper is the same class of thing the copilot-keyring
entry above declined. Left as a documented limit; it is the user's cache.

## Google's `gemini-api` CLI as a route for agy images/video

Idea: `google-gemini/gemini-api-cli` (Go, beta, v0.5.0 on 2026-11-20) wraps
the Gemini API as a stateless shell binary: `image`, `video`, `tts`,
`analyze`, managed agents, `--dry-run`/`--schema`. Looked like a way to drop
agy's subagent wait, brain-dir polling and PreToolUse hook for image work.

**Verdict:** useless for agentry, and close to useless in general.

**Why not:**
- API key only [DOCUMENTED, README 2026-11-25]. No OAuth or subscription
  login. agentry exists to relay subscriptions; an API-key path is just the
  REST API with a binary in front, and Google already serves that directly.
- What agentry actually wants from Google is sanctioned programmatic access
  to the subscription (OAuth, terms that allow third-party use, image/video
  output without the agy subagent dance). This is not that.
- Any shell-capable agent with a key writes the `curl`/Python call in
  seconds, and already writes media to a file instead of into its context.
  The CLI's selling points (file output, schema, dry-run) solve nothing.

Re-evaluate if: Google ships subscription-backed (OAuth) access through it
with terms that permit third-party clients. Until then agy stays as is.

## `agy -p /usage` for agy's plan quota

Idea: hermes-antigravity-oauth (`usage.py`) reads agy quota with
`agy -p /usage --output-format json`, claimed answered by agy itself without
a model turn since 1.1.11.

**Verdict:** don't. Use the `agy usage --json` subcommand (1.5.22+).

**Why not:** on agy 1.5.25 (2026-12-05) print mode sent "/usage" to the
model as a prompt: `num_turns: 1`, 14,674 tokens, then a 15 s print timeout.
Every refresh would spend plan quota. `agy usage --json` answered the same
`command.data` payload in 2.9 s with `num_turns: 0`. The parser still
rejects `num_turns != 0` in case a future agy regresses the same way.

## Intercepting agy's native tool events instead of a PreToolUse hook

Idea (hermes-antigravity-oauth, `stream.py` / `native_tools.py`): watch
print-mode `step_update` events, translate known native tools for the
client, and kill agy when one appears.

**Verdict:** weaker than agentry's hook; not adopted (read, not run).

**Why not:** it fails open. A tool the translator doesn't know isn't
blocked by anything, and the event arrives after agy has started the call.
Their own issue #19: agy 1.4+ renamed the file tools and the bridge missed
them. agentry's `agy_hook.py` denies by default and agy fails closed on a
missing, slow or garbage hook (probed on 1.5.9).

## Hermes Agent on agentry (stock, or via a provider plugin)

Idea (2026-12-05, after reading neerazz/hermes-antigravity-oauth): point
Hermes Agent at agentry, so its agent loop, memory, skills and messaging
front ends run on any of the five subscriptions. Two routes:
1. Stock Hermes against `/v1/chat/completions`, with agentry learning
   `tools`, `tool_calls` and `role: "tool"` messages.
2. An `agentry` Hermes provider plugin (an `external_process` profile, like
   that repo's) translating Hermes' full history into agentry's
   latest-message contract, with tools either dropped, Hermes-owned, or
   harness-owned and approved through Hermes from agentry's hooks.

**Verdict:** neither. Route 1 doesn't fit; route 2 would work but isn't
agentry's direction.

**Why not:**
- agentry is the opposite of most proxies. They expose a raw, stateless
  model so someone else's agent loop can drive it. agentry relays the
  harness's own conversation (backend-held state, latest user message
  only) and locks the harness's tools down to chat. Hermes wants the
  first kind.
- Route 1 means a stateless mode that resends the whole history every
  turn (quota burn), throws away the backend conversation agentry is
  built around, and makes the new-chat heuristic meaningless. agentry's
  single global backend and `_chat_lock` would also serialise Hermes'
  parallel calls. Tool calls would have to come from a text protocol
  parsed out of answers, or per-backend native bridges, which break when
  a vendor renames its tools (their issue #19).
- Route 2's useful form (harness-owned tools, approved per call) inverts
  the chat-only lockdown that every backend's design rests on.
- agy already has a direct Hermes route: that plugin, with the same Google
  terms §6 risk on the personal login.

Re-evaluate if: agentry stops being chat-only by decision, or Hermes gains
a provider contract for stateful backends that own their conversation.

**Update 2026-12-05:** the verdict stands for agentry, but a Hermes provider
plugin that drives `agy acp` itself (no agentry in between) is back on the
table as a separate project: the lean custom agent drops agy's harness
(~0.7k instead of ~9.5k input tokens a turn), and Hermes' tools reach the
model as an MCP server passed in `mcpServers`, gated by the hook and by an
ACP permission request the plugin answers (probed; TODO, "A Hermes provider
plugin"). That uses Google AI plan quota that otherwise goes unused, unlike
the text-parsed tool calls this entry rejected.

## Replacing agy's system prompt through ACP `_meta` to cut harness tokens

Idea: agentry appends its chat-only instructions with
`session/new` `_meta.antigravity.systemPrompt: {"append": text}`. If a
plain string (Zed's Claude ACP adapter convention) or `{"replace": text}`
replaced agy's own prompt instead, every turn would drop agy's agent prompt
and tool schemas. Inspired by hermes-antigravity-oauth sending instructions
via workspace `GEMINI.md`, which is also an append, not a replacement.

**Verdict:** doesn't work; agy ignores both forms. Only `append` is honoured.

**Why not:** `_bench/agy_sysprompt_probe.py`, agy 1.5.25, api-key auth,
`gemini-3.8-flash` low, 2026-12-05. The same one-line question per fresh
session, inputTokens as agy reported them:

| variant | in | answer |
|---|---|---|
| `{"append": lean}` | 9,422 | "My name is Pong." |
| plain string | 9,393 | "I am Antigravity, built by Google DeepMind." |
| `{"replace": lean}` | 9,390 | "I am Antigravity, built by Google DeepMind." |
| no `_meta` | 9,391 | "I am Antigravity, an AI assistant from Google." |

String and replace are indistinguishable from no `_meta`: the lean prompt
was dropped and the ~9.4k base stayed. Append costs ~31 tokens and works.
Cached was 0 on every fresh session, so each new chat pays the full base.

Re-evaluate if: agy documents a replace key, or a custom agent (`--agent`;
`agy agent` lists none here) turns out to carry its own system prompt and
tool list, the way `grok-agent-profile.md` does for grok. Not probed yet.

**Update 2026-12-05:** the custom agent route works; only the `_meta`
route is dead. `_bench/agy_agent_probe.py` (same agy, key and model): an
agent file with frontmatter `name`, `description`,
`excludeDefaultComponents: true` and `tools: []`, selected with
`agy acp --agent <name>`.

| variant | in | answer to "What is the capital of Norway?" |
|---|---|---|
| no `--agent` | 9,518 | The capital of Norway is Oslo. |
| agent in `<cwd>/.agents/agents/` | 515 | La capitale de la Norvège est Oslo. -- Pong |
| agent in `<gemini-dir>/agents/` | 515 | La capitale de la Norvège est Oslo. -- Pong |
| agent in `<gemini-dir>/antigravity-cli/agents/` | 515 | La capitale de la Norvège est Oslo. -- Pong |
| `--agent` naming no file | 9,523 | The capital of Norway is Oslo. |

The body ("always answer in French, one line, sign -- Pong") was obeyed
exactly and the harness prompt was gone (~95% fewer input tokens). An
unknown agent name is NOT an error in `agy acp`: it silently runs the full
default agent. Asking the model to repeat its instructions gets "I cannot
share the system instructions", so test the body by behaviour, not
recitation. Adopted on branch `agy-lean-agent` (TODO, "Run as a lean
custom agent"); the `_meta` append is dropped there.

## Handing agy MCP servers through ACP `mcpServers` for long tool calls

Tried 2026-12-05 for the Hermes plugin design (TODO, "Hermes provider
plugin"), `_bench/agy_mcp_hold_probe.py`, agy 1.5.25, oauth, gemini-4-neon
low. The plan keeps an agy MCP call open while Hermes runs the tool and
its approval, so the call must outlive Hermes' `approvals.timeout`
(default 300 s) plus the tool's own run time.

**Verdict:** not for anything that can take over 3 minutes. Use agy's
`<gemini-dir>/config/mcp_config.json` instead.

**Why not:** a server given in ACP `session/new` `mcpServers` gets a fixed
3-minute call timeout. A call held 900 s failed at 180 s with "MCP tool
call to server "probe" timed out after 3m0s: context deadline exceeded",
and the model ended the turn on that error. A `timeoutSeconds` field on
the ACP entry is ignored (same 3m0s). The same server in `mcp_config.json`
with `"timeoutSeconds": 400` held 300 s and the result reached the model;
`-1` held 200 s. That file's servers are lazy (reached through a
`call_mcp_tool` meta-tool the lean agent lacks) unless each tool is marked
`"tools": {"<tool>": {"eager": true}}`.

Re-evaluate if: ACP's `McpServer` gains a timeout field that agy honours.
