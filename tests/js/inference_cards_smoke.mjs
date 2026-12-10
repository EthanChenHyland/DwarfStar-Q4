// Headless smoke test for app/workstation/web/inference.js (M13): loads the real file against a stub DOM, feeds it
// dsq4.inference/1 snapshots and receipts through a model's life (offline, running, decode, a receipt, a restart, an
// unavailable read, a newer schema with unknown fields) and prints what each state renders. No dependencies.
// Run: node tests/js/inference_cards_smoke.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const source = readFileSync(fileURLToPath(new URL("../../app/workstation/web/inference.js", import.meta.url)), "utf8");
const container = { innerHTML: "", isConnected: true };
const frames = [];
const sandbox = {
  window: { DwarfStarQ4: { S: {}, api: async () => ({ ok: true, live: {} }) } },
  requestAnimationFrame: (f) => frames.push(f),
  console,
};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const Q = sandbox.window.DwarfStarQ4.Inference;
const flush = () => { while (frames.length) frames.shift()(); return container.innerHTML; };

const snap = (over = {}) => ({
  kind: "inference", schema: "dsq4.inference/1", t: 100, state: "running",
  runtime: { instance: "aaaa0000aaaa", started_at: 50, verify_rows: "all", thermal_state: "nominal", memory_pressure: "normal", vision: true, max_context_tokens: 131072 },
  live: { phase: "idle", active_requests: 0, requests: [] },
  lifetime: { requests: 3, decode_tokens: 900, prefill_tokens: 2000, decode_tokens_per_second: 110.2, prefill_tokens_per_second: 259.7, ttft_ms: { p50: 148, p95: 300, samples: 3 }, drafted: 428, accepted: 238, acceptance: 0.556, reuse: 0.4, prompt_tokens: 1000 },
  memory: { metal_current_bytes: 23 * 2 ** 30, metal_peak_bytes: 24 * 2 ** 30, process_footprint_bytes: 23 * 2 ** 30, kv: { pages_active: 3, pages_allocated: 512, active_bytes: 1e6 }, weights: { target_bytes: 1.9e10, draft_bytes: 4e8, vision_bytes: 9e8 }, headroom_bytes: 3e10 },
  ple: { cached_rows: 600, cache_capacity_rows: 2097152, cache_bytes: 2e8, prefill_hit_rate: 0.8, decode_hit_rate: 0.3, rows_read: 70, read_bytes: 4096, read_ms: { p95: 2 }, table_bytes: 1.15e10 },
  vision: { encodes: 0 },
  capabilities: { routing: "unavailable", shared_expert: "unavailable", stage_timing: "unavailable" },
  ...over,
});
const out = {};
Q.mountInto(container);
out.before = flush();
Q.onEvent({ kind: "inference", schema: "dsq4.inference/1", state: "offline" });
out.offline = flush();
Q.onEvent(snap());
out.idle = flush();
Q.onEvent(snap({ t: 101, live: { phase: "decode", active_requests: 1, requests: [{ id: 3, phase: "decode", prompt_tokens: 900, prompt_processed: 900, generated_tokens: 40 }],
  last_step: { width: 1, output_tokens: 5, drafted: 7, accepted: 4 } }, window: { interval_ms: 200, decode_tokens: 22, decode_tokens_per_second: 108.5, drafted: 30, accepted: 17, acceptance: 0.567, image_encodes: 1 } }));
out.decode = flush();
Q.onEvent({ kind: "inference_request", t: 102, scope: "request", ttft_ms: 411, prompt_tokens: 1200, cached_tokens: 1024, reuse: 0.853, reuse_end: "prefix_end", drafted: 300, accepted: 160, acceptance: 0.533, cycles: 40, tokens_per_cycle: 5, images: 2, wall_ms: 2211, output_tokens: 200, reasoning_tokens: 40 });
out.receipt = flush();
Q.onEvent({ kind: "runtime", phase: "stopped" });
out.stopped = flush();
// A new engine: the earlier receipt (t 102) predates it and must not be shown as its last request.
Q.onEvent({ kind: "inference_request", t: 102, scope: "request", ttft_ms: 999 });
Q.onEvent(snap({ t: 300, runtime: { instance: "bbbb0000bbbb", started_at: 200, vision: false }, ple: undefined, lifetime: {}, memory: {} }));
out.restarted = flush();
Q.onEvent({ kind: "inference", schema: "dsq4.inference/1", state: "unavailable" });
out.unavailable = flush();
// A fresh engine has counted nothing yet: Splash's zero rates and empty percentiles are not measurements.
Q.onEvent(snap({ t: 350, runtime: { instance: "cccc0000cccc", started_at: 340 }, lifetime: { requests: 0, decode_tokens: 0, prefill_tokens: 0, prompt_tokens: 0, drafted: 0,
  decode_tokens_per_second: 0, prefill_tokens_per_second: 0, ttft_ms: { p50: 0, p95: 0, samples: 0 }, acceptance: 0, reuse: 0 } }));
out.fresh = flush();
Q.onEvent(snap({ schema: "dsq4.inference/2", t: 400, brand_new_section: { anything: [1, 2, 3] }, window: { decode_tokens: 0 } }));
out.newer = flush();
console.log(JSON.stringify(out));
