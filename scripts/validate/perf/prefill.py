"""M6 cold-prefill and prefix-reuse harness for Q4's Splash (127.0.0.1:8130). Measurement only; changes nothing.

    python3 -B scripts/validate/perf/prefill.py OUT_DIR SIZE [SIZE ...]     sizes in tokens, e.g. 8192 32768 65536 128000
        --follow-up       also send one follow-up turn after each cold request (prefix reuse)

Each size gets its own deterministic synthetic document (seeded by the size): numbered entries of words drawn from
/usr/share/dict/words, numbers and dates, so the text is not repetitive and the tokenizer cannot collapse it. Two
"needles" (locker access codes) are placed at about 35% and 70% depth; the cold request asks for the first, the
follow-up for the second, so each answer proves the model read that far. Different seeds make every document differ
from its first entry, so no cached prefix beyond the template's first few tokens can be reused: the prefill is cold.

Requests use the default profile's settings (qwen4-low: reasoning_effort low), greedy, a small output cap. Recorded per
request: actual prompt tokens, cached tokens, Splash's TTFT and decode line, prefill time and tokens from /status
(model_timing.prefill, metrics.prefill_input_tokens), the memory governor's accounts and device memory sampled every
second while the request runs (peak), KV pages, SSD spill and disk counters, and the system's memory pressure.
"""
import json
import random
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from target import BASE, LOGS, MODEL  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)

LOW = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}}
DONE = re.compile(r"^(\d\d:\d\d:\d\d) Done · request (\d+) · input ([\d,]+) · cached ([\d,]+)(?: · deduplicated [\d,]+)? · output ([\d,]+)"
                  r"(?: · tools (\S+))? · TTFT ([\d.]+)s · ([\d.]+) tok/s · ([\d.]+) tok/cycle")
G = 2 ** 30
WORDS = sorted({w.strip().lower() for w in Path("/usr/share/dict/words").read_text().split() if w.isalpha() and 3 <= len(w) <= 10})
CITIES = ["Lisbon", "Osaka", "Quito", "Tromso", "Accra", "Hobart", "Tbilisi", "Cusco", "Gdansk", "Nairobi", "Perth", "Leon"]
UNITS = ["kg", "liters", "meters", "units", "crates", "pallets", "hours", "volts"]
COLORS = ["TEAL", "AMBER", "CORAL", "OLIVE", "INDIGO", "SLATE", "MAROON", "SAFFRON"]


