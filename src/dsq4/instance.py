"""Generated per-model runtime roots.

The catalog is the source of truth. For each model this module derives a
runtime root under ``<data>/instances/<model>/`` containing:

* ``runtime.json``            server command line, environment and limits
* ``acp/profiles.json``       the model's selectable profiles, agent-facing
* ``acp/providers/<id>.yml``  one provider file per profile (pins the effort)
* ``assets.json``             verified identity of the model files in use
* ``state/ home/ scratch/``  mutable local state

Generated files are never edited by hand: ``check`` reports drift and
``generate`` rewrites them.
"""
from __future__ import annotations

import re

import hashlib
import json
import os
import time
from pathlib import Path

from dsq4 import catalog
from dsq4.paths import ASSETS, CACHE, CODE, DATA, STATE, instance, scratch_root

MUTABLE_DIRECTORIES = ("state", "home", "scratch", "acp/providers")


def sha256_file(path: Path, chunk: int = 8 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def atomic_write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text)
    temporary.chmod(mode)
    temporary.replace(path)


# ---------------------------------------------------------------- runtime pins


def runtime_directory(model_id: str) -> Path:
    return ASSETS / catalog.runtime_pin(model_id)["directory"]


def runtime_manifest(model_id: str) -> dict:
    """The pinned hashes of the installed runtime (config/runtimes.json); the controller re-checks the files."""
    pin = catalog.runtime_pin(model_id)
    return {"schema": 1, "runtime": pin["id"], "binary_sha256": pin["binary_sha256"], "shader_sha256": pin["shader_sha256"],
            "adapter_sha256": pin["adapter_sha256"]}


# ------------------------------------------------------------- generated files


def splash_environment(model_id: str) -> dict[str, str]:
    """Where the packaged Splash keeps every piece of its state, all inside Q4's roots and set explicitly:
    HOME (its locks and serve records live under ~/Library/Application Support/Splash/runtime, relative to HOME, which
    SPLASH_DATA_DIR never moves), SPLASH_DATA_DIR (prepared models and the thinking key), TMPDIR (preparation scratch
    and the transient SSD KV cache), and a Hugging Face home inside HOME with the Hub offline."""
    pin = catalog.runtime_pin(model_id)
    home = DATA / pin["home"]
    return {"HOME": str(home), "SPLASH_DATA_DIR": str(DATA / "runtime/splash-data"), "TMPDIR": str(CACHE / "splash-tmp") + "/",
            "HF_HOME": str(home / ".cache/huggingface"), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}


def server_command(model_id: str) -> tuple[list[str], dict[str, str]]:
    """Splash-m1 serving one model from Q4's assets root: the MLX target directory and the DFlash2 draft directory
    Splash requires (never production DwarfStar's Qwen3.8 draft), its port, served id and context. The vision tower
    lives in the target directory; serve.language_only (true until M4) leaves it unloaded.

    A GGUF target (M17, Splash's GGUF path as M9 used it) names the folder holding its shards (serve.gguf_dir) and its
    vision projector (serve.mmproj, a local GGUF serves text only unless the projector is named); everything else is
    the same command."""
    model = catalog.model(model_id)
    root = runtime_directory(model_id)
    assets = catalog.asset_paths(model_id)
    serve = model.get("serve", {})
    gguf = model.get("format") == "gguf"
    model_dir = assets["target"] / serve["gguf_dir"] if gguf and serve.get("gguf_dir") else assets["target"]
    argv = [
        str(root / "python/bin/python3"), "-u", str(root / "install/launcher.py"), "serve",
        "--model", model["splash_model_name"],
        "--model-dir", str(model_dir),
    ]
    if gguf and serve.get("mmproj") and not serve.get("language_only", True):
        argv += ["--mmproj", str(assets["target"] / serve["mmproj"])]
    argv += ["--draft-model", str(assets["draft"])]
    if serve.get("language_only", True):
        argv += ["--language-only"]
    argv += [
        "--offline", "--no-webui",
        "--host", "127.0.0.1", "--port", str(model["port"]),
        "--max-context", str(model["context"]),
        "--served-model-name", model["served_model_id"],
    ]
    if serve.get("verify_rows"):
        argv += ["--verify-rows", serve["verify_rows"]]
    return argv, splash_environment(model_id)


