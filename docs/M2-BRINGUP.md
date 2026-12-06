# M2: first real Qwen4 bring-up

Date: 2026-12-06. The full evidence (Splash's raw `/status` at ready and after the tests, every request's result,
production snapshots before and after, and both guard outputs) is in `~/AI/DwarfStar-Q4/Manifests/evidence/m2/`.

## Acquisition (explicit, verified, Q4-only)

| | Source | Pinned revision | Size | Verification |
|---|---|---|---|---|
| Runtime | `paperniuk/splash` release `1.7.7-m1` | commit `cfffd2a35c9794ef33eab85664c33eb8f177c944` | tarball 131,607,815 B | tarball SHA-256 `81d82add18263a8cbe487519361edafbec955fb1344f58cb7a0fcbe5152704f2`; engine `2828572a72224143b3b9e64023895649a23b54fdcb1b0d5877547baea7d8358f` and metallib `ace0a76440e8c6ba891387c24e22f199dcd10a9fa7a55e94703dc50c3d5e4224` equal the published hashes; promoted only after that |
| Target | `mlx-community/Qwen4-35B-A3B-4bit` (vision-capable, kept whole) | `8f55c0174eea7d6ee46ccaefdc1b59b219800209` | 19 files, 32,179,115,760 B | every file: size, plus LFS SHA-256 (8 files) or git blob SHA-1 (11 small files); `dsq4 model verify --full` passes |
| Draft | `RadixArk/Qwen4-35B-A3B-Dflash2` | `cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7` | 4 files, 790,333,844 B | same rules; **license not stated by the repository: local use only, never redistributed** |

* Downloads use `resolve/<full commit>` URLs and resumable `.partial` files, verified before an atomic rename. A
  `DSQ4-COMPLETE.json` marker is written last, with a manifest in `<assets>/Manifests/models/`.
* No Hugging Face cache was used. The pre-existing shared `~/.cache/huggingface` was unchanged.
* No GGUF, no MLX 6-bit and no projector was downloaded.

## Launch (text only, 128K, one request at a time)

`bin/dsq4 runtime --model qwen4 start` runs the packaged launcher with `--model-dir <MLX dir>`, `--draft-model <draft dir>`,
`--language-only`, `--offline`, `--max-context 131072` and `--verify-rows all` on 127.0.0.1:8130. It sets:

* `HOME` = `~/Library/Application Support/DwarfStar-Q4/runtime/splash-home`
* `SPLASH_DATA_DIR` = `~/Library/Application Support/DwarfStar-Q4/runtime/splash-data`
* `TMPDIR` = `~/Library/Caches/DwarfStar-Q4/splash-tmp/`
* `HF_HOME` inside the Splash home, with the Hub offline.

Where Splash put its state, observed:

* serve records and locks: `splash-home/Library/Application Support/Splash/runtime/serve-8130.{json,lock}`, `serve.lock`;
* the prepared model (links) and the thinking key: `splash-data/models/…`, `splash-data/thinking.key`;
* SSD cache quota: `splash-tmp/` (unused by these short requests).

Nothing Splash-, calibration-, Qwen- or Q4-named was created anywhere else in the home folder. No global
`~/Library/Application Support/Splash` exists. The engine had no file open outside Q4's roots.

**Load:** launcher start to ready in **36.2 s** on the first start. That covers preparation (reading each file once
for its digest), weights loaded in 4.33 s, and 12 warm-up steps.

**Identity:**

* Ready line: `Ready · mlx-community/Qwen4-35B-A3B-4bit · context 128K · text only`;
* served as `qwen4-35b-a3b`, `max_model_len` 131072, `vision: false`;
* reasoning efforts `low`, `high`, `xhigh` (default `high`; `off` accepted);
* model path is the pinned Q4 directory; KV identity int8, token-major; no GGUF path, no missing-tensor warning, no
  fallback;
* precision: original MLX weights, int8 KV, int8 cached states, bf16 activations, Apple GPU family 7 (24 cores).

## Splash's measured memory plan (first measurement)

