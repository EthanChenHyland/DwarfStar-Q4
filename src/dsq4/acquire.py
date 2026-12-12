"""Explicit, verified, Q4-only acquisition of the model, its draft and the Splash runtime (docs/ACQUISITION.md).

    dsq4 runtime acquire [--yes]          the pinned Splash 1.7.7-m1 release tarball → <assets>/Runtimes/<runtime id>
    dsq4 model acquire [--model ID] [--yes]   each catalog model's (or one model's) target and draft directories → <assets>/Models/...
    dsq4 model verify [--model ID] [--full]   every installed file against the catalog (--full re-hashes everything)

Without --yes each command prints its plan (files, sizes, hashes, destination, free space, the disk gate) and changes
nothing. Downloads never happen in `dsq4 setup`.

Rules:
* Every URL is pinned: a Hugging Face `resolve/<full commit>/<file>` URL or the GitHub release asset of the pinned tag.
* Every destination is under Q4's roots (`require_isolated`); nothing touches production DwarfStar, a Hugging Face
  cache, ~/.cache, a global Splash, or a global installer. Plain HTTPS through urllib: no credentials, no Hub library.
* Each file is written to `<file>.partial` with `<file>.partial.json` beside it, resumed with HTTP Range after an
  interruption, verified (size, then SHA-256 for LFS files and the runtime tarball, git blob SHA-1 for small Hub files)
  and only then renamed into place. A file that fails verification is moved aside as `<file>.rejected`.
* A per-target lock stops two acquisitions. A directory is complete only when its `DSQ4-COMPLETE.json` marker exists,
  written last, listing every file and its hashes.
* The runtime tarball is unpacked into `<runtime>.partial`, its engine and metallib checked against the published
  hashes, and only then renamed into place. A runtime whose published hashes do not match is never promoted or run.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dsq4 import catalog, paths
from dsq4.identity import require_isolated

GIB = 1 << 30
USER_AGENT = "dsq4-acquire/1"
COMPLETE = catalog.COMPLETE
CHUNK = 8 << 20
SSD_CACHE_CEILING_GIB = 32  # Splash's --max-cache-disk auto ceiling, kept free beside the downloads
MARGIN = 0.10


class AcquisitionError(RuntimeError):
    pass


# ------------------------------------------------------------------ hashing


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path: Path, spec: dict) -> dict:
    """Size, then the pinned hash. Returns the identity recorded in the completion marker."""
    size = path.stat().st_size
    if size != spec["bytes"]:
        raise AcquisitionError(f"{path.name}: {size} bytes, expected {spec['bytes']}")
    identity = {"name": spec["name"], "bytes": size, "sha256": sha256_file(path)}
    if spec.get("sha256") and identity["sha256"] != spec["sha256"]:
        raise AcquisitionError(f"{path.name}: SHA-256 {identity['sha256']} differs from the pinned {spec['sha256']}")
    if spec.get("git_blob_sha1"):
        blob = git_blob_sha1(path)
        if blob != spec["git_blob_sha1"]:
            raise AcquisitionError(f"{path.name}: git blob {blob} differs from the pinned {spec['git_blob_sha1']}")
        identity["git_blob_sha1"] = blob
    if not spec.get("sha256") and not spec.get("git_blob_sha1"):
        raise AcquisitionError(f"{spec['name']}: no pinned hash; refusing an unverifiable file")
    return identity


# ------------------------------------------------------------------ download


class Progress:
    def __init__(self, total: int, label: str, stream=sys.stderr, every: float = 10.0):
        self.total, self.label, self.stream, self.every = total, label, stream, every
        self.done, self.start, self.lock = 0, time.monotonic(), threading.Lock()
        self.last = self.start

    def add(self, count: int) -> None:
        with self.lock:
            self.done += count
            now = time.monotonic()
            if now - self.last >= self.every:
                self.last = now
                rate = self.done / max(now - self.start, 1e-6)
                print(f"{self.label}: {self.done / GIB:.2f} of {self.total / GIB:.2f} GiB this run · {rate / (1 << 20):.1f} MiB/s",
                      file=self.stream, flush=True)


def _open(url: str, offset: int, timeout: float):
    headers = {"User-Agent": USER_AGENT}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)


def download(url: str, destination: Path, spec: dict, progress: Progress | None = None, attempts: int = 5,
             timeout: float = 60.0) -> dict:
    """One pinned file into place, verified; resumable. Returns its identity."""
    destination = require_isolated(destination, "A download destination")
    if destination.is_file():
        return verify_file(destination, spec)  # already promoted: verify, never fetch again
    partial = destination.with_name(destination.name + ".partial")
    sidecar = destination.with_name(destination.name + ".partial.json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps({"url": url, "bytes": spec["bytes"], "sha256": spec.get("sha256"),
                                   "git_blob_sha1": spec.get("git_blob_sha1"), "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")
    error = None
    for attempt in range(1, attempts + 1):
        offset = partial.stat().st_size if partial.exists() else 0
        if offset > spec["bytes"]:
            partial.unlink()
            offset = 0
        if offset == spec["bytes"]:
            break
        try:
            with _open(url, offset, timeout) as response:
                status = getattr(response, "status", 200)
                if offset and status != 206:
                    offset = 0  # the server ignored Range: start over
                with partial.open("r+b" if offset else "wb") as stream:
                    stream.seek(offset)
                    stream.truncate()
                    for chunk in iter(lambda: response.read(CHUNK), b""):
                        stream.write(chunk)
                        if progress:
                            progress.add(len(chunk))
            if partial.stat().st_size == spec["bytes"]:
                break
            error = AcquisitionError(f"{destination.name}: connection ended at {partial.stat().st_size} of {spec['bytes']} bytes")
        except (urllib.error.URLError, OSError, TimeoutError) as caught:
            error = caught
        time.sleep(min(2 ** attempt, 30))
    else:
        raise AcquisitionError(f"{destination.name}: not complete after {attempts} attempts ({error}); the .partial is kept for a resume")
    try:
        identity = verify_file(partial, spec)
    except AcquisitionError:
        rejected = destination.with_name(destination.name + ".rejected")
        partial.replace(rejected)
        sidecar.unlink(missing_ok=True)
        raise
    partial.replace(destination)  # atomic promotion
    sidecar.unlink(missing_ok=True)
    return identity


class Lock:
    def __init__(self, path: Path):
        self.path = require_isolated(path, "An acquisition lock")

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open("a")
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.stream.close()
            raise AcquisitionError(f"another acquisition holds {self.path}") from None
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.stream, fcntl.LOCK_UN)
        self.stream.close()


def free_bytes(path: Path) -> int:
    probe = path
    while not probe.exists():
        probe = probe.parent
    return shutil.disk_usage(probe).free


def disk_gate(remaining: int, where: Path, ceiling_gib: float = SSD_CACHE_CEILING_GIB) -> dict:
    need = int(remaining * (1 + MARGIN) + ceiling_gib * GIB)
    free = free_bytes(where)
    return {"remaining_bytes": remaining, "required_free_bytes": need, "free_bytes": free, "ok": free >= need}


# ------------------------------------------------------------------ models


def hub_url(repository: str, revision: str, name: str) -> str:
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise AcquisitionError(f"{repository}: revision {revision!r} is not a full commit; acquisition never follows a branch")
    return f"https://huggingface.co/{repository}/resolve/{revision}/{name}"


def file_source(asset: dict, spec: dict) -> tuple[str, str]:
    """The pinned repository and full commit one file comes from: the directory's own, or the file's when its entry names
    another (M19: a conversion that ships no tokenizer.json takes the tokenizer files of the pin Q4 already served)."""
    return spec.get("repository", asset["repository"]), spec.get("revision", asset["revision"])


def directory_assets(model_id: str) -> dict[str, dict]:
    return {role: asset for role, asset in catalog.model(model_id)["assets"].items() if asset.get("kind") == "directory"}


def complete(directory: Path) -> dict | None:
    try:
        return json.loads((directory / COMPLETE).read_text())
    except (OSError, ValueError):
        return None


def donors(asset: dict, directory: Path) -> list[Path]:
    """Completed directories of the same repository at another revision: Q4's own earlier pins of this asset."""
    prefix = asset["repository"].replace("/", "--") + "@"
    root = directory.parent
    return sorted(p for p in root.glob(prefix + "*") if p != directory and p.is_dir() and complete(p)) if root.is_dir() else []


