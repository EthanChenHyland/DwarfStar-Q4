"""M4: Qwen4 vision directly against Q4's Splash (127.0.0.1:8130), before any client: each synthetic image is sent as a
base64 data URL in an OpenAI chat request (greedy, one request at a time). Records the answer, a pass/fail check, usage,
the image's token cost (prompt tokens with the image minus the same text without it), Splash's own per-request line
(TTFT, tok/s, tok/cycle), draft counters and device memory around each request. Then repeats the M2 text prompts.

    python3 -B scripts/validate/vision/direct_vision.py IMAGES_DIR OUT.json
"""
import base64
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from target import BASE, LOGS, MODEL  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)
DONE = re.compile(r"^(\d\d:\d\d:\d\d) Done · request (\d+) · input ([\d,]+) · cached ([\d,]+)(?: · deduplicated [\d,]+)? · output ([\d,]+)"
                  r"(?: · tools (\S+))? · TTFT ([\d.]+)s · ([\d.]+) tok/s · ([\d.]+) tok/cycle")


def norm(text):
    return re.sub(r"\s+", " ", (text or "")).strip()


CASES = [
    ("A_text", "text.png", "What exact text is shown in the image?", "off",
     lambda a: "Q4 VISION TEST 731" in norm(a).upper()),
    ("B_left", "shapes.png", "Which shape is on the left side of the image? Answer with its color and shape.", "off",
     lambda a: "red" in a.lower() and "circle" in a.lower()),
    ("B_above_square", "shapes.png", "What shape is directly above the square? Answer with its color and shape.", "off",
     lambda a: "green" in a.lower() and "triangle" in a.lower()),
    ("B_count", "shapes.png", "How many shapes are visible in the image? Answer with a number only.", "off",
     lambda a: re.search(r"\b3\b|\bthree\b", a.lower()) is not None),
    ("C_value", "code.png", "What is the value of TIMEOUT_MS in this screenshot? Answer with the number only.", "off",
     lambda a: "4500" in a.replace(",", "")),
    ("C_bug", "code.png", "This screenshot shows a Python function total(). What is the bug in it? Answer in one or two sentences.", "off",
     lambda a: "+=" in a or any(w in a.lower() for w in ("overwrit", "accumulat", "instead of add", "replac", "sum"))),
]
TEXT = [
    ("T_mult", "What is 17 * 23? Answer with only the number.", "off", lambda a: a.strip() == "391"),
    ("T_code", "Write a Python function is_palindrome(s) that ignores case and non-alphanumeric characters. Code only.", "off",
     lambda a: "def is_palindrome" in a and ("isalnum" in a or "re.sub" in a)),
]


def post(body):
    request = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps({"model": MODEL, "temperature": 0, **body}).encode(),
                                     headers={"Content-Type": "application/json"})
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=600) as response:
        value = json.load(response)
    value["_seconds"] = round(time.monotonic() - started, 3)
    return value


def status():
    with urllib.request.urlopen(BASE + "/status", timeout=10) as response:
        return json.load(response)


def last_done(log):
    rows = [DONE.match(line) for line in log.read_text().splitlines()]
    match = [m for m in rows if m][-1]
    return {"request": int(match[2]), "input": int(match[3].replace(",", "")), "cached": int(match[4].replace(",", "")),
            "output": int(match[5].replace(",", "")), "ttft_s": float(match[7]), "tok_s": float(match[8]), "tok_per_cycle": float(match[9])}


def run(name, content, prompt_text, effort, check, log, text_baseline=None):
    before = status()
    reply = post({"messages": [{"role": "user", "content": content}], "reasoning_effort": effort, "max_tokens": 400})
    after = status()
    message = reply["choices"][0]["message"]
    answer = message.get("content") or ""
    m0, m1 = before["metrics"], after["metrics"]
    record = {"name": name, "prompt": prompt_text, "effort": effort, "answer": answer, "pass": bool(check(answer)),
              "reasoning_chars": len(message.get("reasoning_content") or ""), "usage": reply.get("usage"), "seconds": reply["_seconds"],
              "splash": last_done(log),
              "drafted": m1["drafted_tokens"] - m0["drafted_tokens"], "accepted": m1["accepted_draft_tokens"] - m0["accepted_draft_tokens"],
              "memory_before": before["memory_actual"], "memory_after": after["memory_actual"],
              "images_after": after.get("images"), "image_cache_after": after.get("image_cache")}
    if text_baseline is not None:
        record["image_tokens_measured"] = reply["usage"]["prompt_tokens"] - text_baseline
    return record


def text_tokens(prompt):
    """Prompt tokens of the same user text without the image (one generated token)."""
    reply = post({"messages": [{"role": "user", "content": prompt}], "reasoning_effort": "off", "max_tokens": 1})
    return reply["usage"]["prompt_tokens"]


def main(images, out):
    images = Path(images)
    manifest = json.loads((images / "manifest.json").read_text())
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    results = {"vision": [], "text": [], "status_ready": {k: status()[k] for k in ("memory_actual", "input_modalities")}}
    for name, file, prompt, effort, check in CASES:
        data = base64.b64encode((images / file).read_bytes()).decode()
        content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}}, {"type": "text", "text": prompt}]
        record = run(name, content, prompt, effort, check, log, text_baseline=text_tokens(prompt))
        size = manifest[file]
        record.update(image=file, width=size["width"], height=size["height"],
                      image_tokens_expected=(size["height"] // 32) * (size["width"] // 32) + 2)  # merged tokens + vision_start/end
        results["vision"].append(record)
        print(json.dumps({k: record[k] for k in ("name", "pass", "answer", "image_tokens_measured", "image_tokens_expected")}))
    for name, prompt, effort, check in TEXT:
        record = run(name, prompt, prompt, effort, check, log)
        results["text"].append(record)
        print(json.dumps({k: record[k] for k in ("name", "pass", "answer")})[:400])
    final = status()
    results["status_end"] = {k: final.get(k) for k in ("memory_actual", "images", "image_cache", "metrics", "tool_calls")}
    results["all_pass"] = all(r["pass"] for r in results["vision"] + results["text"])
    Path(out).write_text(json.dumps(results, indent=1) + "\n")
    print("all_pass:", results["all_pass"])
    return 0 if results["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
