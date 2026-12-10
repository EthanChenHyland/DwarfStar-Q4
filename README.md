# DwarfStar Q4

A local coding-agent workstation for **Qwen4-35B-A3B** on an Apple-Silicon Mac (target: M1 Max, 64 GiB). It is derived
from DwarfStar 1.1.1 ([docs/PROVENANCE.md](docs/PROVENANCE.md)) and is an independent product. It runs beside a
production DwarfStar installation without sharing any path, port, app identity, editor entry, agent runtime, session or
backup with it.

**Status: milestone M13 (Qwen4-native telemetry: live runtime, prefix-reuse, DFlash2, memory, PLE and vision telemetry from stock Splash in Live → Advanced, numbers only; routing deferred).** The pinned MLX model, its required draft and the packaged
Splash runtime are installed through explicit, verified acquisition. Prompt tokens match Qwen's official reference
encoder, tool calls round-trip exactly, and Q4's own sandboxed agent completes real coding turns in a terminal client
and in the Workstation. The `Q4 · Qwen4-35B-A3B HIGH` Zed entry is applied beside production's entries and was
smoke-tested from Zed. Vision works for still images directly, in Workstation chats (attach or paste), in the agent
and in Zed. Four reasoning profiles (OFF, LOW, HIGH, XHIGH; LOW by default) each have a Zed entry. M6 measured cold prefill from 8K to 1M tokens (Q4 serves 128K), memory, prefix reuse, images and real agent work. M7 limits each agent request (32,768 output tokens, reasoning closed at 24,576), stops repetitive output with a guard in Q4's agent transport, and switches the agent's edit tool to `replace`.

| | DwarfStar Q4 |
|---|---|
| App | `~/Applications/DwarfStar Q4.app` (`local.dwarfstar-q4.workstation`) |
| Roots | `~/AI/DwarfStar-Q4`, `~/Library/Application Support/DwarfStar-Q4`, `~/Library/Caches/DwarfStar-Q4`, `~/Library/Logs/DwarfStar-Q4` |
| Ports | model 8130, Workstation service 8138, telemetry 8139 (loopback only) |
| CLI / environment | `bin/dsq4`, `bin/dsq4-acp`; `DSQ4_*` |
| Model | `Qwen/Qwen4-35B-A3B` @ `849378c`, as `mlx-community/Qwen4-35B-A3B-4bit` @ `8f55c01` + draft `RadixArk/Qwen4-35B-A3B-Dflash2` @ `cb9d9b2` (local use only) |
| Runtime | Splash-m1 `1.7.7-m1` @ `cfffd2a`, packaged, stock (published hashes verified) |

## Set up

Prerequisites: Apple Silicon with macOS 26.4+, Homebrew Python 3.12, Bun, Node 22.15+, the Xcode command-line tools;
Zed is optional.

```bash
bin/dsq4 agent-runtime import     # once: Q4's own copy of the pinned Oh My Pi agent (the global install is only read)
bin/dsq4 setup                    # Q4 roots, configuration, Q4's agent patch, DwarfStar Q4.app; then the doctor
bin/dsq4 runtime acquire --yes    # explicit: the pinned packaged Splash runtime (~0.13 GB), verified
bin/dsq4 model acquire --yes      # explicit: the pinned MLX model and its draft (~33 GB), verified, resumable
bin/dsq4 doctor                   # Isolation checks first; telemetry shows as deferred
```

`setup` never touches production DwarfStar, never writes the Zed settings (only `bin/dsq4 zed --apply` does), never downloads anything and never
runs Splash's global installer.

## Documentation

| | |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Roots, ports, namespaces, the isolation table, agent runtime, catalog, setup and doctor |
| [Provenance](docs/PROVENANCE.md) | Ancestor, independence, push policy, pins |
| [Phase 0 audit](docs/PHASE0-AUDIT.md) | The isolation and architecture audit that defined Q4 |
| [M1 format study](docs/M1-FORMAT-STUDY.md) | GGUF vs MLX, Splash's Qwen4 paths, draft, memory, disk, recommendation |
| [Acquisition](docs/ACQUISITION.md) | The explicit, verified, Q4-only download commands |
| [M2 bring-up](docs/M2-BRINGUP.md) | First real load: Splash's measured memory plan, generation, guards, integrity |
| [M6 performance](docs/M6-PERFORMANCE.md) | Cold prefill 8K–1M, prefix reuse, memory and the prefix cache, images, draft acceptance, agent workloads |
| [M7 reliability](docs/M7-RELIABILITY.md) | Agent output ceiling, repetition guard, edit tool A/B, prefix-cache lifecycle, verify-rows A/B |
| [M8 harness shootout](docs/M8-HARNESS-SHOOTOUT.md) | Oh My Pi vs OpenCode 2.4.5 on Q4: isolation, tasks A–D, edits, runaway, prefix, sessions, vision, Zed |
| [M9 quantization study](docs/M9-QUANT-STUDY.md) | MLX 4-bit vs GSQ-RCO IQ3_XXS on Q4's Splash: compatibility, memory, speed, prefill, reuse, agents, vision |
| [M10 hardening](docs/M10-HARDENING.md) | git-push denial, OMP history rewrites traced and turned off, IQ3 cleanup, network and state-location decisions |
| [M11 Burst feasibility](docs/M11-BURST-FEASIBILITY.md) | DankAttn's Burst from source, Splash primitive audit, Q4's copied-span corpus, replace vs whole-file economics |
| [M12 correctness](docs/M12-CORRECTNESS.md) | `//` path false positive and here-documents, final-newline preservation on whole-file writes, git push denied in Full Auto and Ask; M12.5 storage reference model (canonical assets referenced, never offered for cleanup) |
| [M13 telemetry](docs/M13-TELEMETRY.md) | Qwen4 architecture verified; `dsq4.inference/1` from Splash's own `/status` and per-request receipts; overhead within noise; agent telemetry out of the sandbox; routing deferred (engine patch) |
| [M5 reasoning](docs/M5-REASONING.md) | The four reasoning profiles, their comparison, the default, Workstation and Zed |
| [M4 vision](docs/M4-VISION.md) | Splash's vision path, image tests, memory, Workstation, agent and Zed image input |
| [M3.5 Zed](docs/M3.5-ZED.md) | App rebuild, the real Zed entry, coexistence with production's entries, the Zed smoke test |
| [M3 agent](docs/M3-AGENT.md) | Tokenizer and tool fidelity, prefix reuse, the first real agent session, Workstation chats, Zed dry run |
| [Known limitations](docs/known-limitations.json) | What is not installed or not validated yet |
| [Changelog](CHANGELOG.md) | Q4 releases |

## Tests

```bash
scripts/validate/check.sh         # unit and isolation tests against temporary roots, syntax, lint, hygiene, links
```

## Licence

MIT (`LICENSE`). Upstream components: `THIRD_PARTY_NOTICES.md`. No model weights are included.
