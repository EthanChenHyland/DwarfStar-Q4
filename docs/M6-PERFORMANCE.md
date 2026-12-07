# M6: performance, prefill, memory, context and real workloads (measurement only)

Date: 2026-12-06. The evidence is in `~/AI/DwarfStar-Q4/Manifests/evidence/m6/`, which is never part of Git:

* every request's numbers, with per-second memory samples;
* the agent runs' ACP events (compressed) and archived workspaces;
* production snapshots.

**Nothing was tuned:** not the model, draft, verify rows, quantization, kernels, cache policy, context implementation or
default profile. Splash was not patched.

* **Setup.** Default profile `qwen4-low` (reasoning effort low), greedy, one request at a time, vision enabled. Splash
  1.7.7-m1, MLX 4-bit target, RadixArk DFlash2 draft, M1 Max 64 GiB.
* **Background.** The user's open M4 Zed thread kept one idle Q4 agent process alive throughout (about 1.1 GiB of host
  memory, no GPU memory).

## Cold prefill and the context ladder (`scripts/validate/perf/prefill.py`)

* **Prompts.** Each size is its own deterministic document: numbered entries of dictionary words, numbers and dates,
  non-repetitive, seeded by the size. Two locker-code needles sit at 35% and 70% depth.
* **Cold.** Each cold request asks for the first needle. Different seeds mean no cached prefix beyond the template's
  first few tokens.
* **Follow-up.** It resends the conversation and asks for the second needle.
* **Timing.** Prefill time and tokens come from Splash's own `/status` (`model_timing.prefill`); TTFT comes from
  Splash's request line.
* **Memory.** The memory governor's accounts, KV pages, SSD spill and system pressure were sampled every second.

| Prompt tokens | Served context | Correct | Prefill | Cold TTFT | Peak device memory | KV | SSD spill | Decode (answer) |
|---:|---:|---|---:|---:|---:|---:|---|---:|
| 7,710 | 128K | ✓ | 687 tok/s | 11.6 s | 21.5 GiB | 0.09 GiB | none | 92 tok/s |
| 32,639 | 128K | ✓ | 602 tok/s | 54.5 s | 21.9 GiB | 0.43 GiB | none | 107 tok/s |
| 65,281 | 128K | ✓ | 562 tok/s | 116.6 s | 22.7 GiB | 1.10 GiB | none | 105 tok/s |
| 127,543 | 128K | ✓ | 528 tok/s | 241.9 s | 24.1 GiB* | 2.45 GiB* | none | 100 tok/s |
| 255,148 | 256K | ✓ | 466 tok/s | 548.8 s | 24.1 GiB | 2.70 GiB | none | 90 tok/s |
| 510,454 | 512K | ✓ | 404 tok/s | 1,265.7 s | 26.7 GiB | 5.31 GiB | none | 75 tok/s |
| 996,783 | 1M | ✓ | 367 tok/s | 2,723.4 s | 31.7 GiB | 10.28 GiB | none | 73 tok/s |

\* The 8K–128K runs shared one server, so the 128K row includes the smaller prompts' cached KV. Each larger size had a
fresh server.

* **Pressure.** System pressure stayed "normal" at every size. At 1M the host always had at least 20 GiB free.
* **Scaling.** Prefill slows by about 12% per doubling: no cliff, no spill and no degradation. KV costs about 11 KB per
  token (about 10.3 GiB at 1M).
* **How sizes above 128K were run.** `scripts/validate/perf/measure_serve.py` starts Splash through Q4's own steps (pin
  verification, other-model exclusion, admission, the admission lock and the server ledger), changing only
  `--max-context`. The catalog and generated configuration were never changed; the doctor confirmed afterwards that
  generated configuration matches the catalog.
  * Splash serves Qwen4's native 1,048,576-token window without YaRN.
  * Q4's admission estimate is the catalog's 128K estimate, so for larger contexts Splash's own memory governor did the
    real budgeting.

