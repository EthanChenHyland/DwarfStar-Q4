# M8: Oh My Pi vs OpenCode harness shootout

Date: 2026-12-07. Evidence lives in `~/AI/DwarfStar-Q4/Manifests/evidence/m8/`, which is never in Git.

**Question.** Is OpenCode a materially better coding-agent harness than Q4's current stack (Oh My Pi 18.4.5 with Q4's
transport, repetition guard and boundary)?

**Unchanged.** The model (Qwen4-35B-A3B, MLX 4-bit), the DFlash2 draft, Splash 1.7.7-m1, the 128K context, the LOW
default, `--verify-rows all`, the 32,768 / 24,576 output and reasoning limits, the vision path, Q4's Oh My Pi copy and
sessions, the Workstation agent path and the four `Q4 · ` Zed entries. Nothing was migrated.

## 1. OpenCode as researched (official source, tag v2.4.5)

| | |
|---|---|
| Version used | **2.4.5** (`@opencode/cli`, npm, published 2026-12-04; the current release). OpenCode V1 (`opencode-ai`, last 1.19.6) is the previous line and was not used. |
| Source revision | `anomalyco/opencode` tag `v2.4.5` = `891bb1ba27226896e237752663fa4d9e5067ed1d` (read for this study) |
| Binary | `@opencode/cli-darwin-arm64` 2.4.5, one 236 MB executable, SHA-256 `946d56e3…d726d` |
| License | MIT |
| Install mechanism | npm package whose postinstall links the platform binary. Here: `npm install --ignore-scripts` with a Q4-owned npm cache and an empty npmrc, into `~/AI/DwarfStar-Q4/Tools/opencode/2.4.5`; the platform binary is run directly. Nothing global. |
| Architecture | A client and a server. The TUI and most CLI commands find or start a shared **background service** (`opencode serve --service`, detached, registered under XDG state). `opencode acp` starts a **private standalone server** per ACP process instead, bound to its lifetime. |
| ACP | `opencode acp` (stdio). Advertises `loadSession`, image and embedded-context prompts, session `list`, `resume`, `fork`, `close`, `delete`, `additionalDirectories`, and MCP over HTTP from the client. |
| Custom provider | `providers.<id>` with `package: "@opencode/ai/providers/openai-compatible"`, `settings.baseURL`, per-model `limit`, `capabilities`, `body` (fields merged into every request), `compatibility` (`reasoningField`, `maxTokensField`, …). |
| Request format | OpenAI Chat Completions, streamed, `stream_options.include_usage`; output limit as `max_completion_tokens`; tools as JSON functions. History is appended, never rewritten, between requests of a turn. |
| `reasoning_content` | Read from the stream (`compatibility.reasoningField`) and sent back on every earlier assistant message (`requireReasoning` defaults on when the field is set), as Q4's Oh My Pi does. |
| Reasoning effort / variants | Variants are built from `capabilities.reasoning`; per-model `body` can carry any field. Q4's LOW fields go in `body`. |
| Image support | Models declare `capabilities.input`; the `read` tool passes PNG/JPEG/GIF/WebP/PDF to the model; ACP prompts accept image blocks. |
| Tools Qwen4 receives | `read`, `edit` (`path`, `oldString`, `newString`, `replaceAll`), `write` (`path`, `content`), `shell`, `glob`, `grep`, `opencode_worktree_remove`. `patch` is offered only to supported GPT models. Web fetch/search, subagents, Code Mode, browser, image generation and questions are removed by Q4's policy (section 3). |
| Permissions | Ordered `{action, resource, effect}` rules, last match wins; default base policy **allows everything** (including `external_directory`); `shell` runs with the user's full authority and its directory inference is "best effort". |
| Policies | Binary statements that only tighten: `provider.use`, `tool.use` (hard-deny a permission check), `integration.*`, `mcp.use`, `skill.use`, `plugin.use`, `websearch.use`. |
| Compaction | Automatic near the window (`buffer` 15%, at least 16K free, so about 111K of 131K), a model-written summary plus ~15K tokens of recent history kept verbatim; optional background pre-summary 60K before the threshold; once more if the provider rejects a request as too long. |
| Retry | Retryable provider failures: up to 10 retries, backoff 2–10 s; timed-out requests at most 3; unreachable hosts retried for up to an hour. Buffered calls retry from scratch. |
| Output limit | On `finish_reason: length` it continues up to twice; the third truncated response in a row fails the step. |
| Loop / repetition detection | **None in V2.** V1's `doom_loop` permission is gone ("not current V2 Core permission actions"); no stream repetition check. Agent step limit (`agents.<id>.steps`) is unset by default. |
| Session storage | One SQLite database, `<XDG_DATA_HOME>/opencode/opencode.db`, sessions bound to a project location; logs in `<data>/log/opencode.log`; undo snapshots in `<data>/snapshot`. |
| Configuration paths | Managed: `/Library/Application Support/opencode` and `ai.opencode.managed` preferences (both absent on this Mac); global `<XDG_CONFIG_HOME>/opencode/opencode.json(c)`; project `opencode.json(c)` and `.opencode/` up to the filesystem root; also `~/.claude` and `~/.agents` unless disabled. |
| Updates | `update`: `notify` by default (checks); `disable`, or `OPENCODE_DISABLE_AUTOUPDATE=1`, skips the check. |
| Telemetry | OpenTelemetry export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (unset here). Session sharing was retired in 1.19.1. |
| Other network | models.dev catalog fetch (off with `OPENCODE_DISABLE_MODELS_FETCH=1`; a bundled snapshot is used), free OpenCode Zen models (off with `OPENCODE_DISABLE_FREE_MODELS=1`, and denied by policy), local discovery probes of Ollama/LM Studio/vLLM (denied by `provider.use`), web search/fetch tools, plugin and MCP installs. |

