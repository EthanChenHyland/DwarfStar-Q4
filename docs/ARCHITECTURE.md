# Architecture

DwarfStar Q4 is a local coding-agent workstation for **Qwen4-35B-A3B** (and, since 0.2.0, its abliterated variant and, since 0.3.0, the Swift fine-tune; one
model loaded at a time) on an Apple-Silicon Mac (target: M1 Max,
64 GiB). It reuses DwarfStar 1.1.1's generic infrastructure ([PROVENANCE.md](PROVENANCE.md)) and shares the Mac with a
production DwarfStar installation it must never disturb.

**State: release 0.4.0 (the default target replaced: M19, [M19-OVERTHINKING.md](M19-OVERTHINKING.md); 0.3.0: third model and the agent binding fix: M18, [M18-SWIFT.md](M18-SWIFT.md); 0.2.1: switching made transactional, [RELEASE-NOTES-0.2.1.md](RELEASE-NOTES-0.2.1.md); 0.2.0: M17, [M17-ABLITERATED.md](M17-ABLITERATED.md); 0.1.3: Models page fix, [CHANGELOG](../CHANGELOG.md); 0.1.2: M16, [M16-DRAFT-LICENCE.md](M16-DRAFT-LICENCE.md); 0.1.1: M15, [M15-SETUP-PATCH.md](M15-SETUP-PATCH.md); 0.1.0: M14, [RELEASE.md](RELEASE.md), [M14-RELEASE.md](M14-RELEASE.md)); engineering notes: [M13-TELEMETRY.md](M13-TELEMETRY.md), [M12-CORRECTNESS.md](M12-CORRECTNESS.md), [M11-BURST-FEASIBILITY.md](M11-BURST-FEASIBILITY.md), [M10-HARDENING.md](M10-HARDENING.md), [M9-QUANT-STUDY.md](M9-QUANT-STUDY.md), [M8-HARNESS-SHOOTOUT.md](M8-HARNESS-SHOOTOUT.md), [M7-RELIABILITY.md](M7-RELIABILITY.md), [M6-PERFORMANCE.md](M6-PERFORMANCE.md), [M5-REASONING.md](M5-REASONING.md), [M3-AGENT.md](M3-AGENT.md), [M3.5-ZED.md](M3.5-ZED.md), [M4-VISION.md](M4-VISION.md)).**

* The MLX model, its draft and the packaged Splash runtime are installed and verified
  ([M2-BRINGUP.md](M2-BRINGUP.md)).
* Tokenizer, chat-template and tool-call fidelity are measured.
* Q4's own agent works end to end, through `bin/dsq4-acp` and through Workstation chats.
* The `Q4 · ` Zed entry is applied beside production's (only `bin/dsq4 zed --apply` writes Zed's settings).
* Vision (still images) works in the model, Workstation chats, the agent and Zed.
* Four reasoning profiles (OFF, LOW, HIGH, XHIGH; LOW is the default), identical but for the effort.
* Telemetry beyond request metrics is not validated.

