"""M7 --verify-rows A/B workload, against whichever Q4 server is running (Q4's `all`, or `auto` through
scripts/validate/perf/measure_serve.py). Run it once per setting and compare the two outputs.

    python3 -B scripts/validate/guard/verify_rows.py OUT.json

Two short deterministic workloads (a code task and a plain-text task), each three times greedy and twice with one fixed
seed at Q4's sampling, LOW reasoning. Per request: output tokens, decode rate and draft counters from Splash's /status,
a hash of the visible answer (equal hashes = the output repeated), and a correctness check. Device memory before and
after. Reasoning text is never kept.
"""
import hashlib
import json
import re
import sys
import time
import urllib.request

MODEL = "http://127.0.0.1:8130"
CODE = ("Write a Python function is_prime(n) that returns True when n is prime. Reply with only the code in one "
        "```python block, no explanation.")
TEXT = "In three short sentences, explain why the sky looks blue during the day and red at sunset."
PRIMES = [2, 3, 5, 7, 11, 13, 97, 7919]
NOT_PRIMES = [0, 1, 4, 9, 15, 21, 91, 7917]


def call(path, body=None, timeout=600):
    request = urllib.request.Request(MODEL + path, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def status():
    s = call("/status")
    m = s["metrics"]
    return {"drafted": m["drafted_tokens"], "accepted": m["accepted_draft_tokens"], "device": s["memory_actual"]["current_bytes"],
            "verify_rows": s.get("verify_rows")}


def correct(kind, answer):
    if kind == "text":
        return bool(re.search(r"scatter", answer, re.I)) and bool(re.search(r"(wavelength|blue)", answer, re.I))
    match = re.search(r"```python\n(.*?)```", answer, re.S)
    if not match:
        return False
    scope = {}
    try:
        exec(compile(match.group(1), "<answer>", "exec"), scope)  # synthetic local check of the model's own code
        return all(scope["is_prime"](n) for n in PRIMES) and not any(scope["is_prime"](n) for n in NOT_PRIMES)
    except Exception:
        return False


def run(kind, prompt, seed=None):
    body = {"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": prompt}], "max_tokens": 4096,
            "reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}}
    if seed is None:
        body["temperature"] = 0
    else:
        body.update(temperature=1.0, top_p=0.95, top_k=20, seed=seed)
    before, started = status(), time.time()
    reply = call("/v1/chat/completions", body)
    elapsed, after = time.time() - started, status()
    message, usage = reply["choices"][0]["message"], reply["usage"]
    answer = message.get("content") or ""
    drafted, accepted = after["drafted"] - before["drafted"], after["accepted"] - before["accepted"]
    return {"kind": kind, "mode": "greedy" if seed is None else f"seed {seed}", "output_tokens": usage["completion_tokens"],
            "elapsed_s": round(elapsed, 2), "tok_s": round(usage["completion_tokens"] / elapsed, 1),
            "acceptance": round(accepted / drafted, 3) if drafted else None,
            "answer_sha": hashlib.sha256(answer.encode()).hexdigest()[:12],
            "reasoning_sha": hashlib.sha256((message.get("reasoning_content") or "").encode()).hexdigest()[:12],
            "correct": correct(kind, answer), "device_gib": round(after["device"] / 2 ** 30, 2)}


def main(out):
    start = status()
    rows = []
    for kind, prompt in (("code", CODE), ("text", TEXT)):
        rows += [run(kind, prompt) for _ in range(3)]
        rows += [run(kind, prompt, seed=1234) for _ in range(2)]
    groups = {}
    for row in rows:
        groups.setdefault(f"{row['kind']} {row['mode']}", []).append(row)
    summary = {key: {"repeats": len(g), "identical_outputs": len({r["answer_sha"] + r["reasoning_sha"] for r in g}) == 1,
                     "correct": sum(r["correct"] for r in g), "tok_s": [r["tok_s"] for r in g],
                     "acceptance": [r["acceptance"] for r in g]} for key, g in groups.items()}
    result = {"verify_rows": start["verify_rows"], "device_before_gib": round(start["device"] / 2 ** 30, 2),
              "device_after_gib": rows[-1]["device_gib"], "summary": summary, "requests": rows}
    with open(out, "w") as handle:
        json.dump(result, handle, indent=1)
    print(json.dumps({"verify_rows": result["verify_rows"], "summary": summary}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
