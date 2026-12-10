"""DwarfStar Q4's scoped edits to ITS OWN copy of the Oh My Pi agent bundle, applied from data in the repository.

Q4 never edits the global Oh My Pi install (~/.bun/install/global): production DwarfStar patched that one and pins its
hash, so any change there would stop production's agent. Q4's copy lives in <assets>/Tools/omp (dsq4.agent_runtime),
and every write here is refused unless the bundle is inside it.

A copy taken from the global install arrives carrying production DwarfStar's edits ("dwarfstar-patched"). Q4 reverts
those in its copy with production's own v1.1.1 spec (acp/provenance/dwarfstar-v1.1.1-omp-patch.json), checks that the
result is the exact stock bundle (its SHA-256 equals the spec's stock reference), then applies Q4's edits.

    dsq4 agent-patch            report the installed bundle's state (stock, patched, legacy, unknown)
    dsq4 agent-patch --apply    patch a stock bundle, or migrate a legacy one; then write permission-runtime.json
    dsq4 agent-patch --revert   restore the stock bundle from the edits (exactly: the stock hash is verified)

The edits are four exact snippet replacements in the agent's dist/cli.js (acp/omp-patch.json), each found exactly
once. They take effect only under the environment bin/dsq4-acp sets (DSQ4_PERMISSION_POLICY,
DSQ4_APPROVAL_MODE, DSQ4_PERMISSION_MODULE); any other use of the agent behaves exactly as upstream.
Nothing is downloaded. A bundle in a state this file does not describe is never modified.

permission-runtime.json (in the data root's config) records the patched bundle's hash; the ACP launcher refuses to
start an agent whose bundle no longer matches it, so an agent update cannot silently drop the approval scoping.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

from dsq4 import paths
from dsq4.paths import CODE

SPEC = CODE / "acp" / "omp-patch.json"
RUNTIME_RECORD = "permission-runtime.json"
POLICY = "dsq4-approval-v2"
MODULE_VARIABLE = "DSQ4_PERMISSION_MODULE"


FOREIGN_SPEC = CODE / "acp" / "provenance" / "dwarfstar-v1.1.1-omp-patch.json"


def spec() -> dict:
    return json.loads(SPEC.read_text())


def foreign_spec() -> dict:
    """Production DwarfStar 1.1.1's edits, frozen: used only to recognise and revert them in Q4's own copy."""
    return json.loads(FOREIGN_SPEC.read_text())


def require_q4_bundle(cli: Path) -> Path:
    """Refuse any bundle outside Q4's own agent runtime (in particular the global install production pins)."""
    resolved = Path(os.path.realpath(cli))
    paths.require_isolated(resolved, "The agent bundle")
    if not resolved.is_relative_to(Path(os.path.realpath(paths.AGENT_RUNTIME))):
        raise ValueError(f"{resolved} is not inside DwarfStar Q4's agent runtime ({paths.AGENT_RUNTIME}); Q4 edits only its own copy")
    return resolved


def bundle(packages: Path | None = None) -> Path:
    data = spec()
    root = (packages or paths.omp_packages()).parent  # .../node_modules/@oh-my-pi -> .../node_modules
    return root / data["package"] / data["file"]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _legacy(data: dict) -> list[dict]:
    home = str(Path.home())
    return [{**row, "p3_new": row["p3_new"].replace("{home}", home)} for row in data.get("legacy", [])]


def state(text: str, data: dict | None = None) -> str:
    """stock, patched, legacy or unknown, judged by the snippets themselves (each exactly once), so a bundle that differs
    elsewhere -- a fresh install, or one carrying another tool's unrelated edit -- is still recognised. The whole-file
    hashes in the spec are the reference states seen on the development machine, reported but not required."""
    data = data or spec()
    patches = data["patches"]
    if all(text.count(p["new"]) == 1 for p in patches) and not any(text.count(p["old"]) for p in patches):
        return "patched"
    others = [p for p in patches if p["id"] != "p3"]
    for row in _legacy(data):
        if text.count(row["p3_new"]) == 1 and all(text.count(p["new"]) == 1 for p in others):
            return "legacy"
    if all(text.count(p["old"]) == 1 for p in patches) and "DSQ4_" not in text and "DWARFSTAR_" not in text:
        return "stock"
    if data is not None and data.get("name") == spec().get("name"):
        foreign = foreign_spec()
        fp = foreign["patches"]
        if all(text.count(p["new"]) == 1 for p in fp) and not any(text.count(p["old"]) for p in fp):
            return "dwarfstar-patched"
    return "unknown"


def _replace(text: str, old: str, new: str, label: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"{label}: expected the snippet exactly once, found {text.count(old)}")
    return text.replace(old, new, 1)


def patched_text(text: str, data: dict | None = None) -> str:
    """The patched bundle from a stock or legacy one. Raises ValueError for anything else."""
    data = data or spec()
    current = state(text, data)
    if current == "patched":
        return text
    if current == "dwarfstar-patched":
        foreign = foreign_spec()
        for patch in reversed(foreign["patches"]):
            text = _replace(text, patch["new"], patch["old"], "dwarfstar " + patch["id"])
        if state(text, data) != "stock" or digest(text) != foreign["stock_sha256"]:
            raise ValueError("reverting production DwarfStar's edits did not reproduce the exact stock bundle; the copy is left untouched")
        current = "stock"
    if current == "legacy":
        legacy = next(row for row in _legacy(data) if text.count(row["p3_new"]) == 1)
        p3 = next(p for p in data["patches"] if p["id"] == "p3")
        text = _replace(text, legacy["p3_new"], p3["new"], "legacy p3")
    elif current == "stock":
        for patch in data["patches"]:
            text = _replace(text, patch["old"], patch["new"], patch["id"])
    else:
        raise ValueError("the agent bundle holds neither the stock nor a known DwarfStar Q4 form of every snippet; it is left untouched")
    if state(text, data) != "patched":
        raise ValueError("patching did not produce the expected snippets; the bundle is left untouched")
    return text


