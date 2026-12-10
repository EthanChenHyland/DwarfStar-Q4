"""What DwarfStar Q4 keeps on this Mac, by category, and safe cleanup of what is recreatable.

    dsq4 storage [--json]                 bytes per category, unreferenced large files, the largest items
    dsq4 storage --empty-chat-trash [--apply]
                                               chats deleted in the Workstation are moved to <data>/chats/.deleted;
                                               this removes them for good (dry run unless --apply)
    dsq4 storage --remove-superseded [--apply]
                                               a model directory of an earlier pin of the same repository, once the
                                               current pin is complete and re-verifies in full; dry run unless --apply
    dsq4 cache status                     what the cache root holds
    dsq4 cache clean [--browsers] [--apply]
                                               remove recreatable cache contents (dry run unless --apply); the agent's
                                               browsers only with --browsers, since reinstalling them downloads ~400 MB

Nothing here touches production models, the runtime, chats (except an explicit --empty-chat-trash), settings,
manifests, sources, the archive or logs. Categories follow paths.py's roots.

"Referenced" is derived from the catalog (catalog.pinned_assets: each model asset, a directory's pinned files and
completion marker, each runtime) plus Q4's own trees; see referenced(). The rule: nothing referenced, nor anything
holding it, may appear as unreferenced or be removed by cleanup (refuse_protected raises).
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from dsq4 import catalog, paths

GIB = 2**30
LARGE = 100 << 20


def tree_bytes(path: Path) -> int:
    if path.is_symlink() or not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def referenced() -> dict[Path, str]:
    """Every path Q4 needs, absolute and resolved, with what it is. Derived from the catalog (catalog.pinned_assets:
    each model asset with its pinned files, completion marker and acquisition lock; each pinned runtime with its lock)
    plus Q4's own trees in the assets root (tools with the Oh My Pi copy, sources, manifests, archive, backups) and
    each model's verified-assets manifest. Nothing is listed here by hand for one model."""
    rows = {}
    for row in catalog.pinned_assets():
        rows[(paths.ASSETS / row["path"]).resolve()] = row["what"]
        for member in row["members"]:
            rows[(paths.ASSETS / member).resolve()] = row["what"]
        if row["lock"]:
            rows[(paths.ASSETS / row["lock"]).resolve()] = f"{row['what']} acquisition lock"
    for path, what in ((paths.ASSETS / "Tools", "Q4 tools (its Oh My Pi copy)"), (paths.SOURCES, "sources"),
                       (paths.MANIFESTS, "manifests and evidence"), (paths.ARCHIVE, "archive"), (paths.ASSETS / "Backups", "backups")):
        rows[path.resolve()] = what
    for model_id in catalog.models():
        rows[(paths.instance(model_id) / "assets.json").resolve()] = f"{model_id} verified-assets manifest"
    return rows


def protected_by(path: Path, protected: dict[Path, str]) -> str | None:
    """What referenced item ``path`` is, holds or lies inside; None when removing it touches nothing referenced."""
    path = path.resolve()
    for item, what in protected.items():
        if path == item or path.is_relative_to(item) or item.is_relative_to(path):
            return f"{what} ({item})"
    return None


def refuse_protected(path: Path, protected: dict[Path, str] | None = None) -> None:
    hit = protected_by(path, referenced() if protected is None else protected)
    if hit:
        raise RuntimeError(f"refusing {path}: it is or holds {hit}, which the catalog or a manifest references")


def superseded() -> list[dict]:
    """Directories under Models holding an earlier revision of a repository the catalog now pins at another revision
    (`<owner>--<repo>@<revision>`, the acquisition layout). Never anything referenced (refuse_protected), never a
    repository the catalog does not pin."""
    from dsq4 import acquire

    protected, rows = referenced(), []
    for model_id in catalog.models():
        for role, asset in acquire.directory_assets(model_id).items():
            current = paths.ASSETS / asset["path"]
            prefix = asset["repository"].replace("/", "--") + "@"
            for old in sorted(current.parent.glob(prefix + "*")) if current.parent.is_dir() else ():
                if old == current or not old.is_dir() or protected_by(old, protected):
                    continue
                rows.append({"path": str(old), "bytes": tree_bytes(old), "model": model_id, "role": role,
                             "repository": asset["repository"], "revision": old.name.split("@", 1)[1], "replaced_by": str(current)})
    return rows


