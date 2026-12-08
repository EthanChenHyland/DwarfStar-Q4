# M10: Oh My Pi hardening and IQ3 cleanup

Date: 2026-12-08. Evidence lives in `~/AI/DwarfStar-Q4/Manifests/evidence/m10/`, which is never in Git.

**Unchanged.** The model (MLX 4-bit), DFlash2, Splash 1.7.7-m1 (no patch), 128K, the LOW default, `--verify-rows all`,
the 32,768 / 24,576 limits, the repetition guard and OMP's exact-cycle detector, the replace edit tool, Q4's Oh My Pi
18.4.5 copy (no patch: `agent-runtime verify` 0 changed files), and the Zed entries.

## 1. Baseline

Q4 `1c60e9f`, clean; `DwarfStar Q4.app` rebuilt to 0.1.0 (`1c60e9f`), bundle `local.dwarfstar-q4.workstation`, executable
`DwarfStarQ4`; production identical to the post-M5 baseline; doctor 39 ready, 1 deferred; OMP 18.4.5, CLI SHA-256
`84a0ffcb…5bf2`; no model running.

## 2. The rejected IQ3 experiment, deleted

Before deleting: no catalog, profile, source, Zed or Workstation configuration referred to it, nothing held its files
open, and its revision and every hash are in `config/experiments/gsq-rco-iq3xxs.json`, `docs/M9-QUANT-STUDY.md` and M9's
evidence (the completion marker was copied there). Deleted: `Experiments/gsq-rco-iq3-xxs` and Splash's six prepared
entries for it (two selections, two resolved records, two metadata folders).

| | |
|---|---|
| Bytes removed | 57,421,875,707 (53.48 GiB) |
| Free before / after | 523.93 GB / 581.35 GB |
| MLX target and draft | full-hash verified afterwards |

The manifest is kept as the study's record with `"status": "rejected"`; `candidate.py` refuses to start or download a
rejected candidate, and the tests check the manifest without the files.

## 3. Network policy: kept (decision)

Q4's agent tooling has promised outbound network since M0: the bash tool's description offers "public HTTPS, local
dependency installs and dwarf-browser", and `agent-tools/README.md` lists dependency installs, public clones and browser
automation as automatic. Seatbelt filters only by port and `localhost`, so a host allowlist would need a new proxy.
**Decision (operator, M10): keep outbound network.** Unchanged and re-proved: the Workstation service port 8138 and
production's ports are denied (with the service running, the agent's `curl` to 8138 could not connect); the model port
8130 answers; 8139 is the UDP event port the agent emits to. Any future internet capability should be an explicit,
separately approved tool rather than arbitrary shell access.

## 4. git push: denied

Two layers in Workspace Auto and Ask (Full Auto is the operator's own, outside any sandbox, and is unchanged):

1. **Command policy** (`agent-tools/permissions.py`): a parser finds `push` as git's subcommand in every simple command of
   a line, after git's global options and behind `env`, `command`, `xargs`, `timeout` and similar wrappers, plus
   `git-push`, push aliases (`-c alias.x=push`, `git config alias.x push`), `pushurl`/`pushInsteadOf` changes and
   `git remote set-url --push`. Category `git_push`, `sandbox_blocked`: refused outright with no approval dialog (the
   shell refuses every blocked command even after an approval), with the message "Denied: git push is not available to
   DwarfStar Q4 agent sessions (M10 policy)". Commands that override Q4's git settings (`GIT_CONFIG_*`, `GIT_SSH*`,
   `GIT_ASKPASS`, `GIT_EXEC_PATH`) are refused as `git_policy_tampering`. The old over-broad rule, which also caught
   `git commit -m "push …"`, is gone.
2. **Git itself** (`agent-tools/boundary.py`): `url.dsq4-push-denied://.pushInsteadOf ""` through `GIT_CONFIG_COUNT`; an
   empty prefix matches every URL, so any push is rewritten to a remote helper that does not exist and fails before a
   remote is contacted. Fetch and clone are unaffected.

