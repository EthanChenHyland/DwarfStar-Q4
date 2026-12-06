# DwarfStar Q4: Phase 0 isolation and architecture report

Date: 2026-12-06. Read-only audit. Nothing was created, built, downloaded or changed in DwarfStar's code, assets, data, app, runtime or Zed settings. The only writes were this file and a scratch folder of small public metadata files (Qwen4 `config.json`, tensor index, model card, Splash release notes and three Splash source files).

---

## 0. Headline findings (read these first)

1. **Upstream Splash-m1 already runs Qwen4-35B-A3B on an M1 Max 64 GB.** `paperniuk/splash` 1.7.6-m1 (2026-12-05) added it; 1.7.7-m1 (today, commit `cfffd2a`) made decode faster. Measured upstream on an M1 Max 64 GB with RadixArk's DFlash2 draft: **UD-Q4_K_M at about 118 tok/s for one request**. Qwen4-35B-A3B is a *second family of the same `qwen4exp` GGUF architecture* Qwen3.8-Flash-Next uses (`kQwen4_35BLayout` in `runtime/model/Qwen4Exp.hpp`). **So Q4 does not need to port anything into DwarfStar's patched 1.6.1 Splash.** It should adopt stock Splash-m1 1.7.7-m1, built into Q4's own assets root. That changes the roadmap a lot: M1 to M4 become pinning, building and measuring rather than writing loaders and kernels.
2. **DwarfStar's own Splash 1.6.1 (ds3) cannot load Qwen4-35B-A3B.** Its `Qwen4ExpLayout` is one compile-time shape (48 layers, hidden 2560, 512×10 experts, PLE head dim 160), and `static_assert`s tie the hyper-connection norm kernels to width 2560. Making Q4 work by patching it would repeat what upstream already did in 1.7.6 (#119).
3. **There are nine concrete ways a naive clone would interfere with production**, each fixed by a rename (section 3). The worst are these:
   - The Zed entry prefix `"DwarfStar "`. Production's `zed --apply` deletes every entry with that prefix that is not its own, and Q4's would delete production's.
   - The agent session glob `.omp-dwarfstar-*-agent`. Production would list Q4 sessions as its own.
   - The `DWARFSTAR_*` environment variables. A Q4 process started from a DwarfStar child would inherit `DWARFSTAR_DATA` and write into production data.
   - The global Oh My Pi bundle, which DwarfStar has patched and pinned by hash.
   - `build_splash.sh`, which hard-resets whatever Splash checkout it is given.
   - Migration and validation scripts with production paths and `:8038` written into them.
   - The git `origin`.
4. **The Qwen3.8 DFlash2 draft is definitely incompatible** (hidden 2560 vs 2048, 48 vs 40 layers, different hidden-state taps). Qwen4 has its own: **RadixArk/Qwen4-35B-A3B-Dflash2**, already wired into Splash 1.7.6+ with about 60% acceptance on M1 Max.
5. **Open question (blocks the M2 plan exactly as you wrote it):** Splash is built around DFlash2 draft-and-verify. I could not confirm from source that it can serve with *no* draft. If it cannot, "no speculative decoding at first bring-up" means either using RadixArk's draft from day one (upstream-validated), or a second runtime (llama.cpp) only for a no-draft baseline. This needs your decision (section 20).

---

## 1. Exact ancestor

| | |
|---|---|
| Repository | `~/Developer/DwarfStar` (origin `https://github.com/EthanChenHyland/DwarfStar.git`) |
| Tag | `v1.1.1` (annotated tag object `2aa1b72036879bdb85a7bfc9e5c9895c2e24ffe0`, tagger Ethan Chen, "DwarfStar 1.1.1") |
| Commit | **`7645db7d36692ff119c4e077fab3e3f8944735ba`**, "Merge pull request #9 from EthanChenHyland/release/1.1.1" |
| `pyproject.toml` version | 1.1.1 |
| Production runtime pin | `splash-m1-1.6.1-ds3-gpu-telemetry` (Splash-m1 `1.6.1-m1` @ `5312c54` + DwarfStar patches 0001 to 0007) |

## 2. Current repo state

* **`~/Developer/DwarfStar-Q4` does not exist yet.** `~/Developer` holds only `DwarfStar`. `~/AI` holds only `DwarfStar`. None of the proposed Q4 roots exist.
* Production checkout: `main` == `origin/main` == `v1.1.1` (`7645db7`), working tree clean, one worktree, 213 tracked files. The untracked `config/local.json` (machine-local) adds `~/AI/DwarfStar/Tools/v6|v7|document-tools` to the agent's PATH and read paths.
* No DwarfStar service or model was running during the audit (no listener on 8030 to 8039).
* There is no global `splash` or `splash-m1` install. DwarfStar's Python package is not pip-installed; it runs from `PYTHONPATH=<checkout>/src`.
* Disk: 576 GiB free. DwarfStar's models take 195 GiB.

## 3. Collision points with production DwarfStar

Classification: **C** = must change for isolation · **S** = may stay shared · **N** = must never be shared (Q4 must not read, write or execute it).

### Filesystem roots and files

