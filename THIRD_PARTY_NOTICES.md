# Third-party notices

DwarfStar Q4's own code is MIT licensed (see `LICENSE`). It derives from DwarfStar 1.1.1 (MIT; see docs/PROVENANCE.md)
and builds on the projects below. None of their source is vendored in this repository.

| Component | Use in DwarfStar Q4 | Licence |
|---|---|---|
| [Splash-m1](https://github.com/paperniuk/splash) `1.7.7-m1` @ `cfffd2a` (community M1/M2 port of [Inco's Splash](https://github.com/incoai/splash)) | Intended model runtime, stock. Pinned in `config/runtimes.json`; not installed in M0. | see the project |
| [Oh My Pi](https://www.npmjs.com/org/oh-my-pi) (`omp`, `pi-coding-agent`, `pi-ai`) 18.4.5 | ACP agent. Q4 keeps its own copy in `<assets>/Tools/omp`; `acp/*.ts` imports its sources through the machine-local link `acp/vendor/omp`. `acp/omp-patch.json` describes Q4's snippet edits to that copy. | see the packages |
| [Playwright](https://github.com/microsoft/playwright) | Browser tool for the agent (`agent-tools`), installed by `npm ci`, not vendored. | Apache-2.0 |
| [Puppeteer](https://github.com/puppeteer/puppeteer) | Browser tool for the agent (`agent-tools`), installed by `npm ci`, not vendored. | Apache-2.0 |

## Model weights

No model weights are in this repository. The target model is subject to its publisher's licence:

* `Qwen/Qwen4-35B-A3B`: Apache-2.0. Any quantized GGUF used later (M1) carries its converter's terms as well.
