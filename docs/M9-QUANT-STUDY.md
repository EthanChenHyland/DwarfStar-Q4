# M9: MLX 4-bit vs GSQ-RCO IQ3_XXS

Date: 2026-12-07/08. Evidence lives in `~/AI/DwarfStar-Q4/Manifests/evidence/m9/`, which is never in Git.

**Question.** Does `ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF` IQ3_XXS, served by Q4's own pinned Splash 1.7.7-m1, give a
meaningful practical advantage over the current `mlx-community/Qwen4-35B-A3B-4bit` target?

**Unchanged.** Q4's default model and profile (`qwen4`, `qwen4-low`), the MLX target and its files, the DFlash2 draft,
Splash 1.7.7-m1 (not patched: every start checks the engine, shaders and metadata adapter by hash), 128K context,
`--verify-rows all`, the 32,768 / 24,576 output and reasoning limits, the replace edit tool, M7's guards, the Oh My Pi
harness, the Workstation and the Zed entries. Nothing was migrated.

## 1. Baseline

Q4 `ac04782`, clean tree; `DwarfStar Q4.app` rebuilt to 0.1.0 (`ac04782`), previous bundle kept by setup as a rollback.
Production identical to the post-M5 baseline. MLX target and draft fully hash-verified. Splash `cfffd2a` (1.7.7-m1,
stock), engine SHA-256 `2828572a…358f`. Doctor 39 ready, 1 deferred. No model running.

## 2. The candidate, pinned

| | |
|---|---|
| Repository | `ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF` |
| Revision | `44ffdcf79f095f919c39039aec829d7591813fe9` (last modified 2026-12-07; never `main`) |
| License | Apache-2.0 (card metadata; inherits the base model) |
| IQ3_XXS | `Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf`, 15,537,914,144 B, SHA-256 `6c9edd5e…b033` |
| N-gram table | `ngram/Qwen4-35B-A3B-ngram-BF16.gguf`, 40,960,917,696 B, SHA-256 `7acac59c…ad49` (chosen); Q8_0 21,760,487,616 B (not acquired) |
| Vision projector | `mmproj-Qwen4-35B-A3B-BF16.gguf`, 902,822,048 B, SHA-256 `93d26db1…d69a` |
| Not acquired | IQ3_S, IQ2_S, Q2_K_XL, the Q8_0 table, `mtp-patch/` |

Published claims checked against the files: 3.25 bpw (the allocation file measures 3.2490 over every tensor but the
token embedding, the n-gram table and the MTP layer); 14.03 GB "on GPU" is the file minus the BF16 token embedding
(1.02 GB) and the MTP layer (0.49 GB) in llama.cpp's placement; the main file is 15.54 GB. The header (read by HTTP
range, no weights): GGUF v3, `general.architecture = qwen4exp`, 911 tensors, 68 metadata entries, 41 blocks with
`nextn_predict_layers = 1` (the MTP block `blk.40`, 30 tensors, Q4_K with BF16 indexer projections), `split.count = 2`.
The second split part is the n-gram table itself (`per_layer_token_embd.weight`, 160,003,584 × 128 BF16), which the
authors store once under `ngram/` for every build. PLE metadata (`ple.layers [1]`, n-gram size 3, 8 heads per n-gram,
16 head offsets and vocab sizes, layer multipliers) is in the header. Embedded sampling defaults: temperature 1.0,
top-p 0.95, top-k 20. Reasoning efforts per the card: off, low, high, xhigh (default high).

Quant types across the 911 tensors: F32 335, Q8_0 280, BF16 78, IQ3_S 66, Q5_K 37, Q4_K 31, IQ2_S 22, IQ4_XS 20,
IQ2_XXS 11, Q6_K 10, IQ3_XXS 10, IQ2_XS 9, IQ1_M 2. The routed experts carry the low-bit types, one per layer for
gate/up and one for down; the dense path (attention, GDN projections, output head) IQ4_XS to Q6_K; shared experts and
hyper-connection projections Q8_0; sparse-attention K/V, the indexer and the token embedding BF16.

