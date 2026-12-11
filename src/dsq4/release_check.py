"""`dsq4 release-check`: is this checkout fit to tag and release? Loads no model and changes nothing.

    dsq4 release-check            every check; exit 1 if any fails
    dsq4 release-check --full     also re-hash every model and draft file (minutes; reads ~31 GiB)
    dsq4 release-check --json     the same as JSON

Checks: clean tree; branch and tag (an annotated v<version> tag at HEAD for a release); version consistency;
the runtime pin and its installed hashes; the model and draft files (sizes, or every SHA-256 with --full); the
release manifest (committed = this checkout's pins, installation = manifest); Q4's agent runtime (the pinned tree,
Q4's patched bundle); profiles and the default; no experimental artifact wired in; doctor (no blocking check);
isolation (doctor's Isolation group, no heavyweight runtime of either product); Zed's Q4 entries; storage (every
canonical asset referenced, nothing unexpected or unreferenced); no partial download; listeners (nothing on Q4's
ports while released, nothing on a non-loopback address); repository hygiene; documentation links; persistent data
at the current schemas (dry run); the seal (current schema, same tree, verifies); canonical roots (no override).
"warn" marks something to look at that does not block a release.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import re
from pathlib import Path

from dsq4 import __version__, paths

CODE = paths.CODE


def _git(*args: str) -> tuple[int, str]:
    result = subprocess.run(["git", "-C", str(CODE), *args], capture_output=True, text=True, timeout=60)
    return result.returncode, result.stdout.strip()


def _row(name: str, level: str, detail: str) -> dict:
    return {"name": name, "level": level, "detail": detail}


def _validator(module: str):
    """Load scripts/validate/<module>.py (kept as standalone scripts so CI can run them without the package)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(module, CODE / "scripts" / "validate" / f"{module}.py")
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def checks(full: bool = False) -> list[dict]:
    rows = []
    _, status = _git("status", "--porcelain")
    rows.append(_row("Clean tree", "ok" if not status else "error",
                     "no uncommitted or untracked files" if not status else f"{len(status.splitlines())} uncommitted or untracked paths"))

    _, branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    code, tag = _git("describe", "--tags", "--exact-match", "HEAD")
    expected = f"v{__version__}"
    if code == 0 and tag == expected:
        kind = subprocess.run(["git", "-C", str(CODE), "cat-file", "-t", f"refs/tags/{tag}"], capture_output=True, text=True).stdout.strip()
        rows.append(_row("Branch and tag", "ok" if kind == "tag" else "error",
                         f"{branch} · {tag} at HEAD" + ("" if kind == "tag" else " is lightweight; a release tag must be annotated")))
    else:
        rows.append(_row("Branch and tag", "warn", f"{branch} · no {expected} tag at HEAD yet (tag it when this commit is the release)"))

    found = re.search(r'^version\s*=\s*"([^"]+)"', (CODE / "pyproject.toml").read_text(), re.M)
    project = found.group(1) if found else "unknown"
    rows.append(_row("Version", "ok" if project == __version__ else "error",
                     f"pyproject {project}, package {__version__}" + ("" if project == __version__ else ": they must match")))

    from dsq4 import catalog, diagnostics

    production = ", ".join(sorted({m["runtime"] for m in catalog.models().values()}))
    doctor = diagnostics.checks()
    runtime_rows = [r for r in doctor if r["name"].startswith("Runtime ")]
    rows.append(_row("Runtime pin", "ok" if runtime_rows and all(r["level"] == "ok" for r in runtime_rows) else "error",
                     f"{production} for every model: " + "; ".join(r["detail"] for r in runtime_rows)))
    from dsq4 import acquire

    for model_id in catalog.models():
        result = acquire.verify_model(model_id, full=full)
        for role, row in result["roles"].items():
            rows.append(_row(f"Model {role}", "ok" if row["complete"] and not row["problems"] else "error",
                             f"{model_id} {role}: " + ("every file's SHA-256 matches the catalog" if full else "every file present at its catalog size (--full re-hashes)")
                             if row["complete"] and not row["problems"] else f"{model_id} {role}: {row['problems']}"))
    rows += _release_rows(full)
    blocking = [r["name"] for r in doctor if r["level"] == "error"]
    optional = [r["name"] for r in doctor if r["level"] == "warn"]
    rows.append(_row("Doctor", "error" if blocking else "warn" if optional else "ok",
                     f"{len(doctor)} checks" + (f"; blocking: {', '.join(blocking)}" if blocking else "") + (f"; optional missing: {', '.join(optional)}" if optional else "")))

    hygiene = _validator("repo_hygiene")
    findings = hygiene.scan(hygiene.tracked())
    rows.append(_row("Repository hygiene", "ok" if not findings else "error",
                     "no giant files, weights, secrets, home paths or chats" if not findings else
                     "; ".join(f"{f['file']}: {f['check']} ({f['detail']})" for f in findings[:8])))

    broken = _validator("doc_links").check()
    rows.append(_row("Documentation links", "ok" if not broken else "error", "every relative link and anchor resolves" if not broken else "; ".join(broken[:8])))

    from dsq4 import migrations

    try:
        pending = migrations.migrate_all(apply=False)
        rows.append(_row("Data migrations", "ok" if pending["ok"] and not pending["changed"] else "error" if not pending["ok"] else "warn",
                         f"{pending['current']} records at {pending['versions']}" + (f"; {len(pending['changed'])} would migrate (the service migrates at start)" if pending["changed"] else "")
                         + (f"; unreadable: {pending['errors']}" if pending["errors"] else "")))
    except OSError as error:
        rows.append(_row("Data migrations", "warn", f"data root not readable: {error}"))

    from dsq4 import seal

    if not seal.SEAL.is_file():
        rows.append(_row("Seal", "error", f"no seal at {diagnostics.safe_path(seal.SEAL)}; run `bin/dsq4 seal` on the release commit"))
    else:
        recorded = json.loads(seal.SEAL.read_text())
        result = seal.verify()
        _, tree = _git("rev-parse", "HEAD^{tree}")
        same_tree = recorded.get("schema", 1) >= seal.SCHEMA and recorded["repository"].get("tree") == tree
        level = "ok" if result["ok"] and same_tree else "error"
        detail = (f"schema {recorded.get('schema', 1)}, sealed {recorded['created_utc']}"
                  + ("" if same_tree else "; not sealed at this tree: run `bin/dsq4 seal` on the release commit")
                  + ("".join("; " + p for p in result["problems"])))
        rows.append(_row("Seal", level, detail))

    overridden = [name for name in ("DSQ4_ASSETS", "DSQ4_DATA", "DSQ4_CACHE", "DSQ4_LOGS") if os.environ.get(name)]
    local = paths.local_config()
    pinned = [key for key in ("assets_root", "data_root", "cache_root", "logs_root") if local.get(key)]
    absent = [name for name, root in paths.roots().items() if not root.is_dir()]
    rows.append(_row("Canonical roots", "error" if absent else "warn" if overridden or pinned else "ok",
                     ", ".join(f"{name} {diagnostics.safe_path(root)}" for name, root in paths.roots().items())
                     + (f"; overridden by {', '.join(overridden + pinned)}" if overridden or pinned else "")
                     + (f"; missing: {', '.join(absent)}" if absent else "")))
    return rows


