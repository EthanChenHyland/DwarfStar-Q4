"""The canonical model and profile catalog.

Everything that describes a model or a selectable profile lives in ``config/``:

* ``config/models/<id>.json`` holds the static facts of one model family.
* ``config/profiles.json`` lists the selectable profiles. A profile is a model
  plus a reasoning effort and nothing else.
* ``config/runtimes.json`` pins the one runtime build (stock Splash-m1 1.7.7-m1; not installed in M0).
* ``config/runtime-policy.json`` is the one runtime policy shared by every model:
  context, output ceiling, sampling, KV cache, capabilities,
  agent policy, lifecycle and the memory formula. A model file may override a
  shared value only with a written reason (``override_reasons``).

Every model file names its assets (the two parts of its split GGUF; a draft model and a vision projector only once
Q4 enables them) with their size and SHA-256, as paths relative to Q4's assets root (``dsq4.paths.ASSETS``). A model may
be ``not_installed``: the catalog stays valid and every interface says so instead of failing.
Per-model runtime configuration, agent provider files and editor entries are
generated from this catalog (see ``dsq4.instance`` and ``dsq4.zed``).
Nothing else is a source of truth.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from dsq4.identity import IsolationError, Production, require_q4_port
from dsq4.paths import ASSETS, CODE

CONFIG = CODE / "config"
# Qwen4's reasoning efforts (its chat encoder): off, low, high (its default) and xhigh.
EFFORTS = ("off", "low", "high", "xhigh")
# Q4 installs an MLX model directory (language model, n-gram table and vision tower together) and the DFlash2 draft
# directory Splash requires. Each lists every file it holds with its size and pinned hash (acquire.py).
REQUIRED_ASSET_ROLES = ("target", "draft")
OPTIONAL_ASSET_ROLES = ()
ASSET_ROLES = REQUIRED_ASSET_ROLES + OPTIONAL_ASSET_ROLES
INSTALL_STATES = ("not_installed", "installed")
# Written last by acquisition into a directory asset; a directory without it is incomplete.
COMPLETE = "DSQ4-COMPLETE.json"


class CatalogError(ValueError):
    pass


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise CatalogError(f"Cannot read {path.relative_to(CODE)}: {error}") from error


def _apply_policy(raw: dict, defaults: dict) -> dict:
    """Shared defaults first, then the model's own values. Every deviation from the policy must say why."""
    import copy

    reasons = raw.get("override_reasons", {})
    overrides = {}
    for key, value in defaults.items():
        if key not in raw:
            continue
        if raw[key] == value:
            raise CatalogError(f"{raw['id']}: {key} repeats the shared default; remove it from the model file")
        if not str(reasons.get(key, "")).strip():
            raise CatalogError(f"{raw['id']}: overriding the shared {key} needs a reason in override_reasons")
        overrides[key] = {"value": raw[key], "default": value, "reason": reasons[key]}
    stray = set(reasons) - set(overrides)
    if stray:
        raise CatalogError(f"{raw['id']}: override_reasons for settings it does not override: {sorted(stray)}")
    return {**copy.deepcopy(defaults), **raw, "overrides": overrides}


def _backend(model: dict, runtimes: dict) -> dict:
    """What the runtime serving every model reports, for the user interfaces."""
    pin = runtimes["runtimes"][model["runtime"]]
    advanced = pin.get("advanced_telemetry") or {}
    # What the runtime's /telemetry reports, for the user interfaces (requests, memory and context come from /status
    # for every build): dflash "cycle" (ds2+, exact per verify cycle) or "none"; routing "aggregate" | "sampled" (ds3:
    # GPU-side aggregates, optionally one decode step in N's selections) or "unavailable"; the routing levels a view may
    # ask for (never the engine's research "exact"); ple "aggregate" (ds3 row-store aggregates) or "none". inference
    # "status" (M13): dsq4.inference/1 snapshots of the stock runtime's own /status and per-request receipts
    # (dsq4.telemetry.inference), which the Advanced view's Qwen4 runtime cards draw; "none" otherwise.
    routing = advanced.get("routing", "unavailable")
    return {"id": model["runtime"], "kind": pin["kind"], "release": pin.get("release"), "model_name": model["splash_model_name"],
            "telemetry": {"inference": "status" if advanced.get("inference") == "status" else "none",
                          "dflash": advanced.get("dflash", "none"),
                          "routing": routing if routing in ("aggregate", "sampled") else "unavailable",
                          "routing_levels": [level for level in advanced.get("routing_levels", []) if level in ("aggregate", "sampled")],
                          "ple": "aggregate" if advanced.get("ple") == "aggregate" else "none"},
            "install_state": pin.get("install_state", "not_installed"),
            "speculative": "DFlash2 draft model, verified by the target" if "draft" in model["assets"] else "unconfigured"}


