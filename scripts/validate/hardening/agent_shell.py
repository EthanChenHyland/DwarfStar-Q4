"""M10: run commands through the Q4 agent's own bash path, model-free: the exact Seatbelt rules and environment
`dsq4 acp` would give the agent for a profile (agent.launch_plan), then agent-tools/shell.py, the runner the agent's
bash tool calls (permission decision, hard refusals, logged execution).

    python3 -B scripts/validate/hardening/agent_shell.py WORKSPACE COMMAND [COMMAND ...]     prints one JSON line each

No model, ACP process or network service is involved; the workspace gets the agent's usual state folders.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CODE / "src"))
os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import agent  # noqa: E402


def run(workspace: Path, command: str, profile: str = "qwen4-low") -> dict:
    plan = agent.launch_plan(profile, workspace, create=True)
    env = {**plan["env"], "DSQ4_WORKSPACE": str(workspace)}
    argv = ["/usr/bin/sandbox-exec", "-p", plan["rules"], sys.executable, "-B", str(CODE / "agent-tools/shell.py")]
    result = subprocess.run(argv, input=json.dumps({"command": command}), capture_output=True, text=True, cwd=workspace, env=env,
                            timeout=120)
    try:
        reply = json.loads(result.stdout)
    except ValueError:
        reply = {"exit_code": None, "output": (result.stdout + result.stderr)[-600:]}
    return {"command": command, "exit_code": reply.get("exit_code"), "output": (reply.get("output") or "").strip()[-600:]}


if __name__ == "__main__":
    space = Path(sys.argv[1]).resolve()
    for line in sys.argv[2:]:
        print(json.dumps(run(space, line)), flush=True)
