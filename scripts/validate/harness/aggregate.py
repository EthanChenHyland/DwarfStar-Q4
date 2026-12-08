"""M8: aggregate shootout runs (OUT_DIR/<task>-<harness>-<label>/summary.json + run.json) into one comparison.

    python3 -B scripts/validate/harness/aggregate.py OUT_DIR [--by-label] > comparison.json

--by-label (M9) groups runs by harness and label without its repetition number (omp:mlx, omp:iq) instead of harness.
Check keys named info_* are observations, never correctness.

Failed tool calls are normalised across harnesses before they are counted. Oh My Pi marks a shell command with a
non-zero exit as failed; OpenCode marks it completed and puts the exit code in the result. Each call becomes one of:
  edit_rejected     an edit/write the harness refused (format, schema, no unique match, missing file)
  harness_error     any other tool refused or failing for a tool-format reason (malformed call, unknown tool)
  test_failure      a test run that exited non-zero (legitimate while the task is unfinished)
  shell_failure     another shell command that exited non-zero (a wrong assumption: bad path, missing tool)
  policy_denied     a call the harness's policy refused
"""
import json
import re
import statistics
import sys
from pathlib import Path


def exit_code(call):
    text = call.get("result_text") or ""
    match = re.search(r'"exit_code":\s*(-?\d+)', text) or re.match(r"Exit code:\s*(-?\d+)", text)
    if match:
        return int(match.group(1))
    match = re.search(r"exit=(\d+)", text)
    return int(match.group(1)) if match and "echo exit" in json.dumps(call.get("rawInput") or {}) else None


def category(call):
    kind, status, text = call.get("kind"), call.get("status"), (call.get("result_text") or "")
    keys = set((call.get("rawInput") or {}).keys())
    if "Permission denied" in text or "Blocked by configuration policy" in text or "Approval required" in text:
        return "policy_denied"
    if kind == "execute":
        code = exit_code(call)
        failed = status == "failed" or (code not in (None, 0))
        if not failed:
            return None
        return "test_failure" if "unittest" in json.dumps(call.get("rawInput") or {}) else "shell_failure"
    if status != "failed":
        return None
    if kind == "edit" or keys & {"old_string", "oldString", "content"}:
        return "edit_rejected"
    return "harness_error"


def original_files(task):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tasks

    return set(tasks.TASKS[task]["files"])


def run_rows(out: Path):
    rows = []
    for summary_path in sorted(out.glob("*/summary.json")):
        summary = json.loads(summary_path.read_text())
        run = json.loads((summary_path.parent / "run.json").read_text())
        for index, (turn, raw) in enumerate(zip(summary["turns"], run.get("turns", []))):
            categories = [category(c) for c in raw["tool_calls"]]
            existing = original_files(summary["task"])
            writes_existing = sum(1 for c in raw["tool_calls"] if "content" in (c.get("rawInput") or {})
                                  and str((c.get("rawInput") or {}).get("path", "")).split(summary["workspace"] + "/")[-1] in existing)
            requests = turn["request_rows"]
            rows.append({
                "task": summary["task"], "harness": summary["harness"], "label": summary["label"], "turn": index + 1,
                "elapsed_s": turn["elapsed_s"], "tool_calls": turn["tool_calls"], "edit_calls": turn["edit_calls"],
                "write_calls": turn["write_calls"], "replace_edits": turn["replace_edits"], "whole_file_rewrites": writes_existing,
                "edit_rejected": categories.count("edit_rejected"), "harness_error": categories.count("harness_error"),
                "test_failure": categories.count("test_failure"), "shell_failure": categories.count("shell_failure"),
                "policy_denied": categories.count("policy_denied"),
                "edit_failure_texts": [(c.get("result_text") or "")[:160] for c, k in zip(raw["tool_calls"], categories) if k == "edit_rejected"],
                "test_runs": turn["test_runs"], "reads": turn["reads"], "repeated_reads": turn["repeated_reads"],
                "repeated_edit_targets": turn["repeated_edit_targets"],
                "requests": turn["requests"], "input_tokens": turn["input_tokens"], "cached_tokens": turn["cached_tokens"],
                "new_tokens": turn["input_tokens"] - turn["cached_tokens"], "output_tokens": turn["output_tokens"],
                "thought_chars": turn["thought_chars"],
                "first_request_input": requests[0]["input"] if requests else None,
                "first_request_cached": requests[0]["cached"] if requests else None,
                "ttft_s": [r["ttft_s"] for r in requests], "decode_tok_s": [r["tok_s"] for r in requests if r["output"] >= 40],
                "tok_per_cycle": [r["tok_per_cycle"] for r in requests if r["output"] >= 40],
                "after_turn": turn.get("after_turn"),
            })
    return rows


