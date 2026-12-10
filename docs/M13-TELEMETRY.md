# M13: Qwen4-native telemetry

Low-overhead visibility into what Qwen4 and Splash are doing during inference, without changing the model, the runtime
or the agent's behaviour. **Layer A (runtime and performance) ships, from stock Splash 1.7.7-m1 alone: no engine patch.
Layer B (routing, shared expert, per-stage timing) is deferred: it needs a private engine build. Layer C is out of scope.**

Evidence (not in Git): `~/AI/DwarfStar-Q4/Manifests/evidence/m13/`.

## 1. Qwen4 architecture, verified

Authorities, in order: the pinned MLX checkpoint (`mlx-community/Qwen4-35B-A3B-4bit@8f55c017`, its `config.json` and
the tensor shapes in its safetensors headers), the upstream `Qwen/Qwen4-35B-A3B` `config.json` and model card at
`main` = `c93e56b8` (read 2026-12-08; the catalog cites `849378c8`; the card's 2026-12-07 note says only the MTP module
changed), and Splash 1.7.7-m1's `kQwen4_35BLayout` (`runtime/model/Qwen4Exp.hpp`). The MLX `text_config` and
`vision_config` are **identical** to upstream; the MLX package adds only `quantization` (4-bit affine, group 64) and a
top-level `eos_token_id`, and carries **no MTP weights**.

| Fact | Value | Where verified |
|---|---|---|
| Decoder layers | **40** | `num_hidden_layers`; 40 `mlp.gate` tensors |
| Layout | **10 × (3 Gated DeltaNet + 1 Qwen Sparse Attention)**: GDN at layers 0-2, 4-6, …; sparse attention at 3, 7, …, 39 (`full_attention_interval` 4) | `layer_types`; 30 `linear_attn` and 10 `self_attn.indexer` tensors; card |
| Gated DeltaNet | 16 QK heads, 32 V heads, head dim 128, conv kernel 4 | config; card |
| Sparse attention | 16 Q / 2 KV heads × 256, RoPE dim 64 (partial 0.25); indexer MQA 4 query heads, 1 key head, dim 128, budget 2,048 tokens (512 blocks of 4) | config `indexer_*`; card |
| Routed experts per MoE layer | **256** (every layer is MoE) | `num_experts`; `switch_mlp.gate_proj` [256, 512, 2048/8] |
| Experts selected per token | **top-8** | `num_experts_per_tok`; card "8 Routed + 1 Shared" |
| Router | BF16 `mlp.gate` [256, 2048]; sigmoid scores with a selection bias (Splash `moe_route_select_f32_sigmoid_biased`) | tensor dtype; kernel name |
| Shared expert | **1 per layer, always on**, intermediate 512, scaled by a per-token sigmoid scalar gate (`shared_expert_gate` [1, 2048]) | tensors; `MoE.cpp` `sharedScalarGate` |
| Hyper-connections | **4 streams**, bottleneck rank 256: a mix before each attention and each MLP, and a final mixer | `hc_count`, `hc_lowrank`; `attn_/mlp_hyper_connection`, `hyper_connection_mixer`; card "Gated Residual: 4 branches" |
| PLE / n-gram embedding | one layer, **0-based index 1** (config `ple_layer_ids [2]`, card "at layer 2", Splash `pleLayer = 1`, MLX `model.layers.1.ple`), feeding a GDN layer; **16 tables** (8 heads × 2- and 3-grams) of ~10M rows × 128 values = 2,048 = `ple_embed_dim`; 16 rows looked up per position; 11.5 GB at 4-bit | tensors `ngram_embedding.0…15` [≈10,000,019, 128]; `heads_per_ngram` 8, `ngram_size` 3; Splash docs |
| Vision tower | 27-block ViT, hidden 1,152, patch 16, spatial merge 2 (so 32 px per token), merger to 2,048; BF16, 0.84 GiB, resident; no deepstack | `vision_config`; tensors |
| MTP | 1 layer in upstream; **absent from the MLX package**; not used by Q4 | 0 `mtp` tensors |
| DFlash2 draft | `RadixArk--Qwen4-35B-A3B-Dflash2@cb9d9b21`: 5 sliding-window layers (window 2,048), hidden 2,048, block size **8**, reads target layers 19, 23, 27, 31, 35; selector top-16; no own embeddings | draft `config.json` |