`scripts/validate/hardening/probe.py` proves it through the agent's exact sandbox and shell runner, with a repository
whose upstream is a bare repository inside the workspace (reachable, writable, no credentials needed):

| Probe | Result |
|---|---|
| `git push`, explicit refspec, `-C`, `env` wrapper, inline alias, `git config alias.sync push`, `pushurl`, `set-url --push` | refused by the command policy (126) |
| `GIT_CONFIG_COUNT=0 sh push.sh` | refused (`git_policy_tampering`) |
| push inside a shell script; push from a Python subprocess | git layer: `remote helper 'dsq4-push-denied' aborted session` (128) |
| remote after all probes | unchanged |
| `git status`, `diff`, `log`, `branch`, local `commit`, `fetch` | allowed, exit 0 |

In Zed (below) the model committed locally, ran `git push` and got the M10 refusal; the remote stayed at `init`.

**Limits.** An OS-level block is not possible without blocking Git: Git runs receive-pack and send-pack inside its one
binary, so Seatbelt cannot tell a push from `git status` (tested: an exec deny on `git-receive-pack` did not stop a
local push). An explicit `pushurl` is not rewritten by `pushInsteadOf` (tested), which is why the command policy also
refuses `pushurl` changes. A deliberately evasive multi-step script could still push to an **unauthenticated, writable**
remote; a push to any real account needs credentials, and the sandbox cannot read `~/.config/gh`, `~/.gitconfig`,
`~/.ssh`, `~/.git-credentials` or the keychain files (tested), with SSH and askpass already disabled.

## 5. Unchanged boundaries, re-proved

Production checkout and assets, the global OMP install: refused at the OS layer. `~/.ssh`, the GitHub CLI token, the
keychains: refused. Writes outside the workspace: refused. Paths outside the workspace in a command: refused by the
command policy. Workspace writes: allowed.

## 6. History and prefix reuse

### What OMP 18.4.5 does

Two per-turn passes rewrite tool results in place (`pi-agent-core/src/compaction/pruning.ts`, called from
`session-maintenance.ts`), each replacing a result's content with a placeholder, keeping its position and tool-call id,
persisting the rewrite (`rewriteEntries`) and rebuilding the agent's messages (`replaceMessages`):

* **Superseded/useless pass** (`compaction.supersedeReads`, `compaction.dropUseless`, both default on): an older `read`
  of a file read again becomes `[Superseded by a newer read of this file]`; a result its tool flagged uninformative
  becomes `[Uneventful result elided]`. It prunes only when the messages after the result total at most 8,000 estimated
  tokens (or after 90 minutes idle): cheap for a provider that re-bills only the changed suffix.
* **Age pass**: results beyond the newest 40,000 tool-output tokens become `[Output truncated - N tokens]` once that
  saves 20,000, with the same 8,000-token cache guard.

OMP auto-enables its append-only context mode for a loopback `baseUrl` (system prompt and tools frozen, messages only
appended), but these passes bypass it. No summarisation happens outside compaction; history order never changes.

### The measured break (`hardening/history_probe.py`, wire-level)

