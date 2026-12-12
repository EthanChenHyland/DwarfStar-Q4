# DwarfStar Q4

A local coding-agent workstation for **Qwen4-35B-A3B** on an Apple-Silicon Mac. It is derived from DwarfStar 1.1.1
([docs/PROVENANCE.md](docs/PROVENANCE.md)) and is an independent product that runs beside a production DwarfStar
installation without sharing any path, port, app identity, editor entry, agent runtime, session or backup with it.

**Release: 0.4.0** ([changelog](CHANGELOG.md), [release notes](docs/RELEASE-NOTES-0.4.0.md); first release [0.1.0](docs/RELEASE-NOTES-0.1.0.md)).

| | DwarfStar Q4 |
|---|---|
| Model | `Qwen/Qwen4-35B-A3B` @ `849378c` as `mlx-community/Qwen4-35B-A3B-oQ4e-mtp` @ `b2ba2a3` (4-bit experts, 8-bit dense path; [M19](docs/M19-OVERTHINKING.md)), with the DFlash2 draft `RadixArk/Qwen4-35B-A3B-Dflash2` @ `162f0a5` (Apache-2.0) |
| Second model | **Qwen4-35B-A3B Abliterated**: `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` @ `8e83888` (`UD-Q4_K_XL` GGUF + vision projector), same draft; refusals removed. One model is loaded at a time |
| Third model | **Swift Qwen4-35B-A3B**: `ukisai/Swift-Qwen4-35B-A3B-GGUF` @ `660ec6c` (`Q4_K_XL` GGUF + vision projector), same draft; a fine-tune trained to overthink less ([M18](docs/M18-SWIFT.md)) |
| Runtime | Splash-m1 `1.7.7-m1` @ `cfffd2a`, packaged, stock (published hashes verified) |
| Agent | Q4's own Oh My Pi 18.4.5 copy (pinned lockfile, scoped approval patch), sandboxed |
| Profiles | OFF, **LOW (default)**, HIGH, XHIGH reasoning for each model; 131,072-token context; still-image vision |
| App | `~/Applications/DwarfStar Q4.app` (`local.dwarfstar-q4.workstation`) |
| Roots | `~/AI/DwarfStar-Q4` (models, runtime, agent, manifests, backups), `~/Library/{Application Support,Caches,Logs}/DwarfStar-Q4` |
| Ports | models 8130 (Qwen4-35B-A3B), 8131 (Abliterated) and 8132 (Swift), Workstation service 8138, telemetry 8139 (loopback only) |
| CLI / environment | `bin/dsq4`, `bin/dsq4-acp`; `DSQ4_*` |

## Supported hardware

Validated on one machine class: an **Apple M1 Max with 64 GiB** of unified memory, macOS 26.4 or later. Other Apple
Silicon Macs with 64 GiB or more are expected to work but are not validated; less memory is not supported. The model
needs about 23 GiB of memory at rest and reached 39 GiB after some 30 agent sessions filled its prefix cache; the abliterated and Swift models
plan 27.8 GiB at 128K. Disk: about 36 GB for the model and draft, 37 GB for the abliterated model, 26 GB more for Swift (37 GB without the abliterated model), about 1.5 GB for the runtime and
agent.

## Install

Prerequisites: Homebrew Python 3.12, Bun, Node 22.15+, the Xcode command-line tools; Zed is optional. Downloads: about
0.3 GB of npm packages for the agent, 0.13 GB for the runtime, 36 GB for the model and its draft, 37 GB for the
abliterated model and 26 GB for Swift, each from its original source. Clone the repository, then from a checkout of the release tag (`git checkout v0.4.0`):

```bash
bin/dsq4 agent-runtime acquire --yes   # Q4's own agent from acp/omp-lock (npm, pinned; never the global install)
bin/dsq4 setup                         # Q4 roots, configuration, the agent's approval patch, DwarfStar Q4.app; doctor
bin/dsq4 runtime acquire --yes         # the pinned Splash runtime (~0.13 GB), verified
bin/dsq4 model acquire --yes           # all three pinned models and the draft (~99 GB; --model ID for one), verified, resumable
bin/dsq4 zed --apply                   # optional: the twelve 'Q4 · ' Zed entries (existing entries are kept)
bin/dsq4 doctor                        # every check ready
bin/dsq4 release-manifest --verify     # the installation matches release/manifest.json
```

A second checkout on a Mac that already has Q4 needs only `bin/dsq4 setup`: it links that checkout to the existing
installation (nothing is downloaded again) and builds the app from it. Each `acquire` without `--yes` prints its plan
and changes nothing; an interrupted download resumes; a file that is
already present and verified is never downloaded again. `setup` downloads nothing, never writes the Zed settings and
never touches production DwarfStar; running it again changes nothing.

> **Isolation.** If production DwarfStar is installed, leave it alone: Q4 refuses to load its model while DwarfStar
> has one loaded (and DwarfStar refuses the same), refuses production's backups, ports and roots, and removes
> `DWARFSTAR_*` variables from its environment.

