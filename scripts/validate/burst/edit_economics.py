"""M11 step 8: the economics of one small edit made with Q4's replace tool versus a whole-file rewrite, directly
against the canonical Q4 Splash on 127.0.0.1:8130 (MLX target, DFlash2, its own prompt lookup; nothing patched).

    python3 -B scripts/validate/burst/edit_economics.py OUT_DIR [REPS]

Three deterministic Python modules (about 100, 300 and 800 lines) each need the same one-line change (a constant).
Each request carries the file as a tool result already in the conversation, as OMP's read leaves it, and either an
`edit` tool (path, old_string, new_string: replace's arguments) or a `write` tool (path, content), with the agent's own
LOW settings and limits, greedy. Recorded per request: output and reasoning tokens, Splash's TTFT, decode tok/s and
tokens per cycle, wall time, whether the tool call applies and yields exactly the expected file, and a follow-up
request's cached and new tokens with the call in history (the context the edit adds and what the next turn reuses).
"""
import hashlib
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8130"
MODEL = "qwen4-35b-a3b"
LOW = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
       "max_completion_tokens": 32768, "thinking_token_budget": 24576}
LOGS = Path.home() / "Library/Logs/DwarfStar-Q4/qwen4"
DONE = re.compile(r"^(\d\d:\d\d:\d\d) Done · request (\d+) · input ([\d,]+) · cached ([\d,]+)(?: · deduplicated [\d,]+)? · output ([\d,]+)"
                  r"(?: · tools (\S+))? · TTFT ([\d.]+)s · ([\d.]+) tok/s · ([\d.]+) tok/cycle")
EDIT = {"type": "function", "function": {"name": "edit", "description": "Replace exactly one occurrence of old_string in the file with new_string.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "old_string": {"type": "string"}, "new_string": {"type": "string"}},
                       "required": ["path", "old_string", "new_string"]}}}
WRITE = {"type": "function", "function": {"name": "write", "description": "Write the complete content of a file, replacing it.",
         "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                        "required": ["path", "content"]}}}


def module(functions: int, seed: int) -> str:
    """A deterministic module: a constant near the middle, then `functions` small numeric functions (about 7 lines each)."""
    lines = ['"""Synthetic module for the M11 edit-economics test."""', "", "import math", ""]
    middle = functions // 2
    for i in range(functions):
        if i == middle:
            lines += ["", "RETRY_LIMIT = 3", ""]
        a, b = (seed * 31 + i * 17) % 97 + 1, (seed * 7 + i * 13) % 89 + 2
        lines += [f"def metric_{i:03d}(values):", f'    """Weighted score number {i} of a list of numbers."""', "    total = 0",
                  "    for index, value in enumerate(values):", f"        total += (value * {a} + index) % {b}",
                  f"    return math.floor(total / max(len(values), 1)) + {i}", ""]
    return "\n".join(lines) + "\n"


FILES = {"small": module(13, 1), "medium": module(42, 2), "large": module(114, 3)}


def http(body, timeout=1800):
    request = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def last_done(log: Path, after: int):
    rows = [m for m in (DONE.match(line) for line in log.read_text(errors="replace").splitlines()) if m and int(m[2]) > after]
    if not rows:
        return None
    m = rows[-1]
    return {"request": int(m[2]), "input": int(m[3].replace(",", "")), "cached": int(m[4].replace(",", "")),
            "output": int(m[5].replace(",", "")), "ttft_s": float(m[7]), "tok_s": float(m[8]), "tok_per_cycle": float(m[9])}


def latest(log: Path) -> int:
    found = [int(m[2]) for m in (DONE.match(l) for l in log.read_text(errors="replace").splitlines()) if m]
    return max(found) if found else 0


def conversation(name: str, text: str, tool: dict):
    path = f"src/{name}.py"
    numbered = "\n".join(f"{i + 1}:{line}" for i, line in enumerate(text.splitlines()))  # as OMP's read shows a file
    ask = (f"In {path}, change RETRY_LIMIT from 3 to 5. Change nothing else. "
           + ("Use the edit tool." if tool is EDIT else "Use the write tool with the complete updated file content."))
    return path, [
        {"role": "system", "content": "You are a careful coding agent. Make exactly the change asked."},
        {"role": "user", "content": f"Please look at {path}."},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call_read", "type": "function",
                                                               "function": {"name": "read", "arguments": json.dumps({"path": path})}}]},
        {"role": "tool", "tool_call_id": "call_read", "content": numbered},
        {"role": "user", "content": ask},
    ]


