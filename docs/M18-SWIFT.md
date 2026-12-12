# M18: 0.3.0 third model, Swift Qwen4-35B-A3B, and the agent binding fix

DwarfStar Q4 gains a third, optional model: UkisAI's Swift, a fine-tune of Qwen4-35B-A3B trained to overthink less. The
default model and profile are unchanged. Adding it exposed a defect in how the agent bound any model but the default.

## Choice

Audited from metadata and file headers before any download:

* **UkisAI's MLX 4-bit build was not taken.** Its layout differs from Q4's MLX target: a `language_model.` prefix, 128
  n-gram shards instead of 16, 8-bit router gates, F16 scales and split hyper-connection weights. Splash names some of
  these, but it was not tried.
* **`ukisai/Swift-Qwen4-35B-A3B-GGUF` @ `660ec6cb76afef682697c24d03c331ee2d9c0d05`, variant `Q4_K_XL`, was.** Its first shard has the same 911 tensor names,
  GGML types and shapes as the abliterated GGUF Q4 already serves, the same tokenizer and chat-template metadata, and
  its second shard (the IQ4_NL n-gram table) is byte-identical. Apache-2.0 by its model card. The source repository's
  card metadata says `gated: true`, but the Hub reports both repositories as not gated.

## Change

* `config/models/qwen4-swift.json`: port 8132, served id `qwen4-35b-a3b-swift`, three pinned files with SHA-256, the
  same draft pin, its own measurements and `capability_status`. Profiles `qwen4-swift-off|low|high|xhigh`.
* `acquire.shared`: a file whose pinned SHA-256 and size another completed model directory records is cloned (APFS) and
  re-hashed instead of downloaded.
* **Agent binding.** `agent.py` passed `--model dsq4-local/qwen4-35b-a3b`, and `acp/infrastructure.ts` bound that same
  id, for every profile. The abliterated model's provider file does not declare it, so the bind threw, the extension
  recorded a `collection_error`, and the session went on with the agent's stock transport: no repetition guard,
  recovery or receipts. All six abliterated sessions on record logged it; both multi-step ones made 12 model calls
  each with no guarded request. None of 195 default-model sessions did. Both places now use the profile's own model.
  Receipts also dropped the added models' profile names; the pattern now accepts them.
* `tests/js/guard_binding_fixture.ts` runs the real extension on the generated files of all twelve profiles; it fails
  on the 0.2.1 code.
* `scripts/validate/swift_compare.py`; `perf/agent_perf.py` and `m13/agent_checks.py` take `DSQ4_VALIDATE_MODEL`.

## Results

25,621,928,032 bytes downloaded, 11,520,258,240 cloned, every file's SHA-256 verified. Splash plans 27.75 GiB at 128K,
the same as for the abliterated GGUF; device memory 25.5 GiB at ready, 27.4 GiB at 32K, and 33.0 GiB after nine agent
runs filled the prefix cache.

| Check (live, Splash 1.7.7-m1, one request at a time) | Swift |
|---|---|
| Start | 29.3 s after download, about 10 s warm |
| M2 bring-up, tool round trips, vision, M5 profiles | all correct; 5 of 5; 8 of 8; 20 of 20 |
| Prefill, needles at 8K and 32K | 655 and 579 tok/s; both needles; follow-ups re-prefill 63-70 tokens |
| Agent receipts (HIGH task, LOW image) | correct; one receipt per request; also re-run on the other two models |
| Workstation image chat, follow-up after a service restart | answered; image served back identical; same agent session |
| Switching between the three models (CLI and service) | every switch ready; loads of 10-13 s |

### Against the other two models

`swift_compare.py`: ten problems, greedy. Output tokens (correct of 10):

| | LOW | HIGH | XHIGH |
|---|---|---|---|
| Default, MLX 4-bit | 7,505 (10) | 8,711 (10) | 9,965 (10) |
| Abliterated GGUF | 6,681 (10) | 8,388 (9) | 10,122 (10) |
| Swift GGUF | 5,486 (10) | 7,280 (10) | 8,473 (10) |

M6's three-bug ledger project through the agent, three runs per cell at the product's sampling; every run fixed it.
Median seconds (median output tokens):

| | LOW | HIGH | XHIGH |
|---|---|---|---|
| Default, MLX 4-bit | 145 (8,634) | 190 (11,858) | 219 (14,766) |
| Abliterated GGUF | 82 (4,219) | 78 (3,985) | 116 (6,306) |
| Swift GGUF | 67 (3,928) | 89 (4,969) | 81 (4,668) |

The abliterated GGUF is the closer control: same quantization recipe, not trained for brevity. Against it Swift used
13-18% fewer tokens on the problems and had a similar agent time (median 81 s against 92 s over nine runs). Both GGUFs
used far fewer tokens than the MLX default on the agent task. Why the MLX build deliberates longer was not
investigated; its runs also vary most (70-402 s). One task and three runs per cell are too few for a general claim.

Decode is slightly slower than the MLX model: about 114 against 130 tok/s on the problems. Draft acceptance is like the
other models' (67-70% on the problems, 36-41% in the agent).

## Not validated

Contexts beyond 32K on this model, images pasted into Zed itself (the agent path Zed runs was), and UkisAI's published
benchmark figures. The agent ran in Full Auto, the mode this installation is set to; it was not changed.

Evidence: `~/AI/DwarfStar-Q4/Manifests/evidence/m18/`.
