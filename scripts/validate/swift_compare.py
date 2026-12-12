"""M18: the same problems on one Q4 model per run, to compare Swift with the base model on this Mac.

    DSQ4_VALIDATE_MODEL=qwen4-swift python3 -B scripts/validate/swift_compare.py OUT.json [EFFORT ...]

Ten problems with one whole-number answer each (the truths are computed here by brute force, never typed), at each
effort (low, high and xhigh by default), greedy, one request at a time, capped at CAP output tokens. Records
correctness, output and reasoning tokens, time, and draft acceptance over each effort's run. Small by design: it shows
how this quantization behaves here, not the publisher's benchmarks.
"""
import itertools
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from api_client import chat  # noqa: E402
from target import BASE, ID, MODEL, PORT  # noqa: E402

CAP = 16384
# What each profile's agent provider sends (instance.provider_yaml), as in profiles/direct_profiles.py.
EFFORTS = {"off": {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}},
           **{e: {"reasoning_effort": e, "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": e}} for e in ("low", "high", "xhigh")}}


def prime(n):
    return n > 1 and all(n % d for d in range(2, math.isqrt(n) + 1))


def collatz(n):
    steps = 0
    while n != 1:
        n, steps = (n // 2 if n % 2 == 0 else 3 * n + 1), steps + 1
    return steps


def coins(total, kinds):
    ways = [1] + [0] * total
    for c in kinds:
        for t in range(c, total + 1):
            ways[t] += ways[t - c]
    return ways[total]


def traced():
    x, seen = 7, []
    for i in range(1, 9):
        x = (x * i + 3) % 41
        if x % 2:
            seen.append(x)
    return sum(seen) - len(seen)


PROBLEMS = [
    ("remainder", "What is the remainder when 7^222 is divided by 1000?", pow(7, 222, 1000)),
    ("primes", "How many prime numbers p with 100 < p < 200 have an even digit sum?",
     sum(prime(p) and sum(map(int, str(p))) % 2 == 0 for p in range(101, 200))),
    ("committee", "From 7 women and 6 men, how many committees of 5 people have at least 2 women and at least 2 men?",
     sum(math.comb(7, w) * math.comb(6, 5 - w) for w in (2, 3))),
    ("coins", "In how many ways can 50 cents be made from coins of 1, 5, 10 and 25 cents, if order does not matter?", coins(50, (1, 5, 10, 25))),
    ("grid", "How many shortest paths go from (0,0) to (6,5) moving only right or up without passing through (3,2)?",
     math.comb(11, 5) - math.comb(5, 2) * math.comb(6, 3)),
    ("derangement", "Six people each put a hat in a box and draw one at random. In how many of the 720 outcomes does exactly one person get their own hat?",
     sum(sum(a == b for a, b in enumerate(p)) == 1 for p in itertools.permutations(range(6)))),
    ("collatz", "Halve n when it is even and replace it by 3n+1 when it is odd. Starting from n = 25, how many steps does it take to first reach 1?", collatz(25)),
    ("trace", "What does this Python program print?\n\nx, seen = 7, []\nfor i in range(1, 9):\n    x = (x * i + 3) % 41\n    if x % 2:\n        seen.append(x)\nprint(sum(seen) - len(seen))", traced()),
    ("divisors", "What is the sum of all positive integers below 1000 that have exactly 3 positive divisors?",
     sum(p * p for p in range(2, 32) if prime(p))),
    ("digits", "How many integers from 1 to 9999 have digits that are strictly increasing from left to right?",
     sum(all(a < b for a, b in zip(str(n), str(n)[1:])) for n in range(1, 10000))),
]
ASK = "\n\nEnd your reply with one line: ANSWER: <whole number>"


def status():
    with urllib.request.urlopen(BASE + "/status", timeout=10) as response:
        return json.load(response)


def graded(text, truth):
    tail = text.replace("*", "").replace(",", "").rsplit("ANSWER:", 1)
    if len(tail) < 2:
        return False
    words = tail[1].replace("$", " ").split()
    return bool(words) and words[0].rstrip(".") == str(truth)


def main(out, efforts):
    report = {"model": ID, "cap": CAP, "efforts": {}}
    for effort in efforts:
        before, rows, started = status().get("metrics", {}), [], time.time()
        for name, question, truth in PROBLEMS:
            body = {"model": MODEL, "temperature": 0, "max_tokens": CAP, "messages": [{"role": "user", "content": question + ASK}]}
            body.update(EFFORTS[effort])
            r = chat(PORT, body)
            usage = r["usage"] or {}
            rows.append({"problem": name, "correct": graded(r["content"], truth), "ran_out": r["finish_reason"] == "length",
                         "output_tokens": usage.get("completion_tokens"),
                         "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                         "reasoning_chars": r["reasoning_chars"], "total_s": round(r["total_s"], 1), "errors": r["errors"],
                         "answer_tail": r["content"][-60:], "truth": truth})
            print(effort, {k: rows[-1][k] for k in ("problem", "correct", "output_tokens", "total_s")}, flush=True)
        after = status().get("metrics", {})
        drafted = (after.get("drafted_tokens") or 0) - (before.get("drafted_tokens") or 0)
        accepted = (after.get("accepted_draft_tokens") or 0) - (before.get("accepted_draft_tokens") or 0)
        outputs = sorted(r["output_tokens"] or 0 for r in rows)
        report["efforts"][effort] = {"correct": sum(r["correct"] for r in rows), "of": len(rows), "ran_out": sum(r["ran_out"] for r in rows),
                                     "output_tokens": sum(outputs), "median_output_tokens": (outputs[4] + outputs[5]) / 2,
                                     "reasoning_chars": sum(r["reasoning_chars"] for r in rows), "wall_s": round(time.time() - started, 1),
                                     "tok_s": round(sum(outputs) / sum(r["total_s"] for r in rows), 1),
                                     "draft_acceptance": round(accepted / drafted, 3) if drafted else None, "rows": rows}
        Path(out).write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({e: {k: v for k, v in d.items() if k != "rows"} for e, d in report["efforts"].items()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:] or ["low", "high", "xhigh"]))
