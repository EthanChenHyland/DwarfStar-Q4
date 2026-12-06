# DwarfStar Q4

A local coding-agent workstation for **Qwen4-35B-A3B** on an Apple-Silicon Mac (target: M1 Max, 64 GiB). It is derived
from DwarfStar 1.1.1 ([docs/PROVENANCE.md](docs/PROVENANCE.md)) and is an independent product. It runs beside a
production DwarfStar installation without sharing any path, port, app identity, editor entry, agent runtime, session or
backup with it.

**Status: milestone M0 (isolation).** The model and its runtime are not installed yet. The Workstation, setup and
doctor run and say so.

| | DwarfStar Q4 |
|---|---|
| App | `~/Applications/DwarfStar Q4.app` (`local.dwarfstar-q4.workstation`) |
| Roots | `~/AI/DwarfStar-Q4`, `~/Library/Application Support/DwarfStar-Q4`, `~/Library/Caches/DwarfStar-Q4`, `~/Library/Logs/DwarfStar-Q4` |
| Ports | model 8130, Workstation service 8138, telemetry 8139 (loopback only) |
| CLI / environment | `bin/dsq4`, `bin/dsq4-acp`; `DSQ4_*` |
| Model | `Qwen/Qwen4-35B-A3B` @ `849378c` (not installed) |
| Runtime | Splash-m1 `1.7.7-m1` @ `cfffd2a`, stock (pinned, not installed) |

## Set up

Prerequisites: Apple Silicon with macOS 26.4+, Homebrew Python 3.12, Bun, Node 22.15+, the Xcode command-line tools;
Zed is optional.

```bash
bin/dsq4 agent-runtime import     # once: Q4's own copy of the pinned Oh My Pi agent (the global install is only read)
bin/dsq4 setup                    # Q4 roots, configuration, Q4's agent patch, DwarfStar Q4.app; then the doctor
bin/dsq4 doctor                   # Isolation checks first; the model and runtime show as expected, not installed
```

`setup` never touches production DwarfStar, never writes the real Zed settings in M0, never downloads anything and never
runs Splash's global installer.

## Documentation

| | |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Roots, ports, namespaces, the isolation table, agent runtime, catalog, setup and doctor |
| [Provenance](docs/PROVENANCE.md) | Ancestor, independence, push policy, pins |
| [Phase 0 audit](docs/PHASE0-AUDIT.md) | The isolation and architecture audit that defined Q4 |
| [M1 format study](docs/M1-FORMAT-STUDY.md) | GGUF vs MLX, Splash's Qwen4 paths, draft, memory, disk, recommendation |
| [Acquisition](docs/ACQUISITION.md) | Design of the explicit, verified, Q4-only download commands |
| [Known limitations](docs/known-limitations.json) | What is not installed or not validated yet |
| [Changelog](CHANGELOG.md) | Q4 releases |

## Tests

```bash
scripts/validate/check.sh         # unit and isolation tests against temporary roots, syntax, lint, hygiene, links
```

## Licence

MIT (`LICENSE`). Upstream components: `THIRD_PARTY_NOTICES.md`. No model weights are included.