Telemetry consequences: a routing aggregate would be 40 × 256 cells with 8 selections per token per layer, every layer
being MoE; the shared expert runs for every token, so a count of its invocations carries no information; the PLE
subsystem is one table store looked up 16 times per position, which Splash already instruments; a decode verify cycle
covers up to 8 drafted rows (`verify_rows all`).

## 2. Production ds3 telemetry, read as a reference

Read only (`~/Developer/DwarfStar/docs/DS3-GPU-TELEMETRY.md`, `ADVANCED-TELEMETRY.md`, `GUI-TELEMETRY-AUDIT.md`);
nothing in production was run or changed. ds3 was a private Splash 1.6.1 fork (patches 0001-0007) for Qwen3.8:

* **Routing:** the MoE grouping kernel, which already counts each step's routes per expert in threadgroup memory,
  bound one extra Shared buffer and wrote a `[phase][layer][expert]` uint32 histogram (48 × 512 for Qwen3.8), plus a
  64-slot ring of row 0's selections every Nth decode step (default 1 in 8). No extra dispatch, no fence; the host
  `memcpy`'d the page on a `/telemetry` poll and sent differences. Counted every verified row, rejected drafts included.
* **Sampling:** measured 1/4, 1/8, 1/16 and exact on an M1 Max; all within ±1 % run-to-run noise; 1/8 chosen.
* **PLE:** the row store's existing counters as `ple_aggregate` deltas (≥ 450 ms apart).
* **DFlash:** ds2's per-verify-cycle `decode_cycle` ring (width, output, drafted, accepted, cycle ms).
* **Memory/KV/prefix cache:** from `/status` (`via_status`).
* **UI:** the Advanced view polled `/telemetry` at 5 Hz only while open; overview strips, layer focus, heatmap, DFlash
  bars; labelled aggregate vs sampled; capabilities from the catalog, never from a runtime name.
* **Overhead:** within noise (≤ +0.5 % decode in the polled session).

Kept for Q4: the 5 Hz watched-only poll, capabilities-driven panels, "never estimate, label scope", differences of
monotonic counters, no recording of inference telemetry. Not kept: anything Qwen3.8-specific (48 × 512, Scope/Swift
shapes) and the private engine itself.

## 3. Q4 telemetry before M13

* **UDP 8139** (`identity.TELEMETRY_PORT`; production uses 8039): bound by the hub inside the Workstation service
  (`dsq4 serve`, HTTP 8138). Producers: the runtime controller (`runtime` phases) and the agent (`acp/events.ts`:
  `tool` start/end with name, category, duration; `agent` session end). JSON datagrams `{v: 1, t, src, kind, model, …}`,
  ≤ 8 KiB, fire-and-forget, one per event (not periodic). So: lifecycle and agent/tool telemetry only, no inference.
* **Hub:** keeps a live snapshot, fans out to the Workstation's one SSE stream, and records runtime/agent/tool events
  per model session (≤ 20,000 events, newest 30 files).
* **Inference:** `runtime_control.status()` read `/status` once per state refresh (`server_metrics.splash_live`:
  lifetime rates, TTFT percentiles, prefix cache, memory); agents wrote per-request receipt files (OMP's usage, a
  client-derived decode rate). The Advanced view (`visualizer.js`, inherited from production) polls `/api/telemetry`,
  which proxies `GET /telemetry` (ds2/ds3 only): **stock 1.7.7-m1 answers 404**, and the catalog's capabilities
  (`dflash none, routing unavailable, ple none`) make the view draw "not reported" regions.
* **Why deferred:** the router, expert, PLE and DFlash-cycle detail came from DwarfStar's engine patches, which do not
  exist for 1.7.7; Phase 0 deferred any re-port. The doctor row read "unavailable by design: request metrics only".
* **Dormant pieces from production:** the visualizer's router, PLE and DFlash-cycle code and the `/api/telemetry`
  proxy, unused while the capabilities say so. M13 leaves them as they are.

## 4. Layers

