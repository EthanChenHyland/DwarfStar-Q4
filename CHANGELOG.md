# Changelog

DwarfStar Q4 versions are independent of DwarfStar's and are never compared with them.

## 0.4.0, 2026-12-12: the default model stops overthinking

The default model's weights change; its profiles, port, context, draft, Splash and prompts do not. Release notes:
[docs/RELEASE-NOTES-0.4.0.md](docs/RELEASE-NOTES-0.4.0.md); engineering record: [docs/M19-OVERTHINKING.md](docs/M19-OVERTHINKING.md).

* **Fixed: the default model deliberated far too long in agent work**, up to the reasoning limit on simple tasks. A large
  part of the cause was its uniform 4-bit conversion, which also quantized the small, sensitive dense path to 4 bits.
  The target is now `mlx-community/Qwen4-35B-A3B-oQ4e-mtp` @ `b2ba2a3`, which keeps that path at 8 bits: nine LOW agent
  runs took 50K output tokens and 14.5 minutes instead of 134K and 36.
* `model acquire` can take single files from a second pinned repository, and clones small files it already has by git
  blob hash. The target's tokenizer, chat template and image processor files are the earlier target's.

## 0.3.0, 2026-12-11: third model, Swift Qwen4-35B-A3B; agent guard fix

A feature release; the default model and profile are unchanged. Release notes:
[docs/RELEASE-NOTES-0.3.0.md](docs/RELEASE-NOTES-0.3.0.md); engineering record: [docs/M18-SWIFT.md](docs/M18-SWIFT.md).

* **Fixed: the abliterated model's agent sessions ran outside Q4's guarded transport in 0.2.0 and 0.2.1**, without the
  repetition guard, bounded recovery or inference receipts. The agent named and bound `qwen4`'s served id whatever the
  profile. Every profile's agent now binds its own model; a test runs the real extension for all twelve profiles.
* A third, optional model: `ukisai/Swift-Qwen4-35B-A3B-GGUF` @ `660ec6c` (Q4_K_XL GGUF and its vision projector,
  Apache-2.0), a fine-tune of Qwen4-35B-A3B trained to overthink less, on port 8132 with the same Splash and draft,
  profiles `qwen4-swift-off|low|high|xhigh` and four Zed entries.
* `model acquire` clones a file another installed Q4 model already holds (same SHA-256, re-hashed) instead of
  downloading it: Swift's n-gram shard is the abliterated model's, so 25.6 GB is fetched instead of 37.1 GB.
* Inference receipts name the added models' profiles (they were dropped as unknown).
* The abliterated model's n-gram table is labelled IQ4_NL, which is what the file holds (it said BF16).

## 0.2.1, 2026-12-11: transactional model switching

A stabilization patch; no model, runtime, agent, profile, default or setting change. Release notes:
[docs/RELEASE-NOTES-0.2.1.md](docs/RELEASE-NOTES-0.2.1.md).

* A switch checks the destination model before stopping the running one: its generated configuration (rewritten from
  the catalog when stale), verified files, pinned runtime hashes, ports, other runtimes and memory (counting the
  running model's memory as freed). Any failure keeps the running model and leaves the selected and active profiles
  unchanged; 0.2.0 stopped the running model first, so a stale configuration left no model running.
* If the destination fails to start or to become healthy after the stop, the previous model is started once and the
  error says whether that worked. There is no retry loop.
* The selected and active profiles are stored only once the destination is ready. The Workstation and
  `bin/dsq4 switch` share one switch; the Workstation shows a "Check destination" stage.
* The abliterated model's capability statuses record Zed image input (validated) and its context validation (through
  32K; longer contexts not validated).

## 0.2.0, 2026-12-10: second model, Qwen4-35B-A3B Abliterated

A feature release; the default model and every 0.1.x behaviour are unchanged. Release notes:
[docs/RELEASE-NOTES-0.2.0.md](docs/RELEASE-NOTES-0.2.0.md); engineering record: [docs/M17-ABLITERATED.md](docs/M17-ABLITERATED.md).

