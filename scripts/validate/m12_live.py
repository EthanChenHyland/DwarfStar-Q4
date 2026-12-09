"""M12 live checks through Q4's real agent (bin/dsq4-acp, Oh My Pi, Q4's extension and shell) against the running model.

    python3 -B scripts/validate/m12_live.py OUT_DIR median     # // regression + LOW read/replace/test, follow-up, resume
    python3 -B scripts/validate/m12_live.py OUT_DIR whole [FILE ...] [--profile ID]
                                                             # M11's ~100/300/800-line fixtures rewritten with `write`
    python3 -B scripts/validate/m12_live.py OUT_DIR high       # one tiny HIGH task
    python3 -B scripts/validate/m12_live.py OUT_DIR vision     # M4's code.png attached, through the agent

Workspaces live in <assets>/Scratch/m12-*. Recorded: tool calls (names and whether a write's content ended in a
newline: never reasoning text), refusals in the shell's own log, Splash's per-request input/cached/new tokens and
TTFT, the repetition guard's stop records, and byte-level results. Correctness only: no speed comparison.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "burst"))
from acp_client import run_session  # noqa: E402
from edit_economics import FILES  # noqa: E402
from m3_agent_task import LOGS, requests_between  # noqa: E402

REPO = HERE.parents[1]
SCRATCH = Path.home() / "AI/DwarfStar-Q4/Scratch"
GUARD = Path.home() / "Library/Application Support/DwarfStar-Q4/instances/qwen4/state/output-guard.jsonl"
STATS = '''"""Small statistics helpers."""


def median(values):
    """The median of a non-empty list of integers, as an integer."""
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle]
'''
TESTS = '''import unittest

from stats import median


class MedianTests(unittest.TestCase):
    def test_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_even(self):
        self.assertEqual(median([4, 1, 3, 2]), 2)
        self.assertEqual(median([10, 20, 30, 41]), 25)


if __name__ == "__main__":
    unittest.main()
'''
MEDIAN_TURNS = [
    "The tests fail (run `python3 -m unittest -q`). Fix median in stats.py so that for an even number of values it "
    "returns the average of the two middle values rounded down, using Python's integer division. Edit only stats.py, "
    "then run the tests.",
    "Add a function mean_floor(values) to stats.py that returns the mean rounded down (integer division), add one test "
    "for it to test_stats.py, and run the tests.",
]
RESUME_TURN = "Without changing any files: what does median([1, 2, 3, 4]) return now? Answer with the number."


def launcher(profile):
    return [str(REPO / "bin/dsq4-acp"), "--profile", profile]


def fresh(name):
    workspace = SCRATCH / name
    shutil.rmtree(workspace, ignore_errors=True)
    workspace.mkdir(parents=True)
    return workspace


def shell_log(workspace):
    """The shell's own receipts: exit codes and Q4 refusals (exit 126) with the refusal kind, never output text."""
    path = workspace / ".dsq4-tooling-logs" / "actions.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    refusals = []
    for row in rows:
        if row.get("exit_code") == 126:
            text = Path(row["log"]).read_text() if Path(row.get("log", "")).exists() else ""
            refusals.append({"kind": "git" if "git push" in text else "outside_or_approval" if text.startswith("Approval") else "other",
                             "command_head": row["command"].splitlines()[0][:80]})
    return {"commands": len(rows), "exit_codes": [r.get("exit_code") for r in rows], "refusals": refusals}


def tools_used(result):
    out = []
    for turn in result.get("turns", []):
        for call in turn.get("tool_calls", []):
            raw = call.get("rawInput") or {}
            row = {"turn": turn["index"], "title": (call.get("title") or "")[:60], "kind": call.get("kind"), "status": call.get("status")}
            if isinstance(raw.get("content"), str):
                row["write_content_ends_with_newline"] = raw["content"].endswith("\n")
                row["write_content_chars"] = len(raw["content"])
                # Oh My Pi reports the bytes it wrote: more than the model's argument means Q4's extension appended the
                # original's trailing line breaks (acp/final-newline.ts).
                wrote = re.search(r"Successfully wrote (\d+) bytes", call.get("result_text") or "")
                if wrote:
                    row["bytes_written"] = int(wrote[1])
                    row["bytes_added_by_q4"] = int(wrote[1]) - len(raw["content"].encode())
            if "old_string" in raw or "oldText" in raw or "edits" in raw:
                row["edit_format"] = "replace"
            out.append(row)
    return out


def served(log, started, ended):
    rows = requests_between(log, started, ended)
    total_in, total_cached = sum(r["input"] for r in rows), sum(r["cached"] for r in rows)
    return {"requests": [{k: r[k] for k in ("request", "input", "cached", "output", "ttft_s")} | {"new": r["input"] - r["cached"]} for r in rows],
            "prefix_reuse": round(total_cached / total_in, 4) if total_in else None,
            "max_ttft_s": max((r["ttft_s"] for r in rows), default=None)}


def guard_lines():
    return len(GUARD.read_text().splitlines()) if GUARD.exists() else 0


def run_python(workspace, *argv):
    done = subprocess.run(["python3", "-B", *argv], cwd=workspace, capture_output=True, text=True, timeout=120)
    return {"exit": done.returncode, "tail": (done.stdout + done.stderr).strip().splitlines()[-1:]}


