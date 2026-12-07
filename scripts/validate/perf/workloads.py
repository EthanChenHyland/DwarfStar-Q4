"""M6 short workloads against Q4's Splash, default profile (qwen4-low), greedy, one request at a time. Measurement only.

    python3 -B scripts/validate/perf/workloads.py OUT_DIR FIXTURES_DIR HEAVY_IMAGES_DIR

images   2 small screenshots, 4 small screenshots, one 2560x1600 screenshot (4,096,000 px, under the 4,194,304 cap):
         image tokens (prompt tokens minus the same text without images), TTFT, prefill, memory delta, correctness
draft    draft acceptance on short plain text and short code generation (the other workloads' acceptance comes from
         their own runs: vision here, long-context follow-ups in prefill.py, the agent in agent_perf.py)
"""
import base64
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prefill import LOGS, http, measure  # noqa: E402


def image_part(path):
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode()}}


def text_tokens(text):
    reply = http("POST", "/v1/chat/completions", {"model": "qwen4-35b-a3b", "max_tokens": 1, "messages": [{"role": "user", "content": text}],
                                                   "reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}},
                 timeout=600)
    return reply["usage"]["prompt_tokens"]


def run_images(fixtures, heavy, log):
    cases = [
        ("two_small", [fixtures / "code.png", fixtures / "shapes.png"],
         "Two images. (1) In the first, what is the value of TIMEOUT_MS? (2) In the second, what shape is directly above the square? Answer as '1: ..., 2: ...'.",
         lambda a: "4500" in a.replace(",", "") and "triangle" in a.lower()),
        ("four_small", [fixtures / "text.png", fixtures / "shapes.png", fixtures / "code.png", heavy / "errors.png"],
         "Four images. Give one line each: (1) the exact text in image 1; (2) how many shapes image 2 has; (3) TIMEOUT_MS in image 3; "
         "(4) the error count in image 4.",
         lambda a: "Q4 VISION TEST 731" in a.upper() and "4500" in a.replace(",", "") and "17" in a and re.search(r"\b(3|three)\b", a.lower()) is not None),
        ("one_large", [heavy / "large.png"],
         "This is a CI dashboard. Which build number failed, in which test, and what is the depth of the render queue?",
         lambda a: "8841" in a and "test_payment_refund" in a and "342" in a),
    ]
    rows = []
    for name, files, prompt, check in cases:
        baseline = text_tokens(prompt)
        result = measure([{"role": "user", "content": [*map(image_part, files), {"type": "text", "text": prompt}]}], log, max_tokens=600)
        result.update(name=name, images=[f.name for f in files], correct=bool(check(result["answer"])),
                      image_tokens=(result["usage"] or {}).get("prompt_tokens", 0) - baseline)
        rows.append(result)
        print(json.dumps({k: result[k] for k in ("name", "correct", "image_tokens", "prefill_tok_s", "wall_s")} |
                         {"ttft_s": (result["splash"] or {}).get("ttft_s"), "answer": result["answer"][:160],
                          "device_before": result["before"]["device_current_gib"], "device_peak": result["peak_during"]["device_current_gib"],
                          "vision_arena": result["after"]["accounts_gib"].get("vision_arena"), "embeddings": result["after"]["accounts_gib"].get("embeddings")}),
              flush=True)
    return rows


def run_draft(log):
    prompts = {
        "plain_text": ["Explain in three sentences why the sky looks blue.", "Write a short paragraph describing a quiet harbor at dawn.",
                       "Summarize the water cycle in four sentences."],
        "code": ["Write a Python function that merges two sorted lists into one sorted list. Code only.",
                 "Write a Python class Stack with push, pop and peek, raising IndexError when empty. Code only.",
                 "Write a Python function that returns the n-th prime number. Code only."],
    }
    out = {}
    for kind, items in prompts.items():
        rows = [measure([{"role": "user", "content": p}], log, max_tokens=600) for p in items]
        drafted, accepted = sum(r["drafted"] for r in rows), sum(r["accepted"] for r in rows)
        out[kind] = {"drafted": drafted, "accepted": accepted, "acceptance": round(accepted / drafted, 3) if drafted else None,
                     "decode_tok_s": [(r["splash"] or {}).get("tok_s") for r in rows], "tok_per_cycle": [(r["splash"] or {}).get("tok_per_cycle") for r in rows],
                     "output_tokens": [(r["splash"] or {}).get("output") for r in rows]}
        print(json.dumps({kind: out[kind]}), flush=True)
    return out


def main(out, fixtures, heavy):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    images = run_images(Path(fixtures), Path(heavy), log)
    draft = run_draft(log)
    (out / "workloads.json").write_text(json.dumps({"images": images, "draft": draft}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