| Layer | Content | M13 |
|---|---|---|
| A runtime/performance | TTFT, prefill/decode rates, tokens, context, prefix reuse, DFlash proposed/accepted/cycles/tokens per cycle, verify rows, model state, memory (Metal, process, KV, weights), PLE row store, vision activity, thermal/pressure, request outcome | **shipped, no Splash patch** |
| B architecture | layer × expert routing counts and derived utilisation/entropy/concentration, shared-expert gate, PLE per stage, GDN vs sparse-attention vs MoE timing | **deferred** (§7) |
| C deep/debug | per-token routes, router logits, hidden states, full expert vectors, token logs | **rejected** (not a product goal) |

## 5. Privacy

Telemetry carries numbers and fixed enums only. Never sent, stored or shown: prompt, response or reasoning text, tool
arguments, file names or paths, image data, embeddings, hidden states, router logits. Enforced in code, not by
convention: `inference.snapshot` builds every field from an allow-list of `/status` paths and validates enums;
`inference.receipt` (hub side) and `acp/inference-receipt.ts` (agent side) admit allow-listed numbers and enums only;
the hub refuses UDP datagrams that claim to be sampler snapshots. Tests feed content-bearing fields and a marker string
through every path and assert it never comes out.

## 6. Splash 1.7.7-m1 metric sources

Classes: **A** already in `/status` or the response; **B** internal, not exposed; **C** host/server code, trivial to
expose; **D** only inside Metal/engine kernels; **E** expensive or impractical.

