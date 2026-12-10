# DwarfStar Q4 0.1.1

A patch release for setup. Nothing about the model, runtime, draft, reasoning profiles, context, telemetry, network
policy or edit mode changes; 0.1.0's model and runtime pins are unchanged.

## Fixed

* **Setup in a second checkout.** On a Mac that already had DwarfStar Q4 installed, `bin/dsq4 setup` in a new clone
  saw the shared installation as prepared and skipped creating the clone's own git-ignored links
  (`acp/vendor/omp`, `agent-tools/state`, `agent-tools/cache`). Doctor then reported "Agent sources link" as
  blocking and the agent's browser as missing, and the remedy was `bin/dsq4 generate`. Setup now verifies these
  links in the checkout it runs from on every run: a missing link is created, a link pointing elsewhere or at nothing
  is repaired, a real file or folder in a link's place is refused and left alone, a correct link is not touched.
* **Zed entries from another checkout.** Doctor in a second checkout now reports Zed's `Q4 · ` entries as ready and
  names the checkout they run, instead of "not applied".
* **Agent runtime integrity.** Q4 now accepts its Oh My Pi copy only as the pinned tree and pinned published bundle:
  importing a tree with anyone else's edits, or patching an unpinned bundle, is refused with the reason.

## Documentation

* `THIRD_PARTY_NOTICES.md`: each component's source, licence and what this repository holds (pins only, no weights).
* The DFlash2 draft (`RadixArk/Qwen4-35B-A3B-Dflash2`): Q4's pinned revision `cb9d9b2` states no licence; the
  repository added an Apache-2.0 licence at `162f0a5` with byte-identical weights. Q4 still downloads only from that
  repository and never redistributes it.
* README: installing from a clone, second checkouts, licences.

## Upgrade

From a 0.1.0 checkout: `git checkout v0.1.1`, then `bin/dsq4 setup` (it rebuilds the app at 0.1.1; no download).
