# M17: 0.2.0 second model, Qwen4-35B-A3B Abliterated

DwarfStar Q4 gains a second, optional model: an abliterated Qwen4-35B-A3B (its refusal direction removed). The default
model, its profiles and every 0.1.x behaviour are unchanged. One model is loaded at a time.

## Choice

Most abliterated Qwen4-35B-A3B builds are GGUF. The one MLX 4-bit build found
(`Shiftedx/Qwen4-35B-A3B-MLX-4bit-Abliterated`) differs from `mlx-community`'s layout (a `language_model.` prefix,
8-bit gates, 386 n-gram tensors) and publishes only a thin self-benchmark, so it was not taken.

`SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` @ `8e83888d9935112e126c806a859fa32c17a6cba7`, variant `UD-Q4_K_XL`:

* abliteration by tensor transplant into Unsloth's official `unsloth/Qwen4-35B-A3B-GGUF` UD-Q4_K_XL: 78
  residual-stream write projections in layers 8-33 abliterated from BF16 and requantized with Unsloth's imatrix to the
  original per-layer types; 834 of 912 tensors byte-identical to the official quant;
* the official BF16 `mmproj` vision projector, untouched;
* Apache-2.0 (as the base model); the publisher reports refusals 99% to 10% (thinking off), KLD 0.037 and 92% same
  top token against the official UD-Q4_K_XL. Q4 did not re-measure these.

Splash 1.7.7-m1 serves GGUF Qwen4 since M9 (`--model-dir` the shard folder, `--mmproj` the projector), so no runtime
change was needed.

## Change

* `config/models/qwen4-abliterated.json`: the model, port 8131, served id `qwen4-35b-a3b-abliterated`, the three pinned
  files with SHA-256, the same DFlash2 draft pin as `qwen4` (one copy on disk), `format: gguf`, `serve.gguf_dir` and
  `serve.mmproj`; its own `capability_status` (an override with a reason, so the doctor no longer shows qwen4's MLX
  validations for it); Splash's measured memory plan; M17's measurements.
* `config/profiles.json`: `qwen4-abliterated-off|low|high|xhigh`. The default profile stays `qwen4-low`.
* `instance.server_command`: GGUF argv (`--model-dir <target>/<gguf_dir>`, `--mmproj` unless `language_only`); the MLX
  argv is unchanged.
* `bin/dsq4 model acquire [--model ID]`: every catalog model by default (it previously acquired only the first);
  `--model` for one.
* Seal, release-check and release manifest list every catalog model's port, not a fixed 8130.
* The Workstation gives the model a colour and a guide line; its four Zed entries are `Q4 · Qwen4-35B-A3B Abliterated
  <EFFORT>`.
* `scripts/validate/target.py`: the live validators (bring-up, tool round trip, profiles, vision, Workstation image,
  agent task, prefill) target `DSQ4_VALIDATE_MODEL` (a catalog id; `qwen4` by default), taking port, served name, log
  folder and profile from the catalog.

## Results

Acquisition: 37,142,186,528 bytes from the pinned Hub revision, every file's SHA-256 verified; one broken pipe after
20 GB, resumed from the kept `.partial` files.

Memory, Splash's own plan at 128K: target weights 22.49 GiB, draft 0.38, vision 0.84, INT8 KV 1.35, buffers 2.69:
27.75 GiB planned, 29.25 required (51.84 GiB Metal working set). Device memory 25.5 GiB at ready, 26.3 GiB peak at 32K.

| Check (live, Splash 1.7.7-m1, one request at a time) | Result |
|---|---|
| Start | 30.8 s after download, 11.1 s warm (through the Workstation's switch) |
| M2 bring-up: greedy arithmetic twice, code, follow-up, reasoning off vs low | all correct, repeatable |
| Tool round trips: auto, required, named, stress arguments, reasoning with tools | 5 of 5, arguments byte-exact, none rejected |
| M4 vision: text, spatial, code screenshot, text prompts | 8 of 8; image token costs as predicted |
| M5 profiles OFF, LOW, HIGH, XHIGH: arithmetic, code, reasoning, image, tool | 20 of 20 |
| Prefill, needles at 8K and 32K | 628 and 553 tok/s (MLX model: 687 and 602); both needles; follow-ups re-prefill 63-70 tokens |
| Decode | 75-117 tok/s on 178-198-token replies; 63-68 tok/s mean in the agent session |
| Agent, two turns on M3's failing palindrome project (HIGH) | bug fixed, mixed-capitalization test added, 5 tests pass; 91 s; DFlash2 acceptance 38% |
| Agent with an image (LOW) | value and bug read correctly |
| Workstation image chat; follow-up after a service restart | answered; image served back byte-identical; same agent session resumed |
| Switch qwen4 → abliterated (service API) and back (CLI) | 12 s and 14 s; the other model stopped first |
| Zed entries | four added; production's seven `DwarfStar ` entries and every other setting unchanged |

Not validated on this model: images pasted in Zed (the agent path Zed uses was validated), contexts beyond 32K, and
the publisher's refusal and divergence figures.

The agent checks ran in Full Auto, the approval mode this installation is set to; the mode is the user's choice and was
not changed.

## Observed

A switch whose target's generated configuration is stale (the catalog changed after `setup`) stops the running model
and then refuses to start the target, leaving nothing running. `bin/dsq4 generate` (run by `setup`) fixes the target;
checking it before stopping would be the better order. Unchanged in 0.2.0.

Evidence: `~/AI/DwarfStar-Q4/Manifests/evidence/m17/` (acquisition, `/status`, each validator's output, agent
transcripts' summaries, switch journals, production snapshots before and after the Zed change).