The embedded chat template is the MLX target's `chat_template.jinja` exactly once its CRLF line endings are normalised
(the "for compatibility only" comment is the official template's own).

## 3. Splash 1.7.7-m1 compatibility (Phase A, before any large download)

| Requirement | Pinned Splash source | Result |
|---|---|---|
| Qwen4 GGUF | `install/gguf.py` `ARCHITECTURES["qwen4exp"]`; `runtime/model/Qwen4Exp.cpp` GGUF path (hyper-connections, GDN mixer, QSA indexer, MoE, PLE) | supported; same architecture name |
| Every quant type used | `runtime/metal/abi/QuantFormat.h` formats, `kernels/common/quant_formats.h` `QUANT_REGISTER_FORMATS`; `docs/models.md` lists IQ1_M, IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS, IQ3_S, IQ4_XS, Q4_K, Q5_K, Q6_K, Q8_0, BF16 for linears and experts | all present |
| Mixed per-tensor types | each tensor planned by its own type; MoE kernels take a layer's gate/up and down formats as function constants | supported; first use compiles each new MoE format pair (slow on M1/M2, per the source) |
| Split GGUF | `GgufTarget.cpp`: `NAME-0000K-of-0000N.gguf` parts in one directory | supported; the n-gram table is stored as part 2 |
| GDN / recurrent tensors | conv, decay, time-step bias F32; alpha/beta any linear format | as stored here |
| Token embedding | any linear format, BF16 kept as stored | supported |
| N-gram (PLE) table | `per_layer_token_embd.weight` streamed from the SSD through a host row cache (`--ple-memory auto`); "a BF16 or F16 table streams as stored" | supported, same mechanism as the MLX target's table |
| MTP block | `gguf.text_layers` subtracts `nextn_predict_layers`; never loaded | ignored (Q4 drafts with DFlash2) |
| DFlash2 draft | family `Qwen4-35B-A3B` → `RadixArk/Qwen4-35B-A3B-Dflash2`, format-independent | supported |
| Vision projector | separate `mmproj` (`clip`, `qwen3vl_merger`), `QwenVision.cpp` | supported |
| Chat template, reasoning effort, 128K | from the GGUF metadata; family's efforts; `--max-context` | same as MLX |
| 16-bit tensors | `--weights original` (the default, Q4 passes nothing) keeps BF16 as stored | exact |
| Metal on Apple7 | formats compiled for every GPU; Apple7 calibration tables in `KernelCalibration.hpp` | present |

**Splash's own gate.** The pinned engine's `model-check` (what the installer runs before any weight download) was run
locally on the candidate's real headers (the 11 MB model header and the n-gram part's), with the configuration Splash's
own adapter derives: text `{"family":"Qwen4-35B-A3B","quantizable_weights":true}`, exit 0; with the projector, the
same; with Q4's DFlash2 draft's config, exit 0. Negative control: the same header with one expert tensor's type changed
to Q8_1 is refused by name (`ffn_gate_exps.weight (Q8_1) in 1 layer`, exit 70).

**Phase A passed.** No patch, conversion or requantization; no llama.cpp. Acquisition went ahead.

## 4. Acquisition and installation

`scripts/validate/quant/candidate.py acquire --yes` downloads the three pinned files in parallel through Q4's own
resumable, SHA-256-verified downloader (`dsq4.acquire.download`: `.partial` files, atomic promotion) from the pinned
revision, into `~/AI/DwarfStar-Q4/Experiments/gsq-rco-iq3-xxs/target/`. The BF16 n-gram table is stored as the build's
part 2 (`…IQ3_XXS-00002-of-00002.gguf`), the name Splash's split loader requires; no symlink, no Hugging Face cache. All
three verified against the pinned hashes; a `DSQ4-CANDIDATE-COMPLETE.json` marker records them. The MLX model was not
touched.

**N-gram table.** BF16, the authors' recommended table and the one all their results were measured with; 542 GiB were
free. Splash streams it (`--ple-memory auto`): "39063 MiB stay on the SSD; row cache of 2097152 rows in 595 MiB" on the
host, the same mechanism as the MLX target's 4-bit table (0.19 GiB cache). Disk impact: 40.96 GB.

| Installed on disk | MLX 4-bit | IQ3_XXS |
|---|---|---|
| Target | 32.18 GB (model, 4-bit n-gram table, BF16 vision tower, tokenizer) | 15.54 GB |
| N-gram table | (inside the target) | 40.96 GB (BF16); Q8_0 would be 21.76 GB |
| Vision | (inside the target) | 0.90 GB projector |
| Splash's prepared metadata | 19 MB in all | (same directory) |
| **Total** | **32.18 GB** | **57.40 GB (+25.2 GB)**; with the Q8_0 table 38.20 GB |

