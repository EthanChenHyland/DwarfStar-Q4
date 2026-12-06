# M3: tokenizer, chat and tool fidelity, and the first real Q4 agent turns

Date: 2026-12-06. The evidence (raw outputs, the agent session's ACP events, Splash's per-request lines, the Workstation
chat records, the Zed dry run and the production snapshots) is in `~/AI/DwarfStar-Q4/Manifests/evidence/m3*`. That folder
is never part of Git. No reasoning text is reproduced here; only counts.

## Tokenizer and chat template

* **Environment:** `~/AI/DwarfStar-Q4/Tools/tokenizer-venv` (Python 3.12.14, tiktoken 0.14.0, transformers 5.15.1,
  tokenizers 0.22.2). It is Q4-only; nothing was installed into the system, production or global site-packages.
* **Reference:** Qwen's official `Qwen4Tokenizer` and `Qwen4ChatEncoder` from `Qwen/Qwen4-35B-A3B` @ `849378c`, loaded
  directly from the pinned files. Transformers' remote-code loader is not used, because its import scan demands
  `xgrammar`, which is optional for the reference.
* **Comparison:** 12 cases (`scripts/validate/fidelity/cases.json`):
  * plain, reasoning off, multi-turn with and without reasoning history, a developer message, literal `<think>` text;
  * a tool declaration, a tool call, tool-result continuations;
  * control-looking text in a user message, a tool argument and a tool result.

  Splash's generation path (`Frontend._prepare_prompt` and `_render_prompt`) produces **identical token IDs** in all 12
  cases. Live `count_tokens` agrees.
* **Control tokens:** text such as `<|im_end|>`, `<tool_call>` or `<think>` written by a user, a tool argument or a tool
  result stays text. The only control tokens are the template's framing. Splash's raw `/tokenize` endpoint does not quote
  its input; it is a debugging aid, not the generation path.

## Prefix reuse (the M2 "64 of 89")

Splash resumes Qwen4's recurrent (GDN) state only at whole 32-token pages. The reply's stop token is counted in the
output but not kept. So a follow-up resumes from the last whole page of prompt + output − 1, or from the last whole page
before the first token the client changed (`server_metrics.expected_reuse`). M2's follow-up: 45 + 44 − 1 = 88, so 64.
That is correct behavior.

Over the 15 requests of the agent session below, every reuse matched this rule:

| Request | Previous prompt + output | Cached | Why |
|---|---:|---:|---|
| 2 | 2,507 + 85 = 2,592 | 2,560 | 2,592 is a whole page, but only 2,591 tokens are kept |
| 3–9, 11–15 | — | the rule's value | ordinary follow-ups |
| 10 (first request of the follow-up turn) | 6,775 + 150 = 6,925 | 4,832 | At this request Oh My Pi elided an old `read` result from its history (`prunedAt`). That result began just after request 3's reply (≈4,837), so the prompt changed there; it even shrank to 6,810. Splash resumed at the last page before the change. |

## Direct tool calls (before any agent)

Against the live model (`scripts/validate/fidelity/tool_roundtrip.py`):

* `auto`, `required` and named `tool_choice`;
* byte-exact arguments (quotes, `&`, HTML, embedded JSON, backslashes, double spaces);
* reasoning `low` with a tool;
* reasoning `high` with parallel tools.

All passed, with correct final answers from the tool results and no leaked tags. Rejected calls: 0.

Without a model, `scripts/validate/fidelity/splash_tool_parse.py` renders calls through Splash's own template and reads
them back with Splash's own `StreamingToolCallProjector`, whole and streamed 1 or 3 characters at a time. Five cases come
back byte-identical, one of them with a literal `</parameter>` inside a value.

## Agent configuration (audited from the launcher's own plan)

`scripts/validate/agent_config_audit.py` (also a unit test) reads `dsq4.agent.launch_plan(..., create=False)`:

| | |
|---|---|
| Endpoint / model | `http://127.0.0.1:8130/v1`, `dsq4-local/qwen4-35b-a3b`, context 131,072, text input only while Splash serves `--language-only` |
| Reasoning | `high` (profile `qwen4-high`) |
| Agent | Q4's own Oh My Pi 18.4.5 copy (`~/AI/DwarfStar-Q4/Tools/omp`), never the global install |
| State | `<workspace>/.omp-dsq4-qwen4-high-agent`, temp `<workspace>/.dsq4-qwen4-high-tmp`; logs, journal and metrics under Q4's roots |
| Approval | Workspace Auto (`safe_auto`): `--approval-mode yolo` inside the seatbelt sandbox with the workspace guard, policy `workspace-safe-v1` |
| Sandbox | Every production DwarfStar root denied for read and write. Production's ports (8030–8032, 8038, 8039) and Q4's service port 8138 are denied to the agent. |

Two agent-configuration faults were found and fixed before the first turn. Neither was a model, runtime or Splash
problem:

* The preflight's model check accepted only file assets. It now also accepts a directory carrying acquisition's
  `DSQ4-COMPLETE.json` (`preflight.model_assets_present`).
* The capability inventory now runs before the preflight. On a fresh installation, `capabilities.json` did not exist yet.

## The first real agent session

