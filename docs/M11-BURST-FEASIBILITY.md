# M11: Burst Speculative Editing feasibility

Date: 2026-12-08. Evidence lives in `~/AI/DwarfStar-Q4/Manifests/evidence/m11/`, which is never in Git.

**Result: class C (substantial engine/kernel work) and NOT WORTH IT for Q4.** No prototype was built, no Splash file
changed, nothing was migrated. The canonical runtime, model, draft, profiles and Zed entries are byte-identical.

## 0. The M10 "43K-token turn"

M10's Task B second turn was 9 model requests, not one: 9,170 / 13,261 / 11,638 / 5,713 / 334 / 1,330 / 202 / 109 /
1,461 output tokens, 43,218 in all. The largest single request was **13,261**. All 16 requests of that run carried
`max_completion_tokens: 32768` and `thinking_token_budget: 24576` (Q4's wire receipts). No reliability regression.

## 1. Baseline

Q4 `76d9d8c`, clean; app 0.1.0 (`76d9d8c`); production identical to the post-M5 baseline; Splash `cfffd2a`, engine
`2828572a…358f`, `splash.metallib` `ace0a764…4224`, `host-step.metallib` `dc7d6916…967d`, adapter `23c3f575…a406`; OMP
18.4.5 CLI `84a0ffcb…5bf2`, 0 changed files; edit mode `replace`; history policy `stable` (M10: 97-98% reuse); doctor
41 ready, 1 deferred; 541 GiB free; nothing listening.

## 2. The reference, pinned

| | |
|---|---|
| Repository | `github.com/Dankpaws/DankAttn` (a from-scratch Metal 4 engine, Objective-C++/MSL, OpenAI-compatible front end) |
| Revision studied | `60bc02f49e21f12ecaf59deae0ccf8db6e522ff7` (main, 2026-12-08) |
| License | MIT |
| Burst commits | `9924e64` (2026-12-06, "Burst Speculative Editing, group MTP speculation, and 2D multi-hole infill"); PR #4 `7c814f5` (merged 2026-12-07: `1b3954a` working-set EMA gate, `hist_rate` reset, token cache, burst telemetry; `7640bb9` tests) |
| Files | `engine/core/burst_edit.h` (478 lines: index, cursor, controller), `engine/step.inc` (the burst branch of the decode loop, checkpoint/rollback), `engine/serve.inc` (per-request setup, stats), `server/engine_frontend.py` (`prediction` / `speculate_buffers` parsing), `tests/test_burst_edit.cpp` |
| Published benchmarks | none in the repository; the 1.9-3.1x and 914 tok/s figures circulate only in secondary write-ups |

A read-only clone is kept at `~/AI/DwarfStar-Q4/Sources/dankattn-reference` for this study; nothing from it is in Q4.

## 3. The algorithm, from source

Request → candidate text → match → burst or normal round → accept/rollback → cursor:

* **Candidate text.** Two sources, both token buffers: (1) the request's own token history, prompt included
  (`hist_idx`, rebuilt incrementally every round: any file the model read earlier is a candidate), and (2) an explicit
  per-request buffer from OpenAI's `prediction: {type: "content", content}` or DankAttn's `speculate_buffers` (several
  files, separated by a sentinel; under a JSON `response_format` it also indexes a JSON-escaped view). Automatic
  selection from history needs no client support.
* **Matching.** A flat 3-gram hash index (512K buckets, 64 candidates a bucket) finds the longest backward match (up to
  64 tokens) of the output's tail. A **forward cursor** remembers where the last accepted copy ended; candidates within
  512 tokens after it get +16 effective length, so after an edited hunk the match re-locks on the next unchanged line
  rather than identical boilerplate elsewhere.
* **Normal rounds compose with DFlash2.** Each draft position takes DFlash2's token or the lookup's, whichever has the
  higher estimated acceptance (DFlash2's selector probability against an EMA rate per match-length bucket); the chain
  may run past the draft with lookup tokens while the running probability stays above `PMIN` (0.15).
* **Burst.** When the lookup is locked (a streak of accepted copied tokens: 16 for history, 4 with a `prediction`, and
  a match of 6-8+ tokens), it fires a **burst**: one forward pass over the anchor plus up to `rows-1` candidate tokens
  (16-256 rows, `SROWS = 256`) through the **prefill path** with per-row logits (~0.45 ms/row on an M5, "bit-identical
  to decode"), then accepts the longest prefix where the target's token equals the candidate.
* **Burst length (AIMD).** Starts at 32; after a fully accepted burst 32 → 64 → 96, then 128 after three consecutive
  clean bursts, then 256 after five; a partial accept of 8+ tokens keeps the cursor at the edit boundary and steps to
  24-64; a bad burst resets to 24/32 with a cooldown of 1-3 rounds.
* **Rollback.** Before a burst the engine snapshots the whole target state (KV positions, recurrent/conv state, PLE
  state) into a pooled checkpoint blob. A partial accept restores it and **re-feeds** the accepted prefix in a second
  pass (it warns if the re-feed disagrees, "exactness broken"). DFlash2 is resynchronized either way.
* **Divergence gate.** Per-bucket acceptance EMAs (0.9 decay); entry requires rate ≥ 0.45-0.50 and a long enough
  streak; bad bursts set a cooldown; working-set buffers use a stricter entry (PR #4). Novel text never builds a streak,
  so it stays on normal DFlash2 rounds.
* **Sampling/RNG.** Sampled tokens come from a counter-based RNG keyed by (seed, position), so a position draws the same
  token whatever was rejected before it; burst acceptance compares the sampled token there with the candidate.
* **Disabled** under constrained decoding (`exact_hook`: grammar/structured outputs).
* **State leak (fixed in PR #4).** `reset_request()` did not reset the history rates, so identical greedy requests
  varied; now every request starts from the same rates.
* **What needs engine/kernel support:** per-row logits from a prefill-shaped pass mid-decode, a full state
  snapshot/restore (including recurrent state) per burst, and a re-feed pass. The index, cursor and controller are
  plain host code.

## 4. Splash 1.7.7-m1 against Burst's primitives

| Burst needs | Splash 1.7.7-m1 | Status |
|---|---|---|
| History lookup over the request's tokens | `LookupIndex` (suffix automaton over prompt + output, longest match up to 64, minimum 3), `LookupAcceptance` (fitted table + online counts, greedy and sampled apart) | **present** |
| Lookup tokens beside DFlash2 in one cycle | `proposeLookup`: a lookup chain of up to 15 tokens joins the draft tree; rows chosen by expected tokens per cost | **present** (the equivalent of DankAttn's normal rounds) |
| Multi-row target verification | decode cycles verify up to **16 rows** (`SPLASH_TARGET_VERIFY_ROWS`), compiled into 26 runtime files: GDN, sampling, draft attention, block-indexer kernels, arenas, cost tables | present, **fixed at 16** |
| 32-256-row verify with per-row logits mid-decode | prefill passes return the last row's logits; no per-row-logits prefill verify | **missing** |
| Snapshot/restore of the target's recurrent state mid-request | states are captured at cache pages for prefix reuse; no mid-decode rollback of a long verified span | **missing** |
| Re-feed after a partial burst | none | **missing** |
| Forward cursor, AIMD sizing, EMA gate | none (Splash's lookup takes the latest occurrence) | missing, host-only |
| OpenAI `prediction` field | not accepted | missing, server + engine plumbing |
| Burst statistics | lookup outcomes feed `LookupAcceptance` internally; not exposed in `/status` | partial |
| Counter-based sampling by position | rejection sampling on verify rows, seeded per position | present |

**Classification: C.** The part of Burst that is not already in Splash is exactly the engine part: a variable
32-256-row verify through a per-row-logits prefill pass, plus mid-decode recurrent-state snapshot, restore and re-feed,
on a runtime whose verify width is a compile-time constant woven through its kernels. Per the M11 gate, Splash was not
modified and no prototype was built.

## 5. What Q4 actually generates (`burst/edit_corpus.py`)

62 recorded OMP sessions from M7-M10 (MLX target, replace edit mode; OpenCode, hashline and IQ3 sessions excluded),
528,457 output tokens. Each output segment was matched token by token (Qwen4 tokenizer) against everything earlier in
its session (prompt, tool results as OMP returned them, earlier output): a copied run is a stretch that occurred
contiguously before, 3 tokens or more. Counts only; no reasoning text kept.

| Segment | Share of output | Copied | In runs ≥ 16 | In runs ≥ 32 | Median size |
|---|---|---|---|---|---|
| Reasoning | 82.7% | 57.0% | 10.5% | 5.4% | 38 tokens |
| Reply text | 6.6% | 52.4% | 4.0% | 1.3% | 46 |
| bash commands | 3.4% | 66.8% | 41.3% | 23.5% | 43 |
| replace `new_string` | 4.4% | 87.3% | 49.4% | 29.0% | 52 |
| replace `old_string` | 1.7% | 98.5% | 87.1% | 67.1% | 28 |
| write `content` | 1.2% | 68.4% | 55.0% | 44.5% | 237 |

* Replace calls: **240** (0 failed in this corpus); `old_string` median **28** tokens (mean 38, p90 64, max 265);
  `new_string` median **52** (mean 96, p90 230, max 1,068); 59.5% of `new_string` is `old_string`'s own text.
* Copied runs in `old_string`, by length: < 8: 74 runs; 8-16: 67; 16-32: 78; 32-64: 71; 64-128: 20; 128+: 6.
* Whole-file writes: **20** (8% of edit calls), median 237 tokens.
* All output in copied runs: ≥ 3 tokens 59.2%, ≥ 8 26.3%, ≥ 16 **14.6%**, ≥ 32 **8.3%**, ≥ 64 4.0%, ≥ 128 1.4%.

**Coverage.** Burst starts at 16 rows (24 from history), and runs under 16 tokens are already Splash's lookup's
territory. The output Burst could add anything to is the 8-15% in runs of 16-32+ tokens, of which edit arguments are
2.9% of all output (replace 2.4%, writes 0.5%), reasoning 4.4% and bash 0.8%. Even if every such token became free, the
ceiling is a cut of about 8-15% of generation time, before subtracting what Splash's 16-row lookup already saves on
those same spans, and far less of agent wall time (prefill, tools and test runs).

## 6. Replace versus whole-file (`burst/edit_economics.py`, canonical runtime, greedy, 3 runs each)

The same one-line change (a constant) in deterministic modules of 98, 301 and 805 lines, the file already in the
conversation as OMP's read shows it, LOW, the agent's limits:

| | replace (98 / 301 / 805 lines) | whole-file rewrite |
|---|---|---|
| Output tokens | 63 / 64 / 64 | 1,028 / 3,253 / 8,746 |
| Wall time | 0.9 / 0.8 / 1.0 s | 7.2 / 24.4 / 68 s |
| Decode | 66-85 tok/s, 3.3-3.9 tok/cycle | 128-148 tok/s, 6.8-7.1 tok/cycle |
| Correct file | 9/9 exact | 0/9 exact: every one dropped the final newline (OMP's numbered read view does not show it); otherwise identical |
| Next request's new tokens | 7-32 | 15-24 |
| Context added to history | ~64 tokens | 1-9K tokens |

Splash's existing lookup already nearly doubles throughput on copied text (6.8-7.1 tokens per cycle against 3.3-3.9).
Even granting Burst DankAttn's best reported factor on top, an 805-line rewrite would take about 23 s against
replace's 1 s, and adds 9K tokens of history. Whole-file + Burst cannot beat replace; replace stays.

## 7. Questions the gate leaves unanswered

The prototype phase (isolated build on port 8230, output equivalence, direct copy-heavy benchmarks, the negative
control, state-leak and sampling tests, real OMP replace activation, agent tasks A-C, reasoning, guard, prefix and
memory interaction, vision) was not run: it depends on an experimental runtime the class-C gate forbids. The
short-burst question is answered by the source and the corpus: 8- and 16-row bursts are what Splash's lookup cycles
already are, and 32-row bursts would need the engine change.

## 8. Upstreamability

A Splash-shaped version would be: OpenAI `prediction` accepted by the server and handed to the engine as an extra
lookup buffer (small, generic, upstreamable on its own), plus a variable-width "chain verify" pass with recurrent-state
rollback (large, touches the decode kernels' fixed 16-row geometry, GDN state handling and the cost model). The first
part alone would not reach the 20% bar on Q4's output (section 5).

## 9. Recommendation

**NOT WORTH IT.** On Q4, 83% of generated tokens are reasoning, edit arguments are 7%, and replace calls are short
(median 28 + 52 tokens); runs long enough for a burst are 8-15% of output and already partly covered by Splash's own
prompt lookup. The engine work Burst needs is substantial and Q4-specific in effect. No short-burst work is needed:
short spans are what Splash already does.

The one concrete finding to act on is unrelated to speed: whole-file rewrites by OMP lose the file's final newline.
