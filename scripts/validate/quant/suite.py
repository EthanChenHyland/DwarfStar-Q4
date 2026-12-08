"""M9: the direct (non-agent) measurements, in one fixed order, against whichever target Q4's Splash serves on 8130.

    python3 -B scripts/validate/quant/suite.py OUT_DIR FIXTURES_DIR [STEP ...]

Run on a freshly started server, once per target, so both targets meet the same sequence. Steps (all by default):
  ready      the ready state before any request: Splash's /status (memory plan, governor accounts, device memory), the
             server and engine processes' resident host memory, the ledger's load time
  prefill    M6's cold prefill at 8K, 32K and 128K with a follow-up each (perf/prefill.py, unchanged)
  early      retrieval of facts near the start of 32K and 128K prompts (quant/early_retrieval.py)
  gate       M2's bring-up checks: 17 * 23, code, follow-up, reasoning off vs low (m2_bringup.py)
  short      M6's short workloads: images and the draft on plain text and code (perf/workloads.py)
  profiles   M5's five prompts under OFF, LOW, HIGH and XHIGH (profiles/direct_profiles.py)
  tools      direct tool-call round trips (fidelity/tool_roundtrip.py)
  vision     M4's three fixtures and the text prompts (vision/direct_vision.py)
  final      /status and host memory after everything (peaks)
Each step's own script writes its evidence; this driver adds the ready/final snapshots and a step log.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

VALIDATE = Path(__file__).resolve().parents[1]
STATE = Path.home() / "Library/Application Support/DwarfStar-Q4/instances/qwen4/state"  # runtime_control.STATE
G = 2 ** 30
STEPS = ("ready", "prefill", "early", "gate", "short", "profiles", "tools", "vision", "final")


def status() -> dict:
    with urllib.request.urlopen("http://127.0.0.1:8130/status", timeout=10) as response:
        return json.load(response)


def host_memory() -> dict:
    """Resident memory of the Splash server and engine processes (ps rss), and the whole machine's free/wired pages."""
    table = subprocess.run(["/bin/ps", "-axo", "pid=,rss=,command="], capture_output=True, text=True).stdout
    rows = []
    for line in table.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and ("/engine/splash" in parts[2] or " -m server.server" in parts[2]):
            rows.append({"pid": int(parts[0]), "rss_gib": round(int(parts[1]) * 1024 / G, 3), "command": parts[2][:120]})
    vm = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True).stdout
    return {"processes": rows, "rss_total_gib": round(sum(r["rss_gib"] for r in rows), 3), "vm_stat": vm.splitlines()[:12]}


def snapshot() -> dict:
    s = status()
    return {"t": time.time(), "memory_actual": s.get("memory_actual"), "memory_plan": s.get("memory_plan"),
            "memory_governor": {k: v for k, v in s.get("memory_governor", {}).items() if k != "decisions"},
            "kv": s.get("kv"), "model": s.get("model"), "weights": s.get("weights"), "host": host_memory()}


def run(step: str, command: list[str], out: Path) -> dict:
    started = time.monotonic()
    result = subprocess.run([sys.executable, "-B", *command], capture_output=True, text=True)
    (out / f"{step}.stdout").write_text(result.stdout)
    (out / f"{step}.stderr").write_text(result.stderr)
    return {"step": step, "returncode": result.returncode, "seconds": round(time.monotonic() - started, 1)}


def main(out: Path, fixtures: Path, steps: list[str]) -> int:
    out.mkdir(parents=True, exist_ok=True)
    log = []
    for step in steps:
        if step in ("ready", "final"):
            (out / f"{step}.json").write_text(json.dumps(snapshot(), indent=1, default=str) + "\n")
            ledger = STATE / "server.json"
            if step == "ready" and ledger.is_file():
                row = json.loads(ledger.read_text())
                (out / "ledger.json").write_text(json.dumps({k: row.get(k) for k in ("model", "candidate", "candidate_revision",
                                                                                     "load_seconds", "log")}, indent=1) + "\n")
            log.append({"step": step, "returncode": 0})
        elif step == "prefill":
            log.append(run(step, [str(VALIDATE / "perf/prefill.py"), str(out / "prefill"), "8192", "32768", "128000", "--follow-up"], out))
        elif step == "early":
            log.append(run(step, [str(VALIDATE / "quant/early_retrieval.py"), str(out / "early"), "32768", "128000"], out))
        elif step == "gate":
            log.append(run(step, [str(VALIDATE / "m2_bringup.py"), str(out / "gate")], out))
        elif step == "short":
            log.append(run(step, [str(VALIDATE / "perf/workloads.py"), str(out / "short"), str(fixtures / "images"), str(fixtures / "heavy")], out))
        elif step == "profiles":
            log.append(run(step, [str(VALIDATE / "profiles/direct_profiles.py"), str(fixtures / "images"), str(out / "profiles.json")], out))
        elif step == "tools":
            log.append(run(step, [str(VALIDATE / "fidelity/tool_roundtrip.py"), str(out / "tools.json")], out))
        elif step == "vision":
            log.append(run(step, [str(VALIDATE / "vision/direct_vision.py"), str(fixtures / "images"), str(out / "vision.json")], out))
        else:
            raise SystemExit(f"unknown step {step}; steps: {', '.join(STEPS)}")
        print(json.dumps(log[-1]), flush=True)
        (out / "steps.json").write_text(json.dumps(log, indent=1) + "\n")
    return 0 if all(entry["returncode"] == 0 for entry in log) else 1


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:] or list(STEPS)))
