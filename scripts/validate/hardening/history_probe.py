"""M10: trace Oh My Pi's history rewriting against Q4's Splash, one controlled multi-turn session (LOW, qwen4-low).

    python3 -B scripts/validate/hardening/history_probe.py OUT_DIR LABEL [--history default|stable]

The workload is M8's six-turn prefix session (Task A's shop: fix two bugs, then four follow-ups) plus two more turns
that re-read and change the same files, so OMP's per-turn pruning has stale reads to act on. Q4's wire dump records
every request body the agent sends (inside the agent's temp folder, then moved out). Per request this records:
message count, tool-result count and characters, placeholders present (superseded / truncated / elided), the first
message that differs from the previous request and how it changed (role, tool, characters before and after, the
placeholder written: never content), Splash's input, cached and new tokens and TTFT, and the pruning events OMP
stored in its session file (prunedAt). Reasoning text is never recorded; message bodies are reduced to sizes.
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "harness"))
from acp_client import run_session  # noqa: E402
from m3_agent_task import requests_between  # noqa: E402
import tasks  # noqa: E402

SCRATCH = Path.home() / "AI/DwarfStar-Q4/Scratch"
LOGS = Path.home() / "Library/Logs/DwarfStar-Q4/qwen4"
LAUNCHER = [str(HERE.parents[2] / "bin/dsq4-acp"), "--profile", "qwen4-low"]
TURNS = [
    tasks.SHOP_TURNS[0],
    "Add a method Cart.clear() that empties the cart, with a test.",
    "Add a method Cart.count() that returns the total number of items (sum of quantities), with a test.",
    "Make shipping_cents reject negative subtotals with ValueError, with a test.",
    "Add a one-line docstring to every public method in shop/cart.py that lacks one.",
    "Read shop/cart.py and shop/shipping.py again in full and check that every method has a test; add any missing test.",
    "Add a method Cart.has(sku) that returns whether the item is in the cart, with a test, then read shop/cart.py once more to confirm.",
    "Run the whole test suite one last time and summarize, in three bullet points, everything you changed in this session.",
]
PLACEHOLDERS = {"superseded": "[Superseded by a newer read of this file]", "elided": "[Uneventful result elided]",
                "truncated": "[Output truncated - "}


def text_of(message) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def shape(message) -> dict:
    """A message reduced to structure and size: role, tool, characters, placeholder kind. Never its text."""
    body = text_of(message)
    kind = next((name for name, marker in PLACEHOLDERS.items() if body.startswith(marker)), None)
    calls = [c.get("function", {}).get("name") for c in message.get("tool_calls") or []]
    return {"role": message.get("role"), "tool_call_id": message.get("tool_call_id"), "tool_calls": calls or None,
            "chars": len(body), "reasoning_chars": len(message.get("reasoning_content") or ""), "placeholder": kind}


def analyse(dumps: list[Path]) -> list[dict]:
    rows, previous = [], None
    for path in dumps:
        body = json.loads(path.read_text())
        messages = body.get("messages", [])
        tool = [m for m in messages if m.get("role") == "tool"]
        row = {"file": path.name, "messages": len(messages), "tool_results": len(tool),
               "tool_result_chars": sum(len(text_of(m)) for m in tool),
               "total_chars": sum(len(text_of(m)) + len(m.get("reasoning_content") or "") for m in messages),
               "placeholders": {name: sum(1 for m in tool if shape(m)["placeholder"] == name) for name in PLACEHOLDERS}}
        if previous is not None:
            first = next((i for i, (a, b) in enumerate(zip(previous, messages)) if a != b), None)
            if first is None and len(messages) < len(previous):
                first = len(messages)
            row["prefix_intact"] = first is None
            if first is not None:
                before, after = previous[first], messages[first] if first < len(messages) else None
                row["first_changed_message"] = first
                row["changed_from"] = shape(before)
                row["changed_to"] = shape(after) if after is not None else None
                row["same_tool_call_id"] = bool(after) and before.get("tool_call_id") == after.get("tool_call_id")
                row["chars_before_change"] = sum(len(json.dumps(m)) for m in messages[:first])
        previous = messages
        rows.append(row)
    return rows


def pruning_events(workspace: Path) -> list[dict]:
    events = []
    for session in workspace.glob(".omp-dsq4-*-agent/sessions/*/*.jsonl"):
        for line in session.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get("message") or {}
            if message.get("prunedAt") is not None:
                events.append({"entry": entry.get("id"), "role": message.get("role"), "prunedAt": message["prunedAt"],
                               "placeholder": shape({"content": message.get("content")})["placeholder"],
                               "tool": message.get("toolName")})
    return events


def main(out: Path, label: str, policy: str | None) -> int:
    out = Path(out) / label
    workspace = tasks.materialize("A", SCRATCH / f"m10-history-{label}")
    dump = workspace / ".dsq4-qwen4-low-tmp" / "wire"
    dump.mkdir(parents=True)
    env = {"DSQ4_WIRE_DUMP_DIR": str(dump)}
    if policy is not None:
        env["DSQ4_HISTORY_POLICY_TEST"] = policy
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    started = time.time()
    result = run_session(out, LAUNCHER, workspace, [{"text": t} for t in TURNS], turn_timeout=1800, extra_env=env,
                         task_id=f"m10-history-{label}")
    ended = time.time()
    dumps = sorted(dump.glob("request-*.json"), key=lambda p: int(p.name.split("-")[1]))
    rows = analyse(dumps)
    splash = requests_between(log, started, ended)
    for row, served in zip(rows, splash):
        row["splash"] = {k: served[k] for k in ("request", "input", "cached", "output", "ttft_s", "tok_s")}
        row["splash"]["new"] = served["input"] - served["cached"]
    checks = tasks.run_python(workspace, tasks.SHOP_CHECK)
    tests = tasks.original_tests("A", workspace)
    extra = tasks.run_python(workspace, """