The scratch project (`~/AI/DwarfStar-Q4/Scratch/m3-agent-task`, since archived) was a small palindrome module.
`normalize` kept everything except spaces. Before the session: `Ran 4 tests … FAILED (failures=1)`.

The session ran through `bin/dsq4-acp --profile qwen4-high` (`scripts/validate/m3_agent_task.py`): one ACP session,
`01a24d78-2202-77d3-b0ec-9125aaff1eb8`, with two turns.

**Turn 1:** "The tests in this project are failing. Find the bug, fix it, and verify the tests pass."

It made 9 tool calls:

* 2 file listings;
* 3 reads (source, tests, then the fix);
* 3 test runs. The `pytest` run exited non-zero because pytest is not installed. The first `unittest` run exited
  non-zero on the real failure. The last run passed.
* 1 edit: line 6 changed to `if ch.isalnum()`.

It stopped with `end_turn` after 29.0 s. Its answer named the bug (only spaces were stripped) and the fix.

| Turn 1 | |
|---|---:|
| Model requests | 9 |
| Input / new / cached tokens | 48,081 / 5,969 / 42,112 |
| Output tokens / reasoning characters | 1,111 / 1,433 |
| Decode | 77.9 tok/s mean (62.5–99.1), 3.79 tokens per verify cycle |
| TTFT | 1.16 s mean |

**Turn 2:** "Add one edge-case test for mixed capitalization and make sure everything still passes."

It made 5 tool calls: read, edit, read, write and one test run. Its first edit left an earlier test's assertions
orphaned. It saw this on re-reading and rewrote the file whole. All six original assertions were kept, and
`test_mixed_capitalization` was added. It stopped with `end_turn` after 18.0 s.

| Turn 2 | |
|---|---:|
| Model requests | 6 |
| Input / new / cached tokens | 45,925 / 3,013 / 42,912 |
| Output tokens / reasoning characters | 914 / 1,277 |
| Decode | 81.4 tok/s mean (61.6–103.2), 3.98 tokens per verify cycle |
| TTFT | 0.87 s mean |

**Over both turns:**

* after: `Ran 5 tests … OK`;
* draft acceptance 39.6% (1,477 of 3,731 drafted);
* rejected or malformed tool calls 0, retries 0, permission prompts 0 (Workspace Auto);
* the agent exited 0 and left no child processes.

## Session persistence

* The session is stored only at
  `<workspace>/.omp-dsq4-qwen4-high-agent/sessions/<folder>/<time>_01a24d78-….jsonl`.
* Q4's `shared_sessions.session_files` finds it.
* Production's own discovery code (unmodified, run read-only against temporary roots) finds nothing.
* The workspace holds no `.omp-dwarfstar-*` or `.dwarfstar-*` state.
* Reopening through Q4's launcher (`session/load`) replayed both user turns and all 14 tool calls. A tool-free
  question was then answered correctly from that history.

## Q4 Workstation chat

Through the Workstation service's own HTTP API (`dsq4 serve`, 127.0.0.1:8138; `scripts/validate/m3_workstation_chat.py`):

1. A new chat with profile `qwen4-high` asked the agent to create and run `greet.py`. It took 2 tool calls (edit,
   execute) and 13.1 s.
2. The chat record (`<Q4 data>/chats/<id>/chat.json`), its workspace and its agent session all stayed under Q4's data
   root.
3. The service was stopped and started again. The chat was listed, and a second message resumed the **same** agent
   session with no "could not resume" notice.
4. The synthetic chat was then deleted, and Q4's chat trash (holding only that chat) was emptied.

## Repeatable tests (no model loaded)

`tests/test_fidelity.py` (12 tests) covers:

* the token-ID fixture (`tests/fixtures/qwen4-prompt-tokens.json`, synthetic text) against the official reference and
  against Splash's generation path;
* control-token framing;
* Splash's tool-call parsing round trip;
* the prefix-reuse rule against the measured session;
* the agent's effective configuration, in fresh temporary roots;
* the preflight's directory assets.

Checks that need the tokenizer environment or the packaged runtime run in their own interpreter (`-I -B`, temporary
HOME), and skip where those are not installed.

## Zed (prepared, not applied)

The real settings file was copied to a temporary folder. Q4's generator, then production's own generator, ran on the
copy:

* production's 7 entries were unchanged;
* Q4's entry was unchanged after production's run;
* `zed.check` on the copy passed.

The real Zed settings were never written (SHA-256 `69e1430573f0…` before and after). The entry:

```json
"Q4 · Qwen4-35B-A3B HIGH": {"type": "custom", "command": "<Q4 checkout>/bin/dsq4-acp", "args": ["--profile", "qwen4-high"],
                            "env": {}, "default_config_options": {"thinking": "high"}}
```

## Production integrity

After M3, `production_integrity.py compare` against the snapshot taken before M2 shows production identical:

* HEAD `7645db7`, the checkout, the installed app, data, runtimes, the global Oh My Pi install, Zed settings, assets,
  caches and logs;
* no Q4-named file inside production roots, and no global Splash folder;
* `changed-since` the M3 start and the M3 resume markers: 0 files;
* production's guard finds no runtime and would allow a start.

## Not done in M3 (by design)

Real Zed settings, vision, telemetry beyond request metrics, long-context or 1M-context work, performance tuning,
quantization changes and Splash patches.
