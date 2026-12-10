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
| [mlx-community/Qwen4-35B-A3B-4bit](https://huggingface.co/mlx-community/Qwen4-35B-A3B-4bit) | `8f55c01` | Apache-2.0 (model card) | MLX 4-bit conversion of the official release; Q4's target |
| [RadixArk/Qwen4-35B-A3B-Dflash2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2) | `cb9d9b2` | none stated at the pinned revision; the repository added an Apache-2.0 `LICENSE` and `license: apache-2.0` at `162f0a5` (2026-12-07), where `model.safetensors`, `config.json` and `.gitattributes` are byte-identical to the pinned revision | DFlash2 draft, required by Splash 1.7.7-m1; downloaded only from its own repository and never redistributed by Q4 |