def runtime_config(model_id: str) -> dict:
    model = catalog.model(model_id)
    pin = catalog.runtime_pin(model_id)
    manifest = runtime_manifest(model_id)
    argv, environment = server_command(model_id)
    return {
        "generated_from": "config/models/" + model_id + ".json",
        "model_key": model_id,
        "source": pin["source"],
        "runtime": pin["name"],
        "runtime_build": pin["id"],
        "model": model["display_name"],
        "model_id": model["served_model_id"],
        "quant": model["quantization"]["label"],
        "endpoint": f"http://127.0.0.1:{model['port']}/v1",
        "port": model["port"],
        "context": model["context"],
        "max_output": model["max_output"],
        "thinking": True,
        "reasoning_effort": "per profile",
        "reasoning_efforts": model["reasoning_efforts"],
        "speculative": model["backend"]["speculative"],
        "sampling": model["sampling"],
        "argv": argv,
        "environment": environment,
        "server_sha256": manifest["binary_sha256"],
        "shader_sha256": manifest["shader_sha256"],
        "adapter_sha256": manifest["adapter_sha256"],
        "model_files": {role: str(path) for role, path in catalog.asset_paths(model_id).items()},
        "backend": {k: model["backend"][k] for k in ("id", "kind", "release")},
        "scratch_directory": str(scratch_root()),
        "memory": model["memory"],
    }


def provider_yaml(profile_id: str) -> str:
    profile = catalog.profile(profile_id)
    model = catalog.model(profile["model"])
    effort = profile["reasoning_effort"]
    sampling = model["sampling"]
    lines = [
        "providers:",
        "  dsq4-local:",
        f"    baseUrl: http://127.0.0.1:{model['port']}/v1",
        "    api: openai-completions",
        "    auth: none",
        "    models:",
        f"      - id: {model['served_model_id']}",
        f"        name: {profile['label']}",
        f"        contextWindow: {model['context']}",
        f"        maxContextWindow: {model['context']}",
        # The agent's own per-request ceiling (M7), not the model's: direct API requests keep max_output.
        f"        maxTokens: {model['agent']['output']['max_tokens']}",
    ]
    if effort == "off":
        lines += ["        reasoning: false"]
    else:
        lines += [
            "        reasoning: true",
            "        thinking:",
            "          mode: effort",
            f"          efforts: [{effort}]",
            f"          defaultLevel: {effort}",
        ]
    lines += [
        "        compat:",
        "          supportsReasoningEffort: true",
        "          reasoningContentField: reasoning_content",
        "          replayReasoningContent: true",
        "          supportsDeveloperRole: false",
        "          supportsForcedToolChoice: false",
        "          disableReasoningOnToolChoice: false",
        "          disableReasoningWithTools: false",
        "          thinkingFormat: qwen-chat-template",
        "          qwenTemplateReasoningEffort: true",
        "          extraBody:",
    ]
    if effort == "off":
        lines += ["            reasoning_effort: none", "            chat_template_kwargs: {enable_thinking: false}"]
    else:
        lines += [
            f"            reasoning_effort: {effort}",
            f"            chat_template_kwargs: {{enable_thinking: true, reasoning_effort: {effort}}}",
        ]
    lines += [
        f"            temperature: {float(sampling['temperature'])}",
        f"            top_p: {sampling['top_p']}",
        f"            top_k: {sampling['top_k']}",
        # Splash closes a thinking request's reasoning at this many tokens (ignored when thinking is off).
        f"            thinking_token_budget: {model['agent']['output']['thinking_token_budget']}",
        f"            min_p: {float(sampling['min_p'])}",
        "        imageInputDecoder: stb",
        # Images only when Splash serves the tower AND image input was validated live (serve.image_input).
        "        input: [text, image]" if catalog.image_input(profile["model"]) else "        input: [text]",
        "        cost: {input: 0, output: 0, cacheRead: 0, cacheWrite: 0}",
    ]
    return "\n".join(lines) + "\n"


# The provider lines a profile's reasoning effort decides; everything else must be the same in every profile.
EFFORT_LINE = re.compile(r"name: |reasoning|thinking:|mode: effort|efforts: |defaultLevel: |enable_thinking")