| | Measured (Splash `/status`) | M1 estimate |
|---|---:|---:|
| Target weights | **18.41 GiB** (19,766,936,576 B) | 18.41 GiB |
| Draft weights | **0.38 GiB** (406,208,512 B; the file is 0.74 GiB) | 0.74 GiB |
| Vision tower | 0 (text only; installed, not loaded) | 0.83 GiB if loaded |
| KV | 11,040 B/token int8 (pages of 32 tokens, 353,280 B) → 1.35 GiB at 131,072 tokens; allocated on demand (91 MiB at ready) | ~1.4 GiB |
| n-gram (PLE) table | 10.73 GiB streamed from the SSD; 198 MiB row cache | streamed; ≤ 0.25 GiB |
| Routed experts | resident (17,281 MiB, `--expert-memory auto`) | resident |
| Prefill / decode / lane / pipeline / overhead / staging | 1.22 / 0.38 / 0.13 / 0.25 / 0.50 / 0.02 GiB | ~4 GiB together |
| **Fixed runtime** | **21.34 GiB** | — |
| **Planned at 128K** (fixed + full KV) | **~22.7 GiB** | ~25.6 GiB |
| Measured device memory at ready / peak | 20.62 GiB / 21.04 GiB (engine footprint 21 GB) | — |
| After the tests | 20.80 GiB current, peak unchanged | — |

The M1 estimate was about 3 GiB conservative: buffers came in at about 2.5 GiB rather than 4 GiB, and Splash's draft is
half the file's size. Splash sizes the rest of its budget dynamically: hard budget 50.8 GiB, ~29.5 GiB dynamic, KV and
cached states grow on demand. Metal's recommended working set on this Mac is 51.84 GiB.

## Generation (greedy, `--verify-rows all`, one request at a time)

| Request | Output | Prompt / completion tokens | TTFT | Decode | Draft accepted |
|---|---|---|---:|---:|---:|
| `What is 17 * 23? Answer with only the number.` (reasoning off) | `391` | 39 / 4 | 0.18 s | (4 tokens) | 2 of 7 |
| same, again | `391`, identical (**deterministic**) | 39 / 4 (32 cached) | 0.04 s | (4 tokens) | 2 of 7 |
| palindrome function (reasoning off) | correct, 3 lines, ignores case and non-alphanumerics | 45 / 44 | 0.18 s | 134.6 tok/s | 37 of 42 (88%) |
| follow-up "make it ignore case and non-alphanumerics" | the same (already correct) code | 117 / 44, **64 cached** | 0.19 s | 142.3 tok/s | 37 of 42 |
| "Is 221 prime?", reasoning **off** | "No. 221 equals 13 × 17 …" | 42 / 23, 0 reasoning tokens | 0.17 s | 103.9 tok/s | 18 of 28 |
| same, reasoning **low** | "No. 221 = 13 × 17 …" | 41 / 41, **12 reasoning tokens** ("221 = 13 × 17.") | 0.17 s | 106.4 tok/s | 33 of 49 |

Splash's own totals over the session: decode 123.5 tok/s, prefill 256 tok/s (prompts are tiny, so prefill is not
meaningful here), TTFT p50 169 ms / p95 189 ms, inter-token p50 7.8 ms, draft acceptance 73.7% (129 of 175). The upstream
figure of ~120 tok/s (short code prompts, reasoning off) was context, not a gate; nothing pathological.

**Prefix reuse:** the follow-up reused 64 of the 89 tokens of the earlier turn (prompt 45 + reply 44), with state from
memory, ending at `prefix_end`. The rest was prefilled again. The likely cause, not yet investigated, is that the
template's rendering of a reasoning-off history turn differs from the tokens the model generated. M3's tokenizer and
template work covers it.

## Mutual exclusion (real processes)

* **Before loading:** production's guard (its own unmodified code, read-only, temporary roots) found no runtime.
* **While Q4 ran:** production's guard found the real Q4 Splash server (PID 30641, `python3 … -m server.server`) and
  engine (PID 30709, `engine/splash`) and **refused a production start**: "Another heavyweight runtime is running (PID
  30641). Stop it first; DwarfStar changed nothing."
* **Q4's guard** classified both live processes as Q4's. With a simulated production Splash server, it refused: "Production
  DwarfStar has a model loaded (PID 99999). DwarfStar Q4 will not load Qwen4 alongside it …". A second Q4 `start`
  returned `already_running`.
* **After stop:** no Splash process, port 8130 closed, and production's guard allows a start again. Neither guard was
  weakened.

## Production integrity

`scripts/validate/production_integrity.py compare` shows production identical to the snapshot taken before M2:

* HEAD `7645db7`, the checkout, the installed app, data, runtimes, the global Oh My Pi install, Zed settings, assets
  (models included), caches and logs;
* no Q4-named file inside production roots, and no global Splash directory;
* `changed-since` the M2 start marker: 0 production files changed (content or metadata).

## Not done in M2 (by design)

Agent and Zed connection, vision testing, telemetry beyond request metrics, 1M context, performance tuning, benchmarks.