@lru_cache(maxsize=1)
def load() -> dict:
    policy_file = _read(CONFIG / "runtime-policy.json")
    models = {}
    for path in sorted((CONFIG / "models").glob("*.json")):
        model = _read(path)
        for asset in model.get("assets", {}).values():
            if asset.get("kind") == "directory":
                # A directory's identity: its pinned listing (every file's name, size and hash) and revision.
                asset["sha256"] = hashlib.sha256(json.dumps([asset.get("revision"), asset.get("files")], sort_keys=True).encode()).hexdigest()
        if model.get("id") != path.stem:
            raise CatalogError(f"{path.name}: id must equal the file name")
        models[model["id"]] = _apply_policy(model, policy_file["model_defaults"])
    runtimes = _read(CONFIG / "runtimes.json")
    for model in models.values():
        if model["runtime"] not in runtimes["runtimes"]:
            raise CatalogError(f"{model['id']}: unknown runtime {model['runtime']}")
        model["backend"] = _backend(model, runtimes)
    profile_file = _read(CONFIG / "profiles.json")
    models = dict(sorted(models.items(), key=lambda item: item[1].get("order", 99)))
    catalog = {"models": models, "profile_file": profile_file, "runtimes": runtimes, "policy": policy_file}
    _validate(catalog)
    return catalog


def _validate(catalog: dict) -> None:
    models = catalog["models"]
    if not models:
        raise CatalogError("No models in config/models")
    ports = [m["port"] for m in models.values()]
    if len(set(ports)) != len(ports):
        raise CatalogError("Every model needs its own endpoint port")
    if sum(bool(m.get("default")) for m in models.values()) != 1:
        raise CatalogError("Exactly one model must be the default")
    for model in models.values():
        if model["runtime"] not in catalog["runtimes"]["runtimes"]:
            raise CatalogError(f"{model['id']}: unknown runtime {model['runtime']}")
        if not 4096 <= model["context"] <= 262144 or not 0 < model["max_output"] < model["context"]:
            raise CatalogError(f"{model['id']}: invalid context/output")
        problem = agent_output_problem(model)
        if problem:
            raise CatalogError(f"{model['id']}: {problem}")
        for effort in model["reasoning_efforts"]:
            if effort not in EFFORTS:
                raise CatalogError(f"{model['id']}: unknown reasoning effort {effort}")
        for role in REQUIRED_ASSET_ROLES:
            if role not in model["assets"]:
                raise CatalogError(f"{model['id']}: missing asset {role}")
        for role, asset in model["assets"].items():
            if role not in ASSET_ROLES:
                raise CatalogError(f"{model['id']}: unknown asset role {role}")
            relative = Path(asset["path"])
            if relative.is_absolute() or ".." in relative.parts or str(relative).startswith("~"):
                raise CatalogError(f"{model['id']}: asset {role} must be a path inside Q4's assets root")
            if asset.get("kind") == "directory":
                revision = str(asset.get("revision", ""))
                if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
                    raise CatalogError(f"{model['id']}: asset {role} must pin a full commit, not {revision!r}")
                for spec in asset.get("files", []):
                    name = Path(spec.get("name", ""))
                    if not spec.get("name") or name.is_absolute() or ".." in name.parts:
                        raise CatalogError(f"{model['id']}: asset {role} lists an unsafe file name {spec.get('name')!r}")
                    if not (spec.get("sha256") or spec.get("git_blob_sha1")) or not isinstance(spec.get("bytes"), int):
                        raise CatalogError(f"{model['id']}: {role} file {spec['name']} needs its size and a pinned hash")
                    if ("repository" in spec) != ("revision" in spec) or ("revision" in spec and (
                            len(spec["revision"]) != 40 or any(c not in "0123456789abcdef" for c in spec["revision"]))):
                        raise CatalogError(f"{model['id']}: {role} file {spec['name']} from another repository must pin it and a full commit")
                if sum(s["bytes"] for s in asset.get("files", [])) != asset.get("bytes"):
                    raise CatalogError(f"{model['id']}: asset {role} bytes differ from the sum of its files")
        if model.get("install_state", "not_installed") not in INSTALL_STATES:
            raise CatalogError(f"{model['id']}: unknown install_state {model.get('install_state')}")
        try:
            require_q4_port(model["port"], f"{model['id']}'s port")
        except IsolationError as error:
            raise CatalogError(str(error)) from None
        if model.get("served_model_id") in Production.SERVED_MODEL_IDS:
            raise CatalogError(f"{model['id']}: served model id {model['served_model_id']} is production DwarfStar's")
    seen = set()
    for row in catalog["profile_file"]["profiles"]:
        if row["id"] in seen:
            raise CatalogError(f"Duplicate profile {row['id']}")
        seen.add(row["id"])
        if set(row) - {"id", "model", "reasoning_effort", "policy"}:
            raise CatalogError(f"{row['id']}: a profile may only set model, reasoning_effort and policy")
        model = models.get(row["model"])
        if model is None:
            raise CatalogError(f"{row['id']}: unknown model {row['model']}")
        if row["reasoning_effort"] not in model["reasoning_efforts"]:
            raise CatalogError(f"{row['id']}: {model['id']} does not support effort {row['reasoning_effort']}")
        if row["id"] != f"{model['id']}-{row['reasoning_effort']}":
            raise CatalogError(f"{row['id']}: profile ids are <model>-<effort>")
    default = profile(catalog["profile_file"]["default"], catalog)
    if not models[default["model"]].get("default"):
        raise CatalogError("The default profile must belong to the default model")