* A second, optional model: `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` @ `8e83888` (UD-Q4_K_XL GGUF and the official
  vision projector, Apache-2.0), served by the same Splash with the same DFlash2 draft on port 8131, with profiles
  `qwen4-abliterated-off|low|high|xhigh` and four Zed entries. Its refusal direction is removed. One model runs at a time.
* GGUF targets serve with `--model-dir <target>/<gguf_dir>` and `--mmproj`; the MLX command line is unchanged.
* `bin/dsq4 model acquire` fetches every catalog model (it fetched only the first); `--model ID` for one.
* Seal, release-check and the release manifest list every model's port.
* Each model carries its own capability statuses: the doctor shows for the new model only what M17 validated on it.
* Live validators take `DSQ4_VALIDATE_MODEL` (a catalog id; `qwen4` by default).

## 0.1.3, 2026-12-10: Models page fix

A patch release; no model, runtime, agent, profile or setting change. Release notes:
[docs/RELEASE-NOTES-0.1.3.md](docs/RELEASE-NOTES-0.1.3.md).

* The Workstation's Models page drew a fixed list of production DwarfStar's older model files and failed on Q4's
  catalog, so it stayed empty. Its storage panel now lists the catalog's own assets (the model folder and the draft).
  A headless test renders the page from the service's real catalog.
* The known limitations and README now state what each tool-approval mode allows. 0.1.2 said Full Auto still refused
  writes to production DwarfStar; it does not: Full Auto runs without a sandbox and refuses only git push and
  git-configuration tampering.

## 0.1.2, 2026-12-10: DFlash2 licence re-pin

A licensing and reproducibility patch; no feature, model behaviour, quality or speed change. Release notes:
[docs/RELEASE-NOTES-0.1.2.md](docs/RELEASE-NOTES-0.1.2.md).

* The Qwen4 DFlash2 draft (`RadixArk/Qwen4-35B-A3B-Dflash2`) is pinned at `162f0a5`, the upstream revision that adds
  the Apache-2.0 licence. Its weights (`model.safetensors`, SHA-256 `50dd263e…`) and `config.json` are byte-identical
  to the earlier pin `cb9d9b2`, so the draft Splash loads is unchanged.
* `bin/dsq4 model acquire --yes` reuses byte-identical files already installed under an earlier pin (APFS clone,
  re-hashed against the new pin) and downloads only what changed: an existing installation moves to the new pin with a
  15 KB download instead of 790 MB. It also refreshes the verified-files record the model start checks.
* `bin/dsq4 storage --remove-superseded [--apply]` removes the earlier pin's directory once the new one is complete and
  re-verifies (dry run by default; nothing referenced is ever removed).
* The "unclear draft licence" limitation is gone; third-party notices list the draft as Apache-2.0.

## 0.1.1, 2026-12-10: setup patch

A patch release; no feature, model, runtime, profile, context, telemetry, network or edit change. Release notes:
[docs/RELEASE-NOTES-0.1.1.md](docs/RELEASE-NOTES-0.1.1.md).

### Setup

* `bin/dsq4 setup` now verifies this checkout's own links (`acp/vendor/omp`, `agent-tools/state`,
  `agent-tools/cache`) on every run, whatever the shared installation says. A second checkout on a Mac that already
  has DwarfStar Q4 no longer ends with doctor's "Agent sources link" error and a missing browser tool. Missing links
  are created, links pointing elsewhere or at nothing are repaired, a real file or folder in a link's place is
  refused and kept, a correct link is left untouched.
* Doctor's "Agent sources link" row checks where the link points, not only that it exists.
* Doctor and setup recognise Zed's `Q4 · ` entries that run another Q4 checkout on the same Mac (ready, and named)
  instead of reporting them as not applied.

### Agent runtime

* Q4 accepts its Oh My Pi copy only as the pinned tree and bundle: `agent-runtime import` refuses a tree that differs
  from the pin, `agent-patch --apply` refuses a bundle that is not the pinned published one, and `agent-runtime
  verify` requires the pinned patched hash. A shared or global install carrying another project's edits can no
  longer become Q4's agent.

### Documentation

