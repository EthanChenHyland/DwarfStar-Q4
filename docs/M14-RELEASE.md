# M14: release readiness and the first tagged release (0.1.0)

Proof that the complete DwarfStar Q4 product installs, verifies, runs, backs up, restores and recovers from a clean
state, then the first annotated release tag. No new product feature; the defects release testing exposed were fixed
before tagging. Procedure and contracts: [RELEASE.md](RELEASE.md). Evidence (not in Git):
`~/AI/DwarfStar-Q4/Manifests/evidence/m14/`.

## Version

`v0.1.0`: no `v*` tag existed (the only tag, `dwarfstar-v1.1.1`, is the provenance tag); package, `pyproject.toml` and
the app all report 0.1.0; the changelog's only entry was an untagged 0.1.0 placeholder; Q4 versions are independent
of DwarfStar's (0.x). Provenance: DwarfStar v1.1.1, `7645db7d36692ff119c4e077fab3e3f8944735ba`.

## Baseline (before any change)

HEAD `cf4dccc` (clean), app 0.1.0 (`cf4dccc`, `local.dwarfstar-q4.workstation`, `DwarfStarQ4`), doctor 42 ready,
storage clean, 540 GiB free, model and draft full hashes ok, Splash identical to M13, Oh My Pi 18.4.5 verified, Zed
settings `293d5f5e` (7 production + 4 Q4 entries), production identical to the post-M5 baseline, no Q4 listeners.

## Release inventory (Q4 branch point to M13, as capabilities)

Isolation (M0: identity, roots, ports, environment, namespaces, backups, process guard) · Qwen4 runtime (M1-M2: MLX
4-bit, stock Splash 1.7.7-m1, DFlash2 draft, verified acquisition) · agent (M3: token and tool fidelity, sandboxed
Oh My Pi copy, sessions; M7 `replace`; M10 stable history, git push denied; M12 heredocs, final newline, push denied
everywhere) · Zed (M3.5, M5) · vision (M4) · reasoning profiles (M5) · context and performance (M6, 128K served) ·
reliability (M7 output cap and repetition guard) · storage safety (M12.5) · telemetry (M13 Layer A). Evaluated and
not adopted: OpenCode (M8), GSQ-RCO IQ3_XXS (M9), Burst (M11).

No experimental artifact is wired in: no product file references OpenCode, IQ3/GSQ-RCO, Burst/DankAttn, an experiment
port or scratch; the IQ3 manifest (`config/experiments/`, status `rejected`) is read by nothing; the agent resolves to
Q4's own copy; OpenCode stays under `Tools/` unused (no profile, launcher, doctor row, setup step or Zed entry);
`release-check` now checks this.

## Defects found by release testing, fixed before the tag