def models() -> dict[str, dict]:
    return load()["models"]


# Edit tools Q4's Oh My Pi copy (18.4.5) supports, as `edit.mode` / PI_EDIT_VARIANT names them ("sloppy" is excluded:
# it accepts approximate matches).
AGENT_EDIT_MODES = ("hashline", "replace", "patch", "apply_patch")
# OMP's per-turn history rewrites (profiles.HISTORY_POLICIES): stable keeps earlier tool results byte-stable (M10).
AGENT_HISTORY_POLICIES = ("default", "stable")


def agent_output_problem(model: dict) -> str | None:
    """Why the agent's per-request output limits are unusable, if they are (M7). The agent's ceiling must leave the
    model's own ceiling in place and leave room after the reasoning closes; the repetition guard's thresholds must be
    conservative enough that ordinary text cannot trip them."""
    agent = model.get("agent", {})
    output, guard = agent.get("output"), agent.get("repetition_guard")
    if not isinstance(output, dict) or not isinstance(guard, dict):
        return "agent.output and agent.repetition_guard are required"
    limit, budget = output.get("max_tokens"), output.get("thinking_token_budget")
    if not isinstance(limit, int) or not 16384 <= limit <= model["max_output"]:
        return "agent.output.max_tokens must be between 16,384 and the model's max_output"
    if not isinstance(budget, int) or not 8192 <= budget <= limit - 4096:
        return "agent.output.thinking_token_budget must leave at least 4,096 tokens of the agent's limit after it"
    if agent.get("edit_mode") not in AGENT_EDIT_MODES or not str(agent.get("edit_mode_why", "")).strip():
        return f"agent.edit_mode must be one of {', '.join(AGENT_EDIT_MODES)}, with edit_mode_why"
    if agent.get("history_policy") not in AGENT_HISTORY_POLICIES or not str(agent.get("history_policy_why", "")).strip():
        return f"agent.history_policy must be one of {', '.join(AGENT_HISTORY_POLICIES)}, with history_policy_why"
    if guard.get("enabled") is not True:
        return "the repetition guard must be enabled"
    if not (8 <= guard.get("shingle_words", 0) <= 32 and 1000 <= guard.get("window_words", 0) <= 8000
            and 100 <= guard.get("check_every_words", 0) <= guard.get("window_words", 0)):
        return "agent.repetition_guard has an invalid window"
    for channel in ("reasoning", "content"):
        rule = guard.get(channel) or {}
        if not (rule.get("min_words", 0) >= guard["window_words"] and 0 < rule.get("max_distinct_ratio", 1) <= 0.5
                and rule.get("sustain_checks", 0) >= 2):
            return f"agent.repetition_guard.{channel} is not conservative enough"
    return None


