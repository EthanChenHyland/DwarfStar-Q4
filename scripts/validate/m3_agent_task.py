"""M3: the first real Q4 agent session on a scratch project, through Q4's own launcher (bin/dsq4-acp) and Oh My Pi copy.

    python3 -B scripts/validate/m3_agent_task.py WORKSPACE OUT_DIR

Runs two turns in ONE ACP session (fix the failing tests; then add a mixed-capitalization test), records the ACP
updates, the tool calls and their inputs, Splash's own per-request lines (input, cached, output, tok/s) for each turn,
/status deltas (drafted/accepted tokens, reasoning tokens where reported), and the project's tests before and after.
Private reasoning text is never written to the summary (only counts).
"""
import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acp_client import run_session  # noqa: E402
from target import BASE, ID, LOGS  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)

REPO = Path(__file__).resolve().parents[2]
TURNS = [
    {"text": "The tests in this project are failing. Find the bug, fix it, and verify the tests pass."},
    {"text": "Add one edge-case test for mixed capitalization and make sure everything still passes."},
]
DONE = re.compile(r"^(\d\d:\d\d:\d\d) Done · request (\d+) · input ([\d,]+) · cached ([\d,]+)(?: · deduplicated [\d,]+)? · output ([\d,]+)(?: · tools (\S+))? · TTFT ([\d.]+)s · ([\d.]+) tok/s · ([\d.]+) tok/cycle")


def status():
    with urllib.request.urlopen(BASE + "/status", timeout=10) as response:
        return json.load(response)


def tests(workspace):
    result = subprocess.run(["/usr/bin/python3", "-B", "-m", "unittest", "-v"], cwd=workspace, capture_output=True, text=True, timeout=120)
    return {"returncode": result.returncode, "summary": [line for line in result.stderr.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]}


def requests_between(log, start, end):
    day = datetime.fromtimestamp(start).date()
    rows = []
    for line in log.read_text().splitlines():
        match = DONE.match(line)
        if not match:
            continue
        stamp = datetime.combine(day, datetime.strptime(match[1], "%H:%M:%S").time()).timestamp()
        if start - 1 <= stamp <= end + 1:
            rows.append({"request": int(match[2]), "input": int(match[3].replace(",", "")), "cached": int(match[4].replace(",", "")), "output": int(match[5].replace(",", "")),
                         "tools": (match[6] or "").strip(), "ttft_s": float(match[7]), "tok_s": float(match[8]), "tok_per_cycle": float(match[9])})
    return rows


def main(workspace, out):
    workspace, out = Path(workspace).resolve(), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    before_tests, before = tests(workspace), status()
    started = time.time()
    result = run_session(out / "acp", [str(REPO / "bin/dsq4-acp"), "--profile", f"{ID}-high"], workspace, TURNS, turn_timeout=900)
    after = status()
    summary = {"workspace": str(workspace), "session_id": result.get("session_id"), "initialize_ok": result.get("initialize_ok"),
               "launch_environment": result.get("launch_environment"), "exception": result.get("exception"),
               "tests_before": before_tests, "tests_after": tests(workspace), "wall_s": round(time.time() - started, 1),
               "agent_exit": result.get("agent_exit"), "descendants_alive_after": result.get("descendants_alive_after"),
               "efforts_on_wire": result.get("efforts_on_wire"), "requests_on_wire": result.get("requests"),
               "client_permission_requests": result.get("client_permission_requests"), "turns": []}
    for turn in result.get("turns", []):
        rows = requests_between(log, turn["started_at"], turn["ended_at"])
        summary["turns"].append({
            "prompt": turn["prompt"], "stop": turn["stop"], "elapsed_s": round(turn["elapsed_s"], 1), "reply": turn["reply"],
            "thought_chars": turn["thought_chars"],
            "tool_calls": [{k: c.get(k) for k in ("title", "kind", "status", "rawInput")} for c in turn["tool_calls"]],
            "model_requests": rows,
            "input_tokens": sum(r["input"] for r in rows), "cached_tokens": sum(r["cached"] for r in rows),
            "output_tokens": sum(r["output"] for r in rows),
            "decode_tok_s_mean": round(sum(r["tok_s"] for r in rows) / len(rows), 1) if rows else None,
        })
    m0, m1 = before.get("metrics", {}), after.get("metrics", {})
    drafted = (m1.get("drafted_tokens") or 0) - (m0.get("drafted_tokens") or 0)
    accepted = (m1.get("accepted_draft_tokens") or 0) - (m0.get("accepted_draft_tokens") or 0)
    summary["splash_deltas"] = {"drafted": drafted, "accepted": accepted, "acceptance": round(accepted / drafted, 3) if drafted else None,
                                "decode_output_tokens": (m1.get("decode_output_tokens") or 0) - (m0.get("decode_output_tokens") or 0),
                                "prefill_input_tokens": (m1.get("prefill_input_tokens") or 0) - (m0.get("prefill_input_tokens") or 0),
                                "rejected_tool_calls_after": after.get("tool_calls")}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1)[:12000])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