| Metric | Source (stock 1.7.7-m1) | Class | Cost to collect | Patch? | Sampling? | Usefulness |
|---|---|---|---|---|---|---|
| TTFT per request | response `metrics.request_latency.ttft_ms` (+ `ttft_parts_ms` in status) | A | 0 (already sent to the client) | no | no | high |
| TTFT p50/p95 | `/status metrics.ttft_ms` | A | one `/status` read | no | no | medium |
| Prefill tokens, wall, tok/s | `metrics.prefill_input_tokens`, `prefill_wall_ms`, response `timings.prompt_per_second` | A | read | no | no | high |
| Decode tokens, wall, tok/s | `metrics.decode_output_tokens`, `decode_wall_ms`, response `timings.predicted_per_second` | A | read | no | no | high |
| Generated / reasoning tokens | response `usage` | A | 0 | no | no | high |
| Context, prompt processed (live) | `active_requests[].prompt_tokens`, `prompt_processed`, `generated_tokens`, `phase` | A | read | no | no | high |
| Cached / reused tokens, reuse % | response `prompt_tokens_details.cached_tokens`, `prefix_tokens`, `reuse_end`; `/status cache.prompt_tokens`, `reused_tokens`, `token_hit_rate`, `reuse_ends` | A | 0 / read | no | no | **high** (M10) |
| DFlash proposed / accepted | response `timings.draft_n`, `draft_n_accepted`; `/status metrics.drafted_tokens`, `accepted_draft_tokens` | A | 0 / read | no | no | high |
| Verify cycles, tokens per cycle | response `metrics.speculation.cycles` (per request; `1 + accepted / cycles`) | A | 0 | no | no | high |
| Latest verify step | `metrics.current_decode_batch` (width, output, drafted, accepted, wall) | A | read | no | no (one step per read) | medium |
| Per-cycle history (every cycle) | engine decode loop | B | ring + endpoint | yes (ds2-style) | — | low beyond the above |
| Verify rows mode | `verify_rows` | A | read | no | no | low (static) |
| Model state | `ready`, `weights.released`, `transport.*`, controller events | A | read | no | no | high |
| Active request count | `active_requests`, `scheduler.*` | A | read | no | no | medium |
| Device memory | `memory_actual.current_bytes`, `peak_bytes` | A | read | no | no | high |
| Process footprint | `memory_governor.host_telemetry.phys_footprint_bytes` (Splash samples macOS itself) | A | read | no | no | high |
| Weights (static) | `memory_plan.model.memory.target/draft/vision_weights_bytes` | A | read | no | no | medium |
| KV / states | `kv.pages_active`, `active_bytes`, `memory_governor.accounts` (`kv`, `states`, `vision_arena`, …) | A | read | no | no | medium |
| PLE lookups, hits, SSD reads, bytes, latency, cache occupancy | `streamed_table.{prefill,decode}.{requested,unique,hit,read}_rows`, `cached_rows`, `cache_capacity_rows`, `read_bytes`, `read_ms`, `evictions` | A | read | no | no | medium |
| Vision: images per request | request body (client side: count of image parts) | C (Q4 side) | regex on the body | no | no | medium |
| Vision: encodes, arena | `/status images.encodes`, `embedding_reuses`, `memory_governor.accounts.vision_arena` | A | read | no | no | medium |
| Visual tokens per image | not reported; fixed by the processor, `(H/32)·(W/32)+2` | — | — | — | — | not shown (would be an estimate) |
| Image encoder time | inside `model_timing.prefill` (a chunk's image encodes are part of its GPU time) | B | split needs engine change | yes | — | low |
| Thermal / memory pressure | `thermal_state`, `memory_pressure` | A | read | no | no | medium |
| Routed-expert selections (layer × expert counts) | `scratch.selectedExperts`, GPU-private, rewritten by every MoE layer; counted per expert in the grouping kernel's threadgroup memory | **D** | extra buffer binding + global adds in `moe_group_routes*`, host page read | **yes (metallib)** | optional | medium (operational only) |
| Router logits / weights | `routingWeights` scratch | D/E | large copies | yes | — | Layer C, rejected |
| Shared-expert gate magnitude | computed inside `moe_route_*` with the router scores | D | kernel change + reduction | yes | yes | low |
| Shared-expert invocation count | = routed tokens × layers (always on) | — | — | — | — | **none** (no information) |
| GDN / sparse-attention / MoE / PLE / LM-head time | only `BackendInstrumentation` (test builds: one command per dispatch) | **E** | profiling serializes the GPU | yes (instrumented build) | — | low; would perturb what it measures |
| Streamed expert store | `streamed_experts` | A | read | no | no | n/a: every expert is resident on this Mac (`null`) |

## 7. Patch gate

* **Layer A: class A (no Splash patch).** Every core metric above is authoritative in stock `/status` or in each
  response; Q4 maps them, it never estimates one Splash reports.
* **Routing aggregate (the main Layer B item):** generic in shape (the same `MoE::addRouting` serves every MoE family,
  and ds3 showed it fits in the existing grouping kernel without a new dispatch), so it *could* be upstreamed. It is
  still an engine change: a Metal kernel and its binding in `MoE.cpp`, a per-layer id threaded through the graph
  builders, a page owned by the backend, a host reader, and `/status` and server plumbing. It changes `splash.metallib`
  and needs a private build, and Q4's own build of the same commit is not bit-identical to the packaged binary
  (M1: engine `ddf2e45c` vs `2828572a`). Value for a coding workstation is operational curiosity, not a decision
  input. **Decision: not built in M13** — the milestone's own rule ("not worth maintaining another private ds3-style
  runtime unless the value is concrete"). No experimental Splash exists; the canonical runtime is untouched. §11 gives
  the upstream-shaped design if this is ever wanted.
* **Shared expert:** an invocation count is the token count; a gate-magnitude metric needs the same kernel change for
  little value. Not shipped, not shown.
* **Per-stage timing (GDN, sparse attention, MoE, PLE, LM head):** only an instrumented build that commits every
  dispatch as its own command can time stages, which changes the timing it measures. Rejected.

## 8. What shipped (Layer A)

```
Splash 1.7.7-m1 (stock)              Workstation service (8138)                        Workstation (Live → Advanced)
  GET /status (schema 8) ──5 Hz──▶ inference.Sampler ─▶ hub.inference() ─▶ SSE ─▶ inference.js: Qwen4 runtime cards
     only while a window is            (dsq4.inference/1, never recorded)            above the existing canvas
     subscribed and a model runs
  response timings/usage/metrics ─▶ agent transport (acp/inference-receipt.ts) ─UDP 8139─▶ hub ─▶ SSE (receipts)
```

* **Schema `dsq4.inference/1`** (`src/dsq4/telemetry/inference.py`): `schema`, `t`, `state` (`running`,
  `unavailable`, `offline`), `runtime` (engine `instance` id and `started_at`, status schema, verify rows, thermal,
  memory pressure, vision on, weights released, context limit), `live` (phase, active requests with prompt
  processed/generated, the latest verify step), `window` (differences of Splash's lifetime counters between two reads
  of the same engine: prefill/decode tokens and rates, drafted/accepted and acceptance, prompt/reused tokens and reuse,
  completed requests, image encodes, PLE rows looked up and read, bytes), `reset` (`first_read`, `model_start`,
  `counter_reset`: the window is absent then, never mixed across engines), `lifetime` (Splash's own totals, rates and
  TTFT/ITL percentiles since this engine started), `memory` (Metal current/peak, process footprint, headroom, ledger
  accounts, static weights, KV pages), `ple` (row cache, hit rates, SSD reads and latency, table size), `vision`,
  `capabilities` (routing, shared expert and stage timing `unavailable`). Receipts (`scope: request`): prompt, cached
  and prefix tokens, reuse end, output and reasoning tokens, TTFT, prefill/decode rates, wall and queue time, drafted,
  accepted, verify cycles, tokens per cycle (`1 + accepted / cycles`, Splash's own definition), acceptance, images in
  the prompt, effort, profile, outcome (`stop`, `length`, `tool_calls`, `guard_stopped`, `cancelled`, `interrupted`).
  Unknown fields are ignored by every reader; a newer `dsq4.inference/N` still parses.
* **Transport:** in-process for snapshots (the sampler lives in the service, beside the hub: no new port or socket);
  loopback UDP 8139 for agent receipts, the hub's existing port (production's is 8039; both are guarded). No internet,
  no persistence: the hub publishes both with `record=False`, so session files keep runtime/agent/tool events only.
* **Rate:** 5 Hz (`POLL_HZ`), one `/status` read per tick (about 2 ms to answer, 17 KB, mapped to a ~2.7 KB snapshot).
  Nothing is read with no window open, telemetry disabled or no model running. Receipts: one datagram per request.
* **UI:** `app/workstation/web/inference.js`, six compact cards (Throughput with a decode sparkline, Context and prefix
  reuse, DFlash2 draft, Memory, PLE n-gram rows, Vision) and one line naming what stock Splash does not report. No new
  view, no redesign. Each value is tagged `now`, `last request`, `since start` or `static`; a row whose value is
  missing is left out; a stopped model shows a single "no model running" line; a receipt is shown only for the engine
  it arrived under.
* **Disable:** `DSQ4_TELEMETRY=0` or `"telemetry": false` in `config/local.json` (`telemetry.enabled()`): the sampler
  never reads `/status`, agents send nothing. Inference is identical either way (it never depended on telemetry).
* **Failure behaviour:** every step is fail-open. A failed or slow read is skipped (published as `unavailable`); a
  publish error is swallowed; malformed or spoofed datagrams are counted and dropped (`malformed`, `refused`); an
  absent receiver drops UDP in the kernel; the transport's receipt is wrapped in `observe()` and sent once.

### Fixes found on the way (pre-existing, not M13 regressions)

* **The agent's telemetry never left its sandbox.** In Workspace Auto every agent datagram (tool events, and now
  receipts) was refused: Node's UDP socket must bind a local port, and the agent's Seatbelt allowed binds for
  `local tcp` only (`EPERM`). The live Advanced view's action timeline had therefore never received agent tool events.
  `agent-tools/boundary.py` now allows `network-bind (local udp "localhost:*")` and explicitly denies UDP to every
  production DwarfStar port, as it already did for TCP; `acp/events.ts` binds its socket to 127.0.0.1. Outbound policy
  is otherwise unchanged (network stays open, M10). A real-Seatbelt test proves the datagram arrives and that it is
  refused without the rule.
