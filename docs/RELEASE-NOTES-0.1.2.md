# DwarfStar Q4 0.1.2

A licensing and reproducibility patch release. The model, its draft's bytes, Splash, the agent, the reasoning
profiles, context, telemetry, the Workstation and Zed behave exactly as in 0.1.1.

## Changed

* **DFlash2 draft licence.** The draft `RadixArk/Qwen4-35B-A3B-Dflash2` is now pinned at revision `162f0a5`, where
  its repository publishes it under Apache-2.0 (a `LICENSE` file and the model card's `license: apache-2.0`). The
  weights and configuration are byte-identical to the previous pin `cb9d9b2`, which stated no licence; only the
  licence file and two lines of model-card metadata differ upstream.
* **Upgrading downloads 15 KB, not 790 MB.** `bin/dsq4 model acquire --yes` reuses files already installed under the
  previous pin when their pinned identity is unchanged (an APFS clone, re-hashed against the new pin before use) and
  downloads only the new licence file and model card.
* **Removing the previous pin.** `bin/dsq4 storage --remove-superseded` lists it; `--apply` removes it once the new pin
  is complete and re-verifies.

## Upgrade

```bash
git checkout v0.1.2
bin/dsq4 model acquire --yes            # moves the draft to the licensed revision (about 15 KB)
bin/dsq4 setup                          # the per-model configuration and the app at 0.1.2; doctor
bin/dsq4 storage --remove-superseded --apply   # optional: removes the previous revision's directory
```

Q4 still holds no model weights in its repository, backups or releases; they are downloaded from their publishers'
repositories on the user's Mac.