## Use

* **Workstation**: open `DwarfStar Q4.app`. Chats run the coding agent in a per-chat workspace; attach or paste images;
  choose the reasoning profile per chat. Tool approval (Settings, for every chat and Zed session): Workspace Auto
  (default: sandboxed to the chat's workspace), Ask (every tool call needs approval) or Full Auto (no sandbox, no prompts:
  the agent acts as your macOS user across the disk and the network, and with KimiCU the screen). `git push` is refused in
  every mode.
* **Zed**: pick a `Q4 · Qwen4-35B-A3B LOW` `Q4 · Qwen4-35B-A3B Abliterated LOW` or `Q4 · Swift Qwen4-35B-A3B LOW` (or OFF / HIGH / XHIGH) agent in the
  Agent panel.
* **Live → Advanced**: throughput, time to first token, prefix reuse, DFlash2 acceptance, memory, PLE rows and vision
  while a model runs, and the last agent request's numbers. Numbers only; turn it off with `DSQ4_TELEMETRY=0` or
  `"telemetry": false` in `config/local.json`.
* **Models**: started on demand by the Workstation, one at a time; choosing a profile of another model switches
  (`bin/dsq4 switch qwen4-abliterated-low`, or `bin/dsq4 runtime --model ID start|stop|status`). A switch checks the
  other model first (files, runtime, memory; a stale generated configuration is rewritten from the catalog) and stops
  the running model only if that passes; if the new model then fails to start, the previous one is started again once.
  A model releases its memory ten idle minutes after the last request.

## Backup and restore

```bash
bin/dsq4 backup                        # ~/AI/DwarfStar-Q4/Backups/DwarfStarQ4-Backup-<UTC>.zip
bin/dsq4 restore <backup.zip>          # dry run: what would change
bin/dsq4 restore <backup.zip> --apply  # the current state is backed up first; all files or none are restored
```

A backup holds chats, the agent's session files and the files it wrote in each chat workspace, folders, approvals and
Workstation settings, the checkout's `config/local.json` and the catalog's identities. It never holds models,
runtimes, caches, logs or telemetry. See [docs/RELEASE.md](docs/RELEASE.md#backup-contract).

## Troubleshooting

`bin/dsq4 doctor` lists every check with a remedy. `bin/dsq4 storage` shows disk use (canonical assets are never
offered for cleanup), `bin/dsq4 cache clean` (dry run unless `--apply`) removes recreatable caches, and
`bin/dsq4 runtime --model qwen4 logs` shows the runtime's log. Known limitations:
[docs/known-limitations.json](docs/known-limitations.json).

## Documentation

| | |
|---|---|
| [Release](docs/RELEASE.md) | Release procedure, artifact policy, manifest and seal, backup contract, verification |
| [Architecture](docs/ARCHITECTURE.md) | Roots, ports, namespaces, the isolation table, agent runtime, catalog, setup and doctor |
| [Provenance](docs/PROVENANCE.md) | Ancestor, independence, push policy, pins |
| [Acquisition](docs/ACQUISITION.md) | The explicit, verified, Q4-only download commands |
| [Phase 0 audit](docs/PHASE0-AUDIT.md) | The isolation and architecture audit that defined Q4 |
| Engineering notes | [M1 format](docs/M1-FORMAT-STUDY.md), [M2 bring-up](docs/M2-BRINGUP.md), [M3 agent](docs/M3-AGENT.md), [M3.5 Zed](docs/M3.5-ZED.md), [M4 vision](docs/M4-VISION.md), [M5 reasoning](docs/M5-REASONING.md), [M6 performance](docs/M6-PERFORMANCE.md), [M7 reliability](docs/M7-RELIABILITY.md), [M8 harness shootout](docs/M8-HARNESS-SHOOTOUT.md), [M9 quantization](docs/M9-QUANT-STUDY.md), [M10 hardening](docs/M10-HARDENING.md), [M11 Burst](docs/M11-BURST-FEASIBILITY.md), [M12 correctness](docs/M12-CORRECTNESS.md), [M13 telemetry](docs/M13-TELEMETRY.md), [M14 release](docs/M14-RELEASE.md), [M15 setup patch](docs/M15-SETUP-PATCH.md), [M16 draft licence](docs/M16-DRAFT-LICENCE.md), [M17 abliterated](docs/M17-ABLITERATED.md), [M18 Swift](docs/M18-SWIFT.md) |

## Tests

```bash
scripts/validate/check.sh         # unit and isolation tests against temporary roots, syntax, lint, hygiene, links
bin/dsq4 release-check            # release invariants on this Mac (add --full to re-hash every model file)
```

## Licence

MIT (`LICENSE`). No model weights, runtime or agent binaries are in this repository, only their pins; each is
downloaded from its original source on the user's Mac. Sources and licences (the model, its MLX conversion, the abliterated
and Swift GGUFs, the DFlash2 draft and Splash are Apache-2.0; Oh My Pi is MIT): [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
