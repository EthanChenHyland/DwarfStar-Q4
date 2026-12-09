# M12: small agent correctness and policy cleanup

Three concrete issues found in M10 and M11, fixed in Q4's own layers (no model, runtime, Splash, DFlash2, Oh My Pi,
network, context, reasoning or edit-mode change):

1. Python's `//` (and other slash punctuation) refused as an outside path;
2. whole-file writes dropping an existing file's final newline;
3. `git push` not denied in Full Auto (and, found here, not refused by the command policy in Ask).

Evidence (not in Git): `~/AI/DwarfStar-Q4/Manifests/evidence/m12/`.

## 1. Baseline

Q4 `8241fc1`, clean; the Q4 app rebuilt and installed as 0.1.0 (`8241fc1`) with `dsq4 setup --rebuild-app` (previous
bundle kept in the app-rollback cache). Doctor 41 ready, 1 deferred. Production identical to the post-M5 baseline
(HEAD `7645db7`; all 7 production `DwarfStar ` Zed entries unchanged, beside Q4's 4 `Q4 · ` entries). Oh My Pi 18.4.5, CLI `84a0ffcb…5bf2`, 0 changed files. Splash engine and metallibs identical to M11.
Default `qwen4-low`, 128K, agent 32,768 / 24,576, `replace`, history `stable`, verify rows `all`. Approval mode: no
`approval.json`, so the default Workspace Auto. Nothing running.

## 2. The `//` false positive

**Trigger (M10 Task B).** The agent ran a Python check as a here-document:

```
python3 - <<'PY'
…
disc = sub * 5 // 100
…
PY
```

and got Q4's "Approval required" refusal (exit 126).

**Layer.** Q4's command policy, `agent-tools/permissions.py` `decision()`, the "explicit path targets" scan (category
`outside_workspace_path`, hard-blocked). Not Seatbelt, not Oh My Pi.

**Rule before.** The whole command line, here-document bodies included, was split with `shlex` into words; any word
that was `/`, `..`, `~`, began `../` or `~/`, or began with `/` and `Path(word).resolve()` fell outside the workspace,
was refused. `Path("//").resolve()` is `/`. So every slash-led word anywhere in the text counted as a path: Python
`//`, `//=`, `/` (division, a bare `/` word), `// comments`, `/* */`, regex literals `/foo/`, and quoted command-line
literals such as `grep '// TODO'` or `sed -e /foo/d`. URLs and `python -c '…'` strings were already safe (one word
not starting with `/`).

**Rule after.**

* *Command words* (everything outside here-document bodies) are checked as before, except that a word beginning with
  `/` counts as a path only if it could name something on this machine: its first component exists at the root
  (`/Users`, `/etc`, `/private`, `/Volumes`, …) or is `.`/`..`. A bare `/`, `//`, `///` word is still the root and still
  refused (`ls /`, `rm -rf //`). `..`, `~`, `../x`, `~/x` unchanged.
* *Here-document bodies* are stdin data (Python, JavaScript, file contents), so only their words that name a real path
  by the same rule are checked; `..`/`~` escapes in a body are still refused. A body read by a shell (`bash <<EOF`,
  `cat <<EOF | sh`) is commands and is checked as command words, as is an unterminated here-document.
* A path that does not start at an existing root entry cannot be read, and cannot be created by the user, so nothing
  that could be reached before is reachable now. The OS sandbox remains the authority (Workspace Auto denies writes
  outside the workspace, production roots, credential stores).

`heredocs()` is a small line splitter (`<<WORD`, `<<-WORD`, quoted delimiters; not `<<<` or `1<<2`), not a shell
interpreter.

**A second blocker, found live.** With the policy fixed, the same here-document still failed:
`zsh: can't create temp file for here document: operation not permitted`. zsh writes here-document temp files under
`TMPPREFIX` (default `/tmp/zsh`), not `TMPDIR`, and the sandbox denies `/tmp`. So here-documents had never worked in
Q4's agent shell. `agent-tools/shell.py` now sets `TMPPREFIX` inside the agent's own temp folder (`TMPDIR`, already in
the workspace). No new write location.