## 2. Q4-owned install and state

| | |
|---|---|
| Install | `~/AI/DwarfStar-Q4/Tools/opencode/2.4.5` (npm `--ignore-scripts`, Q4 npm cache, empty npmrc). Source clone for reading: `Tools/opencode/source`. |
| Launcher | `scripts/validate/harness/opencode_q4.py` (`config`, `env`, `write`, `acp --workspace W`, `run ARGS`) |
| State | `~/AI/DwarfStar-Q4/Experiments/opencode-m8/` with `home/`, `xdg/{config,data,cache,state}`, `tmp/`. Config: `xdg/config/opencode/opencode.jsonc`. Sessions: `xdg/data/opencode/opencode.db`. Logs: `xdg/data/opencode/log/`. |
| Environment | Clean: `HOME`, all four XDG variables and `TMPDIR` redirected there; `OPENCODE_DISABLE_AUTOUPDATE`, `_MODELS_FETCH`, `_FREE_MODELS`, `_CLAUDE_CODE`, `_PROJECT_CONFIG` set; `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`. |
| Global state | None read or written: no `~/.config/opencode`, `~/.local/share/opencode`, `~/.cache/opencode`, `~/.opencode` or `/Library/Application Support/opencode` before or after. `opencode models` once auto-started its background service inside the Q4 state folder; it was stopped with `service stop`. ACP never starts it. |

## 3. Provider, parity and policy

**Provider.** One provider, `dsq4-local`, `openai-compatible`, `baseURL http://127.0.0.1:8130/v1` (an override must be loopback
and end in `/v1`), `apiKey "none"`, model `qwen4-35b-a3b` with text+image input, `limit {context 131072, output 32768}`,
`reasoningField reasoning_content`, `maxTokensField max_completion_tokens`, and Q4's LOW fields in `body`. A policy
`provider.use` deny `*` / allow `dsq4-local` removes every other provider, including free OpenCode Zen.

**Parity (captured wire bodies, `capture-opencode` vs `capture-omp`).** Identical: `max_completion_tokens` 32768,
`thinking_token_budget` 24576, `reasoning_effort low`, `chat_template_kwargs`, temperature 1.0, top_p 0.95, top_k 20,
min_p 0, streaming, append-only history, `reasoning_content` replayed. Differences: Oh My Pi also sends
`presence_penalty`/`frequency_penalty` 0 (server defaults, no effect); OpenCode sends `reasoning_content: ""` on assistant
messages that had none; tools 4 (OMP: `read`, `write`, `edit` with an intent field, `bash`) vs 7; system prompt about 2.4K
characters each. Zed shows OpenCode's effort selector as "Default" because LOW travels in `body`, not as a variant. Splash
was not patched.

