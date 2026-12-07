"""M7 edit-tool A/B: the same synthetic project and LOW profile, once per edit mode, through Q4's own agent.

    python3 -B scripts/validate/guard/edit_ab.py SCRATCH_ROOT OUT_DIR PROJECT LABEL MODE [MODE ...]

Each run works in a fresh copy of the project (Scratch/m7-<project>-<mode>-<label>) with the agent's edit tool pinned
through DSQ4_EDIT_MODE_TEST. Per turn: the project's own tests, every tool call's kind and status, edit calls and
rejected edits, elapsed time, model requests and output tokens (Splash's own lines), wire receipts (max_tokens and
thinking_token_budget actually sent) and repetition-guard stops. After the run: which files changed, by how many lines,
whether every file still compiles, and whether any file outside the task changed. Never reasoning text.
"""
import difflib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "perf"))
import projects  # noqa: E402
from acp_client import run_session  # noqa: E402
from agent_perf import tests  # noqa: E402
from m3_agent_task import LOGS, requests_between  # noqa: E402

REPO = HERE.parents[2]
# Files each task may change: the package files the bugs or the feature live in, and (inventory turn 2) the tests the
# feature asks for. A change anywhere else is a change outside the task.
PROJECTS = {"inventory": (projects.INVENTORY, projects.INVENTORY_TURNS,
                          {"inventory/pricing.py", "inventory/orders.py", "tests/test_pricing.py", "tests/test_orders.py"}),
            "ledger": (projects.LEDGER, projects.LEDGER_TURNS, {"ledger/events.py", "ledger/store.py", "ledger/state.py",
                                                               "ledger/snapshots.py", "ledger/service.py"})}


def changes(original: dict, workspace: Path) -> dict:
    rows, compile_errors = {}, []
    for rel, text in original.items():
        path = workspace / rel
        now = path.read_text() if path.is_file() else None
        if now != text:
            diff = list(difflib.unified_diff(text.splitlines(), (now or "").splitlines(), lineterm="", n=0))
            rows[rel] = {"added": sum(1 for d in diff if d.startswith("+") and not d.startswith("+++")),
                         "removed": sum(1 for d in diff if d.startswith("-") and not d.startswith("---")), "deleted": now is None}
        if now is not None and rel.endswith(".py"):
            try:
                compile(now, rel, "exec")
            except SyntaxError:
                compile_errors.append(rel)
    new = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*.py") if str(p.relative_to(workspace)) not in original
                 and not any(part.startswith((".omp", ".dsq4", "__pycache__")) for part in p.relative_to(workspace).parts))
    return {"changed": rows, "new_files": new, "compile_errors": compile_errors}


def main(root, out, project, label, modes):
    files, turns, allowed = PROJECTS[project]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    guard_log = Path(os.environ["DSQ4_INSTANCE_ROOT"]) / "state" / "output-guard.jsonl"
    summary = {}
    for mode in modes:
        name = f"m7-{project}-{mode}-{label}"
        workspace = Path(root) / name
        workspace.mkdir(parents=True, exist_ok=False)
        for rel, text in files.items():
            (workspace / rel).parent.mkdir(parents=True, exist_ok=True)
            (workspace / rel).write_text(text)
        workspace = workspace.resolve()
        guard_before = len(guard_log.read_text().splitlines()) if guard_log.is_file() else 0
        before_tests = tests(workspace)
        rows = []
        result = run_session(out / name, [str(REPO / "bin/dsq4-acp"), "--profile", "qwen4-low"], workspace,
                             [{"text": t} for t in turns], turn_timeout=1800,
                             extra_env={"DSQ4_EDIT_MODE_TEST": mode})  # acp_client starts the launcher with a clean env
        for index, turn in enumerate(result.get("turns", [])):
            requests = requests_between(log, turn["started_at"], turn["ended_at"])
            calls = [{k: c.get(k) for k in ("title", "kind", "status")} for c in turn["tool_calls"]]
            edits = [c for c in calls if c["kind"] == "edit"]
            shapes = sorted({",".join(sorted((c.get("rawInput") or {}).keys())) for c in turn["tool_calls"] if c.get("kind") == "edit"})
            rows.append({"turn": index + 1, "stop": turn["stop"].get("stopReason"), "elapsed_s": round(turn["elapsed_s"], 1),
                         "tool_calls": len(calls), "failed_tool_calls": sum(c["status"] == "failed" for c in calls),
                         "edit_calls": len(edits), "rejected_edits": sum(c["status"] == "failed" for c in edits),
                         "requests": len(requests), "output_tokens": sum(r["output"] for r in requests),
                         "max_request_output": max((r["output"] for r in requests), default=0), "thought_chars": turn["thought_chars"],
                         "reply_chars": len(turn.get("reply") or ""), "edit_argument_shapes": shapes})
        wire = result.get("wire") or []
        diff = changes(files, workspace)
        guard_after = len(guard_log.read_text().splitlines()) if guard_log.is_file() else 0
        summary[mode] = {"project": project, "label": label, "workspace": name, "exception": result.get("exception"),
                         "tests_before": before_tests, "tests_after": tests(workspace), "turns": rows,
                         "total": {k: sum(r[k] for r in rows) for k in ("elapsed_s", "tool_calls", "edit_calls", "rejected_edits", "output_tokens")},
                         "diff": diff, "outside_task": sorted(set(diff["changed"]) - allowed),
                         "wire": {"requests": len(wire), "max_tokens": sorted({w.get("max_completion_tokens") or w.get("max_tokens") for w in wire}, key=str),
                                  "thinking_token_budget": sorted({w.get("thinking_token_budget") for w in wire}, key=str)},
                         "guard_stops": guard_after - guard_before, "agent_exit": result.get("agent_exit"),
                         "descendants_alive_after": result.get("descendants_alive_after")}
        print(json.dumps({"mode": mode, "tests": summary[mode]["tests_after"]["summary"], **summary[mode]["total"],
                          "changed": summary[mode]["diff"]["changed"], "outside_task": summary[mode]["outside_task"],
                          "compile_errors": diff["compile_errors"],
                          "wire": summary[mode]["wire"], "guard_stops": summary[mode]["guard_stops"]}), flush=True)
    (out / f"{project}-{label}.json").write_text(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]))
