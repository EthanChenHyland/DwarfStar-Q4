# M5: reasoning profiles

Date: 2026-12-06. The evidence is in `~/AI/DwarfStar-Q4/Manifests/evidence/m5/`, which is never part of Git:

* every direct request's answer and counts;
* each agent run's ACP events and Splash lines, and the archived workspaces;
* the Zed settings before and after;
* production snapshots.

No reasoning text is reproduced; only counts. Nothing was tuned: the model, draft, runtime, 128K context, quantization,
cache and kernels are unchanged.

## What the pinned Splash and Qwen4 support (traced, then confirmed live)

* **Template.** Qwen4's template accepts `reasoning_effort` in `xhigh`, `high`, `low` and `off`, and refuses anything
  else. With no effort it uses `high`.
* **Splash's probe.** At start Splash renders every effort it knows (`none`, `minimal`, `low`, `medium`, `high`,
  `xhigh`, `max`) through the template and reports the distinct ones. Live `/v1/models` reports `efforts: low, high,
  xhigh` and `default: high`; `none`/`off` turns thinking off.
* **Aliases.** `server/chat_templates.py` maps `medium → high`, `minimal → low` and `max → xhigh`. Requests with those
  names are accepted, but render as the effort they alias. **There is no intermediate effort**, so `medium` is not
  offered.
* **What the effort changes.** The template writes "Reasoning effort is set to {effort}." into the first system message.
  `off` also closes the think block in the generation prompt. So an effort changes the prompt text, not just sampling.
  The cache cannot be shared across profiles past the first few tokens, and earlier turns render unchanged.
* **Reasoning output.** Reasoning comes back separately: `reasoning_content`, plus
  `usage.completion_tokens_details.reasoning_tokens`. OFF produced none in every test.
* **Tools and images.** Reasoning works with tools at every level: arguments stay clean and no tags leak. It also works
  with images.

## The four profiles (`config/profiles.json`)

| Profile | Effort sent | Zed entry |
|---|---|---|
| `qwen4-off` | `reasoning_effort: none`, `enable_thinking: false` | `Q4 · Qwen4-35B-A3B OFF` |
| `qwen4-low` (**default**) | `reasoning_effort: low`, `enable_thinking: true` | `Q4 · Qwen4-35B-A3B LOW` |
| `qwen4-high` | `reasoning_effort: high`, `enable_thinking: true` | `Q4 · Qwen4-35B-A3B HIGH` |
| `qwen4-xhigh` | `reasoning_effort: xhigh`, `enable_thinking: true` | `Q4 · Qwen4-35B-A3B XHIGH` |

* A profile is a model plus an effort; the catalog refuses anything else in it.
* Every profile serves the same target, draft, runtime, 128K context, image input and tools.
* `instance.profile_problems` checks the generated provider files: once the effort lines are removed, all four must be
  identical. The doctor reports any difference as an error.
* Each profile keeps its own agent state (`.omp-dsq4-qwen4-<effort>-agent`).

## Direct tests (greedy, each profile's own request shape; `scripts/validate/profiles/direct_profiles.py`)

The prompts:

* A: 17 × 23;
* B: `fib(n)`;
* C: the bat-and-ball question (expects $0.05);
* D: a tool round trip;
* E: "what is above the square?" on the M4 shapes image.

All 20 were correct, with no tag leaks, 0 rejected calls, and clean tool arguments at every level.

| | OFF | LOW | HIGH | XHIGH |
|---|---:|---:|---:|---:|
| Correct | 5/5 | 5/5 | 5/5 | 5/5 |
| Reasoning characters (A, B, C, E) | 0, 0, 0, 0 | 3, 25, 22, 241 | 14, 278, 143, 739 | 14, 669, 143, 753 |
| Reasoning tokens (A, B, C, E) | 0, 0, 0, 0 | 3, 6, 10, 53 | 12, 68, 66, 192 | 12, 194, 66, 201 |
| Output tokens, all five | 163 | 225 | 506 | 659 |
| Wall time, all five | 3.1 s | 3.6 s | 6.6 s | 7.2 s |
| Median TTFT | 0.20 s | 0.20 s | 0.20 s | 0.20 s |
| Decode (outputs ≥ 20 tokens) | 112 tok/s | 94 tok/s | 100 tok/s | 102 tok/s |
| Draft acceptance | 51.7% | 45.9% | 44.7% | 54.3% |
| Peak device memory | 21.9 GiB | 21.9 GiB | 22.0 GiB | 22.2 GiB |

On the tool turn, OFF had no reasoning in either step, LOW reasoned only on the final answer, and HIGH and XHIGH
reasoned on the call. All of them returned "…alpha is 42". The image answer was "green triangle" at every level.

