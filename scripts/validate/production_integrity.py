"""Read-only proof that production DwarfStar is unchanged.

    python3 -B scripts/validate/production_integrity.py snapshot DIR            record production's state into DIR
    python3 -B scripts/validate/production_integrity.py compare BASELINE DIR    snapshot into DIR, then compare with BASELINE
    python3 -B scripts/validate/production_integrity.py changed-since MARKER    list production files modified (mtime or ctime) after MARKER

It only reads production DwarfStar: its checkout (every file hashed, git state without optional locks), its installed
app, data root and runtimes (hashed), its assets, caches and logs (size and mtime of every file; model weights are
not re-hashed), the global Oh My Pi install it patched, its Splash source checkout and the Zed settings file. DIR and
BASELINE live outside production (Q4's manifests or a scratch folder). It also lists any Q4- or Splash-named file
inside production roots, and whether a global Splash data directory exists.

Zed's settings file is shared: since M3.5 it also holds Q4's own 'Q4 · ' entry. Besides the whole file, the snapshot
records digests of production's 'DwarfStar ' entries and of every setting outside agent_servers (zed_entries). A
whole-file difference counts as a production change only when one of those differs, or when the baseline lacks them.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
CODE = HOME / "Developer/DwarfStar"
HASHED = {
    "checkout": CODE,
    "app": HOME / "Applications/DwarfStar Workstation.app",
    "data": HOME / "Library/Application Support/DwarfStar",
    "runtimes": HOME / "AI/DwarfStar/Runtimes",
    "global_omp": HOME / ".bun/install/global/node_modules/@oh-my-pi",
    "zed_settings": HOME / ".config/zed/settings.json",
}
STATTED = {
    "assets": HOME / "AI/DwarfStar",  # Runtimes are hashed above; weights are listed by size and mtime
    "cache": HOME / "Library/Caches/DwarfStar",
    "logs": HOME / "Library/Logs/DwarfStar",
}
ROOTS = [CODE, HOME / "AI/DwarfStar", HOME / "Library/Application Support/DwarfStar", HOME / "Library/Caches/DwarfStar",
         HOME / "Library/Logs/DwarfStar", HOME / "Applications/DwarfStar Workstation.app", HOME / ".bun/install/global", HOME / ".bun/bin"]
GLOBAL_SPLASH = [HOME / "Library/Application Support/Splash", HOME / ".splash", HOME / "Library/Caches/Splash"]


def files(root: Path, skip: Path | None = None):
    if root.is_file():
        yield root
        return
    for directory, dirnames, names in os.walk(root):
        if Path(directory) == CODE:
            dirnames[:] = [d for d in dirnames if d != ".git"]
        if skip is not None:
            dirnames[:] = [d for d in dirnames if Path(directory) / d != skip]
        for name in names:
            path = Path(directory) / name
            if path.is_file() and not path.is_symlink():
                yield path


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def zed_entries(path: Path = HASHED["zed_settings"]) -> dict:
    """Digests of production's entries ('DwarfStar ' names) and of the settings outside agent_servers, plus the
    names of every other agent entry (Q4's among them)."""
    document = json.loads(path.read_text())
    servers = document.get("agent_servers", {})
    production = {k: v for k, v in servers.items() if k.startswith("DwarfStar ")}
    other = {k: v for k, v in document.items() if k != "agent_servers"}
    digest = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    return {"production_entries": sorted(production), "production_entries_sha256": digest(production),
            "other_settings_sha256": digest(other), "other_agent_entries": sorted(k for k in servers if k not in production)}


def git(*args: str) -> str:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    return subprocess.run(["git", "-C", str(CODE), *args], capture_output=True, text=True, env=env).stdout


def snapshot(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    state = {"git": {"head": git("rev-parse", "HEAD").strip(), "status": git("status", "--porcelain=v1", "--untracked-files=all"),
                     "refs_sha256": hashlib.sha256(git("for-each-ref").encode()).hexdigest(),
                     "index_sha256": sha(CODE / ".git/index"), "head_file_sha256": sha(CODE / ".git/HEAD")}}
    for name, root in HASHED.items():
        rows = {str(p): sha(p) for p in sorted(files(root))}
        (out / f"{name}.json").write_text(json.dumps(rows, indent=0, sort_keys=True))
        state[name] = {"files": len(rows), "sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}
    for name, root in STATTED.items():
        skip = HOME / "AI/DwarfStar/Runtimes" if name == "assets" else None
        rows = {str(p): [p.stat().st_size, int(p.stat().st_mtime)] for p in sorted(files(root, skip))}
        (out / f"{name}.json").write_text(json.dumps(rows, indent=0, sort_keys=True))
        state[name] = {"files": len(rows), "sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}
    splash = CODE.parent.parent / "AI/DwarfStar/Sources/splash-m1/splash-src"
    if splash.is_dir():
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
        state["production_splash_source"] = {
            "head": subprocess.run(["git", "-C", str(splash), "rev-parse", "HEAD"], capture_output=True, text=True, env=env).stdout.strip(),
            "dirty_files": len(subprocess.run(["git", "-C", str(splash), "status", "--porcelain"], capture_output=True, text=True, env=env).stdout.splitlines())}
    state["q4_named_in_production"] = sorted(str(p) for root in ROOTS if root.exists() for p in files(root)
                                             if any(k in p.name.lower() for k in ("dsq4", "dwarfstar-q4", "dwarfstarq4")))
    state["global_splash_dirs"] = [str(p) for p in GLOBAL_SPLASH if p.exists()]
    if HASHED["zed_settings"].is_file():
        state["zed_entries"] = zed_entries()
    (out / "state.json").write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    return state


def compare(baseline: Path, out: Path) -> dict:
    before = json.loads((baseline / "state.json").read_text())
    after = snapshot(out)
    differences = {k: {"before": before.get(k), "after": after.get(k)} for k in sorted(set(before) | set(after))
                   if before.get(k) != after.get(k)}
    zb, za = before.get("zed_entries"), after.get("zed_entries")
    production_zed_same = bool(zb and za) and all(zb[k] == za[k] for k in ("production_entries_sha256", "other_settings_sha256"))
    expected = {}
    if production_zed_same:
        # only non-production agent entries (Q4's) changed: the shared file differs, production's part does not
        for key in ("zed_settings", "zed_entries"):
            if key in differences:
                expected[key] = differences.pop(key)
    detail = {}
    for name in differences:
        a, b = baseline / f"{name}.json", out / f"{name}.json"
        if a.is_file() and b.is_file():
            x, y = json.loads(a.read_text()), json.loads(b.read_text())
            detail[name] = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))[:20]
    return {"identical": not differences, "differences": differences, "changed_paths": detail,
            "expected_q4_zed_changes": expected, "zed_entries_after": za,
            "production_head": after["git"]["head"], "q4_named_in_production": after["q4_named_in_production"],
            "global_splash_dirs": after["global_splash_dirs"]}


def changed_since(marker: Path) -> dict:
    since = marker.stat().st_mtime
    changed = {}
    for root in ROOTS:
        if not root.exists():
            continue
        hits = []
        for directory, dirnames, names in os.walk(root):
            for name in [*dirnames, *names]:
                path = Path(directory) / name
                try:
                    st = path.lstat()
                except OSError:
                    continue
                if st.st_mtime > since or st.st_ctime > since:
                    hits.append(str(path))
        changed[str(root)] = hits[:20] + ([f"... {len(hits) - 20} more"] if len(hits) > 20 else [])
    return {"marker": str(marker), "changed": changed, "total": sum(len(v) for v in changed.values())}


def main(argv: list[str]) -> int:
    if argv[:1] == ["snapshot"] and len(argv) == 2:
        print(json.dumps(snapshot(Path(argv[1])), indent=1))
        return 0
    if argv[:1] == ["compare"] and len(argv) == 3:
        result = compare(Path(argv[1]), Path(argv[2]))
        print(json.dumps(result, indent=1))
        return 0 if result["identical"] and not result["q4_named_in_production"] else 1
    if argv[:1] == ["changed-since"] and len(argv) == 2:
        result = changed_since(Path(argv[1]))
        print(json.dumps(result, indent=1))
        return 0 if result["total"] == 0 else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