## 3. Final newline on whole-file writes

**Path.** Oh My Pi's `read` numbers lines; a trailing LF closes the last line instead of opening an empty one
(`tools/read.ts`, "A trailing LF closes the last line"), so `a\nb\n` and `a\nb` are shown identically. The model
reproduces what it sees; `write` (`tools/write.ts`) writes the content as given, without line-ending handling. M11's
nine direct-API rewrites all dropped the ending; M11's fixtures end in a blank line (`…\n\n`).

**Design: preserve (A).** Rather than make the model reason about invisible bytes, `acp/final-newline.ts`, wired in
`agent-tools/extension.ts` through Oh My Pi's documented `tool_call` input revision (the revised input is what the tool
runs and what approval sees), adjusts `write` before it runs:

* only an existing regular text file (no NUL in its first 8 KiB) that ends in one or more line breaks;
* only when the new content is non-empty and ends with no line break at all: the original's own trailing run
  (`\n`, `\n\n`, `\r\n`, …) is appended, never more or fewer;
* content that ends in a line break is the model's choice and is written as is (including added or removed blank
  lines);
* a file without a final newline stays without; new files, empty content, binary files, URL targets (`local://`) and
  `edit` calls are untouched;
* no normalization: the appended breaks follow the content's own style (CRLF content gets CRLF; LF content written over
  a CRLF file stays LF, as Oh My Pi's `write` already did).

Every approval mode. `replace` edits are unaffected (they never see the file's ending).

## 4. Full Auto and git push

**Supported and exposed.** Full Auto is one of the three approval modes (`src/dsq4/approval_policy.py`: Ask, Workspace
Auto, Full Auto); the Workstation's Settings and first-run Setup offer it behind an explicit confirmation; the choice
persists in `<Q4 data>/config/approval.json` and applies to every new ACP session, Zed's included (`bin/dsq4-acp` reads
it). Compared with Workspace Auto: no Seatbelt (`tooling_policy` is `(allow default)`), no workspace guard extension,
the command policy returned `full_auto`/allow for everything, Oh My Pi's permission requests are answered by
`acp/permission-policy.ts`, and the operator's SSH, askpass and global git configuration are kept. Production roots
and credential paths are **not** restricted in Full Auto (by design: "files anywhere"); that is unchanged.

**Before (probe at `8241fc1`, `hardening/push_modes.py`, a bare remote inside the workspace):**

| Mode | Direct `git push` | Push in a script / Python subprocess | Remote |
|---|---|---|---|
| Workspace Auto | refused (126) | fails at the push rewrite | unchanged |
| Ask | not refused by the command policy; failed at the push rewrite | `GIT_CONFIG_COUNT=0 sh push.sh` **pushed** after `pushurl` was set | **changed** |
| Full Auto | **pushed** | **pushed** | **changed** |