* Third-party notices list every component's licence and what this repository holds (pins only). The DFlash2 draft's
  repository has published an Apache-2.0 licence for weights byte-identical to Q4's pinned revision.
* README: install from a clone, second checkouts, licences.

## 0.1.0, 2026-12-10: first release

The first tagged release of DwarfStar Q4: a local coding-agent workstation for Qwen4-35B-A3B on an Apple-Silicon Mac,
derived once from DwarfStar v1.1.1 (`7645db7`, see [docs/PROVENANCE.md](docs/PROVENANCE.md)) and isolated from it.
Release notes: [docs/RELEASE-NOTES-0.1.0.md](docs/RELEASE-NOTES-0.1.0.md).

### Qwen4 runtime

* Qwen4-35B-A3B as the pinned MLX 4-bit conversion (`mlx-community/Qwen4-35B-A3B-4bit` @ `8f55c01`) of the official
  release (`Qwen/Qwen4-35B-A3B` @ `849378c`), served by stock Splash-m1 1.7.7-m1 (packaged, published hashes verified).
* DFlash2 speculative decoding with the RadixArk draft (`cb9d9b2`, local use only), `--verify-rows all` so greedy output
  repeats exactly.
* Prompt tokens identical to Qwen's reference encoder; tool calls round-trip exactly.
* Explicit, resumable, hash-verified acquisition of the model, draft and runtime into Q4's own roots; setup downloads
  nothing.

### Agent

* Q4's own pinned Oh My Pi 18.4.5 copy, sandboxed (Seatbelt), with Q4's scoped approval patch; acquired from the
  committed lockfile (`bin/dsq4 agent-runtime acquire`), never from or into the global install.
* Edits with `replace`; whole-file rewrites keep the file's trailing line breaks.
* Stable history: earlier tool results are never rewritten between requests, so prefix reuse stays at 96-98 %.
* git push is refused in every approval mode; writes to production DwarfStar are refused; outbound network is allowed.

### Vision

* Still images (PNG, JPEG, WebP, GIF) in Workstation chats (attach or paste), in the agent and in Zed.

### Reasoning

* Four profiles: OFF, LOW (default), HIGH, XHIGH, each with its own agent state and Zed entry.
* Each agent request is limited to 32,768 output tokens, reasoning closed at 24,576.

### Performance and context

* 131,072-token served context with prefix reuse across turns (follow-ups answer in under a second after a cold
  prefill). Larger contexts work in Splash but are not offered (cold prefill takes minutes).

### Reliability

* A repetition guard in the agent transport stops paraphrasing reasoning loops and continues once; Oh My Pi's own guard
  cuts exact cycles.
* Splash releases ~20 GiB ten minutes after the last request and restores it in seconds.

### Isolation and safety

* Own app identity (`DwarfStar Q4.app`, `local.dwarfstar-q4.workstation`), roots, ports (8130/8138/8139, loopback),
  `DSQ4_*` environment, `Q4 · ` Zed entries, agent session folders and backups; production `DWARFSTAR_*` variables are
  removed; the two products never hold a model at once.
* Storage reports reference every canonical asset and never offer one for cleanup.
* Backups hold chats, agent sessions, settings and approvals (never models or runtimes); restore is staged,
  all-or-nothing, and refuses another product's backup and any path outside what a backup holds.

### Telemetry

* Live → Advanced shows Qwen4 runtime telemetry from stock Splash: throughput, TTFT, prefix reuse, DFlash2 acceptance
  and tokens per cycle, memory, KV, the PLE row store and vision, plus a numbers-only receipt per agent request. No
  measurable overhead. Routing, shared-expert and per-stage timing are not reported (they need an engine patch).

### Setup and recovery

* `bin/dsq4 setup` (idempotent), `doctor`, `release-check`, `release-manifest --verify`, `seal --verify`, `backup`,
  `restore`; the release manifest (`release/manifest.json`) pins everything an installation is rebuilt from.

Evaluated and not adopted (engineering notes in `docs/`): an OpenCode harness (M8), a GSQ-RCO IQ3_XXS quantization
(M9), Burst speculative editing (M11).
