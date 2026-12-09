"""Where DwarfStar Q4 keeps things. Five roots, never mixed; only ``CODE`` is tracked by Git.

=========  ==================================================  ======================================================
Root       Default                                             Holds
=========  ==================================================  ======================================================
CODE       the repository (``~/Developer/DwarfStar-Q4``)       source, tests, scripts, docs, catalog
ASSETS     ``~/AI/DwarfStar-Q4``                               Models/, Runtimes/ (the pinned Splash build), Sources/
                                                               (Splash source), Tools/ (Q4's own agent runtime),
                                                               Manifests/ (hashes, seal, evidence), Backups/,
                                                               Scratch/ (validation workspaces)
DATA       ``~/Library/Application Support/DwarfStar-Q4``      chats, settings, per-model state and generated
                                                               configuration, telemetry sessions, backups
CACHE      ``~/Library/Caches/DwarfStar-Q4``                   anything recreatable: scratch, agent browser cache
LOGS       ``~/Library/Logs/DwarfStar-Q4``                     service, lifecycle and model-server logs (rotated)
=========  ==================================================  ======================================================

Each root is resolved from its ``DSQ4_*`` environment variable (``DSQ4_ASSETS``, ``DSQ4_DATA``, ``DSQ4_CACHE``,
``DSQ4_LOGS``), then its key in ``config/local.json`` (``assets_root``, ``data_root``, ``cache_root``, ``logs_root``),
then the default above.

Isolation from production DwarfStar (src/dsq4/identity.py):

* Production's ``DWARFSTAR_*`` variables are removed from this process's environment at import, so neither this
  process nor any child it starts can be redirected by them, however the process was launched.
* Every resolved root, and every configured tool or lock path, is refused (``IsolationError``) if it lies inside a
  production DwarfStar root or contains one. There is no fallback to a production location.

Every running process serves one model. The model id is taken from ``DSQ4_MODEL``, which the command-line entry
point sets before any model-bound module is imported.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from dsq4.identity import EXECUTABLE, IsolationError, Production, default_roots, require_isolated  # noqa: F401


def scrub_production_environment(environ=None) -> list[str]:
    """Remove every production DwarfStar variable (``DWARFSTAR_*``) from ``environ``; returns the names removed."""
    environ = os.environ if environ is None else environ
    removed = sorted(name for name in environ if name.startswith(Production.ENV_PREFIX))
    for name in removed:
        del environ[name]
    return removed


SCRUBBED_ENVIRONMENT = scrub_production_environment()

CODE = Path(__file__).resolve().parents[2]
SRC = CODE / "src"
LOCAL_CONFIG = CODE / "config" / "local.json"
require_isolated(CODE, "The DwarfStar Q4 checkout")


def local_config() -> dict:
    """Machine-specific overrides. Missing file means defaults everywhere."""
    try:
        value = json.loads(LOCAL_CONFIG.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{LOCAL_CONFIG} must contain a JSON object")
    return value


def _root(variable: str, setting: str, default: Path) -> Path:
    explicit = os.environ.get(variable) or local_config().get(setting)
    path = Path(explicit).expanduser() if explicit else default
    return require_isolated(path, f"The {setting.replace('_', ' ')} ({variable})")


_DEFAULTS = default_roots()


def data_root() -> Path:
    return _root("DSQ4_DATA", "data_root", _DEFAULTS["data"])


ASSETS = _root("DSQ4_ASSETS", "assets_root", _DEFAULTS["assets"])
DATA = data_root()
CACHE = _root("DSQ4_CACHE", "cache_root", _DEFAULTS["cache"])
LOGS = _root("DSQ4_LOGS", "logs_root", _DEFAULTS["logs"])

# ASSETS
MODELS = ASSETS / "Models"
RUNTIMES = ASSETS / "Runtimes"
MANIFESTS = ASSETS / "Manifests"
SOURCES = ASSETS / "Sources"
ARCHIVE = ASSETS / "Archive"
EVIDENCE = MANIFESTS / "evidence"
TOOLS = ASSETS / "Tools"
BACKUP_ROOT = ASSETS / "Backups"
# Q4's own pinned agent runtime (Oh My Pi), never the global install production DwarfStar patched
AGENT_RUNTIME = TOOLS / "omp"
# Q4's own Splash source checkouts and release inputs (M1); never a production checkout
SPLASH_SOURCES = SOURCES / "splash-m1"
SEAL_DIRECTORY = MANIFESTS / "seal"
# Disposable workspaces the validation scripts create (scripts/validate); recreatable, never referenced by the catalog
SCRATCH = ASSETS / "Scratch"
# DATA
INSTANCES = DATA / "instances"
SHARED_CONFIG = DATA / "config"
TELEMETRY = DATA / "telemetry"
CHATS = DATA / "chats"
STATE = DATA / "state"
BACKUPS = DATA / "backups"
# CACHE
BUILD = CACHE / "build"


def roots() -> dict[str, Path]:
    """Every root, for diagnostics and the storage report."""
    return {"code": CODE, "assets": ASSETS, "data": DATA, "cache": CACHE, "logs": LOGS}


def model_id() -> str:
    value = os.environ.get("DSQ4_MODEL")
    if not value:
        raise RuntimeError("DSQ4_MODEL is not set; run through the `dsq4` command")
    if not value.replace("-", "").replace("_", "").isalnum():
        raise ValueError(f"Invalid model id {value!r}")
    return value


def instance(model: str | None = None) -> Path:
    """Runtime root for one model: generated config, state, cache, scratch."""
    return INSTANCES / (model or model_id())


def _tool(name: str, setting: str, candidates: list[Path]) -> Path:
    configured = local_config().get(setting)
    if configured:
        return Path(configured).expanduser()
    for candidate in candidates:
        if candidate.exists():
            return candidate
    found = shutil.which(name)
    return Path(found) if found else candidates[0]


def bun() -> Path:
    return _tool("bun", "bun", [Path.home() / ".bun/bin/bun"])


def omp_packages() -> Path:
    """Q4's own Oh My Pi packages (``<assets>/Tools/omp/node_modules/@oh-my-pi``). Never the global install, which
    production DwarfStar patched and pins by hash, and never found on $PATH."""
    configured = local_config().get("omp_packages")
    path = Path(configured).expanduser() if configured else AGENT_RUNTIME / "node_modules/@oh-my-pi"
    return require_isolated(path, "The agent runtime (omp_packages)")


def omp() -> Path:
    """The Oh My Pi agent CLI that provides the ACP agent: Q4's own copy, run by bun."""
    configured = local_config().get("omp")
    path = Path(configured).expanduser() if configured else omp_packages() / "pi-coding-agent/dist/cli.js"
    return require_isolated(path, "The agent CLI (omp)")


