"""M13: the normal LOW agent task with telemetry OFF and ON, through Q4's real agent (bin/dsq4-acp, Oh My Pi, Q4's
extension and transport) against the running model.

    PYTHONPATH=src python3 -B scripts/validate/m13/agent_overhead.py OUT_DIR [--reps N]

The task is M12's: fix median() with integer division, then add mean_floor() with a test (two turns, one session).
OFF: DSQ4_TELEMETRY=0 for the agent (no receipts) and nothing reads /status or listens on 8139. ON: the agent sends
its receipts and scripts/validate/m13/probe.py runs the service's telemetry path for the whole session. Each run uses
a fresh workspace in <assets>/Scratch/m13-agent-*. Agent sampling is not greedy, so runs differ in their tokens; the
comparison is per request (Splash's own decode rate, TTFT, acceptance) and the outcome. Recorded: Splash's Done lines,
the probe's receipts (numbers only), tool names, test results, guard stops. No reply or reasoning text.
"""
import json
import os
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import m12_live  # noqa: E402
from acp_client import run_session  # noqa: E402
from m3_agent_task import LOGS  # noqa: E402
from overhead import Probe  # noqa: E402


def one(out, mode, index):
    workspace = m12_live.fresh(f"m13-agent-{mode}-{index}")
    (workspace / "stats.py").write_text(m12_live.STATS)
    (workspace / "test_stats.py").write_text(m12_live.TESTS)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    os.environ["DSQ4_TELEMETRY"] = "0" if mode == "off" else "1"
    guard_before, started = m12_live.guard_lines(), time.time()

    def session():
        return run_session(out / f"{mode}-{index}", m12_live.launcher("qwen4-low"), workspace, [{"text": t} for t in m12_live.MEDIAN_TURNS],
                           turn_timeout=1200, task_id=f"m13-agent-{mode}-{index}-{int(started)}")

    probe = None
    if mode == "on":
        with Probe() as p:
            result = session()
        probe = p.stats
    else:
        result = session()
    ended = time.time()
    served = m12_live.served(log, started, ended)
    rows = m12_live.requests_between(log, started, ended)
    tests = m12_live.run_python(workspace, "-m", "unittest", "-q")
    check = m12_live.run_python(workspace, "-c", "from stats import median, mean_floor; print(median([4,1,3,2]), median([10,20,30,41]), mean_floor([1,2,4]))")
    tools = m12_live.tools_used(result)
    return {
        "mode": mode, "index": index, "wall_s": round(ended - started, 1),
        "tests": tests, "check": check, "correct": tests["exit"] == 0 and check["tail"] == ["2 25 2"],
        "tools": [t["title"].split(" ")[0] if t.get("title") else t.get("kind") for t in tools],
        "edit_formats": sorted({t.get("edit_format") for t in tools if t.get("edit_format")}),
        "failed_tools": sum(1 for t in tools if t.get("status") == "failed"),
        "guard_stops": m12_live.guard_lines() - guard_before,
        "requests": len(rows), "decode_tok_s": [r["tok_s"] for r in rows], "ttft_s": [r["ttft_s"] for r in rows],
        "tok_per_cycle": [r["tok_per_cycle"] for r in rows], "prefix_reuse": served["prefix_reuse"], "max_ttft_s": served["max_ttft_s"],
        "exceptions": [result.get("exception")],
        "probe": None if probe is None else {k: v for k, v in probe.items() if k != "receipts"},
        "receipts": None if probe is None else probe["receipts"],
    }


def main(out_dir, *args):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reps = int(args[args.index("--reps") + 1]) if "--reps" in args else 2
    runs = []
    for i in range(reps):
        for mode in (("off", "on") if i % 2 == 0 else ("on", "off")):
            runs.append(one(out, mode, i))
            (out / "agent-overhead.json").write_text(json.dumps({"runs": runs}, indent=1))
            print(mode, i, runs[-1]["correct"], runs[-1]["wall_s"], flush=True)
    summary = {}
    for mode in ("off", "on"):
        r = [x for x in runs if x["mode"] == mode]
        summary[mode] = {"runs": len(r), "correct": all(x["correct"] for x in r), "guard_stops": sum(x["guard_stops"] for x in r),
                         "failed_tools": sum(x["failed_tools"] for x in r), "median_decode_tok_s": statistics.median([v for x in r for v in x["decode_tok_s"]]),
                         "median_ttft_s": statistics.median([v for x in r for v in x["ttft_s"]]), "median_tok_per_cycle": statistics.median([v for x in r for v in x["tok_per_cycle"]]),
                         "prefix_reuse": [x["prefix_reuse"] for x in r], "wall_s": [x["wall_s"] for x in r], "requests": [x["requests"] for x in r]}
    on_runs = [x for x in runs if x["mode"] == "on"]
    summary["on"]["receipts_vs_requests"] = [(len(x["receipts"] or []), x["requests"]) for x in on_runs]
    summary["on"]["probe_cpu_pct"] = [round(100 * x["probe"]["cpu_s"] / x["probe"]["wall_s"], 2) for x in on_runs]
    summary["delta_pct"] = {"decode_tok_s": round(100 * (summary["off"]["median_decode_tok_s"] - summary["on"]["median_decode_tok_s"]) / summary["off"]["median_decode_tok_s"], 2)}
    (out / "agent-overhead.json").write_text(json.dumps({"summary": summary, "runs": runs}, indent=1))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
