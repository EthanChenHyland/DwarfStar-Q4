"""Qwen4's official reference encoder (Qwen/Qwen4-35B-A3B @ 849378c, tiktoken) for each case in cases.json.
Run with Q4's tokenizer environment:  ~/AI/DwarfStar-Q4/Tools/tokenizer-venv/bin/python -I reference_tokens.py OUT.json"""
import os
import pwd
import json
import sys
from pathlib import Path

REF = Path(pwd.getpwuid(os.getuid()).pw_dir) / "AI/DwarfStar-Q4/Sources/qwen4-reference/Qwen--Qwen4-35B-A3B@849378c8db0d4537b7c6731738147378729d8920"
HERE = Path(__file__).resolve().parent


def load():
    """Qwen's own Qwen4Tokenizer and Qwen4ChatEncoder from the pinned local copy, constructed with exactly the arguments
    tokenizer_config.json gives from_pretrained (its added_tokens_decoder as AddedTokens). Loaded as a package so the
    official relative import works; transformers' remote-code loader is not used because its import scan demands
    xgrammar, which the official module imports only inside an optional SGLang hook."""
    import importlib.util
    import types

    from tokenizers import AddedToken

    package = types.ModuleType("qwen4_reference")
    package.__path__ = [str(REF)]
    sys.modules["qwen4_reference"] = package
    for name in ("encoding_qwen4", "tokenization_qwen4"):
        spec = importlib.util.spec_from_file_location(f"qwen4_reference.{name}", REF / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    config = json.loads((REF / "tokenizer_config.json").read_text())
    decoder = {int(k): AddedToken(**{f: v[f] for f in ("content", "single_word", "lstrip", "rstrip", "normalized", "special") if f in v})
               for k, v in config.get("added_tokens_decoder", {}).items()}
    init = {k: config[k] for k in ("additional_special_tokens", "eos_token", "pad_token", "bos_token", "errors", "model_max_length",
                                   "clean_up_tokenization_spaces", "split_special_tokens") if k in config}
    tokenizer = sys.modules["qwen4_reference.tokenization_qwen4"].Qwen4Tokenizer(
        vocab_file=str(REF / "tiktoken.model"), added_tokens_decoder=decoder, **init)
    return tokenizer, sys.modules["qwen4_reference.encoding_qwen4"].Qwen4ChatEncoder(tokenizer)


def main(out):
    data = json.loads((HERE / "cases.json").read_text())
    tokenizer, encoder = load()
    result = {"reference": str(REF), "cases": {}}
    for case in data["cases"]:
        tools = [data["tools"][t] for t in case.get("tools", [])] or None
        options = {"add_generation_prompt": case.get("generation", True), "reasoning_effort": case["effort"], "preserve_thinking": True}
        try:
            tokens = encoder.render_tokens(case["messages"], tools, **options)
            text = encoder.render_string(case["messages"], tools, **options)
            result["cases"][case["id"]] = {"tokens": tokens, "text": text}
        except Exception as error:  # recorded, not hidden
            result["cases"][case["id"]] = {"error": f"{type(error).__name__}: {error}"}
    Path(out).write_text(json.dumps(result) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
