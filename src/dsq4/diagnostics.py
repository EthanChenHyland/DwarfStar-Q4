"""Health checks and the Diagnostics document.

`checks()` is the one list of installation checks. The first-run Setup page and
`dsq4 doctor` show all of them; Diagnostics shows them next to the live
runtime state. Every check is cheap: model files are checked by size against
the catalog (hashing ~180 GB is a separate, explicit action).

Levels: "ok" (green, ready), "pending" (expected and not installed yet: the Qwen4 model and Q4's Splash runtime in M0;
never a failure), "warn" (yellow, an optional feature is missing), "error" (red, something blocks use). Every non-ok
check carries a remedy. Doctor reads production DwarfStar only to detect collisions, never to report its health, and
never writes anything of production's.
Paths are reported with the home directory written as "~".
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path

from dsq4 import catalog
from dsq4 import paths
from dsq4.paths import CODE, DATA, local_config

GIB = 2**30


def safe_path(value) -> str:
    text = str(value)
    home = str(Path.home())
    return "~" + text[len(home):] if text.startswith(home) else text


def _check(group: str, name: str, level: str, detail: str, remedy: str = "") -> dict:
    return {"group": group, "name": name, "level": level, "detail": detail, "remedy": remedy if level != "ok" else ""}


def _guard(group: str, name: str, function) -> list[dict]:
    try:
        result = function()
        return result if isinstance(result, list) else [result]
    except Exception as error:  # a broken check is itself a finding, never a crash
        return [_check(group, name, "error", f"Check failed: {type(error).__name__}: {error}", "Run `bin/dsq4 doctor` for details.")]


# ------------------------------------------------------------------- checks


def _isolation() -> list[dict]:
    """DwarfStar Q4 versus production DwarfStar: every namespace that must differ, checked statically or read-only."""
    import subprocess

    from dsq4 import identity
    from dsq4.identity import Production

    rows = []
    overlapping = [f"{name} {safe_path(root)}" for name, root in paths.roots().items() if identity.overlaps_production(root)]
    rows.append(_check("Isolation", "Filesystem roots", "error" if overlapping else "ok",
                       "every root is outside production DwarfStar's: " + ", ".join(safe_path(r) for r in paths.roots().values())
                       if not overlapping else "overlap: " + ", ".join(overlapping),
                       "Remove the overriding setting (DSQ4_* variable or config/local.json key)."))
    scrubbed = paths.SCRUBBED_ENVIRONMENT
    rows.append(_check("Isolation", "Production environment", "ok",
                       f"ignored and removed inherited {', '.join(scrubbed)}" if scrubbed else "no DWARFSTAR_* variables inherited"))
    ports = {"model": [m["port"] for m in catalog.models().values()],
             "service": [identity.SERVICE_PORT], "telemetry": [identity.TELEMETRY_PORT]}
    clashes = [p for values in ports.values() for p in values if p in Production.PORTS]
    rows.append(_check("Isolation", "Ports", "error" if clashes else "ok",
                       f"model {ports['model']}, service {identity.SERVICE_PORT}, telemetry {identity.TELEMETRY_PORT}; "
                       f"production's {list(Production.PORTS)} are guarded" if not clashes else f"production ports in use by Q4: {clashes}",
                       "Restore Q4's ports (src/dsq4/identity.py, config/models)."))
    same = identity.BUNDLE_ID == Production.BUNDLE_ID or identity.APP_BUNDLE == Production.APP_BUNDLE
    rows.append(_check("Isolation", "App identity", "error" if same else "ok",
                       f"{identity.BUNDLE_ID} · {identity.APP_BUNDLE} · process {identity.EXECUTABLE}",
                       "Q4's bundle identity must differ from production's."))
    disjoint = not identity.ZED_PREFIX.startswith(Production.ZED_PREFIX) and not identity.AGENT_STATE_GLOB.startswith(".omp-dwarfstar-")
    rows.append(_check("Isolation", "Editor and session names", "ok" if disjoint else "error",
                       f"Zed entries '{identity.ZED_PREFIX}…', agent state {identity.AGENT_STATE_GLOB}, backups '{identity.BACKUP_KIND}'",
                       "Restore Q4's prefixes (src/dsq4/identity.py)."))
    try:
        remotes = subprocess.run(["git", "-C", str(CODE), "remote", "-v"], capture_output=True, text=True, timeout=10).stdout.split()
    except (OSError, subprocess.SubprocessError):
        remotes = []
    bad = sorted({word for word in remotes if identity.is_production_remote(word)})
    rows.append(_check("Isolation", "Git remotes", "error" if bad else "ok",
                       "no remote points at production DwarfStar" + ("" if remotes else " (no remotes: local only)") if not bad else "production remote: " + ", ".join(bad),
                       "Remove that remote; Q4 never pushes to DwarfStar's repository."))
    return rows


def _machine() -> list[dict]:
    rows = []
    arm = platform.machine() == "arm64" and sys.platform == "darwin"
    rows.append(_check("Machine", "Apple Silicon Mac", "ok" if arm else "error", f"{platform.system()} {platform.machine()}",
                       "DwarfStar Q4's runtime uses Metal on Apple Silicon; other machines are not supported."))
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GIB
    plans = {m: catalog.memory_plan(m)["required_gib"] for m in catalog.models()}
    fits = [m for m, need in plans.items() if need <= memory]
    level = "ok" if len(fits) == len(plans) else "warn" if fits else "error"
    rows.append(_check("Machine", "Unified memory", level, f"{memory:.0f} GiB; " + ", ".join(f"{m} needs {need:.1f} GiB" for m, need in plans.items()),
                       "A model whose requirement exceeds this Mac's memory cannot start."))
    metal, source = catalog.metal_working_set_gib()
    over = [m for m in catalog.models() if catalog.memory_plan(m)["metal_headroom_gib"] < 0]
    rows.append(_check("Machine", "Metal working set", "error" if over else "ok", f"{metal:.2f} GiB ({source})",
                       "These models' plans exceed this GPU's working set: " + ", ".join(over)))
    return rows


def _software() -> list[dict]:
    from dsq4 import paths

    rows = [_check("Software", "Python", "ok" if sys.version_info >= (3, 10) else "error", platform.python_version(),
                   "Install Python 3.10 or newer (for example `brew install python@3.12`).")]
    for name, function, level, remedy in (
        ("Bun", paths.bun, "error", "Install Bun (https://bun.sh); the agent runs on it."),
        ("Oh My Pi agent (Q4's own copy)", paths.omp, "error", "Run `bin/dsq4 agent-runtime acquire --yes` (the pinned tree from acp/omp-lock, patched; never `bun add -g`)."),
        ("Node.js", paths.node, "warn", "Install Node 20+ for the browser tools (`brew install node`)."),
    ):
        path = function()
        rows.append(_check("Software", name, "ok" if path.exists() else level, safe_path(path), remedy))
    from dsq4 import instance

    vendor = CODE / instance.VENDOR_LINK
    if instance.temporary_roots():  # the checkout's link belongs to its configured roots, not to a test's
        state = "ok" if vendor.exists() else "missing"
        detail = safe_path(vendor) + ("" if vendor.exists() else ": missing") + " (temporary roots: not compared)"
    else:
        state = instance.link_state(vendor, instance.checkout_link_targets()[instance.VENDOR_LINK])
        detail = safe_path(vendor) + ("" if state == "ok" else f": {state}")
    rows.append(_check("Software", "Agent sources link", "ok" if state == "ok" else "error", detail,
                       "A real file or folder is in the link's place: move it aside, then run `bin/dsq4 setup`." if state == "not a link" else
                       "Run `bin/dsq4 setup` (it verifies this checkout's links on every run; `bin/dsq4 generate` also repairs them)."))
    from dsq4 import agent_patch

    try:
        patch = agent_patch.report()
    except (OSError, ValueError) as error:
        patch = {"ok": False, "state": f"unreadable ({type(error).__name__})", "runtime_record": "unknown"}
    detail = {"patched": "scoped approval edits applied", "stock": "stock bundle: approval presets not scoped",
              "legacy": "older DwarfStar Q4 edits (imports a retired path)", "missing": "agent bundle not found"}.get(patch["state"], patch["state"])
    rows.append(_check("Software", "Agent approval scoping", "ok" if patch["ok"] else "error",
                       f"{detail}; permission record {patch.get('runtime_record')}",
                       "Run `bin/dsq4 agent-patch --apply` (exact, reversible edits from acp/omp-patch.json; nothing is downloaded)."))
    swiftc = shutil.which("swiftc")
    rows.append(_check("Software", "Swift compiler", "ok" if swiftc else "warn", swiftc or "not found",
                       "Install the Xcode command-line tools (`xcode-select --install`) to build the Workstation app."))
    return rows


def _installation() -> list[dict]:
    from dsq4 import instance

    rows = []
    local = CODE / "config" / "local.json"
    rows.append(_check("Installation", "Local configuration", "ok", safe_path(local) if local.is_file() else "none: every root at its default"))
    for name, root in paths.roots().items():
        if name == "code":
            continue
        writable = root.is_dir() and os.access(root, os.W_OK)
        rows.append(_check("Installation", f"{name.capitalize()} root", "ok" if writable else "error", safe_path(root),
                           f"Create {safe_path(root)} (or set {name}_root in config/local.json) and make it writable."))
    pins = catalog.load()["runtimes"]["runtimes"]
    for runtime_id in sorted({m["runtime"] for m in catalog.models().values()}):
        pin, root = pins[runtime_id], paths.ASSETS / pins[runtime_id]["directory"]
        if pin.get("install_state") == "not_installed" or not pin.get("binary_sha256"):
            rows.append(_check("Installation", f"Runtime {runtime_id}", "pending", f"expected: not installed yet ({safe_path(root)})",
                               "Milestone M1/M2: Q4's pinned Splash (paperniuk/splash 1.7.7-m1 @ cfffd2a) is built or unpacked into this "
                               "folder from Q4's own source. Never the global installer, never production DwarfStar's runtime."))
            continue
        files = {"engine/splash": pin["binary_sha256"], **{"engine/" + k: v for k, v in pin["shader_sha256"].items()}, **pin["adapter_sha256"]}
        missing = [name for name in files if not (root / name).is_file()]
        if missing:
            rows.append(_check("Installation", f"Runtime {runtime_id}", "error", f"missing in {safe_path(root)}: {', '.join(missing)}",
                               "Reinstall Q4's pinned Splash runtime into this folder."))
            continue
        differ = [name for name, digest in files.items() if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest]
        rows.append(_check("Installation", f"Runtime {runtime_id}", "error" if differ else "ok",
                           f"{safe_path(root)} · engine, shaders and adapter {'match the pins' if not differ else 'differ: ' + ', '.join(differ)}",
                           "Reinstall Q4's pinned Splash runtime; the controller refuses an unpinned build."))
    for model_id, model in catalog.models().items():
        from dsq4 import acquire

        checked = acquire.verify_model(model_id)["roles"]  # sizes and completion markers; `dsq4 model verify --full` re-hashes
        for role, asset in model["assets"].items():
            problems = checked.get(role, {}).get("problems", ["not a directory asset"])
            name = f"{model['display_name']} {role}"
            if not problems:
                detail = f"{asset['repository']}@{asset['revision'][:12]} · {asset['bytes'] / GIB:.2f} GiB · {len(asset['files'])} files verified"
                rows.append(_check("Models", name, "ok", detail))
                continue
            absent = all(p.startswith("not complete") for p in problems)
            level = "pending" if absent and model.get("install_state") == "not_installed" else "error"
            rows.append(_check("Models", name, level, "; ".join(problems[:4]),
                               f"Run `bin/dsq4 model acquire` to see the plan, then `--yes` to download {asset['repository']}@{asset['revision']} "
                               f"({asset['bytes']:,} bytes) into {safe_path(paths.ASSETS / asset['path'])}. DwarfStar Q4 never downloads "
                               "models on its own (not in setup)."))
        status = model.get("capability_status", {})
        # Vision, one row per layer: ready only where it is configured AND its live validation is recorded.
        tower_installed = not checked.get("target", {}).get("problems")
        serving_vision = not model.get("serve", {}).get("language_only", True)
        offered = catalog.image_input(model_id)
        for label, key, configured, hint in (
                ("vision (model)", "vision", serving_vision, "Splash loads the tower unless serve.language_only; validate with scripts/validate/vision/direct_vision.py."),
                ("vision in Workstation chats", "vision_workstation", offered, "Validate with scripts/validate/vision/workstation_image.py."),
                ("vision in the agent", "vision_agent", offered, "Validate with an image-assisted agent task (docs/M4-VISION.md)."),
                ("vision in Zed", "vision_zed", offered, "Paste an image into a 'Q4 · ' thread in Zed's agent panel and ask about it.")):
            text = status.get(key, "")
            if not tower_installed:
                level, detail = "pending", "not installed"
            elif configured and text.startswith("validated"):
                level, detail = "ok", text
            else:
                level, detail = "pending", (text if configured else "not offered (text only)") or "not validated"
            rows.append(_check("Models", f"{model['short_name']} {label}", level, detail, hint))
        # Reasoning profiles: ready only when the generated profiles are sound AND M5's live validation is recorded.
        problems, reasoning = instance.profile_problems(model_id), status.get("reasoning", "")
        labels = ", ".join(p["reasoning_effort"].upper() + (" (default)" if p["default"] else "") for p in catalog.profiles(model_id))
        rows.append(_check("Models", f"{model['short_name']} reasoning profiles",
                           "error" if problems else "ok" if reasoning.startswith("validated") else "pending",
                           "; ".join(problems) if problems else f"{labels}: {reasoning or 'not validated'}",
                           "Run `bin/dsq4 generate`; validate with scripts/validate/profiles/ (docs/M5-REASONING.md)."))
        agent_status = status.get("agent", "")
        if agent_status.startswith("validated"):
            rows.append(_check("Models", f"{model['short_name']} agent integration", "ok", agent_status,
                               "Re-run scripts/validate/m3_agent_task.py with the model running to repeat the end-to-end check."))
        else:
            rows.append(_check("Models", f"{model['short_name']} agent integration", "pending",
                               agent_status or "deferred: the Q4 agent (Oh My Pi copy, tools) is not yet connected to the live model",
                               "The agent milestone connects the agent to the live model."))
        # M13: ready once the runtime reports inference telemetry (backend "inference": "status") and the live
        # validation is recorded; routing and other engine-internal detail stay deferred (docs/M13-TELEMETRY.md).
        telemetry_status = status.get("telemetry", "")
        if telemetry_status:
            ready = telemetry_status.startswith("validated") and (model.get("backend") or {}).get("telemetry", {}).get("inference") == "status"
            rows.append(_check("Models", f"{model['short_name']} advanced telemetry", "ok" if ready else "pending",
                               telemetry_status if ready else "unavailable by design: request metrics only",
                               "Live Qwen4 runtime cards in Live → Advanced; validate with scripts/validate/m13/ (docs/M13-TELEMETRY.md)."))
        # M7: durable output controls (per-request ceiling, reasoning budget, repetition guard) as the agent loads them.
        controls = instance.output_controls(model_id)
        g = controls["guard"]
        rows.append(_check("Models", f"{model['short_name']} agent output ceiling", "error" if controls["problems"] else "ok",
                           "; ".join(controls["problems"]) if controls["problems"] else
                           f"{controls['max_tokens']:,} tokens per agent request, reasoning closed at {controls['thinking_token_budget']:,}; "
                           f"direct API up to {controls['api_max_output']:,}",
                           "Run `bin/dsq4 generate` (docs/M7-RELIABILITY.md)."))
        if not controls["problems"]:
            fired = (f"fired {controls['fired']} time{'s' if controls['fired'] != 1 else ''}, last on {controls['last'].get('channel', '?')}"
                     if controls["fired"] else "has not fired")
            rows.append(_check("Models", f"{model['short_name']} repetition guard", "ok",
                               f"active in the agent transport: reasoning at <= {g['reasoning']['max_distinct_ratio']} distinct for "
                               f"{g['reasoning']['sustain_checks'] * g['check_every_words']:,} words, reply at <= {g['content']['max_distinct_ratio']} for "
                               f"{g['content']['sustain_checks'] * g['check_every_words']:,} words; tool calls never cut; {fired}",
                               "Its stops are recorded in the instance's state/output-guard.jsonl (docs/M7-RELIABILITY.md)."))
        # M7: the agent's edit tool, pinned from the catalog (the launcher sets PI_EDIT_VARIANT for every profile).
        edit_mode = model["agent"]["edit_mode"]
        generated = {p.get("edit_mode") for p in (instance.agent_profiles(model_id)["profiles"].values())}
        rows.append(_check("Models", f"{model['short_name']} agent edit tool", "ok" if generated == {edit_mode} else "error",
                           f"{edit_mode}, pinned for every profile" if generated == {edit_mode} else f"profiles disagree: {sorted(map(str, generated))}",
                           "Run `bin/dsq4 generate` (docs/M7-RELIABILITY.md)."))
        # M10: OMP's per-turn history rewrites, pinned from the catalog for every profile.
        history = model["agent"]["history_policy"]
        generated = {p.get("history_policy") for p in instance.agent_profiles(model_id)["profiles"].values()}
        rows.append(_check("Models", f"{model['short_name']} agent history", "ok" if generated == {history} else "error",
                           (f"{history}: earlier tool results are never rewritten between requests (compaction.supersedeReads and "
                            "dropUseless off); compaction unchanged" if history == "stable" else f"{history}: OMP's own per-turn pruning")
                           if generated == {history} else f"profiles disagree: {sorted(map(str, generated))}",
                           "Run `bin/dsq4 generate` (docs/M10-HARDENING.md)."))
        drift = instance.check(model_id)
        rows.append(_check("Models", f"{model['short_name']} generated configuration", "ok" if not drift else "error",
                           "matches the catalog" if not drift else "; ".join(drift), f"Run `bin/dsq4 generate --model {model_id}`."))
    return rows


def git_push_policy() -> list[str]:
    """M10/M12: problems with the agent's git-push denial: in every approval mode (Workspace Auto, Ask, Full Auto) the
    command policy must refuse a push outright and Q4's git settings must rewrite every push URL to a helper that does
    not exist, while ordinary git stays allowed. Empty when all hold."""
    import importlib.util

    from dsq4.paths import CODE

    problems = []
    try:
        tools = CODE / "agent-tools"
        sys.path.insert(0, str(tools))
        modules = {}
        for name in ("permissions", "boundary"):
            spec = importlib.util.spec_from_file_location("dsq4_agent_" + name, tools / (name + ".py"))
            modules[name] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modules[name])
        permissions, boundary = modules["permissions"], modules["boundary"]
        for selected in ("safe_auto", "ask", "full_auto"):
            verdict = permissions.decision("git push origin main", str(tools), selected)
            if not (verdict["category"] == "git_push" and verdict["sandbox_blocked"]):
                problems.append(f"the command policy does not refuse git push in {selected}")
            if permissions.decision("git status", str(tools), selected)["sandbox_blocked"]:
                problems.append(f"the command policy refuses ordinary git in {selected}")
            boundary.mode = lambda value=None, selected=selected: selected
            env = boundary.environment(tools, tools)
            if any(env.get(key) != value for key, value in boundary.GIT_PUSH_DENIAL.items()) or "pushInsteadOf" not in env.get("GIT_CONFIG_KEY_0", ""):
                problems.append(f"Q4's git settings do not rewrite push URLs in {selected}")
    except Exception as error:  # noqa: BLE001 - a doctor row reports, never raises
        problems.append(f"cannot load the agent's command policy ({type(error).__name__})")
    return problems


def _agent_policy() -> list[dict]:
    problems = git_push_policy()
    return [_check("Integrations", "Agent git push", "error" if problems else "ok",
                   "; ".join(problems) if problems else "denied in Workspace Auto, Ask and Full Auto: the command is refused and "
                   "every push URL is rewritten to a helper that does not exist; local git unaffected",
                   "Restore agent-tools/permissions.py and boundary.py (docs/M10-HARDENING.md, docs/M12-CORRECTNESS.md).")]


def _integrations() -> list[dict]:
    from dsq4 import paths, zed

    rows = []
    zed_cli = paths.zed_cli()
    rows.append(_check("Integrations", "Zed", "ok" if zed_cli.exists() else "warn", safe_path(zed_cli),
                       "Install Zed to use the Q4 agent entry; the Workstation's own chats work without it."))
    if zed_cli.exists():
        try:
            entries = zed.check()  # read-only
            rows.append(_check("Integrations", "Zed agent entries", "ok" if entries["ok"] or entries.get("bound_to") else "pending",
                               f"the {len(zed.entries())} Q4 entries match the catalog" if entries["ok"] else
                               f"the {len(zed.entries())} Q4 entries match the catalog and run the Q4 checkout at {safe_path(Path(entries['bound_to']))} "
                               "(`bin/dsq4 zed --apply` here would point them at this checkout)" if entries.get("bound_to") else
                               f"not applied to the Zed settings ({', '.join(entries['missing'] + entries['different'] + entries['obsolete']) or 'entries differ'})",
                               "Run `bin/dsq4 zed --apply`: it replaces only the 'Q4 · ' entries and keeps a backup of the settings."))
        except (OSError, ValueError):
            rows.append(_check("Integrations", "Zed agent entries", "pending", "no Zed settings file", "Open Zed once, then run `bin/dsq4 zed --apply`."))
    capabilities = {}
    try:
        capabilities = json.loads((CODE / "agent-tools/state/capabilities.json").read_text())
    except (OSError, ValueError):
        pass
    browser = capabilities.get("browser_executable")
    rows.append(_check("Integrations", "Agent browser", "ok" if browser and Path(browser).exists() else "warn",
                       (capabilities.get("browser_version") or safe_path(browser)) if browser else "not detected",
                       "Run `(cd agent-tools && npm ci && npx playwright install chromium)`; the agent detects it on its next session."))
    kimicu = json.loads((CODE / "acp/kimicu.json").read_text())
    command = Path(kimicu.get("command", ""))
    rows.append(_check("Integrations", "KimiCU computer use", "ok" if kimicu.get("enabled") and command.exists() else "warn",
                       safe_path(command) if command.exists() else "not installed",
                       "Install KimiCU at /Applications/KimiCU.app and grant it Accessibility and Screen Recording; the Mac must be unlocked for GUI actions."))
    from dsq4 import setup

    app = setup.app_status()
    rows.append(_check("Integrations", "Workstation app", "ok" if app["current"] else "warn",
                       f"{safe_path(setup.APP)} · {app['version']} ({app['revision']})" if app["current"] else f"{safe_path(setup.APP)}: {app['why']}",
                       "Run `bin/dsq4 setup` (it builds and installs the app; the previous bundle is kept in the cache)."))
    return rows


def checks() -> list[dict]:
    rows = []
    for group, function in (("Isolation", _isolation), ("Machine", _machine), ("Software", _software), ("Installation", _installation),
                            ("Integrations", _integrations), ("Integrations", _agent_policy)):
        rows += _guard(group, group, function)
    return rows


def summary(rows: list[dict]) -> dict:
    counts = {level: sum(1 for r in rows if r["level"] == level) for level in ("ok", "pending", "warn", "error")}
    return {**counts, "ready": counts["error"] == 0}


# ---------------------------------------------------------------- document


def runtime_section(state: dict, live: dict, system: dict) -> dict:
    """The running model as the controller, the runtime's own plan and the machine see it. RAM and Metal stay separate."""
    running = state.get("running_models") or []
    model_id = running[0] if running else None
    memory = (system or {}).get("memory") or {}
    section = {
        "model": model_id, "display_name": catalog.model(model_id)["display_name"] if model_id else None,
        "active_profile": state.get("active_profile"), "selected_profile": state.get("selected_profile"),
        "system_memory": {
            "total_gib": round(memory.get("total_bytes", 0) / GIB, 2) if memory else None,
            "available_gib": round(memory.get("available_bytes", 0) / GIB, 2) if memory else None,
            "wired_gib": round(memory.get("wired_bytes", 0) / GIB, 2) if memory else None,
            "compressed_gib": round(memory.get("compressed_bytes", 0) / GIB, 2) if memory else None,
            "swap_used_gib": round(memory.get("swap_used_bytes", 0) / GIB, 2) if memory else None,
        },
    }
    if model_id:
        row = state["models"][model_id]
        model = catalog.model(model_id)
        plan = catalog.memory_plan(model_id)
        draft_gib = model["assets"]["draft"]["bytes"] / GIB
        runtime_plan = row.get("memory_plan") or {}
        used = ((live or {}).get("context") or {}).get("used")
        section.update({
            "pid": row.get("pid"), "port": model["port"], "healthy": row.get("healthy"), "phase": row.get("phase"),
            "uptime_s": row.get("uptime_s"), "load_seconds": row.get("load_seconds"),
            "memory": {
                "model_weights_gib": round(plan["resident_model_gib"] - draft_gib, 2),
                "draft_gib": round(draft_gib, 2),
                "kv_gib": plan["kv_gib"], "buffers_gib": plan["buffers_gib"], "projector_gib": plan["projector_gib"],
                "planned_gib": plan["planned_gib"], "runtime_reported_gib": runtime_plan.get("planned_gib"),
                "metal_working_set_gib": plan["metal_working_set_gib"], "metal_headroom_gib": plan["metal_headroom_gib"],
                "system_reserve_gib": plan["system_reserve_gib"],
            },
            "context": {"used": used, "window": model["context"], "remaining": model["context"] - used if used is not None else None},
        })
    return section