def reusable(asset: dict, directory: Path, spec: dict) -> Path | None:
    """A file of an earlier completed revision whose recorded identity (size and pinned hash) equals this pin's. It is
    only a candidate: `adopt` re-hashes the clone against the new pin before it is used."""
    for donor in donors(asset, directory):
        row = {f["name"]: f for f in complete(donor)["files"]}.get(spec["name"])
        path = donor / spec["name"]
        if not row or not path.is_file() or row.get("bytes") != spec["bytes"] or path.stat().st_size != spec["bytes"]:
            continue
        if (spec.get("sha256") and row.get("sha256") == spec["sha256"]) or \
                (not spec.get("sha256") and spec.get("git_blob_sha1") and row.get("git_blob_sha1") == spec["git_blob_sha1"]):
            return path
    return shared(directory, spec)


def shared(directory: Path, spec: dict) -> Path | None:
    """M18: the same bytes under another model's completed directory in this family (any repository, any file name),
    matched by the recorded pinned hash (SHA-256, or the git blob of a small Hub file) and size only: Swift's GGUF ships
    the n-gram shard the abliterated GGUF already holds. Like any donor it is only a candidate; `adopt` re-hashes the clone."""
    root = directory.parent
    key = "sha256" if spec.get("sha256") else "git_blob_sha1"
    if not spec.get(key) or not root.is_dir():
        return None
    for donor in sorted(p for p in root.iterdir() if p != directory and p.is_dir()):
        marker = complete(donor)
        for row in (marker or {}).get("files", []):
            path = donor / row.get("name", "")
            if row.get(key) == spec[key] and row.get("bytes") == spec["bytes"] and path.is_file() \
                    and path.stat().st_size == spec["bytes"]:
                return path
    return None


