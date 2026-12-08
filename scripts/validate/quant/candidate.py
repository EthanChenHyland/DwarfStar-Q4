"""M9: the GSQ-RCO IQ3_XXS candidate, an isolated quantization study beside Q4's MLX 4-bit target.

    python3 -B scripts/validate/quant/candidate.py manifest           the pinned manifest and its local paths
    python3 -B scripts/validate/quant/candidate.py acquire [--yes]    download the pinned files (resumable, SHA-256 verified)
    python3 -B scripts/validate/quant/candidate.py verify [--full]    sizes, or full hashes, of the installed files
    python3 -B scripts/validate/quant/candidate.py argv               the Splash command line the candidate serves with
    python3 -B scripts/validate/quant/candidate.py start | stop       serve the candidate on Q4's port, or stop it

The candidate is never a catalog model or a profile: it serves through Q4's pinned Splash with the generated qwen4
configuration, its argv changed only in its model assets (--model and --model-dir replaced, and --mmproj added: a local
GGUF target serves text only unless its projector is named, install/local.py), so the draft, context, output
ceiling, verify rows, served name, sampling, environment and every agent setting stay Q4's. A start goes through Q4's
own admission lock, pinned-engine hash check and runtime ledger, so `dsq4 runtime stop`, status and ACP work as they do
for the MLX target, and the ledger row names the candidate.
"""
import datetime
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CODE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CODE / "src"))
MANIFEST_PATH = CODE / "config/experiments/gsq-rco-iq3xxs.json"
# The candidate serves under its base model's identity (port, ledger, served name), as `dsq4 runtime --model` binds it.
os.environ["DSQ4_MODEL"] = json.loads(MANIFEST_PATH.read_text())["base_model"]

from dsq4 import acquire, paths  # noqa: E402

COMPLETE = "DSQ4-CANDIDATE-COMPLETE.json"
# The only argv values the candidate changes, and the one it adds; everything else is the qwen4 configuration's.
SWAPPED = ("--model", "--model-dir")
ADDED = "--mmproj"


class CandidateError(RuntimeError):
    pass


def manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text())


def directory(m: dict | None = None, assets: Path | None = None) -> Path:
    m = m or manifest()
    root = assets if assets is not None else paths.ASSETS
    path = (root / m["directory"]).resolve()
    if not path.is_relative_to(root.resolve() / "Experiments"):
        raise CandidateError(f"candidate directory {path} is not under {root}/Experiments")
    return path


def check_files(where: Path, m: dict, full: bool = False) -> list[str]:
    """Problems with the installed candidate: missing, wrong size, leftover partials, foreign files, or (full) a hash."""
    problems = []
    expected = {f["name"] for f in m["files"]} | {COMPLETE}
    if not where.is_dir():
        return [f"{where} does not exist"]
    for path in sorted(where.iterdir()):
        if path.name not in expected:
            problems.append(f"unexpected file {path.name}")
    for spec in m["files"]:
        path = where / spec["name"]
        if not path.is_file():
            problems.append(f"missing {spec['name']}")
            continue
        if path.stat().st_size != spec["bytes"]:
            problems.append(f"{spec['name']}: {path.stat().st_size} bytes, pinned {spec['bytes']}")
        elif full and acquire.sha256_file(path) != spec["sha256"]:
            problems.append(f"{spec['name']}: SHA-256 differs from the pinned {spec['sha256']}")
    if not problems and not (where / COMPLETE).is_file():
        problems.append(f"no {COMPLETE}: acquisition did not finish verification")
    return problems