**Escalation.** No stop condition was ever met: Splash accepted every context, memory was far from the 50.8 GiB hard
budget, and there was no SSD churn, no runaway TTFT and no loss of correctness. Cold TTFT grows close to linearly:
4 minutes at 128K, 9 at 256K, 21 at 512K and 45 at 1M. That is impractical as an interactive cold start beyond about
256K.

## Prefix reuse (follow-up turns)

| Size | Follow-up prompt | Reused | Re-prefilled | TTFT | Correct |
|---:|---:|---:|---:|---:|---|
| 32K | 32,678 | 32,608 | 70 | 0.2 s | ✓ |
| 128K | 127,583 | 127,520 | 63 | 0.2 s | ✓ |
| 256K | 255,187 | 255,136 | 51 | 0.2 s | ✓ |
| 512K | 510,493 | 510,432 | 61 | 0.3 s | ✓ |
| 1M | 996,822 | 996,768 | 54 | 0.3 s | ✓ |

* Every reuse is exactly the last whole 32-token page before the first changed token. The follow-up resends the
  answer without its reasoning, so the prompt changes where the reply begins.
* The M3 rule (`server_metrics.expected_reuse`) holds at every size.
* **A loaded long document costs its cold prefill once; every later turn answers in well under a second.**

## Comparison with production Flash-Next (no production model was run)

Production's comparable evidence is `~/Developer/DwarfStar/docs/MODELS.md` and `docs/BACKENDS.md`, read only. It
covers Flash-Next-family models on Splash-m1 1.6.1-ds1 on this same Mac, needle prompts, reasoning LOW, temperature 0:

| Prompt | Production Flash-Next (Scope / Swift / Cyber) | Q4 Qwen4 | Q4 vs Flash-Next |
|---|---:|---:|---:|
| 8K | 331 / 333 / 327 tok/s | 687 tok/s | about 2.1× faster |
| 32K | 307 / 310 / 307 tok/s | 602 tok/s | about 1.95× faster |
| about 120K | 278 tok/s (Cyber, the retired native runtime, 2026-11-12; no Splash 128K figure exists) | 528 tok/s (127.5K) | about 1.9× faster |

* **Q4 is about twice as fast at real long-context prefill.**
* **Caveats:** different Splash releases (1.7.7 against 1.6.1), different models (Qwen4 35B-A3B MLX 4-bit, 40 layers,
  8 of 256 experts, against Flash-Next GGUF, 48 layers, 10 of 512 experts), and production's 120K figure comes from
  its retired runtime.
* Production's peak whole-machine wired memory was 43–48 GiB. Q4's Splash device memory was 24 GiB at 128K.

## Draft acceptance by workload and its effect

| Workload | Acceptance | Tokens per verify cycle | Decode |
|---|---:|---:|---:|
| Short plain text (3 prompts) | 25% | 2.3–3.1 | 56–72 tok/s |
| Short code (3 prompts) | 63% | 4.9–6.6 | 113–149 tok/s |
| LOW agent (inventory re-run, ledger) | 41–43% | about 3.5 | 74–93 tok/s |
| Vision (2, 4 and 1 large image) | 48% | 4–5 | 90–104 tok/s |
| Long-context follow-ups (32K–1M) | 48–71% | 4–5 | 82–94 tok/s |

* **Does low acceptance hurt?** Yes, proportionally. Across 95 requests Splash ran a near-constant **20.4 verify
  cycles per second** (p10–p90 19.6–21.6), so decode speed is about 20.4 × accepted tokens per cycle.
  * Agent turns spend almost all their time decoding: 87–99% of their input came from the prefix cache, with median
    TTFT 0.3–1.0 s.
  * So acceptance directly sets agent wall time. Prose at 25% decodes at about half the speed of code at 63%.
* **No draft-free comparison.** Splash has no supported draftless path (no flag, no request field), so the draft's
  value against the target alone was not measured.

## Memory: the M5 25 GiB peak, multi-session growth, release

