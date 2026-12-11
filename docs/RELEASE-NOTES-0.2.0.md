# DwarfStar Q4 0.2.0

A feature release: a second, optional model. The default model (Qwen4-35B-A3B, MLX 4-bit), its draft, Splash, the
agent, the default profile, context, telemetry and settings are unchanged from 0.1.3.

## New

* **Qwen4-35B-A3B Abliterated.** SC117's abliteration of Unsloth's official UD-Q4_K_XL GGUF
  (`SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` @ `8e83888`, Apache-2.0): 78 projections in layers 8-33 changed, every
  other tensor identical to the official quant, the official vision projector. It is served by the same Splash with
  the same DFlash2 draft, on port 8131, with the same four reasoning profiles (`qwen4-abliterated-off|low|high|xhigh`),
  128K context, vision and the agent. One model is loaded at a time; picking a profile of the other model switches
  (about 12 s).
* **It does not refuse.** Its refusal direction is removed, including for harmful or destructive requests; with Full
  Auto its tool use runs without a sandbox or approval. Choose it deliberately.
* `bin/dsq4 model acquire --yes` fetches every catalog model (about 37 GB more); `--model qwen4-abliterated` or
  `--model qwen4` for one. Resumable and verified, as before.
* Zed gets four more entries, `Q4 · Qwen4-35B-A3B Abliterated OFF|LOW|HIGH|XHIGH`, with `bin/dsq4 zed --apply`.

## Measured (M1 Max, 64 GiB)

Memory 27.75 GiB planned at 128K (26.3 GiB peak at 32K); prefill 628 tok/s at 8K and 553 at 32K, about 8% below the
MLX model; decode 63-117 tok/s; every M2-M5 direct check, a two-turn agent task, agent and Workstation image turns
passed. Details: [M17-ABLITERATED.md](M17-ABLITERATED.md).

## Upgrade

```bash
git checkout v0.2.0
bin/dsq4 setup                                          # rebuilds the app at 0.2.0
bin/dsq4 model acquire --model qwen4-abliterated --yes  # optional: the second model (~37 GB)
bin/dsq4 zed --apply                                    # optional: its Zed entries
```

Without the download, the second model shows as not installed and nothing else changes.