def stock_text(text: str, data: dict | None = None) -> str:
    data = data or spec()
    text = patched_text(text, data)  # normalise a legacy bundle first
    for patch in reversed(data["patches"]):
        text = _replace(text, patch["new"], patch["old"], patch["id"])
    if state(text, data) != "stock":
        raise ValueError("reverting did not reproduce the stock snippets")
    return text


def version_of(cli: Path) -> str | None:
    try:
        return json.loads((cli.parent.parent / "package.json").read_text()).get("version")
    except (OSError, ValueError):
        return None


def _write_atomic(path: Path, text: str) -> None:
    path = require_q4_bundle(path)
    temporary = path.with_name(path.name + ".dsq4-tmp")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, path.stat().st_mode & 0o777)
    temporary.replace(path)


def write_runtime_record(cli: Path, data: dict) -> dict:
    record = {
        "schema": 1,
        "policy": POLICY,
        "patch": data["name"],
        "omp_version": data["version"],
        "cli": str(cli),
        "cli_sha256": hashlib.sha256(cli.read_bytes()).hexdigest(),
        "module_variable": MODULE_VARIABLE,
        "scope": "DwarfStar Q4 sessions only (bin/dsq4-acp environment); other Oh My Pi uses keep upstream behaviour",
        "written_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    target = paths.SHARED_CONFIG / RUNTIME_RECORD
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, indent=1) + "\n")
    return record


def report() -> dict:
    data = spec()
    cli = bundle()
    if not cli.is_file():
        return {"ok": False, "state": "missing", "cli": str(cli),
                "remedy": "Create Q4's own agent runtime: bin/dsq4 agent-runtime acquire --yes (installs the pinned tree from acp/omp-lock "
                          "into <assets>/Tools/omp and patches it; never `bun add -g`, which would change the install production DwarfStar pins)"}
    if version_of(cli) != data["version"]:
        return {"ok": False, "state": "unsupported version", "version": version_of(cli), "expected": data["version"], "cli": str(cli),
                "remedy": f"The edits are written for {data['package']} {data['version']}; install that version or update acp/omp-patch.json"}
    text = cli.read_text(encoding="utf-8")
    current = state(text, data)
    reference = {data["stock_sha256"]: "stock reference", data["patched_sha256"]: "patched reference"}.get(digest(text), "differs from the references elsewhere")
    record_path = paths.SHARED_CONFIG / RUNTIME_RECORD
    try:
        record = json.loads(record_path.read_text())
    except (OSError, ValueError):
        record = None
    recorded = bool(record) and record.get("cli_sha256") == hashlib.sha256(cli.read_bytes()).hexdigest()
    return {"ok": current == "patched" and recorded, "state": current, "version": data["version"], "cli": str(cli),
            "whole_file": reference, "runtime_record": "matches" if recorded else ("stale" if record else "missing")}


def apply() -> dict:
    data = spec()
    cli = require_q4_bundle(bundle())
    if version_of(cli) != data["version"]:
        raise ValueError(f"agent {version_of(cli)} installed; the edits are written for {data['version']}")
    text = cli.read_text(encoding="utf-8")
    before = state(text, data)
    patched = patched_text(text, data)
    stock = stock_text(patched, data)
    if digest(stock) != data["stock_sha256"] or digest(patched) != data["patched_sha256"]:
        # The snippets alone would also match a bundle carrying another tool's edits (M14 found two in the shared global
        # install); Q4 patches only the pinned published bundle and leaves anything else untouched.
        raise ValueError(f"the agent bundle is not the pinned {data['version']} bundle (its stock form is {digest(stock)[:12]}, "
                         f"pinned {data['stock_sha256'][:12]}); it is left untouched. `bin/dsq4 agent-runtime acquire --yes` "
                         "installs the pinned tree")
    if patched != text:
        backups = paths.BACKUPS / "omp"
        backups.mkdir(parents=True, exist_ok=True)
        copy = backups / f"cli-{digest(text)[:16]}.js"
        if not copy.exists():
            shutil.copy2(cli, copy)  # the bundle as it was, for an exact manual restore
        _write_atomic(cli, patched)
    record = write_runtime_record(cli, data)
    return {"ok": True, "before": before, "after": state(cli.read_text(encoding="utf-8"), data), "record": record}


def revert() -> dict:
    data = spec()
    cli = require_q4_bundle(bundle())
    text = cli.read_text(encoding="utf-8")
    before = state(text, data)
    if before != "stock":
        _write_atomic(cli, stock_text(text, data))
    record = paths.SHARED_CONFIG / RUNTIME_RECORD
    record.unlink(missing_ok=True)  # the launcher must not trust an unpatched bundle
    return {"ok": True, "before": before, "after": state(cli.read_text(encoding="utf-8"), data)}


def main(argv: list[str]) -> int:
    try:
        result = apply() if "--apply" in argv else revert() if "--revert" in argv else report()
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, indent=1))
        return 1
    print(json.dumps(result, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
