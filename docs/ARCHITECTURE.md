# Architecture

DwarfStar Q4 is a one-model local coding-agent workstation for **Qwen4-35B-A3B** on an Apple-Silicon Mac (target: M1 Max,
64 GiB). It reuses DwarfStar 1.1.1's generic infrastructure ([PROVENANCE.md](PROVENANCE.md)) and shares the Mac with a
production DwarfStar installation it must never disturb.

**State: milestone M1 complete (format study, [M1-FORMAT-STUDY.md](M1-FORMAT-STUDY.md)).** The model and its runtime are not
installed; Splash's source is cloned at `cfffd2a`. Nothing is validated, so the catalog advertises no capabilities.

```
  DwarfStar Q4.app ──▶ dsq4 serve (127.0.0.1:8138) ──▶ dsq4 runtime --model qwen4 ──▶ Splash-m1 1.7.7-m1 (:8130)  [not installed]
  (WebKit shell)        UI, lifecycle, telemetry hub      controller: pinned build,
                        UDP events on 127.0.0.1:8139       memory admission, ownership
  Zed ── bin/dsq4-acp --profile qwen4-high ── Q4's own Oh My Pi 18.4.5 copy + Q4 tools        [Zed entry not applied in M0]
```

## Roots

| Root | Default | Holds |
|---|---|---|
| CODE | `~/Developer/DwarfStar-Q4` | this repository |
| ASSETS | `~/AI/DwarfStar-Q4` | `Models/`, `Runtimes/`, `Sources/splash-m1/`, `Tools/omp/`, `Manifests/`, `Backups/` |
| DATA | `~/Library/Application Support/DwarfStar-Q4` | chats, settings, generated instance config, runtime state and Splash home, telemetry, backups |
| CACHE | `~/Library/Caches/DwarfStar-Q4` | recreatable scratch and caches |
| LOGS | `~/Library/Logs/DwarfStar-Q4` | lifecycle journal and server logs |
| App | `~/Applications/DwarfStar Q4.app` | the Workstation window (records only the checkout path) |

Each root comes from its `DSQ4_*` variable, then `config/local.json`, then the default (`src/dsq4/paths.py`).

## Isolation from production DwarfStar

Every name below is defined once in `src/dsq4/identity.py`, next to production's value, and checked by
`tests/test_isolation.py` and by the doctor's Isolation group.

| Namespace | Production DwarfStar 1.1.1 | DwarfStar Q4 |
|---|---|---|
| Roots | `~/AI/DwarfStar`, `~/Library/{Application Support,Caches,Logs}/DwarfStar` | `…/DwarfStar-Q4` (any overlap with production, either way, is refused: `IsolationError`) |
| App bundle | `DwarfStar Workstation.app`, `local.dwarfstar.Workstation`, executable `DwarfStarWorkstation` | `DwarfStar Q4.app`, **`local.dwarfstar-q4.workstation`**, executable `DwarfStarQ4`, window autosave `DwarfStarQ4Main` |
| Ports | model 8030/8031/8032, service 8038, telemetry UDP 8039 | model **8130**, service **8138**, telemetry **8139**. Production ports are in the runtime guard's foreign list, and overrides naming them are ignored (Python and Swift) |
| Environment | `DWARFSTAR_*` | `DSQ4_*`. Inherited `DWARFSTAR_*` variables are removed by `bin/dsq4` and again by `dsq4.paths` at import, and never reach a child |
| Python package / CLI | `dwarfstar`, `bin/dwarfstar`, `bin/dwarfstar-acp` | `dsq4`, `bin/dsq4`, `bin/dsq4-acp` |
| Zed entries | names starting `DwarfStar ` | names starting **`Q4 · `**. Neither generator can match the other's entries. M0 never writes the real Zed settings |
| Agent state in a workspace | `.omp-dwarfstar-<ns>-agent`, `.dwarfstar-<ns>-{tmp,root}` | `.omp-dsq4-<ns>-agent`, `.dsq4-<ns>-{tmp,root}` |
| Agent runtime | global `~/.bun/install/global` (patched by production, hash-pinned) | **Q4's own copy** in `<assets>/Tools/omp`. Q4 never resolves the agent from the global install or `$PATH`, and refuses to write any bundle outside its copy |
| Served model | `qwen3.8-flash-next`, provider `dwarfstar-local` | `qwen4-35b-a3b`, provider `dsq4-local` |
| Backups | `DwarfStar-Backup-*.zip`, `kind: "DwarfStar backup"` | `DwarfStarQ4-Backup-*.zip`, `kind: "DwarfStar Q4 backup"`, **`product: "dwarfstar-q4"`**. Each product refuses the other's backups by identity, never by version. There is no chat import |
| Model admission lock | `<production data>/state/admission.lock` | `<q4 data>/state/admission.lock` (separate). Cross-product exclusion comes from the process scan below |
| Splash runtime and source | `~/AI/DwarfStar/Runtimes/splash-m1-1.6.1-*`, `~/AI/DwarfStar/Sources/splash-m1` | `<assets>/Runtimes/splash-m1-1.7.7-m1`, `<assets>/Sources/splash-m1/splash-1.7.7-m1` (scaffold only in M0). DwarfStar's build script, which reset the checkout it was given, was not carried over |
| Splash home (calibration, caches) | `<production data>/runtime/splash-home` | `<q4 data>/runtime/splash-home` |
| Git | `origin` = EthanChenHyland/DwarfStar | no remote; tracked push guard refuses DwarfStar |

