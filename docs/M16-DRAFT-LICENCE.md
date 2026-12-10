# M16: 0.1.2 DFlash2 licence re-pin and final publication gate

The DFlash2 draft is re-pinned from `cb9d9b2`, which stated no licence, to the upstream revision that publishes it under
Apache-2.0, after proving that every byte Splash loads is unchanged. Nothing else about the product changes.
`v0.1.0` and `v0.1.1` are untouched. Evidence (not in Git): `~/AI/DwarfStar-Q4/Manifests/evidence/m16/`.

## Upstream, from the primary source

`RadixArk/Qwen4-35B-A3B-Dflash2` has three commits: `cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7` (2026-12-03, config,
weights, model card), `e2d573467f835d61d460885e34eb2b0fdd52f187` (2026-12-07, "Add Apache-2.0 license") and
`162f0a55c9d0649a91eaf7d4514df15f6c5c95c8` (2026-12-07, "Set base_model_relation: adapter in model card metadata").

At `162f0a5`: a `LICENSE` file whose terms (sections 1-9) are word-for-word the Apache License 2.0 (compared with the
Apache-2.0 text shipped in Splash's release), with the appendix notice "Copyright 2026 RadixArk"; the Hub metadata
`cardData.license: apache-2.0` and tag `license:apache-2.0`; the model card adds no restriction.

| File | Old SHA-256 | New SHA-256 | Bytes | Identical |
|---|---|---|---|---|
| `model.safetensors` | `50dd263ecee4e8e8…` | `50dd263ecee4e8e8…` | 790,326,352 | yes |
| `config.json` | `62812584d0cb5a18…` | `62812584d0cb5a18…` | 2,072 | yes |
| `.gitattributes` | `11ad7efa24975ee4…` | `11ad7efa24975ee4…` | 1,519 | yes |
| `README.md` (model card) | `dce531bc72d258a3…` | `326c15966794cc99…` | 3,901 → 3,950 | no: adds `license: apache-2.0` and `base_model_relation: adapter` |
| `LICENSE` | absent | `233865af62bb52d7…` | 11,539 | added |

Splash loads `config.json` and `model.safetensors`; both are identical. The draft needs no tokenizer of its own (the
target provides it).

## Change

* Catalog: the draft's `revision`, `path`, `license` and file list (adds `LICENSE`, the new `README.md` blob); total
  790,345,432 bytes. Every unchanged file keeps its pinned hash. Model name, served model ID and runtime settings are
  unchanged.
* Acquisition reuses a file from an earlier completed revision of the same repository when its pinned size and hash
  are unchanged: APFS clone, re-hash against the new pin, then rename; a clone that does not verify is downloaded
  instead. `model acquire` then refreshes the verified-files record the model start checks.
* `dsq4 storage --remove-superseded [--apply]`: an earlier revision's directory is removed only when the new pin is
  complete and every one of its files re-verifies; nothing referenced is ever removed.

## Results

* **Migration of this Mac** (`bin/dsq4 model acquire --yes`): 3 files cloned and re-verified, 2 downloaded
  (15,489 bytes) in 1 s; marker revision `162f0a5` with `reused_from`; `model verify --full` ok;
  `storage --remove-superseded --apply` removed the `cb9d9b2` directory after re-verifying the new one; storage: target,
  draft, runtime referenced, nothing unreferenced or unexpected.
* **Live:** the running Splash engine has `…Dflash2@162f0a5…/model.safetensors` open; its memory plan is identical to
  M13's (draft weights 406,208,512 bytes); LOW answers "Paris"; a code prompt produced a working `is_palindrome`
  (73 of 91 drafted tokens accepted); an agent turn fixed `triple()` with a minimal edit; overall acceptance 0.43, in
  line with M13. No speed measurement.
* **Fresh install:** every URL is `…/resolve/162f0a55…/<file>`; without a donor every file is downloaded from the
  licensed revision; with a tampered donor the clone is refused and the file downloaded (tests).