def node() -> Path:
    return _tool("node", "node", [Path("/opt/homebrew/bin/node"), Path("/usr/local/bin/node")])


def zed_cli() -> Path:
    return _tool("zed", "zed_cli", [Path("/Applications/Zed.app/Contents/MacOS/cli")])


def python() -> str:
    return sys.executable


def extra_tool_paths() -> list[str]:
    """Optional directories appended to the agent's PATH (site-specific helper tools); never production's."""
    return [str(require_isolated(Path(p).expanduser(), "An extra tool path")) for p in local_config().get("extra_tool_paths", [])]


def extra_read_paths() -> list[Path]:
    """Optional directories the Safe Auto sandbox may read; never production's."""
    return [require_isolated(Path(p).expanduser(), "An extra read path") for p in local_config().get("extra_read_paths", [])]


def admission_lock() -> Path:
    """Q4's own exclusive model-admission lock (never production's). Machine-wide exclusion against production
    DwarfStar comes from the runtime process scan (runtime_control.exclude_other_models), not from a shared lock."""
    configured = local_config().get("admission_lock")
    if configured:
        return require_isolated(Path(configured).expanduser(), "The admission lock")
    path = STATE / "admission.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    return path


def metal_info() -> dict:
    """Metal device facts from the Workstation app (`--metal-info`), cached per boot in the data root."""
    import json as _json
    import subprocess as _subprocess

    cache = CACHE / "metal.json"
    try:
        boot = _subprocess.run(["/usr/sbin/sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, _subprocess.SubprocessError):
        boot = ""
    try:
        cached = _json.loads(cache.read_text())
        if cached.get("boot") == boot:
            return cached
    except (OSError, ValueError):
        pass
    binary = workstation_binary()
    if not binary.is_file():
        return {}
    try:
        value = _json.loads(_subprocess.run([str(binary), "--metal-info"], capture_output=True, text=True, timeout=20).stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, _subprocess.SubprocessError):
        return {}
    if value.get("recommended_max_working_set_bytes"):
        value["boot"] = boot
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(_json.dumps(value) + "\n")
    return value


def workstation_app() -> Path:
    configured = local_config().get("workstation_app")
    path = Path(configured).expanduser() if configured else default_roots()["app"]
    return require_isolated(path, "The Workstation app")


def workstation_binary() -> Path:
    return workstation_app() / "Contents/MacOS" / EXECUTABLE


def scratch_root() -> Path:
    configured = local_config().get("scratch_root")
    return require_isolated(Path(configured).expanduser(), "The scratch root") if configured else CACHE / "scratch"


def child_environment() -> dict[str, str]:
    """Variables every child process needs to find the same code, data and model."""
    env = {"DSQ4_HOME": str(CODE), "DSQ4_ASSETS": str(ASSETS), "DSQ4_DATA": str(DATA),
           "DSQ4_CACHE": str(CACHE), "DSQ4_LOGS": str(LOGS), "DSQ4_PYTHON": sys.executable}
    if os.environ.get("DSQ4_MODEL"):
        env["DSQ4_MODEL"] = os.environ["DSQ4_MODEL"]
        env["DSQ4_INSTANCE"] = str(instance())
    existing = os.environ.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + existing if existing else "")
    return env
