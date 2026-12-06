"""Tool-call round trip through Splash 1.7.7-m1's own code, without a model: each call is rendered by Splash's
generation path (chat template, as a prior assistant turn), the tool-call text the template wrote is cut out, and
Splash's StreamingToolCallProjector (the parser every response goes through) reads it back, both whole and streamed
a few characters at a time. The arguments must come back byte-identical.
Run with the packaged runtime's Python:
  <runtime>/python/bin/python3 -I -B splash_tool_parse.py RUNTIME PREPARED_MODEL_DIR OUT.json"""
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

runtime, prepared, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(runtime))
from transformers import AutoTokenizer  # noqa: E402

from install import families  # noqa: E402
from server.chat_templates import ChatTemplates  # noqa: E402
from server.frontend import Frontend  # noqa: E402
from server.output import StreamingToolCallProjector  # noqa: E402

HERE = Path(__file__).resolve().parent
STRESS = 'He said "hi" & <b>bold</b> {"a": [1, 2], "b": "x:y"} \\path\\to\\file and  two  spaces'
CALLS = {
    "simple": ("get_test_value", {"name": "alpha"}),
    "space_in_value": ("get_test_value", {"name": "beta gamma"}),
    "argument_stress": ("write_note", {"title": "stress", "text": STRESS}),
    "multiline": ("write_note", {"title": "code", "text": "def f(x):\n    return x  # </parameter> inside\n"}),
    "unicode": ("write_note", {"title": "ünï", "text": "naïve café — 東京 🙂"}),
}

data = json.loads((HERE / "cases.json").read_text())
family = families.named("Qwen4-35B-A3B")
tokenizer = AutoTokenizer.from_pretrained(prepared / "tokenizer", local_files_only=True, trust_remote_code=False)
templates = ChatTemplates(tokenizer, opens_own_message=family.chat_format.opens_own_message)
backend = SimpleNamespace(runtime=SimpleNamespace(capabilities=SimpleNamespace(max_concurrent_requests=1, vision=False, max_context_tokens=131072)))
frontend = Frontend(tokenizer, backend, "mlx-community/Qwen4-35B-A3B-4bit", 600, constraint_factory=None, chat_templates=templates,
                    chat_format=family.chat_format, thinking_codec=None, response_store=None, served_model_names=("qwen4-35b-a3b",))
syntax = family.chat_format.call_syntax
NOTE = {"type": "function", "function": {"name": "write_note", "description": "Store a note with a title and exact text.",
                                         "parameters": {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"}},
                                                        "required": ["title", "text"]}}}
tools = [data["tools"]["get_test_value"], NOTE]


def parse(policy, text, step=None):
    projector = StreamingToolCallProjector(policy, "test", False, syntax, family.chat_format.think_close, streaming=step is not None)
    for start in range(0, len(text), step or len(text)):
        projector.put(text[start:start + (step or len(text))])
    content, calls, _ = projector.finish(False)
    return content, calls, list(projector.rejections)


results = {}
for name, (function, arguments) in CALLS.items():
    body = {"model": "qwen4-35b-a3b", "tools": tools, "reasoning_effort": "high", "messages": [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "type": "function",
                                                             "function": {"name": function, "arguments": json.dumps(arguments)}}]}]}
    deadline = time.monotonic() + 60
    with frontend.preparation(deadline) as without_slot:
        prompt = frontend._prepare_prompt(body, None, deadline=deadline, without_slot=without_slot)
        rendered = frontend._render_prompt(prompt, deadline, 0, check_context=False, add_generation_prompt=False)
    text = rendered.text
    start = text.rindex(syntax.call_open)
    written = text[start:text.rindex("<|im_end|>")]
    record = {"function": function}
    for mode, step in (("whole", None), ("streamed_3", 3), ("streamed_1", 1)):
        content, calls, rejections = parse(prompt.tool_policy, written, step)
        got = [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in calls]
        record[mode] = {"ok": got == [(function, arguments)] and not rejections and not content.strip(),
                        "calls": len(calls), "rejections": rejections, "content": content}
    record["ok"] = all(record[m]["ok"] for m in ("whole", "streamed_3", "streamed_1"))
    results[name] = record
out.write_text(json.dumps({"all_ok": all(r["ok"] for r in results.values()), "cases": results}, indent=1, ensure_ascii=False) + "\n")
print(json.dumps({k: v["ok"] for k, v in results.items()}))
sys.exit(0 if all(r["ok"] for r in results.values()) else 1)