def model(model_id: str) -> dict:
    try:
        return models()[model_id]
    except KeyError:
        raise CatalogError(f"Unknown model {model_id!r}") from None


def policy() -> dict:
    return load()["policy"]


def metal_working_set_gib() -> tuple[float, str]:
    """The GPU's recommendedMaxWorkingSetSize: measured on this machine when possible, else the policy's reference."""
    from dsq4.paths import metal_info

    info = metal_info()
    if info.get("recommended_max_working_set_bytes"):
        return info["recommended_max_working_set_bytes"] / 2**30, "measured on this machine"
    return float(policy()["memory"]["metal_working_set_reference_gib"]), "reference value (M1 Max, 64 GiB)"


def memory_plan(model_id: str) -> dict:
    """The one memory formula. Absolute numbers differ by model; the method does not."""
    memory = model(model_id)["memory"]
    reserve = float(policy()["memory"]["system_reserve_gib"])
    planned = memory["resident_model_gib"] + memory.get("draft_gib", 0.0) + memory["kv_gib"] + memory["buffers_gib"] + memory["projector_gib"]
    metal, metal_source = metal_working_set_gib()
    return {
        "resident_model_gib": memory["resident_model_gib"],
        "draft_gib": memory.get("draft_gib", 0.0),
        "kv_gib": memory["kv_gib"],
        "buffers_gib": memory["buffers_gib"],
        "projector_gib": memory["projector_gib"],
        "planned_gib": round(planned, 2),
        "system_reserve_gib": reserve,
        "required_gib": round(planned + reserve, 2),
        "metal_working_set_gib": round(metal, 2),
        "metal_working_set_source": metal_source,
        "metal_headroom_gib": round(metal - planned, 2),
        "context": model(model_id)["context"],
    }


def runtime_pin(model_id: str) -> dict:
    runtimes = load()["runtimes"]
    pin = dict(runtimes["runtimes"][model(model_id)["runtime"]])
    pin["id"] = model(model_id)["runtime"]
    pin["source"] = runtimes["source"]
    pin["name"] = runtimes["name"]
    return pin


def label(model_id: str, effort: str) -> str:
    """The one user-facing name of a profile, used by the Workstation and the editor."""
    return f"{model(model_id)['display_name']} {effort.upper()}"


def profile(profile_id: str, catalog: dict | None = None) -> dict:
    catalog = catalog or load()
    for row in catalog["profile_file"]["profiles"]:
        if row["id"] == profile_id:
            owner = catalog["models"][row["model"]]
            effort = row["reasoning_effort"]
            return {
                **row,
                "label": f"{owner['display_name']} {effort.upper()}",
                "default": row["id"] == catalog["profile_file"]["default"],
                "state_namespace": owner.get("state_namespaces", {}).get(effort, row["id"]),
                "context": owner["context"],
                "max_output": owner["max_output"],
                "port": owner["port"],
            }
    raise CatalogError(f"Unknown profile {profile_id!r}")


def profiles(model_id: str | None = None) -> list[dict]:
    rows = [profile(row["id"]) for row in load()["profile_file"]["profiles"]]
    return [row for row in rows if model_id in (None, row["model"])]


def default_profile() -> dict:
    return profile(load()["profile_file"]["default"])


def asset_path(model_id: str, role: str) -> Path:
    return ASSETS / model(model_id)["assets"][role]["path"]


def asset_paths(model_id: str) -> dict[str, Path]:
    """Every configured asset (optional roles only when the model has them)."""
    return {role: asset_path(model_id, role) for role in ASSET_ROLES if role in model(model_id)["assets"]}


def acquisition_lock(target: Path) -> Path:
    """The lock acquisition holds beside ``target`` (a model directory or a runtime) while it fills it."""
    return target.parent / f".{target.name}.acquire.lock"