| What | Production value (where) | Q4 value | Class |
|---|---|---|---|
| CODE root | `~/Developer/DwarfStar` (`paths.CODE`, derived from the file location) | `~/Developer/DwarfStar-Q4` | C / N |
| ASSETS root | `~/AI/DwarfStar` (`paths.py:59`, env `DWARFSTAR_ASSETS`, key `assets_root`) | `~/AI/DwarfStar-Q4` | C / N |
| DATA root | `~/Library/Application Support/DwarfStar` (`paths.py:56`) | `~/Library/Application Support/DwarfStar-Q4` | C / N |
| CACHE root | `~/Library/Caches/DwarfStar` (`paths.py:61`) | `~/Library/Caches/DwarfStar-Q4` | C / N |
| LOGS root | `~/Library/Logs/DwarfStar` (`paths.py:62`) | `~/Library/Logs/DwarfStar-Q4` | C / N |
| Chats DB and workspaces | `<data>/chats/` (`chats.py:42`) | Q4 data root; **never import production chats** | N |
| Instance config, runtime state, ledger | `<data>/instances/<model>/{runtime.json,state/server.json,…}` | Q4 data root | N |
| Admission lock | `<data>/state/admission.lock` (`paths.admission_lock`, key `admission_lock`) | `<q4-data>/state/admission.lock`; never point the key at production's | N |
| Splash HOME (calibration, HF cache) | `<data>/runtime/splash-home` (passed as `HOME` to the server) | `<q4-data>/runtime/splash-home` | N |
| Splash KV spill | per-process `$TMPDIR` transient cache, removed on exit | same mechanism, separate process | S |
| Runtime binaries | `~/AI/DwarfStar/Runtimes/splash-m1-1.6.1-{ds1,ds2-telemetry,ds3-gpu-telemetry}` | `~/AI/DwarfStar-Q4/Runtimes/splash-m1-1.7.7-m1` | N |
| Splash source checkout | `~/AI/DwarfStar/Sources/splash-m1/splash-src`. **`build_splash.sh` runs `git checkout 1.6.1-m1 -- .` on whatever checkout it is given** | Q4's own clone under `~/AI/DwarfStar-Q4/Sources/` | N |
| Model weights | `~/AI/DwarfStar/Models/{Scope,Swift,Cyber,Shared}` | `~/AI/DwarfStar-Q4/Models/Qwen4-35B-A3B/` | N |
| Manifests, seal, evidence | `~/AI/DwarfStar/Manifests/{seal,evidence,…}` | Q4 assets root | N |
| Backups | `~/AI/DwarfStar/Backups/DwarfStar-Backup-<UTC>.zip`; manifest `kind: "DwarfStar backup", format: 1` (`backup.py:42-43,132,165`) | `~/AI/DwarfStar-Q4/Backups/DwarfStarQ4-Backup-<UTC>.zip`, `kind: "DwarfStar Q4 backup"` | C / N |
| Zed settings backups | `<data>/backups/zed/` | Q4 data root | N |
| Metal info cache | `<cache>/metal.json` | Q4 cache root | C |
| App rollback bundle | `<cache>/build/app-rollback` | Q4 cache root | C |
| Agent tools v6/v7/document-tools | `~/AI/DwarfStar/Tools/*` via untracked `config/local.json` | Copy into `~/AI/DwarfStar-Q4/Tools/`; Q4's `local.json` names only those | S at first (read-only), C before M6 |
| Retired-tree remaps | `shared_sessions.MOVED_WORKSPACES`, `scripts/migrate/*`, `history_compat` (contain `~/local-ai-setup`, `…/DwarfStar Workstation/scratch`, **`HOME / "AI/DwarfStar"` written into the code**) | **Delete in Q4** | N |

### App, processes, identity

| What | Production | Q4 | Class |
|---|---|---|---|
| Installed app | `~/Applications/DwarfStar Workstation.app` (`setup.py:25`, `paths.workstation_binary` hard-coded at `paths.py:195`, which `metal_info()` **executes**) | `~/Applications/DwarfStar Q4.app` | C / N |
| Bundle identifier | `local.dwarfstar.Workstation` (`app/workstation/build.py:120`). Keys WebKit storage, prefs plist, saved state | **`local.dwarfstar-q4.workstation`** | C / N |
| Executable / bundle name | `DwarfStarWorkstation` / "DwarfStar Workstation" | `DwarfStarQ4` / "DwarfStar Q4" | C |
| Window autosave name | `DwarfStarWorkstationMain` (`main.swift:152`) | `DwarfStarQ4Main` | C |
| Info.plist provenance keys | `DwarfStarHome`, `DwarfStarRevision` (checked by `setup.app_status`) | `DwarfStarQ4Home`, `DwarfStarQ4Revision` | C |
| CLI | `bin/dwarfstar`, `bin/dwarfstar-acp`, `python -m dwarfstar` | `bin/dsq4`, `bin/dsq4-acp`, package `dsq4` | C |
| ACP clientInfo name | "DwarfStar Workstation" (`chats.py:753,880`) | "DwarfStar Q4" | C |
| Git remote | `origin` = EthanChenHyland/DwarfStar | No push path to DwarfStar. Provenance remote fetch-only with push URL disabled, or none | N |
| GitHub release flow | protected `main`, `gh release` on DwarfStar | a separate repository (your call) | N |

### Ports, endpoints, IDs

| What | Production | Q4 | Class |
|---|---|---|---|
| Model endpoints | 8030 / 8031 / 8032 (`config/models/*.json`) | **8130** | C / N |
| Workstation service (HTTP+SSE) | 8038 (`telemetry/__init__.py:22`, `main.swift:18` env `DWARFSTAR_HTTP_PORT`, plus 8 validation/UI scripts that point at `http://127.0.0.1:8038`) | **8138**. Every script edited. This also gives the web UI a separate browser origin, so localStorage is separate | C / N |
| Telemetry events (UDP) | 8039 (`telemetry/__init__.py:21`) | **8139** | C / N |
| Foreign-port guard | `FOREIGN_PORTS = (8000, 8010, 8020, 8021)` + catalog ports | Q4 adds **8030, 8031, 8032, 8038, 8039** | C |
| Served model id | `qwen3.8-flash-next`; agent provider `dwarfstar-local/qwen3.8-flash-next` (`agent.py:33`, `acp/transport.ts:50`) | `qwen4-35b-a3b`; provider `dsq4-local/qwen4-35b-a3b` | C |
| Profile ids | `scope-low`, `swift-*`, `cyber-*` | `qwen4-high` (one profile) | C |