def http(method, path, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def count(text):
    return len(http("POST", "/tokenize", {"content": text}, timeout=600)["tokens"])


def entry(rng, number):
    w = [rng.choice(WORDS) for _ in range(7)]
    return (f"Entry {number}: the {w[0]} {w[1]} near {rng.choice(CITIES)} logged {rng.randint(2, 98765)} {rng.choice(UNITS)} "
            f"of {w[2]} on 20{rng.randint(10, 39)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}; {w[3]} {w[4]} noted {w[5]} and {w[6]}.")


def document(size):
    """Entries plus two needles, sized to about `size` prompt tokens (template and question included)."""
    rng = random.Random(size * 7919 + 17)
    sample = [entry(random.Random(1), i) for i in range(400)]
    per_entry = count("\n".join(sample)) / len(sample)
    lockers = (rng.randint(1000, 9999), rng.randint(1000, 9999))
    codes = tuple(f"{rng.choice(COLORS)}-{rng.randint(1000, 9999)}" for _ in lockers)
    question = (f"\n\nThe text above is a log. What is the access code of locker {lockers[0]}? Answer with the code only.")
    entries = [entry(rng, 10000 + i) for i in range(max(10, int((size - 90) / per_entry)))]
    # One correction from a count of the whole document, so the prompt lands within about 1% of the target.
    deficit = size - 90 - count("\n".join(entries) + question)
    if deficit > 0:
        entries += [entry(rng, 10000 + len(entries) + i) for i in range(int(deficit / per_entry))]
    elif deficit < 0:
        entries = entries[: len(entries) - int(-deficit / per_entry)]
    for depth, locker, code in zip((0.35, 0.70), lockers, codes):
        entries.insert(int(len(entries) * depth), f"Entry {rng.randint(10, 99)}: the access code of locker {locker} is {code}.")
    text = "\n".join(entries)
    return {"text": text, "question": question, "lockers": lockers, "codes": codes, "entries": len(entries)}


def status():
    return http("GET", "/status")


def snapshot(s):
    accounts = {a["name"]: round(a["current_bytes"] / G, 3) for a in s["memory_governor"]["accounts"]}
    kv, spill, disk = s["kv"], s["kv_spill"], s["disk"]
    return {"device_current_gib": round(s["memory_actual"]["current_bytes"] / G, 3), "device_peak_gib": round(s["memory_actual"]["peak_bytes"] / G, 3),
            "governor_charged_gib": round(s["memory_governor"]["charged_bytes"] / G, 3), "accounts_gib": accounts,
            "system_pressure": s["memory_governor"]["system_pressure"], "host_available_gib": round(s["memory_governor"]["host_available_bytes"] / G, 2),
            "kv_pages": {k: kv[k] for k in ("pages_allocated", "pages_active", "pages_cache", "pages_free")},
            "kv_spilled_pages": spill["pages"]["spilled"], "kv_spilled_gib": round(spill["pages"]["spilled_bytes"] / G, 3),
            "disk_used_gib": round(disk["used_bytes"] / G, 3), "disk_written_gib": round(disk["written_bytes"] / G, 3),
            "disk_read_gib": round(disk["read_bytes"] / G, 3)}


class Sampler(threading.Thread):
    """Samples /status every second while a request runs: peak device memory, governor charge, KV and SSD."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop, self.rows = threading.Event(), []

    def run(self):
        while not self.stop.is_set():
            try:
                s = snapshot(status())
                pressure = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.memorystatus_level"], capture_output=True, text=True).stdout.strip()
                s["t"], s["memorystatus_level"] = time.time(), int(pressure or 0)
                self.rows.append(s)
            except Exception:
                pass
            self.stop.wait(1.0)


def done_line(log, after):
    rows = [m for m in (DONE.match(l) for l in log.read_text(errors="replace").splitlines()) if m and int(m[2]) > after]
    if not rows:
        return None
    m = rows[-1]
    return {"request": int(m[2]), "input": int(m[3].replace(",", "")), "cached": int(m[4].replace(",", "")), "output": int(m[5].replace(",", "")),
            "ttft_s": float(m[7]), "tok_s": float(m[8]), "tok_per_cycle": float(m[9])}


def last_request(log):
    found = [int(m[2]) for m in (DONE.match(l) for l in log.read_text(errors="replace").splitlines()) if m]
    return max(found) if found else 0


def measure(messages, log, max_tokens=256):
    before = status()
    since = last_request(log)
    sampler = Sampler()
    sampler.start()
    started = time.monotonic()
    reply = http("POST", "/v1/chat/completions", {"model": MODEL, "temperature": 0, "max_tokens": max_tokens, "messages": messages, **LOW},
                 timeout=7200)
    wall = time.monotonic() - started
    sampler.stop.set()
    sampler.join()
    after = status()
    m0, m1 = before["metrics"], after["metrics"]
    t0, t1 = before["model_timing"]["prefill"], after["model_timing"]["prefill"]
    prefilled = m1["prefill_input_tokens"] - m0["prefill_input_tokens"]
    prefill_s = (t1["total_wall_ms"] - t0["total_wall_ms"]) / 1000
    message = reply["choices"][0]["message"]
    rows = sampler.rows
    return {"answer": (message.get("content") or "").strip(), "reasoning_chars": len(message.get("reasoning_content") or ""),
            "usage": reply.get("usage"), "wall_s": round(wall, 2), "splash": done_line(log, since),
            "prefilled_tokens": prefilled, "prefill_s": round(prefill_s, 2), "prefill_tok_s": round(prefilled / prefill_s, 1) if prefill_s else None,
            "drafted": m1["drafted_tokens"] - m0["drafted_tokens"], "accepted": m1["accepted_draft_tokens"] - m0["accepted_draft_tokens"],
            "before": snapshot(before), "after": snapshot(after),
            "peak_during": {"device_current_gib": max((r["device_current_gib"] for r in rows), default=None),
                            "governor_charged_gib": max((r["governor_charged_gib"] for r in rows), default=None),
                            "kv_gib": max((r["accounts_gib"].get("kv", 0) for r in rows), default=None),
                            "kv_spilled_gib": max((r["kv_spilled_gib"] for r in rows), default=None),
                            "disk_used_gib": max((r["disk_used_gib"] for r in rows), default=None),
                            "min_host_available_gib": min((r["host_available_gib"] for r in rows), default=None),
                            "min_memorystatus_level": min((r["memorystatus_level"] for r in rows), default=None),
                            "pressures": sorted({r["system_pressure"] for r in rows})},
            "samples": len(rows)}


def main(out, sizes, follow_up):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    served = http("GET", "/v1/models")["data"][0]["context_length"]
    for size in sizes:
        doc = document(size)
        messages = [{"role": "user", "content": doc["text"] + doc["question"]}]
        result = {"target_tokens": size, "served_context": served, "entries": doc["entries"], "expected": doc["codes"][0]}
        result["cold"] = measure(messages, log)
        result["cold"]["correct"] = doc["codes"][0] in result["cold"]["answer"]
        print(json.dumps({"size": size, "prompt_tokens": (result["cold"]["usage"] or {}).get("prompt_tokens"), "correct": result["cold"]["correct"],
                          "answer": result["cold"]["answer"][:40], "prefill_tok_s": result["cold"]["prefill_tok_s"], "ttft_s": (result["cold"]["splash"] or {}).get("ttft_s"),
                          "peak_gib": result["cold"]["peak_during"]["device_current_gib"], "kv_gib": result["cold"]["peak_during"]["kv_gib"],
                          "spilled_gib": result["cold"]["peak_during"]["kv_spilled_gib"], "pressure": result["cold"]["peak_during"]["pressures"]}), flush=True)
        if follow_up:
            follow = messages + [{"role": "assistant", "content": result["cold"]["answer"]},
                                 {"role": "user", "content": f"And what is the access code of locker {doc['lockers'][1]}? Answer with the code only."}]
            result["follow_up"] = measure(follow, log)
            result["follow_up"]["correct"] = doc["codes"][1] in result["follow_up"]["answer"]
            f = result["follow_up"]
            print(json.dumps({"size": size, "follow_up_prompt": (f["usage"] or {}).get("prompt_tokens"), "cached": (f["splash"] or {}).get("cached"),
                              "re_prefilled": f["prefilled_tokens"], "ttft_s": (f["splash"] or {}).get("ttft_s"), "correct": f["correct"]}), flush=True)
        (out / f"prefill-{size}.json").write_text(json.dumps(result, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    args = sys.argv[2:]
    follow = "--follow-up" in args
    sys.exit(main(sys.argv[1], [int(a) for a in args if a != "--follow-up"], follow))