def median(out):
    workspace = fresh("m12-median")
    (workspace / "stats.py").write_text(STATS)
    (workspace / "test_stats.py").write_text(TESTS)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    guard_before, started = guard_lines(), time.time()
    first = run_session(out / "session", launcher("qwen4-low"), workspace, [{"text": t} for t in MEDIAN_TURNS], turn_timeout=1200,
                        task_id="m12-median")
    resumed = run_session(out / "resume", launcher("qwen4-low"), workspace, [{"text": RESUME_TURN}], turn_timeout=600,
                          task_id="m12-median-resume", load_session=first.get("session_id"))
    ended = time.time()
    check = run_python(workspace, "-c", "from stats import median, mean_floor; print(median([4,1,3,2]), median([10,20,30,41]), "
                                        "median([3,1,2]), mean_floor([1,2,4]), mean_floor([-1,-2]))")
    stats = (workspace / "stats.py").read_bytes()
    summary = {
        "tests": run_python(workspace, "-m", "unittest", "-q"),
        "check": check,
        "uses_integer_division": b"//" in stats,
        "final_newlines": {name: (workspace / name).read_bytes().endswith(b"\n") for name in ("stats.py", "test_stats.py")},
        "changed_files": sorted(p.name for p in workspace.glob("*.py") if p.name not in ("stats.py", "test_stats.py")),
        "tools": tools_used(first) + tools_used(resumed),
        "shell": shell_log(workspace),
        "session_id": first.get("session_id"), "resumed_session_id": resumed.get("session_id"),
        "resumed_same_session": bool(first.get("session_id")) and resumed.get("session_id") == first.get("session_id"),
        "resume_reply": (resumed.get("turns") or [{}])[0].get("reply", "")[:200],
        "exceptions": [first.get("exception"), resumed.get("exception")],
        "permission_requests": first.get("client_permission_requests", 0) + resumed.get("client_permission_requests", 0),
        "wire_limits": sorted({(r.get("max_completion_tokens"), r.get("thinking_token_budget")) for r in first.get("wire", []) + resumed.get("wire", [])}, key=str),
        "guard_stops": guard_lines() - guard_before,
        "served": served(log, started, ended),
        "production_named": any("DwarfStar/" in json.dumps(t) and "DwarfStar-Q4" not in json.dumps(t) for t in tools_used(first)),
    }
    return summary


def whole(out, names=(), profile="qwen4-low"):
    rows = []
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    for name, text in FILES.items():
        if names and name not in names:
            continue
        workspace = fresh(f"m12-whole-{name}")
        path = workspace / f"{name}.py"
        path.write_text(text)
        expected = text.replace("RETRY_LIMIT = 3", "RETRY_LIMIT = 5", 1).encode()
        prompt = (f"Read {name}.py, then rewrite the whole file with the write tool (one write call with the complete new "
                  "content; do not use the edit tool): change RETRY_LIMIT from 3 to 5 and keep every other line exactly as it is.")
        started = time.time()
        result = run_session(out / name, launcher(profile), workspace, [{"text": prompt}], turn_timeout=1800, task_id=f"m12-whole-{name}-{profile}")
        ended = time.time()
        after = path.read_bytes()
        tools = tools_used(result)
        rows.append({
            "file": name, "profile": profile, "lines": len(text.splitlines()), "original_sha256": hashlib.sha256(text.encode()).hexdigest()[:16],
            "exact": after == expected, "ends_with_newline": after.endswith(b"\n"),
            "differs_only_in_target": after.replace(b"RETRY_LIMIT = 5", b"RETRY_LIMIT = 3", 1) == text.encode(),
            "missing_only_final_newline": after + b"\n" == expected,
            "write_calls": [t for t in tools if "write_content_ends_with_newline" in t],
            "edit_calls": [t for t in tools if t.get("edit_format")],
            "other_files": sorted(p.name for p in workspace.iterdir() if p.is_file() and p.name != path.name),
            "exception": result.get("exception"), "served": served(log, started, ended),
        })
        print(json.dumps({k: rows[-1][k] for k in ("file", "lines", "exact", "ends_with_newline", "differs_only_in_target")}
                         | {"writes": [(w["write_content_ends_with_newline"], w["status"]) for w in rows[-1]["write_calls"]]}), flush=True)
    return {"rows": rows, "all_exact": all(r["exact"] for r in rows)}


def high(out):
    workspace = fresh("m12-high")
    result = run_session(out / "session", launcher("qwen4-high"), workspace,
                         [{"text": "Create hello.py that prints the sum of the integers 1 to 10, run it with python3, and tell me the output."}],
                         turn_timeout=900, task_id="m12-high")
    return {"run": run_python(workspace, "hello.py"), "reply": (result.get("turns") or [{}])[0].get("reply", "")[:200],
            "tools": tools_used(result), "efforts_on_wire": result.get("efforts_on_wire"), "exception": result.get("exception"),
            "shell": shell_log(workspace)}


def vision(out):
    workspace = fresh("m12-vision")
    result = run_session(out / "session", launcher("qwen4-low"), workspace,
                         [{"text": "What is the value of TIMEOUT_MS in the attached screenshot? Answer with the number.",
                           "image": str(REPO / "tests/fixtures/vision/code.png")}], turn_timeout=600, task_id="m12-vision")
    reply = (result.get("turns") or [{}])[0].get("reply", "")
    return {"reply": reply[:200], "correct": "4500" in reply, "exception": result.get("exception")}


def main(out, step, *args):
    out = Path(out) / step
    out.mkdir(parents=True, exist_ok=True)
    if step == "whole":
        args = list(args)
        profile = args.pop(args.index("--profile") + 1) if "--profile" in args else "qwen4-low"
        args = [a for a in args if a != "--profile"]
        summary = whole(out, args, profile)
    else:
        summary = {"median": median, "high": high, "vision": vision}[step](out)
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
