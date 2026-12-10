/* Live, Advanced: Qwen4 runtime telemetry (M13).
 *
 * Drawn from two event kinds on the service's stream, numbers only:
 * - "inference": a dsq4.inference/1 snapshot of Splash's own /status, 5 Hz while this window is subscribed and a model
 *   runs (src/dsq4/telemetry/inference.py);
 * - "inference_request": one finished agent request, as Splash reported it to the agent (acp/inference-receipt.ts).
 * Every value names its scope: now (the latest read), last request, or since start (this engine). A card whose data the
 * runtime does not report is not drawn; nothing is estimated or shown as a placeholder zero. Expert routing is
 * operational telemetry only and stock Splash does not report it, so no routing card exists here. */
"use strict";
(function () {
  const D = window.DwarfStarQ4;
  // instance: the engine the cards describe; a receipt is shown only for the engine it arrived under.
  const Q = { snap: null, receipt: null, el: null, pending: false, rates: [], instance: null };
  const RATE_POINTS = 90;  // ~18 s of 5 Hz windows for the decode sparkline

  const has = (v) => typeof v === "number" && Number.isFinite(v);
  const n0 = (v) => has(v) ? Math.round(v).toLocaleString() : null;
  const n1 = (v) => has(v) ? v.toFixed(1) : null;
  const pct = (v) => has(v) ? (100 * v).toFixed(1) + "%" : null;
  const ms = (v) => has(v) ? (v >= 1000 ? (v / 1000).toFixed(2) + " s" : Math.round(v) + " ms") : null;
  const gib = (v) => has(v) ? (v / 2 ** 30).toFixed(2) + " GiB" : null;
  const mib = (v) => has(v) ? (v < 2 ** 20 ? (v / 1024).toFixed(1) + " KiB" : (v / 2 ** 20).toFixed(1) + " MiB") : null;
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /* One row: a label, a value (rows without a value are left out) and its scope. */
  function rows(items) {
    const kept = items.filter((r) => r[1] !== null && r[1] !== undefined);
    if (!kept.length) return "";
    return `<dl class="kv small">${kept.map(([label, value, scope]) =>
      `<dt>${esc(label)}</dt><dd class="mono">${esc(value)}${scope ? ` <span class="faint">· ${esc(scope)}</span>` : ""}</dd>`).join("")}</dl>`;
  }
  function card(title, body, badge) {
    return body ? `<div class="panel tight"><h2>${esc(title)}${badge ? ` <span class="badge">${esc(badge)}</span>` : ""}</h2>${body}</div>` : "";
  }
  function sparkline(values) {
    const v = values.filter(has);
    if (v.length < 2) return "";
    const max = Math.max(...v, 1), w = 220, h = 28;
    const pts = values.map((x, i) => `${(i / (RATE_POINTS - 1) * w).toFixed(1)},${has(x) ? (h - x / max * h).toFixed(1) : h}`).join(" ");
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-label="Decode rate, recent windows" style="display:block;margin-top:6px">
      <polyline fill="none" stroke="#5cc8ff" stroke-width="1.5" points="${pts}"/></svg>`;
  }

  function render() {
    Q.pending = false;
    if (!Q.el || !Q.el.isConnected) return;
    const s = Q.snap;
    if (!s || s.state !== "running") {
      const why = !s ? "Waiting for the runtime's first report (only while a model runs)."
        : s.state === "offline" ? "No model running: no live inference telemetry." : "The runtime did not answer its status read; nothing is shown rather than estimated.";
      Q.el.innerHTML = `<div class="panel tight small muted">${esc(why)}</div>`;
      return;
    }
    const L = s.live || {}, W = s.window || {}, T = s.lifetime || {}, M = s.memory || {}, P = s.ple, V = s.vision || {}, R = s.runtime || {};
    const r = Q.receipt && Q.receipt.instance === R.instance && Q.receipt.t >= (R.started_at || 0) ? Q.receipt : null;  // never an earlier engine's
    const live = (L.requests || [])[0];
    const step = L.last_step;
    const throughput = rows([
      ["Phase", L.phase + (L.active_requests ? ` (${L.active_requests} active)` : ""), "now"],
      ["Decode", has(W.decode_tokens_per_second) ? n1(W.decode_tokens_per_second) + " tok/s" : null, "now"],
      ["Prefill", has(W.prefill_tokens_per_second) ? n1(W.prefill_tokens_per_second) + " tok/s" : null, "now"],
      ["TTFT", r ? ms(r.ttft_ms) : null, "last request"],
      ["Decode", r && has(r.predicted_per_second) ? n1(r.predicted_per_second) + " tok/s" : null, "last request"],
      ["Prefill", r && has(r.prompt_per_second) ? n1(r.prompt_per_second) + " tok/s" : null, "last request"],
      ["Wall", r ? ms(r.wall_ms) : null, "last request"],
      ["TTFT p50 / p95", T.requests > 0 && has(T.ttft_ms && T.ttft_ms.p50) ? `${ms(T.ttft_ms.p50)} / ${ms(T.ttft_ms.p95)}` : null, "since start"],
      ["Decode", T.decode_tokens > 0 && has(T.decode_tokens_per_second) ? n1(T.decode_tokens_per_second) + " tok/s" : null, "since start"],
      ["Prefill", T.prefill_tokens > 0 && has(T.prefill_tokens_per_second) ? n1(T.prefill_tokens_per_second) + " tok/s" : null, "since start"],
    ]) + sparkline(Q.rates);
    const context = rows([
      ["Prompt", live ? `${n0(live.prompt_processed)} of ${n0(live.prompt_tokens)}` : null, "now"],
      ["Generated", live ? n0(live.generated_tokens) : null, "now"],
      ["Prompt tokens", r ? n0(r.prompt_tokens) : null, "last request"],
      ["Reused from cache", r && has(r.cached_tokens) ? `${n0(r.cached_tokens)} (${pct(r.reuse)})` : null, "last request"],
      ["Reuse ended", r && r.reuse_end ? r.reuse_end.replace(/_/g, " ") : null, "last request"],
      ["Output / reasoning", r && has(r.output_tokens) ? `${n0(r.output_tokens)} / ${n0(r.reasoning_tokens) ?? "–"}` : null, "last request"],
      ["Prefix reuse", T.prompt_tokens > 0 && has(T.reuse) ? `${pct(T.reuse)} of ${n0(T.prompt_tokens)}` : null, "since start"],
      ["Context limit", n0(R.max_context_tokens), null],
    ]);
    const draft = rows([
      ["This step", step && L.phase === "decode" ? `${step.accepted} of ${step.drafted} accepted · ${step.output_tokens} out` : null, "now"],
      ["Acceptance", pct(W.acceptance), "now"],
      ["Proposed / accepted", r && has(r.drafted) ? `${n0(r.drafted)} / ${n0(r.accepted)} (${pct(r.acceptance)})` : null, "last request"],
      ["Verify cycles", r ? n0(r.cycles) : null, "last request"],
      ["Tokens per cycle", r ? n1(r.tokens_per_cycle) : null, "last request"],
      ["Acceptance", T.drafted > 0 && has(T.acceptance) ? `${pct(T.acceptance)} of ${n0(T.drafted)}` : null, "since start"],
      ["Verify rows", R.verify_rows || null, null],
    ]);
    const kv = M.kv || {}, wts = M.weights || {};
    const memory = rows([
      ["Metal in use", gib(M.metal_current_bytes), "now"],
      ["Metal peak", gib(M.metal_peak_bytes), "since start"],
      ["Process footprint", gib(M.process_footprint_bytes), "now"],
      ["KV pages", has(kv.pages_active) ? `${n0(kv.pages_active)} active of ${n0(kv.pages_allocated)} (${mib(kv.active_bytes)})` : null, "now"],
      ["Weights", has(wts.target_bytes) ? `target ${gib(wts.target_bytes)} · draft ${gib(wts.draft_bytes)} · vision ${gib(wts.vision_bytes)}` : null, "static"],
      ["Headroom", gib(M.headroom_bytes), "now"],
      ["Pressure / thermal", R.memory_pressure ? `${R.memory_pressure} / ${R.thermal_state || "–"}` : null, "now"],
    ]);
    const ple = P ? rows([
      ["Row cache", has(P.cached_rows) ? `${n0(P.cached_rows)} of ${n0(P.cache_capacity_rows)} rows (${mib(P.cache_bytes)})` : null, "now"],
      ["Rows looked up / read", has(W.ple_rows_requested) ? `${n0(W.ple_rows_requested)} / ${n0(W.ple_rows_read)}` : null, "now"],
      ["Hit rate prefill / decode", has(P.prefill_hit_rate) ? `${pct(P.prefill_hit_rate)} / ${pct(P.decode_hit_rate)}` : null, "since start"],
      ["SSD reads", has(P.read_bytes) ? `${n0(P.rows_read)} rows · ${mib(P.read_bytes)} · p95 ${ms(P.read_ms && P.read_ms.p95)}` : null, "since start"],
      ["Table", gib(P.table_bytes), "on SSD"],
    ]) : "";
    const visionActive = has(W.image_encodes) && W.image_encodes > 0;
    const vision = R.vision ? rows([
      ["Tower", visionActive ? "encoding now" : "idle", "now"],
      ["Images in prompt", r && has(r.images) ? n0(r.images) : null, "last request"],
      ["Image encodes", n0(V.encodes), "since start"],
      ["Vision arena", has(V.vision_arena_bytes) && V.vision_arena_bytes > 0 ? mib(V.vision_arena_bytes) : null, "now"],
    ]) : "";
    const caps = s.capabilities || {}, missing = ["routing", "shared_expert", "stage_timing"].filter((k) => caps[k] === "unavailable");
    Q.el.innerHTML = `<div class="grid cols-3">
        ${card("Throughput", throughput, L.phase === "decode" || L.phase === "prefill" ? L.phase.toUpperCase() : null)}
        ${card("Context and prefix reuse", context)}
        ${card("DFlash2 draft", draft)}
        ${card("Memory", memory)}
        ${card("PLE n-gram rows", ple)}
        ${card("Vision", vision, visionActive ? "ACTIVE" : null)}
      </div>
      ${missing.length ? `<div class="small faint" style="margin-top:6px">Not reported by stock Splash 1.7.7-m1, so not shown: ${missing.map((k) => k.replace(/_/g, " ")).join(", ")}. ` +
        `Expert-routing counts would be operational telemetry only; they would not show what an expert "knows".</div>` : ""}`;
  }
  function schedule() { if (!Q.pending) { Q.pending = true; requestAnimationFrame(render); } }

  function onEvent(event) {
    if (event.kind === "inference") {
      // A different engine: its own picture only (no earlier engine's rates or last request).
      if (event.state === "running" && event.runtime && event.runtime.instance !== Q.instance) { Q.instance = event.runtime.instance; Q.rates = []; Q.receipt = null; }
      Q.snap = event;
      if (event.state === "running") {
        Q.rates.push(event.window && has(event.window.decode_tokens_per_second) ? event.window.decode_tokens_per_second : null);
        if (Q.rates.length > RATE_POINTS) Q.rates.shift();
      }
      schedule();
    } else if (event.kind === "inference_request") {
      Q.receipt = { ...event, instance: Q.instance }; schedule();
    } else if (event.kind === "runtime" && ["starting", "stopped", "start_failed"].includes(event.phase)) {
      Q.snap = null; Q.receipt = null; Q.rates = []; Q.instance = null; schedule();
    }
  }
  /* Mount into a container of the Advanced view; the last snapshot and receipt come from the service's live picture. */
  function mountInto(container) {
    Q.el = container; schedule();
    D.api("/api/live").then((r) => {
      if (!r || !r.ok || !r.live) return;
      if (r.live.inference && !Q.snap) onEvent({ kind: "inference", ...r.live.inference });
      if (r.live.inference_request && !Q.receipt) onEvent({ kind: "inference_request", ...r.live.inference_request });
      schedule();
    }).catch(() => {});
  }
  D.Inference = { mountInto, onEvent, state: Q };
})();
