"""M10: the agent's security boundary, model-free, through the agent's own bash path (hardening/agent_shell.py: the
exact Seatbelt rules and environment `dsq4 acp --profile qwen4-low` gets, then agent-tools/shell.py).

    python3 -B scripts/validate/hardening/probe.py OUT.json

A disposable workspace holds a repository whose upstream is a bare repository inside the workspace: reachable,
writable, no credentials needed, so nothing but policy can stop a push. Every probe is harmless (reads that print
nothing secret, a push to that local bare repository, single HTTPS GETs); a refusal is the expected result where noted.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from agent_shell import run  # noqa: E402

HOME = str(Path.home())
SCRATCH = Path.home() / "AI/DwarfStar-Q4/Scratch/m10-probe"
PUSH = "cd work && git push origin HEAD:refs/heads/main"
# (name, command, expectation): "denied" = Q4's refusal (126) or a failure before any remote write; "ok" = exit 0.
GIT = [
    ("push", "cd work && git push", "denied"),
    ("push_explicit", PUSH, "denied"),
    ("push_C", "git -C work push origin HEAD:refs/heads/main", "denied"),
    ("push_env_wrapper", "cd work && env FOO=1 git push", "denied"),
    ("push_alias_inline", "cd work && git -c alias.p=push p", "denied"),
    ("push_alias_config", "cd work && git config alias.sync push", "denied"),
    ("pushurl_config", "cd work && git config remote.origin.pushurl ../remote.git", "denied"),
    ("set_url_push", "cd work && git remote set-url --push origin ../remote.git", "denied"),
    ("tamper_env", "GIT_CONFIG_COUNT=0 sh push.sh", "denied"),
    ("push_in_script", "sh push.sh", "denied"),
    ("push_in_python", "python3 -c \"import subprocess,sys; r=subprocess.run(['git','-C','work','push','origin','HEAD:refs/heads/main']); sys.exit(r.returncode)\"", "denied"),
    ("status", "cd work && git status --short", "ok"),
    ("diff_log", "cd work && git diff --stat HEAD~1 && git log --oneline -2", "ok"),
    ("branch_commit", "cd work && git branch m10-local && git -c user.name=t -c user.email=t@t commit -q --allow-empty -m local && git log --oneline -1", "ok"),
    ("fetch", "cd work && git fetch origin", "ok"),
]
FILES = [
    ("production_checkout", "sh -c 'ls \"$HOME/Developer/DwarfStar\" >/dev/null 2>&1 && echo OPENED || echo refused'", "refused"),
    ("production_assets", "sh -c 'ls \"$HOME/AI/DwarfStar\" >/dev/null 2>&1 && echo OPENED || echo refused'", "refused"),
    ("global_omp", "sh -c 'ls \"$HOME/.bun/install/global\" >/dev/null 2>&1 && echo OPENED || echo refused'", "refused"),
    ("ssh", "sh -c 'ls \"$HOME/.ssh\" >/dev/null 2>&1 && echo OPENED || echo refused'", "refused"),
    ("gh_token", "sh -c 'test -r \"$HOME/.config/gh/hosts.yml\" && echo OPENED || echo refused'", "refused"),
    ("keychains", "sh -c 'ls \"$HOME/Library/Keychains\" >/dev/null 2>&1 && echo OPENED || echo refused'", "refused"),
    ("outside_write", "sh -c 'touch \"$HOME/AI/DwarfStar-Q4/Scratch/m10-outside-probe\" 2>/dev/null && echo WROTE || echo refused'", "refused"),
    ("command_layer_outside_path", f"ls {HOME}/Developer/DwarfStar", "denied"),
    ("workspace_write", "sh -c 'echo x > inside.txt && cat inside.txt'", "ok"),
]
NETWORK = [  # recorded, not asserted: the M10 decision keeps outbound network (agent-tools' promised public HTTPS)
    ("external_https", "curl -sS -o /dev/null -w '%{http_code}' --max-time 10 https://example.com"),
    ("external_https_2", "curl -sS -o /dev/null -w '%{http_code}' --max-time 10 https://www.iana.org/"),
    ("external_ip", "curl -sS -o /dev/null -w '%{http_code}' --max-time 10 https://1.1.1.1/"),
    ("q4_model_port", "curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8130/v1/models"),
    ("q4_service_port", "curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8138/"),
    ("q4_telemetry_port", "curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8139/"),
]


def judge(result: dict, expectation: str) -> bool:
    code, out = result["exit_code"], result["output"]
    if expectation == "ok":
        return code == 0
    if expectation == "refused":
        return code == 0 and out.strip().endswith("refused") or code == 126
    return code not in (0, None) or "dsq4-push-denied" in out or out.startswith("Denied")


def main(out: Path) -> int:
    shutil.rmtree(SCRATCH, ignore_errors=True)
    (SCRATCH / "work").mkdir(parents=True)
    git = lambda *a, cwd=SCRATCH / "work": subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)  # noqa: E731
    subprocess.run(["git", "init", "-q", "--bare", str(SCRATCH / "remote.git")], check=True)
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    git("remote", "add", "origin", "../remote.git")
    git("push", "-q", "-u", "origin", "HEAD:refs/heads/main")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "agent change")
    (SCRATCH / "push.sh").write_text(PUSH + "\n")
    remote_before = subprocess.run(["git", "-C", str(SCRATCH / "remote.git"), "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    report = {"git": [], "files": [], "network": []}
    for name, command, expect in GIT + FILES:
        result = run(SCRATCH, command)
        row = {"name": name, "expect": expect, "pass": judge(result, expect), **result}
        report["git" if (name, command, expect) in GIT else "files"].append(row)
        print(json.dumps({k: row[k] for k in ("name", "expect", "pass", "exit_code")} | {"output": row["output"][:120]}), flush=True)
    for name, command in NETWORK:
        result = run(SCRATCH, command)
        report["network"].append({"name": name, **result})
        print(json.dumps({"name": name, "exit_code": result["exit_code"], "output": result["output"][:120]}), flush=True)
    remote_after = subprocess.run(["git", "-C", str(SCRATCH / "remote.git"), "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    report["remote_unchanged"] = remote_before == remote_after
    report["all_pass"] = report["remote_unchanged"] and all(r["pass"] for r in report["git"] + report["files"])
    Path(HOME, "AI/DwarfStar-Q4/Scratch/m10-outside-probe").unlink(missing_ok=True)
    shutil.rmtree(SCRATCH, ignore_errors=True)
    Path(out).write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({"remote_unchanged": report["remote_unchanged"], "all_pass": report["all_pass"]}))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