def _listeners() -> list[tuple[str, str]]:
    """(command, address:port) of every listening TCP socket and bound UDP socket (lsof; empty if lsof is unavailable)."""
    found = []
    for args in (["-iTCP", "-sTCP:LISTEN"], ["-iUDP"]):
        try:
            out = subprocess.run(["/usr/sbin/lsof", "-nP", *args], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in out.splitlines()[1:]:
            words = line.split()
            if len(words) >= 9:
                found.append((words[0], words[8]))
    return found


def _release_rows(full: bool) -> list[dict]:
    """The durable release invariants added for the first tagged release (M14)."""
    from dsq4 import agent_runtime, catalog, diagnostics, identity, release_manifest, storage, zed
    os.environ.setdefault("DSQ4_MODEL", next(iter(catalog.models())))  # runtime_control binds a model at import; only its process scan is used
    from dsq4.runtime_control import heavyweight_processes

    rows = []
    manifest = release_manifest.verify(full=False)  # the model files are checked above, with --full when asked
    rows.append(_row("Release manifest", "ok" if manifest["ok"] else "error",
                     f"{manifest.get('manifest')} sha256 {str(manifest.get('manifest_sha256'))[:16]}: " + (
                         ", ".join(f"{k} {v}" for k, v in manifest.get("checked", {}).items()) if manifest["ok"] else "; ".join(manifest["problems"]))))

    agent = agent_runtime.verify()
    rows.append(_row("Agent runtime", "ok" if agent["ok"] else "error",
                     f"Oh My Pi {agent.get('version')}: tree {agent.get('pin')}, bundle {agent.get('cli_state')}, record {agent.get('q4_record')}"
                     + (f", changed {agent.get('changed_files')}" if agent.get("changed_files") else "")))

    profiles = catalog.profiles()
    default = catalog.default_profile()["id"]
    wanted = json.loads(release_manifest.PATH.read_text())["profiles"] if release_manifest.PATH.is_file() else {}
    unknown = [p["id"] for p in profiles if p["model"] not in catalog.models()]
    ok = not unknown and wanted and default == wanted.get("default") and {p["id"] for p in profiles} == set(wanted.get("available", {}))
    rows.append(_row("Profiles", "ok" if ok else "error",
                     f"default {default}; {', '.join(p['id'] for p in profiles)}" + (f"; unknown model in {unknown}" if unknown else "")
                     + ("" if not wanted or default == wanted.get("default") else f"; the manifest's default is {wanted.get('default')}")))

    experiments = []
    for path in sorted((CODE / "config" / "experiments").glob("*.json")):
        spec = json.loads(path.read_text())
        experiments += [spec.get(k) for k in ("id", "profile", "splash_model_name", "repository") if spec.get(k)]  # its own names, not the base profile it borrowed
    served = {m.get("splash_model_name") for m in catalog.models().values()} | {a["repository"] for m in catalog.models().values() for a in m["assets"].values()}
    wired = sorted(({p["id"] for p in profiles} | set(catalog.models()) | served) & set(experiments))
    omp = Path(os.path.realpath(paths.omp()))
    stray = [] if omp.is_relative_to(Path(os.path.realpath(paths.AGENT_RUNTIME))) else [f"the agent resolves to {omp}"]
    rows.append(_row("No experimental defaults", "ok" if not wired and not stray else "error",
                     f"{len(experiments)} experiment identifiers, none a profile or model; the agent is Q4's own copy" if not wired and not stray
                     else "; ".join(([f"wired: {', '.join(wired)}"] if wired else []) + stray)))

    doctor = diagnostics.checks()
    isolation = [r for r in doctor if r["group"] == "Isolation"]
    heavy = heavyweight_processes()
    bad = [r["name"] for r in isolation if r["level"] != "ok"]
    rows.append(_row("Isolation", "ok" if not bad and not heavy else "error",
                     f"{len(isolation)} isolation checks ready; no heavyweight runtime of either product" if not bad and not heavy
                     else "; ".join(([f"not ready: {', '.join(bad)}"] if bad else []) + ([f"running: {heavy}"] if heavy else []))))

    try:
        entries = zed.check() if zed.SETTINGS.is_file() else None
    except (OSError, ValueError) as error:
        entries = {"ok": False, "error": str(error)}
    rows.append(_row("Zed entries", "ok" if entries is None or entries["ok"] else "error",
                     "Zed is not installed (the entries are optional)" if entries is None else
                     f"{len(zed.entries())} '{identity.ZED_PREFIX}' entries match the catalog" if entries["ok"] else f"differ: {entries}"))

    report = storage.report()
    referenced = [r for r in report["referenced"] if not r["present"]]
    rows.append(_row("Storage", "ok" if not report["unreferenced"] and not report["unexpected_in_assets"] and not referenced else "error",
                     f"{len(report['referenced'])} canonical assets referenced and present; nothing unexpected; nothing offered for cleanup"
                     if not report["unreferenced"] and not report["unexpected_in_assets"] and not referenced else
                     f"missing {[r['what'] for r in referenced]}; unexpected {len(report['unexpected_in_assets'])}; unreferenced {len(report['unreferenced'])}"))

    partial = sorted(str(p) for root in (paths.MODELS, paths.RUNTIMES, paths.TOOLS, paths.SOURCES) if root.is_dir()
                     for p in root.rglob("*") if p.name.endswith((".partial", ".partial.json", ".rejected")))
    rows.append(_row("Partial downloads", "ok" if not partial else "error",
                     "none in Models, Runtimes, Tools or Sources" if not partial else ", ".join(diagnostics.safe_path(Path(p)) for p in partial[:6])))

    ours = {m["port"] for m in catalog.models().values()} | {identity.SERVICE_PORT, identity.TELEMETRY_PORT}  # every model's, M17
    listening = _listeners()
    q4 = sorted({address for _, address in listening if address.rsplit(":", 1)[-1].isdigit() and int(address.rsplit(":", 1)[-1]) in ours})
    public = [address for address in q4 if not address.startswith(("127.0.0.1:", "[::1]:", "localhost:"))]
    rows.append(_row("Listeners", "error" if public else "warn" if q4 else "ok",
                     f"Q4 bound to a non-loopback address: {public}" if public else
                     f"Q4 is running ({', '.join(q4)}); stop it for the release state" if q4 else f"nothing on Q4's ports {'/'.join(str(p) for p in sorted(ours))}"))
    return rows


def main(argv: list[str]) -> int:
    rows = checks(full="--full" in argv)
    failed = [r for r in rows if r["level"] == "error"]
    if "--json" in argv:
        print(json.dumps({"ok": not failed, "version": __version__, "checks": rows}, indent=1))
    else:
        mark = {"ok": "ok  ", "warn": "warn", "error": "FAIL"}
        for row in rows:
            print(f"{mark[row['level']]}  {row['name']:<20} {row['detail']}")
        print(f"\n{'ready to release' if not failed else str(len(failed)) + ' check(s) block a release'} (DwarfStar Q4 {__version__})")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
