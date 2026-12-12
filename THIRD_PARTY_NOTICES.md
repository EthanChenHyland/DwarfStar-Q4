# Third-party notices

DwarfStar Q4's own code is MIT licensed (see `LICENSE`). It derives from DwarfStar 1.1.1 (MIT; see
[docs/PROVENANCE.md](docs/PROVENANCE.md)). None of the components below is vendored in this repository: each is
fetched by an explicit, hash-verified command from its original source into Q4's own folders on the user's Mac. This
repository holds only their pins (names, revisions, sizes, hashes) in `config/`, `acp/omp-lock/` and
`release/manifest.json`. Licences below are as published by each project (checked 2026-12-10); the projects' own
licence texts govern.

## Software

| Component | Use in DwarfStar Q4 | Licence | In this repository |
|---|---|---|---|
| [Splash-m1](https://github.com/paperniuk/splash) `1.7.7-m1` @ `cfffd2a`, a community M1/M2 port of [Inco's Splash](https://github.com/incoai/splash) | Model runtime, stock packaged release, fetched by `bin/dsq4 runtime acquire` | Apache-2.0 (both repositories); the release tarball carries its own `LICENSE` and `THIRD_PARTY_NOTICES` | pins only |
| [Oh My Pi](https://www.npmjs.com/package/@oh-my-pi/pi-coding-agent) `@oh-my-pi/pi-coding-agent` 18.4.5 and the packages its lockfile names | ACP coding agent, installed from npm by `bin/dsq4 agent-runtime acquire`; Q4 applies one documented approval-scoping edit to its own copy (`acp/omp-patch.json`) | MIT (`pi-coding-agent`); each dependency under its own licence, as named in `acp/omp-lock/bun.lock` | lockfile and pins only |
| [Playwright](https://github.com/microsoft/playwright) 1.64.1 | Optional browser tool for the agent (`agent-tools`), installed by `npm ci` | Apache-2.0 | `package.json` and lockfile only |
| [Puppeteer](https://github.com/puppeteer/puppeteer) 25.14.0 | Optional browser tool for the agent (`agent-tools`), installed by `npm ci` | Apache-2.0 | `package.json` and lockfile only |
| KimiCU (optional, `/Applications/KimiCU.app`) | Local computer-use tools for the agent, if the user installed it | the vendor's terms | nothing |

## Model weights

No model weights are in this repository, in a Q4 backup or in a release. `bin/dsq4 model acquire` downloads them from
the publishers' own Hugging Face repositories at pinned revisions and verifies every file.

| Model | Pinned revision | Licence | Notes |
|---|---|---|---|
| [Qwen/Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) | `849378c` (upstream reference) | Apache-2.0 | the official release |
| [mlx-community/Qwen4-35B-A3B-oQ4e-mtp](https://huggingface.co/mlx-community/Qwen4-35B-A3B-oQ4e-mtp) | `b2ba2a33a33b9885ec2795ad418bcf54735499d1` | Apache-2.0 (model card) | mixed 4/8-bit MLX conversion of the official release; Q4's target since 0.4.0 |
| [mlx-community/Qwen4-35B-A3B-4bit](https://huggingface.co/mlx-community/Qwen4-35B-A3B-4bit) | `8f55c0174eea7d6ee46ccaefdc1b59b219800209` | Apache-2.0 (model card) | tokenizer, chat template and image processor files of the target; its weights were the target through 0.3.0 |
| [SC117/Qwen4-35B-A3B-abliterated-UD-GGUF](https://huggingface.co/SC117/Qwen4-35B-A3B-abliterated-UD-GGUF) | `8e83888d9935112e126c806a859fa32c17a6cba7` (the `UD-Q4_K_XL` shards and `mmproj-BF16.gguf`) | Apache-2.0 (model card) | the abliterated model (M17): SC117's abliteration of [unsloth/Qwen4-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) (Apache-2.0), itself a quantization of Qwen's release; downloaded only from SC117's repository, never redistributed |
| [ukisai/Swift-Qwen4-35B-A3B-GGUF](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-GGUF) | `660ec6cb76afef682697c24d03c331ee2d9c0d05` (the `Q4_K_XL` shards and `mmproj-BF16.gguf`) | Apache-2.0 (model card) | Swift (M18): UkisAI's quantization of its fine-tune [ukisai/Swift-Qwen4-35B-A3B](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B) (Apache-2.0) of Qwen's release; downloaded only from UkisAI's repository, never redistributed |
| [RadixArk/Qwen4-35B-A3B-Dflash2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2) | `162f0a55c9d0649a91eaf7d4514df15f6c5c95c8` | Apache-2.0 (`LICENSE` file and model card at the pinned revision) | DFlash2 draft, required by Splash 1.7.7-m1. `bin/dsq4 model acquire` downloads it from this repository at the pinned revision; Q4 never redistributes it |