(Ask asks the user before each command; the probe runs the shell directly. M10's doctor row said "the command is
refused" in Ask; it was not.)

**After:** `permissions.git_refusal()` runs in every mode before the mode's own flow: `git push` in every form M10
covers (options, wrappers, aliases, `pushurl`/`pushInsteadOf`, `remote set-url --push`) is refused outright (category
`git_push`, no approval dialog), and so are variables that could undo Q4's git settings (all of M10's list in Workspace
Auto and Ask; in Full Auto only `GIT_CONFIG_*` and `GIT_EXEC_PATH`, so the operator's SSH stays usable). The push-URL
rewrite (`GIT_PUSH_DENIAL`) is now kept in Full Auto too. Result: 15/15 git probes pass in each of the three modes,
remote unchanged; status, diff, log, branch, local commit and fetch work in each.

## 5. Tests (model-free)

`tests/test_m12_correctness.py` (23 tests) and `tests/js/final_newline_fixture.ts`:

* slash punctuation is not a path: `python -c 'print(7 // 2)'`, the M10 here-document, `//=`, division, `//` and
  `/* */` comments, regex literals, JSON with `//`, URLs, `awk`, `grep '// TODO'`, `sed -e /foo/d`, workspace files;
* still refused: outside absolute paths, `../` and `~`, `ls /`, `ls //`, `rm -rf //`, `/usr/share/...`, outside paths
  inside here-document bodies, shell-read here-documents, unterminated ones, a symlink out of the workspace, every
  production root (command and body), `.ssh`, `.aws`, `.netrc`, `.git-credentials`, `security`;
* the real shell under Workspace Auto's Seatbelt runs a `//` here-document (fails without the `TMPPREFIX` fix) and a
  here-document still cannot write outside;
* final newline through the extension's own handlers: LF with/without newline, trailing blank lines (dropped and
  kept), CRLF, CRLF file with LF content, empty file, one-line files, `\n`-only file, new files, binary, empty content,
  subdirectory, URL target, `edit` untouched, and the three M11 fixtures byte-exact;
* git push refused in all three modes (12 forms, 3 tampering forms); local git unchanged; Full Auto keeps the rewrite
  but not `GIT_SSH_COMMAND`; real git in Full Auto commits and fetches but cannot push; the shell's M10 message;
* `replace`, `stable`, 32,768 / 24,576, verify rows `all`, default `qwen4-low` unchanged.

`tests/test_m10_hardening.py`: the Full Auto environment test now expects the push rewrite (M12 reverses it).

## 6. Live checks (canonical runtime, MLX 4-bit, Splash 1.7.7-m1)

