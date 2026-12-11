# DwarfStar Q4 0.2.1

A stabilization patch, not a feature release. Models, runtime, agent, profiles, the default profile (`qwen4-low`),
approval modes and settings are unchanged from 0.2.0.

## Fixed

* **Switching models is transactional.** In 0.2.0 a switch stopped the running model before checking the other one,
  so a stale generated configuration (or any other start check) left no model running. A switch now checks the
  destination first: configuration (a stale one is rewritten from the catalog), verified files, pinned runtime
  hashes, ports, other runtimes and memory. Only if that passes is the running model stopped.
* **A failed start is rolled back once.** If the destination then fails to start or to become healthy, it is stopped
  and the previous model is started once; the error says whether that worked. The selected and active profiles
  change only when the destination is ready.
* The Workstation and `bin/dsq4 switch` run the same switch. The Workstation's progress bar shows the new
  "Check destination" stage, and a refused switch reports that the current model is still running.

## Validated

* Qwen4-35B-A3B Abliterated: an image pasted into its LOW Zed entry was read correctly, with a follow-up in the same
  thread. Its capability statuses are its own; context is validated through 32K, not beyond.

This changes nothing about what the abliterated model will do: it still does not refuse, and the tool-approval mode
(Workspace Auto, Ask or Full Auto, in Settings) is what limits its actions.

## Upgrade

```bash
git checkout v0.2.1
bin/dsq4 setup    # rebuilds the app at 0.2.1
```
