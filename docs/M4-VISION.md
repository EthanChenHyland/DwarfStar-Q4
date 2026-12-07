# M4: vision bring-up (still images)

Date: 2026-12-06. The evidence is in `~/AI/DwarfStar-Q4/Manifests/evidence/m4/`, which is never part of Git:

* every request's answer, usage and Splash's per-request line;
* `/status` at ready and at the end;
* the Workstation and agent runs, and the Zed session check;
* production snapshots and the guard output.

Nothing was tuned: not the draft, context, kernels, cache, concurrency or quantization. The target, draft, their
revisions, the 128K context, the reasoning defaults and the runtime binary are unchanged.

## How the pinned Splash serves vision (traced in the installed runtime and the `cfffd2a` source)

* **Enablement.** `install/upstream.py` `mlx_target(repo, language_only)` serves images unless `--language-only` is
  passed, or the family has no tower. `Qwen4-35B-A3B` has one (`install/families.py`, `vision=True`, Qwen image
  format). `--language-only` was the only thing suppressing vision. Q4 drops it through `serve.language_only: false`;
  no other launch flag changes.
* **Tower loading.** The MLX target keeps its tower in its own checkpoint, so there are no extra files and no
  `--mmproj`. Splash takes the shards that hold tower tensors (`model.vision_tower.*`: 333 tensors, all BF16,
  893,142,496 bytes, in shards 6–7). The engine's `vision-check` refuses quantized or non-BF16 towers;
  `runtime/model/VisionLoader.cpp` binds `patch_embed`, `pos_embed`, 27 blocks and the merger. The first start
  re-prepared the model with the tower and ran `vision-check`, taking 27.8 s against 12.7 s warm text-only.
* **Processor.** `preprocessor_config.json` (`Qwen2VLImageProcessorFast`: 16 px patches, 2×2 merge, mean and std 0.5) is
  required and validated. `server/images.py` decodes the image, converts it to RGB (transparent pixels onto white),
  resizes it with bicubic "smart resize", and digests it for caching. The engine normalizes it and runs the tower on
  Metal.
* **Image formats.** JPEG, PNG, WebP and GIF, only as base64 `data:` URLs (`image_url`/`input_image` parts). A `file:`
  or `http:` URL is refused with 400 "only data: image URLs are supported". Limits:
  * 32 MiB per image;
  * at most 32 MP decoded;
  * aspect ratio at most 200;
  * JPEG scans capped.
* **Size and resolution.** Sides are rounded to multiples of 32 px within `--max-image-pixels` (default and maximum
  4,194,304; at least 65,536, upscaling small images).
* **Token accounting.** The template renders `<|vision_start|><|image_pad|><|vision_end|>` per image. Splash widens the
  pad to (H/32) × (W/32) merged tokens. Measured costs, prompt tokens with the image minus the same text without it,
  equal (H/32) × (W/32) + 2 exactly: 102, 152 and 182.
* **Template.** Qwen4's own template, unchanged. Image and video parts are recognized; video is not served.
* **Memory.** The tower is planned resident (`vision_weights_bytes`, part of `fixed_runtime_bytes`). Splash keeps a
  256 MiB prepared-image cache and reuses an image's encoder output when the same image is sent again.

## Test images (synthetic, `tests/fixtures/vision/`, from `scripts/validate/vision/make_images.py`)

| | Size | Content |
|---|---|---|
| A `text.png` | 640 × 160 | "Q4 VISION TEST 731" in large black Helvetica |
| B `shapes.png` | 480 × 320 | Red circle on the left, green triangle at the top right, blue square below the triangle |
| C `code.png` | 640 × 288 | Editor-like `billing.py`: `TIMEOUT_MS = 4500`; `total()` assigns `result = p` instead of adding |

## Direct Splash tests (greedy, reasoning off, one request at a time; `scripts/validate/vision/direct_vision.py`)

| Test | Answer | Pass | TTFT | Decode |
|---|---|---|---:|---:|
| A: "What exact text is shown in the image?" | `Q4 VISION TEST 731` | ✓ | 0.40 s | 104.3 tok/s |
| B: shape on the left | `red circle` | ✓ | 0.50 s | (3 tokens) |
| B: shape above the square | "…a **green triangle**." | ✓ | 0.10 s (image reused) | 66.7 tok/s |
| B: how many shapes | `3` | ✓ | 0.10 s | (2 tokens) |
| C: value of `TIMEOUT_MS` | `4500` | ✓ | 0.50 s | (5 tokens) |
| C: the bug | "line 6: `result = p` should be `result += p` … returns only the final price" | ✓ | 0.10 s | 81.8 tok/s |
| Text: 17 × 23 | `391` (as in M2) | ✓ | 0.10 s | (4 tokens) |
| Text: palindrome function | correct, `isalnum` | ✓ | 0.10 s | 141.4 tok/s (M2: 134.6) |

* Splash does not report image preprocessing on its own; it is inside prefill.
* A new image costs about 0.3–0.4 s more to first token than text. A resent image is served from Splash's image cache.
* Draft acceptance over the vision session was 43.1% (606 of 1,407).
* Decode averaged 82 tok/s, and no tool calls were rejected.