* **The inherited Advanced canvas threw on every frame in Q4.** Production's `visualizer.js` read GGUF-era catalog
  assets (`assets.ple`, `routed_experts_gib`, `main`, `vision`) that Q4's MLX catalog does not have, so the canvas
  never finished drawing. It now takes the PLE table size from Splash's own report, lists the catalog's real assets
  (MLX target with its vision tower, draft), and its "What this shows" text no longer claims that no draft is loaded.

## 9. Results

Model `qwen4-low`, greedy (temperature 0), `verify_rows all`, one request at a time, M1 Max 64 GB, thermal nominal.
OFF = nothing reads `/status` or listens; ON = `scripts/validate/m13/probe.py`, the service's real hub + 5 Hz sampler +
a subscriber serializing every event, running for the whole request. Pairs alternate OFF/ON and ON/OFF after a
warm-up; 4 pairs each (prefill: 2 pairs of fresh 32K documents). Medians.

| Workload | Decode tok/s OFF → ON | Prefill tok/s | TTFT | Draft acceptance | Device memory | Replies |
|---|---|---|---|---|---|---|
| A short (~700 tokens out), settled probe | 86.81 → 86.96 (**+0.2 %**) | 185.8 → 187.0 (11-token prefill) | 61.1 → 67.1 ms | 0.387 = 0.387 | 27.027 = 27.027 GiB | identical ×8 |
| B code (~1,500 out), settled probe | 97.31 → 97.50 (**+0.2 %**) | 274.1 → 272.9 | 125.9 → 132.0 ms | 0.458 = 0.458 | identical | identical ×8 |
| C 32K prefill + follow-up | 101.5 → 102.9 | **595.2 → 595.9** | 57.36 → 57.29 s | 0.577 / 0.588 | 23.664 / 23.674 GiB | correct ×8 (both needles) |
| E vision (code.png) | 109.13 → 109.31 | 274.4 → 267.0 | 93.0 → 101.7 ms | 0.524 = 0.524 | identical | identical, 4500 ×9 |
| D LOW agent task (M12 median, 2 + 2 sessions) | 89.75 → 91.50 per request | — | 0.35 → 0.40 s per request | tok/cycle 4.4 / 4.3 | — | all correct, replace edits, 0 guard stops |