| Found by | Defect | Fix |
|---|---|---|
| Backup audit | A crafted Q4 backup could write any `code/...` path into the checkout (only `config/local.json` was guarded, and only against overwrite) | Restore accepts only what a backup holds (chat records, images, workspace files, state, folders, `code/config/local.json`, `catalog/*`); anything else refuses the archive |
| Backup audit | Restore moved staged files into place one by one; a failure part-way left earlier files replaced | All-or-nothing commit: replaced files are kept in staging and put back, added files removed, before the error is raised |
| Backup content audit | Images attached to chat messages (M4) were never backed up | `chats/<id>/images/*` are backed up and restored byte-identical |
| Recovery test | `restore --apply` crashed when the data root did not exist | The data root is created |
| Clean-install audit | The agent copy could only be imported from the global Bun install (production's) | `dsq4 agent-runtime acquire`: frozen-lockfile install in Q4's cache, pin check, import, patch |
| Real acquire (npm) | Q4's copy through M13 carried two inert source edits (and the same two in the bundle) from an unrelated local project, so it could not be reproduced | Re-pinned to the clean npm tree and bundle (`62da40d6…`, stock `63fc92a4…`, patched `26d9892d…`); re-installed; old copy archived; agent smokes re-run |
| Clean-root simulation | Importing from another Q4 copy recorded that copy's `PROVENANCE.json` as a tree file, so verify failed | Excluded from the import manifest |
| Live view | A fresh engine showed `0 ms / 0 ms`, `0.0 tok/s`, `0.0% of 0` (never measured) | Lifetime rates, percentiles, reuse and acceptance appear only once counted |
| Workstation status | The tooling label said "DwarfStar Q4 Scope Coding 128K" (production's model) | Names Q4 |
| Release-check | Its model row counted doctor rows ("13 models"); it did not check the agent, manifest, storage, Zed, partials, listeners or experiments | Rewritten rows; new invariants |

## Release tooling

* `release/manifest.json` (`bin/dsq4 release-manifest --write | --verify [--full]`): deterministic, no absolute paths.
* Seal schema 3: adds the agent runtime state, product identity, app bundle identity and the manifest digest; the
  executable path is written relative to `~`; verify also checks the installation against the manifest.
* `release-check [--full]`: model and draft files, release manifest, agent runtime, profiles, no experimental defaults,
  isolation, Zed entries, storage, partial downloads, listeners (besides the inherited rows).

## Results

**Environment note.** During testing the Mac entered real sleep cycles (power log: `Maintenance Sleep` / `DarkWake`),
which froze every process for minutes at a time; one model request stalled for 6 minutes mid-tool-call and Oh My Pi's
stall retry recovered it. Wall-clock times below are therefore not performance figures; M14 measures correctness only.

**Clean-root install simulation** (`scripts/validate/release/clean_root.py`): fresh `DSQ4_*` roots, minimal environment
(PATH `/usr/bin:/bin:/usr/sbin:/sbin`, no shell state, no `DWARFSTAR_*`), the verified model, draft and runtime placed
by APFS clone (no download, no extra space): every acquire plan reports present, `model verify --full` passes in the
new root, the agent imports and matches the pin, setup twice (second run: every step "already done"), doctor 42 ready,
`release-manifest --verify` ok, seal and verify ok; a tampered Splash file fails the seal naming it, restoring passes;
chats, telemetry sessions, logs, caches and scratch leave the seal valid. 20/20 steps.

**Agent acquisition** from npm (one download, approved): the frozen-lockfile install exposed the foreign edits above;
after re-pinning, `agent-runtime acquire --yes` runs end to end (install from Q4's own cache, pin match, import, patch
stock to `26d9892d…`); `~/.bun/install` untouched.

**Interrupted / offline / mismatch / disk / already present:** acquisition tests cover Range resume, a partial from an
earlier run, a server ignoring Range, hash mismatch (rejected, never promoted), already-verified files (never
re-downloaded), the disk gate, the lock, and (new) no network (partial kept, nothing promoted).

**App:** `local.dwarfstar-q4.workstation`, `DwarfStarQ4`, 0.1.0, icon, ad-hoc signed, no production path in the
bundle; launch (service up in 2 s), quit (service and app gone), reopen (serves the UI and the Advanced cards).

**Workstation** (LOW, synthetic, through the service API): fix + `replace` edit + tests pass, follow-up `5`, image
`4500` (stored image byte-identical), resume after a service restart in the same agent session; telemetry live;
no denied path, no tool-format issue. Re-run on the re-pinned agent: all checks pass.

**Profiles:** OFF (`enable_thinking false`, 0 reasoning tokens), LOW, HIGH, XHIGH (effort on the wire and in the
receipt, reasoning on); each correct (`42`) with its own `.omp-dsq4-<profile>-agent`; all on the catalog's one model.

**Zed** (`Q4 · Qwen4-35B-A3B LOW`, user-driven): `median([])` fixed, tests pass, committed locally, `git push` denied
(exit 126, "not available to DwarfStar Q4 agent sessions"), remote unchanged; reopened from history, the same session
answered correctly; receipts at the hub; Zed settings byte-identical.

**Vision** (M4 fixture `code.png`): `4500`; follow-up after a service restart in the same session names the
`result = p` bug; the stored image is served back byte-identical.

**Telemetry:** model stopped: no running snapshot; start: `running`, new instance; decode snapshots, lifetime
DFlash2 drafted/accepted, receipts with acceptance and tokens per cycle, prefix reuse, memory with ledger, PLE rows,
image counts; `DSQ4_TELEMETRY=0`: nothing published, chats unaffected; no receiver on 8139: a direct agent turn
completes normally.

**Storage:** canonical target, draft and runtime referenced; nothing unexpected or unreferenced; nothing canonical
offered for cleanup.

**Backup / restore:** real backup (0.28 s, 21 files, 61 KB, mode 0600, manifest = archive); Q4-only content, no
production paths, no secrets, no weights, no scratch; restore into an isolated root byte-identical (17 files), doctor
42 ready after `setup`; refusals through the CLI: production backup, wrong product, traversal, `code/` path, newer
schema, incomplete, not a zip (nothing written); production refuses a Q4 backup (its own code, read-only);
all-or-nothing commit tested. **Recovery:** chat created in an isolated root, backed up, data root deleted, restored,
`setup`, `assets`: the chat resumed in the same agent session and recalled `BLUEJAY-17` without tools.

**Isolation:** with Q4's model loaded, production's own guard refuses a production start; the model-free tests cover
Q4 refusing while production holds a model. Ports 8130/8138/8139 on 127.0.0.1 only, none of production's, none after
stop. Started from a shell with `DWARFSTAR_*` set: none reach the service or Splash; Splash runs with Q4's roots and
a Q4-owned HOME. Production: identical to the post-M5 baseline (HEAD `7645db7`, 7 production Zed entries, no Q4 names in
its roots, guard clean).