All five proposed ports were free during the audit and none is in DwarfStar's guarded lists. 8130 also cannot be confused with Splash's own defaults.

### Environment variables (30 names, all `DWARFSTAR_*`)

`DWARFSTAR_{HOME,ASSETS,DATA,CACHE,LOGS,PYTHON,MODEL,INSTANCE,PROFILE_ID,APPROVAL_MODE,PERMISSION_POLICY,PERMISSION_MODULE,PERMISSION_JOURNAL,TELEMETRY,TELEMETRY_PORT,HTTP_PORT,TASK_ID,STATE_ROOT,LATENCY_FILE,REQUEST_FILE,CLIENT_BIRTH,WORKSPACE,TOOLING_ACTIVE,HARNESS_EFFICIENCY,PASSIVE_BROWSER_RECEIPTS,WIRE_RECEIPT,WIRE_DUMP_DIR,LEGACY_ROOT,IGNORE_LOCAL_OVERRIDES,AGENT_TOOLS}`

**C / N: rename every one to `DSQ4_*`.** This is not cosmetic. `paths.child_environment()` exports the roots to every child, so a Q4 process launched from inside a DwarfStar agent shell, Workstation child or Zed ACP session would inherit `DWARFSTAR_DATA` and resolve to production's data root. As a backstop, Q4's `paths.py` should refuse to start if any resolved root equals a DwarfStar default.

### Shared external resources