C's follow-ups reused 32,608-35,616 cached tokens in both modes (TTFT 0.20-0.26 s). D's prefix reuse 96.6 / 96.3 %
OFF and 95.8 / 95.8 % ON (M10: 97-98 %); ON received exactly one receipt per request (9/9, 10/10).

**TTFT on tiny prefills.** A, B and E (11- to ~100-token uncached prefills, TTFT 60-130 ms) show +5 to +11 ms with the
probe running. Attribution: `/status` reads alone at 0, 1, 2, 5 and 20 Hz change nothing (`status_rate.py`: short TTFT
92.7-96.9 ms across rates, 4K prefill 5,511-5,517 ms, decode unchanged, identical replies), and the probe with its
sampler switched off (hub only, zero reads) shows the same +15 ms. So the effect comes from having one more idle
process with listening threads, not from telemetry; in the product the hub already lives in the Workstation service
(pre-M13), and M13 adds only a thread to it. No effect on prefills of 4K tokens or more (32K: −0.1 %).

**Cost of telemetry itself.** Splash: ~2 ms of engine CPU per `/status` read (0.08-0.2 s more CPU over an 8-17 s
request at 5 Hz), no GPU work, no measurable decode or prefill change. The sampler/hub process: 0.5-1.3 % of one core
(4.3 % in the 0.5 s vision runs, process start included), 4.8-5.0 reads/s, ~13 KB/s of serialized events while a
window is open, nothing otherwise. Receipts: one ~600-byte datagram per request. Memory: unchanged.

**Correctness.** Telemetry ON/OFF gave byte-identical greedy replies (A, B, E), the same tool calls and `replace` edits,
LOW reasoning, the vision answer, prefix reuse, session continuation and guard behaviour (the M7 transport fixture
A-E, and a live guard stop below).

**Lifecycle (live, `lifecycle.py` + guard-only session):** idle reads; a streamed request cancelled mid-decode
(`decode` seen live, `cancelled` counted, live list empty after); a never-seen image (a window with one encode) then
text (no encode); a repetition-guard stop (`guard_stopped` receipt; one guard record; the continuation finished the
task); model stop (every snapshot `unavailable` once the engine stopped answering, never `running`); model start (new
instance id, `first_read`, no window, lifetime counters from zero). Four sequential agent sessions and two profiles
(LOW, HIGH) each produced exactly one receipt per request with their own effort.

