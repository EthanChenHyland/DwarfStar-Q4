# M1: format, runtime and acquisition study

Date: 2026-12-06. Nothing large was downloaded. All model evidence comes from Hugging Face API metadata, small files
(configs, cards, tokenizer templates), the first bytes of three GGUF files (headers only) and five tensors of 1 to 8 MB
fetched by range request. The evidence is stored in `~/AI/DwarfStar-Q4/Manifests/evidence/m1/`.

## Pins

| | Repository | Revision | Size |
|---|---|---|---|
| Official target | `Qwen/Qwen4-35B-A3B` | `849378c8db0d4537b7c6731738147378729d8920` | 113.7 GB BF16 (not used directly) |
| Candidate A (GGUF) | `unsloth/Qwen4-35B-A3B-GGUF` UD-Q4_K_M + `mmproj-BF16.gguf` | `85a51187d937d87d799be9a10fa30732ee31432c` | 23,664,328,800 + 11,520,258,240 + 902,822,144 B = 33.59 GiB |
| Candidate B (MLX) | `mlx-community/Qwen4-35B-A3B-4bit` (vision) | `8f55c0174eea7d6ee46ccaefdc1b59b219800209` | 19 files, 32.18 GB = 29.97 GiB |
| Draft | `RadixArk/Qwen4-35B-A3B-Dflash2` | `cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7` | 790,326,352 B (0.74 GiB) |
| Runtime | `paperniuk/splash` tag `1.7.7-m1` | `cfffd2a35c9794ef33eab85664c33eb8f177c944` | tarball 131,607,815 B, SHA-256 `81d82add…04f2` |

The tarball hash agrees in three independent places: the release notes' table, GitHub's asset digest, and the published
`.sha256` asset. The release notes also publish the packaged engine `splash` (`2828572a…358f`) and `splash.metallib`
(`ace0a764…4224`).

## How pinned Splash 1.7.7-m1 serves Qwen4 (traced in source)

