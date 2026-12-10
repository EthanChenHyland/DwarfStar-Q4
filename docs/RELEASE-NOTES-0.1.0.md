# DwarfStar Q4 0.1.0

The first release of DwarfStar Q4: a local coding-agent workstation for **Qwen4-35B-A3B** on an Apple-Silicon Mac
with 64 GiB of memory. Everything runs on the Mac; nothing is sent to a hosted model.

## What is in it

* **Qwen4-35B-A3B**, a 35B-parameter mixture-of-experts model with about 3B active per token, as the pinned MLX 4-bit
  conversion of Qwen's official release, served by stock Splash 1.7.7-m1.
* **DFlash2 speculative decoding** with the Qwen4 draft model; greedy output is repeatable (`verify rows: all`).
* **Four reasoning profiles**: OFF, LOW (the default), HIGH and XHIGH. Each agent request is capped at 32,768 output
  tokens with reasoning closed at 24,576.
* **128K context** (131,072 tokens) with stable prefix caching: follow-up turns reuse what was already read
  (96-98 % in agent work) and usually answer in under a second.
* **Image understanding** for still images (PNG, JPEG, WebP, GIF) in chats, in the agent and in Zed.
* **DwarfStar Q4 Workstation**: chats with the coding agent, folders, approvals (Workspace Auto by default, Ask, Full
  Auto), settings, Live view.
* **Zed** through ACP: one `Q4 · Qwen4-35B-A3B` entry per profile, beside any existing entries.
* **A coding agent** (Q4's own pinned, sandboxed Oh My Pi copy) that reads, edits with `replace`, runs shell commands
  and tests in the workspace; git push is always refused.
* **Reliability protections**: a repetition guard for reasoning loops, the output cap, stable history, and memory
  released automatically after ten idle minutes.
* **Advanced telemetry** in Live → Advanced: throughput, time to first token, prefix reuse, DFlash2 acceptance and
  tokens per cycle, memory, KV, the n-gram (PLE) row store and vision, plus one numbers-only receipt per agent request.
  No prompt, response, tool argument, file name or image is ever recorded.
* **Full isolation from the original DwarfStar**: its own app, roots, ports, environment, Zed entries, agent copy and
  backups; it never reads or writes production DwarfStar's data and never runs a model beside it.
* **Backup and restore** of chats, agent sessions, folders, approvals and settings; **doctor**, **release-check** and a
  verifiable **release manifest**.

## Install

See the [README](../README.md#install). Model, draft, runtime and agent are acquired with explicit, verified
commands; about 33 GB of disk for the model and 1 GB for the agent and runtime.

## Known limitations

* One validated machine class: Apple Silicon, macOS 26.4+, 64 GiB (measured on an M1 Max).
* 128K is the served context. Splash and Qwen4 work far beyond it, but a cold prefill of a larger context takes many
  minutes, so it is not offered.
* The agent's shell may reach the network (deliberate). Full Auto approves the agent's requests without asking.
* The agent keeps its session state in each workspace (`.omp-dsq4-*`, `.dsq4-*`).
* Telemetry has no router, expert, shared-expert or per-stage timing data (stock Splash does not expose it).
* The DFlash2 draft's license is not stated by its repository: it is used locally and never redistributed.
* The full list: [known-limitations.json](known-limitations.json).

## Provenance

Derived once from DwarfStar v1.1.1 (`7645db7d36692ff119c4e077fab3e3f8944735ba`); see [PROVENANCE.md](PROVENANCE.md).
