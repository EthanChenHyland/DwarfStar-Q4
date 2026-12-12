# DwarfStar Q4 0.3.0

A feature release with one important fix. The default model (Qwen4-35B-A3B, MLX 4-bit), the default profile
(`qwen4-low`), Splash, the draft, context and settings are unchanged from 0.2.1.

## Fixed: upgrade if you use the abliterated model's agent

In 0.2.0 and 0.2.1, agent sessions on Qwen4-35B-A3B Abliterated (Workstation chats and Zed) ran outside Q4's guarded
transport: no repetition guard, no bounded recovery and no inference receipts. Tool approval, the sandbox and the
`git push` refusal are separate and were not affected, and neither was the default model. Every profile's agent now
binds its own model.

## New: Swift Qwen4-35B-A3B

* UkisAI's fine-tune of Qwen4-35B-A3B, trained to overthink less (`ukisai/Swift-Qwen4-35B-A3B-GGUF` @ `660ec6c`,
  Q4_K_XL, Apache-2.0), with the same DFlash2 draft, on port 8132: four reasoning profiles, 128K context, vision and
  the agent. One model is loaded at a time; switching takes about 12 s.
* It is optional. `bin/dsq4 model acquire --model qwen4-swift --yes` downloads 25.6 GB if the abliterated model is
  installed (its n-gram shard is the same file and is cloned), 37.1 GB otherwise.

## Measured (M1 Max, 64 GiB)

| | Default (MLX 4-bit) | Abliterated (GGUF) | Swift (GGUF) |
|---|---|---|---|
| Ten graded problems at LOW, HIGH, XHIGH | 30 of 30 | 29 of 30 | 30 of 30 |
| Output tokens on them | 26,181 | 25,191 | 21,239 |
| Three-bug agent task, nine runs | 9 fixed, median 190 s | 9 fixed, median 92 s | 9 fixed, median 81 s |

Swift used 16% fewer output tokens than the abliterated GGUF on the problems. On the agent task both GGUF models
finished much sooner than the default model, so most of that gap is not Swift's training. These are small samples;
UkisAI's own benchmark figures were not re-measured. Not validated on Swift: contexts beyond 32K, and images pasted
into Zed. Details: [M18-SWIFT.md](M18-SWIFT.md).

## Upgrade

```bash
git checkout v0.3.0
bin/dsq4 setup                                    # rebuilds the app at 0.3.0
bin/dsq4 model acquire --model qwen4-swift --yes  # optional: the third model
bin/dsq4 zed --apply                              # optional: its Zed entries
```

Without the download, the third model shows as not installed and nothing else changes.
