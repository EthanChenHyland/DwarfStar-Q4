# Provenance

DwarfStar Q4 was derived **once** from DwarfStar and is an independent product from that point on.

| | |
|---|---|
| Ancestor repository | DwarfStar, `https://github.com/EthanChenHyland/DwarfStar` (local checkout `~/Developer/DwarfStar`) |
| Ancestor tag | `v1.1.1` (annotated tag object `2aa1b72036879bdb85a7bfc9e5c9895c2e24ffe0`) |
| Ancestor commit | `7645db7d36692ff119c4e077fab3e3f8944735ba` ("Merge pull request #9 from EthanChenHyland/release/1.1.1") |
| Derived | 2026-12-06, by `git clone --no-hardlinks` of the local checkout, `main` reset to the ancestor commit |
| Provenance tag in this repository | `dwarfstar-v1.1.1` (annotated, points at the ancestor commit) |

The ancestor commit is the first commit of this repository's history, so `git log dwarfstar-v1.1.1` shows DwarfStar's
history up to 1.1.1. Everything after it is Q4's.

## Independence

* **Production DwarfStar is not an upstream branch of Q4.** There is no remote for it and no workflow that fetches,
  pulls or merges DwarfStar changes into Q4. A DwarfStar fix that Q4 also wants is re-implemented here deliberately.
* **Nothing from Q4 is ever pushed to DwarfStar.** The repository has no remote. The tracked push guard
  (`scripts/git/pre-push`, enabled with `git config core.hooksPath scripts/git`) refuses any push to
  `EthanChenHyland/DwarfStar` or to the local DwarfStar checkout, and `tests/test_isolation.py` checks both the guard and
  the configured remotes. A separate GitHub repository for Q4 is a later decision. Until then Q4 stays local.
* **Production DwarfStar 1.1.1 is frozen and treated as read-only.** Q4 never writes, executes, deletes or shares
  anything in DwarfStar's checkout, roots, app, runtimes, agent install or Zed entries (see
  [ARCHITECTURE.md](ARCHITECTURE.md#isolation-from-production-dwarfstar)).
* DwarfStar's research history, benchmarks, three-model catalog (Scope, Swift, Cyber), Splash 1.6.1 patches and storage
  migrations were removed from this tree when Q4 was derived. They remain in DwarfStar's own repository and in this
  repository's history before Q4's first commit, but they are not Q4 history or Q4 facts.

## Kept from DwarfStar 1.1.1, as generic infrastructure

The Workstation UI and service, chats and sessions, the ACP/Zed integration mechanism, agent tools and the approval
policy, setup/doctor, backup/restore, the model lifecycle controller and admission, the seal and the telemetry
transport. Each was renamed into Q4's namespaces and re-pointed at Q4's roots.

## Q4's own pins

| | |
|---|---|
| Target model | `Qwen/Qwen4-35B-A3B` @ `849378c8db0d4537b7c6731738147378729d8920` (Apache-2.0) |
| Intended runtime | `paperniuk/splash` release `1.7.7-m1`, commit `cfffd2a35c9794ef33eab85664c33eb8f177c944`, stock (no DwarfStar patches). Release tarball `splash-1.7.7-m1-arm64-macos26.tar.gz` SHA-256 `81d82add18263a8cbe487519361edafbec955fb1344f58cb7a0fcbe5152704f2` (GitHub asset digest, to be verified on download) |
| Agent runtime | `@oh-my-pi/pi-coding-agent` 18.4.5, Q4's own copy (see ARCHITECTURE.md) |

The Phase 0 audit that led to these choices is [PHASE0-AUDIT.md](PHASE0-AUDIT.md).