## Memory (Splash's own plan and device counters)

| | M2, text only | M4, vision |
|---|---:|---:|
| Target weights | 18.41 GiB | 18.41 GiB |
| Draft | 0.38 GiB | 0.38 GiB |
| Vision tower | 0 | **0.84 GiB** |
| KV | 11,040 B/token, on demand (1.35 GiB at 128K) | unchanged |
| Buffers (prefill, decode, lane, pipeline, overhead, staging) | 2.5 GiB | unchanged |
| n-gram table | 10.73 GiB streamed, 198 MiB row cache | unchanged |
| Fixed runtime | 21.34 GiB | **22.18 GiB** |
| Device memory at ready / peak | 20.62 / 21.04 GiB | **21.46 / 21.88 GiB** |
| Peak during and after image requests (whole session, including the agent and Zed) | — | **22.03 GiB** |

**128K remains safe.** Fixed runtime 22.18 GiB plus full KV at 128K (about 1.35 GiB) is about 23.5 GiB, against
Splash's 50.8 GiB hard budget. Q4's admission now counts the tower (`projector_gib` 0.83) and requires 26.88 GiB in
total.

## Client image input (offered only after the direct tests passed)

Q4 offers image input only when Splash serves the tower and `serve.image_input` is true (`catalog.image_input`). The
agent provider then declares `input: [text, image]`; before that it declared `[text]`. The Workstation shows the attach
button only for such a model.

* **Workstation chats.** Attach, or paste, PNG, JPEG, WebP or GIF: at most 4 images, 8 MB each. The signature is checked
  against the declared type.
  * Images are kept once, content-addressed, in `<Q4 data>/chats/<id>/images/<sha256>.<ext>` (mode 0600). The message
    records the name, type and size, never the bytes.
  * They are sent to the agent as native ACP image blocks, and served back only by a validated stored name.
  * POST bodies are capped at 48 MiB. Deleting a chat moves its images with it; a fork copies the images it references.

  Live, through the service API: the code screenshot was answered `4500`, and the image was served back
  byte-identical. After a service restart, the image was still listed and served, and the follow-up resumed the
  **same** agent session and explained the bug from the earlier image. The UI showed the thumbnail, and a pasted image
  produced a preview that could be removed. The synthetic chat was deleted and the trash emptied.
* **Agent (ACP and Oh My Pi).** Q4's Oh My Pi copy advertises `promptCapabilities.image` and turns ACP image blocks into
  prompt images, kept in `<workspace>/.omp-dsq4-*/blobs`. Its OpenAI-compatible provider sends them as `image_url` data
  URLs because the model declares image input. Live:
  * an attached screenshot gave `4500`;
  * asked about `shapes.png` in the workspace, the agent used its own `read` tool, which returned a typed image, and
    answered red circle and 3 shapes;
  * no new transport was built.
* **Zed.** Zed 1.22 reads `promptCapabilities.image` and sends pasted images to ACP agents. Live, an image pasted into a
  `Q4 · Qwen4-35B-A3B HIGH` thread arrived as a native image (`image/jpeg`) and was read as `Q4 VISION TEST 731`. The
  session sits in the workspace's `.omp-dsq4-*` folder; Q4's discovery finds it and production's does not.

## Path isolation

* Splash takes only inline `data:` images, so a request cannot make it read a file or a URL.
* The agent's `read`, `write` and `edit` are limited to the workspace by the workspace guard, which resolves symlinks.
  Its shell runs in the seatbelt sandbox, which denies every production root.
* Workstation images live only in Q4's data root and are served only by validated stored names. A traversal name
  returns 404.
* Image caches: Splash's is in memory; its SSD cache is in Q4's cache root; agent blobs are in Q4 workspaces.
* No Q4 file exists under production roots (integrity proof).

## Guards and production

* With vision-enabled Q4 running, production's own guard found its server and engine and **refused** a production
  start. A second Q4 start returned `already_running`. The engine had no file open outside Q4's roots and system
  paths.
* After M4, production is identical to the post-M3.5 baseline:
  * HEAD `7645db7`; app, data, runtimes, global Oh My Pi, assets, caches and logs unchanged;
  * its 7 Zed entries unchanged;
  * 0 files changed since the M4 start;
  * no Q4 file in its roots and no global Splash folder.

## Tests

`tests/test_vision.py`, model-free, covers:

* when image input is offered;
* the provider's declared input and the launch flag;
* that nothing else in the launch changes;
* the catalog payload and admission;
* fixture dimensions and token cost, plus Splash's own resize where the runtime is installed;
* Workstation image storage, refusals and stored names;
* ACP image blocks and metadata-only records;
* refusal while a model does not take images;
* fork copies, Q4-only paths and the request cap;
* the doctor's layered vision rows.

Live checks stay in `scripts/validate/vision/`.

## Limitations

* Still images only: no video, and no PDFs as images.
* Requests with many images, image-heavy long contexts and image speed were not measured.
* Image preprocessing time is not reported separately by Splash.
* Zed delivers pasted images as JPEG. TTFT was 5.0 s for that turn, which included the agent's system prompt.