## Agent tests (Q4's agent via `bin/dsq4-acp --profile qwen4-<effort>`, a fresh synthetic project each; `scripts/validate/profiles/agent_profiles.py`)

* **Bug fix:** `stats.py`, where `median` returns one element for even lengths and `moving_average` is off by one.
* **Feature:** implement `parse_duration` ("1h 5m 3s") from 4 tests, including descending-unit and invalid-input
  rules.

| | OFF | LOW | HIGH | XHIGH |
|---|---|---|---|---|
| Bug fix: result | ✓ both bugs | ✓ both bugs | ✓ both bugs | ✓ both bugs |
| Elapsed time | 25.2 s | 32.4 s | 35.1 s | 69.7 s |
| Tool calls / failed | 10 / 4 | 6 / 1 | 7 / 1 | 9 / 2 |
| Output tokens / reasoning characters | 1,125 / 0 | 1,636 / 2,495 | 1,620 / 2,093 | 4,661 / 10,359 |
| Feature: result | ✓ | ✓ | ✓ | ✓ |
| Elapsed time | 21.9 s | 29.6 s | **98.2 s** | 69.5 s |
| Tool calls / failed | 7 / 2 | 5 / 0 | 5 / 0 | 7 / 1 |
| Output tokens / reasoning characters | 1,392 / 0 | 1,465 / 2,042 | 7,460 / **20,972** | 4,608 / 9,037 |
| Both tasks: elapsed time | 47 s | **62 s** | 133 s | 139 s |
| Edit-format retries (both tasks) | 3 | **0** | 0 | 2 |
| Decode (mean) | 86–91 tok/s | 75–79 tok/s | 73–82 tok/s | 73–77 tok/s |
| Draft acceptance | 46–51% | 37–43% | 42–46% | 41–43% |

* **"Failed" calls.** Test runs exiting non-zero for real reasons (failing tests; pytest not installed), plus edits that
  Oh My Pi's hashline editor refused for format ("No hashline sections found…"). The agent fixed each on the next try.
  Splash rejected no call (0 invalid arguments, 0 cut).
* **Quality.** No profile changed the tests. The four `parse_duration` implementations behave identically on eight
  further cases. Every final explanation was correct; XHIGH's were the most thorough.

## Behavior and the default

* **OFF:** fastest. Correct here, but it slips on the edit tool's format (3 retries in 2 tasks). Good for simple, explicit
  edits.
* **LOW:** as correct as every other level on these tasks, about half HIGH's time, and no format slips. **The
  default.**
* **HIGH:** correct, but it can over-think small tasks (21K reasoning characters and 98 s on a simple feature). Keep it
  for hard debugging.
* **XHIGH:** correct and the most thorough explanations, but the slowest and most expensive in tokens. These small tasks
  give it no advantage, so its value on genuinely hard problems is unproven.

`config/profiles.json` sets `default: qwen4-low`, and records why. A user's own saved selection is kept.

## Workstation, Zed, sessions

* **Workstation.**
  * The Run view shows OFF, LOW, HIGH and XHIGH, with one line for the selected level; the default is marked
    "Default.".
  * The sidebar, the status line, the agent launcher and the Zed hint all name the selected level, and update at once.
  * Chats keep their profile; the header shows it.
  * Stale text ("Text only…", "vision disabled") was corrected.
* **Zed.** Before: `Q4 · Qwen4-35B-A3B HIGH` (SHA-256 `fbff3273066…`). After: the four entries above (`293d5f5e0d7…`).
  * The 7 production entries and every other setting are digest-identical.
  * Production's own check passes on the real file, and its generator keeps all four Q4 entries.
  * No stale names.
* **Sessions.**
  * Each profile's sessions live in its own `.omp-dsq4-qwen4-<effort>-agent` folder, and the session file records
    `thinking_level_change: <effort>`.
  * Opening a LOW session from the HIGH launcher returns "ACP session not found". Nothing is reinterpreted, and the LOW
    session file is unchanged.
  * A Workstation chat always continues with its own profile.
  * Nothing is written to production session namespaces.

## Production

* Identical to the post-M3.5 baseline. The only change in the shared Zed file is Q4's own entries.
* HEAD `7645db7`; app, data, runtimes and global Oh My Pi unchanged.
* 0 production files changed since the M5 start; no Q4 file in production roots.
* New baseline: `evidence/m5/production-baseline-post-m5`.

## Limitations

* Two small agent tasks and five short prompts are evidence for a default, not a benchmark. XHIGH's value on hard
  problems is unmeasured.
* Peak device memory reached 25.0 GiB after ten agent sessions (KV and cached states retained), against 22.0 GiB in M4.
  It is well inside the 50.8 GiB budget, and M6 characterizes it.
* Switching a conversation's profile starts a new agent session; the effort is part of the system prompt.