**One model in memory at a time, across both products.** Q4's controller refuses to start while any heavyweight model
runtime runs, naming production DwarfStar explicitly when it is production's Splash server ("Production DwarfStar has a
model loaded …"). It also refuses while any production port listens. Production's own unmodified guard already refuses
to start while any `python … -m server.server` process runs, which is how Q4's Splash server runs. A test runs
production's code read-only to show it. Neither controller ever signals the other's process: each kills only the pid,
birth time and argv hash in its own ledger.

## Agent runtime

`dsq4 agent-runtime import` cloned (APFS `cp -c`) the known-good `@oh-my-pi/pi-coding-agent` 18.4.5 tree from the global
install into `<assets>/Tools/omp`. The global install was only read, and its file hashes were compared before and after.
`PROVENANCE.json` there records the source and the SHA-256 of all 24,757 files.

The copied `dist/cli.js` carries production DwarfStar's edits. `dsq4 agent-patch --apply` reverts them **in Q4's copy**
using production's frozen v1.1.1 spec (`acp/provenance/dwarfstar-v1.1.1-omp-patch.json`), requires the result to be the
exact stock bundle (SHA-256 `5e44c4ee…`), then applies Q4's edits (`acp/omp-patch.json`, keyed on `DSQ4_*`) and records
the new hash in `<data>/config/permission-runtime.json`. `dsq4 agent-runtime verify` checks that every file except
`dist/cli.js` is byte-identical to the import, and that `dist/cli.js` matches Q4's record.

## Catalog

`config/models/qwen4.json` holds the one model, with `install_state: "not_installed"`. It records:

* facts from the official `config.json` (40 layers, 256 experts, 8 active plus 1 shared);
* the M1 candidate GGUF (Unsloth UD-Q4_K_M, sizes and LFS SHA-256), marked as a candidate;
* one planned profile, `qwen4-high`;
* 131,072 tokens of context;
* a Phase 0 memory estimate, marked as an estimate.

There is no draft model, no vision projector and no MTP head, and none of the Qwen3.8 numbers. `config/runtimes.json` pins
the intended Splash 1.7.7-m1 build with every hash still unset and its global installer marked forbidden.
`config/runtime-policy.json` advertises **no capabilities**. `capability_status` says what each one is waiting for. The
model-specific numbers the UI shows come from the catalog or, later, from the runtime. Telemetry beyond request metrics is
reported as unavailable, never estimated.

## Setup and doctor

`dsq4 setup` is idempotent. It does the following and nothing else:

* creates Q4's roots and asset folders;
* writes the generated configuration;
* patches Q4's own agent copy, if it is present;
* builds and installs `DwarfStar Q4.app`;
* runs the doctor.

It never touches production DwarfStar, never writes the real Zed settings (M0), never downloads anything and never runs
Splash's global installer.

`dsq4 doctor` reports an **Isolation** group (roots, inherited environment, ports, app identity, editor and session names,
git remotes), then the machine, software, installation and integrations. The Qwen4 model, Q4's Splash runtime and the
Zed entry appear as **pending** ("expected: not installed"), which is never an error and never a production DwarfStar
fault.

## Milestones

M0 isolation → M1 format and runtime study (done; recommends MLX 4-bit, packaged Splash, the RadixArk draft as required) → M2 load → M3 tokenizer and deterministic generation → M4
performance and memory → M5 endpoint → M6 agent and Zed → M7 reasoning profiles → M8 telemetry → M9 speculative
decoding (RadixArk DFlash2, Qwen4 MTP) → M10 vision. See [PHASE0-AUDIT.md](PHASE0-AUDIT.md).
