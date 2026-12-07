"""M7 --verify-rows A/B, against whichever Q4 server is running: Q4's configured server, or a measurement-only one
(`scripts/validate/perf/measure_serve.py start 131072 all|auto`, which changes nothing but that flag). Run it once per
setting, each on a freshly started server, and compare the two outputs.

    python3 -B scripts/validate/guard/verify_rows.py OUT_DIR [--no-agent]

Every direct request carries its own `cache_salt`, so each one prefills cold: repeats are compared under identical
conditions, not a cold first request against restored cached states. LOW reasoning throughout.

  A. M7's first-run code prompt (is_prime): greedy x3, seed 1234 x3, seeds 1-10 once each.
  B. Short checkable code and reasoning prompts: greedy x3 and seeds 1-5 once each.
  C. Tool calling through the OpenAI `tools` field: greedy x3 and seeds 1-5 once each; the call's name and arguments
     are checked.
  D. One small agent task (M5's two-bug project) through bin/dsq4-acp with the LOW profile, three runs, each in a fresh
     copy (agent sampling is Q4's own: temperature 1.0, no seed).

Per request: correctness, a hash of the visible answer and of the reasoning (equal hashes = the output repeated
exactly), TTFT, decode rate, drafted/accepted tokens and decode cycles from Splash's own per-request metrics. Seeded
requests use Q4's sampling (temperature 1.0, top_p 0.95, top_k 20). Reasoning text is never kept.
"""
import hashlib
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

MODEL = "http://127.0.0.1:8130"
SCRATCH = Path.home() / "AI/DwarfStar-Q4/Scratch"


def run_code(answer, name, cases):
    match = re.search(r"```(?:python)?\n(.*?)```", answer, re.S)
    if not match:
        return False
    scope = {}
    try:
        exec(compile(match.group(1), "<answer>", "exec"), scope)  # synthetic local check of the model's own code
        return all(scope[name](*args) == want for args, want in cases)
    except Exception:
        return False


def final_number(answer):
    found = re.findall(r"Answer:\s*\$?(-?[\d,]+)", answer)
    return int(found[-1].replace(",", "")) if found else None


PRIME_CASES = [((n,), True) for n in (2, 3, 5, 7, 11, 13, 97, 7919)] + [((n,), False) for n in (0, 1, 4, 9, 15, 21, 91, 7917)]
ONLY_CODE = " Reply with only the code in one ```python block, no explanation."
PROMPTS = {
    "A is_prime": ("Write a Python function is_prime(n) that returns True when n is prime." + ONLY_CODE,
                   lambda a: run_code(a, "is_prime", PRIME_CASES)),
    "B merge_intervals": ("Write a Python function merge_intervals(intervals) that takes a list of [start, end] pairs and "
                          "returns the merged overlapping intervals as a sorted list of [start, end] lists." + ONLY_CODE,
                          lambda a: run_code(a, "merge_intervals", [(([[1, 3], [2, 6], [8, 10], [15, 18]],), [[1, 6], [8, 10], [15, 18]]),
                                                                     (([[1, 4], [4, 5]],), [[1, 5]]), (([[5, 7], [1, 2]],), [[1, 2], [5, 7]]),
                                                                     (([],), [])])),
    "B roman_to_int": ("Write a Python function roman_to_int(s) that converts a Roman numeral string to an integer." + ONLY_CODE,
                       lambda a: run_code(a, "roman_to_int", [(("III",), 3), (("IV",), 4), (("IX",), 9), (("LVIII",), 58),
                                                               (("MCMXCIV",), 1994), (("MMXXVI",), 2026)])),
    "B word problem": ("Pens cost $3 each and notebooks cost $5 each. Maya buys 4 pens and some notebooks and spends $37 "
                       "in total. How many notebooks did she buy? End with a line 'Answer: N'.", lambda a: final_number(a) == 5),
    "B arithmetic": ("Compute 17 * 23 - 45 + 128 / 4. End with a line 'Answer: N'.", lambda a: final_number(a) == 378),
    "B explanation": ("In three short sentences, explain why the sky looks blue during the day and red at sunset.",
                      lambda a: bool(re.search(r"scatter", a, re.I)) and bool(re.search(r"(wavelength|blue)", a, re.I))),
}
TOOLS = [
    {"type": "function", "function": {"name": "get_weather", "description": "Current weather for a city.",
     "parameters": {"type": "object", "properties": {"city": {"type": "string"}, "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]}},
                    "required": ["city", "unit"]}}},
    {"type": "function", "function": {"name": "calculate", "description": "Evaluate an arithmetic expression exactly.",
     "parameters": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]}}},
]


def tool_check(name, check):
    def judge(message):
        calls = message.get("tool_calls") or []
        if len(calls) != 1 or calls[0]["function"]["name"] != name:
            return False, "wrong or missing call"
        try:
            args = json.loads(calls[0]["function"]["arguments"])
        except (ValueError, TypeError):
            return False, "arguments not JSON"
        return (True, None) if check(args) else (False, "wrong arguments")
    return judge


def expression_ok(args):
    text = str(args.get("expression", "")).replace("×", "*").replace(" ", "")
    return bool(re.fullmatch(r"[\d*+\-/().]+", text)) and eval(text) == 1234 * 5678  # noqa: S307 (digits and operators only)


TOOL_PROMPTS = {
    "C weather": ("What's the weather in Paris right now? I want it in celsius.",
                  tool_check("get_weather", lambda a: str(a.get("city", "")).lower().startswith("paris") and a.get("unit") == "celsius")),
    "C calculate": ("Use the calculator to work out 1234 times 5678.", tool_check("calculate", expression_ok)),
}


