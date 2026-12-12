# DwarfStar Q4 0.4.0

The default model no longer overthinks. Its weights are a better conversion of the same Qwen4-35B-A3B; profiles, port,
context, draft, Splash, prompts and the other two models are unchanged.

## Fixed

Through 0.3.0 the default model often reasoned for many thousands of tokens on simple agent steps, sometimes to its
limit. Its conversion stored every part of the model at 4 bits, including a small part that tolerates it badly. The
new one keeps that part at 8 bits.

| M1 Max, 64 GiB | 0.3.0 | 0.4.0 |
|---|---|---|
| Nine LOW agent tasks | 134K tokens, 36 min | 50K tokens, 14.5 min |
| Three-bug task, nine runs at LOW, HIGH and XHIGH | median 190 s | median 82 s |
| Longest turn in the nine LOW tasks | 23K tokens | 8.7K tokens |
| Agent tasks passing every hidden check, LOW | 19 of 19 | 18 of 19 |
| Problems answered correctly, sampled | 205 of 208 | 204 of 208 |

Accuracy is level within these small samples, not proven equal. Raw decoding is up to 10% slower on short problems and
the model uses about 1 GiB more memory. Contexts beyond 128K and images pasted into Zed were validated on the earlier
weights and not re-run. Details: [M19-OVERTHINKING.md](M19-OVERTHINKING.md).

## Upgrade

```bash
git checkout v0.4.0
bin/dsq4 model acquire --model qwen4 --yes   # 35.2 GB; the default model needs it
bin/dsq4 setup                               # rebuilds the app at 0.4.0
```

Run `model acquire` before starting the default model; until then it shows as not installed. The earlier weights stay on
disk (32 GB) and are no longer used; `bin/dsq4 storage` lists them.
