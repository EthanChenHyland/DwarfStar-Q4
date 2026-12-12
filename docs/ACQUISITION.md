# Model and runtime acquisition (implemented in M2: `src/dsq4/acquire.py`)

Large downloads in DwarfStar Q4 are always explicit commands, never part of `dsq4 setup`. They write only under Q4's
roots, never use a shared cache, and never run a global installer.

## Commands

```bash
bin/dsq4 runtime acquire [--yes]   # the pinned Splash 1.7.7-m1 tarball → <assets>/Runtimes/splash-m1-1.7.7-m1
bin/dsq4 model acquire [--yes]     # the catalog's target and draft directories → <assets>/Models/Qwen4-35B-A3B/
bin/dsq4 model verify [--full]     # every installed file against the catalog (--full re-hashes all of them)
```

* Without `--yes` each command prints its plan and changes nothing: each file, its size and hash, the total, the
  destination, current free space and the disk gate's verdict.
* The format is the catalog's (`config/models/qwen4.json`: MLX, chosen in M1; mixed 4/8-bit since M19). Changing the format means changing
  the pinned catalog entry, never a flag.

## Source of truth

The catalog pins everything acquisition fetches (`config/models/qwen4.json` `acquisition`, `config/runtimes.json`):

* the repository and the **full commit SHA**;
* each file's path, size in bytes and LFS SHA-256 (recorded in M1 from the Hub API);
* for a file taken from another repository (M19: the target's tokenizer files), that repository and its full commit;
* the draft repository and revision, and its license state (`not stated by the repository`);
* the runtime tarball URL and SHA-256.

URLs are always `https://huggingface.co/<repo>/resolve/<commit>/<file>` and the release asset URL, never a branch name.

## Download behavior

* The destination is `<assets>/Models/Qwen4-35B-A3B/<owner>--<repo>@<full commit>/<file>`, for the target and the
  draft alike. Every path is passed through `require_isolated`.
* When the pin moves to another revision of the same repository (0.1.2: the draft's licensed revision), a file whose
  pinned size and hash are unchanged is taken from the earlier revision's completed directory: an APFS clone to
  `<file>.reuse`, re-hashed against the new pin, then renamed into place; a clone that does not verify is removed and
  the file is downloaded. The completion marker records `reused_from`. `dsq4 storage --remove-superseded [--apply]`
  then removes the earlier directory once the new one is complete and re-verifies.
* Each file is written to `<file>.partial`, with `<file>.partial.json` beside it (URL, expected size and SHA-256,
  started, bytes so far).
* Resume uses HTTP `Range` from the partial's length. After a server error or a size mismatch the partial is kept for
  inspection, not deleted.
* When the size is complete, the file is streamed through SHA-256. Only a match renames it into place (atomic `rename`).
  A mismatch is moved aside as `<file>.rejected` and reported.
* A per-model lock prevents two acquisitions. A completed file is never downloaded again; its hash is checked instead.
* There is no `huggingface_hub` cache, no `~/.cache`, and no credentials. Plain HTTPS runs in a child whose `HOME` is
  Q4's.
* A completion marker `DSQ4-COMPLETE.json` is written last in each directory, and a manifest to
  `<assets>/Manifests/models/<model>-<role>.json`: repository, commit, files, sizes,
  SHA-256, fetched-at times, and the provenance class from M1.

## Disk gate

Acquisition refuses to start unless free space is at least the remaining bytes, plus a 10% margin, plus the configured
SSD-cache ceiling. M1's figures: about 76 GiB conservative for MLX and about 98 GiB for GGUF. Nothing is ever deleted to
make room.

## Runtime acquisition

1. Download the release tarball into `<assets>/Sources/splash-m1/releases/` and verify SHA-256 `81d82add…04f2`.
2. Unpack it into `<assets>/Runtimes/splash-m1-1.7.7-m1.partial/`. Compare the engine and metallib with the published
   hashes (`2828572a…`, `ace0a764…`). Record the engine, shader and adapter (`install/gguf.py`) hashes in
   `config/runtimes.json`. Then rename the directory into place.
3. Never run `install-m1.sh`, never link `splash-m1` onto `$PATH`, and never touch a production DwarfStar runtime.

## Draft license handling

The RadixArk draft's license is not stated by its repository. Acquisition fetches it only from the original repository
at the pinned commit, for local use. It is never copied into a backup, a package or another location. Backups already
exclude model weights.
