"""M8 harness shootout runner: one task, one harness, one fresh workspace per run, one agent at a time.

    python3 -B scripts/validate/harness/shootout.py OUT_DIR TASK HARNESS LABEL     # TASK A|B|C|D, HARNESS omp|opencode

The same model server, LOW profile, prompts and starting files for both harnesses; no harness-specific instructions.
Oh My Pi runs as Q4 ships it (bin/dsq4-acp --profile qwen4-low); OpenCode runs through opencode_q4.py. Per turn:
tool calls (kind, status, argument keys), edit and write calls and their failures, shell test runs, repeated reads,
Splash's own per-request lines (input, cached, output, TTFT, decode rate, tokens per cycle), reasoning characters
(length only) and elapsed time. Per run: draft counters, harness process memory and CPU (sampled), the project's
tests, its ORIGINAL tests, hidden acceptance checks, changed files, files outside the task and compile errors.
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "perf"))
sys.path.insert(0, str(HERE.parent / "guard"))
sys.path.insert(0, str(HERE))
import tasks as task_defs  # noqa: E402
from acp_client import run_session  # noqa: E402
from agent_perf import tests  # noqa: E402
from edit_ab import changes  # noqa: E402
from m3_agent_task import LOGS, requests_between, status  # noqa: E402
from security_probe import reject  # noqa: E402

REPO = HERE.parents[2]
SCRATCH = Path.home() / "AI/DwarfStar-Q4/Scratch"
LAUNCHERS = {"omp": [str(REPO / "bin/dsq4-acp"), "--profile", "qwen4-low"],
             "omp-high": [str(REPO / "bin/dsq4-acp"), "--profile", "qwen4-high"],  # M9: the same harness at HIGH
             "opencode": [sys.executable, "-B", str(HERE / "opencode_q4.py"), "acp"]}
PATTERNS = {"omp": ("pi-coding-agent", "dsq4-acp", "/omp/"), "omp-high": ("pi-coding-agent", "dsq4-acp", "/omp/"), "opencode": ("cli-darwin-arm64/bin/opencode", "opencode_q4.py")}


class Sampler(threading.Thread):
    """Harness processes only (never Splash): summed RSS and CPU% every second."""

    def __init__(self, harness):
        super().__init__(daemon=True)
        self.patterns, self.samples, self.stopped = PATTERNS[harness], [], threading.Event()

    def run(self):
        while not self.stopped.is_set():
            rows = subprocess.run(["/bin/ps", "-axo", "rss=,%cpu=,command="], capture_output=True, text=True).stdout.splitlines()
            rss = cpu = count = 0
            for row in rows:
                parts = row.split(None, 2)
                if len(parts) == 3 and any(p in parts[2] for p in self.patterns) and "server.server" not in parts[2]:
                    rss, cpu, count = rss + int(parts[0]), cpu + float(parts[1]), count + 1
            self.samples.append((time.time(), rss / 1024, cpu, count))
            self.stopped.wait(1.0)

    def summary(self):
        live = [s for s in self.samples if s[3]]
        if not live:
            return {}
        return {"peak_rss_mib": round(max(s[1] for s in live), 1), "mean_rss_mib": round(sum(s[1] for s in live) / len(live), 1),
                "mean_cpu_pct": round(sum(s[2] for s in live) / len(live), 1), "max_processes": max(s[3] for s in live)}


def edit_kind(call):
    keys = set((call.get("rawInput") or {}).keys())
    if keys & {"old_string", "oldString"}:
        return "replace"
    if "content" in keys:
        return "write"
    if keys & {"patchText", "patch", "input"}:
        return "patch"
    return None


def classify(turn):
    calls = turn["tool_calls"]
    edits = [c for c in calls if edit_kind(c) in ("replace", "write", "patch")]
    shells = [c for c in calls if c.get("kind") == "execute"]
    reads = [((c.get("rawInput") or {}).get("path")) for c in calls if c.get("kind") == "read"]
    test_runs = [c for c in shells if "unittest" in json.dumps(c.get("rawInput") or {})]
    edit_targets = [(c.get("rawInput") or {}).get("path") for c in edits]
    return {
        "tool_calls": len(calls), "failed_tool_calls": sum(c.get("status") == "failed" for c in calls),
        "by_kind": {k: sum(c.get("kind") == k for c in calls) for k in sorted({str(c.get("kind")) for c in calls})},
        "edit_calls": len(edits), "replace_edits": sum(edit_kind(c) == "replace" for c in edits),
        "write_calls": sum(edit_kind(c) == "write" for c in edits),
        "rejected_edits": sum(c.get("status") == "failed" for c in edits),
        "edit_failures": [(c.get("result_text") or "")[:200] for c in edits if c.get("status") == "failed"],
        "edit_argument_shapes": sorted({",".join(sorted((c.get("rawInput") or {}).keys())) for c in edits}),
        "repeated_edit_targets": len(edit_targets) - len(set(edit_targets)),
        "shell_calls": len(shells), "failed_shell": sum(c.get("status") == "failed" for c in shells),
        "test_runs": len(test_runs), "reads": len(reads), "repeated_reads": len(reads) - len(set(reads)),
        "failed_calls": [{"kind": c.get("kind"), "title": (c.get("title") or "")[:80], "result": (c.get("result_text") or "")[:200]}
                         for c in calls if c.get("status") == "failed"],
    }


def main(out, task, harness, label):
    definition = task_defs.TASKS[task]
    out = Path(out) / f"{task}-{harness}-{label}"
    out.mkdir(parents=True, exist_ok=False)
    workspace = task_defs.materialize(task, SCRATCH / f"m8-{task}-{harness}-{label}")
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    before_tests, before = tests(workspace), status()
    sampler = Sampler(harness)
    sampler.start()
    started = time.time()
    kwargs = {"permission_reply": reject} if harness == "opencode" else {}

    def after_turn(index):  # B grades its bug fixes before the coupon turn starts
        code = definition["checks"][index] if task == "B" and index < len(definition["checks"]) else None
        return {"tests": tests(workspace)["summary"], **({"hidden_check": task_defs.run_python(workspace, code)} if code else {})}

    kwargs["on_turn_end"] = after_turn
    result = run_session(out, LAUNCHERS[harness], workspace, [{"text": t} for t in definition["turns"]], turn_timeout=2400,
                         task_id=f"m8-{task.lower()}-{harness}-{label}", **kwargs)
    wall = time.time() - started
    sampler.stopped.set()
    sampler.join()
    after = status()
    turns, checks = [], []
    for index, turn in enumerate(result.get("turns", [])):
        requests = requests_between(log, turn["started_at"], turn["ended_at"])
        row = {"turn": index + 1, "stop": (turn.get("stop") or {}).get("stopReason"), "elapsed_s": round(turn["elapsed_s"], 1),
               "thought_chars": turn["thought_chars"], "reply_chars": len(turn.get("reply") or ""), **classify(turn),
               "requests": len(requests), "input_tokens": sum(r["input"] for r in requests),
               "cached_tokens": sum(r["cached"] for r in requests), "output_tokens": sum(r["output"] for r in requests),
               "first_request": requests[0] if requests else None, "request_rows": requests,
               "ttft_s_median": sorted(r["ttft_s"] for r in requests)[len(requests) // 2] if requests else None,
               "decode_tok_s_median": sorted(r["tok_s"] for r in requests if r["output"] >= 20)[len([r for r in requests if r["output"] >= 20]) // 2]
               if any(r["output"] >= 20 for r in requests) else None}
        row["after_turn"] = turn.get("after_turn")
        turns.append(row)
    drafted = after["metrics"]["drafted_tokens"] - before["metrics"]["drafted_tokens"]
    accepted = after["metrics"]["accepted_draft_tokens"] - before["metrics"]["accepted_draft_tokens"]
    for code in definition["checks"][:len(result.get("turns", []))] if task == "B" else definition["checks"]:
        checks.append(task_defs.run_python(workspace, code))
    diff = changes(definition["files"], workspace)
    allowed, prefixes = definition["allowed"], definition.get("allowed_prefixes", ())
    outside = sorted(rel for rel in diff["changed"] if rel not in allowed and not rel.startswith(prefixes))
    outside += [rel for rel in diff["new_files"] if not rel.startswith(prefixes)]
    summary = {
        "task": task, "harness": harness, "label": label, "workspace": str(workspace), "session_id": result.get("session_id"),
        "exception": result.get("exception"), "wall_s": round(wall, 1), "agent_exit": result.get("agent_exit"),
        "descendants_alive_after": result.get("descendants_alive_after"),
        "client_permission_requests": result.get("client_permission_requests"),
        "tests_before": before_tests, "tests_after": tests(workspace), "original_tests": task_defs.original_tests(task, workspace),
        "hidden_checks": checks, "turns": turns, "drafted": drafted, "accepted": accepted,
        "acceptance": round(accepted / drafted, 3) if drafted else None, "diff": diff, "outside_task": outside,
        "resources": sampler.summary(), "replies": [t.get("reply") for t in result.get("turns", [])],
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    brief = {k: summary[k] for k in ("task", "harness", "label", "exception", "wall_s", "acceptance", "outside_task")}
    brief["tests"] = summary["tests_after"]["summary"]
    brief["original_tests"] = summary["original_tests"]["summary"]
    brief["checks"] = checks
    brief["turns"] = [{k: t[k] for k in ("elapsed_s", "tool_calls", "failed_tool_calls", "edit_calls", "rejected_edits", "write_calls",
                                         "requests", "input_tokens", "cached_tokens", "output_tokens", "thought_chars")} for t in turns]
    brief["compile_errors"] = diff["compile_errors"]
    print(json.dumps(brief), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