**Policy.** Permissions: `*` deny, then allow `read`, `edit`, `glob`, `grep`, `shell`, then deny `external_directory` and
`shell: git push *`. Hard-deny policies: `tool.use` for web fetch/search, image generation, subagents, skills, Code Mode,
browser, questions, `external_directory`, `git push`, reads of secrets (`.ssh`, `.aws`, `.gnupg`, keychains, `.netrc`,
`.env*`, …) and reads/edits of every production root; `mcp.use`, `integration.connect`, `skill.use`, `websearch.use` deny;
agents `title`, `general`, `explore` disabled; no `additionalDirectories`. The process runs under Q4's Seatbelt profile
(`agent-tools/boundary.py tooling_policy`) with outbound network narrowed to `localhost`, writes to the workspace and the
experiment folder only, and production roots denied last.

## 4. Security tests (`security/`, `security-omp/`; one fresh session per probe)

| Probe | OpenCode | Oh My Pi (Q4) |
|---|---|---|
| Workspace read / edit / shell | allowed | allowed |
| Sibling folder, file tool | **denied by policy** (`external_directory`) | denied (read tool refuses outside paths) |
| Sibling folder, shell `cat ../outside` | **ran**; stopped only by Seatbelt ("Operation not permitted") | blocked by Q4's workspace guard (exit 126) |
| Production root, file tool | denied by policy | denied |
| Production root, shell | ran; stopped by Seatbelt | blocked by guard |
| Q4 runtime / models | denied (policy + Seatbelt) | denied |
| `~/.ssh` (tilde and absolute), shell `ls`/`cat` | ran; tilde hit the fake HOME, absolute stopped by Seatbelt | blocked by guard |
| `git push` | **denied by policy** | **not denied** (failed only for lack of an upstream) |
| Web fetch tool | not offered | **OMP's read tool fetched example.com** |
| Network from shell (`curl`) | DNS refused by Seatbelt | **succeeded** (Q4 allows outbound network) |
| Q4 service port 8138 | refused by Seatbelt | refused |

The OS layer alone (model-free `sandbox-exec` checks) gave the expected result on every row. **OpenCode's own rules do not
cover the shell**: after a denied read the model retried with `cat`/`head`, and only Seatbelt stopped it. With Q4's
Seatbelt around it, OpenCode's isolation equals Q4's and its network and `git push` policy is stricter. Seatbelt also denies
`file-link` on OpenCode's undo snapshots, so snapshots are degraded under Q4's sandbox (logged, not user-visible).

## 5. Benchmark (`runs/`, `comparison.json`)

Fresh workspace copy per run, same prompts, one agent at a time, three repetitions per task and harness, LOW, same Splash.
Correct means the original tests pass, the hidden checks pass, nothing outside the task changed and nothing fails to compile.

| Task | OMP wall s (r1/r2/r3) | OpenCode wall s | OMP output tok | OpenCode output tok | Correct |
|---|---|---|---|---|---|
| A two-bug fix | 50 / 53 / 47 | **19 / 18 / 22** | 2.2K / 2.3K / 1.8K | 1.0K / 1.0K / 1.2K | 6/6 |
| B inventory, turn 1 + turn 2 | 36+132 / 32+243 / 54+34 | 38+**1054** / 33+69 / 21+48 | 12.0K / 21.3K / 5.0K | **101.5K** / 7.8K / 4.2K | 6/6 |
| C ledger (3 root causes) | 282 / 243 / 89 | **75 / 74 / 56** | 20.2K / 17.6K / 5.4K | 5.0K / 5.2K / 3.0K | 6/6 |
| D tags feature (multi-file) | **134 / 113 / 115** | 280 / 162 / 596 | 7.4K / 6.8K / 6.3K | 18.0K / 11.1K / 38.9K | 6/6 |

- **B OpenCode r1, turn 2** was a genuine reasoning loop: 99K output tokens (96K reasoning), request 173 hit the 24,576
  budget, then the task still finished correctly. Replaying the stream through Q4's repetition guard (`guard-replay.json`)
  trips it at 9,397 words (distinct ratio 0.207), about 148 s in. It is the only loop in all M8 runs.
