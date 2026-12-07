"""M5: the same small coding task through Q4's agent (bin/dsq4-acp) under each reasoning profile, each in a fresh copy of
a synthetic two-bug project. Records success (the project's own tests), tool calls, failed calls, elapsed time,
Splash's per-request lines (input, cached, output, tok/s), draft counters and the final answer. Reasoning text is never
stored, only its character count.

    python3 -B scripts/validate/profiles/agent_profiles.py SCRATCH_ROOT OUT_DIR [--task bugfix|feature] [effort ...]
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acp_client import run_session  # noqa: E402
from m3_agent_task import LOGS, requests_between, status, tests  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
STATS = '''def median(values):
    """Return the median of a non-empty list of numbers."""
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 0:
        return ordered[middle]
    return ordered[middle]


def moving_average(values, window):
    """The average of every full run of `window` consecutive values, in order."""
    return [sum(values[i:i + window]) / window for i in range(len(values) - window)]
'''
TESTS = '''import unittest

from stats import median, moving_average


class StatsTests(unittest.TestCase):
    def test_median_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_median_even(self):
        self.assertEqual(median([4, 1, 3, 2]), 2.5)

    def test_moving_average(self):
        self.assertEqual(moving_average([1, 2, 3, 4], 2), [1.5, 2.5, 3.5])

    def test_moving_average_single_window(self):
        self.assertEqual(moving_average([5], 1), [5.0])


if __name__ == "__main__":
    unittest.main()
'''


DURATIONS = '''def parse_duration(text: str) -> int:
    """Parse a duration such as "2h", "45m", "1h30m", "90s" or "1h 5m 3s" into whole seconds."""
    raise NotImplementedError
'''
DURATION_TESTS = '''import unittest

from durations import parse_duration


class ParseDurationTests(unittest.TestCase):
    def test_single_units(self):
        self.assertEqual(parse_duration("2h"), 7200)
        self.assertEqual(parse_duration("45m"), 2700)
        self.assertEqual(parse_duration("90s"), 90)

    def test_combined_units(self):
        self.assertEqual(parse_duration("1h30m"), 5400)
        self.assertEqual(parse_duration("1h 5m 3s"), 3903)

    def test_units_must_descend_and_not_repeat(self):
        for text in ("30m1h", "1h1h", "5s5m"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_duration(text)

    def test_invalid(self):
        for text in ("", "   ", "5", "h", "5x", "-3m", "1.5h"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_duration(text)


if __name__ == "__main__":
    unittest.main()
'''
TASKS = {
    "bugfix": ("The tests in this project are failing. Find the bugs, fix them, and verify the tests pass.",
               {"stats.py": STATS, "test_stats.py": TESTS}),
    "feature": ("Implement parse_duration in durations.py so that all the tests pass. Do not change the tests.",
                {"durations.py": DURATIONS, "test_durations.py": DURATION_TESTS}),
}


def project(root, effort, task="bugfix"):
    workspace = Path(root) / (f"m5-agent-{effort}" if task == "bugfix" else f"m5-agent-{task}-{effort}")
    workspace.mkdir(parents=True, exist_ok=False)
    for name, text in TASKS[task][1].items():
        (workspace / name).write_text(text)
    return workspace.resolve()


def main(root, out, efforts, task="bugfix"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    summary = {}
    for effort in efforts:
        workspace = project(root, effort, task)
        before_tests, before = tests(workspace), status()
        started = time.time()
        result = run_session(out / effort, [str(REPO / "bin/dsq4-acp"), "--profile", f"qwen4-{effort}"], workspace, [{"text": TASKS[task][0]}], turn_timeout=1200)
        after = status()
        turn = (result.get("turns") or [{}])[0]
        rows = requests_between(log, turn.get("started_at", started), turn.get("ended_at", time.time())) if turn else []
        calls = [{k: c.get(k) for k in ("title", "kind", "status")} for c in turn.get("tool_calls", [])]
        drafted = after["metrics"]["drafted_tokens"] - before["metrics"]["drafted_tokens"]
        accepted = after["metrics"]["accepted_draft_tokens"] - before["metrics"]["accepted_draft_tokens"]
        tps = [r["tok_s"] for r in rows if r["output"] >= 20]
        summary[effort] = {
            "workspace": str(workspace), "session_id": result.get("session_id"), "exception": result.get("exception"),
            "launch_environment": result.get("launch_environment"), "tests_before": before_tests, "tests_after": tests(workspace),
            "stop": turn.get("stop"), "elapsed_s": round(turn.get("elapsed_s", 0), 1), "wall_s": round(time.time() - started, 1),
            "reply": turn.get("reply"), "thought_chars": turn.get("thought_chars"),
            "tool_calls": calls, "tool_call_count": len(calls), "failed_tool_calls": sum(c["status"] == "failed" for c in calls),
            "model_requests": len(rows), "input_tokens": sum(r["input"] for r in rows), "cached_tokens": sum(r["cached"] for r in rows),
            "output_tokens": sum(r["output"] for r in rows), "decode_tok_s_mean": round(sum(tps) / len(tps), 1) if tps else None,
            "drafted": drafted, "accepted": accepted, "acceptance": round(accepted / drafted, 3) if drafted else None,
            "rejected_tool_calls_after": after.get("tool_calls"), "agent_exit": result.get("agent_exit"),
            "descendants_alive_after": result.get("descendants_alive_after"),
            "task": task,
        }
        s = summary[effort]
        print(json.dumps({k: s[k] for k in ("tests_after", "elapsed_s", "tool_call_count", "failed_tool_calls", "model_requests",
                                             "output_tokens", "thought_chars", "decode_tok_s_mean", "acceptance")}, default=str), flush=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    rest = sys.argv[3:]
    chosen = "bugfix"
    if rest[:1] == ["--task"]:
        chosen, rest = rest[1], rest[2:]
    sys.exit(main(sys.argv[1], sys.argv[2], rest or ["off", "low", "high", "xhigh"], chosen))