def remove_superseded(apply: bool) -> dict:
    """Remove superseded directories only after the directory that replaces them is complete at the current pin and
    every one of its pinned files re-verifies (size and hash). With APFS clones (acquire.adopt) the shared blocks stay
    with the current directory, so nothing the current pin needs is lost."""
    from dsq4 import acquire

    rows, removed, kept = superseded(), [], []
    for row in rows:
        asset = acquire.directory_assets(row["model"])[row["role"]]
        current = Path(row["replaced_by"])
        marker = acquire.complete(current)
        problem = None if marker and marker.get("revision") == asset["revision"] else "the current pin is not complete"
        if problem is None and apply:
            try:
                for spec in asset["files"]:
                    acquire.verify_file(current / spec["name"], spec)
            except (OSError, acquire.AcquisitionError) as error:
                problem = f"the current pin does not verify: {error}"
        if problem:
            kept.append({**row, "why": problem})
            continue
        if apply:
            refuse_protected(Path(row["path"]))
            shutil.rmtree(row["path"])
        removed.append(row)
    return {"applied": apply, "removed": removed, "kept": kept, "bytes": sum(r["bytes"] for r in removed)}


def report() -> dict:
    protected = referenced()
    pinned = catalog.pinned_assets()
    assets_root = paths.ASSETS.resolve()
    rows, unexpected = [], []
    for row in pinned:
        base = paths.ASSETS / row["path"]
        if row["kind"] == "runtime":
            present, size = base.is_dir(), tree_bytes(base)
        else:
            files = [paths.ASSETS / member for member in row["members"]]
            present, size = all(f.is_file() for f in files), sum(f.stat().st_size for f in files if f.is_file())
            if base.is_dir():
                listed = {f.resolve() for f in files}
                unexpected += [{"path": str(f), "bytes": f.stat().st_size, "inside": row["what"]}
                               for f in sorted(base.rglob("*")) if f.is_file() and f.resolve() not in listed and not f.name.startswith(".")]
        rows.append({"what": row["what"], "kind": row["kind"], "path": str(base), "present": present, "bytes": size})
    categories = {
        "production models": sum(r["bytes"] for r in rows if r["kind"] == "model"),
        "production runtime": sum(r["bytes"] for r in rows if r["kind"] == "runtime"),
        "user data": tree_bytes(paths.DATA) - tree_bytes(paths.CHATS / ".deleted"),
        "deleted chats (recoverable)": tree_bytes(paths.CHATS / ".deleted"),
        "cache": tree_bytes(paths.CACHE),
        "logs": tree_bytes(paths.LOGS),
        "sources": tree_bytes(paths.SOURCES),
        "manifests and evidence": tree_bytes(paths.MANIFESTS),
        "tools": tree_bytes(paths.ASSETS / "Tools"),
        "backups": tree_bytes(paths.ASSETS / "Backups"),
        "archive": tree_bytes(paths.ARCHIVE),
        "scratch workspaces": tree_bytes(paths.ASSETS / "Scratch"),
    }
    orphans, largest = [], []
    # A top-level folder is known when it is one of Q4's roots or holds something the catalog references.
    known = {paths.MODELS, paths.RUNTIMES, paths.SOURCES, paths.MANIFESTS, paths.ARCHIVE, paths.ASSETS / "Tools",
             paths.ASSETS / "Backups", paths.ASSETS / "Scratch"}
    known = {p.resolve() for p in known} | {assets_root / p.relative_to(assets_root).parts[0] for p in protected if p.is_relative_to(assets_root) and p != assets_root}
    for child in sorted(paths.ASSETS.iterdir()) if paths.ASSETS.is_dir() else ():
        if child.resolve() not in known and not child.name.startswith("."):
            orphans.append({"path": str(child), "bytes": tree_bytes(child), "why": "unknown folder in the assets root"})
    for item in sorted(paths.MODELS.rglob("*")) if paths.MODELS.is_dir() else ():
        if item.is_file() and item.stat().st_size >= LARGE and not protected_by(item, protected):
            orphans.append({"path": str(item), "bytes": item.stat().st_size, "why": "not referenced by the catalog"})
    for item in sorted(paths.RUNTIMES.iterdir()) if paths.RUNTIMES.is_dir() else ():
        if not protected_by(item, protected):
            orphans.append({"path": str(item), "bytes": tree_bytes(item), "why": "runtime not pinned in config/runtimes.json"})
    for row in orphans:  # the invariant: nothing referenced is ever offered as unreferenced
        refuse_protected(Path(row["path"]), protected)
    for root in (paths.ASSETS, paths.DATA, paths.CACHE, paths.LOGS):
        for item in root.rglob("*") if root.is_dir() else ():
            try:
                if item.is_file() and not item.is_symlink() and item.stat().st_size >= LARGE:
                    largest.append((item.stat().st_size, str(item)))
            except OSError:
                continue
    largest.sort(reverse=True)
    categories["unreferenced"] = sum(row["bytes"] for row in orphans)
    return {"roots": {name: str(path) for name, path in paths.roots().items()}, "bytes": categories,
            "total_bytes": sum(v for k, v in categories.items() if k != "unreferenced"),
            "referenced": rows, "unexpected_in_assets": unexpected,
            "unreferenced": orphans, "largest": [{"path": p, "bytes": b} for b, p in largest[:10]],
            "deleted_chats": sorted(p.name for p in (paths.CHATS / ".deleted").iterdir()) if (paths.CHATS / ".deleted").is_dir() else []}


