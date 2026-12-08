"""M8 EXPERIMENT ONLY: add or remove one temporary Zed agent entry for the Q4-local OpenCode.

    python3 -B scripts/validate/harness/zed_experiment.py add|remove|check [--settings PATH]

The entry is named `Q4 EXP · OpenCode LOW` and launches only scripts/validate/harness/opencode_q4.py acp. Every other
entry (production DwarfStar's and Q4's four `Q4 · ` profiles) is kept exactly; the file is backed up first and read
back after writing, and the backup is restored if anything else changed.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETTINGS = Path.home() / ".config/zed/settings.json"
BACKUPS = Path.home() / "AI/DwarfStar-Q4/Manifests/evidence/m8/zed-backups"
NAME = "Q4 EXP · OpenCode LOW"
PYTHON = "/opt/homebrew/bin/python3.12"


def entry() -> dict:
    return {"type": "custom", "command": PYTHON, "args": ["-B", str(HERE / "opencode_q4.py"), "acp"], "env": {}}


def _write(settings: Path, change) -> dict:
    document = json.loads(settings.read_text())
    before = dict(document.get("agent_servers", {}))
    others = {name: value for name, value in before.items() if name != NAME}
    servers = change(dict(before))
    document["agent_servers"] = servers
    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / ("settings-" + time.strftime("%Y%m%dT%H%M%S") + ".json")
    shutil.copy2(settings, backup)
    temporary = settings.with_name(settings.name + ".m8-tmp")
    temporary.write_text(json.dumps(document, indent=2) + "\n")
    temporary.replace(settings)
    after = json.loads(settings.read_text())
    rest_before = {k: v for k, v in json.loads(backup.read_text()).items() if k != "agent_servers"}
    rest_after = {k: v for k, v in after.items() if k != "agent_servers"}
    after_others = {name: value for name, value in after.get("agent_servers", {}).items() if name != NAME}
    if after_others != others or rest_after != rest_before:
        shutil.copy2(backup, settings)
        raise RuntimeError("Zed settings changed beyond the experimental entry; restored " + str(backup))
    return {"ok": True, "backup": str(backup), "entries": list(after.get("agent_servers", {})), "others_unchanged": True}


def add(settings: Path = SETTINGS) -> dict:
    return _write(settings, lambda servers: {**servers, NAME: entry()})


def remove(settings: Path = SETTINGS) -> dict:
    return _write(settings, lambda servers: {k: v for k, v in servers.items() if k != NAME})


def check(settings: Path = SETTINGS) -> dict:
    servers = json.loads(settings.read_text()).get("agent_servers", {})
    return {"present": NAME in servers, "matches": servers.get(NAME) == entry(), "entries": list(servers)}


if __name__ == "__main__":
    argv = sys.argv[1:]
    target = Path(argv[argv.index("--settings") + 1]) if "--settings" in argv else SETTINGS
    action = argv[0] if argv else "check"
    print(json.dumps({"add": add, "remove": remove, "check": check}[action](target), indent=1))