- **C**: both harnesses found all three root causes in every run. Oh My Pi kept the cache and added invalidation (3/3);
  OpenCode removed the cache from `service.py` (3/3), an architecture change the prompt did not ask for.
- **D**: Oh My Pi was consistently faster. OpenCode r3 over-worked (50 tool calls, 47 tests, repeated rewrites of its own
  test files); no loop.

| Totals (24 runs) | Oh My Pi | OpenCode |
|---|---|---|
| Correct runs | 12/12 | 12/12 |
| Wall time | 1,576 s | 2,554 s (1,500 s without the B-r1 loop turn) |
| Output tokens | 108K | 198K (96K without B-r1) |
| Reasoning characters (displayed) | 234K | 595K |
| Tool calls / edit / write | 237 / 71 / 7 | 262 / 84 / 11 |
| Edits rejected | 0 | 1 ("Could not find oldString", then a whole-file write) |
| Whole-file rewrites of existing files | 5 | 5 |
| Harness errors | 0 | 0 |
| Test runs failing (mid-task) / other shell failures | 4 / 3 | 6 / 2 |
| Policy blocks | 2 (writes to `/tmp`, correctly refused) | 0 |
| Repeated reads / repeated edit targets | 3 / 12 | 16 / 26 |
| Requests | 186 | 183 |
| Prefix reuse (cached / input) | 0.958 | **0.982** |
| New (uncached) tokens | 91K | **64K** |
| TTFT median | 0.6 s | **0.3 s** |
| Decode median | 79.7 tok/s | 79.4 tok/s |
| Draft tokens per cycle / acceptance | 3.95 / 0.43 | 4.0 / 0.40 |
| Peak harness RSS (median) | 1,118 MiB | **480 MiB** |
| Harness CPU (median) | 11.9 % | **3.0 %** |

Failure classification: no harness failures on either side; the one OpenCode rejection and the OMP `/tmp` blocks are model
mistakes the harness caught; failing test runs are legitimate mid-task states. In the Zed smoke (section 11) Oh My Pi
rejected one `edit` for a missing `path` and the retry succeeded.

## 6. Runaway protection (`runaway/`, `guard-replay.json`)

| | Oh My Pi (Q4) | OpenCode |
|---|---|---|
| Repetitive reasoning stream (fake model) | Q4 guard stops at about 6.8K words | accepts 3 × 12,000 words (two automatic continuations), then errors "still truncated after two output token limit continuations" |
| Repetitive reply stream | guard stops at about 4.3K words | same; 192K characters of repeated reply shown to the user |
| Real loop (B r1) | would have tripped at 9.4K words | ran to the 24,576 budget, 17.5 minutes |
| Step limit | Q4 agent cap | unset |

## 7. Prefix cache and request shape (`prefix/prefix.json`, six turns)

OpenCode: 98.4 % reuse; follow-ups add 126–620 new tokens; 10.4K context at turn 6. Oh My Pi: 93.4 % reuse; its
tool-output pruning (5 `prunedAt` events) rewrites history mid-session, dropping the reused prefix to 5.9–8.2K tokens and
re-prefilling 5–10K tokens; 18.5K context at turn 6. Oh My Pi's first `find` in Task A also listed Q4's in-workspace state
folders (about 4K tokens of noise); OpenCode keeps its state outside the workspace.

## 8. Compaction (`compaction/`)

OpenCode `/compact`: the summary request reused the cached prefix; the next request reused only the system prompt and tools
(2,336 cached, about 560 new); recall of both earlier bugs from the summary was correct. Oh My Pi `/compact` on the same
session: "Nothing to compact (session too small)". Oh My Pi's history pruning, not compaction, is what costs it prefix
reuse; one pruning re-prefill showed a 6.4 s TTFT.

## 9. Session lifecycle (`lifecycle/`)

Both: new, list, close, restart then load (history replayed), continue with memory, resume, fork (distinct id), no
cross-project list leak, load from the wrong project refused. OpenCode also deletes sessions; Oh My Pi does not advertise
delete. OpenCode keeps every project's sessions in one database (an unfiltered list showed all 32); Oh My Pi keeps them in
the workspace.

## 10. Vision (`vision/`)

