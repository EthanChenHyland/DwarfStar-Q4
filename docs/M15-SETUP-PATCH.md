# M15: 0.1.1 setup patch and public-release preflight

A patch release: one setup defect found after the 0.1.0 tag, its structural fix, the hardening that keeps a
contaminated agent tree out, and the preflight for publishing the repository. No product feature; model, draft,
runtime, profiles, context, telemetry, network policy and edit mode are unchanged. `v0.1.0` is untouched. Evidence
(not in Git): `~/AI/DwarfStar-Q4/Manifests/evidence/m15/`.

## The defect

Reproduced with a clone of `v0.1.0` against this Mac's existing installation (its app built to a temporary path):
setup said `Configuration already done` and exited 1; the clone had no `acp/vendor/omp`, `agent-tools/state` or
`agent-tools/cache`; doctor: Agent sources link blocking, Agent browser not detected, Zed entries "not applied".

**Root cause.** The three links are checkout-local derived state, created only by `instance.link_agent_tool_data()`
inside `generate()`. Setup called `generate()` only when `missing_roots or any(drift)`, two predicates about *shared*
state (Q4's roots, and the generated files in the data root). With the shared installation prepared, a new checkout
never got its links. Separately, `acp/vendor/omp` was created only when absent, never repaired when wrong.

**Doctor's Zed row** compared the installed `Q4 · ` entries with entries rendered for *this* checkout's launcher, so
the valid entries of another checkout read as "not applied".

## The fix

* `instance.ensure_checkout_links`: for each checkout-local link, from Q4's path layer (`STATE`, `CACHE`,
  `paths.omp_packages()`, never a home path): missing → created; a symbolic link pointing elsewhere or at nothing →
  repaired; a real file or folder in its place → refused and kept; correct → untouched (no rewrite, same inode and
  mtime). The vendor link waits until Q4's agent copy exists with its import record at the pinned version.
* Setup has its own **Checkout links** step, run every time, independent of the shared Configuration step; a dry run
  reports what it would do. Runs with overridden roots (`DSQ4_DATA`/`DSQ4_CACHE`) still never touch a checkout's links.
* Doctor's Agent sources link row checks the link's target. `zed.check` recognises entries that are this catalog's
  entries apart from the launcher of another Q4 checkout (`bound_to`); doctor reports them ready and names it.
* Agent runtime, fail closed: `agent-runtime import` refuses a source whose tree differs from the pin;
  `agent-patch --apply` refuses a bundle whose stock form is not the pinned published bundle (`63fc92a4…`);
  `agent-runtime verify` requires the pinned patched bundle (`26d9892d…`). The snippet-based state check had let
  another project's edits through (M14); the pins now decide.

## Results

* **Existing install + new checkout** (`scripts/validate/release/second_checkout.py`): v0.1.0 fails (setup exit 1,
  links missing, doctor 39/1/1/1); the candidate creates the three links, the second run changes nothing, doctor 42
  ready, the manifest verifies, no shared model/runtime/agent file modified, Zed settings, the installed app and the
  first checkout's links byte-identical.
* **Agent:** a fresh `agent-runtime acquire` (npm, Q4-only caches) produced an import manifest identical to the
  canonical copy (24,758 files, tree `589164dd…`) and the same patched bundle `26d9892d…`; importing the archived
  pre-M14 copy or the shared global install is refused ("source tree differs"), nothing copied.
* **Licence (DFlash2):** at Q4's pinned revision `cb9d9b2` the repository states no licence (no `license` field, no
  LICENSE file); at `162f0a5` (2026-12-07) it adds an Apache-2.0 LICENSE and `license: apache-2.0`, with
  `model.safetensors` (LFS `50dd263e…`), `config.json` and `.gitattributes` byte-identical. Q4 holds no weights in the
  repository, backups or releases and downloads them only from that repository. Re-pinning the revision is left to a
  later decision (it changes no byte Q4 loads).
* **Publication audit:** tracked files and all 218 commits / 1,058 blobs of history: no credentials, keys, tokens,
  home paths, user names or e-mail addresses in content, no weights, archives, databases, evidence or chats (one
  synthetic private-key string is a redaction test fixture). Commit and tag metadata carry the author's name and
  personal e-mail address. 249 tracked files, 2.1 MB; `.git` 22 MB; largest blobs ever are documentation
  screenshots (≤ 624 KB).
