"""The exact prompt tokens Splash 1.7.7-m1's generation path makes for each case in cases.json: its own Frontend
(_prepare_prompt, _render_prompt: quoting, chat template, PromptTokenizer), as count_tokens runs it, over the
prepared Qwen4 tokenizer. Run with the packaged runtime's Python, from the runtime directory:
  <runtime>/python/bin/python3 -I -B splash_tokens.py RUNTIME PREPARED_MODEL_DIR OUT.json"""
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

HERE = Path(__file__).resolve().parent
family = families.named("Qwen4-35B-A3B")
tokenizer = AutoTokenizer.from_pretrained(prepared / "tokenizer", local_files_only=True, trust_remote_code=False)
templates = ChatTemplates(tokenizer, opens_own_message=family.chat_format.opens_own_message)
backend = SimpleNamespace(runtime=SimpleNamespace(capabilities=SimpleNamespace(max_concurrent_requests=1, vision=False, max_context_tokens=131072)))
frontend = Frontend(tokenizer, backend, "mlx-community/Qwen4-35B-A3B-4bit", 600, constraint_factory=None, chat_templates=templates,
                    chat_format=family.chat_format, thinking_codec=None, response_store=None, served_model_names=("qwen4-35b-a3b",))
data = json.loads((HERE / "cases.json").read_text())
result = {"template": templates.describe(), "cases": {}}
for case in data["cases"]:
    body = {"model": "qwen4-35b-a3b", "messages": case["messages"], "reasoning_effort": case["effort"]}
    if case.get("tools"):
        body["tools"] = [data["tools"][t] for t in case["tools"]]
    deadline = time.monotonic() + 60
    try:
        with frontend.preparation(deadline) as without_slot:
            prompt = frontend._prepare_prompt(body, None, deadline=deadline, without_slot=without_slot)
            rendered = frontend._render_prompt(prompt, deadline, 0, check_context=False,
                                               add_generation_prompt=case.get("generation", True))
        result["cases"][case["id"]] = {"tokens": list(rendered.tokens), "text": rendered.text}
    except Exception as error:
        result["cases"][case["id"]] = {"error": f"{type(error).__name__}: {error}"}
out.write_text(json.dumps(result) + "\n")
