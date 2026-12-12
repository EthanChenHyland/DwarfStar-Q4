"""Inference telemetry (M13): what Qwen4 and Splash are doing, from Splash's own counters, as numbers only.

Two sources, both stock Splash 1.7.7-m1 (no engine patch):

* ``GET /status`` (schema 8), read by the service's :class:`Sampler` at :data:`POLL_HZ` only while somebody watches
  (a Workstation window is subscribed) and a model is running. :func:`snapshot` maps one read to the schema below.
* Each response's own ``timings``, ``usage`` and ``metrics`` objects, which the agent transport reads as the stream
  ends and sends to the hub as an ``inference_request`` event (acp/inference-receipt.ts); :func:`receipt` admits it.

Schema ``dsq4.inference/1``. Every value says its scope, and scopes are never mixed:

* ``live``: the requests the engine holds right now, and its latest decode step (``last_step``);
* ``window``: differences of Splash's lifetime counters between two consecutive reads of the same engine
  (``interval_ms``); absent after a model start or a counter reset (``reset`` says which);
* ``lifetime``: Splash's own totals and rates since this engine started (``runtime.instance``, ``started_at``);
* ``request`` (receipts only): one finished request, as Splash reported it to its client.

Nothing here carries text: no prompt, response, reasoning, tool argument, file name, image or embedding. Unknown
``/status`` fields are ignored; a missing field stays missing (never a fabricated zero). Routing, shared-expert and
per-stage timing are reported as ``unavailable``: stock Splash does not expose them (docs/M13-TELEMETRY.md).
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import urllib.request

SCHEMA = "dsq4.inference/1"
POLL_HZ = 5.0
FETCH_TIMEOUT_S = 1.0
MAX_LIVE_REQUESTS = 8

# What stock Splash 1.7.7-m1 cannot report without an engine patch (docs/M13-TELEMETRY.md, Layer B).
CAPABILITIES = {"performance": "status", "prefix_cache": "status", "draft": "request_and_lifetime", "memory": "status",
                "ple": "status", "vision": "status", "routing": "unavailable", "shared_expert": "unavailable",
                "stage_timing": "unavailable"}
SCOPES = {"live": "now", "window": "between two consecutive reads of one engine", "lifetime": "since this engine started",
          "request": "one finished request, as Splash reported it"}

PHASES = {"queued", "waiting_resources", "waiting_prefix", "prefill", "decode", "waiting_mask"}
REUSE_ENDS = {"nothing_matched", "prefix_end", "kv_without_state", "disk_read_failed"}
OUTCOMES = {"stop", "length", "tool_calls", "toolUse", "guard_stopped", "cancelled", "error", "interrupted"}
EFFORTS = {"off", "low", "high", "xhigh", "none"}
ENUMS = {"thermal_state": {"nominal", "fair", "serious", "critical"}, "memory_pressure": {"normal", "warning", "critical"},
         "verify_rows": {"all", "auto"}}

# Monotonic counters since engine start: schema name -> path in /status.
COUNTERS = {
    "prefill_tokens": ("metrics", "prefill_input_tokens"),
    "prefill_wall_ms": ("metrics", "prefill_wall_ms"),
    "decode_tokens": ("metrics", "decode_output_tokens"),
    "decode_wall_ms": ("metrics", "decode_wall_ms"),
    "drafted": ("metrics", "drafted_tokens"),
    "accepted": ("metrics", "accepted_draft_tokens"),
    "prompt_tokens": ("cache", "prompt_tokens"),
    "reused_tokens": ("cache", "reused_tokens"),
    "requests_completed": ("requests", "completed"),
    "requests_submitted": ("requests", "submitted"),
    "image_encodes": ("images", "encodes"),
    "ple_prefill_requested": ("streamed_table", "prefill", "requested_rows"),
    "ple_prefill_hit": ("streamed_table", "prefill", "hit_rows"),
    "ple_prefill_read": ("streamed_table", "prefill", "read_rows"),
    "ple_decode_requested": ("streamed_table", "decode", "requested_rows"),
    "ple_decode_hit": ("streamed_table", "decode", "hit_rows"),
    "ple_decode_read": ("streamed_table", "decode", "read_rows"),
    "ple_read_bytes": ("streamed_table", "read_bytes"),
}


def number(value):
    """A finite int or float, else None (booleans, strings, NaN and infinities are not numbers here)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def at(document, *path):
    for key in path:
        if not isinstance(document, dict):
            return None
        document = document.get(key)
    return document


def enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def ratio(part, whole):
    part, whole = number(part), number(whole)
    return part / whole if part is not None and whole else None