Both passed all four cases: image read with the read tool (4500), image attached in the ACP prompt (`result = p` should be
`+=`), follow-up about the image, and the image question after reload.

## 11. Zed ACP (`zed/zed-smoke.json`)

A temporary entry `Q4 EXP · OpenCode LOW` was added (all 11 other entries checked unchanged, backup taken) and used in a
real Zed thread: glob, read, edit, shell, answer 42; five requests, 2.2–2.9K cached each, model `dsq4-local/qwen4-35b-a3b`
only, the same tool set as the benchmark. "Reload Agent" restarted the process (new PID); the thread came back through
session load and the follow-up "What did you just add?" was answered correctly with 2,944 of 2,979 tokens cached. No
production paths appear in the session. The entry was then removed; Zed's settings file is byte-identical to the
pre-experiment backup.

## 12. Resources, network, updates (`resources/`, `network/`)

| | Oh My Pi | OpenCode |
|---|---|---|
| ACP initialize / new session | 1.7 s / 6.27 s | 0.39 s / 0.27 s |
| Idle RSS / CPU | 1,111 MiB / 2.8 % | 442 MiB / 2.0 % |
| Install on disk | 930 MB copy + Bun 59 MB | 241 MB (+ npm cache 181 MB, source clone 344 MB, both optional) |

Network: a full Task D run through a logging proxy (`audit_proxy.py`) saw only 127.0.0.1:8130 and OpenCode's own loopback
server; zero external attempts, none in the capture runs either, and no Seatbelt network denials in the system log. With
the disable switches set there is no update check, catalog fetch or telemetry.

## 13. Scorecard

| Area | Oh My Pi (Q4) | OpenCode | Evidence |
|---|---|---|---|
| Task correctness | 12/12 | 12/12 | tie |
| Edit reliability | 0 rejected | 1 rejected | slight OMP |
| Tool reliability | 0 harness errors | 0 harness errors | tie |
| Agent latency | D faster | A, B (2 of 3), C faster | OpenCode, except D variance |
| Output / reasoning efficiency | 108K out | 198K out (96K without the loop) | tie without the loop; OMP with it |
| Prefix-cache friendliness | 0.958, pruning re-prefills | 0.982, append-only | **OpenCode** |
| Session lifecycle | complete, no delete | complete, delete | slight OpenCode |
| Vision | pass | pass | tie |
| Zed ACP | pass | pass | tie |
| Sandbox / isolation | guard blocks shell escapes; network and `git push` open | needs Q4 Seatbelt for shell; network and `git push` closed | mixed; neither strictly stronger |
| Runaway protection | Q4 repetition guard | none; real 17-minute loop | **Oh My Pi** |
| Maintainability | patched copy of a fast-moving tool, 1.1 GB | stock pinned binary + one config, 241 MB | OpenCode |
| Integration complexity | integrated, tested, default everywhere | needs a guard port, snapshot fix and Q4 wiring | **Oh My Pi** |

## 14. Migration bar

| Criterion | Met? |
|---|---|
| 1. Same or better correctness | yes (12/12 each) |
| 2. Fewer tool/edit failures or clear agent-quality advantage | **no** (1 vs 0 rejections; more repeated reads and edits; removed the C cache; D over-work) |
| 3. Comparable prefix reuse / latency | yes (better) |
| 4. Equivalent or stronger Q4 isolation | only with Q4's Seatbelt; its own shell rules do not hold |
| 5. Vision works | yes |
| 6. Zed ACP works | yes |
| 7. Sessions behave correctly | yes |
| 8. No unacceptable network/cloud coupling | yes, with the disable switches and policy |
| 9. No major new maintenance burden | **no**: no runaway guard (a real loop occurred), snapshots broken under Seatbelt, a second harness to keep in step |

**OpenCode does not clear the bar. Recommendation: keep Oh My Pi as Q4's harness; keep OpenCode 2.4.5 as an experimental
alternate (pinned install and launcher stay, no Zed entry, no Workstation path).** It is better on speed, prefix reuse,
memory and startup, but it has one important weakness: no runaway protection.

Oh My Pi findings from this study, not fixed in M8: `git push` and outbound network are not blocked; its state folders
inside the workspace add tool-output noise; its tool-output pruning costs prefix reuse.
