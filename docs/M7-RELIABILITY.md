# M7: reliability hardening (output ceiling, repetition guard, edit tool, prefix-cache lifecycle)

Date: 2026-12-06. Evidence lives in `~/AI/DwarfStar-Q4/Manifests/evidence/m7/`, which is never in Git.

**Unchanged:** the model, MLX quantization, draft model, verify width, speculative settings, vision, Splash version,
Metal kernels, the 128K served context and the default profile (LOW). Splash was not patched, and the global Oh My Pi
install was not touched. Every change is in Q4's own code, catalog and generated configuration.

## 1. The M6 runaway turn

The source is M6's archived ACP events and Splash's request log for the LOW inventory run, turn 2 (the coupon feature).
The analysis read only scalars, repetition statistics and the visible reply. Private reasoning text was not copied.

* **Request.** Splash request 35, profile LOW (`reasoning_effort: low`, thinking on), temperature 1.0, top-p 0.95,
  top-k 20, `max_tokens` 65,536 (the old agent ceiling), 16,018 input tokens of which 15,264 were cached.
* **Outcome.** It produced exactly 65,536 output tokens in 556 s (TTFT 1.4 s, 118 tok/s, 6.0 tokens per cycle), so
  Splash's finish reason was `length`.
* **What repeated.** Almost all of it was reasoning: 259,430 characters (45,967 words) against 168 characters of visible
  reply. There was no tool call.
  * For the first ~11,000 words (about 16.7K tokens, 235 s), the reasoning was ordinary. 98–99% of its 12-word phrases
    were distinct.
  * Then it fell into a loop with a period of about 200 words. Distinct 12-word phrases dropped to 16% and stayed there
    for about 33,000 words (about 5.5 minutes).
  * The draft predicted the loop almost perfectly (6.0 tokens per cycle against 3–4 normally), which made it fast.
  * Near the end the model escaped on its own: distinctness recovered, it closed its reasoning, and wrote a sensible
    one-line plan. The token limit then ended the request before any tool call.
* **Agent behavior.** Correct. Oh My Pi took the `length` stop, started the next request within a second, and the task
  finished with all tests passing. Nothing hung.
* **Classification.** Primarily **repeated reasoning text**:
  * not repeated final-answer text, which was 168 characters;
  * not repeated tool planning, since no call was emitted;
  * not a missing stop token, since the model did close its reasoning;
  * not an agent-layer failure to terminate.
  * The trigger inside the model is indeterminate. It happened once, did not recur on an identical re-run (M6), and was
    not reproduced in M7. It is a known degenerate-sampling mode, not proven to be a model bug. Splash behaved
    correctly and honored the limit exactly.

## 2. Agent output ceiling (`config/runtime-policy.json` → `agent.output`)

| | Before M7 | After M7 |
|---|---:|---:|
| Agent request output (`max_completion_tokens`) | 65,536 | **32,768** |
| Agent reasoning budget (Splash `thinking_token_budget`) | none | **24,576** |
| Direct API ceiling (`max_output`, raw `/v1/chat/completions`) | 65,536 | 65,536 (unchanged) |
| Served context | 131,072 | 131,072 (unchanged) |