## 5. Candidate profile and first load

`qwen4-iq3xxs-low-exp` is a pinned manifest (`config/experiments/gsq-rco-iq3xxs.json`), not a catalog model or a
profile in `config/profiles.json`. `candidate.py start` goes through Q4's own admission lock, pinned-engine hash check
and runtime ledger, with the generated `qwen4` argv changed only in its model assets: `--model` and `--model-dir`
replaced and `--mmproj` added. Draft, `--max-context 131072`, `--verify-rows all`, served name `qwen4-35b-a3b`,
environment, sampling and every agent setting (Oh My Pi, `qwen4-low`, 32,768 / 24,576, replace edits, M7 guards,
sandbox) are Q4's own; the agent sees the same endpoint and model name.

The first load served **text only**: a local GGUF target serves images only with its projector named (`--mmproj`,
Splash's documented option, `install/local.py`); a projector beside the target is not picked up. The launcher now adds
it; nothing in Splash changed.

| First load | MLX 4-bit | IQ3_XXS |
|---|---|---|
| Ready | 9.6 s | 39.8 s (about 33 s preparing the GGUF, 2.3 s loading weights, 12 warm-up steps) |
| Warnings | none | none |
| Calibration | none | none |
| Experts | resident | resident ("memory holds their 12869 MiB") |
| Vision | tower in the checkpoint | projector, once named |

**Correctness gate (before any benchmark): passed.** 17 × 23 → 391, twice identical; palindrome code and its
follow-up correct, the follow-up reusing 64 cached tokens; reasoning off vs LOW correct with LOW's reasoning in its own
channel; all five tool round trips (auto, required, named, argument fidelity, reasoning + tool) parsed with no rejected
calls and no tag leaks; no runtime error.

## 6. Memory (Splash's own memory plan and /status, ps for host memory)

| | MLX 4-bit | IQ3_XXS | Saving |
|---|---|---|---|
| Target weights (device) | 18.41 GiB | 15.28 GiB | **3.13 GiB** |
| Draft / vision weights | 0.38 / 0.84 GiB | 0.38 / 0.84 GiB | 0 |
| N-gram row cache | 0.19 GiB | 0.58 GiB | −0.39 GiB |
| Fixed runtime (plan) | 22.18 GiB | 19.47 GiB | 2.72 GiB |
| Ready, device in use | 21.46 GiB | 18.36 GiB | **3.10 GiB** |
| 128K cold prefill, peak | 23.42 GiB | 20.66 GiB | 2.75 GiB |
| Suite peak (whole sequence) | 27.57 GiB | 24.43 GiB | 3.14 GiB |
| Host RSS, server + engine, ready | 2.74 GiB | 3.78 GiB | **−1.05 GiB** |
| Host RSS, after the suite | 3.18 GiB | 4.21 GiB | −1.03 GiB |

The authors' "~4 GB smaller" does not fully survive: Splash keeps the BF16 token embedding (0.95 GiB) on the GPU,
which llama.cpp keeps in system memory, and the BF16 table's row cache is three times the 4-bit one. Net of host memory,
the machine saves about 2 GiB. Q4 already leaves about 28 GiB of the 51.8 GiB working set unused at 128K.

## 7. Speed

| | MLX 4-bit | IQ3_XXS |
|---|---|---|
| Plain-text decode (3 prompts) | 72.5 / 56.0 / 70.9 tok/s | 66.0 / 50.2 / 62.8 tok/s |
| Code decode (3 prompts) | 149.9 / 112.7 / 136.1 tok/s | 128.9 / 110.5 / 119.8 tok/s |
| Code, gate prompt | 162.8 tok/s | 112.7 tok/s |
| Long-prompt answers (8K / 32K / 128K) | 92.6 / 110.4 / 106.7 tok/s | 65.1 / 80.7 / 69.8 tok/s |
| Agent decode, median (LOW) | 82.2 tok/s | 65.1 tok/s |
| Draft acceptance, short (text / code) | 0.25 / 0.63 | 0.28 / 0.76 |
| Tokens per cycle, short (text / code) | 2.3–3.1 / 4.9–6.6 | 2.4–3.4 / 5.9–7.2 |
| Agent acceptance, median | 0.44 | 0.41 |
| TTFT, short prompts | 0.14–0.15 s | 0.17–0.18 s |
| TTFT, agent median | 0.6 s | 0.7 s |

IQ3_XXS is **not faster**: its draft is accepted as often or more, but each verify cycle costs about 20% more (51 ms
against 43 ms on plain text), so decode is 10–30% slower depending on the workload. The MLX control run after the
download (no concurrent I/O) matched the first within 3% on text.

| Cold prefill (M6 method, fresh server) | MLX 4-bit (M6) | MLX 4-bit (M9) | IQ3_XXS |
|---|---|---|---|
| 8K (8,152 tokens) | 687 tok/s | 681 tok/s, TTFT 12.2 s | 639 tok/s, TTFT 12.9 s |
| 32K (32,639) | 602 | 599, 54.8 s | 576, 56.9 s |
| 128K (127,543) | 528 | 512, 249.8 s | 511, 250.0 s |

Every cold answer was correct on both. The candidate ran its correctness gate before the ladder (MLX ran the ladder
first), which can only have warmed it.

## 8. Prefix reuse and long-context retrieval

| Follow-up | MLX: cached / re-prefilled / TTFT | IQ3_XXS | Correct |
|---|---|---|---|
| 8K | 8,128 / 63 / 0.2 s | 8,128 / 63 / 0.2 s | both |
| 32K | 32,608 / 70 / 0.2 s | 32,608 / 70 / 0.3 s | both |
| 128K | 127,520 / 63 / 0.2 s | 127,520 / 63 / 0.2 s | both |

Identical page-level reuse (the last whole 32-token page before the first changed token). **Early-needle retrieval**
(`quant/early_retrieval.py`, facts at 2% and 6% depth): at 32K (32,619 tokens) and 128K (127,541) both targets
answered both the cold question and the follow-up correctly, with the same answers.

## 9. Reasoning, tools, vision

| | MLX 4-bit | IQ3_XXS |
|---|---|---|
| M5 prompts, OFF / LOW / HIGH / XHIGH | all correct | all correct |
| Reasoning characters, LOW / HIGH | 291 / 1,174 | 299 / 1,074 |
| Tag leaks | none | none |
| Tool round trips | 5/5 | 5/5 |
| M4 fixtures (text, spatial, code) | 6/6 | 6/6 |
| Images: 2 small, 4 small, 1 large (tokens; TTFT) | 334, 638, 4,002; 0.9, 1.2, 15.5 s | same tokens; 0.9, 1.3, 15.8 s |
| Agent path: read tool, attached, follow-up, after reload | 4/4 (M8) | 4/4 |
| Workstation: image chat, follow-up resumed the same session | (M4) | passed; the stored image served back byte-identical |

## 10. Agent tasks (Oh My Pi, LOW, fresh copies, three each; one holdout run at HIGH)

A = M6 inventory (two bugs, then the SAVE5 coupon), B = the hard ledger (three root causes; a hidden check per root
cause, and whether the balance cache was kept), C = the new holdout (room bookings: back-to-back bookings refused, a
containing booking accepted, the report counting bookings outside the window, then `free_slots`; 11 hidden checks).

| Task | MLX wall s | IQ3_XXS wall s | MLX output tok | IQ3 output tok | Correct |
|---|---|---|---|---|---|
| A inventory | 498 / 261 / 81 | 96 / 79 / 99 | 40.4K / 20.6K / 5.2K | 4.7K / 3.8K / 5.7K | 6/6 |
| B ledger | 137 / 103 / 529 | 59 / 69 / 81 | 9.1K / 6.2K / 38.8K | 2.6K / 2.9K / 3.7K | 6/6 |
| C holdout | 78 / 114 / 281 | 63 / 49 / 107 | 4.6K / 7.7K / 21.9K | 0.6K / 2.1K / 5.3K | 6/6 |
| C at HIGH | 280 | 124 | 20.9K | 7.3K | 2/2 |

| LOW totals (9 runs each) | MLX 4-bit | IQ3_XXS |
|---|---|---|
| Correct (original tests, hidden checks, nothing outside the task) | 9/9 | 9/9 |
| Wall time | 1,996 s | 622 s |
| Output tokens / reasoning characters | 155K / 451K | 31K / 52K |
| Tool calls / edits / writes | 160 / 43 / 2 | 113 / 45 / 5 |
| Edits rejected | 1 (a path outside the workspace) | 2 (`edit` without old/new strings, one run) |
| Whole-file rewrites of existing files | 0 | 3 (the same run, after the rejections; the result was clean) |
| Failing test runs mid-task / other shell failures | 3 / 3 | 1 / 0 |
| Policy blocks | 1 | 0 |
| Harness errors | 0 | 0 |
| Prefix reuse | 0.956 | 0.916 |
| Ledger cache | kept 2, removed 1 | kept 1, removed 2 |

At HIGH, MLX had 2 rejected edits (missing `path`) and 1 whole-file rewrite; IQ3_XXS none.

**Reading.** Correctness is identical. The time difference is not speed (IQ3 decodes slower) but reasoning length:
four of MLX's nine LOW runs reasoned at length (8.9K–22.9K words; the most repetitive 1,000-word windows held 14.5–19%
distinct words, below what the guard trips on, so they ran to completion), while no IQ3 run passed 2.3K words. On the
runs where MLX did not, the two are close (A 71 vs 70–90 s, B 94 vs 50–72 s, C 67 vs 39–97 s). Three runs a task
cannot tell whether shorter reasoning is a property of the quant. Architecturally, IQ3 removed the ledger's cache in 2
of 3 runs where MLX kept it in 2 of 3 here and 3 of 3 under Oh My Pi in M8: a weak signal toward less conservative
fixes, not a demonstrated regression. Its one tool failure was a malformed `edit` call twice in one run, recovered by
writing the files whole.

