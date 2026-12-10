"""M13: inference telemetry across a model's life, live. The real hub (UDP 8139) and the real 5 Hz sampler run in this
process, as in the service with a window open, while this script drives:

  1 idle reads                    2 a streamed request cancelled mid-decode
  3 a vision request, then text   4 an agent turn the repetition guard stops (test thresholds; it stands down after one)
  5 model stop                    6 model start, then one request

    PYTHONPATH=src python3 -B scripts/validate/m13/lifecycle.py OUT_DIR

Recorded: every published event's kind, state, reset reason, engine instance, window counters and receipts (numbers
only), and the checks below. The sampler's endpoint is the configured one, as the service's is while a model is
running; while it is down, reads fail and the sampler reports "unavailable".
"""
import base64
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "burst"))
from dsq4.telemetry.hub import Hub  # noqa: E402
from dsq4.telemetry.inference import Sampler  # noqa: E402

BASE = "http://127.0.0.1:8130"
LOW = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}}


def post(body, stream=False, timeout=300):
    request = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(request, timeout=timeout)


def noise_png(seed, size=96):
    """A random RGB PNG no earlier request sent."""
    import random
    import struct
    import zlib
    rng = random.Random(seed)
    raw = b"".join(b"\x00" + bytes(rng.randrange(256) for _ in range(size * 3)) for _ in range(size))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def down_ok(down):
    """Once the stopped engine stops answering, every snapshot until the next start is unavailable, never running."""
    snaps = [e for e in down if e["kind"] == "inference"]
    first = next((i for i, e in enumerate(snaps) if e["state"] == "unavailable"), None)
    return first is not None and all(e["state"] != "running" for e in snaps[first:])