def apply(text: str, tool: str, args: dict):
    if tool == "edit":
        old, new = args.get("old_string", ""), args.get("new_string", "")
        return text.replace(old, new, 1) if old and text.count(old) == 1 else None
    return args.get("content")


def run(name: str, text: str, tool: dict, log: Path, label: str) -> dict:
    path, messages = conversation(name, text, tool)
    before = latest(log)
    started = time.monotonic()
    reply = http({"model": MODEL, "temperature": 0, "messages": messages, "tools": [tool], **LOW})
    wall = time.monotonic() - started
    served = last_done(log, before)
    message = reply["choices"][0]["message"]
    calls = message.get("tool_calls") or []
    args = json.loads(calls[0]["function"]["arguments"]) if calls else {}
    result = apply(text, calls[0]["function"]["name"], args) if calls else None
    expected = text.replace("RETRY_LIMIT = 3", "RETRY_LIMIT = 5", 1)
    # the next turn: the call and its result in history, then a short question
    follow = messages + [{"role": "assistant", "content": message.get("content"), "reasoning_content": message.get("reasoning_content"),
                          "tool_calls": calls},
                         {"role": "tool", "tool_call_id": calls[0]["id"] if calls else "x", "content": "ok"},
                         {"role": "user", "content": "What is RETRY_LIMIT now? Answer with the number only."}]
    before2 = latest(log)
    reply2 = http({"model": MODEL, "temperature": 0, "messages": follow, "tools": [tool], **LOW})
    served2 = last_done(log, before2)
    usage = reply.get("usage") or {}
    return {"file": name, "lines": len(text.splitlines()), "tool": tool["function"]["name"], "label": label,
            "called": bool(calls), "correct": result == expected,
            # OMP's numbered read view does not show a file's final newline; a rewrite then tends to drop it
            "correct_but_final_newline": result is not None and result != expected and result.rstrip("\n") == expected.rstrip("\n"),
            "result_sha256": hashlib.sha256(result.encode()).hexdigest()[:16] if result else None,
            "output_tokens": usage.get("completion_tokens"), "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            "argument_chars": len(calls[0]["function"]["arguments"]) if calls else 0, "wall_s": round(wall, 2), "splash": served,
            "decode_s": round(served["output"] / served["tok_s"], 2) if served and served["tok_s"] else None,
            "follow_up": {"answer": (reply2["choices"][0]["message"].get("content") or "").strip()[:20], "splash": served2}}


def main(out: Path, reps: int) -> int:
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    rows = []
    for rep in range(1, reps + 1):
        for name, text in FILES.items():
            for tool in (EDIT, WRITE):
                row = run(name, text, tool, log, f"r{rep}")
                rows.append(row)
                print(json.dumps({k: row[k] for k in ("file", "lines", "tool", "label", "correct", "correct_but_final_newline", "output_tokens", "wall_s", "decode_s")}
                                 | {"tok_s": (row["splash"] or {}).get("tok_s"), "tok_per_cycle": (row["splash"] or {}).get("tok_per_cycle"),
                                    "follow_new": ((row["follow_up"]["splash"] or {}).get("input", 0) - (row["follow_up"]["splash"] or {}).get("cached", 0))}),
                      flush=True)
    (out / "edit-economics.json").write_text(json.dumps({"files": {k: {"lines": len(v.splitlines()), "sha256": hashlib.sha256(v.encode()).hexdigest()[:16]}
                                                                   for k, v in FILES.items()}, "rows": rows}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 2))