def cache_entries(browsers: bool = False) -> list[tuple[Path, int, bool]]:
    """(path, bytes, removed by clean) for each top-level entry of the cache root."""
    rows = []
    for item in sorted(paths.CACHE.iterdir()) if paths.CACHE.is_dir() else ():
        removable = item.name != "agent-tools" or browsers
        rows.append((item, tree_bytes(item), removable))
    return rows


def clean_cache(apply: bool, browsers: bool = False) -> dict:
    removed, kept, protected = [], [], referenced()
    for item, size, removable in cache_entries(browsers):
        if not item.resolve().is_relative_to(paths.CACHE.resolve()):
            raise RuntimeError(f"refusing a path outside the cache root: {item}")
        if removable:
            refuse_protected(item, protected)
        (removed if removable else kept).append({"path": str(item), "bytes": size})
        if removable and apply:
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink(missing_ok=True)
    return {"applied": apply, "reclaimed_bytes": sum(r["bytes"] for r in removed), "removed": removed, "kept": kept}


def empty_chat_trash(apply: bool) -> dict:
    trash = paths.CHATS / ".deleted"
    entries = [{"path": str(p), "bytes": tree_bytes(p)} for p in sorted(trash.iterdir())] if trash.is_dir() else []
    protected = referenced()
    for row in entries:
        refuse_protected(Path(row["path"]), protected)
    if apply:
        for row in entries:
            shutil.rmtree(row["path"])
    return {"applied": apply, "reclaimed_bytes": sum(r["bytes"] for r in entries), "chats": entries}


def _print_report(value: dict) -> None:
    for name, size in value["bytes"].items():
        print(f"{name:<30} {size / GIB:10.2f} GiB")
    print(f"{'total':<30} {value['total_bytes'] / GIB:10.2f} GiB")
    print("\nreferenced (catalog and pinned runtimes; never cleaned):")
    for row in value["referenced"]:
        print(f"  {row['bytes'] / GIB:8.2f} GiB  {row['what']:<24} {'present' if row['present'] else 'MISSING'}  {row['path']}")
    if value["unexpected_in_assets"]:
        print("\nfiles inside a catalog asset directory but not in its pinned list:")
        for row in value["unexpected_in_assets"]:
            print(f"  {row['bytes'] / 2**20:8.1f} MiB  {row['path']}  ({row['inside']})")
    if value["unreferenced"]:
        print("\nunreferenced:")
        for row in value["unreferenced"]:
            print(f"  {row['bytes'] / GIB:8.2f} GiB  {row['path']}  ({row['why']})")
    print("\nlargest files:")
    for row in value["largest"]:
        print(f"  {row['bytes'] / GIB:8.2f} GiB  {row['path']}")


def main(argv: list[str]) -> int:
    if argv and argv[0] == "cache":
        action = argv[1] if len(argv) > 1 else "status"
        if action == "status":
            for item, size, removable in cache_entries(browsers="--browsers" in argv):
                print(f"{size / 2**20:10.1f} MiB  {item}{'' if removable else '  (kept; --browsers to include)'}")
            return 0
        if action == "clean":
            result = clean_cache(apply="--apply" in argv, browsers="--browsers" in argv)
            print(json.dumps(result, indent=1))
            if not result["applied"]:
                print("dry run: nothing removed; add --apply to remove the entries listed under removed")
            return 0
        print("usage: dsq4 cache status | clean [--browsers] [--apply]")
        return 2
    if "--remove-superseded" in argv:
        result = remove_superseded(apply="--apply" in argv)
        print(json.dumps(result, indent=1))
        if not result["applied"]:
            print("dry run: nothing removed; add --apply to remove the directories listed under removed")
        return 0
    if "--empty-chat-trash" in argv:
        print(json.dumps(empty_chat_trash(apply="--apply" in argv), indent=1))
        return 0
    value = report()
    if "--json" in argv:
        print(json.dumps(value, indent=1))
    else:
        _print_report(value)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