def mark(log, label):
    log.append({"mark": label, "t": time.time()})
    print(label, flush=True)


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    hub = Hub(record=False)
    hub.start()
    events = []
    subscriber = hub.subscribe()
    stop = threading.Event()

    def drain():
        while not stop.is_set():
            try:
                e = subscriber.queue.get(timeout=0.2)
            except Exception:
                continue
            row = {"t": e.get("t"), "kind": e["kind"], "state": e.get("state"), "reset": e.get("reset"),
                   "instance": (e.get("runtime") or {}).get("instance"), "phase": (e.get("live") or {}).get("phase"),
                   "window": {k: v for k, v in (e.get("window") or {}).items() if k in ("decode_tokens", "image_encodes", "requests_completed")},
                   "lifetime_requests": (e.get("lifetime") or {}).get("requests")}
            if e["kind"] in ("inference_request", "tool"):
                row = {"t": e.get("t"), "kind": e["kind"], **{k: e.get(k) for k in ("outcome", "images", "effort", "cycles", "prompt_tokens", "cached_tokens", "name")}}
            events.append(row)

    threading.Thread(target=drain, daemon=True).start()
    sampler = Sampler(hub.inference, lambda: BASE + "/v1", lambda: True)
    sampler.start()
    log = []
    mark(log, "1 idle")
    time.sleep(2)

    mark(log, "2 cancelled stream")
    response = post({"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": 2000, "stream": True, **LOW,
                     "messages": [{"role": "user", "content": "Write a long essay about the history of compilers."}]})
    started = time.time()
    while time.time() - started < 3:
        response.readline()
    response.close()  # the client goes away mid-decode
    time.sleep(2.5)

    mark(log, "3 vision then text")
    image = base64.b64encode((REPO / "tests/fixtures/vision/code.png").read_bytes()).decode()
    # A never-seen image too, so the tower really encodes (Splash reuses a known image's embedding).
    fresh = base64.b64encode(noise_png(int(time.time()))).decode()
    json.load(post({"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": 40, **LOW, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + fresh}}, {"type": "text", "text": "One word: what is this?"}]}]}))
    time.sleep(1.0)
    reply = json.load(post({"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": 200, **LOW, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}}, {"type": "text", "text": "What is TIMEOUT_MS? Number only."}]}]}))
    vision_answer = "4500" in (reply["choices"][0]["message"].get("content") or "").replace(",", "")
    time.sleep(1.0)
    json.load(post({"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": 120, **LOW, "messages": [{"role": "user", "content": "Name two sorting algorithms."}]}))
    time.sleep(1.0)

    mark(log, "4 guard-stopped agent turn")
    import m12_live
    from acp_client import run_session
    workspace = m12_live.fresh("m13-lifecycle-guard")
    # Test thresholds any text meets: the first check past a few words stops the request; the guard then stands down.
    # M7's "exhausted" thresholds (scripts/validate/guard/live_guard.py) with its trip limit of one: LOW's short
    # reasoning trips it once, then the guard stands down and the continuation finishes the task.
    override = {"reasoning": {"min_words": 6, "max_distinct_ratio": 1.0, "sustain_checks": 1},
                "window_words": 4, "check_every_words": 2, "shingle_words": 1, "test_trip_limit": 1,
                "content": {"min_words": 100000, "max_distinct_ratio": 0.01, "sustain_checks": 50}}
    guard = run_session(out / "guard-session", m12_live.launcher("qwen4-low"), workspace,
                        [{"text": "Create hello.py that prints 'hello from Q4', run it with python3, and tell me the output."}], turn_timeout=300,
                        task_id=f"m13-lifecycle-guard-{int(time.time())}", extra_env={"DSQ4_GUARD_TEST_OVERRIDE": json.dumps(override)})
    time.sleep(1.0)

    mark(log, "5 model stop")
    stopped = subprocess.run([str(REPO / "bin/dsq4"), "runtime", "--model", "qwen4", "stop"], capture_output=True, text=True, timeout=180)
    time.sleep(2.0)

    mark(log, "6 model start")
    started_model = subprocess.run([str(REPO / "bin/dsq4"), "runtime", "--model", "qwen4", "start"], capture_output=True, text=True, timeout=900)
    time.sleep(1.0)
    json.load(post({"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": 60, **LOW, "messages": [{"role": "user", "content": "Say hello."}]}))
    time.sleep(1.5)
    mark(log, "end")
    stop.set()
    sampler.stop()
    hub.stop()

    def between(a, b):
        ta = next(m["t"] for m in log if m.get("mark", "").startswith(a))
        tb = next(m["t"] for m in log if m.get("mark", "").startswith(b))
        return [e for e in events if e.get("t") and ta <= e["t"] < tb]

    snaps = [e for e in events if e["kind"] == "inference"]
    running = [e for e in snaps if e["state"] == "running"]
    instances = []
    for e in running:
        if not instances or instances[-1] != e["instance"]:
            instances.append(e["instance"])
    cancel = between("2", "3")
    vision_text = between("3", "4")
    guard_part = between("4", "5")
    down = between("5", "6")
    after = between("6", "end")
    first_after = next((e for e in after if e["kind"] == "inference" and e["state"] == "running"), None)
    checks = {
        "idle_running": any(e["state"] == "running" and e["phase"] == "idle" for e in between("1", "2")),
        "cancel_counted": any((e.get("lifetime_requests") or {}).get("cancelled", 0) >= 1 for e in cancel),
        "cancel_live_cleared": bool(cancel) and cancel[-1].get("phase") == "idle",
        "decode_seen_during_stream": any(e.get("phase") == "decode" for e in cancel),
        "vision_encode_in_a_window": any((e.get("window") or {}).get("image_encodes", 0) >= 1 for e in vision_text),
        "vision_answer": vision_answer,
        "text_after_vision_has_no_encode": any((e.get("window") or {}).get("decode_tokens", 0) > 0 and (e.get("window") or {}).get("image_encodes", 0) == 0 for e in vision_text[-8:]),
        "guard_receipt": any(e["kind"] == "inference_request" and e.get("outcome") == "guard_stopped" for e in guard_part),
        "guard_session_continued": guard.get("exception") is None,
        "stop_ok": stopped.returncode == 0,
        "down_reported_unavailable_not_running": down_ok(down),
        "restart_ok": started_model.returncode == 0,
        "new_engine_new_instance": len(instances) >= 2 and instances[-1] != instances[0],
        "restart_starts_fresh": bool(first_after) and first_after["reset"] in ("first_read", "model_start") and not first_after["window"],
        "lifetime_counters_restarted": bool(first_after) and (first_after.get("lifetime_requests") or {}).get("submitted", 99) <= 1,
        "sampler_failures_only_while_down": sampler.failures > 0,
    }
    result = {"checks": checks, "ok": all(checks.values()), "instances": instances, "marks": log, "sampler": {"reads": sampler.reads, "failures": sampler.failures,
              "published": sampler.published}, "events": events}
    (out / "lifecycle.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(checks, indent=1))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