## 11. Loop and reliability

Q4's repetition guard: 0 stops for either target (`output-guard.jsonl` unchanged). Oh My Pi's exact-cycle detector: no
events. Malformed calls rejected at the transport: none. Thresholds unchanged. Unusually long turns: MLX's four above.

## 12. Zed

Not run with the candidate. The agent path the Zed entries launch (`dsq4-acp --profile qwen4-low` against 8130) is the
one every agent run above used, so a Zed entry would add nothing the runs did not cover; no Zed entry was added and the
Zed settings were not written.

## 13. Migration bar

| Requirement | Result |
|---|---|
| 1. Correctness indistinguishable on Q4 tasks | **met**: 9/9 vs 9/9 agent runs; every direct check the same |
| 2. No worse tool reliability | **met, narrowly**: LOW 2 rejected edits vs 1; HIGH 0 vs 2; no harness errors either way |
| 3. No meaningful architecture-quality regression | **not shown either way**: ledger cache removed 2/3 vs 1/3 (0/3 in M8) |
| 4. Vision works | **met** (once `--mmproj` is passed) |
| 5. 128K works | **met** |
| 6. Prefix reuse remains good | **met**: identical page-level reuse |
| 7. No new runtime patches | **met**: stock pinned Splash; a launcher argument only |
| 8. Meaningful memory saving | **not met**: 3.1 GiB device (14%), about 2 GiB net of host memory, where 28 GiB of headroom is unused |
| 9. Speed not materially worse | **not met**: decode 10–30% slower, prefill 0–6% slower, start 4× slower |
| 10. Installation and runtime complexity acceptable | **not met**: 57.4 GB on disk (+25 GB), three files, a projector argument, an experiment launcher |

## 14. Recommendation

**KEEP MLX.** IQ3_XXS runs faithfully on Q4's stock Splash with the same features and the same quality on Q4's work,
but it is smaller only on the GPU (3.1 GiB, about 2 GiB net), slower per token, larger on disk and slower to start,
where Q4 has ample memory headroom. Nothing was migrated; the default target and profile are unchanged.

**IQ3_S.** Not warranted: there is no quality deficit for more bits to recover, and IQ3_S would be larger and slower
still.

**What remains interesting.** IQ3_XXS's agent runs reasoned far less at LOW with the same correctness. Whether that is
the quant or chance needs more repetitions than M9 ran; it would be a separate, approved study. The pinned candidate
files are kept under `Experiments/gsq-rco-iq3-xxs` (53 GiB) so it can be reproduced; deleting that directory removes
every trace of the candidate.