| Moment | Device memory | Fixed | KV | State checkpoints | Other |
|---|---:|---:|---:|---:|---:|
| Ready, 128K | 21.46 GiB | 22.16 | 0.09 | 0.13 | — |
| After the 8K–128K ladder (idle) | 24.15 GiB | 22.16 | 2.45 (233K tokens cached) | 0.46 | — |
| After 6 more 12K sessions | 25.25 GiB | 22.16 | 3.21 | 0.81 | — |
| After all agent and image work (idle 15 min) | 31.75 GiB | 22.16 | 5.56 (536K tokens) | 4.40 | vision arena 0.54 |
| After stop | process gone; system back to 94% free | | | | |

* **What remains resident.** Every finished conversation's KV pages and recurrent-state checkpoints, kept as a
  reusable prefix cache.
  * Each 12K session added about 0.2 GiB (373 pages plus checkpoints), linearly.
  * Agent turns add far more state checkpoints, because they publish many reply checkpoints.
  * A large image leaves the vision arena allocated (0.54 GiB).
* **Is it expected?** Yes, it is Splash's design. From the engine source (`runtime/engine/KvCache.hpp`, `Cache.hpp`):
  cached chains are reclaimable. When a request needs memory, a reclaim walks the cache leaf-first and frees idle
  chains, or demotes them to the SSD cache (32 GiB quota). Only blocks in use are protected.
* **When is it reclaimed?** On demand, when the memory governor (50.8 GiB) or host pressure needs room. Never on a
  timer: idle memory did not change in 15 minutes. All of it is freed at stop.
* **A leak?** No evidence of one. Growth tracks the tokens cached exactly; the governor still had 18 GiB of headroom
  with 0 denied reservations; no spill was needed.
* **Product consequence.** On a 64 GiB Mac, a long-running Q4 can hold 30+ GiB until pressure triggers reclaim. A
  manual or idle cache release is an M7 candidate. Splash offers no supported knob, so it is not changed now.

## Images (`scripts/validate/perf/workloads.py`)

| Input | Image tokens | TTFT | Effective prefill | Memory change | Correct |
|---|---:|---:|---:|---:|---|
| 2 small screenshots (code, shapes) | 334 | 0.9 s | 464 tok/s | +0.07 GiB | ✓ (4500; triangle) |
| 4 small screenshots | 638 | 1.2 s | 583 tok/s | +0.06 GiB | ✓ (text, 3 shapes, 4500, 17 errors) |
| One 2560×1600 dashboard (4,096,000 px, under the 4,194,304 cap) | 4,002 | 15.4 s | 263 tok/s | +0.58 GiB (vision arena 0.54 GiB, retained) | ✓ (#8841, test_payment_refund, 342) |

Image tokens always equal (H/32) × (W/32) + 2. Large images are dominated by the vision tower's encode (about 15 s for
4,000 tokens, against about 7 s for 4,000 text tokens).

## Real agent workload (LOW; `scripts/validate/perf/agent_perf.py`, `projects.py`)

The project is a synthetic `inventory` package: models, pricing, orders and reports, plus 4 test modules and 11 tests.
It has two bugs: the bulk discount starts at 11 items instead of 10, and cancelling an order doesn't return stock. The
follow-up asks for a `SAVE5` coupon with tests.

| Run | Turn | Elapsed | Requests | Input (cached) | New | Output | TTFT median / max | Decode | Result |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | fix | 53.5 s | 9 | 57,204 (87%) | 7,604 | 2,936 | 0.9 / 4.1 s | 80 tok/s | ✓ |
| 1 | coupon | **668.8 s** | 13 | 224,142 (98%) | 4,270 | **73,684** | 0.7 / 1.4 s | 81 tok/s | ✓, 19 tests |
| 2 | fix | 68.4 s | 14 | 120,238 (95%) | 6,222 | 3,959 | 0.4 / 3.6 s | 74 tok/s | ✓ |
| 2 | coupon | 64.3 s | 8 | 120,146 (99%) | 1,394 | 5,587 | 0.3 / 0.9 s | 93 tok/s | ✓, 16 tests |

