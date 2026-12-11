"""M5: the same five short prompts under each Q4 reasoning profile, directly against Q4's Splash (127.0.0.1:8130).

    python3 -B scripts/validate/profiles/direct_profiles.py IMAGES_DIR OUT.json

Each request carries exactly what that profile's agent provider sends (reasoning_effort and chat_template_kwargs, from
instance.provider_yaml). Greedy, one request at a time. Per prompt: correctness, reasoning characters and tokens (only
counts; reasoning text is never stored), output tokens, Splash's TTFT and tok/s, draft counters, tag leaks, device
memory. The tool prompt is a full round trip: declaration, call, parsed arguments, tool result, clean final answer.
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
LEAKS = ("<think>", "</think>", "<tool_call>", "</tool_call>", "<|im_end|>", "<|im_start|>", "<function=", "<parameter=")
EFFORT_BODY = {
    "off": {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}},
    **{e: {"reasoning_effort": e, "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": e}} for e in ("low", "high", "xhigh")},
}
GET = {"type": "function", "function": {"name": "get_test_value", "description": "Return the test value stored under a name.",
                                        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}


def post(body):
    request = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps({"model": MODEL, "temperature": 0, **body}).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=900) as response:
        return json.load(response)


def status():
    with urllib.request.urlopen(BASE + "/status", timeout=10) as response:
        return json.load(response)


def splash_lines(log, since):
    rows = []
    for match in filter(None, (DONE.match(line) for line in log.read_text().splitlines())):
        if int(match[2]) > since:
            rows.append({"request": int(match[2]), "input": int(match[3].replace(",", "")), "cached": int(match[4].replace(",", "")),
                         "output": int(match[5].replace(",", "")), "ttft_s": float(match[7]), "tok_s": float(match[8]),
                         "tok_per_cycle": float(match[9])})
    return rows


def last_request(log):
    found = [int(m[2]) for m in filter(None, (DONE.match(line) for line in log.read_text().splitlines()))]
    return max(found) if found else 0


def leaks(text):
    return [tag for tag in LEAKS if tag in (text or "")]


def ask(effort, messages, tools=None, max_tokens=12000):
    body = {"messages": messages, "max_tokens": max_tokens, **EFFORT_BODY[effort]}
    if tools:
        body["tools"] = tools
    return post(body)


def summarize(reply):
    message = reply["choices"][0]["message"]
    usage = reply.get("usage") or {}
    return {"content": message.get("content") or "", "reasoning_chars": len(message.get("reasoning_content") or ""),
            "reasoning_tokens": ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens")),
            "completion_tokens": usage.get("completion_tokens"), "prompt_tokens": usage.get("prompt_tokens"),
            "finish_reason": reply["choices"][0]["finish_reason"], "tool_calls": message.get("tool_calls") or [],
            "content_leaks": leaks(message.get("content")), "reasoning_leaks": leaks(message.get("reasoning_content")),
            "_message": message}


def tool_round_trip(effort):
    ask_text = [{"role": "user", "content": "What is the test value named alpha? Use the tool, then answer with the value."}]
    first = summarize(ask(effort, ask_text, [GET]))
    calls = first["tool_calls"]
    record = {"calls": [{"name": c["function"]["name"], "arguments_raw": c["function"]["arguments"]} for c in calls],
              "first_reasoning_chars": first["reasoning_chars"], "first_leaks": first["content_leaks"] + first["reasoning_leaks"]}
    try:
        arguments = json.loads(calls[0]["function"]["arguments"]) if len(calls) == 1 else None
    except ValueError:
        arguments = None
    record["arguments_ok"] = arguments == {"name": "alpha"}
    record["argument_leaks"] = leaks(json.dumps(arguments)) if arguments else []
    if record["arguments_ok"]:
        message = first["_message"]
        follow = ask_text + [{"role": "assistant", "content": message.get("content") or "", "tool_calls": calls,
                              **({"reasoning_content": message["reasoning_content"]} if message.get("reasoning_content") else {})},
                             {"role": "tool", "tool_call_id": calls[0].get("id"), "content": "42"}]
        final = summarize(ask(effort, follow, [GET]))
        record.update(final_content=final["content"], final_reasoning_chars=final["reasoning_chars"], final_tool_calls=len(final["tool_calls"]),
                      final_leaks=final["content_leaks"] + final["reasoning_leaks"],
                      completion_tokens=(first["completion_tokens"] or 0) + (final["completion_tokens"] or 0))
    record["ok"] = bool(record["arguments_ok"] and not record["first_leaks"] and not record["argument_leaks"]
                        and "42" in record.get("final_content", "") and not record.get("final_leaks") and record.get("final_tool_calls") == 0)
    return record


def main(images, out):
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    shapes = base64.b64encode((Path(images) / "shapes.png").read_bytes()).decode()
    prompts = [
        ("A_arith", [{"role": "user", "content": "What is 17 * 23? Answer with only the number."}],
         lambda a: a.strip().strip("*").strip() == "391"),
        ("B_code", [{"role": "user", "content": "Write a Python function fib(n) that returns the n-th Fibonacci number (fib(0)=0, fib(1)=1) iteratively. Code only."}],
         lambda a: "def fib" in a and ("for " in a or "while " in a)),
        ("C_reason", [{"role": "user", "content": "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
                                                  "How much does the ball cost? Answer with the amount only."}],
         lambda a: bool(re.search(r"0?\.05\b|\b5 ?(cents|¢)", a))),
        ("E_image", [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + shapes}},
                                                 {"type": "text", "text": "What shape is directly above the square? Answer with its color and shape."}]}],
         lambda a: "green" in a.lower() and "triangle" in a.lower()),
    ]
    results = {}
    for effort in ("off", "low", "high", "xhigh"):
        rows = []
        for name, messages, check in prompts:
            before, since, started = status(), last_request(log), time.monotonic()
            reply = summarize(ask(effort, messages))
            after = status()
            row = {k: v for k, v in reply.items() if k not in ("_message", "tool_calls")}
            row.update(name=name, ok=bool(check(reply["content"])) and not reply["content_leaks"], wall_s=round(time.monotonic() - started, 2),
                       splash=splash_lines(log, since), drafted=after["metrics"]["drafted_tokens"] - before["metrics"]["drafted_tokens"],
                       accepted=after["metrics"]["accepted_draft_tokens"] - before["metrics"]["accepted_draft_tokens"],
                       memory_peak_gib=round(after["memory_actual"]["peak_bytes"] / 2**30, 2))
            rows.append(row)
            print(json.dumps({"effort": effort, "name": name, "ok": row["ok"], "content": row["content"][:120], "reasoning_chars": row["reasoning_chars"],
                              "completion_tokens": row["completion_tokens"], "wall_s": row["wall_s"]}))
        before, since, started = status(), last_request(log), time.monotonic()
        tool = tool_round_trip(effort)
        after = status()
        tool.update(name="D_tool", wall_s=round(time.monotonic() - started, 2), splash=splash_lines(log, since),
                    drafted=after["metrics"]["drafted_tokens"] - before["metrics"]["drafted_tokens"],
                    accepted=after["metrics"]["accepted_draft_tokens"] - before["metrics"]["accepted_draft_tokens"],
                    rejected_after=after.get("tool_calls"))
        rows.insert(3, tool)
        print(json.dumps({"effort": effort, "name": "D_tool", "ok": tool["ok"], "final": tool.get("final_content", "")[:120],
                          "reasoning_chars": [tool["first_reasoning_chars"], tool.get("final_reasoning_chars")]}))
        results[effort] = rows
    report = {"results": results, "status_end": {k: status().get(k) for k in ("memory_actual", "tool_calls")},
              "all_ok": all(r["ok"] for rows in results.values() for r in rows)}
    Path(out).write_text(json.dumps(report, indent=1) + "\n")
    print("all_ok:", report["all_ok"])
    return 0 if report["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
