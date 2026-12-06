"""Run production DwarfStar's own, unmodified runtime guard against the REAL process table, read-only.

    python3 -B scripts/validate/production_guard_check.py

Production's code runs in a separate Python with -B (no bytecode written into its tree), every DWARFSTAR_* root, $HOME
and the working directory pointed at a temporary folder, and telemetry off. It only lists processes and probes ports;
it never starts or stops anything. Prints what production's heavyweight_processes() finds and whether
exclude_other_models() would refuse a production model start right now.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PRODUCTION = Path.home() / "Developer/DwarfStar"
CODE = """
import json
from dwarfstar import runtime_control as rc
found = rc.heavyweight_processes()
try:
    rc.exclude_other_models()
    refusal = None
except RuntimeError as error:
    refusal = str(error)
print(json.dumps({"heavyweight_processes": found, "production_start_refused": refusal is not None, "refusal": refusal}))
"""


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="dsq4-prodguard-") as folder:
        scratch = Path(folder)
        for name in ("assets", "data", "cache", "logs", "home"):
            (scratch / name).mkdir()
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(scratch / "home"), "PYTHONPATH": str(PRODUCTION / "src"),
               "PYTHONDONTWRITEBYTECODE": "1", "DWARFSTAR_ASSETS": str(scratch / "assets"), "DWARFSTAR_DATA": str(scratch / "data"),
               "DWARFSTAR_CACHE": str(scratch / "cache"), "DWARFSTAR_LOGS": str(scratch / "logs"), "DWARFSTAR_MODEL": "scope",
               "DWARFSTAR_TELEMETRY": "0"}
        result = subprocess.run([sys.executable, "-B", "-c", CODE], env=env, capture_output=True, text=True, cwd=scratch, timeout=60)
    if result.returncode:
        print(json.dumps({"ok": False, "stderr": result.stderr[-2000:]}, indent=1))
        return 1
    print(json.dumps(json.loads(result.stdout), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
