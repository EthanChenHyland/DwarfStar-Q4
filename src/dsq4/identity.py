"""DwarfStar Q4's identity, and the production DwarfStar identity it must never touch.

Q4 is an independent product derived from DwarfStar v1.1.1 (docs/PROVENANCE.md). Both run on the same Mac, so every
operating-system, filesystem, network, editor and agent name Q4 uses is defined here once, next to the production
value it must differ from. ``dsq4.paths`` refuses any root that overlaps a production root, and the isolation tests
(tests/test_isolation.py) check every pair below.

Production values are facts about DwarfStar 1.1.1 (commit 7645db7), recorded for collision checks only. Q4 code may
read them to *refuse* things; it never writes to, executes or imports anything they name.
"""
from __future__ import annotations

import os
import pwd
from pathlib import Path

PRODUCT = "DwarfStar Q4"
PRODUCT_ID = "dwarfstar-q4"
VERSION_SCHEME = "independent (0.x); never compared with DwarfStar's version"

# Operating-system identity of the Workstation app
APP_NAME = "DwarfStar Q4"
APP_BUNDLE = "DwarfStar Q4.app"
BUNDLE_ID = "local.dwarfstar-q4.workstation"
EXECUTABLE = "DwarfStarQ4"
WINDOW_AUTOSAVE = "DwarfStarQ4Main"

# Network (loopback only)
MODEL_PORT = 8130
SERVICE_PORT = 8138
TELEMETRY_PORT = 8139

# Environment, editor, agent and backup namespaces
ENV_PREFIX = "DSQ4_"
ZED_PREFIX = "Q4 · "
AGENT_STATE_PREFIX = ".omp-dsq4-"     # <workspace>/.omp-dsq4-<namespace>-agent
WORKSPACE_STATE_PREFIX = ".dsq4-"     # <workspace>/.dsq4-<namespace>-{tmp,root}
AGENT_STATE_GLOB = AGENT_STATE_PREFIX + "*-agent"
SERVED_MODEL_ID = "qwen4-35b-a3b"
AGENT_PROVIDER = "dsq4-local"
BACKUP_KIND = "DwarfStar Q4 backup"
BACKUP_PRODUCT = PRODUCT_ID
BACKUP_PREFIX = "DwarfStarQ4-Backup-"


def real_home() -> Path:
    """The account's home from the user database, not $HOME, so a redirected HOME cannot hide production roots."""
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return Path.home()


def default_roots(home: Path | None = None) -> dict[str, Path]:
    home = home or Path.home()
    return {
        "code": home / "Developer/DwarfStar-Q4",
        "assets": home / "AI/DwarfStar-Q4",
        "data": home / "Library/Application Support/DwarfStar-Q4",
        "cache": home / "Library/Caches/DwarfStar-Q4",
        "logs": home / "Library/Logs/DwarfStar-Q4",
        "app": home / "Applications" / APP_BUNDLE,
    }


class Production:
    """Production DwarfStar 1.1.1: what Q4 must never write, execute, delete or share."""

    VERSION = "1.1.1"
    COMMIT = "7645db7d36692ff119c4e077fab3e3f8944735ba"
    REPOSITORY_SLUGS = ("ethanchenhyland/dwarfstar",)
    BUNDLE_ID = "local.dwarfstar.Workstation"
    APP_BUNDLE = "DwarfStar Workstation.app"
    EXECUTABLE = "DwarfStarWorkstation"
    WINDOW_AUTOSAVE = "DwarfStarWorkstationMain"
    MODEL_PORTS = (8030, 8031, 8032)
    SERVICE_PORT = 8038
    TELEMETRY_PORT = 8039
    PORTS = (*MODEL_PORTS, SERVICE_PORT, TELEMETRY_PORT)
    ENV_PREFIX = "DWARFSTAR_"
    ZED_PREFIX = "DwarfStar "
    AGENT_STATE_GLOB = ".omp-dwarfstar-*-agent"
    WORKSPACE_STATE_PREFIX = ".dwarfstar-"
    BACKUP_KIND = "DwarfStar backup"
    BACKUP_PREFIX = "DwarfStar-Backup-"
    SERVED_MODEL_IDS = ("qwen3.8-flash-next",)
    # The global Oh My Pi install production patched and pinned by hash (acp/omp-patch.json in 1.1.1).
    GLOBAL_AGENT = (".bun/install/global", ".bun/bin/omp")

    @staticmethod
    def roots(home: Path | None = None) -> dict[str, Path]:
        home = home or real_home()
        return {
            "code": home / "Developer/DwarfStar",
            "assets": home / "AI/DwarfStar",
            "data": home / "Library/Application Support/DwarfStar",
            "cache": home / "Library/Caches/DwarfStar",
            "logs": home / "Library/Logs/DwarfStar",
            "app": home / "Applications" / Production.APP_BUNDLE,
            "legacy_app_support": home / "Library/Application Support/DwarfStar Workstation",
            "global_agent": home / Production.GLOBAL_AGENT[0],
            "global_agent_bin": home / Production.GLOBAL_AGENT[1],
        }

    @staticmethod
    def all_roots() -> list[Path]:
        """Production roots under the real home and, when HOME is redirected, under $HOME too."""
        homes = {real_home(), Path.home()}
        return sorted({root for home in homes for root in Production.roots(home).values()})


class IsolationError(RuntimeError):
    """A Q4 path, port or name would overlap production DwarfStar."""


def _absolute(path: Path) -> Path:
    path = Path(os.path.abspath(Path(path).expanduser()))
    try:
        return path.resolve()
    except OSError:
        return path


def overlaps_production(path: Path) -> Path | None:
    """The production root that ``path`` is inside of, or that is inside ``path`` (an ancestor such as ~/Library
    would let writes reach it), else None."""
    candidate = _absolute(path)
    for root in Production.all_roots():
        target = _absolute(root)
        if candidate == target or candidate.is_relative_to(target) or target.is_relative_to(candidate):
            return root
    return None


def require_isolated(path: Path, what: str) -> Path:
    found = overlaps_production(path)
    if found is not None:
        raise IsolationError(f"{what} {path} overlaps production DwarfStar ({found}); DwarfStar Q4 refuses to use it")
    return Path(path).expanduser()


def require_q4_port(port: int, what: str = "port") -> int:
    if int(port) in Production.PORTS:
        raise IsolationError(f"{what} {port} is production DwarfStar's; DwarfStar Q4 uses {MODEL_PORT}/{SERVICE_PORT}/{TELEMETRY_PORT}")
    return int(port)


def is_production_remote(url: str) -> bool:
    low = url.lower().rstrip("/")
    if low.endswith(".git"):
        low = low[:-4]
    if any(low.endswith(slug) or (slug + "/") in low for slug in Production.REPOSITORY_SLUGS):
        return True
    local = str(_absolute(Production.roots()["code"])).lower()
    return low.removeprefix("file://") in (local, local + "/.git")
