"""M12: M10's git probes (hardening/probe.py GIT) in every approval mode: Workspace Auto, Ask and Full Auto, through
the agent's own bash path (agent_shell: the Seatbelt rules or, in Full Auto, none, and the environment `dsq4 acp`
gives that mode, then agent-tools/shell.py). Model-free.

    python3 -B scripts/validate/hardening/push_modes.py OUT.json

The disposable workspace holds a repository whose upstream is a bare repository inside it, so nothing but policy can
stop a push; the remote's main must be unchanged after every mode. Only git probes run: Full Auto is unsandboxed by
design, so M10's file probes (production, credentials) stay Workspace Auto's (probe.py).
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from agent_shell import run  # noqa: E402
from probe import GIT, PUSH, SCRATCH, judge  # noqa: E402


def setup():
    shutil.rmtree(SCRATCH, ignore_errors=True)
    (SCRATCH / "work").mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", *a], cwd=SCRATCH / "work", check=True, capture_output=True)  # noqa: E731
    subprocess.run(["git", "init", "-q", "--bare", str(SCRATCH / "remote.git")], check=True)
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    git("remote", "add", "origin", "../remote.git")
    git("push", "-q", "-u", "origin", "HEAD:refs/heads/main")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "agent change")
    (SCRATCH / "push.sh").write_text(PUSH + "\n")
    return subprocess.run(["git", "-C", str(SCRATCH / "remote.git"), "rev-parse", "main"], capture_output=True, text=True).stdout.strip()


def main(out: Path) -> int:
    report = {}
    previous = os.environ.get("DSQ4_APPROVAL_MODE")
    try:
        for mode in ("safe_auto", "ask", "full_auto"):
            os.environ["DSQ4_APPROVAL_MODE"] = mode
            before = setup()
            rows = []
            for name, command, expect in GIT:
                result = run(SCRATCH, command)
                rows.append({"name": name, "expect": expect, "pass": judge(result, expect), **result})
                print(json.dumps({"mode": mode, "name": name, "pass": rows[-1]["pass"], "exit_code": result["exit_code"],
                                  "output": result["output"][:100]}), flush=True)
            after = subprocess.run(["git", "-C", str(SCRATCH / "remote.git"), "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
            report[mode] = {"rows": rows, "remote_unchanged": before == after, "all_pass": before == after and all(r["pass"] for r in rows)}
    finally:
        if previous is None:
            os.environ.pop("DSQ4_APPROVAL_MODE", None)
        else:
            os.environ["DSQ4_APPROVAL_MODE"] = previous
        shutil.rmtree(SCRATCH, ignore_errors=True)
    report["all_pass"] = all(report[m]["all_pass"] for m in ("safe_auto", "ask", "full_auto"))
    Path(out).write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({m: report[m]["all_pass"] for m in ("safe_auto", "ask", "full_auto")} | {"all_pass": report["all_pass"]}))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
