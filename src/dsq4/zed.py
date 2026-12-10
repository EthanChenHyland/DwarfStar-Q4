"""Editor entries generated from the catalog.

Zed's ACP ``thinking`` option cannot change the model's reasoning effort, because each provider file pins one effort.
The editor therefore gets one explicit external-agent entry per profile, all launching through ``bin/dsq4-acp``.

Isolation from production DwarfStar, which shares Zed's one settings file:

* Every Q4 entry is named ``"Q4 · <profile label>"`` (identity.ZED_PREFIX). Production DwarfStar's generator replaces
  only entries whose names start with ``"DwarfStar "``, so it never matches a Q4 entry.
* This generator replaces only ``"Q4 · "`` entries and refuses to run if its prefix could ever match a production name,
  so it never removes a ``"DwarfStar "`` entry (or anything else).
* The real Zed settings are written only by an explicit ``dsq4 zed --apply`` (enabled in M3.5, after the entry was
  verified on a copy), never by setup or tests. Each write keeps a dated backup in Q4's backups folder and is read back:
  every entry that is not Q4's must be unchanged, or the previous file is restored.

    dsq4 zed                               print the generated entries
    dsq4 zed --check [--settings PATH]     report whether the settings match (read-only)
    dsq4 zed --apply [--settings PATH]     replace the Q4 entries in PATH (default: the real Zed settings)
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

from dsq4 import catalog
from dsq4.identity import ZED_PREFIX, Production
from dsq4.paths import BACKUPS, CODE

SETTINGS = Path.home() / ".config/zed/settings.json"
PREFIX = ZED_PREFIX
# Enabled in M3.5 (approved): only the explicit `dsq4 zed --apply` writes the real settings.
REAL_SETTINGS_WRITES_ENABLED = True

assert not PREFIX.startswith(Production.ZED_PREFIX) and not Production.ZED_PREFIX.startswith(PREFIX), "Zed prefixes overlap"


class RealZedSettingsDisabled(PermissionError):
    pass


def entry_name(profile: dict) -> str:
    return PREFIX + profile["label"]


def ours(name: str) -> bool:
    return name.startswith(PREFIX) and not name.startswith(Production.ZED_PREFIX)


def entries() -> dict[str, dict]:
    launcher = str(CODE / "bin/dsq4-acp")
    result = {}
    for profile in catalog.profiles():
        result[entry_name(profile)] = {
            "type": "custom",
            "command": launcher,
            "args": ["--profile", profile["id"]],
            "env": {},
            "default_config_options": {"thinking": profile["reasoning_effort"]},
        }
    return result


def current(settings: Path = SETTINGS) -> dict:
    return json.loads(settings.read_text()).get("agent_servers", {})


def check(settings: Path = SETTINGS) -> dict:
    mine = {name: value for name, value in current(settings).items() if ours(name)}
    expected = entries()
    result = {
        "ok": mine == expected,
        "missing": sorted(set(expected) - set(mine)),
        "obsolete": sorted(set(mine) - set(expected)),
        "different": sorted(name for name in set(mine) & set(expected) if mine[name] != expected[name]),
    }
    if not result["ok"]:
        bound = _bound_checkout(mine, expected)
        if bound:
            result["bound_to"] = str(bound)
    return result


def _bound_checkout(mine: dict, expected: dict) -> Path | None:
    """The other DwarfStar Q4 checkout these entries run, when they are exactly this catalog's entries apart from the
    launcher's location (one checkout's entries, read from another checkout of the same Mac); else None."""
    if set(mine) != set(expected):
        return None
    commands = {value.get("command") for value in mine.values()}
    if len(commands) != 1 or any({**value, "command": None} != {**expected[name], "command": None} for name, value in mine.items()):
        return None
    launcher = Path(commands.pop() or "")
    checkout = launcher.parent.parent
    if launcher.name != "dsq4-acp" or not launcher.is_file() or not (checkout / "src/dsq4/identity.py").is_file():
        return None
    return checkout


def _is_real(settings: Path) -> bool:
    try:
        real = {SETTINGS.expanduser().resolve(), (Production.roots()["code"].parent.parent / ".config/zed/settings.json").resolve()}
        return settings.expanduser().resolve() in real
    except OSError:
        return True


def apply(settings: Path = SETTINGS, backups: Path | None = None) -> dict:
    """Replace the Q4 entries in ``settings``; every other entry, production DwarfStar's included, is kept as it is.
    Keeps a dated backup. Refuses the real Zed settings while REAL_SETTINGS_WRITES_ENABLED is False."""
    if _is_real(settings) and not REAL_SETTINGS_WRITES_ENABLED:
        raise RealZedSettingsDisabled("Writing the real Zed settings is disabled; pass --settings with a copy")
    document = json.loads(settings.read_text())
    before = dict(document.get("agent_servers", {}))
    kept = {name: value for name, value in before.items() if not ours(name)}
    generated = entries()
    assert not any(name.startswith(Production.ZED_PREFIX) for name in generated)
    document["agent_servers"] = {**kept, **generated}
    backup_dir = backups or (BACKUPS / "zed")
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / ("settings-" + time.strftime("%Y%m%dT%H%M%S") + ".json")
    shutil.copy2(settings, backup)
    temporary = settings.with_name(settings.name + ".dsq4-tmp")
    temporary.write_text(json.dumps(document, indent=2) + "\n")
    temporary.replace(settings)
    after = json.loads(settings.read_text()).get("agent_servers", {})
    if {k: v for k, v in after.items() if not ours(k)} != kept or {k: v for k, v in after.items() if ours(k)} != generated:
        shutil.copy2(backup, settings)
        raise RuntimeError("Zed settings did not read back as written; the previous file was restored from " + str(backup))
    return {
        "ok": True,
        "backup": str(backup),
        "removed": sorted(name for name in before if ours(name) and name not in generated),
        "written": sorted(generated),
        "untouched": sorted(kept),
    }


def _settings_argument(argv: list[str]) -> Path | None:
    if "--settings" in argv:
        index = argv.index("--settings")
        if index + 1 < len(argv):
            return Path(argv[index + 1]).expanduser()
    return None


def main(argv: list[str]) -> int:
    settings = _settings_argument(argv)
    if "--apply" in argv:
        target = settings or SETTINGS
        if not target.exists():
            print(json.dumps({"ok": False, "error": f"{target} does not exist; open Zed once first"}))
            return 1
        try:
            print(json.dumps(apply(target), indent=2))
        except RealZedSettingsDisabled as error:
            print(json.dumps({"ok": False, "error": str(error)}))
            return 1
        return 0
    if "--check" in argv:
        target = settings or SETTINGS
        if not target.exists():
            print(json.dumps({"ok": False, "error": f"{target} does not exist"}))
            return 1
        result = check(target)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    print(json.dumps({"agent_servers": entries()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