| Concern | Where | What it does |
|---|---|---|
| Family | `runtime/model/Qwen4Exp.hpp` `kQwen4_35BLayout`, listed in `ModelDescriptor.hpp` `kFamilies` | 40 layers, hidden 2048, GDN 16/32 heads, QSA 16/2 heads × 256, 256 experts × 8 (+ shared), HC rank 256, PLE head dim 128, native context 1,048,576, `float32NormsOnly`, `draftReadsNextMix` |
| GGUF | `install/gguf.py` (`qwen4exp` architecture, `qwen4` tokenizer profile: Qwen3.5 BPE, no normalizer, `ignore_merges`), `GgufTarget.cpp` | Metadata read by header only, then `model-check gguf`. Weights are planned as views over the files (no prepared copies on disk) |
| MLX | `install/upstream.py` `mlx_target`, `SafetensorsTarget.cpp` | Requires `quantization` in `config.json`; uses the repository's own `tokenizer.json` (or `tokenizer-compat/`); remote code is never run |
| Vision | `families.py` (Qwen4 family `vision=True`), `QwenVision.cpp`, `VisionLoader.cpp`, `server/images.py` | GGUF: a separate `mmproj` (`clip`, `qwen3vl_merger`). MLX: the tower's BF16 tensors inside the shards. `--language-only` skips the tower |
| Reasoning | `server/chat_format.py` `QWEN` format, `named_effort` (`off` → `none`), `chat_templates.py` aliases (Qwen4's template takes `low`, `high`, `xhigh`), `frontend.py` (Qwen4 refuses `enable_thinking=true` with `reasoning_effort=off`, handled) | Effort is sent per request through the chat template. 1.7.7 lets requests override the server default |
| Draft | `families.py`: Qwen4-35B-A3B → `RadixArk/Qwen4-35B-A3B-Dflash2`; `ModelDescriptor.mm` `readDraftLayout` | Draft config checked against the target (`model-check … DRAFT_CONFIG`) |
| Prefix / state reuse | `engine/Cache.cpp`, `Engine.cpp` (`CacheLookup`, `resumeBoundary`), SSD cache (`--max-cache-disk`), 1.7.7 end-of-reply state retention | Agent follow-ups resume after the previous reply |
| PLE (n-gram) | `docs/server.md` "PLE table streaming", `SparseRowStore` | Streamed from the SSD by default for both GGUF (IQ4_NL rows) and MLX (quantized rows: codes, scales, biases); host row cache ≤ ~237 MiB |

## Can Splash run without a draft?

**No.** Splash's Qwen4 serving requires its matching draft.

* **A. No option disables the draft.** `install/launcher.py` has `--draft-model` and `--draft-revision` only. The server
  options (`server/serve_options.py`) have no draft switch. `--verify-rows auto|all` changes how many draft rows are
  verified, not whether a draft runs.
* **B. There is no target-only engine path.** `runtime/engine/NativeArguments.cpp` `requireModelRoot` refuses a model
  directory without both `target/` and `draft/` ("MODEL_DIRECTORY must hold the model's target/ and draft/
  directories"). `install/local.py` `_draft` falls back to the family's draft repository when none is given, and errors
  if it is absent. `docs/models.md` states that every model decodes with a DFlash2 draft.
* **C.** Not applicable.
* **D.** Q4 must load `RadixArk/Qwen4-35B-A3B-Dflash2` from M2 on. The draft does not change the output distribution,
  because every token is verified by the target. With `--verify-rows all`, greedy and seeded outputs repeat, which M3's
  deterministic checks need. The Qwen3.8 draft (hidden 2560) is refused by Splash's own check: "draft config hidden_size
  mismatch: checkpoint 2560, runtime 2048".

## Splash's own model check (both candidates)

Run with the engine built from the Q4 source clone, against the range-read headers and configs. Splash's data
directory and `$HOME` were pointed at Q4's cache, and no global Splash directory was created.

| Check | GGUF UD-Q4_K_M | MLX 4-bit |
|---|---|---|
| text (`model-check … none`) | Qwen4-35B-A3B | Qwen4-35B-A3B |
| text + RadixArk draft config | Qwen4-35B-A3B | Qwen4-35B-A3B |
| vision (GGUF `mmproj` / MLX safetensors tower) | Qwen4-35B-A3B | Qwen4-35B-A3B |
| vision + draft | Qwen4-35B-A3B | Qwen4-35B-A3B |
| image processor (`_validate_processor`) | accepted | accepted |

The weight-level tower check (`vision-check`) needs the tower files, so it is deferred to the download.

## Candidate A: GGUF UD-Q4_K_M

* Header (Splash's `install/gguf.py`): `qwen4exp`, `block_count` 41 (40 layers + 1 MTP block, which Splash never loads),
  `expert_count` 256, `expert_used_count` 8, `expert_shared_feed_forward_length` 512, `hyper_connection.count` 4 and
  `low_rank` 256, `indexer.top_k` 2048, `ple.ngram_size` 3, `ple.heads_per_ngram` 8, `context_length` 1,048,576,
  tokenizer `gpt2`/`qwen4` (248,320 tokens, 247,587 merges), `general.license` apache-2.0, imatrix
  `unsloth_calibration_Qwen4-35B-A3B.txt` (not published).
* Mixed precision: routed experts Q4_K/IQ4_XS (gate/up) and Q5_K/Q6_K (down). Attention, GDN, shared expert and
  hyper-connection projections are mostly Q8_0. The QSA indexer and PLE key/value are BF16. Routers, norms and
  convolutions are F32. Embeddings are Q5_K and the output Q8_0. Effective about 5.1 bits per non-table weight. Part 2 is
  only the n-gram table, `per_layer_token_embd.weight` (IQ4_NL; Unsloth reports a relative RMSE of 0.076, with Q8_0 and
  BF16 tables available separately).
* Vision: separate `mmproj-BF16.gguf` (0.84 GiB, 27 blocks, width 1152, `qwen3vl_merger`).
* MTP: included in part 1 as block 40 (`nextn.*`); unused by Splash.
* Chat template: rendered text identical to the official one, but byte-identical to the official template from
  **before** the 2026-12-03 16:54 update (`a35667515bad`). The difference is only the training-mask (`{% generation %}`)
  boundary. The repository was created before the official repository's public first commit.

## Candidate B: MLX 4-bit (vision)

* `config.json`: `text_config` and `vision_config` identical to the official revision's. `quantization` is
  `{bits 4, group_size 64, mode affine}`.
* Quantized at 4-bit: every linear, including the embeddings, `lm_head`, attention, GDN, the QSA indexer, the shared
  expert, hyper-connection mixes, PLE projections and the n-gram table (16 per-head tensors). Left in BF16: router gates,
  norms, convolutions, GDN scalars and the whole vision tower (447M). Effective about 4.5 bits per non-table weight.
* No MTP tensors (stated by the card; there are none in the index).
* Tokenizer and processor: `tokenizer.json` byte-identical to the official `tokenizer-compat/tokenizer.json` (same LFS
  SHA-256); `chat_template.jinja` byte-identical to the official one at the pinned revision; image processor values
  identical, without the remote-code class.
* Conversion recipe named: mlx-lm PR #2141, MLX 0.32.5, 4-bit affine g64.

## Provenance

Independent check: the router gates of layers 0, 21 and 39 (both formats; GGUF stores them as exact F32 of the BF16
values), the MLX vision tower's block 0 `attn.qkv`, and the GGUF projector's `v.blk.0.attn_qkv` are **byte-identical to
`Qwen/Qwen4-35B-A3B`**. The official weights are byte-identical across all 11 official revisions, so this ties both
conversions to the pinned target's weights. It does not verify the quantized tensors, which only a full download and
re-quantization could.

| | Publisher states | Independently verified | Class |
|---|---|---|---|
| GGUF | official base model by name; no revision; imatrix data unpublished | weights (unquantized tensors) from the official checkpoint; template from an earlier official revision | **MODERATE** |
| MLX | official base model by name; conversion tool and version; no revision | weights from the official checkpoint; tokenizer, template, configs exactly the pinned revision's | **MODERATE** (strongest of the two; it falls short of STRONG only because the publisher records no source revision) |

## Draft

`RadixArk/Qwen4-35B-A3B-Dflash2` @ `cb9d9b2`:

* `DFlash2DraftModel`, 5 causal GQA layers (16 query and 2 KV heads × 128), BF16, 395,158,784 parameters, one 0.74 GiB
  file;
* target layers `[19, 23, 27, 31, 35]`, verification block 8 (anchor + 7), selector rank 256 / top-k 16, sliding window
  2048, configured positions 1,048,576 (evaluated at 40,960);
* trained and evaluated against the NVFP4 target `RadixArk/Qwen4-35B-A3B-NVFP4`; Splash pairs it with every Qwen4
  family target.

**License: UNCLEAR.** License not explicitly stated by the draft repository: there is no license in the card metadata,
no LICENSE file in the tree, and only `base_model: Qwen/Qwen4-35B-A3B`. Q4 does not assume it inherits Qwen's Apache-2.0
license. Local testing is technically possible. Q4 will never redistribute or package the draft and will always fetch it
from the original repository.

## Upstream performance (M1 Max 64 GB, as published; not extrapolated)

Release notes of paperniuk/splash: packaged builds, ABBA, `--max-cache-disk 0`, greedy, **reasoning off**, four short
code prompts of 400 tokens, **DFlash2 draft on**. Vision loading is not stated. Values are tok/s at 1 / 2 / 4 requests (4
is aggregate).

| Build | GGUF UD-Q4_K_M | MLX 4-bit |
|---|---|---|
| 1.7.7-m1 | **120.4** / 156.6 / 203.8 (2 runs) | **120.1** / 171.4 / 219.0 (4 runs) |
| 1.7.6-m1 + #125 | 117.9 / 159.8 / 211.3 | 116.4 / 163.9 / 222.5 |
| 1.7.6-m1 | 112.9 / 143.2 / 195.9 (60% of drafted tokens accepted) | 116.4 / 166.8 / 205.8 |

A single request is a tie. MLX is ahead at 2 to 4 concurrent requests. 1.7.7 adds end-of-reply state reuse, measured on
MLX 4-bit (TTFT 0.5 → 0.1 s on follow-ups).

## Memory at 128K (all ESTIMATED; nothing measured)

| | GGUF UD-Q4_K_M | MLX 4-bit |
|---|---:|---:|
| Target weights resident (excluding n-gram table and tower) | ~21.4 GiB (part 1 minus ~0.6 GiB unused MTP block) | ~18.4 GiB |
| n-gram (PLE) table | streamed from SSD; host row cache ≤ ~0.25 GiB | same |
| Draft (BF16) + draft KV (2048-token window × 5,120 B) | 0.74 + ~0.01 GiB | same |
| Vision tower | 0.84 GiB (`mmproj` BF16) | 0.83 GiB (BF16 in shards) |
| KV at 131,072 tokens (INT8, 10 full-attention layers ≈ 11 KB/token, + indexer keys) | ~1.4 GiB | same |
| GDN state, activations, runtime buffers, Metal overhead | ~4 GiB | ~4 GiB |
| **Planned** | **~28.6 GiB** | **~25.6 GiB** |
| + 1.5 GiB reserve, against the 51.84 GiB Metal working set | ~30.1 GiB (≈ 22 GiB headroom) | ~27.1 GiB (≈ 25 GiB headroom) |

128K remains a safe M2 target for either format, with vision and the draft loaded. 1M is not attempted.

## Disk

| | GGUF path | MLX path |
|---|---:|---:|
| Target (+ vision) | 33.59 GiB | 29.97 GiB |
| Draft | 0.74 GiB | 0.74 GiB |
| Runtime tarball + unpacked runtime (est.) | ~0.6 GiB | ~0.6 GiB |
| Splash source clone + local engine build (already present) | 0.27 GiB | 0.27 GiB |
| Partial downloads (in-place `.partial`, renamed on verify; extra copy for the largest file only if a retry restarts) | ≤ 22.0 GiB | ≤ 5.0 GiB |
| Calibration | < 0.01 GiB | < 0.01 GiB |
| SSD KV / state cache (Splash `auto`: ≤ 32 GiB; Q4 may cap it) | ≤ 32 GiB | ≤ 32 GiB |
| **Steady state** (models + runtime, without the SSD cache) | **~35.2 GiB** | **~31.6 GiB** |
| **Conservative minimum free before acquisition** (all of the above + 10%) | **~98 GiB** | **~76 GiB** |

Current free space: **576 GiB**.

## Packaged runtime or source build

**Use the packaged 1.7.7-m1 tarball.** It is the exact binary upstream tested on an M1 Max, with three independent
tarball hashes and published engine and metallib hashes. It needs no private patch stack, and it bundles its own Python
(a source build would need a pip-installed virtual environment).

A local build from `cfffd2a` works: it was built in Q4's source clone, in place, with Xcode 26.6, and is used for M1's
model checks. But it is **not bit-identical** to the packaged one: engine `ddf2e45c…` versus `2828572a…`, metallib
`6db8352a…` versus `ace0a764…`. Keep the source clone for reading, auditing and as a fallback. Q4 has no requirement that
needs a source build.

Isolation note for M2: the packaged Splash keeps server locks and serve records under
`~/Library/Application Support/Splash/runtime`, relative to `$HOME`, which `SPLASH_DATA_DIR` does not move. Q4 already
runs Splash with `HOME` set to `<q4 data>/runtime/splash-home` (as production DwarfStar does with its own home), and
should also set `SPLASH_DATA_DIR` there.

## llama.cpp baseline

**NOT NEEDED.** Splash's lossless verification with `--verify-rows all` gives repeatable greedy output. Tokenizer fidelity
is checked against Qwen's own reference encoder (`encoding_qwen4.py` + tiktoken). A llama.cpp baseline would also need
its own build and, for an MLX choice, a second 33 GB download. If M3 finds an unexplained discrepancy, reconsider a
temporary baseline then.

## Decision matrix

| Criterion | GGUF UD-Q4_K_M | MLX 4-bit |
|---|---|---|
| Upstream single-request speed | 120.4 tok/s | 120.1 tok/s (tie) |
| Concurrency | 156.6 / 203.8 | **171.4 / 219.0** |
| Estimated memory | ~28.6 GiB | **~25.6 GiB** |
| Disk | 34.3 GiB | **30.7 GiB** |
| Weight precision | **mixed, ~5.1 bpw, imatrix; dense mostly Q8_0, indexer BF16** | uniform 4-bit affine (~4.5 bpw), indexer and HC mixes 4-bit |
| n-gram table | IQ4_NL; Q8_0/BF16 tables swappable | 4-bit affine g64 |
| Vision | separate `mmproj` BF16 (official bytes) | tower inside the package, BF16 (official bytes) |
| Tokenizer and template | derived from GGUF metadata; template from an earlier official revision (rendering-equivalent) | **official `tokenizer.json` and template, byte-identical to the pinned revision** |
| Provenance | MODERATE | MODERATE (stronger) |
| MTP | bundled, unused by Splash | absent (none to carry) |
| Splash support | verified upstream; M1-tuned K-quant decode tiles | verified upstream; used for 1.7.7's state-reuse measurement |
| Acquisition and hash checks | 3 files, LFS SHA-256 | 19 files (7 shards ≤ 5 GiB), LFS SHA-256; easier resume |
| Draft, reasoning, context, PLE streaming, future telemetry | same engine paths | same |

## Recommendation: MLX 4-bit (`mlx-community/Qwen4-35B-A3B-4bit` @ `8f55c01`)

It is the cleanest overall Q4 product:

* one package carries text, the official BF16 vision tower and Qwen's own tokenizer, template and processor values,
  each verifiable byte for byte against the pinned official revision;
* the stronger provenance of the two;
* about 3 GiB less memory and 3.6 GiB less disk;
* equal single-request speed and better concurrency upstream;
* no unused MTP block;
* smaller shards for verified, resumable acquisition.

**Caveat (not yet measured):** MLX 4-bit quantizes the QSA indexer, hyper-connection mixes, attention and embeddings to
4 bits, where the GGUF keeps most of them at 8 bits or BF16. That could cost quality on long agent work. M3/M6 must
judge it on real tasks. If they find a fidelity problem, the fallbacks are, in order:

1. `mlx-community/Qwen4-35B-A3B-6bit` (42.9 GiB, same packaging and provenance);
2. this GGUF UD-Q4_K_M with `mmproj-BF16`.

Both pass Splash's checks.