* **Evidence.** These are Splash's own request lines for every request in M2–M6 (262 requests):

  | Profile | Requests | Median output | p95 | Largest |
  |---|---:|---:|---:|---:|
  | HIGH with tools | 61 | 121 | 3,623 | **17,071** |
  | XHIGH with tools | 33 | 250 | 6,164 | 9,146 |
  | LOW with tools | 67 | 203 | 2,196 | 10,741 (then the runaway's 65,536) |

  * 32,768 leaves 1.9× headroom over the largest successful request.
  * 16K would have cut that HIGH request, so the smallest candidate was rejected.
* **Reasoning budget.** Splash 1.7.7-m1 supports `thinking_token_budget` upstream. At the budget, the engine itself
  writes the thinking end, so the model must answer or call a tool. Splash's server-wide default
  (`--thinking-token-budget`) is not set.
  * 24,576 is above every real request's total output.
  * It leaves at least 8,192 tokens for the answer or tool call.
  * In the M6 runaway it would have closed the reasoning about 8K tokens into the loop instead of letting it run to 65,536.
* **Where it applies.** Every request from Q4's agent: Workstation chats, Zed and `bin/dsq4-acp`, all through the
  same agent.
  * The generated provider sets `maxTokens` and `compat.extraBody.thinking_token_budget`; Oh My Pi sends the former as
    `max_completion_tokens`. Wire receipts in every M7 live run show `max_completion_tokens: 32768` and
    `thinking_token_budget: 24576`.
  * Direct API clients and diagnostic scripts are unaffected. They may ask for up to 65,536 tokens (or the rest of the
    context) and may disable the budget with `thinking_token_budget: -1`, as Splash documents.

## 3. Repetition guard (`acp/repetition-guard.ts`, in `acp/transport.ts`)

* **Where.** Q4's own agent transport: the layer that already parses the stream from Splash and sees reasoning
  (`reasoning_content`), reply text (`content`) and tool calls (`tool_calls`) as separate fields.
  * The global Oh My Pi install was not touched, and Q4's Oh My Pi copy needed no change.
  * Splash was not patched: it is not at fault.
* **Signal.** The share of distinct 12-word phrases (shingles) in the last 2,000 words of one channel, kept in a rolling
  window: words and counts in memory only.
  * Nothing is persisted, and the guard works the same whether reasoning text is kept or not.
  * It checks every 250 words.

  | Channel | Minimum words | Trips at or below | Held for |
  |---|---:|---:|---|
  | Reasoning | 3,000 | 0.35 distinct | 4 checks (1,000 words) |
  | Reply text | 3,000 | 0.20 distinct | 6 checks (1,500 words) |

* **False-positive protection.**
  * Nothing short can trip it, because each channel needs at least 3,000 words of its own first.
  * A full 2,000-word window has to stay low across several consecutive checks, so a repeated block, table or log
    excerpt of normal size cannot trip it.
  * Visible text, which may legitimately repeat, has the stricter threshold.
  * Text-form tool markup (`<tool_call>`, `<function=`) disarms it.
* **Tool-call safety.** Tool-call arguments are never inspected. The first tool-call delta disarms the guard for the
  rest of the response, before anything else in that chunk is looked at, so a started tool call always streams to its
  end.
* **When it fires.**
  1. The chunk is dropped.
  2. The HTTP stream to Splash is cancelled. Splash cancels the job when its client disconnects
     (`next_event` → `backend.cancel`).
  3. The agent receives an error whose message names the guard, the channel, the word count and the ratio, and says
     that nothing from the response was run.
  4. No tool call from that response is dispatched. The repeated text is not kept: after a reasoning stop only visible
     text remains, and after a reply stop nothing does. It cannot be replayed into the next request.
  5. The stop is recorded as one scalar line (time, profile, channel, words, ratio, thresholds) in the instance's
     `state/output-guard.jsonl`. The agent sandbox may write that one file and nothing else in `state/`. Before M7 the
     Workspace Auto sandbox would have blocked it silently.
  6. The doctor shows how often the guard has fired.
* **Recovery.** Once per user turn, the agent continues with a short hidden instruction: do not repeat the analysis;
  take the next concrete step (one tool call or the answer). A second stop in the same turn ends the turn with the
  guard's message.
  * This is independent of the (still disabled) infrastructure recovery.
  * Oh My Pi's own stream retry cannot replay the request: it retries only before output is committed.

### Model-free tests (`tests/test_output_guard.py`, `tests/js/repetition_guard_fixture.ts`)

Deterministic streams go to the guard directly, and the same streams go as SSE from a fake Splash through Q4's real
transport and Oh My Pi's real OpenAI parser.

| Stream | Words | Expected | Result |
|---|---:|---|---|
| A. 9,000 words of generated Python (functions and tests from shared templates) | 9,032 | pass | passed; lowest ratio 0.83; stream complete |
| B. JSON records, a results table, unittest output, a log, a block quoted 3× | 10,709 | pass | passed; lowest ratio 1.0 |
| C. One paragraph repeated 90× in the reply | 5,760 | stop | stopped at 4,260 words (ratio 0.03); Splash stream cancelled; nothing kept |
| D. 3,500 words of reasoning, then a 5-variant loop | 11,603 | stop | stopped at 6,765 words (ratio 0.08); no thinking kept |
| E. Reasoning, then a `write` call whose 72 KB argument repeats one line 1,500× | — | tool call whole | arguments byte-identical, `toolUse` |
| E2. 12 repeated paragraphs of reasoning (under the minimum), then a 33 KB repetitive call | — | tool call whole | arguments byte-identical |
| D then a tool call | — | stop before the call | stopped in reasoning; no partial call |

Every request in the fixture carried `max_completion_tokens 32768` and `thinking_token_budget 24576`.

### Replay of every recorded agent session (`scripts/validate/guard/replay.ts`)

* **Coverage.** All 17 archived M3–M6 sessions (M3 agent, M4 vision agent, M5 profiles, M6 inventory, ledger and
  re-runs; 136 segments between tool calls) were replayed through the guard with its production thresholds.
* **Result.** It fired once: on M6's runaway request, at 14,250 words, 272 s into that request's reasoning (about 37 s
  after the loop began) instead of 556 s.
* **Margin.** Across all 228 legitimate segments (every recorded session from M3 to M7, 231 segments in all), the
  lowest ratio was 0.77, in the M6 HIGH ledger run's long reasoning. That is well above the 0.35 threshold.
* **The other loop segments.** Two more segments were loops: 0.64 (M6 XHIGH ledger) and 0.70 (an M7 LOW inventory
  run). Oh My Pi's own guard had already cut both live (below), after three repeats and before Q4's window could fill.

### Oh My Pi's own loop guard (found in M7)

Q4's Oh My Pi copy (18.4.5) already has a thinking-loop guard (`pi-ai/src/utils/thinking-loop.ts`).

* **What it does.** It catches exact repeated cycles for every model. Its paraphrase heuristics are enabled only for
  Gemini, DeepSeek and Grok. On a hit it drops the attempt with empty content and re-samples.
* **Unnoticed fires.** It had fired, unnoticed, twice. Splash logged each as a client `Cancelled` line:
  * M6, XHIGH ledger: an exact 639-character cycle 3× back-to-back, after 11,495 tokens.
  * M7, a LOW inventory run: a 961-character cycle 3×, after 13,816 tokens.

  Both runs then finished correctly.
* **Not caught.** M6's 65,536-token runaway was a paraphrasing loop, not an exact cycle, so this guard never saw it.
* **Replay.**
  * Oh My Pi's paraphrase heuristics would have caught the runaway at about the same point as Q4's guard (258.8 s
    against 272.4 s) and caught nothing legitimate.
  * They cannot be enabled for Qwen through configuration: `compat.thinkingLoopGuard` is not in Oh My Pi's model
    schema, and the only alternative would be to label Qwen as one of those families. No Oh My Pi patch was made.
* **Two layers.**
  * Oh My Pi's exact-cycle guard re-samples silently.
  * Q4's guard catches paraphrase loops and reply loops, and records them.

Across M6 and M7 there were four reasoning loops in about 35 agent sessions:

* three exact (caught by Oh My Pi, including a 329-character cycle 4× in the corrected A/B);
* one paraphrase (now caught by Q4's guard).

Three were LOW and one was XHIGH. All four were in hashline sessions, but every M6 session was hashline, so this shows
no link to the edit tool.

### Live validation (`scripts/validate/guard/live_guard.py`)

* **Setup.** Qwen4 at LOW through `bin/dsq4-acp`, each case in a fresh workspace, with a 420 s limit per turn. There
  was no attempt to reproduce the 9-minute loop.

| Case | What it checks | Result |
|---|---|---|
| table | a reply that legitimately repeats (12×12 multiplication table) | 14-row table, guard silent, 8.0 s |
| bigwrite | a `write` call with a long, repetitive file (1..400) | `numbers.txt` exactly 1..400, guard silent, 14.8 s |
| forced | thresholds lowered for this session only, one stop allowed | stopped at 30 reasoning words; Splash logged `Cancelled · request 120`; stop recorded through the sandbox; one continuation created and ran `hello.py`; turn ended normally with the right output |
| exhausted | thresholds that every request crosses | two stops (`Cancelled` requests 128 and 129); the turn ended with the guard's message as the visible reply; nothing run |
| (A/B runs) | 7 two-turn and one-turn coding sessions, normal thresholds | guard silent in all of them; every request carried `max_completion_tokens 32768` and `thinking_token_budget 24576` |

* **The override.** Lowered thresholds reach the agent only through the validation-only `DSQ4_GUARD_TEST_OVERRIDE`.
* **Caveat.** When a reply-channel stop happens mid-reply, the words already streamed stay visible in the client, and
  the continuation's reply follows them. The agent's context keeps neither.
* **A finding from the first attempt.** The first forced and exhausted attempts silently ran without their override,
  because the validation client starts the launcher with a clean environment. The override now goes through the
  client's `extra_env`. The same mistake had invalidated the first edit A/B (below).


## 4. Edit tool

* **Supported modes.** Q4's Oh My Pi copy (18.4.5) supports `hashline` (its default), `replace` (`path`, `old_string`,
  `new_string`, `replace_all`, the str-replace shape most coding models are trained on), `patch`, `apply_patch` (the
  Codex patch grammar) and `sloppy` (approximate matching; not offered).
* **Oh My Pi's own fallback.** Oh My Pi already falls back from `hashline` to `replace` for Kimi, DeepSeek, MiniMax,
  MiMo, StepFun and some GLM models; Qwen is not on that list.
* **Before M7.** Q4 set nothing, so Qwen4 got `hashline`.
* **M3–M6 record.** 16 of 51 hashline edits were rejected. Every one was a format error: a wrong `[PATH#HASH]` header,
  malformed `PUT N.=M:` hunk headers, or a stale hash. None was a wrong change.

### A/B (`scripts/validate/guard/edit_ab.py`)

* **Setup.** Fresh copies of M6's synthetic projects, profile LOW, the same prompts, model, runtime and settings, with
  the edit tool pinned per run (`DSQ4_EDIT_MODE_TEST`, passed through the validation client's `extra_env`).
  * Inventory has two turns: fix two bugs, then add a coupon feature with tests.
  * Ledger has one turn: three interacting bugs.
  * The order alternates between rounds.
* **Proof of the tool used.** Every run records the argument keys of every edit call: `replace` calls carry
  `path, old_string, new_string[, replace_all]`, and `hashline` calls carry the single `input` string with
  `[PATH#HASH]` headers.
* **The first attempt was invalid.** The validation client starts the launcher with a clean environment, so the mode
  never reached the agent and all seven runs used hashline. Their argument keys show it. They are kept only as hashline
  data.

**Corrected A/B (rounds 3, 4 and ledger 2):**

| Run | Tool (from the calls) | Tests after | Edit calls | Rejected edits | Tool calls | Time | Output tokens | Reasoning chars | Changed (lines +/−) | Outside task / compile errors |
|---|---|---|---:|---:|---:|---:|---:|---:|---|---|
| inventory r3 | replace | 13 OK | 4 | 0 | 21 | 66 s | 4,464 | 4,503 | pricing 1/1, orders 8/1, test_orders 12/0 | none / none |
| inventory r3 | hashline | 13 OK | 7 | 2 | 24 | 521 s | 22,963 | 106,236 | pricing 1/1, orders 7/1, test_orders 11/0 | none / none |
| inventory r4 | hashline | 15 OK | 7 | 3 | 17 | 189 s | 11,831 | 27,456 | pricing 1/1, orders 11/1, test_orders 30/0 | none / none |
| inventory r4 | replace | 13 OK | 7 | 0 | 22 | 72 s | 4,252 | 3,294 | pricing 8/1, orders 8/2, test_orders 16/0 | none / none |
| ledger r2 | replace | 6 OK | 3 | 0 | 15 | 814 s | 61,355 | 214,736 | store 1/1, snapshots 1/1, service 1/0 | none / none |
| ledger r2 | hashline | 6 OK | 3 | 0 | 13 | 107 s | 6,450 | 16,374 | store 1/1, snapshots 1/1, service 1/0 | none / none |

* **Rejections.**
  * replace: **0 of 14**.
  * hashline: **5 of 17**: malformed `PUT` hunk headers, a stale `#0001` hash, a wrong path.
  * Every hashline run in M7, including the seven mislabelled ones: 10 of 51 (20%). M3–M6: 16 of 51.
* **Correctness and safety.** Equal. Every run passed its tests, changed only the task's files with small,
  intended diffs, created no stray files, and left every file compiling. On the ledger task both tools made the same
  three one-line fixes.
* **Time and reasoning.** These varied with the model's deliberation, in both directions:
  * Slow runs: hashline r3 (521 s) and replace ledger r2 (814 s).
  * In replace ledger r2, the time went to reasoning after running the tests and between edits, none of it about edit
    syntax.
  * That segment's lowest ratio was 0.67. Q4's guard stayed silent, and the turn ended correctly on its own. Oh My
    Pi's semantic heuristics, which are off for Qwen, would have flagged it.
  * Hashline r3 included one loop that Oh My Pi's exact-cycle guard cut and re-sampled (a 329-character cycle 4×).
  * With three runs per tool, no speed difference can be claimed either way.
* **Guards.** Q4's guard did not fire in any A/B run.

**Decision: `replace`, pinned for every profile.**

* The corrected evidence meets the bar: fewer format failures (none), with equal correctness and file safety.
* Q4's catalog chooses it (`agent.edit_mode`), and `bin/dsq4-acp` sets Oh My Pi's own `PI_EDIT_VARIANT`, which also
  turns off Oh My Pi's per-model fallback.
* One rule, no size-dependent switching, no custom protocol, no Oh My Pi patch.
* Production DwarfStar is unchanged.

## 5. Prefix-cache lifecycle (`scripts/validate/guard/cache_lifecycle.py`)

### Splash 1.7.7-m1's existing controls

From the installed sources:

| Control | Exists | What it does |
|---|---|---|
| Per-conversation or per-session release | **no** | Chat completions carry no conversation key. `DELETE /v1/responses/{id}` only drops a stored Responses-API object. |
| Explicit global release | yes: `POST /v1/memory/release` | Gives the weights back (with the cached recurrent states) when idle; the next request restores them. It is a model unload, not a cache control. |
| Timed release | yes: `--idle-release`, default 10 min | The same release after 600 s without a request. |
| Resident cache ceiling | indirectly: `--max-memory` | One budget for everything, weights included (Q4 uses the automatic one: 50.8 GiB). There is no separate prefix-cache cap. |
| Pressure reclaim | yes | The memory governor reclaims cached pages and states leaf-first when an allocation needs room or the host is under pressure. |
| SSD cache | yes: `--max-cache-disk` (auto, at most 32 GiB), `--persistent-cache`, `--cache-history-spacing` | Spill and reuse on disk. Not persistent by default: nothing survives a restart. |
| Cancel on disconnect | yes | A client that closes its stream cancels the job (this is what the repetition guard relies on). |

### Measurements

Fresh server, Workstation service, four small LOW chats through the real chat API, then deletion, idle, follow-up and
release:

| Step | Device memory | Weights | Cached states | Cached KV pages | Host free |
|---|---:|---|---:|---:|---:|
| Fresh start | 21.46 GiB | in | 0.13 GiB | 0 | 26.5 GiB |
| After chat 1 (18 s) | 21.60 | in | 0.27 | 85 | 26.2 |
| After chat 2 | 21.69 | in | 0.36 | 112 | 26.1 |
| After chat 3 | 21.81 | in | 0.48 | 142 | 26.0 |
| After chat 4 | 21.96 | in | 0.63 | 185 | 25.8 |
| After deleting chats 2–4 in the Workstation | 21.96 | in | 0.63 | 185 | 26.0 |
| After the agent processes exited (each chat turn's agent ends with it) | unchanged | | | | |
| After 11.5 min without a request | **1.83** | **released at 600 s** | 0.13 | 185 | **47.5** |
| Follow-up in chat 1 | 21.54 | restored in 5.5 s | 0.21 | 229 | 26.3 |
| After 11 min with `/status` polled every 4 s (as the Workstation does) | **1.83** | released at 600 s | 0.13 | 229 | 47.5 |
| Follow-up in chat 1 | 21.52 | restored | 0.19 | 243 | 26.2 |
| After `POST /v1/memory/release` | 1.83 | released on request | 0.13 | 243 | 46.1 |
| After the model and service stopped (end of M7) | 0 | — | — | — | 48.7 |

* **Deleting a chat changes nothing in Splash.** Q4 moves it to its trash, and Splash has no API through which Q4
  could say the conversation is no longer useful.
* **Splash's idle release returns the memory anyway.** About 20 GiB comes back 10 minutes after the last request,
  whether or not the Workstation is open: status polling does not count as a request.
  * The price is paid on return: 5.5 s to restore the weights, and the conversation re-prefills after the shared prefix,
    because its cached states went with the weights.
  * In one follow-up only the 1,728-token system and tools prefix was reused (TTFT 7.5 s). In another, 3,104 of 3,584
    tokens were reused.
* **Correction to M6.** M6 reported memory "unchanged after 15 minutes idle" and "nothing is released on a timer". In
  M7 the release happened at exactly 600 s in both idle periods, with or without status polling. The M6 observation is
  not reproduced, and the known-limitations text is corrected.
* **While in use, memory is bounded.** Cached KV and states grow with conversations (about 0.12 GiB per small chat here;
  31.8 GiB peak after M6's heavy day), up to the governor's 50.8 GiB, with leaf-first reclaim. That is not a leak.

### Policy: A, Splash already handles it; no product change

* Active and recent conversations keep fast reuse for up to 10 minutes after the last request.
* Deleted, expired and idle sessions do not hold memory indefinitely: the idle release frees about 20 GiB.
* Memory stays bounded by the governor while busy.
* No user action destroys an active conversation's reuse: deleting a chat does not touch Splash, and nothing in Q4
  calls `POST /v1/memory/release`. Release unloads the model for every conversation, so it is not used as a per-chat
  feature.
* A "release cached state" button would only duplicate the idle release or the existing Stop. No cache UI and no
  cache manager were added. Splash was not patched.

## 6. `--verify-rows all` against Splash's default (`scripts/validate/guard/verify_rows.py`)

### Where `all` comes from

* **Splash's default is `auto`** when no flag is given (`server/serve_options.py`, `default="auto"`).
  * `auto` picks, each decode cycle, how many draft rows to verify, by expected accepted tokens per cost.
  * `all` verifies every row of the draft's block, so "greedy and seeded outputs repeat".
  * Either way, every emitted token is the target's, so `auto` changes the floating-point path, not the distribution
    sampled from.
* **Q4 has used `all` since M2** (`56b497f`), set deliberately, not inherited.
  * Production DwarfStar has no `--verify-rows` setting, and M0 had none.
  * M1 chose it for M3's repeatable checks (`docs/M1-FORMAT-STUDY.md`), and the catalog's `serve.verify_rows` has
    carried it since.
  * It was not measured against `auto` before M7.

### First run (M7)

* **Setup.** Two prompts, each 3 greedy and 2 seeded (seed 1234).
* **Result.** `all` scored 8 of 10 and `auto` 10 of 10.
  * The two `all` failures were one output: the seed-1234 `is_prime` sample, produced twice, byte-identical.
  * The same seed under `auto` gave two different samples, both correct.
  * So the gap was one sample counted twice. The run also mixed a cold first request with later ones that restored
    int8 cached states.

### Controlled rerun

* **Setup.** Same pinned target, draft, runtime and 131,072 context; LOW reasoning; Q4's sampling for seeded requests
  (temperature 1.0, top_p 0.95, top_k 20).
  * A freshly started server per setting, with `measure_serve.py start 131072 all|auto` changing only the flag.
  * Splash's SSD cache does not persist across restarts.
  * Every direct request carried its own `cache_salt`, so all repeats prefilled cold under identical conditions.
* **Workload.** 72 direct requests and 3 agent runs per setting.
  * A: the exact `is_prime` prompt that failed: 3 greedy, seed 1234 ×3, seeds 1–10 once each.
  * B: five short checkable prompts (`merge_intervals`, `roman_to_int`, a word problem, an arithmetic expression, the
    sky explanation): 3 greedy and seeds 1–5 each.
  * C: two tool-calling prompts through the `tools` field: 3 greedy and seeds 1–5 each.
  * D: M5's two-bug agent task through `bin/dsq4-acp` with the LOW profile, 3 fresh runs.

| | `all` (Q4) | `auto` (Splash default) |
|---|---|---|
| Greedy correct | 24 / 24 | 24 / 24 |
| Seed 1234 ×3 (`is_prime`) | 0 / 3: the same failing sample three times | 2 / 3: three different samples |
| Independent seeded samples (seeds 1–10, 1–5) correct | 42 / 45 | 43 / 45 |
| All direct requests correct | 66 / 72 | 69 / 72 |
| Tool calls: right function, valid JSON, right arguments | 16 / 16 | 16 / 16 |
| Greedy repeats identical (8 groups) | 8 of 8 | 6 of 8 (`roman_to_int`: three different answers of 316, 338 and 421 tokens; the explanation: 97, 97, 98 tokens) |
| Seed 1234 repeats identical | yes | no |
| Decode tok/s, median: code / text / tool | 128.6 / 130.1 / 72.1 | 127.2 / 128.4 / 71.1 |
| TTFT median: code / text / tool | 162 / 163 / 441 ms | 162 / 164 / 441 ms |
| Draft acceptance (accepted ÷ drafted) | 0.587 | 0.635 |
| Draft rows verified per cycle | 7.00 (every row) | 5.95 (5.80–6.32 by group) |
| Tokens per decode cycle | 5.11 | 4.77 |
| Agent task: tests pass | 3 / 3 | 3 / 3 |
| Agent task: time | 54.5, 18.9, 14.6 s | 33.9, 21.5, 13.9 s |
| Agent task: failed tool calls | 3 (`cat package.json` with no such file; a `cd`) | 1 (`cat package.json`) |
| Agent task: decode tok/s | 82, 78, 81 | 85, 72, 80 |

* **Correctness.** No difference.
  * Counted once per distinct sample, the failures are 3 of 45 against 2 of 45, the same rate within noise.
  * Greedy is 24 of 24 in both.
  * 20 of 48 seeded outputs, and 12 of 24 greedy ones, were byte-identical across the two settings.
* **Verification behaviour.**
  * `auto` verified about six of the seven draft rows per cycle, so its acceptance is higher.
  * `all` gets more tokens per cycle, and the decode rate comes out the same (`all` about 1% faster, within noise).
* **Repeatability.** Only `all` repeats exactly.
  * Under `auto`, the same greedy request on a cold cache gave three different `roman_to_int` answers.
  * `all` reproduced the failing seed-1234 sample exactly, five times across two servers. That is what makes a bad
    output reproducible for diagnosis.
  * The tool-call answers differ between repeats under both settings only by Splash's per-request call ID
    (`call_<request>_<index>`); their reasoning and token counts are identical.
* **Agent.** No measurable difference in success, time, failed commands or decode rate. The agent and Workstation
  sample at temperature 1.0 without a seed, so neither setting makes their output repeatable.

**Decision: unchanged, Q4 keeps `--verify-rows all`.**

* `auto` is not more correct: the M7 first-run gap was a single sample.
* `auto` is not faster.
* `all` has a concrete benefit `auto` lacks: temperature-0 and seeded API requests repeat exactly, and a failing
  sample can be reproduced for diagnosis.
* There is no correctness, speed or safety cost to set against it.

## 7. Regressions

### Reasoning profiles

M5's bug-fix task (two bugs, four tests) ran through `bin/dsq4-acp` with the new limits, guard and edit tool, using
`scripts/validate/profiles/agent_profiles.py`:

| Profile | Tests after | Time | Tool calls (failed) | Edit calls (rejected) | Output tokens | Reasoning chars | Effort on the wire | Limits on the wire |
|---|---|---:|---:|---:|---:|---:|---|---|
| LOW | 4 OK | 19 s | 6 (1) | 2 (0) | 951 | 889 | low, thinking on | 32,768 / 24,576 |
| HIGH | 4 OK | 46 s | 8 (1) | 2 (0) | 2,918 | 5,420 | high, thinking on | 32,768 / 24,576 |
| XHIGH | 4 OK | 39 s | 8 (2) | 2 (0) | 2,319 | 3,503 | xhigh, thinking on | 32,768 / 24,576 |
| OFF | 4 OK | 24 s | 11 (5) | 5 (3) | 1,271 | 0 | none, thinking off | 32,768 / 24,576 (budget inert) |

* **Failed calls.** At LOW, HIGH and XHIGH the failed calls were commands that failed on their own: the test run
  before the fix, a missing `pytest`, `cat package.json`.
  * Every edit used `replace` (`path, old_string, new_string`), and none was rejected.
  * OFF's three rejected edits were `replace` calls without `path`, refused by schema validation. The fourth try was
    right. M5 saw three retries at OFF with hashline too: without reasoning, Qwen4 is sloppier with either tool.
* **Separation.** No reply contained `<think>`, `<tool_call>`, `<|im_end|>`, `<function=` or `<parameter=`.
* **Identity.** Each profile kept its own `.omp-dsq4-qwen4-<effort>-agent` folder and sent exactly its own effort.
  Every agent exited, with no descendants left.
* **Guard.** No stops.

### Vision

* **Path.** M4's `code.png` (an editor screenshot, regenerated by `scripts/validate/vision/make_images.py`) was attached
  to a new HIGH Workstation chat (the profile M4 used for this check) (`scripts/validate/vision/workstation_image.py`).
* **Result.** The answer was "4500", correct. The stored image was served back byte-identical, and the turn took 10 s.

### Workstation

* **Path.** The cache-lifecycle chats are real Workstation chats through the service API: four new LOW chats and
  three follow-ups.
* **Results.**
  * Every turn answered, in 12–18 s.
  * Chat 1 ran a normal file write and a `python3` check.
  * Its workspace holds only Q4's `.omp-dsq4-qwen4-low-*` and `.dsq4-*` folders, and its agent configuration carries
    `maxTokens: 32768` and `thinking_token_budget: 24576`.
  * Nothing in the chat folder refers to production DwarfStar.

### Zed

* **Path.** A real Zed window on a one-file workspace (`mathy.py`), a new `Q4 · Qwen4-35B-A3B LOW` thread, typed by
  hand: add `double(x)` and run a one-line `python3` check.
* **Result.** Correct: `double` was added, the existing functions kept, and the check printed 42.
  * The session ran on the LOW profile, with three tool calls (`bash`, `edit`, `bash`) and none failed.
  * The edit call's arguments were `path`, `old_string`, `new_string`, `replace_all`: the replace tool, as pinned.
  * The workspace's agent configuration carries `maxTokens: 32768` and `thinking_token_budget: 24576`.
  * Its agent state lives only in `.omp-dsq4-qwen4-low-agent`, and nothing in the session refers to production
    DwarfStar.
  * The guard did not fire. The agent exited when the Zed window closed.

## 8. Production integrity and final state

* **Production.** A snapshot after M7 compared with the post-M5 production baseline is identical
  (`scripts/validate/production_integrity.py`):
  * production HEAD `7645db7`;
  * the installed app, data, runtimes and the global Oh My Pi unchanged;
  * the seven production Zed entries byte-identical;
  * no Q4 name inside production's roots, and no global Splash folders.
* **Production's own guard.** Run read-only against the real process table, it finds no heavyweight process and would
  not refuse a production start.
* **Cleanup.**
  * The model and Workstation service are stopped, and nothing listens on 8130, 8138 or 8139.
  * No `.partial` files remain.
  * The synthetic chats are deleted and the chat trash emptied, as both were empty before M7.
  * The four test-induced lines in `state/output-guard.jsonl` were moved to the evidence folder, so the doctor's guard
    count starts at zero.
  * The M7 scratch workspaces were archived without caches and model databases, then removed.

