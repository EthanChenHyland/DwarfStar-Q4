"""M9: the agent tasks against whichever target Q4's Splash serves, through Q4's unchanged Oh My Pi harness.

    python3 -B scripts/validate/quant/agents.py OUT_DIR TARGET [REPS]       TARGET names the runs (mlx or iq3), REPS 3

Each repetition runs, in this order, a fresh copy of:
  B  M6's inventory (two bug fixes, then the SAVE5 coupon follow-up)        M9's Task A
  C  the hard ledger (three root causes)                                   M9's Task B
  E  the M9 holdout, room bookings (two bugs, a report bug, free_slots)    M9's Task C
at LOW (qwen4-low), then one holdout run at HIGH (qwen4-high). Runs go through harness/shootout.py, unchanged, so
every run records the same request rows, edits, tool calls, hidden checks and resources as M8's. The Q4 repetition
guard's stops (output-guard.jsonl) are counted before and after.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1] / "harness"
GUARD_LOG = Path.home() / "Library/Application Support/DwarfStar-Q4/instances/qwen4/state/output-guard.jsonl"
TASKS = ("B", "C", "E")


def guard_lines() -> int:
    return len(GUARD_LOG.read_text().splitlines()) if GUARD_LOG.is_file() else 0


def run(out: Path, task: str, harness: str, label: str) -> dict:
    started = time.monotonic()
    result = subprocess.run([sys.executable, "-B", str(HARNESS / "shootout.py"), str(out), task, harness, label],
                            capture_output=True, text=True)
    return {"task": task, "harness": harness, "label": label, "returncode": result.returncode,
            "seconds": round(time.monotonic() - started, 1), "brief": result.stdout.strip()[-600:], "stderr": result.stderr.strip()[-600:]}


def main(out: Path, target: str, reps: int) -> int:
    out.mkdir(parents=True, exist_ok=True)
    log = {"target": target, "guard_before": guard_lines(), "runs": []}
    plan = [(task, "omp", f"{target}{rep}") for rep in range(1, reps + 1) for task in TASKS] + [("E", "omp-high", f"{target}1")]
    for task, harness, label in plan:
        log["runs"].append(run(out, task, harness, label))
        print(json.dumps({k: log["runs"][-1][k] for k in ("task", "harness", "label", "returncode", "seconds")}), flush=True)
        log["guard_after"] = guard_lines()
        (out / f"agents-{target}.json").write_text(json.dumps(log, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    sys.exit(main(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3))