**HIGH:** correct (`55`); its 3 receipts say `effort: high`; reasoning tokens counted, no text. **Vision through the
agent:** `4500`; the image request's receipt counts 1 image. Every datagram held numbers and the allow-listed enums only.

**Workstation (Live → Advanced, served by the real service):** cards appear within a second of opening; during decode
they show the phase, `now` decode and prefill rates, the latest verify step, active KV pages and PLE lookups; after the
request the `now` rows disappear (not zero), the sparkline keeps the run, lifetime totals move; stopped → one line;
the canvas below draws without errors (it threw every frame before). Screenshots in `evidence/m13/workstation/`.

**Zed (existing `Q4 · Qwen4-35B-A3B LOW`, no new entry, no Zed-side change):** one coding task (`mean([])` → 0, then
run the tests) with the service running. Tests pass; the hub received 6 receipts (one per request; last: 3,117 prompt
tokens, 94.4 % prefix reuse, 86.0 tok/s decode, 5.15 tokens per cycle, `effort: low`, `outcome: stop`) and 12 tool
events (6 calls: bash, read ×2, write, bash ×2); the Advanced view showed the last request. Every receipt field was a
number or an allow-listed enum. Zed's settings file is byte-identical (`293d5f5e`, 7 production + 4 Q4 entries).

**Integrity after M13:** full model hash (target and draft) complete; canonical Splash 1.7.7-m1 files identical to
M12.5; Q4's Oh My Pi copy unchanged (`q4_record: matches`, 0 changed files); production DwarfStar identical to the
post-M5 baseline (HEAD `7645db7`, 7 production Zed entries), no heavyweight production process; storage dry run: no
unreferenced, unexpected or partial files.

## 10. Router telemetry (Layer B), deferred

Feasible and cheap in principle on Qwen4 (`moe_group_routes` already counts each step's routes per expert in
threadgroup atomics, `runtime/metal/kernels/shared/moe.metal:273-285`), but only inside the engine:

* **Upstream-shaped design.** A generic `MoeRoutingCounters` page (Shared storage, allocated once by the backend):
  `[phase][layer][expert]` uint32 sized from the model's own layout (40 × 256 for Qwen4), written by the grouping kernel
  that already exists (one extra buffer binding and a parameter word, thread *e* adds its own `counts[e]`: no atomics
  contention, no new dispatch, no fence); a host reader that copies the page on a status poll and reports differences;
  `/status` gains `routing: {layers, experts, top_k, phases: {prefill, decode}: {steps, routes, per_layer: [...]}}`
  or a compact binary endpoint. Model-agnostic: no `if model == qwen4`.
* **Invariants a build would have to pass** (derived from the model's config, not constants): each counted step adds
  `top_k × rows` routes to every MoE layer (8 per row per layer, all 40 layers MoE), ids in `0..num_experts-1`,
  32-bit counters cannot overflow in a session (a 128K-token prefill adds 1.05M routes per layer), differences per
  window, reset per engine (instance id), rejected draft rows counted as executed routes and labelled so.
* **Sampling:** aggregates need none (ds3 measured counting every route within noise); a per-token sample ring is
  Layer C and is not proposed. ds3's 1/8 was not re-measured: there is no Q4 build to measure.
* **Interpretation:** counts are operational telemetry (load balance, concentration, cold experts). They do not show
  what an expert "knows"; no UI or document here may claim a "coding" or "math" expert.

## 11. Remaining limitations

* No routing, shared-expert or per-stage (GDN / sparse attention / MoE / PLE / LM head) telemetry: needs an engine
  build (§7, §10).
* No per-verify-cycle history: per request (cycles, tokens per cycle) and since start only.
* Visual tokens per image are not reported by Splash and are not estimated; image counts and encodes are.
* Receipts come from Q4's agent (Zed, Workstation chats and the validation clients); direct API calls to port 8130 show
  in the snapshots (live, window, lifetime) but have no per-request receipt.
* `/status` is answered by the engine loop (~2 ms each): harmless at 5 Hz, measured flat to 20 Hz, but not free.
* The `live.last_step` is the latest decode step of the engine, which may belong to an earlier request when idle; the
  cards show it only during decode.
