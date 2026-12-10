"""M13 hard gate: telemetry OFF versus ON on identical requests, interleaved, against the running canonical model.

    PYTHONPATH=src python3 -B scripts/validate/m13/overhead.py OUT_DIR [short code prefill vision] [--reps N]

OFF: nothing reads the model's /status and nothing listens on 8139. ON: scripts/validate/m13/probe.py runs the service's
real telemetry path (hub on 8139, the 5 Hz inference sampler, a subscriber serializing every event) for the whole
request. Each pair runs OFF/ON then ON/OFF alternately after one warm-up, greedy (temperature 0) at LOW with the
catalog's verify rows (`all`), so outputs repeat and can be compared byte for byte.

short    ~350 tokens of prose                code     ~1,100 tokens of Python
prefill  a fresh 32K-token log per run (never cached) and a follow-up on it (cached)
vision   M4's code.png, "What is TIMEOUT_MS?"

Per run: Splash's own numbers for the request (TTFT, prefill and decode rates, drafted/accepted, cycles, cached
tokens), wall time, Splash's CPU time over the request, device memory after it, and for ON the probe's reads, events,
bytes and CPU. Output: OUT_DIR/overhead.json (no prompt or reply text, only hashes of the replies).
"""
import base64
import hashlib
import json
import os
import random
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "perf"))
from prefill import document  # noqa: E402

BASE = "http://127.0.0.1:8130"
LOW = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}}
IMAGE = REPO / "tests/fixtures/vision/code.png"


def http(path, body=None, timeout=3600):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method="POST" if body is not None else "GET", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def cpu_seconds(pid):
    """CPU time of the Splash server and its engine child (the native `splash` process)."""
    children = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    total = 0.0
    for one in [str(pid), *children]:
        text = subprocess.run(["ps", "-o", "time=", "-p", one], capture_output=True, text=True).stdout.strip()
        if not text:
            return None
        seconds = 0.0
        for part in text.replace("-", ":").split(":"):
            seconds = seconds * 60 + float(part)
        total += seconds
    return total


def chat(messages, max_tokens):
    status = http("/status")
    pid = status["instance"]["pid"]
    cpu0, t0 = cpu_seconds(pid), time.monotonic()
    reply = http("/v1/chat/completions", {"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": max_tokens, "messages": messages, **LOW})
    wall = time.monotonic() - t0
    cpu1 = cpu_seconds(pid)
    after = http("/status")
    message = reply["choices"][0]["message"]
    t, m, u = reply.get("timings", {}), reply.get("metrics", {}), reply.get("usage", {})
    spec = m.get("speculation", {})
    return {
        "wall_s": round(wall, 3), "ttft_ms": m.get("request_latency", {}).get("ttft_ms"),
        "prompt_tokens": u.get("prompt_tokens"), "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "output_tokens": u.get("completion_tokens"), "prefill_tok_s": t.get("prompt_per_second"), "decode_tok_s": t.get("predicted_per_second"),
        "drafted": spec.get("drafted_tokens"), "accepted": spec.get("accepted_draft_tokens"), "cycles": spec.get("cycles"),
        "acceptance": spec["accepted_draft_tokens"] / spec["drafted_tokens"] if spec.get("drafted_tokens") else None,
        "splash_cpu_s": round(cpu1 - cpu0, 2) if cpu0 is not None and cpu1 is not None else None,
        "device_current_gib": round(after["memory_actual"]["current_bytes"] / 2**30, 3), "device_peak_gib": round(after["memory_actual"]["peak_bytes"] / 2**30, 3),
        "footprint_gib": round(after["memory_governor"]["host_telemetry"]["phys_footprint_bytes"] / 2**30, 3),
        "thermal": after.get("thermal_state"),
        "reply_sha256": hashlib.sha256(((message.get("reasoning_content") or "") + "\x00" + (message.get("content") or "")).encode()).hexdigest()[:16],
        "answer_tail": None,
        "_content": message.get("content") or "",
    }


class Probe:
    def __enter__(self):
        env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
        self.process = subprocess.Popen([sys.executable, "-B", str(HERE / "probe.py")], env=env, stdout=subprocess.PIPE, text=True)
        assert self.process.stdout.readline().strip() == "ready"
        time.sleep(float(os.environ.get("M13_PROBE_SETTLE_S", "1.0")))  # reads before the request, as with a window already open
        return self

    def __exit__(self, *exc):
        time.sleep(0.4)
        self.process.send_signal(signal.SIGTERM)
        out, _ = self.process.communicate(timeout=30)
        self.stats = json.loads(out.strip().splitlines()[-1])
        return False


def run(mode, fn):
    if mode == "off":
        result = fn()
        result["probe"] = None
    else:
        with Probe() as probe:
            result = fn()
        result["probe"] = {k: v for k, v in probe.stats.items() if k != "receipts"}
    result["mode"] = mode
    return result


