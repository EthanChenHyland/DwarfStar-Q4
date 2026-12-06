"""DwarfStar Q4's own pinned Oh My Pi agent runtime, in <assets>/Tools/omp.

Production DwarfStar runs the agent from the global Bun install (~/.bun/install/global), which it patched and whose
bundle hash it pins; touching it would stop production's agent. Q4 therefore keeps a separate copy and never resolves
the agent from the global install or from $PATH (dsq4.paths.omp, dsq4.paths.omp_packages).

    dsq4 agent-runtime                  report: location, version, provenance, Q4 patch state, integrity
    dsq4 agent-runtime import [SOURCE]  copy the known-good tree (default: the global install, only read) into
                                        <assets>/Tools/omp; refuses if the copy exists. Writes PROVENANCE.json with
                                        the source path and the SHA-256 of every file, before and after the copy
    dsq4 agent-runtime verify           re-hash the copy: every file must match the import except dist/cli.js,
                                        which must match Q4's own patch record

The copy is an APFS clone (cp -c), so it is independent of the source: Q4's later edits to its copy never reach it.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from dsq4 import paths
from dsq4.identity import real_home

PROVENANCE = "PROVENANCE.json"
PACKAGE = "@oh-my-pi/pi-coding-agent"
VERSION = "18.4.5"
CLI = Path("node_modules") / PACKAGE / "dist/cli.js"


def default_source() -> Path:
    return real_home() / ".bun/install/global"


def tree_manifest(root: Path) -> dict[str, str]:
    """relative path -> SHA-256 for every regular file (symbolic links recorded by their target)."""
    manifest = {}
    for directory, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            path = Path(directory) / name
            relative = str(path.relative_to(root))
            if path.is_symlink():
                manifest[relative] = "link:" + os.readlink(path)
                continue
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
            manifest[relative] = digest.hexdigest()
    return manifest


def manifest_digest(manifest: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\t{v}\n" for k, v in sorted(manifest.items())).encode()).hexdigest()


def import_from(source: Path | None = None, target: Path | None = None) -> dict:
    source = Path(source or default_source())
    target = paths.require_isolated(Path(target or paths.AGENT_RUNTIME), "The agent runtime target")
    if target.exists():
        raise FileExistsError(f"{target} exists; DwarfStar Q4 never overwrites its agent runtime (move it away to re-import)")
    package = json.loads((source / "node_modules" / PACKAGE / "package.json").read_text())
    if package.get("version") != VERSION:
        raise ValueError(f"the source holds {PACKAGE} {package.get('version')}; DwarfStar Q4 pins {VERSION}")
    before = tree_manifest(source)
    partial = target.with_name(target.name + ".partial")
    if partial.exists():
        raise FileExistsError(f"{partial} exists from an interrupted import; remove it first")
    partial.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/bin/cp", "-c", "-R", "-p", str(source), str(partial)], check=True)  # APFS clone; reads the source only
    copied = tree_manifest(partial)
    after = tree_manifest(source)
    if before != after:
        raise RuntimeError("the source changed during the import; the partial copy is left for inspection")
    if copied != before:
        raise RuntimeError("the copy differs from the source; the partial copy is left for inspection")
    record = {
        "schema": 1, "product": "dwarfstar-q4", "package": PACKAGE, "version": VERSION,
        "source": str(source), "imported_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": len(copied), "tree_sha256": manifest_digest(copied),
        "source_cli_sha256": copied[str(CLI)],
        "note": "Copied (APFS clone) from the install production DwarfStar uses, which was only read. The source's "
                "dist/cli.js carries production DwarfStar's edits; Q4 reverts them in its copy and applies its own "
                "(dsq4 agent-patch --apply). Every other file must stay byte-identical to this manifest.",
        "manifest": copied,
    }
    (partial / PROVENANCE).write_text(json.dumps(record, indent=1) + "\n")
    partial.rename(target)
    return {k: v for k, v in record.items() if k != "manifest"} | {"target": str(target)}


def provenance(target: Path | None = None) -> dict | None:
    try:
        return json.loads((Path(target or paths.AGENT_RUNTIME) / PROVENANCE).read_text())
    except (OSError, ValueError):
        return None


def verify(target: Path | None = None) -> dict:
    """Every imported file unchanged except dist/cli.js; that one must be Q4's patched bundle as recorded."""
    from dsq4 import agent_patch

    target = Path(target or paths.AGENT_RUNTIME)
    record = provenance(target)
    if record is None:
        return {"ok": False, "state": "missing", "target": str(target), "remedy": "bin/dsq4 agent-runtime import"}
    current = tree_manifest(target)
    current.pop(PROVENANCE, None)
    expected = dict(record["manifest"])
    changed = sorted(k for k in set(current) | set(expected) if current.get(k) != expected.get(k) and k != str(CLI))
    cli = target / CLI
    try:
        runtime = json.loads((paths.SHARED_CONFIG / agent_patch.RUNTIME_RECORD).read_text())
    except (OSError, ValueError):
        runtime = None
    cli_sha = current.get(str(CLI))
    cli_state = agent_patch.state(cli.read_text(encoding="utf-8")) if cli.is_file() else "missing"
    recorded = bool(runtime) and runtime.get("cli_sha256") == cli_sha and Path(runtime.get("cli", "")) == Path(os.path.realpath(cli))
    return {"ok": not changed and cli_state == "patched" and recorded, "target": str(target), "version": record["version"],
            "files": len(expected), "changed_files": changed[:20], "cli_state": cli_state,
            "cli_sha256": cli_sha, "q4_record": "matches" if recorded else ("stale" if runtime else "missing"),
            "source": record["source"], "source_cli_sha256": record["source_cli_sha256"]}


def report() -> dict:
    record = provenance()
    if record is None:
        return {"ok": False, "state": "not imported", "target": str(paths.AGENT_RUNTIME),
                "remedy": "bin/dsq4 agent-runtime import, then bin/dsq4 agent-patch --apply"}
    from dsq4 import agent_patch

    cli = paths.AGENT_RUNTIME / CLI
    state = agent_patch.state(cli.read_text(encoding="utf-8")) if cli.is_file() else "missing"
    return {"ok": state == "patched", "state": state, "target": str(paths.AGENT_RUNTIME), "version": record["version"],
            "imported_utc": record["imported_utc"], "source": record["source"], "files": record["files"]}


def main(argv: list[str]) -> int:
    try:
        if argv[:1] == ["import"]:
            result = {"ok": True, **import_from(Path(argv[1]) if len(argv) > 1 else None)}
        elif argv[:1] == ["verify"]:
            result = verify()
        else:
            result = report()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, indent=1))
        return 1
    print(json.dumps(result, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