def rate(tokens, ms):
    tokens, ms = number(tokens), number(ms)
    return tokens * 1000.0 / ms if tokens is not None and ms else None


def compact(value):
    """Drop None leaves so a missing measurement stays missing rather than turning into a zero or a null field."""
    if isinstance(value, dict):
        out = {k: compact(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v is not None and v != {}}
    return value


def counters(status: dict) -> dict:
    return {name: number(at(status, *path)) for name, path in COUNTERS.items()}


def percentiles(value) -> dict:
    return {k: number(at(value, k)) for k in ("p50", "p95", "samples")}


def instance_of(status: dict) -> tuple:
    return (at(status, "instance", "id"), number(at(status, "instance", "started_at")))


def _live(status: dict) -> dict:
    rows = []
    for row in (status.get("active_requests") or [])[:MAX_LIVE_REQUESTS]:
        if isinstance(row, dict):
            rows.append({"id": number(row.get("id")), "phase": enum(row.get("phase"), PHASES),
                         "prompt_tokens": number(row.get("prompt_tokens")), "prompt_processed": number(row.get("prompt_processed")),
                         "generated_tokens": number(row.get("generated_tokens")), "max_new_tokens": number(row.get("max_new_tokens")),
                         "age_ms": number(row.get("age_ms"))})
    step = at(status, "metrics", "current_decode_batch") or {}
    last_step = None
    if step.get("valid") is True:
        last_step = {"width": number(step.get("width")), "output_tokens": number(step.get("output_tokens")),
                     "drafted": number(step.get("drafted_tokens")), "accepted": number(step.get("accepted_draft_tokens")),
                     "wall_ms": number(step.get("wall_ms")), "tokens_per_second": number(step.get("tokens_per_second"))}
    phase = "idle"
    phases = {r["phase"] for r in rows}
    if "decode" in phases:
        phase = "decode"
    elif "prefill" in phases:
        phase = "prefill"
    elif rows:
        phase = "waiting"
    return {"phase": phase, "active_requests": len(status.get("active_requests") or []), "requests": rows, "last_step": last_step}


def _window(now_counters: dict, baseline: dict | None, instance: tuple, t: float) -> tuple[dict | None, str | None]:
    if baseline is None:
        return None, "first_read"
    if baseline["instance"] != instance:
        return None, "model_start"
    deltas = {}
    for name, value in now_counters.items():
        before = baseline["counters"].get(name)
        if value is None or before is None:
            continue
        if value < before:
            return None, "counter_reset"
        deltas[name] = value - before
    d = deltas.get
    return {
        "interval_ms": round((t - baseline["t"]) * 1000.0, 1),
        "prefill_tokens": d("prefill_tokens"), "prefill_tokens_per_second": rate(d("prefill_tokens"), d("prefill_wall_ms")),
        "decode_tokens": d("decode_tokens"), "decode_tokens_per_second": rate(d("decode_tokens"), d("decode_wall_ms")),
        "drafted": d("drafted"), "accepted": d("accepted"), "acceptance": ratio(d("accepted"), d("drafted")),
        "prompt_tokens": d("prompt_tokens"), "reused_tokens": d("reused_tokens"), "reuse": ratio(d("reused_tokens"), d("prompt_tokens")),
        "requests_completed": d("requests_completed"), "image_encodes": d("image_encodes"),
        "ple_rows_requested": (d("ple_prefill_requested") or 0) + (d("ple_decode_requested") or 0)
        if d("ple_prefill_requested") is not None or d("ple_decode_requested") is not None else None,
        "ple_rows_read": (d("ple_prefill_read") or 0) + (d("ple_decode_read") or 0)
        if d("ple_prefill_read") is not None or d("ple_decode_read") is not None else None,
        "ple_read_bytes": d("ple_read_bytes"),
    }, None


def snapshot(status, baseline: dict | None = None, now: float | None = None) -> tuple[dict, dict | None]:
    """One /status read as a ``dsq4.inference/1`` snapshot, and the baseline for the next window."""
    t = time.time() if now is None else now
    if not isinstance(status, dict) or status.get("ready") is not True:
        return {"schema": SCHEMA, "t": t, "state": "unavailable", "capabilities": CAPABILITIES}, None
    instance = instance_of(status)
    now_counters = counters(status)
    window, reset = _window(now_counters, baseline, instance, t)
    metrics, cache, table = status.get("metrics") or {}, status.get("cache") or {}, status.get("streamed_table")
    governor, memory = status.get("memory_governor") or {}, at(status, "memory_plan", "model", "memory") or {}
    accounts = {a.get("name"): number(a.get("current_bytes")) for a in governor.get("accounts") or []
                if isinstance(a, dict) and isinstance(a.get("name"), str) and re.fullmatch(r"[a-z_]{1,32}", a["name"])}
    reuse_ends = {k: number(v) for k, v in (cache.get("reuse_ends") or {}).items() if k in REUSE_ENDS}
    value = {
        "schema": SCHEMA, "t": t, "state": "running",
        "runtime": {"instance": at(status, "instance", "id") if re.fullmatch(r"[0-9a-f]{8,64}", str(at(status, "instance", "id") or "")) else None,
                    "started_at": instance[1], "status_schema": number(status.get("schema_version")),
                    "verify_rows": enum(status.get("verify_rows"), ENUMS["verify_rows"]),
                    "thermal_state": enum(status.get("thermal_state"), ENUMS["thermal_state"]),
                    "memory_pressure": enum(status.get("memory_pressure"), ENUMS["memory_pressure"]),
                    "vision": status.get("vision") if isinstance(status.get("vision"), bool) else None,
                    "weights_released": at(status, "weights", "released") if isinstance(at(status, "weights", "released"), bool) else None,
                    "max_context_tokens": number(status.get("maximum_context_tokens"))},
        "live": _live(status),
        "window": window,
        "reset": reset,
        "lifetime": {
            "requests": {k: number(at(status, "requests", k)) for k in ("submitted", "completed", "cancelled", "timed_out", "failed")},
            "prefill_tokens": now_counters["prefill_tokens"], "prefill_tokens_per_second": number(metrics.get("prefill_tokens_per_second")),
            "decode_tokens": now_counters["decode_tokens"], "decode_tokens_per_second": number(metrics.get("decode_tokens_per_second")),
            "ttft_ms": percentiles(metrics.get("ttft_ms")), "itl_ms": percentiles(metrics.get("itl_ms")),
            "drafted": now_counters["drafted"], "accepted": now_counters["accepted"],
            "acceptance": number(metrics.get("draft_acceptance_rate")),
            "prompt_tokens": now_counters["prompt_tokens"], "reused_tokens": now_counters["reused_tokens"],
            "reuse": number(cache.get("token_hit_rate")), "reuse_ends": reuse_ends,
            "prefill_gpu_ms": number(at(status, "model_timing", "prefill", "total_gpu_ms")),
            "decode_gpu_ms": number(at(status, "model_timing", "decode", "total_gpu_ms")),
        },
        "memory": {
            "metal_current_bytes": number(at(status, "memory_actual", "current_bytes")),
            "metal_peak_bytes": number(at(status, "memory_actual", "peak_bytes")),
            "process_footprint_bytes": number(at(governor, "host_telemetry", "phys_footprint_bytes")),
            "compressed_bytes": number(at(governor, "host_telemetry", "compressed_bytes")),
            "headroom_bytes": number(governor.get("headroom_bytes")),
            "accounts": accounts,
            "weights": {"target_bytes": number(memory.get("target_weights_bytes")), "draft_bytes": number(memory.get("draft_weights_bytes")),
                        "vision_bytes": number(memory.get("vision_weights_bytes"))},
            "kv": {"pages_active": number(at(status, "kv", "pages_active")), "pages_allocated": number(at(status, "kv", "pages_allocated")),
                   "active_bytes": number(at(status, "kv", "active_bytes")), "page_tokens": number(at(status, "kv", "block_tokens"))},
            "states_bytes": number(at(status, "state", "bytes")),
        },
        "ple": None if not isinstance(table, dict) else {
            "table_bytes": number(table.get("table_bytes")), "cache_bytes": number(table.get("cache_bytes")),
            "cache_capacity_rows": number(table.get("cache_capacity_rows")), "cached_rows": number(table.get("cached_rows")),
            "evictions": number(table.get("evictions")), "read_bytes": number(table.get("read_bytes")),
            "read_errors": number(table.get("read_errors")), "read_ms": percentiles(table.get("read_ms")),
            "prefill_hit_rate": number(at(table, "prefill", "hit_rate")), "decode_hit_rate": number(at(table, "decode", "hit_rate")),
            "prefill_rows": now_counters["ple_prefill_requested"], "decode_rows": now_counters["ple_decode_requested"],
            "rows_read": (now_counters["ple_prefill_read"] or 0) + (now_counters["ple_decode_read"] or 0),
        },
        "vision": {"encodes": now_counters["image_encodes"], "embedding_reuses": number(at(status, "images", "embedding_reuses")),
                   "arena_bytes": number(at(status, "images", "arena_bytes")), "cached_bytes": number(at(status, "images", "cached_bytes")),
                   "vision_arena_bytes": accounts.get("vision_arena")},
        "capabilities": CAPABILITIES,
    }
    return compact(value), {"instance": instance, "counters": now_counters, "t": t}


# ----------------------------------------------------------------- request receipts (agent -> hub, UDP)

RECEIPT_NUMBERS = ("prompt_tokens", "cached_tokens", "prefix_tokens", "reuse_end_tokens", "output_tokens", "reasoning_tokens",
                   "ttft_ms", "prompt_ms", "prompt_per_second", "predicted_ms", "predicted_per_second", "wall_ms", "queue_ms",
                   "drafted", "accepted", "cycles", "images")


def receipt(event) -> dict | None:
    """Admit an agent's ``inference_request`` event: allow-listed numbers and enums only, plus derived ratios. Anything
    else (text, unknown keys, wrong types) is dropped; an event with neither a number nor a known outcome is refused."""
    if not isinstance(event, dict):
        return None
    out = {k: number(event.get(k)) for k in RECEIPT_NUMBERS}
    out = {k: v for k, v in out.items() if v is not None and v >= 0}
    out["outcome"] = enum(event.get("outcome"), OUTCOMES)
    if len(out) == 1 and out["outcome"] is None:
        return None
    out["reuse_end"] = enum(event.get("reuse_end"), REUSE_ENDS)
    out["effort"] = enum(event.get("effort"), EFFORTS)
    profile = event.get("profile")
    out["profile"] = profile if isinstance(profile, str) and re.fullmatch(r"qwen4(?:-abliterated|-swift)?-[a-z]{2,8}", profile) else None
    out["acceptance"] = ratio(out.get("accepted"), out.get("drafted"))
    # Splash's own definition (its Done line): what one verify cycle yields, 1 + accepted / cycles.
    out["tokens_per_cycle"] = 1 + out["accepted"] / out["cycles"] if out.get("cycles") and "accepted" in out else None
    out["reuse"] = ratio(out.get("cached_tokens"), out.get("prompt_tokens"))
    t = number(event.get("t"))
    return compact({"schema": SCHEMA, "scope": "request", "t": t if t is not None else time.time(), **out})


def parse(data: bytes | str) -> dict | None:
    """A consumer's tolerant read of one inference event: JSON object of a ``dsq4.inference/N`` schema, any N, unknown
    fields kept for the caller to ignore. Anything else is None, never an exception."""
    try:
        value = json.loads(data)
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or not str(value.get("schema", "")).startswith("dsq4.inference/"):
        return None
    return value


# ----------------------------------------------------------------- the service's sampler

def fetch_status(endpoint: str, timeout: float = FETCH_TIMEOUT_S):
    try:
        with urllib.request.urlopen(endpoint.removesuffix("/v1") + "/status", timeout=timeout) as stream:
            return json.load(stream)
    except Exception:
        return None


class Sampler:
    """Reads /status at ``hz`` while ``watched()`` and a model runs, and hands each snapshot to ``publish``. Never
    raises into its caller and never touches the inference path: a slow or failed read is skipped, not retried."""

    def __init__(self, publish, endpoint, watched, enabled=lambda: True, hz: float = POLL_HZ, fetch=fetch_status, clock=time.time):
        self.publish, self.endpoint, self.watched, self.enabled = publish, endpoint, watched, enabled
        self.interval, self.fetch, self.clock = 1.0 / hz, fetch, clock
        self.baseline: dict | None = None
        self.stop_flag = threading.Event()
        self.reads = self.failures = self.published = 0
        self.offline_sent = True
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="inference-telemetry", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()

    def step(self) -> dict | None:
        """One sampling decision; returns what it published (tests drive this directly)."""
        try:
            endpoint = self.endpoint() if self.enabled() and self.watched() else None
        except Exception:
            endpoint = None
        if not endpoint:
            self.baseline = None
            if not self.offline_sent:
                self.offline_sent = True
                return self._send({"schema": SCHEMA, "t": self.clock(), "state": "offline", "capabilities": CAPABILITIES})
            return None
        status = self.fetch(endpoint)
        self.reads += 1
        if status is None:
            self.failures += 1
            self.baseline = None
            return self._send({"schema": SCHEMA, "t": self.clock(), "state": "unavailable", "capabilities": CAPABILITIES})
        value, self.baseline = snapshot(status, self.baseline, self.clock())
        self.offline_sent = False
        return self._send(value)

    def _send(self, value: dict) -> dict:
        try:
            self.publish(value)
            self.published += 1
        except Exception:
            pass
        return value

    def _loop(self) -> None:
        while not self.stop_flag.is_set():
            started = time.monotonic()
            try:
                self.step()
            except Exception:
                pass
            self.stop_flag.wait(max(0.0, self.interval - (time.monotonic() - started)))
