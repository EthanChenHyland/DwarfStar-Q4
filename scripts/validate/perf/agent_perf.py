"""M6 agent measurements through Q4's own agent (bin/dsq4-acp), one synthetic project per run (scripts/validate/perf/projects.py).

    python3 -B scripts/validate/perf/agent_perf.py SCRATCH_ROOT OUT_DIR PROJECT PROFILE [PROFILE ...]

Per turn: success (the project's own tests), tool calls and failures, elapsed time, every model request's input, cached
and new tokens, TTFT, decode and tokens per cycle (Splash's own lines), draft counters, device memory before and after,
reasoning characters (never the text) and the final answer. Each profile works in its own fresh copy of the project.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import projects  # noqa: E402
from acp_client import run_session  # noqa: E402
from m3_agent_task import LOGS, requests_between, status  # noqa: E402
from target import ID  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)

REPO = HERE.parents[2]
PROJECTS = {"inventory": (projects.INVENTORY, projects.INVENTORY_TURNS), "ledger": (projects.LEDGER, projects.LEDGER_TURNS)}
G = 2 ** 30


def tests(workspace):
    result = subprocess.run(["/usr/bin/python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=workspace,
                            capture_output=True, text=True, timeout=120)
    return {"returncode": result.returncode, "summary": [l for l in result.stderr.splitlines() if l.startswith(("Ran ", "OK", "FAILED"))]}


def main(root, out, project, profiles):
    files, turns = PROJECTS[project]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    summary = {}
    for profile in profiles:
        workspace = Path(root) / f"m6-{project}-{profile}"
        workspace.mkdir(parents=True, exist_ok=False)
        for rel, text in files.items():
            (workspace / rel).parent.mkdir(parents=True, exist_ok=True)
            (workspace / rel).write_text(text)
        workspace = workspace.resolve()
        before_tests, before = tests(workspace), status()
        result = run_session(out / f"{project}-{profile}", [str(REPO / "bin/dsq4-acp"), "--profile", f"{ID}-{profile}"], workspace,
                             [{"text": t} for t in turns], turn_timeout=1800)
        after = status()
        rows = []
        for turn in result.get("turns", []):
            requests = requests_between(log, turn["started_at"], turn["ended_at"])
            calls = [{k: c.get(k) for k in ("title", "kind", "status")} for c in turn["tool_calls"]]
            rows.append({"prompt": turn["prompt"], "stop": turn["stop"], "elapsed_s": round(turn["elapsed_s"], 1), "reply": turn["reply"],
                         "thought_chars": turn["thought_chars"], "tool_calls": calls, "failed_tool_calls": sum(c["status"] == "failed" for c in calls),
                         "requests": requests, "input_tokens": sum(r["input"] for r in requests), "cached_tokens": sum(r["cached"] for r in requests),
                         "new_tokens": sum(r["input"] - r["cached"] for r in requests), "output_tokens": sum(r["output"] for r in requests)})
        drafted = after["metrics"]["drafted_tokens"] - before["metrics"]["drafted_tokens"]
        accepted = after["metrics"]["accepted_draft_tokens"] - before["metrics"]["accepted_draft_tokens"]
        summary[profile] = {"project": project, "session_id": result.get("session_id"), "exception": result.get("exception"),
                            "tests_before": before_tests, "tests_after": tests(workspace), "turns": rows,
                            "drafted": drafted, "accepted": accepted, "acceptance": round(accepted / drafted, 3) if drafted else None,
                            "device_before_gib": round(before["memory_actual"]["current_bytes"] / G, 2),
                            "device_after_gib": round(after["memory_actual"]["current_bytes"] / G, 2),
                            "device_peak_gib": round(after["memory_actual"]["peak_bytes"] / G, 2),
                            "rejected_tool_calls_after": after.get("tool_calls"), "agent_exit": result.get("agent_exit"),
                            "descendants_alive_after": result.get("descendants_alive_after")}
        s = summary[profile]
        for index, row in enumerate(rows):
            req = row["requests"]
            print(json.dumps({"profile": profile, "turn": index + 1, "tests_after": s["tests_after"]["summary"], "elapsed_s": row["elapsed_s"],
                              "tool_calls": len(row["tool_calls"]), "failed": row["failed_tool_calls"], "requests": len(req),
                              "input": row["input_tokens"], "cached": row["cached_tokens"], "new": row["new_tokens"], "output": row["output_tokens"],
                              "thought_chars": row["thought_chars"], "ttft": [r["ttft_s"] for r in req], "tok_s": [r["tok_s"] for r in req]}), flush=True)
        print(json.dumps({"profile": profile, "acceptance": s["acceptance"], "device": [s["device_before_gib"], s["device_after_gib"]]}), flush=True)
    (out / f"{project}.json").write_text(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]))