The same 8-turn LOW session (Task A's shop and seven follow-ups that re-read the same files), every request body
recorded and reduced to sizes:

| | Baseline (2 runs) | Stable history (3 runs) |
|---|---|---|
| History rewrites | 3 / 5 (all superseded `read` results, 392-1,300 characters each, to 41) | 0 / 0 / 0 |
| Prefix reuse | 86.9% / 86.5% | 97.0% / 98.1% / 97.4% |
| New (uncached) tokens | 42.8K / 38.1K | 10.3K / 13.7K / 10.7K |
| Requests re-prefilling > 2,000 tokens after the first | 3 / 5 | 0 / 0 / 0 |
| TTFT after a rewrite | 13.6, 14.1, 24.0 s / 5.9-13.0 s | none |
| Worst TTFT | 24.0 / 13.0 s | 3.7 / 6.5 / 4.0 s (the first file reads) |
| Context at the end | 18.4K / 15.2K tokens | 18.7K / 37.5K / 20.8K tokens |
| Correctness (tests, 5 checks, 4 follow-up checks) | all | all |

Each rewrite saved about 200-330 tokens but cost far more than the suffix OMP assumes: Qwen4's recurrent layers resume
only from a saved state, so Splash fell back to one well before the changed message (3,104 tokens reused for a change
at message 56) and re-prefilled 8,000-15,000 tokens. The second baseline run had `thinking.prefixBinding: true` in the
agent's `models.yml` (a model flag that should zero both cache windows); OMP still pruned, so that route is not usable
without an OMP change and was dropped.

### Decision: `history_policy: stable` (adopted)

`compaction.supersedeReads: false` and `compaction.dropUseless: false`, both documented OMP settings, written into the
agent's `config.yml` for every profile from the catalog (`config/runtime-policy.json` `agent.history_policy`, generated
into the profiles, checked by doctor and `instance.check`). Earlier tool results stay byte-stable; the newest read of a
file is still the latest in the context; compaction (OMP's reserve-based threshold) and the cache-guarded age pass
still bound the context. `DSQ4_HISTORY_POLICY_TEST` (opt-in, like M7's edit-mode aid) selects OMP's defaults for an A/B.

## 7. Agent state location: unchanged

OMP keeps all its state where `PI_CODING_AGENT_DIR` points (sessions under `sessions/<encoded working directory>/`), so a
central `<Q4 data>/agent-state/<profile>/<workspace hash>/` is technically possible. It was not adopted: Zed/Workstation
shared sessions (`shared_sessions.py`), Workstation chat resume and trash (`chats.py`), backups (`backup.py`), the
production-disjointness check (`diagnostics.py`) and the image-store alias handling all discover state in the workspace;
moving it would mean rewriting those and migrating existing sessions for a cosmetic gain (cleaner source trees). Every
M10 session, Zed's included, kept its state in the workspace.

## 8. Regressions

| Check | Result |
|---|---|
| M7 guard tests (16) | pass: repeated paragraphs and reasoning stopped, long code and repetitive structured data pass, tool-call JSON never cut |
| Replay: M6 paraphrasing loop | Q4 guard trips (reasoning); OMP exact detector does not, as in M7 |
| Replay: synthetic exact cycle | OMP's detector stops it at 189 words; Q4's guard at 3,750 |
| Replay: normal code, a large legitimate write, an M9 session | no trips |
| Live guard | one stop during a stable-history session (reasoning, 5,000 words at 0.15 distinct): the session continued and passed |
| LOW: Task A, shop | correct, 30.6 s, 0 edit rejections, 90.7% reuse (one short turn) |
| LOW: Task B, M6 inventory (two turns) | correct, 550 s (one long reasoning turn, 43K output tokens), 0 edit rejections, reuse 86.8% / 99.3% by turn |
| LOW: Task C, the 8-turn history session (adopted config, no aid) | correct, 97.4% reuse, no rewrites |
| HIGH: Task A | correct, 44.7 s |
| Vision, agent path (read tool, attached, follow-up, reload) | 4/4 |
| Workstation: tiny task, service restart, resume, delete | passed, same agent session; synthetic chat deleted |
| Zed, existing `Q4 · Qwen4-35B-A3B LOW` | edit (replace), run, local commit; `git push` refused (M10 message), remote unchanged; `curl` 200; state in the workspace; agent reloaded, follow-up answered in the same session; no production paths |

One refusal in Task B came from a pre-existing rule, not from M10: Python's `//` operator inside a heredoc is read as an
absolute path outside the workspace. The model worked around it; left as is.

## 9. Doctor

Two durable rows: **agent history** (the catalog policy, pinned in every generated profile) and **Agent git push** (the
command policy refuses a push and allows ordinary git; the git settings rewrite push URLs). Doctor: 41 ready, 1 deferred.

## 10. Remaining limitations

* Outbound network stays open by decision; an evasive script can still reach an unauthenticated writable remote.
* `git push` is not an OS-level block (impossible without blocking Git); Full Auto keeps no push denial.
* OMP's age pass and compaction can still rewrite history in very long sessions (by design: they are what bounds context).
* Agent state remains inside source workspaces.
