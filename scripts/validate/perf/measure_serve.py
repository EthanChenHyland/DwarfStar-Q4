"""MEASUREMENT ONLY (M6 context ladder): start Q4's Splash exactly as `dsq4 runtime start` does, but with another
--max-context. Nothing in the catalog or the generated configuration changes, and the product keeps serving 128K.

    DSQ4_MODEL=qwen4 PYTHONPATH=src python3 -B scripts/validate/perf/measure_serve.py start 1048576
    DSQ4_MODEL=qwen4 PYTHONPATH=src python3 -B scripts/validate/perf/measure_serve.py start 131072 auto   # M7 A/B
    DSQ4_MODEL=qwen4 PYTHONPATH=src python3 -B scripts/validate/perf/measure_serve.py stop

Q4's own steps are reused, unchanged: the pins are verified (runtime_control.pinned, which also refuses a generated
configuration that differs from the catalog), other models are excluded (production DwarfStar's included), memory is
admitted, the machine-wide admission lock is held by the server, and the server ledger is written so Q4's own `stop`
stops it. The only differences are the context and, for M7's verification A/B, --verify-rows (all, Q4's setting, or
auto, Splash's default). Splash itself refuses more than the model's 1,048,576 tokens.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import paths, runtime_control as rc  # noqa: E402

LIMIT = 1048576


def with_context(config: dict, tokens: int) -> dict:
    argv = list(config["argv"])
    argv[argv.index("--max-context") + 1] = str(tokens)
    return {**config, "argv": argv, "context": tokens}


VERIFY_ROWS = ("all", "auto")


def with_verify_rows(config: dict, rows: str) -> dict:
    if rows not in VERIFY_ROWS:
        raise SystemExit(f"--verify-rows must be one of {VERIFY_ROWS}")
    argv = list(config["argv"])
    argv[argv.index("--verify-rows") + 1] = rows
    return {**config, "argv": argv}


def served_context() -> int | None:
    try:
        with urllib.request.urlopen(rc.config()["endpoint"] + "/models", timeout=2) as stream:
            return json.load(stream)["data"][0]["context_length"]
    except Exception:
        return None


def start(tokens: int, rows: str = "all") -> dict:
    if not 131072 <= tokens <= LIMIT:
        raise SystemExit(f"context must be between 131072 and {LIMIT}")
    if rc.owned():
        raise SystemExit("A DwarfStar Q4 server is already running; stop it first.")
    rc.exclude_other_models()
    with_verify_rows(with_context(rc.pinned(), tokens), rows)  # verify the pins before anything starts
    admission = rc.admit_memory()
    rc.SERVER_LOGS.mkdir(parents=True, exist_ok=True)
    rc.rotate_server_logs()
    log = rc.SERVER_LOGS / f"server-{time.strftime('%Y%m%d-%H%M%S')}-ctx{tokens}{'' if rows == 'all' else '-verify-' + rows}.log"
    started = time.time()
    with log.open("w") as stream:
        child = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "_serve", str(tokens), rows], stdout=stream,
                                 stderr=subprocess.STDOUT, start_new_session=True, env={**os.environ, **paths.child_environment()})
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise SystemExit(f"start exited {child.returncode}: {log.read_text(errors='replace')[-2000:]}")
        current = rc.identity(child.pid)
        if current and rc.is_server_command(current["command"]):
            ledger = {**current, "log": str(log), "started_at": started, "model": rc.MODEL, "measurement_max_context": tokens,
                      "measurement_verify_rows": rows}
            rc.save(rc.STATE / "server.json", ledger)
            if served_context() == tokens:
                ledger["load_seconds"] = time.time() - started
                rc.save(rc.STATE / "server.json", ledger)
                return {"ok": True, "pid": child.pid, "max_context": tokens, "verify_rows": rows, "load_seconds": round(ledger["load_seconds"], 1),
                        "log": str(log), "admission": admission}
        time.sleep(0.5)
    raise SystemExit(f"not ready after 900 s; see {log}")


def serve(tokens: int, rows: str = "all") -> None:
    original = rc.pinned
    rc.pinned = lambda: with_verify_rows(with_context(original(), tokens), rows)
    rc.serve_owned()


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "start":
        print(json.dumps(start(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "all")))
    elif action == "_serve":
        serve(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "all")
    elif action == "stop":
        print(json.dumps(rc.stop()))
    else:
        raise SystemExit(__doc__)
