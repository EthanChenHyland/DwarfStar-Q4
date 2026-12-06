# Model and runtime acquisition (implemented in M2: `src/dsq4/acquire.py`)

Large downloads in DwarfStar Q4 are always explicit commands, never part of `dsq4 setup`. They write only under Q4's
roots, never use a shared cache, and never run a global installer.

## Commands

```bash
bin/dsq4 runtime acquire [--dry-run]               # the pinned Splash 1.7.7-m1 tarball → <assets>/Runtimes/splash-m1-1.7.7-m1
bin/dsq4 model acquire --format mlx|gguf [--dry-run] [--yes]   # target (+ vision) and its draft → <assets>/Models/
bin/dsq4 model verify                               # re-hash every installed file against the catalog
```

* Every command shows its plan first: each file, its size and SHA-256, the total, the destination, current free space and
  the disk gate's verdict. It downloads only with `--yes` (a dry run is the default without it).
* The format is never inferred. `--format` must be given, and must match the catalog's selected format once M2 fixes it.

## Source of truth

The catalog pins everything acquisition fetches (`config/models/qwen4.json` `acquisition`, `config/runtimes.json`):

* the repository and the **full commit SHA**;
* each file's path, size in bytes and LFS SHA-256 (recorded in M1 from the Hub API);
* the draft repository and revision, and its license state (`not stated by the repository`);
* the runtime tarball URL and SHA-256.

URLs are always `https://huggingface.co/<repo>/resolve/<commit>/<file>` and the release asset URL, never a branch name.

## Download behavior

* The destination is `<assets>/Models/<model>/<format>/<repo-slug>@<commit>/<file>` and
  `<assets>/Models/<model>/draft/<repo-slug>@<commit>/<file>`. Every path is passed through `require_isolated`.
* Each file is written to `<file>.partial`, with `<file>.partial.json` beside it (URL, expected size and SHA-256,
  started, bytes so far).
* Resume uses HTTP `Range` from the partial's length. After a server error or a size mismatch the partial is kept for
  inspection, not deleted.
* When the size is complete, the file is streamed through SHA-256. Only a match renames it into place (atomic `rename`).
  A mismatch is moved aside as `<file>.rejected` and reported.
* A per-model lock prevents two acquisitions. A completed file is never downloaded again; its hash is checked instead.
* There is no `huggingface_hub` cache, no `~/.cache`, and no credentials. Plain HTTPS runs in a child whose `HOME` is
  Q4's.
* Afterwards a manifest is written to `<assets>/Manifests/models/<model>.json`: repository, commit, files, sizes,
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