```
  DwarfStar Q4.app ──▶ dsq4 serve (127.0.0.1:8138) ──▶ dsq4 runtime --model qwen4 ──▶ Splash-m1 1.7.7-m1 (:8130)
  (WebKit shell)        UI, lifecycle, telemetry hub      controller: pinned build,
                        UDP events on 127.0.0.1:8139       memory admission, ownership
  Zed ── bin/dsq4-acp --profile qwen4-high ── Q4's own Oh My Pi 18.4.5 copy + Q4 tools        [Zed entry applied in M3.5]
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
| Splash runtime and source | `~/AI/DwarfStar/Runtimes/splash-m1-1.6.1-*`, `~/AI/DwarfStar/Sources/splash-m1` | `<assets>/Runtimes/splash-m1-1.7.7-m1`, `<assets>/Sources/splash-m1/splash-1.7.7-m1` (packaged runtime installed by `dsq4 runtime acquire`; source clone for audit). DwarfStar's build script, which reset the checkout it was given, was not carried over |
| Splash home (calibration, caches) | `<production data>/runtime/splash-home` | `<q4 data>/runtime/splash-home` |
| Git | `origin` = EthanChenHyland/DwarfStar | no remote; tracked push guard refuses DwarfStar |

**One model in memory at a time, across both products.** Q4's controller refuses to start while any heavyweight model
runtime runs, naming production DwarfStar explicitly when it is production's Splash server ("Production DwarfStar has a
model loaded …"). It also refuses while any production port listens. Production's own unmodified guard already refuses
to start while any `python … -m server.server` process runs, which is how Q4's Splash server runs. A test runs
production's code read-only to show it. Neither controller ever signals the other's process: each kills only the pid,
birth time and argv hash in its own ledger.

## Agent runtime

Q4's agent is its own copy of `@oh-my-pi/pi-coding-agent` 18.4.5 in `<assets>/Tools/omp`, never the global install
production DwarfStar patched. `dsq4 agent-runtime acquire --yes` installs it from the committed lockfile
(`acp/omp-lock/bun.lock`, every package integrity-pinned): `bun install --frozen-lockfile` in Q4's cache, with Bun's HOME
and install cache inside Q4's cache too, then a check against the committed pin (`acp/omp-lock/pin.json`: 24,757 files
besides `dist/cli.js`, tree `62da40d6…`) before anything is imported (`PROVENANCE.json` records every file's SHA-256),
then Q4's patch. It never writes `~/.bun/install/*` and never replaces an existing copy. (`dsq4 agent-runtime import
SOURCE` still copies a known-good tree, and the result must match the same pin.)

`dsq4 agent-patch --apply` applies Q4's edits (`acp/omp-patch.json`, keyed on `DSQ4_*`) to the stock bundle (npm
SHA-256 `63fc92a4…`; patched `26d9892d…`) and records the hash in `<data>/config/permission-runtime.json`; it can also
revert production DwarfStar's edits in a bundle copied from production's install (`acp/provenance/`).
`dsq4 agent-runtime verify` checks every file except `dist/cli.js` against the import and the pin, and `dist/cli.js`
against Q4's record.

Through M13 Q4's copy had been cloned from the shared global install, which also carried two inert source edits from an
unrelated local project (gated on another provider and ports 8020/8021, so they never ran for Q4). M14 found them when
the lockfile install did not reproduce that tree, re-pinned to the clean npm tree and re-installed; the earlier copy is
kept in `<assets>/Archive/omp-pre-m14`.

## Catalog

`config/models/qwen4.json` holds the default model, `install_state: "installed"` once acquired. Its two assets are
directories, each pinned to a full commit, with every file's size and hash (LFS SHA-256, or git blob SHA-1 for small Hub
files):

* `target`: `mlx-community/Qwen4-35B-A3B-oQ4e-mtp` @ `b2ba2a33a33b9885ec2795ad418bcf54735499d1` (18 files, 35,229,380,815
  bytes): language model, n-gram table, BF16 vision tower, and an MTP head Splash does not load. Five small files
  (tokenizer, chat template, image processor) come from `mlx-community/Qwen4-35B-A3B-4bit` @ `8f55c01`, the target
  through 0.3.0; each such entry names its own repository and commit ([M19-OVERTHINKING.md](M19-OVERTHINKING.md)).
* `draft`: `RadixArk/Qwen4-35B-A3B-Dflash2` @ `162f0a55c9d0649a91eaf7d4514df15f6c5c95c8` (5 files, 790,345,432 bytes),
  Apache-2.0. Splash requires it. Pinned in 0.1.2 at the revision that adds the licence; the weights and config are
  byte-identical to the earlier pin `cb9d9b2`. Fetched only from the original repository, never redistributed.

`config/models/qwen4-abliterated.json` (M17) is the second model, a GGUF served through Splash's GGUF path on port 8131
(`--model-dir` the shard folder, `--mmproj` the vision projector; `instance.server_command` reads `format` and
`serve.gguf_dir` / `serve.mmproj`):

* `target`: `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` @ `8e83888d9935112e126c806a859fa32c17a6cba7` (3 files,
  37,142,186,528 bytes): the two `UD-Q4_K_XL` shards and the official BF16 `mmproj`. Apache-2.0.
* `draft`: the same DFlash2 pin as `qwen4` (one copy on disk).

Its memory is Splash's own measured plan, and it carries its own `capability_status` (an override with a reason), so
the doctor reports only what M17 validated on it rather than qwen4's MLX validations.

`config/models/qwen4-swift.json` (M18) is the third, served the same way on port 8132: `ukisai/Swift-Qwen4-35B-A3B-GGUF`
@ `660ec6cb76afef682697c24d03c331ee2d9c0d05` (3 files, 37,142,186,272 bytes; the n-gram shard is the abliterated pin's, so acquisition clones it when that
model is installed) with the same draft pin and its own `capability_status`. An agent session binds the served id its
profile's provider file declares, never a fixed one (`agent.served_model`, `acp/infrastructure.ts`).

Splash is started with its vision tower (no `--language-only`, since M4) at 131,072 tokens with `--verify-rows all`,
from the MLX directory and the draft directory. Clients are offered image input only when the tower is served and image
input was validated (`serve.image_input`, `catalog.image_input`). Reasoning has basic support only. Telemetry is
unavailable beyond request metrics. 1M context is not validated. `capability_status` in `config/runtime-policy.json`
records each capability's validation, and the doctor reports vision per layer (model, Workstation, agent, Zed).

## Acquisition

`bin/dsq4 runtime acquire` and `bin/dsq4 model acquire` are the only download paths ([ACQUISITION.md](ACQUISITION.md)):

* explicit `--yes`, with a dry-run plan by default;
* pinned URLs and a disk gate;
* resumable `.partial` files, verified before an atomic rename, and a completion marker written last;
* Q4 roots only.

The packaged runtime is promoted only when its engine and metallib match the published hashes. `bin/dsq4 model verify
--full` re-hashes everything. Setup never downloads.

## Splash's state

The controller starts Splash with every location set explicitly, all inside Q4's roots, and drops inherited `SPLASH_*`
and `HF_*` variables:

* `HOME` = `<q4 data>/runtime/splash-home` (its locks and serve records);
* `SPLASH_DATA_DIR` = `<q4 data>/runtime/splash-data` (prepared models);
* `TMPDIR` = `<q4 cache>/splash-tmp` (scratch and the transient SSD KV cache);
* `HF_HOME` inside the Splash home, with the Hub offline.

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

Done: M0 isolation → M1 format and runtime study (MLX 4-bit, packaged Splash, the RadixArk draft as required) → M2 load →
M3 tokenizer, tool and agent fidelity → M3.5 app rebuild and Zed entry → M4 vision (still images; ahead of the Phase 0
order, which had vision last) → M5 reasoning profiles → M6 performance
and memory characterization (measurement only) → M7 reliability (output ceiling, repetition guard, edit tool, cache
lifecycle) → M8 harness shootout (Oh My Pi kept; OpenCode 2.4.5 an experimental alternate, not wired in) → M9 quantization study (MLX 4-bit kept; GSQ-RCO IQ3_XXS runs on stock Splash but saves only about 3 GiB and decodes slower) → M10 hardening (git push denied; OMP history kept append-only for prefix reuse; IQ3 assets deleted; network and state location unchanged) → M11 Burst Speculative Editing feasibility (class C engine work; not worth it for Q4's output; no prototype) → M12 agent correctness (here-document `//` no longer refused, final newline kept on whole-file writes, git push denied in every approval mode; M12.5: storage derives referenced assets from the catalog and refuses to offer or remove them) → M13 Qwen4-native telemetry (Layer A from stock Splash; routing deferred) → M14 release readiness and the first tagged release, 0.1.0 (release manifest, seal schema 3, release-check invariants, the agent acquired from a committed lockfile, restore confined to what a backup holds and made all-or-nothing) → M15 0.1.1 setup patch (every checkout verifies its own links; pinned agent tree and bundle enforced; publication preflight) → M16 0.1.2 DFlash2 licence re-pin (byte-identical weights; acquisition reuses identical files; superseded cleanup) → M17 0.2.0 second model, Qwen4-35B-A3B Abliterated (SC117 UD-Q4_K_XL GGUF on port 8131, same draft; acquisition per model; per-model capability statuses; validators target any catalog model) → 0.2.1 stabilization (the destination is checked before the running model stops; one restore after a failed start; Abliterated Zed image validated). Not started: tuning, endpoint, speculative
decoding tuning (RadixArk DFlash2, Qwen4 MTP), long context. See [PHASE0-AUDIT.md](PHASE0-AUDIT.md).
