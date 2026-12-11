"""Direct tool-call round trips against Q4's Splash (127.0.0.1:8130), before any agent: declaration → call → parsed name
and JSON arguments → tool result → final answer. Greedy, harmless test tools only (no filesystem, no shell).

    python3 -B scripts/validate/fidelity/tool_roundtrip.py OUT.json
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from target import BASE, MODEL  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)
GET = {"type": "function", "function": {"name": "get_test_value", "description": "Return the test value stored under a name.",
                                        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}
NOTE = {"type": "function", "function": {"name": "write_note", "description": "Store a note with a title and exact text.",
                                         "parameters": {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"}},
                                                        "required": ["title", "text"]}}}
VALUES = {"alpha": "42", "beta gamma": "7"}
STRESS = 'He said "hi" & <b>bold</b> {"a": [1, 2], "b": "x:y"} \\path\\to\\file and  two  spaces'
LEAKS = ("<think>", "</think>", "<tool_call>", "</tool_call>", "<|im_end|>", "<|im_start|>", "<function=", "<parameter=")


def post(body):
    started = time.monotonic()
    request = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps({"model": MODEL, "temperature": 0, **body}).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as response:
        value = json.load(response)
    value["_seconds"] = round(time.monotonic() - started, 3)
    return value


def leaks(text):
    return [tag for tag in LEAKS if tag in (text or "")]


def round_trip(name, messages, tools, effort, tool_choice=None, expect=None):
    body = {"messages": messages, "tools": tools, "reasoning_effort": effort, "max_tokens": 1024}
    if tool_choice is not None:
        body["tool_choice"] = tool_choice
    first = post(body)
    message = first["choices"][0]["message"]
    calls = message.get("tool_calls") or []
    record = {"name": name, "effort": effort, "tool_choice": tool_choice, "finish_reason": first["choices"][0]["finish_reason"],
              "content": message.get("content"), "reasoning_chars": len(message.get("reasoning_content") or ""),
              "reasoning_leaks": leaks(message.get("reasoning_content")), "content_leaks": leaks(message.get("content")),
              "calls": [{"id": c.get("id"), "name": c["function"]["name"], "arguments_raw": c["function"]["arguments"]} for c in calls],
              "usage": first.get("usage"), "seconds": first["_seconds"]}
    ok = len(calls) == 1
    if ok:
        try:
            arguments = json.loads(calls[0]["function"]["arguments"])
            record["arguments"] = arguments
            record["argument_leaks"] = leaks(json.dumps(arguments))
        except ValueError as error:
            record["arguments_error"] = str(error)
            ok = False
    if ok and expect:
        record["arguments_match"] = expect(record["arguments"])
        ok = ok and record["arguments_match"]
    if ok:
        call = calls[0]
        if call["function"]["name"] == "get_test_value":
            result = VALUES.get(record["arguments"].get("name"), "unknown")
        else:
            result = "stored"
        follow = messages + [{"role": "assistant", "content": message.get("content") or "", "tool_calls": calls,
                              **({"reasoning_content": message["reasoning_content"]} if message.get("reasoning_content") else {})},
                             {"role": "tool", "tool_call_id": call.get("id"), "content": result}]
        final = post({"messages": follow, "tools": tools, "reasoning_effort": effort, "max_tokens": 512})
        fm = final["choices"][0]["message"]
        record["final"] = {"content": fm.get("content"), "tool_calls": len(fm.get("tool_calls") or []), "finish_reason": final["choices"][0]["finish_reason"],
                           "content_leaks": leaks(fm.get("content")), "reasoning_leaks": leaks(fm.get("reasoning_content")),
                           "uses_result": result in (fm.get("content") or "") if result != "stored" else True,
                           "usage": final.get("usage"), "seconds": final["_seconds"]}
        ok = ok and record["final"]["uses_result"] and not record["final"]["content_leaks"] and record["final"]["tool_calls"] == 0
    record["ok"] = bool(ok and not record["content_leaks"] and not record["reasoning_leaks"] and not record.get("argument_leaks"))
    return record


def main(out):
    ask = [{"role": "user", "content": "What is the test value named alpha? Use the tool, then answer with the value."}]
    results = [
        round_trip("auto", ask, [GET], "off", expect=lambda a: a == {"name": "alpha"}),
        round_trip("required", [{"role": "user", "content": "Look up the test value named beta gamma."}], [GET], "off", tool_choice="required",
                   expect=lambda a: a == {"name": "beta gamma"}),
        round_trip("named", [{"role": "user", "content": "Look up the test value named alpha."}], [GET, NOTE], "off",
                   tool_choice={"type": "function", "function": {"name": "get_test_value"}}, expect=lambda a: a == {"name": "alpha"}),
        round_trip("argument_fidelity", [{"role": "user", "content": "Call write_note with title `stress` and text exactly (copy every character, "
                                          "including quotes, backslashes and spacing): " + STRESS}], [NOTE], "off",
                   expect=lambda a: a.get("title") == "stress" and a.get("text") == STRESS),
        round_trip("reasoning_and_tool", ask, [GET], "low", expect=lambda a: a == {"name": "alpha"}),
    ]
    status = json.load(urllib.request.urlopen(BASE + "/status", timeout=10))
    report = {"results": results, "rejected_tool_calls": status.get("tool_calls"), "all_ok": all(r["ok"] for r in results)}
    with open(out, "w") as stream:
        json.dump(report, stream, indent=1)
    for r in results:
        print(json.dumps({k: r.get(k) for k in ("name", "ok", "calls", "arguments_match", "reasoning_chars", "content_leaks", "argument_leaks")}))
        if r.get("final"):
            print("   final:", json.dumps({k: r["final"][k] for k in ("content", "uses_result", "content_leaks", "tool_calls")}))
    print("rejected:", report["rejected_tool_calls"], "all_ok:", report["all_ok"])
    return 0 if report["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