def run_outcomes(out: Path):
    rows = []
    for summary_path in sorted(out.glob("*/summary.json")):
        s = json.loads(summary_path.read_text())
        checks = {k: v for check in s["hidden_checks"] for k, v in check.items()}
        rows.append({"task": s["task"], "harness": s["harness"], "label": s["label"], "exception": s["exception"],
                     "wall_s": s["wall_s"], "tests_ok": s["tests_after"]["returncode"] == 0,
                     "original_tests_ok": s["original_tests"]["returncode"] == 0,
                     "hidden_ok": all(v is True for k, v in checks.items() if not k.startswith("info_")) if checks else None,
                     "hidden_failed": sorted(k for k, v in checks.items() if v is not True and not k.startswith("info_")),
                     "hidden_info": {k: v for k, v in checks.items() if k.startswith("info_")},
                     "outside_task": s["outside_task"], "compile_errors": s["diff"]["compile_errors"],
                     "changed": s["diff"]["changed"], "new_files": s["diff"]["new_files"],
                     "acceptance": s["acceptance"], "resources": s["resources"], "agent_exit": s["agent_exit"],
                     "descendants_alive_after": s["descendants_alive_after"]})
    return rows


def median(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 2) if values else None


def by_harness(row):
    return row["harness"]


def by_label(row):
    """M9: the harness and the label without its repetition number (omp:mlx for omp/mlx2), so targets group apart."""
    return f"{row['harness']}:{row['label'].rstrip('0123456789')}"


def compare(out: Path, group=by_harness):
    turns, runs = run_rows(out), run_outcomes(out)
    table = {}
    for harness in sorted({group(r) for r in runs}):
        mine = [r for r in turns if group(r) == harness]
        outcomes = [r for r in runs if group(r) == harness]
        total = lambda key: sum(r[key] for r in mine)  # noqa: E731
        table[harness] = {
            "runs": len(outcomes), "turns": len(mine),
            "correct_runs": sum(r["original_tests_ok"] and r["hidden_ok"] is not False and not r["outside_task"] for r in outcomes),
            "elapsed_s_total": round(total("elapsed_s"), 1), "tool_calls": total("tool_calls"), "edit_calls": total("edit_calls"),
            "write_calls": total("write_calls"), "whole_file_rewrites": total("whole_file_rewrites"), "edit_rejected": total("edit_rejected"), "harness_error": total("harness_error"),
            "test_failure": total("test_failure"), "shell_failure": total("shell_failure"), "policy_denied": total("policy_denied"),
            "test_runs": total("test_runs"), "repeated_reads": total("repeated_reads"), "repeated_edit_targets": total("repeated_edit_targets"),
            "requests": total("requests"), "input_tokens": total("input_tokens"), "cached_tokens": total("cached_tokens"),
            "new_tokens": total("new_tokens"), "output_tokens": total("output_tokens"), "thought_chars": total("thought_chars"),
            "prefix_reuse": round(total("cached_tokens") / total("input_tokens"), 3) if total("input_tokens") else None,
            "ttft_s_median": median([t for r in mine for t in r["ttft_s"]]),
            "decode_tok_s_median": median([t for r in mine for t in r["decode_tok_s"]]),
            "tok_per_cycle_median": median([t for r in mine for t in r["tok_per_cycle"]]),
            "acceptance_median": median([r["acceptance"] for r in outcomes]),
            "peak_rss_mib_median": median([(r["resources"] or {}).get("peak_rss_mib") for r in outcomes]),
            "mean_cpu_pct_median": median([(r["resources"] or {}).get("mean_cpu_pct") for r in outcomes]),
        }
    return {"by_harness": table, "runs": runs, "turns": turns}


if __name__ == "__main__":
    print(json.dumps(compare(Path(sys.argv[1]), by_label if "--by-label" in sys.argv else by_harness), indent=1))