* **Run 1's coupon turn had a runaway reasoning loop.** One request produced exactly 65,536 tokens, Q4's `max_output`,
  in about 555 s. Its reasoning was 99% unique in its first 20K characters and only 10% unique in its last 50K; only 25%
  of its 3,581 lines were distinct.
  * The agent then finished correctly.
  * The identical re-run had no loop; its largest output was 2,196 tokens.
* **Compared with M3 and M5.**
  * M3's two-turn palindrome task: 29 s and 18 s.
  * M5's LOW tasks: 32 s and 30 s.
  * This larger project: 54–68 s per normal turn, and the same 75–93 tok/s decode.
* **Edit retries.** Oh My Pi's hashline edit format caused retries at every level: 1 and 6 failed edits in the two
  runs.

## Hard task: HIGH vs XHIGH (and LOW)

The project is a synthetic event-sourced `ledger`. Its three interacting bugs:

* replay re-applies the snapshot's last event;
* a snapshot aliases the live balances;
* a balance cache goes stale.

One test only passes once both of the first two are fixed.

| Profile | Elapsed | Tool calls (failed) | Output | Reasoning characters | Largest output | Fixes | Result |
|---|---:|---:|---:|---:|---:|---|---|
| LOW | **171 s** | 16 (1) | 12,835 | 36,092 | 10,741 | `>`, copy, **cache invalidated** | 6/6 ✓, both interacting causes explained |
| HIGH | 511 s | 18 (2) | 39,757 | 142,098 | 17,071 | `>`, copy, cache removed | 6/6 ✓, both interacting causes explained |
| XHIGH | 520 s | 19 (2) | 24,770 | 122,362 | 9,146 | `>`, copy, cache removed | 6/6 ✓, both interacting causes explained |

**XHIGH shows no advantage over HIGH, and neither beat LOW.** LOW solved the hard task three times faster, with the
most faithful fix: it kept the cache and invalidated it.

## Decisions (no product setting changed)

* **Default profile: stays `qwen4-low`.** The one product problem found, the runaway loop, was not reproduced and is
  not specific to LOW. LOW was fastest and as correct as HIGH and XHIGH on the hard task.
* **Default context: 131,072.**
  * Agent work reaches tens of thousands of tokens, and the prefix cache keeps their TTFT under a second.
  * A cold 128K load costs 4 minutes.
* **Contexts.**
  * 1,048,576 is technically sound: correct, 31.7 GiB, no spill.
  * Not product-recommended: 512K (21 min cold) and 1M (45 min cold).
  * 256K (9 min cold) is the most that would be reasonable for a deliberate long-document session.
  * Q4 keeps serving 128K only; no context selector was added.
* **Workstation.** The model's measured numbers now come from the catalog (`measured`): start, TTFT, prefill at 8K and
  32K, decode range, peak Splash memory at 128K and tested context. They replace "Not measured". The peak is labeled as
  Splash memory, not machine-wide wired memory.

## Candidates for M7 (not done)

1. Guard against runaway reasoning: a per-request output cap well below 65,536 for agent turns, and/or repetition
   detection.
2. Reduce edit-format retries: try Oh My Pi's other edit modes, or provider guidance, for Qwen4.
3. Measure `--verify-rows all` (kept for repeatable output since M2) against Splash's default. Every decode cycle
   verifies all draft rows.
4. Prefix-cache release: an idle or manual release, or a smaller cache ceiling, so a long-running Q4 does not hold
   30 GiB.
5. Draft acceptance on prose (25%): a draft-free baseline if Splash ever exposes one, or another draft.
6. Q4 admission is computed for 128K only; it should follow the served context if larger contexts are ever offered.
7. A long-document mode (256K, explicit restart) if there is a real use for it.
