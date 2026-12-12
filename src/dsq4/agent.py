"""ACP agent launcher for one profile.

This is what an editor runs. It never loads a model: the model's server must
already be running and healthy (start it from the Workstation or with
``dsq4 runtime --model <id> start``). It prepares a per-workspace agent
state directory, then replaces itself with the agent process.

The profile decides the model and the reasoning effort. Tools, permissions,
compaction, recovery and telemetry are the same for every profile.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from dsq4 import catalog, paths, runtime_control, telemetry
from dsq4.identity import AGENT_PROVIDER, AGENT_STATE_PREFIX, WORKSPACE_STATE_PREFIX
from dsq4.approval_policy import mode as approval_mode
from dsq4.profiles import agent_config, profile, registry

CODE = paths.CODE
ROOT = paths.instance()
sys.path.insert(0, str(CODE / "agent-tools"))
from boundary import check_workspace, environment, tooling_policy  # noqa: E402

def served_model(selected: dict) -> str:
    """The provider/model the agent asks for: the served id of the profile's own model (M18). Before M18 every profile
    named qwen4's id, which a second model's provider file does not declare, so the guarded transport did not bind."""
    return f"{AGENT_PROVIDER}/{catalog.model(selected['model'])['served_model_id']}"
AGENT_TOOLS = "read,write,edit,bash"


EDIT_MODES = ("hashline", "replace", "patch", "apply_patch")  # catalog.AGENT_EDIT_MODES


def edit_mode(selected: dict) -> str:
    """The profile's edit tool; DSQ4_EDIT_MODE_TEST (an opt-in validation aid for M7's A/B) may name another
    supported one. Anything else is refused rather than passed to the agent."""
    mode = os.environ.get("DSQ4_EDIT_MODE_TEST") or selected.get("edit_mode", "hashline")
    if mode not in EDIT_MODES:
        raise SystemExit(f"Unsupported agent edit mode {mode!r}")
    return mode


def launch_plan(profile_id: str, workspace: Path, create: bool = True) -> dict:
    """The exact command, environment and sandbox rules the agent for ``profile_id`` runs with in ``workspace``. With
    create=False nothing is written (the configuration audit and tests read the plan alone)."""
    selected = profile(profile_id)
    effort = selected["reasoning_effort"]
    namespace = selected.get("state_namespace", profile_id)
    selected_mode = approval_mode()
    agent = workspace / (AGENT_STATE_PREFIX + namespace + "-agent")
    if create:
        agent.mkdir(exist_ok=True)
        shutil.copy2(ROOT / selected["provider_config"], agent / "models.yml")
        (agent / "config.yml").write_text(agent_config(profile_id, os.environ.get("DSQ4_HISTORY_POLICY_TEST")))
    metrics = ROOT / "state/clients" / ("request-" + str(os.getpid()) + ".json")
    if create:
        metrics.parent.mkdir(mode=0o700, exist_ok=True)
    temp = workspace / (WORKSPACE_STATE_PREFIX + namespace + "-tmp")
    xdg = temp / "xdg"
    if create:
        temp.mkdir(exist_ok=True)
        xdg.mkdir(exist_ok=True)

    search_path = [*paths.extra_tool_paths(), "/opt/homebrew/bin", "/usr/bin", "/bin"]
    env = {
        "HOME": str(Path.home()),
        "PATH": ":".join(search_path),
        "LANG": "en_US.UTF-8",
        "TMPDIR": str(temp),
        "XDG_DATA_HOME": str(xdg),
        "XDG_STATE_HOME": str(xdg),
        "XDG_CACHE_HOME": str(xdg),
        "PI_CONFIG_DIR": os.path.relpath(workspace / (WORKSPACE_STATE_PREFIX + namespace + "-root"), Path.home()),
        "PI_CODING_AGENT_DIR": str(agent),
        "V7_WORKSPACE": str(workspace),
        "V7_SEATBELT_ACTIVE": "1",
        "V7_ACI": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "BUN_RUNTIME_TRANSPILER_CACHE_PATH": str(temp / "bun-cache"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "DSQ4_REQUEST_FILE": str(metrics),
        "DSQ4_CLIENT_BIRTH": runtime_control.identity(os.getpid())["birth"],
    }
    env.update(environment(workspace, temp))
    env.update(paths.child_environment())
    env["DSQ4_PROFILE_ID"] = profile_id
    # The agent's edit tool (M7): pinned from the catalog, so Oh My Pi's per-model fallback never changes it.
    env["PI_EDIT_VARIANT"] = edit_mode(selected)
    env["DSQ4_TELEMETRY_PORT"] = str(telemetry.event_port())
    env["DSQ4_TELEMETRY"] = "1" if telemetry.enabled() else "0"
    env["DSQ4_APPROVAL_MODE"] = selected_mode
    env["DSQ4_PERMISSION_POLICY"] = "full-auto-v1" if selected_mode == "full_auto" else "workspace-safe-v1"
    # The patched agent answers Full Auto permission requests through this checkout's policy module (acp/omp-patch.json p3).
    env["DSQ4_PERMISSION_MODULE"] = str(CODE / "acp" / "permission-policy.ts")
    env["V7_SEATBELT_ACTIVE"] = "0" if selected_mode == "full_auto" else "1"
    env["DSQ4_PERMISSION_JOURNAL"] = str(ROOT / "state/permissions" / ("client-" + str(os.getpid()) + ".jsonl"))
    latency = ROOT / "state/latency" / ("client-" + str(os.getpid()) + ".jsonl")
    if create:
        latency.parent.mkdir(mode=0o700, exist_ok=True)
    env["DSQ4_LATENCY_FILE"] = str(latency)

    extensions = [
        CODE / "agent-tools/extension.ts",
        *([CODE / "acp/workspace-guard.ts"] if selected_mode != "full_auto" else []),
        CODE / "acp/telemetry.ts",
        CODE / "acp/kimicu.ts",
    ]
    read_extra = [CODE / "acp", CODE / "prompts", CODE / "src", ROOT / "acp", ROOT / "state/server.json", ROOT / "runtime.json"]
    # Workstation-local scalar telemetry is the only write outside the selected workspace.

    cmd = [
        str(paths.bun()), "--no-env-file", str(paths.omp()), "acp",
        "--cwd", str(workspace),
        "--model", served_model(selected),
        "--thinking", effort,
        "--no-title", "--no-rules", "--no-skills", "--no-extensions", "--no-lsp",
        "--tools", AGENT_TOOLS,
    ]
    for extension in extensions:
        cmd += ["-e", str(extension)]
    prompt_path = CODE / selected["prompt"]
    if selected["prompt_mode"] == "custom":
        cmd += ["--system-prompt", prompt_path.read_text().rstrip("\n")]
    else:
        cmd += ["--system-prompt-template", str(prompt_path)]
    cmd += ["--approval-mode", "always-ask" if selected_mode == "ask" else "yolo"]
    rules = tooling_policy(workspace, read_extra=read_extra)
    # The repetition guard's stop record (M7, scalars only) and, when a validation run names one, the wire receipt.
    guard_record = ROOT / "state" / "output-guard.jsonl"
    receipt = os.environ.get("DSQ4_WIRE_RECEIPT")
    for path in [metrics, Path(str(metrics) + ".tmp"), latency, guard_record, *([Path(receipt)] if receipt else [])]:
        rules += "(allow file-write* (literal " + json.dumps(str(path)) + "))\n"

    return {"cmd": cmd, "env": env, "rules": rules, "effort": effort, "mode": selected_mode, "agent_dir": agent, "temp": temp,
            "metrics": metrics, "latency": latency, "extensions": extensions, "read_extra": read_extra}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="dsq4 acp")
    parser.add_argument("--profile", "--kind", dest="profile", choices=list(registry()["profiles"]), required=True)
    parser.add_argument("--workspace", "--cwd")
    args = parser.parse_args(argv)
    workspace = Path(args.workspace or os.getcwd()).resolve()
    assert workspace.is_dir() and workspace not in [Path.home(), Path("/"), CODE, paths.DATA]
    check_workspace(workspace)

    record = paths.SHARED_CONFIG / "permission-runtime.json"
    assert record.is_file(), "The agent's approval scoping is not installed: run `bin/dsq4 agent-patch --apply`."
    permission_runtime = json.loads(record.read_text())
    cli_digest = hashlib.sha256(paths.omp().resolve().read_bytes()).hexdigest()
    assert cli_digest == permission_runtime["cli_sha256"], (
        "The agent CLI changed: verify the scoped ACP permission patch before enabling workspace-safe auto approval."
    )
    row = runtime_control.owned()
    assert row and runtime_control.health()["ok"], "Start the model in DwarfStar Q4 first; ACP never loads a second model."

    plan = launch_plan(args.profile, workspace)
    cmd, env, rules, effort, selected_mode = plan["cmd"], plan["env"], plan["rules"], plan["effort"], plan["mode"]
    metrics, latency = plan["metrics"], plan["latency"]

    # Local version/path refresh only; connectivity probes are explicit, not per-turn. It runs before the preflight,
    # which reads the inventory it writes (agent-tools/state/capabilities.json), so a first session on a new
    # installation has one.
    try:
        sandbox = ["/usr/bin/sandbox-exec", "-p", rules] if selected_mode != "full_auto" else []
        subprocess.run(
            [*sandbox, str(paths.node()), str(CODE / "agent-tools/bin/capabilities.mjs")],
            cwd=workspace, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass  # Tool inventory failure never blocks an ACP session.

    from dsq4.preflight import require

    require(workspace, args.profile)

    # Host-side admission/ownership only. No added tools, model messages or sandbox grants.
    from dsq4.task_infrastructure import admit

    key = os.environ.get("DSQ4_TASK_ID") or ("chat-" + uuid.uuid4().hex)
    admit(workspace, key, args.profile, metrics, latency)
    env["DSQ4_TASK_ID"] = key
    env["DSQ4_STATE_ROOT"] = str(ROOT / "state/orchestration")
    for key in ("DSQ4_WIRE_RECEIPT", "DSQ4_WIRE_DUMP_DIR", "DSQ4_GUARD_TEST_OVERRIDE", "DSQ4_HISTORY_POLICY_TEST"):  # opt-in test aids, off by default
        if os.environ.get(key):
            env[key] = os.environ[key]
    telemetry.emit("agent", phase="session_start", profile=args.profile, effort=effort, approval_mode=selected_mode)
    if selected_mode == "full_auto":
        os.execve(cmd[0], cmd, env)
    else:
        os.execve("/usr/bin/sandbox-exec", ["sandbox-exec", "-p", rules, *cmd], env)