def profile_problems(model_id: str) -> list[str]:
    """What is wrong with a model's reasoning profiles: one profile per catalog effort, each provider pinning its own
    effort (off: thinking disabled), and nothing else differing between them (endpoint, served model, context, sampling,
    input modalities, compatibility settings). Read-only."""
    model, rows = catalog.model(model_id), catalog.profiles(model_id)
    efforts = [row["reasoning_effort"] for row in rows]
    problems = []
    if sorted(efforts) != sorted(model["reasoning_efforts"]) or len(set(efforts)) != len(efforts):
        problems.append(f"profiles {efforts} do not match the model's efforts {model['reasoning_efforts']}")
    rest = {}
    for row in rows:
        effort, text = row["reasoning_effort"], provider_yaml(row["id"])
        wanted = (["reasoning: false", "reasoning_effort: none", "enable_thinking: false"] if effort == "off" else
                  [f"efforts: [{effort}]", f"reasoning_effort: {effort}", f"enable_thinking: true, reasoning_effort: {effort}"])
        if any(line not in text for line in wanted):
            problems.append(f"{row['id']}: its provider does not pin reasoning effort {effort}")
        rest[row["id"]] = "\n".join(line for line in text.splitlines() if not EFFORT_LINE.search(line))
    if len(set(rest.values())) > 1:
        problems.append("profiles differ in more than their reasoning effort")
    return problems


def agent_profiles(model_id: str) -> dict:
    """The agent-facing profile registry for one model (read by the ACP extensions)."""
    model = catalog.model(model_id)
    rows = catalog.profiles(model_id)
    agent = model["agent"]
    return {
        "generated_from": "config/profiles.json",
        "default": next((row["id"] for row in rows if row.get("default")), rows[0]["id"]),
        "active_profiles": [row["id"] for row in rows],
        "profiles": {
            row["id"]: {
                "name": row["label"],
                "model": model_id,
                "policy": row.get("policy", agent["policy"]),
                "prompt": agent["prompt"],
                "prompt_mode": agent["prompt_mode"],
                "features": agent["features"],
                "reasoning_effort": row["reasoning_effort"],
                "provider_config": f"acp/providers/{row['id']}.yml",
                "state_namespace": row["state_namespace"],
                "output_guard": {k: v for k, v in agent["repetition_guard"].items() if k != "why"},
                "edit_mode": agent["edit_mode"],
                "history_policy": agent["history_policy"],
            }
            for row in rows
        },
    }


def expected(model_id: str) -> dict[str, str]:
    """Relative path -> exact content of every generated file for a model."""
    files = {
        "runtime.json": json.dumps(runtime_config(model_id), indent=2) + "\n",
        "acp/profiles.json": json.dumps(agent_profiles(model_id), indent=2) + "\n",
    }
    rows = catalog.profiles(model_id)
    for row in rows:
        files[f"acp/providers/{row['id']}.yml"] = provider_yaml(row["id"])
    files["acp/models.yml"] = provider_yaml(rows[0]["id"])
    return files


# --------------------------------------------------------------- checkout-local links
#
# Shared state (models, runtimes, Q4's agent copy, the data root, manifests) is prepared once per Mac. Each checkout
# also needs three git-ignored links of its own, which no shared state can stand in for: agent-tools keeps its mutable
# state in DATA and its browser cache in CACHE, and the ACP transport imports Q4's own Oh My Pi sources through
# acp/vendor/omp (never the global install). Every setup run verifies them in the checkout it runs from, whatever the
# shared state says (M15: a second checkout on a Mac with Q4 data had none, because setup only generated when the
# shared configuration had drifted).
VENDOR_LINK = "acp/vendor/omp"


def checkout_link_targets() -> dict[str, Path]:
    """Checkout-relative link -> the path it must point at, from Q4's path layer (never a hard-coded home)."""
    from dsq4.paths import omp_packages

    return {"agent-tools/state": STATE / "agent-tools", "agent-tools/cache": CACHE / "agent-tools", VENDOR_LINK: omp_packages()}


def temporary_roots() -> bool:
    """Roots overridden in the environment (tests, scratch runs): the checkout's links belong to its configured roots,
    so such a run never creates, re-points or removes them, or production's agents would follow a test."""
    return any(os.environ.get(v) for v in ("DSQ4_DATA", "DSQ4_CACHE"))


def link_state(link: Path, target: Path) -> str:
    """ok, missing, wrong (a link to another existing place), broken (a link to nothing), target missing, or
    not a link (a real file or folder, which Q4 never replaces)."""
    if link.is_symlink():
        pointed = Path(os.readlink(link))
        pointed = pointed if pointed.is_absolute() else link.parent / pointed
        if os.path.normpath(pointed) != os.path.normpath(target):
            return "wrong" if link.exists() else "broken"
        return "ok" if target.exists() else "target missing"
    return "not a link" if link.exists() else "missing"