def donor_name(source: Path) -> str:
    """The donor's directory under the family folder (a GGUF shard sits one folder deeper)."""
    return next((p.name for p in source.parents if p.parent == paths.MODELS or "@" in p.name), source.parent.name)


def adopt(source: Path, target: Path, spec: dict) -> dict:
    """Place a reusable file without downloading it: an APFS clone (copy-on-write: no copy, no extra space) to a staging
    name, verified against the new pin (size and every pinned hash), then renamed into place. A clone that does not
    verify is removed and the file is downloaded as usual."""
    target = require_isolated(target, "A reused model file")
    staged = target.with_name(target.name + ".reuse")
    staged.unlink(missing_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/bin/cp", "-c", "-p", str(source), str(staged)], check=True)
    try:
        identity = verify_file(staged, spec)
    except AcquisitionError:
        staged.unlink(missing_ok=True)
        raise
    staged.replace(target)
    return identity


def plan_model(model_id: str) -> dict:
    rows, remaining = [], 0
    for role, asset in directory_assets(model_id).items():
        directory = paths.ASSETS / asset["path"]
        done = complete(directory) is not None
        for spec in asset["files"]:
            target = directory / spec["name"]
            partial = target.with_name(target.name + ".partial")
            donor = None if done or target.is_file() else reusable(asset, directory, spec)
            have = spec["bytes"] if done or target.is_file() or donor else (partial.stat().st_size if partial.is_file() else 0)
            remaining += spec["bytes"] - have
            rows.append({"role": role, "file": spec["name"], "bytes": spec["bytes"], "have": have,
                         "hash": spec.get("sha256") or ("git:" + spec.get("git_blob_sha1", "")),
                         **({"reuse_from": donor_name(donor)} if donor else {})})
    gate = disk_gate(remaining, paths.MODELS)
    return {"model": model_id, "roles": {role: {"repository": a["repository"], "revision": a["revision"], "path": str(paths.ASSETS / a["path"]),
                                                "license": a.get("license"), "bytes": a["bytes"], "complete": complete(paths.ASSETS / a["path"]) is not None}
                                         for role, a in directory_assets(model_id).items()},
            "files": rows, "disk_gate": gate}


def acquire_model(model_id: str, parallel: int = 3) -> dict:
    plan = plan_model(model_id)
    if not plan["disk_gate"]["ok"]:
        g = plan["disk_gate"]
        raise AcquisitionError(f"disk gate: {g['free_bytes'] / GIB:.1f} GiB free, {g['required_free_bytes'] / GIB:.1f} GiB required "
                               "(remaining download + 10% + the SSD-cache ceiling); nothing was downloaded or deleted")
    results = {}
    for role, asset in directory_assets(model_id).items():
        directory = require_isolated(paths.ASSETS / asset["path"], f"The {role} directory")
        if complete(directory):
            results[role] = {"state": "already complete", "path": str(directory)}
            continue
        with Lock(catalog.acquisition_lock(directory)):
            reused = {}
            for spec in asset["files"]:  # identical bytes already on this Mac (an earlier pin or, M18, another model): cloned and re-verified
                target = directory / spec["name"]
                source = None if target.is_file() else reusable(asset, directory, spec)
                if source:
                    try:
                        adopt(source, target, spec)
                        reused[spec["name"]] = donor_name(source)
                    except AcquisitionError:
                        pass  # downloaded below like any missing file
            todo = [s for s in asset["files"] if not (directory / s["name"]).is_file()]
            progress = Progress(sum(s["bytes"] for s in todo), f"{role} {asset['repository']}")
            with ThreadPoolExecutor(max_workers=parallel) as pool:
                futures = {s["name"]: pool.submit(download, hub_url(*file_source(asset, s), s["name"]),
                                                  directory / s["name"], s, progress) for s in asset["files"]}
                identities = [futures[s["name"]].result() for s in asset["files"]]
            extra = sorted(p.name for p in directory.iterdir() if p.is_file() and p.name not in {s["name"] for s in asset["files"]}
                           and not p.name.startswith("."))
            marker = {"schema": 1, "product": "dwarfstar-q4", "role": role, "repository": asset["repository"], "revision": asset["revision"],
                      "license": asset.get("license"), "completed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      "bytes": sum(i["bytes"] for i in identities), "files": identities, "unexpected_files": extra,
                      **({"reused_from": reused} if reused else {})}
            temporary = directory / (COMPLETE + ".tmp")
            temporary.write_text(json.dumps(marker, indent=1) + "\n")
            temporary.replace(directory / COMPLETE)
            manifest = require_isolated(paths.MANIFESTS / "models" / f"{model_id}-{role}.json", "A model manifest")
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(json.dumps(marker, indent=1) + "\n")
            results[role] = {"state": "acquired", "path": str(directory), "bytes": marker["bytes"], "files": len(identities),
                             "reused": reused, "downloaded_bytes": sum(s["bytes"] for s in todo)}
    from dsq4 import instance  # the record the model start checks (paths, sizes, hashes): kept in step with the pin

    try:
        record = instance.verify_assets(model_id)
    except OSError as error:
        record = {"verified": False, "errors": [str(error)]}
    return {"ok": bool(record.get("verified")), "model": model_id, "roles": results,
            "verified_record": {"verified": record.get("verified"), "errors": record.get("errors")}}


def verify_model(model_id: str, full: bool = False) -> dict:
    report, ok = {}, True
    for role, asset in directory_assets(model_id).items():
        directory = paths.ASSETS / asset["path"]
        marker = complete(directory)
        problems = []
        if marker is None:
            problems.append("not complete (no DSQ4-COMPLETE.json)")
        else:
            if marker.get("revision") != asset["revision"]:
                problems.append(f"marker revision {marker.get('revision')} differs from the catalog {asset['revision']}")
            recorded = {f["name"]: f for f in marker["files"]}
            for spec in asset["files"]:
                path = directory / spec["name"]
                if not path.is_file():
                    problems.append(f"missing {spec['name']}")
                elif path.stat().st_size != spec["bytes"]:
                    problems.append(f"{spec['name']}: size differs")
                elif full:
                    try:
                        verify_file(path, spec)
                    except AcquisitionError as error:
                        problems.append(str(error))
                elif spec.get("sha256") and recorded.get(spec["name"], {}).get("sha256") != spec["sha256"]:
                    problems.append(f"{spec['name']}: marker hash differs from the catalog")
        ok &= not problems
        report[role] = {"path": str(directory), "complete": marker is not None, "problems": problems, "full_hash": full}
    return {"ok": ok, "model": model_id, "roles": report}


# ------------------------------------------------------------------ runtime


def runtime_paths(runtime_id: str) -> dict:
    pin = catalog.load()["runtimes"]["runtimes"][runtime_id]
    artifact = pin["release_artifacts"][pin["release_tarball"]]
    return {"pin": pin, "artifact": artifact, "tarball": paths.ASSETS / pin["tarball_directory"] / pin["release_tarball"],
            "runtime": paths.ASSETS / pin["directory"]}


def plan_runtime(runtime_id: str) -> dict:
    r = runtime_paths(runtime_id)
    installed = (r["runtime"] / "dsq4-runtime.json").is_file()
    tarball = r["tarball"]
    have = r["artifact"]["bytes"] if tarball.is_file() else (tarball.with_name(tarball.name + ".partial").stat().st_size
                                                             if tarball.with_name(tarball.name + ".partial").is_file() else 0)
    return {"runtime": runtime_id, "url": r["artifact"]["url"], "sha256": r["artifact"]["sha256"], "bytes": r["artifact"]["bytes"],
            "tarball": str(tarball), "destination": str(r["runtime"]), "installed": installed,
            "published": r["pin"]["published_hashes"], "disk_gate": disk_gate(r["artifact"]["bytes"] - have + 2 * r["artifact"]["bytes"], r["runtime"], 0)}


def _safe_extract(tarball: Path, into: Path) -> None:
    with tarfile.open(tarball, "r:gz") as archive:
        for member in archive.getmembers():
            name = Path(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise AcquisitionError(f"unsafe path in the runtime tarball: {member.name}")
        archive.extractall(into, filter="data")


def acquire_runtime(runtime_id: str) -> dict:
    r = runtime_paths(runtime_id)
    runtime = require_isolated(r["runtime"], "The runtime directory")
    if (runtime / "dsq4-runtime.json").is_file():
        return {"ok": True, "state": "already installed", "runtime": str(runtime), **json.loads((runtime / "dsq4-runtime.json").read_text())}
    spec = {"name": r["pin"]["release_tarball"], "bytes": r["artifact"]["bytes"], "sha256": r["artifact"]["sha256"]}
    with Lock(catalog.acquisition_lock(runtime)):
        identity = download(r["artifact"]["url"], r["tarball"], spec, Progress(spec["bytes"], "runtime tarball"))
        staging = runtime.with_name(runtime.name + ".partial")
        if staging.exists():
            shutil.rmtree(staging)
        unpack = runtime.with_name(runtime.name + ".unpack")
        if unpack.exists():
            shutil.rmtree(unpack)
        unpack.mkdir(parents=True)
        _safe_extract(r["tarball"], unpack)
        tops = [p for p in unpack.iterdir() if not p.name.startswith(".")]
        top = tops[0] if len(tops) == 1 and tops[0].is_dir() else unpack
        top.rename(staging)
        if unpack.exists():
            shutil.rmtree(unpack)
        published = r["pin"]["published_hashes"]
        measured = {name: sha256_file(staging / name) for name in ("engine/splash", "engine/splash.metallib") if (staging / name).is_file()}
        mismatched = {name: measured.get(name) for name, digest in published.items() if name.startswith("engine/") and measured.get(name) != digest}
        if mismatched:
            raise AcquisitionError(f"published hashes do not match ({mismatched}); the unpacked runtime stays in {staging} and is never run")
        record = {"schema": 1, "product": "dwarfstar-q4", "runtime": runtime_id, "release": r["pin"]["release"],
                  "tarball": identity, "installed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "engine_sha256": measured["engine/splash"], "metallib_sha256": measured["engine/splash.metallib"],
                  "shader_sha256": {p.name: sha256_file(p) for p in sorted((staging / "engine").glob("*.metallib"))},
                  "adapter_sha256": {"install/gguf.py": sha256_file(staging / "install/gguf.py")},
                  "release_json": json.loads((staging / "release.json").read_text()) if (staging / "release.json").is_file() else None,
                  "published_hashes_match": True}
        (staging / "dsq4-runtime.json").write_text(json.dumps(record, indent=1) + "\n")
        staging.rename(runtime)  # atomic promotion
    return {"ok": True, "state": "installed", "runtime": str(runtime), **record}


# ------------------------------------------------------------------ CLI


def _print(value: dict) -> None:
    print(json.dumps(value, indent=1, default=str))


def runtime_main(argv: list[str]) -> int:
    runtime_id = next(iter(catalog.load()["runtimes"]["runtimes"]))
    try:
        if "--yes" not in argv:
            _print({"dry_run": True, **plan_runtime(runtime_id), "to_download": "rerun with --yes"})
            return 0
        _print(acquire_runtime(runtime_id))
        return 0
    except (AcquisitionError, OSError) as error:
        _print({"ok": False, "error": str(error)})
        return 1


def model_main(argv: list[str]) -> int:
    """`dsq4 model acquire|verify [--model ID]`: one model, or every model in the catalog (M17: two; M18: three)."""
    chosen = argv[argv.index("--model") + 1] if "--model" in argv and argv.index("--model") + 1 < len(argv) else None
    model_ids = [catalog.model(chosen)["id"]] if chosen else list(catalog.models())
    try:
        if argv[:1] == ["verify"]:
            results = [verify_model(m, full="--full" in argv) for m in model_ids]
            _print(results[0] if len(results) == 1 else {"ok": all(r["ok"] for r in results), "models": results})
            return 0 if all(r["ok"] for r in results) else 1
        if argv[:1] != ["acquire"]:
            print(__doc__)
            return 2
        if "--yes" not in argv:
            plans = [{"dry_run": True, **plan_model(m), "to_download": "rerun with --yes"} for m in model_ids]
            _print(plans[0] if len(plans) == 1 else {"dry_run": True, "models": plans})
            return 0
        results = [acquire_model(m) for m in model_ids]
        _print(results[0] if len(results) == 1 else {"ok": all(r["ok"] for r in results), "models": results})
        return 0 if all(r["ok"] for r in results) else 1
    except (AcquisitionError, OSError) as error:
        _print({"ok": False, "error": str(error)})
        return 1
