"""Audit the Q4 agent's effective configuration from the launcher's own plan (dsq4.agent.launch_plan), writing nothing.

    DSQ4_MODEL=qwen4 PYTHONPATH=src python3 -B scripts/validate/agent_config_audit.py WORKSPACE [OUT.json]

Checks that the agent the launcher would start talks only to Q4's endpoint and model, keeps its state in Q4's
namespaces, runs Q4's own Oh My Pi copy (never the global install), is sandboxed away from production DwarfStar's
folders and ports, and advertises text input only while Splash serves text only. Exit status 0 only if every check holds.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
os.environ.setdefault("DSQ4_MODEL", "qwen4")

from dsq4 import agent, catalog, identity, instance, paths  # noqa: E402
from dsq4.identity import Production  # noqa: E402


def audit(workspace: Path) -> dict:
    profile_id = catalog.default_profile()["id"]
    plan = agent.launch_plan(profile_id, workspace, create=False)
    env, cmd, rules = plan["env"], plan["cmd"], plan["rules"]
    provider = instance.provider_yaml(profile_id)
    model = catalog.model("qwen4")
    production_roots = [str(p) for p in Production.all_roots()]
    checks = {
        "endpoint_is_q4": f"baseUrl: http://127.0.0.1:{identity.MODEL_PORT}/v1" in provider,
        "no_production_endpoint": not any(f":{p}/" in provider for p in Production.PORTS),
        "model_identity_is_q4": f"- id: {identity.SERVED_MODEL_ID}" in provider and f"{identity.AGENT_PROVIDER}/{identity.SERVED_MODEL_ID}" in cmd,
        "no_production_model_id": not any(m in provider + " ".join(cmd) for m in Production.SERVED_MODEL_IDS),
        "context_128k": "contextWindow: 131072" in provider,
        "reasoning_is_qwen4": f"efforts: [{plan['effort']}]" in provider and plan["effort"] in ("off", "low", "high", "xhigh"),
        "image_input_only_when_validated": ("input: [text, image]" in provider) == catalog.image_input("qwen4")
                                           and ("input: [text, image]" not in provider or not model.get("serve", {}).get("language_only", True)),
        "session_namespace_q4": Path(env["PI_CODING_AGENT_DIR"]).name.startswith(identity.AGENT_STATE_PREFIX)
                                and Path(env["PI_CODING_AGENT_DIR"]).parent == workspace,
        "temp_namespace_q4": Path(env["TMPDIR"]).name.startswith(identity.WORKSPACE_STATE_PREFIX),
        "q4_omp_copy": Path(cmd[2]).resolve().is_relative_to(paths.AGENT_RUNTIME.resolve()),
        "not_global_omp": identity.overlaps_production(Path(cmd[2])) is None and ".bun/install/global" not in cmd[2],
        "q4_permission_module": env["DSQ4_PERMISSION_MODULE"].startswith(str(paths.CODE)),
        "approval_mode": plan["mode"],
        "sandboxed": plan["mode"] != "full_auto",
        "workspace_guard_extension": any(str(e).endswith("acp/workspace-guard.ts") for e in plan["extensions"]) == (plan["mode"] != "full_auto"),
        "q4_state_and_logs": all(not identity.overlaps_production(Path(env[k])) for k in ("DSQ4_DATA", "DSQ4_CACHE", "DSQ4_LOGS", "DSQ4_ASSETS")),
        "q4_permission_journal_and_metrics": all(Path(env[k]).is_relative_to(paths.DATA) for k in ("DSQ4_PERMISSION_JOURNAL", "DSQ4_LATENCY_FILE", "DSQ4_REQUEST_FILE")),
        "no_production_variables": not [k for k in env if k.startswith(Production.ENV_PREFIX)],
        "production_roots_denied": all(f'(deny file-read* file-write* (subpath {json.dumps(r)}))' in rules for r in production_roots),
        "production_ports_denied": all(f'(deny network-outbound (remote tcp "localhost:{p}"))' in rules for p in Production.PORTS),
        "q4_service_port_denied_to_agent": f'(deny network-outbound (remote tcp "localhost:{identity.SERVICE_PORT}"))' in rules,
        "tools": cmd[cmd.index("--tools") + 1],
    }
    effective = {"profile": profile_id, "endpoint": f"http://127.0.0.1:{identity.MODEL_PORT}/v1", "model": cmd[cmd.index("--model") + 1],
                 "thinking": cmd[cmd.index("--thinking") + 1], "agent_dir": env["PI_CODING_AGENT_DIR"], "temp": env["TMPDIR"],
                 "omp": cmd[2], "approval_mode": plan["mode"], "approval_flag": cmd[cmd.index("--approval-mode") + 1],
                 "permission_policy": env["DSQ4_PERMISSION_POLICY"], "extensions": [str(e) for e in plan["extensions"]],
                 "data": env["DSQ4_DATA"], "logs": env["DSQ4_LOGS"], "telemetry_port": env["DSQ4_TELEMETRY_PORT"]}
    ok = all(v is True for k, v in checks.items() if k not in ("approval_mode", "tools"))
    return {"ok": ok, "checks": checks, "effective": effective}


if __name__ == "__main__":
    result = audit(Path(sys.argv[1]).resolve())
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))
    sys.exit(0 if result["ok"] else 1)
