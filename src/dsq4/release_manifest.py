"""The release manifest: what a DwarfStar Q4 release is, enough to rebuild an installation and check one against it.

    dsq4 release-manifest                    print the manifest built from this checkout's pins (deterministic)
    dsq4 release-manifest --write            write it to release/manifest.json (once per release; it is committed)
    dsq4 release-manifest --verify [--full]  the committed manifest equals this checkout's pins, and the installation
                                             matches it: model and draft files (sizes, or every SHA-256 with --full),
                                             the Splash files, Q4's agent copy, the Workstation app's identity.
                                             Nothing is downloaded or written.

The manifest is content, not history: pins, hashes, identifiers and schema versions, serialized with sorted keys, no
timestamps and no absolute paths (asset paths are relative to the assets root). It cannot name its own commit, since
it is part of that commit: the annotated tag names the commit, and the seal (outside the repository) records both
the commit and this file's SHA-256.
"""
from __future__ import annotations

import hashlib
import json
import plistlib
import sys

from dsq4 import __version__, catalog, identity, migrations, paths

SCHEMA = 1
PATH = paths.CODE / "release" / "manifest.json"
PROVENANCE = {"ancestor": "DwarfStar", "ancestor_tag": "v1.1.1",
              "ancestor_commit": "7645db7d36692ff119c4e077fab3e3f8944735ba",
              "ancestor_tag_object": "2aa1b72036879bdb85a7bfc9e5c9895c2e24ffe0",
              "provenance_tag_here": "dwarfstar-v1.1.1"}
CATALOG_FILES = ("config/profiles.json", "config/runtimes.json", "config/runtime-policy.json", "config/models/qwen4.json",
                 "acp/omp-lock/pin.json", "acp/omp-patch.json")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def serialize(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=1, ensure_ascii=False) + "\n").encode()


def build() -> dict:
    from dsq4 import agent_patch, agent_runtime, seal, telemetry
    from dsq4.telemetry import inference

    models = {}
    for model_id, model in catalog.models().items():
        runtime = catalog.runtime_pin(model_id)
        models[model_id] = {
            "display_name": model["display_name"], "served_model_id": model["served_model_id"],
            "upstream": {k: model["source"][k] for k in ("repository", "revision", "license") if k in model["source"]},
            "assets": {role: {"repository": a["repository"], "revision": a["revision"], "path": a["path"], "bytes": a["bytes"],
                              "license": a.get("license"), "files": a["files"]} for role, a in model["assets"].items()},
            "runtime": runtime["id"], "context": model["context"], "max_output": model["max_output"],
        }
    runtimes = {}
    for runtime_id, pin in catalog.load()["runtimes"]["runtimes"].items():
        artifact = pin["release_artifacts"][pin["release_tarball"]]
        runtimes[runtime_id] = {"release": pin["release"], "source": catalog.load()["runtimes"]["source"],
                                "tarball": {"name": pin["release_tarball"], "url": artifact["url"], "bytes": artifact["bytes"],
                                            "sha256": artifact["sha256"]},
                                "directory": pin["directory"], "binary_sha256": pin["binary_sha256"],
                                "shader_sha256": pin["shader_sha256"], "adapter_sha256": pin["adapter_sha256"]}
    lock, patch = agent_runtime.pin(), agent_patch.spec()
    return {
        "schema": SCHEMA, "product": identity.PRODUCT, "product_id": identity.PRODUCT_ID,
        "version": __version__, "tag": f"v{__version__}", "provenance": PROVENANCE,
        "models": models, "runtimes": runtimes,
        "agent": {"package": lock["package"], "version": lock["version"], "lockfile_sha256": lock["lockfile_sha256"],
                  "package_json_sha256": lock["package_json_sha256"], "files_without_cli": lock["files_without_cli"],
                  "tree_sha256_without_cli": lock["tree_sha256_without_cli"], "patch": patch["name"],
                  "stock_cli_sha256": patch["stock_sha256"], "patched_cli_sha256": patch["patched_sha256"]},
        "app": {"name": identity.APP_NAME, "bundle": identity.APP_BUNDLE, "bundle_id": identity.BUNDLE_ID,
                "executable": identity.EXECUTABLE, "version": __version__},
        "identity": {"ports": {"models": {m_id: m["port"] for m_id, m in catalog.models().items()}, "service": identity.SERVICE_PORT,
                               "telemetry": identity.TELEMETRY_PORT},
                     "env_prefix": identity.ENV_PREFIX, "zed_prefix": identity.ZED_PREFIX,
                     "agent_state_prefix": identity.AGENT_STATE_PREFIX, "backup": {"kind": identity.BACKUP_KIND, "product": identity.BACKUP_PRODUCT}},
        "profiles": {"default": catalog.default_profile()["id"],
                     "available": {p["id"]: {"model": p["model"], "reasoning_effort": p["reasoning_effort"]} for p in catalog.profiles()}},
        "catalog_sha256": {name: _sha((paths.CODE / name).read_bytes()) for name in CATALOG_FILES},
        "schemas": {"release_manifest": SCHEMA, "seal": seal.SCHEMA, "backup_format": _backup_format(),
                    "telemetry_events": telemetry.SCHEMA_VERSION, "inference": inference.SCHEMA,
                    **{f"data.{kind}": version for kind, version in migrations.CURRENT.items()}},
    }


