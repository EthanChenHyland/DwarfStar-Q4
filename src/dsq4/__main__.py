"""DwarfStar Q4 command-line entry point.

    dsq4 models                       list models and profiles
    dsq4 generate [--model ID]        write per-model runtime configuration from the catalog
    dsq4 assets [--model ID] [--hash] verify model files against the catalog
    dsq4 runtime --model ID ACTION    start | stop | restart | status | health | logs | requirement
    dsq4 runtime acquire [--yes]      the pinned packaged Splash runtime into <assets>/Runtimes (explicit; never in setup)
    dsq4 model acquire [--model ID] [--yes]   the pinned models and their draft into <assets>/Models (explicit; never in setup)
    dsq4 model verify [--model ID] [--full]   installed model files against the catalog
    dsq4 acp --profile ID [--cwd DIR] run the ACP agent for a profile (what an editor launches)
    dsq4 zed [--check|--apply] [--settings PATH]  print, check or apply the editor entries (M0: never the real Zed settings)
    dsq4 serve                        Workstation service: API, telemetry hub and user interface
    dsq4 switch PROFILE               check the profile's model, then stop any other and start it
    dsq4 seal [--verify]              write or check the installation seal
    dsq4 setup [--dry-run] [--rebuild-app]   bring this Mac's installation to the checkout's state; idempotent
    dsq4 release-check [--json] [--full]   is this checkout fit to tag and release (no model is loaded)
    dsq4 release-manifest [--write|--verify [--full]]   the release's pins; check the installation against them
    dsq4 backup [--out DIR]           chats, settings and provenance to DwarfStarQ4-Backup-<UTC>.zip
    dsq4 restore BACKUP [--apply]     validate and restore a backup (dry run without --apply)
    dsq4 migrate [--apply]            bring persistent data to the current schema (dry run without --apply)
    dsq4 agent-runtime [acquire|import|verify]   Q4's own pinned Oh My Pi copy in <assets>/Tools/omp
    dsq4 agent-patch [--apply|--revert]  scoped approval edits to Q4's own agent copy (from acp/omp-patch.json)
    dsq4 doctor                       installation and health checks with remedies
    dsq4 storage [--json]            disk use by category, unreferenced large files (--empty-chat-trash [--apply])
    dsq4 cache status | clean        recreatable cache; clean is a dry run unless --apply (--browsers to include them)
"""
from __future__ import annotations

import json
import os
import sys


def _bind_model(model_id: str) -> None:
    os.environ["DSQ4_MODEL"] = model_id


def _option(argv: list[str], *names: str) -> str | None:
    for index, word in enumerate(argv):
        for name in names:
            if word == name and index + 1 < len(argv):
                return argv[index + 1]
            if word.startswith(name + "="):
                return word.split("=", 1)[1]
    return None


def _strip(argv: list[str], *names: str) -> list[str]:
    result, skip = [], False
    for word in argv:
        if skip:
            skip = False
        elif word in names:
            skip = True
        elif not any(word.startswith(name + "=") for name in names):
            result.append(word)
    return result


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    command, rest = argv[0], argv[1:]
    from dsq4 import catalog

    if command == "models":
        print(json.dumps(catalog.summary(), indent=2))
        return 0

    if command in ("generate", "assets"):
        from dsq4 import instance

        selected = _option(rest, "--model")
        results = []
        if command == "generate":
            # A fresh install has none of the per-user roots yet; create them so doctor does not block on a mkdir.
            from dsq4 import paths

            for root in (paths.DATA, paths.CACHE, paths.LOGS):
                root.mkdir(parents=True, exist_ok=True)
        for model_id in [selected] if selected else list(catalog.models()):
            if command == "generate":
                results.append(instance.generate(model_id))
            else:
                results.append(instance.verify_assets(model_id, full_hash="--hash" in rest))
        print(json.dumps(results, indent=2))
        return 0 if all(r.get("verified", True) for r in results) else 1

    if command == "runtime" and argv[1:2] == ["acquire"]:
        from dsq4 import acquire

        return acquire.runtime_main(argv[2:])
    if command == "model" and argv[1:2] in (["acquire"], ["verify"]):
        from dsq4 import acquire

        return acquire.model_main(argv[1:])
    if command == "runtime":
        model_id = _option(rest, "--model")
        if not model_id:
            profile_id = _option(rest, "--profile", "--kind")
            model_id = catalog.profile(profile_id)["model"] if profile_id else None
        if not model_id:
            print(json.dumps({"ok": False, "error": "dsq4 runtime needs --model"}))
            return 2
        catalog.model(model_id)
        _bind_model(model_id)
        from dsq4 import runtime_control

        runtime_control.cli(_strip(rest, "--model"))
        return 0

    if command == "acp":
        profile_id = _option(rest, "--profile", "--kind")
        if not profile_id:
            print("dsq4 acp needs --profile", file=sys.stderr)
            return 2
        _bind_model(catalog.profile(profile_id)["model"])
        from dsq4 import agent

        agent.main(rest)
        return 0

    if command == "zed":
        from dsq4 import zed

        return zed.main(rest)

    if command in ("serve", "switch", "stop-all", "state"):
        from dsq4 import service

        return service.main([command, *rest])

    if command == "setup":
        from dsq4 import setup

        return setup.main(rest)

    if command == "release-check":
        from dsq4 import release_check

        return release_check.main(rest)

    if command == "seal":
        from dsq4 import seal

        return seal.main(rest)

    if command == "doctor":
        from dsq4 import diagnostics

        return diagnostics.main(rest)

    if command in ("backup", "restore"):
        from dsq4 import backup

        return backup.main([command, *rest] if command == "restore" else rest)
    if command == "migrate":
        from dsq4 import migrations

        return migrations.main(rest)
    if command == "agent-patch":
        from dsq4 import agent_patch

        return agent_patch.main(rest)
    if command == "agent-runtime":
        from dsq4 import agent_runtime

        return agent_runtime.main(rest)
    if command == "release-manifest":
        from dsq4 import release_manifest

        return release_manifest.main(rest)
    if command in ("storage", "cache"):
        from dsq4 import storage

        return storage.main(rest if command == "storage" else ["cache", *rest])

    print(f"Unknown command {command!r}\n\n{__doc__.strip()}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