| What | Risk | Decision | Class |
|---|---|---|---|
| `~/.config/zed/settings.json` `agent_servers` | Production's `zed.apply()` removes **every entry whose name starts with `"DwarfStar "`** that is not in its own generated set. An entry named "DwarfStar Q4 …" would be deleted on production's next `setup`, and Q4 using the same prefix would delete production's seven. | Q4 entries are named **`Q4 · Qwen4-35B-A3B (high)`**, with prefix `"Q4 · "` and its own temp file name (`.dsq4-tmp`). Q4 never touches `"DwarfStar "` entries. | S (the file), N (each other's entries) |
| Zed DB `~/Library/Application Support/Zed/db/0-stable/db.sqlite` | read-only in both | read-only | S |
| Per-workspace agent state `.omp-dwarfstar-<ns>-agent`, `.dwarfstar-<ns>-tmp`, `.dwarfstar-<ns>-root` | `shared_sessions.session_files` globs `.omp-dwarfstar-*-agent`, so a Q4 directory under that prefix becomes a "production" session | **`.omp-dsq4-<ns>-agent`, `.dsq4-<ns>-tmp`, `.dsq4-<ns>-root`** | C / N |
| Oh My Pi bundle `~/.bun/install/global/node_modules/@oh-my-pi/...` | Patched by DwarfStar (`acp/omp-patch.json`); the hash is pinned in production's `permission-runtime.json`. The patch is gated on `DWARFSTAR_PERMISSION_*`. If Q4 ran `agent-patch` or `bun add -g`, **production's ACP would refuse to start**. If Q4 used the global bundle with `DSQ4_*` names, approval scoping would be **silently off**. | Q4 installs its **own pinned copy (18.4.5) under `~/AI/DwarfStar-Q4/Tools/omp`** (`omp`/`omp_packages` keys in Q4's `local.json`) and patches that copy with `DSQ4_*` names. Q4 never touches the global bundle. | N |
| Bun, Node, Homebrew Python 3.12, Xcode/Metal toolchain, Zed CLI | system tools | shared | S |
| Playwright Chromium binaries (`~/Library/Caches/ms-playwright`) | read-only binaries; the agent browser *profile* lives in the cache root | binaries shared, profile per root | S |
| KimiCU / computer use | one screen | do not run both agents' computer-use at once | S |
| Unified memory and GPU | both runtimes together (Scope ~43 GiB + Q4 ~27 GiB) would exceed 64 GB | mutual exclusion (below) | — |

**Mutual exclusion without shared locks.** Production's unmodified `heavyweight_processes()` already refuses to start while *any* `python … -m server.server` process exists, and Splash's server is that process. Q4 keeps the same scan, adds DwarfStar's ports to its foreign-port list, and keeps separate lock files. The two products then cannot both load a model, and neither can signal the other's process: both controllers kill only the pid, birth and argv hash in their own ledger. **To verify in M0/M2:** that Splash 1.7.7's long-lived server still matches `-m server.server`, so that production sees Q4's runtime. If it does not, Q4's controller must also refuse to start while production's Workstation service (8038) is up.

## 4. Proposed Q4 filesystem layout

```
~/Developer/DwarfStar-Q4                      CODE    git repo (independent; provenance tag dwarfstar-v1.1.1)
~/AI/DwarfStar-Q4/                            ASSETS
    Models/Qwen4-35B-A3B/                       pinned GGUF parts (+ later: mmproj, draft, mtp)
    Runtimes/splash-m1-1.7.7-m1/                stock build, pinned by engine/shader/adapter SHA-256
    Sources/splash-m1/                          Q4's own Splash clone + release tarball
    Tools/omp/  Tools/agent/                    Q4's own Oh My Pi copy and agent tool binaries
    Manifests/{seal,evidence,provenance}/
    Backups/DwarfStarQ4-Backup-<UTC>.zip
~/Library/Application Support/DwarfStar-Q4/   DATA    chats/ config/ instances/qwen4/ state/ telemetry/ runtime/splash-home/ backups/
~/Library/Caches/DwarfStar-Q4/                CACHE   scratch/ build/ browser profile, metal.json
~/Library/Logs/DwarfStar-Q4/                  LOGS    lifecycle.jsonl, qwen4/ server logs
~/Applications/DwarfStar Q4.app               APP
```

## 5. Bundle ID

`local.dwarfstar-q4.workstation`. It uses the same `local.` namespace as production but is a distinct identifier, so WebKit storage, `~/Library/Preferences/<id>.plist`, saved window state and HTTP storage are all separate.

## 6. Service and model ports

| Use | Production | Q4 |
|---|---|---|
| Model (OpenAI-compatible, Splash) | 8030 / 8031 / 8032 | **8130** |
| Workstation service (HTTP + SSE, loopback, Origin-checked) | 8038 | **8138** |
| Telemetry events (UDP, loopback) | 8039 | **8139** |

## 7. Process names

| Process | Q4 |
|---|---|
| App | `DwarfStarQ4` (bundle "DwarfStar Q4") |
| Service | `python3.12 -B -m dsq4 serve --port 8138` (argv contains `DwarfStar-Q4/src`) |
| Controller | `python3.12 -B -m dsq4 runtime --model qwen4 …` |
| Model server | `~/AI/DwarfStar-Q4/Runtimes/splash-m1-1.7.7-m1/python/bin/python3 -u -P -m server.server …`. The path alone separates it from production. Ownership comes from the ledger (pid + birth + argv hash), never from the name. |
| ACP agent | `bun --no-env-file ~/AI/DwarfStar-Q4/Tools/omp/... acp …` |

## 8. Config namespace

* Python package `dsq4` and CLI `bin/dsq4`; environment prefix `DSQ4_*`; `config/local.json` keys unchanged but read only from Q4's checkout.
* `config/runtime-policy.json`, `config/runtimes.json`, `config/models/qwen4.json`, `config/profiles.json` are rewritten for one model. The catalog schema makes `draft`, `vision` and `mtp` **optional** asset roles (today `ASSET_ROLES = ("main","ple","draft","vision")`, all required).
* `config/history-compatibility.json`, `research/`, `benchmark-runner/` records and the Scope/Swift/Cyber docs move to `docs/ancestry/` or are deleted. They are DwarfStar history, not Q4 facts.

## 9. Zed integration strategy

* The same mechanism (generated `agent_servers` entries that launch `bin/dsq4-acp --profile <id>`), with prefix **`"Q4 · "`**. Q4's `zed.apply` replaces only `"Q4 · "` entries and keeps a dated backup in Q4's data root.
* **Do not run `zed --apply` from Q4 until M6.** Until then, `dsq4 zed` prints the entries and `dsq4 zed --check` only reads.
* M0 test: write production's entries plus a Q4 entry into a *temporary copy* of a Zed settings file, run both products' `apply` functions against the copy (both take a `settings` path), and check that each leaves the other's entries alone.

## 10. Backup and data isolation

* Archive prefix `DwarfStarQ4-Backup-`, manifest `kind: "DwarfStar Q4 backup"`, kept in Q4's assets root. Production's restore refuses it on `kind` (`backup.py:165`), and Q4's restore must refuse `"DwarfStar backup"`. This matters because Q4 versions (0.x) sort *below* 1.1.1, and production's "refuse newer" check would otherwise accept a Q4 archive.
* Q4 starts with an empty chats store. No import of DwarfStar chats, settings or agent sessions, in either direction.
* `permission-runtime.json` (Q4's own omp hash), approval mode and Workstation selection live in Q4's data root.

## 11. Current Qwen3.8-specific assumptions (D)

Legend: **G** generic · **38** Qwen3.8-specific · **≈4** likely compatible with Qwen4 · **✗4** definitely incompatible · **?** unknown.

| Assumption | Where | Class |
|---|---|---|
| 48 layers | catalog `architecture.layers`; Splash 1.6.1 `Qwen4ExpLayout` | 38, ✗4 (Qwen4: 40) |
| 512 experts / top-10 | catalog; 1.6.1 layout; visualizer `EXPERTS = 512` clamp and "512 would be perfectly even" text; concentration "ten busiest" | 38. Visualizer ≈4 (it reads `layers`, `experts` and `top_k` from the payload, and 256 fits under the clamp). Catalog and runtime ✗4 (256 / top-8) |
| Shared expert | Splash `sharedExpertSlices = 1, sharedExpertGate = true` default for every Qwen hybrid | G, ≈4 (Qwen4 has 1 gated shared expert, width 512) |
| Hidden 2560, hyper-connection rank 320, HC norm kernel width | 1.6.1 `HYPER_CONNECTION_NORM_HIDDEN 2560u` + `static_assert` | 38, ✗4 in 1.6.1 (fixed upstream in 1.7.6) |
| PLE / n-gram embedding (2-/3-gram hash, 8 heads per n-gram, 4-tap dilated conv, one layer, table in split part 2, disk-streamed) | catalog `ple` asset role; runtime policy "n-gram table read from disk"; Splash `Qwen4PleWeights`, `Qwen4PleHash`; visualizer PLE panel | mechanism ≈4; head dim 160 → 128 ✗4 in 1.6.1; DwarfStar's *handling* (separate split part, streamed) G |
| Tokenizer profile | Qwen BPE, vocab 248320, stop tokens 248044/248046; DwarfStar patch 0001 (`qwen2` profile) was for Swift only | ≈4 (Qwen4 uses the same Qwen3.5 BPE vocabulary and the same special ids). Patch 0001 not needed |
| Projector | `vision` asset required; shared BF16 mmproj for Scope/Swift | 38, ✗4 (Qwen4 tower: depth 27, width 1152, merger to 2048). Optional in Q4 until M10 |
| Context size | policy 131072 / output 81920; Splash 1.6.1 native 262144 + YaRN to 1.01M | policy G (Q4 uses 131072); runtime numbers 38 |
| KV format | INT8/INT8, 13248 B/token (12 full-attention layers × 1104) | mechanism G; bytes 38 (Qwen4 ≈ 11040 B/token, 10 FA layers) |
| DFlash2 | `incoai/Qwen3.8-Flash-Next-DFlash2`, shared by 3 models; required asset; policy "every token verified" | 38, ✗4 |
| Fixed target hidden-state taps for the draft | Flash-Next draft reads each layer's stream mean; Qwen4's draft reads the next layer's mix (`draftReadsNextMix`) | 38, ✗4 |
| Tensor naming | Splash reads llama.cpp-style `qwen4exp` GGUF names (`per_layer_token_embd.weight`, `qwen4exp.ple.*` metadata) | ≈4: Qwen4-35B-A3B GGUFs use the same `qwen4exp` architecture (confirmed in upstream 1.7.7 source) |
| Expert layout | GGUF per-layer stacked experts; Q2_0 GSQ-RCO for Scope, NVFP4→Q2 for Cyber | layout G/≈4; DwarfStar's quantization recipes 38 (not needed) |
| Reasoning profiles | efforts low/medium/off/xhigh per model; provider files send `reasoning_effort` and `chat_template_kwargs {enable_thinking, reasoning_effort}` | mechanism ≈4. Qwen4 levels are `off, low, high, xhigh` (default `high`); `medium` does not exist for Qwen4 |
| Sampling 1.0 / 0.95 / 20 / 0 | runtime policy | ≈4 (Qwen4's thinking-mode recommendation is identical) |
| GGUF metadata | split GGUF, part 2 = PLE; Splash finds part 2 by `-00002-of-00002` | ≈4 (Unsloth Qwen4 GGUFs are 2-part, part 2 = PLE) |
| Telemetry dimensions | ds2 DFlash cycle ring, ds3 router histogram page (48×512 sized), PLE aggregates. **All from DwarfStar's Splash patches, absent from stock 1.7.7** | 38, ✗4 until re-patched (deferred) |
| Layer × expert visualization | data-driven canvas, `Math.min(64, layers)`, `Math.min(512, experts)` | ≈4 (40×256 renders) once data exists |
| Model catalog schema | four required asset roles, `state_namespaces`, per-model ports, shared runtime policy with override reasons | G structure. Required roles and three-model fields 38 |
| Memory plan constants | Metal working set 51.84 GiB, reserve 1.5 GiB, Cyber's prefill override | working set and reserve G (machine facts); the rest 38 |
| Agent prompt | `prompts/scope-first-system-prompt.md` | ? (written for Scope; retest on Qwen4) |
| `acp/transport.ts` receipt check `payload.model==='qwen3.8-flash-next'` | test aid | 38, ✗4 |

## 12. Official Qwen4 architecture summary (E)

Pinned from the Hugging Face API and the repository's own `config.json`, `model.safetensors.index.json` and README at the pinned revision, not from secondary write-ups.

| | |
|---|---|
| Repository | **`Qwen/Qwen4-35B-A3B`** |
| Revision | **`849378c8db0d4537b7c6731738147378729d8920`** (created 2026-12-03, last modified 2026-12-04) |
| Licence | **Apache-2.0** (card metadata + `LICENSE`) |
| Architecture class | `Qwen4MoeForConditionalGeneration`, `model_type qwen4_moe` / text `qwen4_moe_text` (transformers 5.26.0.dev0) |
| Parameters | 35B total / ~3B active **plus 20B n-gram embedding and 2B MTP**: safetensors total 56,823,261,843 (BF16), 113.7 GB download |
| Layers | **40** = 10 × (3 × Gated DeltaNet → MoE, 1 × Qwen Sparse Attention → MoE) |
| Hidden | **2048**; vocab 248320 (padded), embeddings untied |
| Gated DeltaNet | 16 QK heads, 32 V heads, head dim 128, conv kernel 4, SSM state F32 |
| Sparse attention (QSA) | 16 Q / 2 KV heads, head dim 256, sigmoid output gate, partial rotary 0.25 (64 dims), interleaved M-RoPE [11,11,10], θ = 1e7. **Indexer**: MQA, 4 query heads + 1 shared key head, dim 128, block 4, budget 2048 tokens = 512 blocks |
| MoE | **256 experts, 8 routed + 1 shared** (gated), expert width 512, shared width 512; fused `gate_up_proj` tensors |
| Gated residual (hyper-connections) | 4 branches, bottleneck rank 256, final mixer instead of output norm |
| N-gram / PLE | bigrams + trigrams at layer index 2 (Splash `pleLayer = 1`, 0-based count of the same layer), 8 heads per n-gram, head dim 128 (`ple_embed_dim` 2048), conv kernel 4, base vocab 10,000,000, table split in 128 shards in the checkpoint (≈20B params) |
| MTP | 1 layer (full attention + its own 256-expert MoE + shared expert + hyper-connections, `fc_embedding`/`fc_hidden`), "trained with multi-steps"; uses the main embeddings |
| Vision | ViT depth 27, width 1152, 16 heads, patch 16, temporal patch 2, spatial merge 2, out 2048; image token 248056, video 248057 |
| Context | **1,048,576 native** (`max_position_embeddings`), no YaRN |
| Tokenizer | Same BPE vocabulary as Qwen3.5. Reference encoder is `tiktoken` + `encoding_qwen4.py` (`trust_remote_code`), which **distinguishes control tokens from text at the ID level**. `tokenizer-compat/` holds a Jinja template + `tokenizer.json` "for backward compatibility only", which can produce different IDs (for example `<think>` typed in user text). Stop ids 248044 / 248046; `<think>` = 248068 |
| Reasoning | `reasoning_effort`: `xhigh`, `high` (default), `low`, `off`; `preserve_thinking` on by default. Recommended thinking sampling 1.0 / 0.95 / 20 / 0; non-thinking 0.7 / 0.8 / 20, presence 1.5 |
| Supported frameworks (card) | Transformers, vLLM, SGLang, TokenSpeed; local: llama.cpp, Ollama, Unsloth, mlx-vlm, LiteRT-LM; **Splash-m1 1.7.6+** (from the release notes) |

**Compared with Qwen3.8-Flash-Next:** it is the same architecture family (GDN + QSA + hyper-connections + PLE + MoE + shared expert) at Qwen3.6-35B-A3B's sizes. Changed: 48→40 layers, hidden 2560→2048, GDN V-heads 48→32, Q-heads 24→16, experts 512×10→256×8, expert width 640→512, HC rank 320→256, PLE head dim 160→128, native context 262K→1M, new chat encoder. Unchanged: vocabulary and special ids, KV heads (2 × 256), full-attention period 4, indexer shape, n-gram order and heads, conv taps, RoPE θ, sampling.

## 13. Likely compatible components (reuse)

Workstation UI shell (Chats, Run, Live, Diagnostics, Settings), chat store and schema migrations, shared Workstation/Zed sessions, ACP launcher and approval presets (Ask / Workspace Auto / Full Auto), agent tools and sandbox, compaction and recovery, the lifecycle controller (ownership ledger, admission, health), the memory admission formula, setup/doctor/storage/cache commands, the backup/restore format (after renaming), the seal and release-check *mechanism*, the telemetry hub/SSE/UDP transport, `/status`-based request metrics, the visualizer's data-driven canvas, the split-GGUF + streamed-PLE asset handling, INT8 KV policy, and sampling defaults.

## 14. Incompatible components (replace or drop)

DwarfStar's Splash build (1.6.1 + patches 0001 to 0007) for Qwen4; the shared Qwen3.8 DFlash2 draft; the Qwen3.8 BF16 projector; the three model files, seven profiles and per-model state namespaces; Cyber's conversion and override; Swift's tokenizer patch; ds2/ds3 telemetry endpoints (absent from stock 1.7.7); `repack_split_gguf.py`, `ds3_*`, `telemetry_ab.py`, `splash_equivalence.py`; the scope-first prompt (until retested); the benchmark history; the migration scripts.

## 15. Splash feasibility (F)

1. **Does current Splash recognise the architecture?** DwarfStar's 1.6.1 (ds3): **no**. It has one `qwen4exp` shape, and a Qwen4-35B-A3B GGUF would fail `requireQwen4Layout` / the PLE hash check. **Upstream Splash-m1 1.7.6-m1+: yes.** It has `kQwen4_35BLayout`, the same `qwen4exp` GGUF architecture, Unsloth's 22 quants and mlx-community 3/4/6-bit verified upstream, and community GGUFs (mradermacher, DevQuasar) in 1.7.7.
2. **Loader changes:** none if Q4 adopts 1.7.7-m1. Porting to 1.6.1 would mean making the layout a family table, parameterising the PLE hash and shapes, and the `float32NormsOnly` / `attentionNormMean` corrections upstream added for Qwen4's norms.
3. **Kernel changes:** none on 1.7.7-m1. For 1.6.1 it would mean HC-norm kernels for width 2048, the 64-key draft-attention tile for 16/2 heads, and sparse-attention register tiles for 8 query heads per KV head (exactly upstream #119).
4. **Expert quantization/layout:** stock GGUF K-quants/IQ quants for MoE are supported, and 1.7.7 has M1-tuned decode tiles for Q4_K, IQ4_XS, IQ4_NL and Q6_K experts. DwarfStar's GSQ-RCO Q2_0 recipe is not needed (Qwen4 fits at 4 to 6 bits).
5. **N-gram / PLE:** the same mechanism (`Qwen4PleWeights` / hash / streamed row store, `--ple-memory`). Only shapes differ, and upstream handles them.
6. **KV handling:** same INT8 paged KV, prefix cache, SSD spill. 1.7.7 adds end-of-reply state retention (agent turns reuse the reply, TTFT 0.5 s → 0.1 s upstream).
7. **Tokenizer handling:** Splash's server tokenises with the Hugging Face tokenizer and renders Jinja chat templates, which for Qwen4 means `tokenizer-compat/`. It works, but the README warns that IDs can differ from the reference encoder (control-token sanitisation). **Risk, to be tested in M3.** Compare Splash's prompt IDs against `encoding_qwen4.py` on agent transcripts that contain tool calls and literal `<think>` text.
8. **Vision path:** upstream 1.7.6+ serves Qwen4 images. Deferred to M10; use `--language-only` until then.
9. **Telemetry:** the hub and request metrics work unchanged. The router, expert and PLE detail came from DwarfStar's ds2/ds3 engine patches, which do not exist for 1.7.7. Re-porting them is a separate project (deferred).

**Recommendation:** pin `paperniuk/splash` **1.7.7-m1 @ `cfffd2a35c9794ef33eab85664c33eb8f177c944`**. Build it from source into `~/AI/DwarfStar-Q4/Runtimes/splash-m1-1.7.7-m1` with a **new** Q4 build script that never touches production's Sources, apply **no DwarfStar patches**, and pin engine/shader/adapter SHA-256 values in Q4's `runtimes.json`. **Never use `install-m1.sh`**: it installs globally and switches a shared `splash-m1`.

## 16. Tokenizer feasibility

Feasible with no runtime change: same vocabulary, same special ids, and Splash already serves Qwen4 chats. The open issue is fidelity, Jinja-compat vs the reference `tiktoken` encoder. M3 acceptance: a token-ID diff on a fixed corpus (plain chat, tool calls, tool results, user text containing `<think>`/`<|im_start|>`), with any mismatch either sanitised in Q4's agent layer or fixed with a Q4 chat-template file (`--chat-template-file` exists in 1.7.7).

## 17. Quantization feasibility

No conversion is needed. The official repo ships BF16 safetensors only, and Splash cannot load `qwen4exp` from safetensors, but published GGUFs exist. Candidates (Unsloth, revision `85a51187d937d87d799be9a10fa30732ee31432c`):

| Quant | Part 1 (everything but PLE) | Part 2 (PLE) | Total download |
|---|---:|---:|---:|
| UD-Q4_K_M (upstream-benchmarked on M1 Max) | 22.04 GiB | 10.73 GiB | 32.8 GiB |
| UD-Q4_K_XL | 23.02 | 10.73 | 33.8 |
| UD-Q5_K_XL | 25.93 | 14.31 | 40.2 |
| UD-Q6_K_XL | 28.36 | 20.27 | 48.6 |
| Q8_0 | 35.61 | 20.27 | 55.9 |
| mmproj BF16 (later) | 0.84 | | |
| MTP Q8_0 (separate GGUF, later) | 1.87 | | |

Recommend **UD-Q4_K_M** for bring-up (the variant upstream measured on this exact machine class), and consider UD-Q6_K_XL for quality later. **To confirm before download:** that the GGUF was converted from Qwen revision `849378c` (check its `general.*` metadata via an HTTP range read of the header, a few MB). DwarfStar's "published file, byte for byte, SHA-256 pinned" provenance rule carries over unchanged.

## 18. PLE / n-gram feasibility

Same component, already implemented for Qwen4 in 1.7.7: a hashed 2-/3-gram table (≈156M rows × 128 at layer 2) in split part 2, streamed from SSD by default (`--ple-memory`). At Q4_K_M the table is 10.73 GiB (Scope's was 26.8 GiB), so keeping it resident is affordable on 64 GB if streaming costs throughput. That is an M4 measurement.

## 19. Memory estimate on M1 Max 64 GB

Ceiling: Metal working set 51.84 GiB (production measurement), required = planned + 1.5 GiB reserve. KV ≈ 11,040 B/token (10 FA layers × 1104, from production's INT8 figure), plus a small indexer key cache.

| Configuration | Weights resident | PLE | KV | Buffers (est.) | Planned | vs 51.84 |
|---|---:|---|---:|---:|---:|---|
| **UD-Q4_K_M, 128K, text-only, no draft** | 22.0 | streamed | 1.35 | ~3.5 | **≈ 27 GiB** | ~23 GiB headroom |
| same, PLE resident | 22.0 | 10.7 | 1.35 | ~3.5 | ≈ 37.6 | fits |
| UD-Q6_K_XL, 128K | 28.4 | streamed | 1.35 | ~3.5 | ≈ 33 | fits |
| Q8_0, 128K | 35.6 | streamed | 1.35 | ~3.5 | ≈ 40.5 | fits, tight with vision + draft |
| UD-Q4_K_M, **1M** (deferred) | 22.0 | streamed | 10.8 | ~4 | ≈ 37 | fits on paper |
| + RadixArk DFlash2 (BF16, size TBD) / + vision 0.84 | | | | | +~1 to 2 | fits |

These are estimates. Splash reports its own plan on `/status`, and that figure replaces these in the catalog at M4, as production did.

Throughput: upstream reports ~118 tok/s single-request decode *with* the DFlash2 draft (short code prompts, greedy, reasoning off). Without a draft I would expect roughly half that (memory-bandwidth bound on ~3B active parameters). Not measured; M4.

## 20. DFlash / MTP conclusion

* **The shared Qwen3.8 DFlash2 is incompatible.** Do not load it, and do not even list it in Q4's catalog.
* **Qwen4's own speculative paths:**
  - **RadixArk/Qwen4-35B-A3B-Dflash2** @ `cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7`: a single BF16 `model.safetensors`, licence **not stated in its card (unknown, must check)**. It is the family's default draft in Splash 1.7.6+ (60% acceptance on M1 Max), so it needs zero engine work.
  - **Qwen4 native MTP**: 1 layer, ~2B params, and Unsloth ships it as a separate Q8_0 GGUF (1.87 GiB). Splash does not execute MTP heads. Using it would be real engine work, or a different runtime.
* **Initial bring-up:** no speculative decoding, as you asked, **if Splash can serve without a draft**. I could not confirm that from source: the launcher has `--draft-model` / `--draft-revision` but no `--no-draft`, and the family table always names a draft. **This needs your decision** (see the closing question). Option A: resolve it first in M1 with the engine's own `model-check` / `--help` on configs only. If it is impossible, Option B is to accept RadixArk's draft from M2, since it is upstream-validated and Qwen4-specific (it does not "force" Qwen3.8's DFlash2 onto anything). Option C is a no-draft baseline in llama.cpp, which adds a second runtime.
* **M9:** compare RadixArk DFlash2 (ready now) against MTP (needs implementation). Expect DFlash2 to win on effort; MTP is research.

## 21. Proposed roadmap (adjusted)

The audit changes the shape of the plan: **the runtime exists, so the risk moves from "make it load" to "isolate, pin, verify fidelity, integrate"**.

| Milestone | Content | Exit criteria |
|---|---|---|
| **Q4-M0 Isolation** | Clone with `--no-hardlinks` at `7645db7`; remove DwarfStar tags, add an annotated `dwarfstar-v1.1.1` provenance tag; disable push to DwarfStar; `docs/PROVENANCE.md`. Rename package/CLI/env (`dsq4`, `DSQ4_*`), roots, bundle id, app name, ports, Zed prefix, agent state prefixes, backup kind. Delete the migration/legacy scripts, Scope/Swift/Cyber catalog and docs. Add a startup guard that refuses any DwarfStar root, port or app path. Make Q4's `local.json` and omp copy independent (no install yet). | `grep` finds no production path, port, prefix or `DWARFSTAR_` in product code; tests pass; the Zed apply-on-a-copy test passes; production's `bin/dwarfstar seal --verify` and `doctor` are identical before and after (run read-only); production's files untouched (`git status` clean, mtimes unchanged on its roots) |
| **Q4-M1 Inspection & pinning** | Clone Splash into Q4 Sources at `1.7.7-m1`; resolve the no-draft question; range-read GGUF headers to confirm provenance; choose the quant; licence check for RadixArk. **Then** ask before downloading (~33 GiB). | pins written to `runtimes.json` / `models/qwen4.json` (bytes, SHA-256, revisions) |
| **Q4-M2 Load** | Build stock 1.7.7-m1 into Q4 Runtimes; download the pinned GGUF; `dsq4 runtime start` with `--language-only`, 128K, port 8130, own HOME | healthy `/v1/models`; `/status` memory plan recorded; production's process scan sees it |
| **Q4-M3 Tokenizer + deterministic generation** | Token-ID diff vs `encoding_qwen4.py`; greedy short prompts; stop tokens; reasoning on/off | zero unexplained ID diffs on the corpus; deterministic repeats |
| **Q4-M4 Performance & memory** | prefill 2K/16K/64K, decode, TTFT, peak wired, PLE streamed vs resident | catalog `measured` block from evidence |
| **Q4-M5 Endpoint** | OpenAI-compatible via Splash plus the controller and Workstation lifecycle | Workstation Run/Models views operate Qwen4 |
| **Q4-M6 Agent** | Q4's own omp copy + `DSQ4_*` patch, tools, sandbox, `Q4 · ` Zed entry, real coding turn | a multi-turn tool-using task in Zed and in Workstation chats |
| **Q4-M7 Reasoning profiles** | `off / low / high / xhigh` (Qwen4's levels, not DwarfStar's) | profile switch without restart |
| **Q4-M8 Telemetry** | stock `/status` metrics first; router/PLE GPU telemetry only if you decide to re-port ds3 to 1.7.x | Live view honest about what is reported |
| **Q4-M9 Speculation** | RadixArk DFlash2 A/B; MTP feasibility study | measured acceptance and net speedup |
| **Q4-M10 Vision** | mmproj, images | image Q&A in chats |
| (later) | 256K, then 1M context | memory plan and long-context quality |

## 22. Risks

1. **Cross-contamination through inherited `DWARFSTAR_*` environment.** Mitigated by the M0 rename plus the startup guard.
2. **Global Oh My Pi bundle.** One `bun add -g` or `agent-patch` from Q4 breaks production's ACP (hash mismatch). Mitigated by Q4's own copy and a hard rule.
3. **Zed settings.** Both products rewrite one shared file. Mitigated by the prefix rule, separate temp names and no Q4 `--apply` before M6.
4. **Memory oversubscription** if both runtimes start. Mitigated by the existing process scan; verify it sees Splash 1.7.7.
5. **Splash no-draft mode unknown** (section 20).
6. **Tokenizer fidelity** (Jinja-compat vs reference encoder) degrading agent turns silently.
7. **Upstream churn.** Splash-m1 ships every few days (1.7.4 to 1.7.7 in a week). Pin one release and upgrade deliberately; do not track `latest`.
8. **Community GGUF provenance** (which Qwen revision and which converter). Verify the metadata before trusting.
9. **The M1/M2 port is unofficial.** Official Splash supports M3+. Q4 depends on a community fork, as production does.
10. **Agent prompt and policy tuned for Scope.** They may need rework for Qwen4's reasoning behaviour (its `high` default thinks more than Scope LOW).
11. **Accidental push.** A local clone's `origin` points at the production repo. Mitigated in M0.

## 23. Implement first

M0 only, in this order:

1. clone and provenance
2. rename the namespace (package, CLI, env, roots, app/bundle, ports, Zed prefix, agent state prefixes, backup kind)
3. delete the legacy migration scripts and the three-model catalog
4. add the guard that refuses production roots, ports and app paths
5. add the isolation tests (Zed apply on a copy, backup kind refusal both ways, env-inheritance test, grep gate)
6. check before and after that production is untouched

No runtime, model, Splash build or Zed write happens in M0.

## 24. Explicitly deferred

Downloads; any Splash build; any change to DwarfStar's Splash, Sources or Runtimes; global omp changes; Zed `--apply`; DFlash2 (either one) and MTP; vision; contexts above 128K (1M); ds2/ds3-style telemetry re-ports; a multi-model catalog or "universal model system"; Scope/Swift/Cyber compatibility; Inkling (present in Splash 1.7.x; not touched); chat import from DwarfStar; a GitHub repository and release flow for Q4 (your decision).

---

### Sources

* Qwen4-35B-A3B model card, config and tensor index at revision `849378c`: https://huggingface.co/Qwen/Qwen4-35B-A3B
* Splash-m1 releases 1.7.6-m1 / 1.7.7-m1 and source at `cfffd2a` (`runtime/model/Qwen4Exp.hpp`, `install/families.py`, `install/launcher.py`, `server/serve_options.py`): https://github.com/paperniuk/splash/releases
* RadixArk draft: https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2
* Unsloth GGUFs: https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF
* Secondary (not relied on for numbers): https://sebastianraschka.com/llm-architecture-gallery/models/qwen4-35b-a3b/ , https://docs.nvidia.com/nemo/automodel/model-coverage/vision-language-models/qwen/Qwen4-35B-A3B , https://huggingface.co/blog/qwen4 , https://docs.sglang.io/cookbook/autoregressive/Qwen/Qwen4-35B-A3B
* DwarfStar v1.1.1 (`7645db7`) and its Splash 1.6.1 source under `~/AI/DwarfStar/Sources/splash-m1/splash-src` (read only)