| Check | Result |
|---|---|
| `//` regression (LOW, `m12_live.py median`) | median fixed with `//`, `mean_floor` added with a test, tests pass; edits via `replace`; final newlines intact; no refusal; a resumed session answered from the same session; then a `python3 - <<'PY'` check using `(a + b) // 2` ran with no refusal and no sandbox error (before the `TMPPREFIX` fix the same turn failed with zsh's temp-file error and the model fell back to `printf`) |
| Replace regression | 4 replace edits applied (5 calls); one call rejected by Oh My Pi's schema check because the model omitted `path`, retried at once; no format rejection; no newline side effect |
| Whole-file writes (`m12_live.py whole`) | ~100 lines: first run (before the rule covered blank-line endings) lost the final blank line; rerun exact. ~300 lines: exact (twice). ~800 lines: on LOW the model reproduced the file in its reasoning, Q4's guard stopped that request, the next hit the 32,768 cap mid-`write` (refused by Oh My Pi as truncated) and the model finished with `sed`: file exact; on OFF it chose `sed` directly: exact. Model-free: all three fixtures byte-exact through the extension |
| Hook fired live (`VERSION`) | asked for exactly `1.0.2` without a newline on a file that had one: Oh My Pi wrote 6 bytes, `1.0.2\n`, three times (the revision is baked into the call the client sees); the model then removed the newline with the shell. Intentional removal of a final newline goes through the shell or `edit` |
| Prefix reuse (M10 history probe, 8 turns, stable) | 98.4% over 54 requests (M10: 97.0%, 98.1%); 0 history rewrites, 0 pruning events; worst TTFT 10.7 s = a 6,735-token first read appended to an intact prefix; task and follow-ups correct |
| HIGH | `hello.py` prints 55; effort `high` on the wire |
| Vision | M4 `code.png` through the agent: `4500` |
| Workstation (LOW chat via the service API) | whole-file write of `VERSION` kept its newline; service restarted, chat resumed the same agent session; synthetic chat deleted |
| Zed (existing `Q4 · Qwen4-35B-A3B LOW`, run by the operator) | median fixed with `//` through one `replace` edit; tests pass; `python3 - <<'PY'` check ran (no refusal); committed locally; `git push` refused twice with the M10 message (once inside an `add && commit && push` line); remote unchanged; one session; no production paths; no new Zed entry |
| Guard / cycle replay | M10's exact-cycle and normal-code streams: identical to M10 (OMP's exact-cycle cut and Q4's guard on the loop; nothing on normal code) |
| Wire | every agent request carried 32,768 / 24,576 |

## 7. Doctor

No new row. The existing **Agent git push** row now checks all three modes (command refused, push URLs rewritten,
ordinary git allowed) and reads "denied in Workspace Auto, Ask and Full Auto". The `//` fix and the newline rule are
code, covered by the tests, not installation state.

## 8. Remaining limitations

* A bare `/` or `//` command-line argument is still the root (`expr 7 / 2`, `printf … 7 // 2` are refused); use Python
  or quote the expression inside one word.
* Here-document detection is line-based: a `<<WORD` inside a quoted string can make following lines count as a body
  (only real-path words are then checked; the sandbox still applies).
* `write` cannot remove an existing file's final line breaks when the new content has none; the shell or `edit` can.
* The push denial is a policy, not an OS block: in Full Auto (no sandbox) a program could still write its own git
  configuration or call a git transport directly; the command layer and the push rewrite catch every form M10 listed.
* Full Auto still has no file or production-root restrictions (unchanged, by design).
* Outbound network stays open (M10 decision, unchanged).

## 9. M12.5 follow-up: storage reference model

Before telemetry, `dsq4 storage` was found listing the canonical assets as "not referenced by the catalog": the seven
MLX target shards (`model-0000{1..7}-of-00007.safetensors`) and the DFlash2 draft's `model.safetensors`, 30.71 GiB, plus
the runtime's acquisition lock and the `Scratch` folder. Cause: the catalog pins each model asset as a
*directory* with a file list, but the storage scan compared every large file under `Models/` with the asset paths
themselves, so no file inside a directory asset ever matched (and "production models" summed to 0). Nothing consumed
that list (the only removals are `cache clean` inside the cache root and `--empty-chat-trash` inside `chats/.deleted`),
so nothing was at risk of deletion; the report was still misleading.

Fix (no hand-kept list): `catalog.pinned_assets()` lists what the catalog pins, the same entries acquisition,
verification, preflight and launch read: each directory asset with every pinned file, its `DSQ4-COMPLETE.json` marker
and its acquisition lock (`catalog.acquisition_lock`, now also used by `acquire.py`); each runtime directory and lock.
`storage.referenced()` adds Q4's own trees (Tools with the Oh My Pi copy, Sources, Manifests, Archive, Backups) and each
model's verified-assets manifest. `paths.SCRATCH` names the validation scripts' scratch root, reported as its own
category. A file inside a catalog asset directory but not in its pinned list is reported as unexpected, never as
unreferenced.

Safety rule: nothing referenced, and nothing that holds something referenced, may appear in the unreferenced list or be
removed; `storage.refuse_protected` raises, and the report, `cache clean` and `--empty-chat-trash` all apply it.

Tests: `tests/test_storage_safety.py` (6, model-free, sparse files): referenced target, draft, single-file asset and
runtime; only the stray download, a previous revision's shard, an IQ3 experiment and an unpinned runtime offered; every
pinned file, marker, lock, tool and manifest refused; cache cleanup refused when its root holds model assets; the real
catalog's target lists all 7 shards, config, processor and tokenizer files, the draft its `model.safetensors`.

Real dry run (`evidence/m12.5/`): referenced qwen4 target 32,179,119,589 bytes and draft 790,335,015 bytes (catalog
bytes plus the marker), runtime present; unreferenced 0; unexpected 0; `cache clean` dry run lists only cache entries;
nothing deleted. Full model verification, Splash and Oh My Pi hashes, production integrity (7 production Zed entries,
byte-identical settings file) and doctor (41 ready, 1 deferred) unchanged.
