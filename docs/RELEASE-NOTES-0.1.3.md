# DwarfStar Q4 0.1.3

A patch release. The model, its draft, Splash, the agent, the reasoning profiles, context, telemetry and settings are
unchanged from 0.1.2.

## Fixed

* **Models page.** The Workstation's Models page stayed empty: its storage panel drew a fixed list of model files
  from production DwarfStar's older format and failed on DwarfStar Q4's catalog. It now lists the catalog's own
  assets (the model folder, which holds the language model, PLE table and vision tower, and the DFlash2 draft), and a
  headless test renders the page from the service's real catalog.

## Documentation

* **What each tool-approval mode allows.** Workspace Auto (the default) sandboxes the agent to the chat's workspace;
  Ask needs approval for every tool call; Full Auto runs without a sandbox or prompts, as your macOS user, across the
  disk and the network, and with KimiCU the screen. 0.1.2's known limitations said Full Auto still refused writes to
  production DwarfStar; it does not. In every mode `git push` and git-configuration tampering are refused.

## Upgrade

```bash
git checkout v0.1.3
bin/dsq4 setup        # rebuilds the app at 0.1.3; nothing is downloaded
```