def workloads():
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(IMAGE.read_bytes()).decode()}}
    return {
        "short": lambda: chat([{"role": "user", "content": "Explain in about 250 words how a hash map handles collisions, with one short example."}], 700),
        "code": lambda: chat([{"role": "user", "content": "Write a complete Python module implementing an LRU cache class with get, put, "
                                                          "resize and stats methods, type hints and docstrings, followed by a unittest "
                                                          "test class with at least eight tests. Output only the code."}], 1600),
        "vision": lambda: vision_chat(image),
    }


def vision_chat(image):
    result = chat([{"role": "user", "content": [image, {"type": "text", "text": "What is the value of TIMEOUT_MS? Answer with the number."}]}], 300)
    result["correct"] = "4500" in result["_content"].replace(",", "")
    return result


def prefill_pair(seed):
    doc = document(32768 + seed)  # a different document each run: its 32K prefill is never cached
    first = chat([{"role": "user", "content": doc["text"] + doc["question"]}], 128)
    correct = doc["codes"][0] in first["_content"]
    follow = chat([{"role": "user", "content": doc["text"] + doc["question"]}, {"role": "assistant", "content": first["_content"]},
                   {"role": "user", "content": f"And the access code of locker {doc['lockers'][1]}? Answer with the code only."}], 128)
    return {**{k: v for k, v in first.items()}, "correct": correct,
            "follow_up": {k: follow[k] for k in ("ttft_ms", "prompt_tokens", "cached_tokens", "decode_tok_s", "wall_s")},
            "follow_correct": doc["codes"][1] in follow["_content"]}


def summarize(rows):
    out = {}
    for mode in ("off", "on"):
        r = [x for x in rows if x["mode"] == mode]
        med = lambda key: statistics.median([x[key] for x in r if x.get(key) is not None]) if any(x.get(key) is not None for x in r) else None  # noqa: E731
        out[mode] = {k: med(k) for k in ("decode_tok_s", "prefill_tok_s", "ttft_ms", "wall_s", "acceptance", "splash_cpu_s", "device_current_gib", "footprint_gib")}
        out[mode]["runs"] = len(r)
        out[mode]["decode_tok_s_all"] = [round(x["decode_tok_s"], 2) for x in r if x.get("decode_tok_s")]
        if mode == "on":
            probes = [x["probe"] for x in r if x.get("probe")]
            out[mode]["probe_reads_per_s"] = statistics.median([p["reads_per_s"] for p in probes]) if probes else None
            out[mode]["probe_cpu_pct"] = statistics.median([100 * p["cpu_s"] / p["wall_s"] for p in probes]) if probes else None
            out[mode]["probe_event_bytes_per_s"] = statistics.median([p["event_bytes"] / p["wall_s"] for p in probes]) if probes else None
            out[mode]["probe_failures"] = sum(p["failures"] for p in probes)
    off, on = out["off"], out["on"]
    rel = lambda key, sign=1: round(100 * sign * (on[key] - off[key]) / off[key], 2) if off.get(key) and on.get(key) else None  # noqa: E731
    out["delta_pct"] = {"decode_tok_s": rel("decode_tok_s", -1), "prefill_tok_s": rel("prefill_tok_s", -1), "ttft_ms": rel("ttft_ms"), "wall_s": rel("wall_s")}
    out["identical_replies"] = len({x["reply_sha256"] for x in rows}) == 1
    out["reply_hashes"] = sorted({x["reply_sha256"] for x in rows})
    return out


def main(out_dir, *args):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reps = int(args[args.index("--reps") + 1]) if "--reps" in args else 3
    names = [a for a in args if a in ("short", "code", "prefill", "vision")] or ["short", "code", "prefill", "vision"]
    path = out / "overhead.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    for name in names:
        rows = []
        if name == "prefill":
            fn = prefill_pair
            for i in range(reps):
                order = ("off", "on") if i % 2 == 0 else ("on", "off")
                for j, mode in enumerate(order):
                    rows.append(run(mode, lambda seed=1000 * i + j: fn(seed)))
        else:
            fn = workloads()[name]
            run("off", fn)  # warm-up: cache state identical for every measured run
            for i in range(reps):
                for mode in (("off", "on") if i % 2 == 0 else ("on", "off")):
                    rows.append(run(mode, fn))
        for row in rows:
            row.pop("_content", None)
        summary = summarize(rows)
        if name == "prefill":
            summary["correct"] = all(r["correct"] and r["follow_correct"] for r in rows)
            summary["identical_replies"] = None  # different documents by design
            summary["follow_up"] = {mode: {"cached_tokens": [r["follow_up"]["cached_tokens"] for r in rows if r["mode"] == mode],
                                           "ttft_ms": [round(r["follow_up"]["ttft_ms"], 1) for r in rows if r["mode"] == mode]} for mode in ("off", "on")}
        if name == "vision":
            summary["correct"] = all(r["correct"] for r in rows)
        result[name] = {"summary": summary, "runs": rows}
        path.write_text(json.dumps(result, indent=1))
        print(name, json.dumps(summary["delta_pct"]), "identical", summary["identical_replies"], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