import json
from shop.cart import Cart
from shop.shipping import shipping_cents
r = {}
c = Cart(); c.add("pen", 2); c.add("bag", 1)
r["count"] = getattr(c, "count", lambda: None)() == 3
has = getattr(c, "has", None)
r["has"] = has is not None and has("pen") is True and has("notebook") is False
clear = getattr(c, "clear", None)
if clear: clear()
r["clear"] = clear is not None and getattr(c, "count", lambda: None)() == 0
try:
    shipping_cents(-1); r["negative_rejected"] = False
except ValueError:
    r["negative_rejected"] = True
print(json.dumps(r))
""")
    total_in = sum(r["splash"]["input"] for r in rows if "splash" in r)
    total_cached = sum(r["splash"]["cached"] for r in rows if "splash" in r)
    summary = {"label": label, "history_policy": policy, "turns": len(TURNS), "requests": len(rows), "splash_rows": len(splash),
               "exception": result.get("exception"), "wall_s": round(ended - started, 1),
               "tests_original": tests, "shop_check": checks, "follow_up_check": extra,
               "prefix_reuse": round(total_cached / total_in, 4) if total_in else None,
               "new_tokens": total_in - total_cached, "input_tokens": total_in,
               "breaks": [r for r in rows if r.get("prefix_intact") is False],
               "pruning_events": pruning_events(workspace),
               "final_context_chars": rows[-1]["total_chars"] if rows else None,
               "ttft_s": [r["splash"]["ttft_s"] for r in rows if "splash" in r],
               "tool_calls": sum(len(t.get("tool_calls", [])) for t in result.get("turns", []))}
    (out / "requests.json").write_text(json.dumps(rows, indent=1) + "\n")
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    shutil.rmtree(dump)  # full request bodies are never kept: sizes and structure above are the evidence
    print(json.dumps({k: summary[k] for k in ("label", "history_policy", "requests", "prefix_reuse", "new_tokens", "exception",
                                              "wall_s", "shop_check", "follow_up_check")} | {"breaks": len(summary["breaks"]),
                                                                                             "pruned": len(summary["pruning_events"])}))
    return 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    flag = argv.index("--history") if "--history" in argv else None
    chosen = argv[flag + 1] if flag is not None else None
    if flag is not None:
        del argv[flag:flag + 2]
    sys.exit(main(Path(argv[0]), argv[1], chosen))