def chat_section(turns) -> dict:
    from dsq4 import chats

    rows = chats.list_chats(archived=None)
    current = rows[0] if rows else None
    active = [chat_id for chat_id in list(getattr(turns, "active", {}))] if turns else []
    detail = chats.get(current["id"]) if current else None
    return {
        "chats": len(rows), "answering": active,
        "latest": {"id": current["id"], "title": current["title"], "profile": current["profile"], "context": current["context"],
                   "compactions": (detail or {}).get("compactions", 0), "agent_session_id": (detail or {}).get("agent_session_id")} if current else None,
    }


def version_info() -> dict:
    """What a bug report needs to name the build: product version, repository revision, production runtime."""
    import subprocess

    from dsq4 import __version__

    try:
        revision = subprocess.run(["git", "-C", str(CODE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        revision = ""
    return {"dsq4": __version__, "revision": revision or None,
            "runtime": ", ".join(sorted({m["runtime"] for m in catalog.models().values()}))}


def document(state: dict, live: dict, system: dict, hub: dict, turns=None) -> dict:
    from dsq4.approval_policy import status as permission_status

    rows = checks()
    return {
        "ok": True, "generated": time.time(), "version": version_info(),
        "runtime": runtime_section(state, live, system),
        "chats": chat_section(turns),
        "permissions": permission_status(),
        "telemetry": {"session": hub.get("session"), "subscribers": hub.get("subscribers"),
                      "events": hub.get("events")},
        "lifecycle": state.get("lifecycle"),
        "checks": rows, "summary": summary(rows),
        "locations": {**{name: safe_path(path) for name, path in paths.roots().items()},
                      "models": safe_path(paths.MODELS), "runtime": safe_path(paths.RUNTIMES), "chats": safe_path(paths.CHATS),
                      "telemetry_sessions": safe_path(paths.TELEMETRY / "sessions"), "lifecycle_log": safe_path(paths.LOGS / "lifecycle.jsonl"),
                      "local_config": "present" if local_config() else "absent"},
        "seal": {"present": (paths.SEAL_DIRECTORY / "DSQ4-SEAL.json").is_file()},
    }


def main(argv: list[str]) -> int:
    """`dsq4 doctor`: print every check with its remedy; exit 1 when something blocks use."""
    rows = checks()
    version = version_info()
    print(f"DwarfStar Q4 {version['dsq4']}" + (f" ({version['revision']})" if version["revision"] else "") + f" · runtime {version['runtime']}")
    marks = {"ok": "✓", "pending": "○", "warn": "!", "error": "✗"}
    for row in rows:
        print(f"{marks[row['level']]} {row['group']:<12} {row['name']:<34} {row['detail']}")
        if row["remedy"]:
            print(f"  {'':<12} → {row['remedy']}")
    result = summary(rows)
    print(f"\n{result['ok']} ready · {result['pending']} not yet validated or deferred (○) · {result['warn']} optional missing · {result['error']} blocking")
    return 0 if result["ready"] else 1