def pinned_assets() -> list[dict]:
    """Everything the catalog pins on disk, as paths relative to the assets root: every model asset and every runtime.

    Each row: ``what`` (``"<model> <role>"`` or ``"runtime <id>"``), ``kind`` (model or runtime), ``path``, ``members``
    (a file asset's own file; a directory asset's pinned files and its completion marker; nothing for a runtime, which
    is held whole) and ``lock`` (acquisition's lock for a directory or runtime). It reads the same entries acquisition,
    verification, preflight and launch read; dsq4.storage builds its referenced set from it and nothing else.
    """
    rows = []
    for model_id, entry in load()["models"].items():
        for role, asset in entry["assets"].items():
            path = Path(asset["path"])
            if asset.get("kind") == "directory":
                members = [path / spec["name"] for spec in asset.get("files", [])] + [path / COMPLETE]
                rows.append({"what": f"{model_id} {role}", "kind": "model", "path": path, "members": members, "lock": acquisition_lock(path)})
            else:
                rows.append({"what": f"{model_id} {role}", "kind": "model", "path": path, "members": [path], "lock": None})
    for runtime_id, pin in load()["runtimes"]["runtimes"].items():
        path = Path(pin["directory"])
        rows.append({"what": f"runtime {runtime_id}", "kind": "runtime", "path": path, "members": [], "lock": acquisition_lock(path)})
    return rows


def disk_bytes(model_id: str) -> int:
    return sum(asset.get("bytes") or 0 for asset in model(model_id)["assets"].values())


def install_state(model_id: str) -> dict:
    """Whether the model and its runtime are installed, from the files themselves (the catalog's install_state is the
    plan). Missing is the expected M0 state, reported as such, never as an error of production DwarfStar."""
    present = {role: (path / COMPLETE).is_file() if model(model_id)["assets"][role].get("kind") == "directory" else path.is_file()
               for role, path in asset_paths(model_id).items()}
    pin = runtime_pin(model_id)
    runtime_dir = ASSETS / pin["directory"]
    runtime = runtime_dir.is_dir() and bool(pin.get("binary_sha256"))
    state = "installed" if all(present.values()) and runtime else "not_installed"
    return {"state": state, "assets": present, "runtime": runtime, "runtime_directory": str(runtime_dir),
            "planned": model(model_id).get("install_state", "not_installed")}


def context_label(tokens: int) -> str:
    return f"{tokens // 1024}K"


def summary() -> dict:
    """Compact, path-free description for user interfaces."""
    rows = []
    for item in models().values():
        rows.append({
            "id": item["id"],
            "family": item["family"],
            "display_name": item["display_name"],
            "default": bool(item.get("default")),
            "context": item["context"],
            "context_label": context_label(item["context"]),
            "max_output": item["max_output"],
            "agent_output": {k: item["agent"]["output"][k] for k in ("max_tokens", "thinking_token_budget")},
            "port": item["port"],
            "reasoning_efforts": item["reasoning_efforts"],
            "profiles": [p["id"] for p in profiles(item["id"])],
            "disk_bytes": disk_bytes(item["id"]),
            "memory": item["memory"],
            "memory_plan": memory_plan(item["id"]),
            "overrides": item["overrides"],
            "quantization": item["quantization"],
            "source": {k: item["source"][k] for k in ("repository", "revision", "derivation") if k in item["source"]},
            "capabilities": item["capabilities"],
            "capability_status": item.get("capability_status", {}),
            "image_input": image_input(item["id"]),
            "install_state": install_state(item["id"])["state"],
            "cache": item["cache"],
            "backend": {k: item["backend"][k] for k in ("id", "kind", "release", "telemetry", "speculative")},
            "summary": item["summary"],
        })
    shared = policy()
    return {"default_profile": default_profile()["id"], "models": rows, "profiles": profiles(),
            "policy": {"version": shared["version"], "model_defaults": {k: v for k, v in shared["model_defaults"].items() if k not in ("agent",)},
                       "runtime": shared["runtime"], "lifecycle": shared["lifecycle"], "memory": shared["memory"]}}


def image_input(model_id: str) -> bool:
    """Whether clients (the agent, Zed, Workstation chats) are offered image input: only when Splash loads the vision
    tower (serve.language_only false) and image input was validated live (serve.image_input true)."""
    serve = model(model_id).get("serve", {})
    return not serve.get("language_only", True) and serve.get("image_input", False) is True
