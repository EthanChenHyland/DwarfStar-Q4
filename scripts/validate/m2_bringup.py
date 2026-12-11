"""M2 bring-up checks against Q4's running Splash on 127.0.0.1:8130 (never a production port).

    python3 -B scripts/validate/m2_bringup.py OUT_DIR

Writes OUT_DIR/m2-bringup.json: /v1/models, Splash's raw /status before and after, and these requests, each through
Splash's OpenAI-compatible streaming API with usage:
  1. deterministic arithmetic, greedy (temperature 0), reasoning off, run twice (outputs must match);
  2. a short coding prompt, greedy, reasoning off, bounded output;
  3. a follow-up in the same conversation (prefix reuse: cached tokens, TTFT, output);
  4. reasoning sanity: off versus one enabled effort ("low"), bounded.
No tools, no images, no agent. Infrastructure validation, not model evaluation.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from api_client import chat  # noqa: E402
from target import BASE, MODEL, PORT  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as response:
        return json.load(response)


def ask(messages, max_tokens, effort="off", temperature=0.0):
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
            "reasoning_effort": effort, "stream": True}
    before = get("/status").get("metrics", {})
    result = chat(PORT, body, timeout=600)
    after = get("/status").get("metrics", {})
    drafted = (after.get("drafted_tokens") or 0) - (before.get("drafted_tokens") or 0)
    accepted = (after.get("accepted_draft_tokens") or 0) - (before.get("accepted_draft_tokens") or 0)
    result["draft_this_request"] = {"drafted": drafted, "accepted": accepted,
                                    "acceptance": round(accepted / drafted, 3) if drafted else None}
    result.pop("reasoning", None) if effort == "off" else None
    return result


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    report = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "models": get("/v1/models"), "status_before": get("/status")}
    arithmetic = [{"role": "user", "content": "What is 17 * 23? Answer with only the number."}]
    report["arithmetic_1"] = ask(arithmetic, 16)
    report["arithmetic_2"] = ask(arithmetic, 16)
    report["deterministic"] = report["arithmetic_1"]["content"] == report["arithmetic_2"]["content"]
    coding = [{"role": "user", "content": "Write a Python function that returns whether a string is a palindrome. "
                                          "Reply with only the code, no explanation."}]
    report["coding"] = ask(coding, 200)
    follow = coding + [{"role": "assistant", "content": report["coding"]["content"]},
                       {"role": "user", "content": "Now make it ignore case and non-alphanumeric characters. Reply with only the code."}]
    report["follow_up"] = ask(follow, 240)
    question = [{"role": "user", "content": "Is 221 a prime number? Answer yes or no, then one short sentence."}]
    report["reasoning_off"] = ask(question, 60, effort="off")
    report["reasoning_low"] = ask(question, 1024, effort="low")
    report["reasoning_low"]["reasoning_present"] = bool(report["reasoning_low"].get("reasoning_chars"))
    report["reasoning_low"].pop("reasoning", None)
    report["status_after"] = get("/status")
    (out / "m2-bringup.json").write_text(json.dumps(report, indent=1) + "\n")
    summary = {k: {f: report[k].get(f) for f in ("content", "ttft_s", "decode_tok_s", "prefill_tok_s", "usage", "draft_this_request",
                                                  "finish_reason", "reasoning_chars", "errors")}
               for k in ("arithmetic_1", "arithmetic_2", "coding", "follow_up", "reasoning_off", "reasoning_low")}
    print(json.dumps({"deterministic": report["deterministic"], **summary}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