def call(path, body=None, timeout=600):
    request = urllib.request.Request(MODEL + path, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def sha(text):
    return hashlib.sha256((text or "").encode()).hexdigest()[:12]


def request(key, prompt, seed, salt, tools=None):
    body = {"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": prompt}], "max_tokens": 4096,
            "reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
            "cache_salt": salt}
    if tools:
        body["tools"] = tools
    if seed is None:
        body["temperature"] = 0
    else:
        body.update(temperature=1.0, top_p=0.95, top_k=20, seed=seed)
    reply = call("/v1/chat/completions", body)
    message, metrics = reply["choices"][0]["message"], reply["metrics"]
    spec, latency = metrics.get("speculation", {}), metrics["request_latency"]
    answer = message.get("content") or ""
    if tools:
        ok, error = TOOL_PROMPTS[key][1](message)
        visible = json.dumps(message.get("tool_calls") or [], sort_keys=True) + answer
    else:
        ok, error, visible = PROMPTS[key][1](answer), None, answer
    return {"prompt": key, "mode": "greedy" if seed is None else f"seed {seed}", "correct": ok, "tool_error": error,
            "finish": reply["choices"][0].get("finish_reason"), "output_tokens": reply["usage"]["completion_tokens"],
            "cached_tokens": reply["usage"]["prompt_tokens_details"]["cached_tokens"],
            "ttft_ms": round(latency["ttft_ms"], 1), "decode_tok_s": round(latency["stream_tokens_per_second"], 1),
            "drafted": spec.get("drafted_tokens", 0), "accepted": spec.get("accepted_draft_tokens", 0), "cycles": spec.get("cycles", 0),
            "answer_sha": sha(visible), "reasoning_sha": sha(message.get("reasoning_content"))}


def plan():
    rows = [("A is_prime", None)] * 3 + [("A is_prime", 1234)] * 3 + [("A is_prime", s) for s in range(1, 11)]
    for key in [k for k in PROMPTS if k.startswith("B")] + list(TOOL_PROMPTS):
        rows += [(key, None)] * 3 + [(key, s) for s in range(1, 6)]
    return rows


def summarize(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["prompt"], []).append(row)
    out = {}
    for key, g in groups.items():
        def same(subset):
            return len({r["answer_sha"] + r["reasoning_sha"] for r in subset}) == 1 if subset else None
        greedy = [r for r in g if r["mode"] == "greedy"]
        repeat = [r for r in g if r["mode"] == "seed 1234"]
        out[key] = {"requests": len(g), "correct": sum(r["correct"] for r in g),
                    "greedy_correct": f"{sum(r['correct'] for r in greedy)}/{len(greedy)}",
                    "seeded_correct": f"{sum(r['correct'] for r in g if r['mode'] != 'greedy')}/{len(g) - len(greedy)}",
                    "greedy_identical": same(greedy), "seed_1234_identical": same(repeat),
                    "distinct_seeded_outputs": len({r["answer_sha"] for r in g if r["mode"] not in ("greedy", "seed 1234")}),
                    "tool_errors": sum(bool(r["tool_error"]) for r in g)}
    return out


def totals(rows):
    drafted, accepted, cycles = (sum(r[k] for r in rows) for k in ("drafted", "accepted", "cycles"))
    tok = sorted(r["decode_tok_s"] for r in rows if r["output_tokens"] >= 40)
    ttft = sorted(r["ttft_ms"] for r in rows)
    return {"requests": len(rows), "correct": sum(r["correct"] for r in rows),
            "tool_errors": sum(bool(r["tool_error"]) for r in rows), "cached_tokens": sum(r["cached_tokens"] for r in rows),
            "decode_tok_s_median": tok[len(tok) // 2], "decode_tok_s_mean": round(sum(tok) / len(tok), 1),
            "ttft_ms_median": ttft[len(ttft) // 2], "acceptance": round(accepted / drafted, 3),
            "drafted_per_cycle": round(drafted / cycles, 2), "tokens_per_cycle": round(1 + accepted / cycles, 2)}


def main(out, agent=True):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    mode = call("/status")["verify_rows"]
    call("/v1/chat/completions", {"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": "Say hi."}],
                                  "max_tokens": 64, "temperature": 0, "cache_salt": f"warm-{time.time()}"})  # one warm-up
    rows = []
    for index, (key, seed) in enumerate(plan()):
        tools = TOOLS if key in TOOL_PROMPTS else None
        prompt = (TOOL_PROMPTS if tools else PROMPTS)[key][0]
        rows.append(request(key, prompt, seed, f"m7-verify-{mode}-{index}-{time.time()}", tools))
        print(json.dumps({k: rows[-1][k] for k in ("prompt", "mode", "correct", "tool_error", "decode_tok_s", "answer_sha")}), flush=True)
    result = {"verify_rows": mode, "summary": summarize(rows), "totals": totals(rows), "requests": rows}
    if agent:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "profiles"))
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import agent_profiles  # noqa: E402
        runs = []
        for index in range(1, 4):
            agent_profiles.main(SCRATCH / f"m7-verify-{mode}-{index}", out / f"agent-{index}", ["low"])
            runs.append(json.loads((out / f"agent-{index}" / "summary.json").read_text())["low"])
        result["agent"] = [{k: r[k] for k in ("tests_after", "elapsed_s", "tool_call_count", "failed_tool_calls", "model_requests",
                                              "output_tokens", "decode_tok_s_mean", "acceptance", "stop")} for r in runs]
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({"verify_rows": mode, "totals": result["totals"], "summary": result["summary"],
                      "agent": result.get("agent")}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], "--no-agent" not in sys.argv[2:])