def _backup_format() -> int:
    from dsq4 import backup

    return backup.FORMAT


def digest(value: dict | None = None) -> str:
    return _sha(serialize(value if value is not None else build()))


def _app_identity() -> dict:
    try:
        info = plistlib.loads((paths.workstation_app() / "Contents" / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return {}
    return {"bundle_id": info.get("CFBundleIdentifier"), "executable": info.get("CFBundleExecutable"),
            "name": info.get("CFBundleName"), "version": info.get("CFBundleShortVersionString"),
            "revision": info.get("DwarfStarQ4Revision")}


def verify(full: bool = False) -> dict:
    """The committed manifest against this checkout, then the installation against the manifest."""
    from dsq4 import acquire, agent_runtime

    problems = []
    if not PATH.is_file():
        return {"ok": False, "problems": [f"no release manifest at {PATH.relative_to(paths.CODE)}"]}
    committed = json.loads(PATH.read_text())
    current = build()
    differing = sorted(k for k in set(committed) | set(current) if committed.get(k) != current.get(k))
    if differing:
        problems.append("the committed manifest differs from this checkout's pins in: " + ", ".join(differing))
    checked = {}
    for model_id in committed.get("models", {}):
        result = acquire.verify_model(model_id, full=full)
        checked[f"{model_id} files"] = "ok (every SHA-256)" if result["ok"] and full else "ok (sizes)" if result["ok"] else "FAILED"
        if not result["ok"]:
            problems.append(f"{model_id}: " + "; ".join(f"{role}: {r.get('problems')}" for role, r in result["roles"].items() if r.get("problems")))
    for runtime_id, pin in committed.get("runtimes", {}).items():
        root = paths.ASSETS / pin["directory"]
        expected = {"engine/splash": pin["binary_sha256"], **{f"engine/{k}": v for k, v in pin["shader_sha256"].items()},
                    **pin["adapter_sha256"]}
        wrong = [name for name, sha in expected.items() if not (root / name).is_file() or _sha((root / name).read_bytes()) != sha]
        checked[f"{runtime_id} files"] = "ok" if not wrong else "FAILED"
        if wrong:
            problems.append(f"{runtime_id}: missing or different: {', '.join(wrong)}")
    agent = agent_runtime.verify()
    checked["agent runtime"] = "ok" if agent["ok"] else "FAILED"
    if not agent["ok"]:
        problems.append(f"agent runtime: pin {agent.get('pin')}, bundle {agent.get('cli_state')}, record {agent.get('q4_record')}, "
                        f"changed {agent.get('changed_files')}")
    app = _app_identity()
    wanted = committed.get("app", {})
    mismatched = [k for k in ("bundle_id", "executable", "name", "version") if app.get(k) != wanted.get(k)]
    checked["app"] = f"ok ({app.get('version')}, {app.get('revision')})" if app and not mismatched else "FAILED"
    if not app:
        problems.append("the Workstation app is not installed")
    elif mismatched:
        problems.append("the Workstation app's " + ", ".join(f"{k} is {app.get(k)!r}, expected {wanted.get(k)!r}" for k in mismatched))
    return {"ok": not problems, "manifest": str(PATH.relative_to(paths.CODE)), "manifest_sha256": _sha(PATH.read_bytes()),
            "version": committed.get("version"), "full_hash": full, "checked": checked, "problems": problems,
            "installed_app_revision": app.get("revision")}


def main(argv: list[str]) -> int:
    if "--verify" in argv:
        result = verify(full="--full" in argv)
        print(json.dumps(result, indent=1))
        return 0 if result["ok"] else 1
    value = build()
    if "--write" in argv:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_bytes(serialize(value))
        print(json.dumps({"ok": True, "manifest": str(PATH.relative_to(paths.CODE)), "sha256": digest(value)}, indent=1))
    else:
        sys.stdout.write(serialize(value).decode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
