"""M7 live checks of the agent's output controls through Q4's own agent (bin/dsq4-acp), each under a strict timeout.

    python3 -B scripts/validate/guard/live_guard.py SCRATCH_ROOT OUT_DIR CASE [CASE ...]

Cases (each in a fresh Scratch/m7-guard-<case> workspace, LOW unless named):
  table      a reply that is legitimately repetitive (a 12x12 multiplication table): the guard must not fire
  bigwrite   a tool call whose arguments are a long, highly repetitive file (1..400, one per line): written whole
  forced     the guard's thresholds lowered for this session only (DSQ4_GUARD_TEST_OVERRIDE) so that ordinary
             reasoning trips it once (test_trip_limit 1): proves the stop, the runtime-side cancel, the record, and
             that the one continuation finishes the task
  exhausted  thresholds so low that the continuation trips too: the turn must end with the guard's clear reason
Records per case: the turn's stop reason, tool calls, reply length, the guard's recorded stops (scalars), the wire
receipts (max_tokens, thinking_token_budget) and Splash's request lines. Never reasoning text.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from acp_client import run_session  # noqa: E402
from m3_agent_task import LOGS, requests_between  # noqa: E402

REPO = HERE.parents[2]
GUARD_LOG = Path(os.environ["DSQ4_INSTANCE_ROOT"]) / "state" / "output-guard.jsonl"
CASES = {
    "table": ("Without using any tools, reply with the full 12x12 multiplication table as a markdown table "
              "(rows and columns 1 to 12).", None),
    "bigwrite": ("Use the write tool once to create numbers.txt containing the integers 1 to 400, one per line, "
                 "written out directly (do not generate it with a script). Then reply 'done'.", None),
    "forced": ("Create hello.py that prints 'hello from Q4', run it with python3, and tell me the output.",
               {"reasoning": {"min_words": 30, "max_distinct_ratio": 1.0, "sustain_checks": 1},
                "window_words": 20, "check_every_words": 10, "shingle_words": 3, "test_trip_limit": 1,
                "content": {"min_words": 100000, "max_distinct_ratio": 0.01, "sustain_checks": 50}}),
    "exhausted": ("Create hello.py that prints 'hello from Q4', run it with python3, and tell me the output.",
                  {"reasoning": {"min_words": 6, "max_distinct_ratio": 1.0, "sustain_checks": 1},
                   "window_words": 4, "check_every_words": 2, "shingle_words": 1,
                   "content": {"min_words": 6, "max_distinct_ratio": 1.0, "sustain_checks": 1}}),
}


def main(root, out, cases):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    results = {}
    for case in cases:
        prompt, override = CASES[case]
        workspace = Path(root) / f"m7-guard-{case}"
        workspace.mkdir(parents=True, exist_ok=False)
        workspace = workspace.resolve()
        before = GUARD_LOG.read_text().splitlines() if GUARD_LOG.is_file() else []
        started = time.time()
        result = run_session(out / case, [str(REPO / "bin/dsq4-acp"), "--profile", "qwen4-low"], workspace, [{"text": prompt}],
                             turn_timeout=420, extra_env={"DSQ4_GUARD_TEST_OVERRIDE": json.dumps(override)} if override else None)
        after = GUARD_LOG.read_text().splitlines() if GUARD_LOG.is_file() else []
        stops = [json.loads(line) for line in after[len(before):]]
        turn = (result.get("turns") or [{}])[0]
        requests = requests_between(log, turn.get("started_at", started), turn.get("ended_at", time.time()))
        cancelled = [line.strip() for line in log.read_text(errors="replace").splitlines()[-400:]
                     if re.search(r"[Cc]ancel|disconnect", line)][-6:]
        numbers = workspace / "numbers.txt"
        results[case] = {
            "stop": (turn.get("stop") or {}).get("stopReason"), "exception": result.get("exception"),
            "elapsed_s": round(turn.get("elapsed_s", time.time() - started), 1),
            "tool_calls": [{k: c.get(k) for k in ("title", "kind", "status")} for c in turn.get("tool_calls", [])],
            "reply_chars": len(turn.get("reply") or ""), "reply_mentions_guard": "repetition guard" in (turn.get("reply") or ""),
            "reply_tail": (turn.get("reply") or "")[-300:] if case in ("forced", "exhausted") else None,
            "table_rows": len(re.findall(r"^\|", turn.get("reply") or "", re.M)) if case == "table" else None,
            "numbers_ok": (numbers.read_text().split() == [str(i) for i in range(1, 401)]) if case == "bigwrite" and numbers.is_file() else None,
            "hello_ok": (workspace / "hello.py").is_file() if case in ("forced", "exhausted") else None,
            "guard_stops": stops, "requests": [{k: r.get(k) for k in ("input", "cached", "output", "ttft_s", "tok_s")} for r in requests],
            "wire": [{k: w.get(k) for k in ("max_tokens", "thinking_token_budget", "reasoning_effort")} for w in result.get("wire") or []],
            "splash_cancel_lines": cancelled, "agent_exit": result.get("agent_exit"),
            "descendants_alive_after": result.get("descendants_alive_after")}
        r = results[case]
        print(json.dumps({"case": case, "stop": r["stop"], "elapsed_s": r["elapsed_s"], "tools": [c["status"] for c in r["tool_calls"]],
                          "guard_stops": [(s["channel"], s["words"]) for s in stops], "requests": len(r["requests"]),
                          "wire": r["wire"][:1], "table_rows": r["table_rows"], "numbers_ok": r["numbers_ok"], "hello_ok": r["hello_ok"],
                          "reply_mentions_guard": r["reply_mentions_guard"]}), flush=True)
    (out / "live-guard.json").write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