def acquire_all(yes: bool) -> dict:
    m = manifest()
    require_experimental(m)
    where = directory(m)
    plan = []
    for spec in m["files"]:
        target = where / spec["name"]
        partial = target.with_name(target.name + ".partial")
        have = spec["bytes"] if target.is_file() else (partial.stat().st_size if partial.is_file() else 0)
        plan.append({"name": spec["name"], "source": spec["source"], "bytes": spec["bytes"], "remaining": spec["bytes"] - have})
    remaining = sum(p["remaining"] for p in plan)
    gate = acquire.disk_gate(remaining, where)
    summary = {"repository": m["repository"], "revision": m["revision"], "directory": str(where), "files": plan, "disk": gate}
    if not yes or not gate["ok"]:
        return {**summary, "started": False}
    from concurrent.futures import ThreadPoolExecutor

    with acquire.Lock(where.parent / ".acquire.lock"):
        # The files in parallel, as Q4's own model acquisition fetches them: one connection each, resumable.
        with ThreadPoolExecutor(max_workers=len(m["files"])) as pool:
            futures = [pool.submit(acquire.download, acquire.hub_url(m["repository"], m["revision"], spec["source"]),
                                   where / spec["name"], {"name": spec["name"], "bytes": spec["bytes"], "sha256": spec["sha256"]},
                                   acquire.Progress(spec["bytes"], spec["name"], every=60.0))
                       for spec in m["files"]]
            identities = [future.result() for future in futures]
        (where / COMPLETE).write_text(json.dumps({"repository": m["repository"], "revision": m["revision"],
                                                  "files": identities, "verified_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                                                 indent=1) + "\n")
    return {**summary, "started": True, "identities": identities}


def derive_argv(base: list[str], m: dict, where: Path) -> list[str]:
    """The qwen4 argv with --model and --model-dir replaced and the candidate's projector added, and nothing else."""
    argv = list(base)
    for flag in SWAPPED:
        if argv.count(flag) != 1:
            raise CandidateError(f"the qwen4 configuration has {argv.count(flag)} {flag}; expected exactly one")
    if ADDED in argv:
        raise CandidateError(f"the qwen4 configuration already has {ADDED}")
    projector = next(f["name"] for f in m["files"] if f["role"] == "projector")
    argv[argv.index("--model") + 1] = m["splash_model_name"]
    position = argv.index("--model-dir") + 1
    argv[position] = str(where)
    argv[position + 1:position + 1] = [ADDED, str(where / projector)]
    return argv


def options(argv: list[str]) -> dict:
    """flag -> value (None for a bare flag) of a launcher argv's options."""
    found, index = {}, 0
    while index < len(argv):
        word = argv[index]
        if word.startswith("--"):
            value = argv[index + 1] if index + 1 < len(argv) and not argv[index + 1].startswith("--") else None
            found[word] = value
            index += 2 if value is not None else 1
        else:
            index += 1
    return found


def changed_values(base: list[str], derived: list[str]) -> list[str]:
    """The options added, removed or given another value between two argvs; positional words must match."""
    a, b = options(base), options(derived)
    if [w for w in base if not w.startswith("--") and w not in a.values()] != [w for w in derived if not w.startswith("--") and w not in b.values()]:
        return ["<positional>"]
    return sorted(k for k in a.keys() | b.keys() if a.get(k, "<absent>") != b.get(k, "<absent>"))


def _serve() -> None:
    """Child entry point: Q4's serve_owned, with the candidate's argv."""
    import fcntl

    from dsq4 import runtime_control as rc

    lock = open(paths.admission_lock(), "r")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise CandidateError("another local runtime holds exclusive model admission; nothing was started")
    os.set_inheritable(lock.fileno(), True)
    rc.exclude_other_models()
    require_experimental(manifest())
    c = rc.pinned()  # the pinned engine, shaders and adapter, by hash: no patched Splash can start
    m = manifest()
    where = directory(m)
    problems = check_files(where, m)
    if problems:
        raise CandidateError("candidate files are not ready; nothing was started: " + "; ".join(problems))
    argv = derive_argv(c["argv"], m, where)
    env = dict(os.environ)
    for key in list(env):
        if key.startswith(("DS4_", "DSTAR_", "MOESPRESSO_", "MTPLX_", "LLAMA_ARG_", "SPLASH_", "HF_", "HUGGINGFACE_", "DWARFSTAR_")):
            del env[key]
    env.update(c["environment"])
    for key in ("HOME", "SPLASH_DATA_DIR", "TMPDIR"):
        if env.get(key):
            paths.require_isolated(Path(env[key]), f"Splash's {key}").mkdir(parents=True, exist_ok=True)
    os.chdir(rc.RUNTIME_DIR)
    os.execve(str(rc.SERVER), argv, env)


def require_experimental(m: dict) -> None:
    """A rejected candidate (M9: KEEP MLX) never starts or downloads again; its manifest stays as the study's record."""
    if m.get("status") != "experimental":
        raise CandidateError(f"candidate {m['id']} is {m.get('status')}: {m.get('decision', 'not an active experiment')}")


def start() -> dict:
    from dsq4 import runtime_control as rc

    require_experimental(manifest())
    if rc.owned():
        raise CandidateError("a Q4 model is already running; stop it first (`dsq4 runtime --model qwen4 stop`)")
    m = manifest()
    problems = check_files(directory(m), m)
    if problems:
        raise CandidateError("candidate files are not ready; nothing was started: " + "; ".join(problems))
    rc.exclude_other_models()
    rc.pinned()
    admission = rc.admit_memory()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    rc.SERVER_LOGS.mkdir(parents=True, exist_ok=True)
    log = rc.SERVER_LOGS / f"server-{stamp}-{m['id']}.log"
    started_at = time.time()
    with log.open("w") as stream:
        child = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "_serve"], stdout=stream,
                                 stderr=subprocess.STDOUT, start_new_session=True, env={**os.environ, **paths.child_environment()})
    deadline = time.monotonic() + rc.STARTUP_TIMEOUT_S
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise CandidateError(f"candidate startup exited {child.returncode}.\n{log.read_text(errors='replace')[-2500:]}\nLog: {log}")
        current = rc.identity(child.pid)
        if current and rc.is_server_command(current["command"]):
            ledger = {**current, "log": str(log), "started_at": started_at, "model": rc.MODEL, "candidate": m["id"],
                      "candidate_revision": m["revision"]}
            rc.save(rc.STATE / "server.json", ledger)
            if rc.health()["ok"]:
                ledger["load_seconds"] = time.time() - started_at
                rc.save(rc.STATE / "server.json", ledger)
                return {"ok": True, "pid": child.pid, "candidate": m["id"], "load_seconds": ledger["load_seconds"],
                        "log": str(log), "admission": admission}
        time.sleep(0.5)
    raise CandidateError(f"candidate startup still pending after {rc.STARTUP_TIMEOUT_S} s: {log}")


def main(argv: list[str]) -> None:
    action = argv[0] if argv else "manifest"
    if action == "manifest":
        m = manifest()
        print(json.dumps({**m, "local_directory": str(directory(m))}, indent=1))
    elif action == "acquire":
        print(json.dumps(acquire_all("--yes" in argv), indent=1))
    elif action == "verify":
        m = manifest()
        problems = check_files(directory(m), m, full="--full" in argv)
        print(json.dumps({"ok": not problems, "full": "--full" in argv, "problems": problems}, indent=1))
        sys.exit(0 if not problems else 1)
    elif action == "argv":
        from dsq4 import runtime_control as rc

        m = manifest()
        base = rc.config()["argv"]
        derived = derive_argv(base, m, directory(m))
        print(json.dumps({"argv": derived, "changed": changed_values(base, derived)}, indent=1))
    elif action == "_serve":
        _serve()
    elif action == "start":
        print(json.dumps(start(), indent=1))
    elif action == "stop":
        subprocess.run([str(CODE / "bin/dsq4"), "runtime", "--model", "qwen4", "stop"], check=True)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
