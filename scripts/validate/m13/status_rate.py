"""M13: what reading Splash's /status costs a request, by read rate. Each /status is answered by the native engine
loop (a status frame it serializes between steps), so a read can delay a step; this measures how much.

    python3 -B scripts/validate/m13/status_rate.py OUT_DIR [--reps N]

Rates 0 (none), 1, 2, 5 and 20 Hz, interleaved, each over the same two greedy LOW requests: a short prompt (tiny
prefill: TTFT is almost all one prefill command) and a 4K-token prompt (a real prefill). Recorded per run: TTFT and its
"own prefill" part (from Splash's own TTFT line in the server log), decode tok/s, prefill tok/s. Reply hashes only.
"""
import hashlib
import json
import re
import statistics
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "perf"))
from prefill import LOGS, document  # noqa: E402

BASE = "http://127.0.0.1:8130"
LOW = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}}
TTFT = re.compile(r"TTFT of request (\d+): ([\d.]+) ms: own prefill ([\d.]+)")


def http(path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method="POST" if body is not None else "GET", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


class Reader(threading.Thread):
    def __init__(self, hz):
        super().__init__(daemon=True)
        self.hz, self.stop, self.reads, self.ms = hz, threading.Event(), 0, []

    def run(self):
        while self.hz and not self.stop.is_set():
            started = time.monotonic()
            try:
                http("/status", timeout=5)
                self.ms.append((time.monotonic() - started) * 1000)
                self.reads += 1
            except Exception:
                pass
            self.stop.wait(max(0.0, 1.0 / self.hz - (time.monotonic() - started)))


def ttft_line(request_id):
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    for match in TTFT.finditer(log.read_text(errors="replace")):
        if int(match[1]) == request_id:
            return float(match[2]), float(match[3])
    return None, None


def request(messages, max_tokens):
    before = http("/status")["requests"]["submitted"]
    reply = http("/v1/chat/completions", {"model": "qwen4-35b-a3b", "temperature": 0, "max_tokens": max_tokens, "messages": messages, **LOW})
    time.sleep(0.3)
    ttft, own = ttft_line(before + 1)
    message = reply["choices"][0]["message"]
    return {"ttft_ms": ttft, "own_prefill_ms": own, "decode_tok_s": reply["timings"]["predicted_per_second"],
            "prefill_tok_s": reply["timings"]["prompt_per_second"], "prompt_tokens": reply["usage"]["prompt_tokens"],
            "cached": reply["usage"]["prompt_tokens_details"]["cached_tokens"],
            "reply": hashlib.sha256(((message.get("reasoning_content") or "") + (message.get("content") or "")).encode()).hexdigest()[:12]}


def main(out_dir, *args):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reps = int(args[args.index("--reps") + 1]) if "--reps" in args else 4
    doc = document(4096)
    salt = iter(range(10_000))
    cases = {
        "short": lambda: request([{"role": "user", "content": "Name three prime numbers below twenty."}], 120),
        # A fresh 4K document each run (a salted first line): its prefill is never cached.
        "prefill_4k": lambda: request([{"role": "user", "content": f"Log {next(salt)} follows.\n" + doc["text"] + doc["question"]}], 32),
    }
    rows = []
    for case, fn in cases.items():
        fn()  # warm-up
        for i in range(reps):
            rates = [0, 1, 2, 5, 20] if i % 2 == 0 else [20, 5, 2, 1, 0]
            for hz in rates:
                reader = Reader(hz)
                reader.start()
                time.sleep(0.5)
                result = fn()
                reader.stop.set()
                reader.join()
                rows.append({"case": case, "hz": hz, **result, "status_reads": reader.reads,
                             "status_read_ms_p50": round(statistics.median(reader.ms), 2) if reader.ms else None})
                (out / "status-rate.json").write_text(json.dumps({"rows": rows}, indent=1))
    summary = {}
    for case in cases:
        summary[case] = {}
        for hz in (0, 1, 2, 5, 20):
            r = [x for x in rows if x["case"] == case and x["hz"] == hz]
            summary[case][hz] = {k: round(statistics.median([x[k] for x in r if x[k] is not None]), 2) for k in ("ttft_ms", "own_prefill_ms", "decode_tok_s", "prefill_tok_s")}
            summary[case][hz]["ttft_all"] = [x["ttft_ms"] for x in r]
            summary[case][hz]["replies"] = sorted({x["reply"] for x in r})
    (out / "status-rate.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