def _agent_tree_ready(target: Path) -> str | None:
    """Why the vendor link's target cannot be used yet, or None. Q4's own copy must carry its import record at the
    pinned version; a configured omp_packages override only has to exist."""
    from dsq4 import agent_runtime
    from dsq4.paths import AGENT_RUNTIME

    if not target.is_dir():
        return "Q4's agent runtime is not installed (bin/dsq4 agent-runtime acquire --yes)"
    if os.path.normpath(target) == os.path.normpath(AGENT_RUNTIME / "node_modules/@oh-my-pi"):
        record = agent_runtime.provenance(AGENT_RUNTIME)
        if not record or record.get("version") != agent_runtime.pin()["version"]:
            return "Q4's agent runtime has no import record at the pinned version (bin/dsq4 agent-runtime verify)"
    return None


def ensure_checkout_links(code: Path | None = None, targets: dict[str, Path] | None = None, apply: bool = True) -> list[dict]:
    """Verify, and with ``apply`` create or repair, this checkout's links. A missing link is created; a link that
    points elsewhere or at nothing is replaced (a symbolic link is Q4's generated state); a real file or folder in
    its place is refused and left alone; a correct link is not touched (no rewrite, no timestamp change)."""
    code = Path(code or CODE)
    targets = targets or checkout_link_targets()
    rows = []
    for name, target in targets.items():
        link = code / name
        state = link_state(link, target)
        row = {"link": name, "target": str(target), "state": state, "action": "none"}
        if name != VENDOR_LINK and state in ("missing", "wrong", "broken", "target missing") and apply:
            target.mkdir(parents=True, exist_ok=True)  # agent-tools' own folders in DATA and CACHE
            state = link_state(link, target) if state == "target missing" else state
        if state == "not a link":
            row["action"] = "refused"
            row["detail"] = "a real file or folder is in the link's place; it is never replaced (move it aside, then run setup)"
        elif state in ("missing", "wrong", "broken") or (state == "target missing" and name == VENDOR_LINK):
            problem = _agent_tree_ready(target) if name == VENDOR_LINK else None
            if problem:
                row["action"], row["detail"] = "unavailable", problem
            elif apply:
                if link.is_symlink():
                    link.unlink()  # only ever a symbolic link: Q4's own generated state
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target)
                row["action"] = "created" if state == "missing" else "repaired"
            else:
                row["action"] = "would create" if state == "missing" else "would repair"
        rows.append(row)
    return rows


def link_agent_tool_data() -> list[dict]:
    """`generate` and `setup`: this checkout's links, unless the roots are temporary (then only the target folders
    are made, and the checkout is left exactly as it was)."""
    targets = checkout_link_targets()
    if temporary_roots():
        for name in ("agent-tools/state", "agent-tools/cache"):
            targets[name].mkdir(parents=True, exist_ok=True)
        return []
    return ensure_checkout_links(targets=targets)


def generate(model_id: str) -> dict:
    link_agent_tool_data()
    root = instance(model_id)
    for name in MUTABLE_DIRECTORIES:
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / "state").chmod(0o700)
    written = []
    for relative, text in expected(model_id).items():
        path = root / relative
        if not path.exists() or path.read_text() != text:
            atomic_write(path, text)
            written.append(relative)
    stale = [p.name for p in (root / "acp/providers").glob("*.yml") if f"acp/providers/{p.name}" not in expected(model_id)]
    for name in stale:
        (root / "acp/providers" / name).unlink()
    return {"model": model_id, "root": str(root), "written": written, "removed": stale}


def check(model_id: str) -> list[str]:
    """Names of generated files that are missing or differ from the catalog."""
    root = instance(model_id)
    problems = []
    for relative, text in expected(model_id).items():
        path = root / relative
        if not path.is_file():
            problems.append(relative + ": missing")
        elif path.read_text() != text:
            problems.append(relative + ": differs from the catalog")
    return problems


