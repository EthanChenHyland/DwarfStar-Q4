"""Backup and restore of DwarfStar Q4's small, irreplaceable state.

    dsq4 backup [--out DIR] [--include-trash]
        writes DwarfStarQ4-Backup-<UTC>.zip (default DIR: <assets>/Backups, outside the data root)
    dsq4 restore BACKUP.zip               validate it and show what a restore would change (nothing is written)
    dsq4 restore BACKUP.zip --apply       restore: the current state is backed up first, the backup's files are
                                               merged in (nothing absent from the backup is deleted), then migrated
                                               to the current schema and every restored chat is checked to load

In a backup (paths relative to the data root unless noted):
  chats/<id>/chat.json                       every chat record
  chats/<id>/images/<sha256>.<ext>           the images attached to its messages
  chats/<id>/workspace/.omp-dsq4-*-agent/sessions/**
                                             the agent's session files: the canonical transcript of shared chats
  chats/<id>/workspace/<visible files>       files the agent wrote for you in the chat's workspace
  config/approval.json, state/workstation.json, chats/folders.json (folders merge by id on restore)
  code/config/local.json                     the checkout's optional local configuration
  catalog/                                   runtimes.json, runtime-policy.json, profiles.json and the model files'
                                             names, sizes and SHA-256 (provenance references, not the files)
  manifest.json                              versions, schemas and every file's size and SHA-256
Never: model weights, runtimes, caches, logs, telemetry, deleted chats (unless --include-trash), the agent's
scratch, caches and databases, or permission-runtime.json (it describes this machine's agent bundle; run
`dsq4 agent-patch --apply` after restoring on another machine).

A backup holds your chats as they are; keep it as you would the chats. The archive is written readable by you only.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

from dsq4 import __version__, catalog, migrations, paths
from dsq4.identity import BACKUP_KIND, BACKUP_PREFIX, BACKUP_PRODUCT, Production
from dsq4.paths import CODE

FORMAT = 1
NAME_PREFIX = BACKUP_PREFIX
KIND = BACKUP_KIND
PRODUCT = BACKUP_PRODUCT
STATE_FILES = ("config/approval.json", "state/workstation.json")
FOLDERS = "chats/folders.json"  # merged by folder id on restore, so folders made after the backup are kept
SKIP_WORKSPACE_DIRS = ("node_modules",)


def default_directory() -> Path:
    return paths.BACKUP_ROOT


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _workspace_files(workspace: Path) -> list[Path]:
    """The workspace files a backup keeps: agent session files and visible files; never scratch, caches or databases."""
    keep = []
    if not workspace.is_dir():
        return keep
    for path in sorted(workspace.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        parts = path.relative_to(workspace).parts
        top = parts[0]
        if top.startswith(".omp-dsq4-") and top.endswith("-agent"):
            if len(parts) > 2 and parts[1] == "sessions" and ".lock" not in path.name:  # session lock files are transient
                keep.append(path)
            continue
        if top.startswith(".") or any(part in SKIP_WORKSPACE_DIRS for part in parts):
            continue
        keep.append(path)
    return keep


def collect(data: Path | None = None, include_trash: bool = False) -> list[tuple[str, Path]]:
    """(archive name, source file) for everything a backup holds from the data root and the checkout."""
    data = data or paths.DATA
    files = []
    chats = data / "chats"
    folders = sorted(chats.glob("c*")) if chats.is_dir() else []
    if include_trash and (chats / ".deleted").is_dir():
        folders += sorted((chats / ".deleted").iterdir())
    for folder in folders:
        record = folder / "chat.json"
        if not record.is_file():
            continue
        files.append((str(PurePosixPath(*record.relative_to(data).parts)), record))
        for path in sorted((folder / "images").glob("*")) if (folder / "images").is_dir() else ():  # attached images
            if path.is_file() and not path.is_symlink():
                files.append((str(PurePosixPath(*path.relative_to(data).parts)), path))
        for path in _workspace_files(folder / "workspace"):
            files.append((str(PurePosixPath(*path.relative_to(data).parts)), path))
    for name in STATE_FILES + (FOLDERS,):
        if (data / name).is_file():
            files.append((name, data / name))
    local = CODE / "config" / "local.json"
    if local.is_file():
        files.append(("code/config/local.json", local))
    return files


def _catalog_snapshot() -> dict[str, bytes]:
    snapshot = {f"catalog/{name}": (CODE / "config" / name).read_bytes()
                for name in ("runtimes.json", "runtime-policy.json", "profiles.json") if (CODE / "config" / name).is_file()}
    models = {model_id: {"display_name": m["display_name"], "source": m.get("source", {}), "runtime": m.get("runtime"),
                         "assets": {role: {"path": a["path"], "bytes": a["bytes"], "sha256": a["sha256"]} for role, a in m["assets"].items()}}
              for model_id, m in catalog.models().items()}
    snapshot["catalog/models.json"] = (json.dumps(models, indent=1) + "\n").encode()
    return snapshot


def _git_revision() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(CODE), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip() or None
    except OSError:
        return None


def create(out: Path | None = None, include_trash: bool = False, data: Path | None = None, now: float | None = None) -> dict:
    data = paths.require_isolated(data or paths.DATA, "The data root to back up")
    out = paths.require_isolated(out or default_directory(), "The backup directory")
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now or time.time()))
    target = out / f"{NAME_PREFIX}{stamp}.zip"
    entries, contents = [], {}
    for name, source in collect(data, include_trash):
        contents[name] = source.read_bytes()
    contents.update(_catalog_snapshot())
    for name, blob in sorted(contents.items()):
        entries.append({"path": name, "bytes": len(blob), "sha256": _sha(blob)})
    chat_ids = sorted({e["path"].split("/")[1] for e in entries if e["path"].startswith("chats/") and e["path"].endswith("/chat.json")})
    manifest = {
        "format": FORMAT, "kind": KIND, "product": PRODUCT, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now or time.time())),
        "dsq4_version": __version__, "repository_revision": _git_revision(),
        "schemas": migrations.CURRENT, "runtime": {m: catalog.model(m)["runtime"] for m in catalog.models()},
        "chats": len(chat_ids), "files": entries, "total_bytes": sum(e["bytes"] for e in entries),
        "excluded": "model weights, runtimes, caches, logs, telemetry, deleted chats unless included, agent scratch and "
                    "databases, permission-runtime.json",
    }
    temporary = target.with_suffix(".zip.partial")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=1) + "\n")
        for name, blob in sorted(contents.items()):
            archive.writestr(name, blob)
    os.chmod(temporary, 0o600)
    temporary.replace(target)
    return {"ok": True, "backup": str(target), "chats": len(chat_ids), "files": len(entries), "bytes": target.stat().st_size}


def _safe(name: str) -> bool:
    path = PurePosixPath(name)
    return not path.is_absolute() and ".." not in path.parts and bool(path.parts) and "\\" not in name


LOCAL_CONFIG = "code/config/local.json"


def _allowed(name: str) -> bool:
    """Only what `collect` and `_catalog_snapshot` write: a chat record or a file of its workspace (live or deleted),
    the state files, the folders file, the checkout's local configuration and the catalog snapshot. Anything else in an
    archive (another file under code/, a path outside chats/) is refused, so a crafted backup cannot write into the
    checkout or anywhere else outside the data root."""
    parts = PurePosixPath(name).parts
    if name in STATE_FILES or name in (FOLDERS, LOCAL_CONFIG):
        return True
    if parts[0] == "catalog":
        return len(parts) == 2
    if parts[0] != "chats":
        return False
    rest = parts[2:] if len(parts) > 1 and parts[1] == ".deleted" else parts[1:]
    return len(rest) >= 2 and (rest[1:] == ("chat.json",) or (rest[1] == "workspace" and len(rest) >= 3)
                               or (rest[1] == "images" and len(rest) == 3))


def _require_q4_identity(manifest: dict) -> None:
    """A backup is restored only if it names this product explicitly: kind AND product. Versions are never compared
    across products (Q4's 0.x sorts below DwarfStar's 1.1.1), so a production DwarfStar backup is refused by identity,
    not by version. Importing DwarfStar chats would be a separate, deliberate feature; there is none."""
    if manifest.get("kind") == Production.BACKUP_KIND or "dwarfstar_version" in manifest:
        raise ValueError("this is a production DwarfStar backup; DwarfStar Q4 does not restore or import DwarfStar data")
    if manifest.get("kind") != KIND or manifest.get("product") != PRODUCT:
        raise ValueError(f"not a DwarfStar Q4 backup (kind {manifest.get('kind')!r}, product {manifest.get('product')!r})")
    if manifest.get("format") != FORMAT:
        raise ValueError(f"unsupported backup format {manifest.get('format')!r}")


def read(backup: Path) -> tuple[dict, dict[str, bytes]]:
    """The manifest and the files, after checking the format, every path and every checksum. Raises ValueError."""
    try:
        archive = zipfile.ZipFile(backup)
    except (OSError, zipfile.BadZipFile) as error:
        raise ValueError(f"not a DwarfStar Q4 backup: {error}") from error
    with archive:
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except (KeyError, ValueError) as error:
            raise ValueError("the backup has no readable manifest") from error
        _require_q4_identity(manifest)
        listed = {e["path"]: e for e in manifest["files"]}
        names = set(archive.namelist()) - {"manifest.json"}
        if names != set(listed):
            raise ValueError("the backup's files do not match its manifest")
        files = {}
        for name, entry in listed.items():
            if not _safe(name):
                raise ValueError(f"unsafe path in backup: {name}")
            if not _allowed(name):
                raise ValueError(f"unexpected path in backup (not something a DwarfStar Q4 backup holds): {name}")
            blob = archive.read(name)
            if len(blob) != entry["bytes"] or _sha(blob) != entry["sha256"]:
                raise ValueError(f"checksum mismatch: {name}")
            files[name] = blob
    for kind, version in (manifest.get("schemas") or {}).items():
        if kind in migrations.CURRENT and version > migrations.CURRENT[kind]:
            raise ValueError(f"made by a newer DwarfStar Q4 ({kind} schema {version}); this one reads up to {migrations.CURRENT[kind]}")
    return manifest, files


def _destination(name: str, data: Path) -> Path | None:
    if name.startswith("catalog/"):
        return None  # provenance, not restored
    if name.startswith("code/"):
        return CODE / name[len("code/"):]
    return data / name


def plan(backup: Path, data: Path | None = None) -> dict:
    data = data or paths.DATA
    manifest, files = read(backup)
    changes = {"add": [], "replace": [], "same": [], "skip": [], "merge": []}
    for name, blob in sorted(files.items()):
        target = _destination(name, data)
        if target is None:
            continue
        if name == LOCAL_CONFIG and target.is_file() and target.read_bytes() != blob:
            changes["skip"].append(name)  # never overwrite this checkout's local configuration
        elif not target.exists():
            changes["add"].append(name)
        elif name == FOLDERS and target.read_bytes() != blob:
            changes["merge"].append(name)
        elif target.read_bytes() == blob:
            changes["same"].append(name)
        else:
            changes["replace"].append(name)
    chats = lambda rows: sorted({n.split("/")[1] for n in rows if n.startswith("chats/") and n.endswith("/chat.json")})  # noqa: E731
    return {"ok": True, "backup": str(backup), "created_utc": manifest["created_utc"], "dsq4_version": manifest["dsq4_version"],
            "chats_added": chats(changes["add"]), "chats_replaced": chats(changes["replace"]),
            "files": {k: len(v) for k, v in changes.items()}, "changes": changes}


def _answering_chats() -> list:
    """Chats the running Workstation service is answering; restoring under them could lose a reply."""
    import urllib.request

    from dsq4.telemetry import http_port

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{http_port()}/api/state", timeout=2) as stream:
            return json.load(stream).get("answering_chats") or []
    except Exception:
        return []


def restore(backup: Path, data: Path | None = None, check_service: bool = True) -> dict:
    data = paths.require_isolated(data or paths.DATA, "The data root to restore into")
    if check_service and _answering_chats():
        raise ValueError("the Workstation is answering a chat; wait for it to finish (or stop the model), then restore")
    steps = plan(backup, data)
    _, files = read(backup)
    safety = create(out=data / "backups" / "pre-restore", data=data) if (data / "chats").is_dir() or any(
        (data / n).is_file() for n in STATE_FILES) else None
    data.mkdir(parents=True, exist_ok=True)  # a recovery after the data root was lost restores into a new one
    staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=data))
    try:
        writes = []
        for name in steps["changes"]["add"] + steps["changes"]["replace"]:
            staged = staging / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(files[name])
            if _sha(staged.read_bytes()) != _sha(files[name]):
                raise ValueError(f"staging failed: {name}")
            writes.append((staged, _destination(name, data)))
        for name in steps["changes"]["merge"]:  # folders: the backup's folders, plus any made since, by id
            current = json.loads(_destination(name, data).read_text()).get("folders", [])
            restored = json.loads(files[name]).get("folders", [])
            merged = restored + [f for f in current if f.get("id") not in {r.get("id") for r in restored}]
            staged = staging / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_text(json.dumps({"schema": 1, "folders": merged}, indent=1, ensure_ascii=False) + "\n")
            writes.append((staged, _destination(name, data)))
        _commit(writes, staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    migrated = migrations.migrate_all(apply=True, root=data)
    from dsq4 import chats as chat_store

    unreadable = []
    for chat_id in steps["chats_added"] + steps["chats_replaced"]:
        try:
            with _chat_root(chat_store, data):
                chat_store.get(chat_id)
        except Exception as error:  # reported; the safety backup holds the state before the restore
            unreadable.append(f"{chat_id}: {error}")
    return {"ok": not unreadable and migrated["ok"], "restored": steps["files"], "chats_added": steps["chats_added"],
            "chats_replaced": steps["chats_replaced"], "safety_backup": safety["backup"] if safety else None,
            "migrations": migrated["changed"], "unreadable": unreadable}


def _commit(writes: list[tuple[Path, Path]], staging: Path) -> None:
    """Move every staged file into place, all or nothing: each file is replaced atomically, the file it replaces is
    kept in staging first, and if any replacement fails the ones already made are undone (replaced files put back,
    added files removed) before the error is raised. The safety backup remains as a second way back."""
    done: list[tuple[Path, Path | None]] = []
    previous = staging / ".previous"
    try:
        for index, (staged, target) in enumerate(writes):
            target.parent.mkdir(parents=True, exist_ok=True)
            kept = None
            if target.exists():
                kept = previous / str(index)
                kept.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, kept)
            os.replace(staged, target)
            done.append((target, kept))
    except BaseException:
        for target, kept in reversed(done):
            if kept is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(kept, target)
        raise


class _chat_root:
    """Point the chat store at `data` while checking restored chats (tests restore into temporary roots)."""

    def __init__(self, store, data: Path):
        self.store, self.root = store, data / "chats"

    def __enter__(self):
        self.saved, self.store.ROOT = self.store.ROOT, self.root

    def __exit__(self, *exc):
        self.store.ROOT = self.saved


def main(argv: list[str]) -> int:
    try:
        if argv and argv[0] == "restore":
            if len(argv) < 2:
                print("usage: dsq4 restore BACKUP.zip [--apply]")
                return 2
            backup = Path(argv[1]).expanduser()
            result = restore(backup) if "--apply" in argv else plan(backup)
            if "--apply" not in argv:
                result.pop("changes")
                result["note"] = "dry run: nothing written; add --apply to restore (the current state is backed up first)"
        else:
            out = Path(argv[argv.index("--out") + 1]).expanduser() if "--out" in argv else None
            result = create(out=out, include_trash="--include-trash" in argv)
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, indent=1))
        return 1
    print(json.dumps(result, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