def output_controls(model_id: str) -> dict:
    """M7's agent output controls as the agent will actually load them: each generated provider's per-request ceiling
    and reasoning budget, each generated profile's repetition-guard settings, and the guard's code in the transport.
    Also how often the guard has fired on this machine (state/output-guard.jsonl: scalars only, never text)."""
    model = catalog.model(model_id)
    output, guard = model["agent"]["output"], {k: v for k, v in model["agent"]["repetition_guard"].items() if k != "why"}
    root, problems = instance(model_id), []
    for row in catalog.profiles(model_id):
        path = root / f"acp/providers/{row['id']}.yml"
        text = path.read_text() if path.is_file() else ""
        if f"maxTokens: {output['max_tokens']}\n" not in text or f"thinking_token_budget: {output['thinking_token_budget']}\n" not in text:
            problems.append(f"{row['id']}: the generated provider does not carry the agent's output limits")
    try:
        registry = json.loads((root / "acp/profiles.json").read_text())
        if any(p.get("output_guard") != guard for p in registry["profiles"].values()):
            problems.append("a generated profile's repetition guard differs from the catalog")
    except (OSError, ValueError, KeyError):
        problems.append("acp/profiles.json is missing or unreadable")
    transport = CODE / "acp" / "transport.ts"
    if not (CODE / "acp" / "repetition-guard.ts").is_file() or "RepetitionGuard" not in transport.read_text():
        problems.append("the agent transport does not load the repetition guard")
    fired, last = 0, None
    try:
        lines = [json.loads(line) for line in (root / "state" / "output-guard.jsonl").read_text().splitlines() if line.strip()]
        fired, last = len(lines), (lines[-1] if lines else None)
    except (OSError, ValueError):
        pass
    return {"problems": problems, "max_tokens": output["max_tokens"], "thinking_token_budget": output["thinking_token_budget"],
            "api_max_output": model["max_output"], "guard": guard, "fired": fired, "last": last}


# --------------------------------------------------------------------- assets


def verify_assets(model_id: str, full_hash: bool = False) -> dict:
    """Check the model files against the catalog and record their identity.

    Size is always checked. With ``full_hash`` the SHA-256 is recomputed;
    otherwise a previously verified file is accepted while its size and
    modification time are unchanged.
    """
    model = catalog.model(model_id)
    manifest_path = instance(model_id) / "assets.json"
    try:
        previous = {row["role"]: row for row in json.loads(manifest_path.read_text())["files"]}
    except (OSError, ValueError, KeyError):
        previous = {}
    rows, errors = [], []
    for role, asset in model["assets"].items():
        path = ASSETS / asset["path"]
        if asset.get("kind") == "directory":
            from dsq4 import acquire

            checked = acquire.verify_model(model_id, full=full_hash)["roles"][role]
            if checked["problems"]:
                errors.extend(f"{role}: {problem}" for problem in checked["problems"])
                continue
            marker = (path / acquire.COMPLETE).stat()
            rows.append({"role": role, "path": str(path), "bytes": asset["bytes"], "mtime_ns": marker.st_mtime_ns,
                         "marker": str(path / acquire.COMPLETE), "sha256": asset["sha256"]})
            continue
        if not path.is_file():
            errors.append(f"{role}: missing {asset['path']}")
            continue
        info = path.stat()
        if info.st_size != asset["bytes"]:
            errors.append(f"{role}: size {info.st_size} differs from catalog {asset['bytes']}")
            continue
        old = previous.get(role, {})
        unchanged = old.get("bytes") == info.st_size and old.get("mtime_ns") == info.st_mtime_ns and old.get("sha256") == asset["sha256"]
        if full_hash or not unchanged:
            digest = sha256_file(path)
            if digest != asset["sha256"]:
                errors.append(f"{role}: SHA-256 {digest} differs from catalog")
                continue
        rows.append({"role": role, "path": str(path), "bytes": info.st_size, "mtime_ns": info.st_mtime_ns, "sha256": asset["sha256"]})
    result = {"schema": 1, "model": model_id, "verified": not errors, "verified_at": time.time(), "files": rows, "errors": errors}
    if not errors:
        atomic_write(manifest_path, json.dumps(result, indent=2) + "\n")
    return result


def assets_current(model_id: str) -> None:
    """Cheap pre-start check: the verified files are still the same files."""
    manifest_path = instance(model_id) / "assets.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        raise RuntimeError(f"Model files are not verified yet. Run `dsq4 assets --model {model_id}`.") from None
    if not manifest.get("verified"):
        raise RuntimeError("Model files failed verification; nothing was started.")
    configured = sorted(str(p) for p in catalog.asset_paths(model_id).values())
    if sorted(row["path"] for row in manifest["files"]) != configured:
        raise RuntimeError(f"Verified model files differ from the catalog (the pin changed); run `dsq4 model acquire --yes` "
                           f"or `dsq4 assets --model {model_id}`.")
    for row in manifest["files"]:
        if row.get("marker"):
            if os.stat(row["marker"]).st_mtime_ns != row["mtime_ns"]:
                raise RuntimeError(f"Model directory changed since verification: {row['path']}")
            continue
        info = os.stat(row["path"])
        if info.st_size != row["bytes"] or info.st_mtime_ns != row["mtime_ns"]:
            raise RuntimeError(f"Model file changed since verification: {row['path']}")


def code_reference(relative: str) -> Path:
    return CODE / relative
