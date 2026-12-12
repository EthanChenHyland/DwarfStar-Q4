"""DwarfStar Q4 versus production DwarfStar 1.1.1: every namespace the two share a Mac in.

Q4-side checks always run. Cross-checks that run production DwarfStar's own code (its Zed generator, session discovery,
backup reader and runtime guard) run only where the production checkout exists (~/Developer/DwarfStar), in a separate
Python process with ``-B`` (no bytecode written into production's tree) and with every production root, $HOME and the
working directory pointed at a temporary folder, so production code can only read its own sources and write temp files.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")  # runtime_control binds a model at import, as the CLI does
from dsq4 import backup, catalog, identity, paths, telemetry, zed
from dsq4.identity import Production

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_CODE = Production.roots()["code"]
HAVE_PRODUCTION = (PRODUCTION_CODE / "src" / "dwarfstar" / "paths.py").is_file()
PRODUCTION_ENV = {
    "DWARFSTAR_ASSETS": str(Production.roots()["assets"]), "DWARFSTAR_DATA": str(Production.roots()["data"]),
    "DWARFSTAR_CACHE": str(Production.roots()["cache"]), "DWARFSTAR_LOGS": str(Production.roots()["logs"]),
    "DWARFSTAR_HOME": str(PRODUCTION_CODE), "DWARFSTAR_MODEL": "scope", "DWARFSTAR_INSTANCE": str(Production.roots()["data"] / "instances/scope"),
    "DWARFSTAR_PYTHON": sys.executable, "DWARFSTAR_TELEMETRY_PORT": "8039", "DWARFSTAR_HTTP_PORT": "8038",
}


def q4_process(code: str, home: Path, extra: dict | None = None) -> subprocess.CompletedProcess:
    """Run Q4 Python in a fresh process whose environment carries production DwarfStar's variables."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1",
           **PRODUCTION_ENV, **(extra or {})}
    return subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, cwd=home, timeout=60)


def production_process(code: str, scratch: Path) -> subprocess.CompletedProcess:
    """Run production DwarfStar 1.1.1's own code read-only: -B, temp roots, temp HOME, temp working directory."""
    for name in ("assets", "data", "cache", "logs", "home"):
        (scratch / name).mkdir(parents=True, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(scratch / "home"), "PYTHONPATH": str(PRODUCTION_CODE / "src"), "PYTHONDONTWRITEBYTECODE": "1",
           "DWARFSTAR_ASSETS": str(scratch / "assets"), "DWARFSTAR_DATA": str(scratch / "data"), "DWARFSTAR_CACHE": str(scratch / "cache"),
           "DWARFSTAR_LOGS": str(scratch / "logs"), "DWARFSTAR_MODEL": "scope", "DWARFSTAR_TELEMETRY": "0"}
    return subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, cwd=scratch, timeout=60)


def under(path: Path, root: Path) -> bool:
    return Path(os.path.realpath(path)).is_relative_to(Path(os.path.realpath(root)))


class PathTests(unittest.TestCase):
    RESOLVE = ("import json, os; from dsq4 import paths; "
               "print(json.dumps({'roots': {k: str(v) for k, v in paths.roots().items()}, "
               "'writable': [str(p) for p in (paths.ASSETS, paths.DATA, paths.CACHE, paths.LOGS, paths.MODELS, paths.RUNTIMES, "
               "paths.SOURCES, paths.SPLASH_SOURCES, paths.TOOLS, paths.AGENT_RUNTIME, paths.BACKUP_ROOT, paths.MANIFESTS, "
               "paths.INSTANCES, paths.SHARED_CONFIG, paths.TELEMETRY, paths.CHATS, paths.STATE, paths.BACKUPS, paths.BUILD, "
               "paths.scratch_root(), paths.workstation_app(), paths.omp_packages(), paths.omp(), paths.instance('qwen4'))], "
               "'env': sorted(k for k in os.environ if k.startswith('DWARFSTAR_')), "
               "'child': sorted(k for k in paths.child_environment() if k.startswith('DWARFSTAR_')), "
               "'scrubbed': paths.SCRUBBED_ENVIRONMENT}))")

    def test_production_variables_cannot_redirect_q4(self):
        """Production DwarfStar's variables set to its real roots: every Q4 writable path stays under Q4's roots."""
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            result = q4_process(self.RESOLVE, home)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout)
            q4 = identity.default_roots(home)
            for path in value["writable"]:
                self.assertIsNone(identity.overlaps_production(Path(path)), path)
                self.assertTrue(any(under(Path(path), q4[k]) for k in ("assets", "data", "cache", "logs", "app")), path)
            self.assertEqual(value["env"], [])     # removed from the process environment at import
            self.assertEqual(value["child"], [])   # and never passed to a child
            self.assertEqual(sorted(value["scrubbed"]), sorted(PRODUCTION_ENV))

    def test_with_the_real_home_the_defaults_are_the_q4_roots(self):
        result = q4_process(self.RESOLVE, identity.real_home())
        self.assertEqual(result.returncode, 0, result.stderr)
        roots = json.loads(result.stdout)["roots"]
        expected = identity.default_roots(identity.real_home())
        for name in ("assets", "data", "cache", "logs"):
            self.assertEqual(Path(roots[name]), expected[name])
            self.assertTrue(Path(roots[name]).name == "DwarfStar-Q4", roots[name])

    def test_a_q4_override_into_production_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            for variable, target in (("DSQ4_DATA", Production.roots()["data"]), ("DSQ4_ASSETS", Production.roots()["assets"] / "Models"),
                                     ("DSQ4_CACHE", Production.roots()["cache"]), ("DSQ4_LOGS", Production.roots()["logs"]),
                                     ("DSQ4_DATA", identity.real_home() / "Library/Application Support")):  # an ancestor of production's
                result = q4_process("from dsq4 import paths", Path(folder), {variable: str(target)})
                self.assertNotEqual(result.returncode, 0, variable)
                self.assertIn("IsolationError", result.stderr)

    def test_configured_paths_inside_production_are_refused(self):
        for path in (Production.roots()["assets"] / "Tools/v7", Production.roots()["global_agent"] / "node_modules/@oh-my-pi",
                     Production.roots()["app"], Production.roots()["data"] / "state/admission.lock", identity.real_home() / "AI"):
            with self.assertRaises(identity.IsolationError, msg=str(path)):
                identity.require_isolated(path, "test")
        for setting, function in (("omp_packages", paths.omp_packages), ("omp", paths.omp), ("admission_lock", paths.admission_lock),
                                  ("workstation_app", paths.workstation_app), ("scratch_root", paths.scratch_root)):
            with mock.patch.object(paths, "local_config", return_value={setting: str(Production.roots()["data"] / "x")}):
                with self.assertRaises(identity.IsolationError, msg=setting):
                    function()
        with mock.patch.object(paths, "local_config", return_value={"extra_tool_paths": ["~/AI/DwarfStar/Tools/v7/bin"]}):
            with self.assertRaises(identity.IsolationError):
                paths.extra_tool_paths()

    def test_the_cli_wrapper_drops_production_variables_before_python_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            spy = Path(folder) / "python"
            spy.write_text("#!/bin/sh\nenv\n")
            spy.chmod(0o755)
            env = {"PATH": "/usr/bin:/bin", "HOME": folder, **PRODUCTION_ENV, "DSQ4_PYTHON": str(spy)}
            result = subprocess.run([str(ROOT / "bin/dsq4"), "models"], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("DWARFSTAR_", result.stdout)

    def test_this_test_process_has_no_production_variables(self):
        self.assertFalse([k for k in os.environ if k.startswith(Production.ENV_PREFIX)])


class PortTests(unittest.TestCase):
    def test_q4_ports_are_disjoint_from_production(self):
        q4 = {identity.MODEL_PORT, identity.SERVICE_PORT, identity.TELEMETRY_PORT, *(m["port"] for m in catalog.models().values())}
        self.assertEqual(q4, {8130, 8131, 8132, 8138, 8139})  # M17: the abliterated model on 8131; M18: Swift on 8132
        self.assertFalse(q4 & set(Production.PORTS))
        self.assertEqual((telemetry.DEFAULT_EVENT_PORT, telemetry.DEFAULT_HTTP_PORT), (8139, 8138))

    def test_overrides_naming_production_ports_are_ignored(self):
        with mock.patch.dict(os.environ, {"DSQ4_TELEMETRY_PORT": "8039", "DSQ4_HTTP_PORT": "8038"}):
            self.assertEqual((telemetry.event_port(), telemetry.http_port()), (8139, 8138))
        swift = (ROOT / "app/workstation/Sources/main.swift").read_text()
        self.assertIn("let productionPorts: Set<Int> = [8030, 8031, 8032, 8038, 8039]", swift)
        self.assertIn("!productionPorts.contains(value)", swift)

    def test_production_ports_appear_only_in_guards(self):
        """No Q4 executable path uses a production port; they appear only where Q4 refuses them."""
        allowed = {"src/dsq4/identity.py", "app/workstation/Sources/main.swift"}
        offenders = []
        for path in ROOT.rglob("*"):
            relative = path.relative_to(ROOT).as_posix()
            if not path.is_file() or relative.startswith((".git/", "tests/", "docs/")) or "node_modules" in relative or relative in allowed:
                continue
            if path.suffix not in (".py", ".js", ".mjs", ".ts", ".swift", ".json", ".sh", ".html", ".css", ".yml", ".toml", "") or path.stat().st_size > 2_000_000:
                continue
            try:
                text = path.read_text()
            except (UnicodeDecodeError, OSError):
                continue
            if re.search(r"(?<![\d.])80(30|31|32|38|39)(?!\d)", text):
                offenders.append(relative)
        self.assertEqual(offenders, [])

    def test_the_runtime_guard_watches_production_ports(self):
        from dsq4 import runtime_control

        self.assertTrue(set(Production.PORTS) <= set(runtime_control.FOREIGN_PORTS))
        with mock.patch.object(runtime_control, "heavyweight_processes", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, r"8030 \(production DwarfStar\)"):
                runtime_control.exclude_other_models(occupied_port=lambda port: port == 8030)

    @unittest.skipUnless(HAVE_PRODUCTION, "production DwarfStar checkout not present")
    def test_both_stacks_port_definitions_statically(self):
        production = {json.loads(p.read_text())["port"] for p in (PRODUCTION_CODE / "config/models").glob("*.json")}
        text = (PRODUCTION_CODE / "src/dwarfstar/telemetry/__init__.py").read_text()
        production |= {int(x) for x in re.findall(r"DEFAULT_(?:EVENT|HTTP)_PORT = (\d+)", text)}
        self.assertEqual(production, set(Production.PORTS))
        self.assertFalse(production & {identity.MODEL_PORT, identity.SERVICE_PORT, identity.TELEMETRY_PORT})


class ProcessGuardTests(unittest.TestCase):
    def setUp(self):
        from dsq4 import runtime_control

        self.rc = runtime_control
        prod = Production.roots()["assets"] / "Runtimes/splash-m1-1.6.1-ds3-gpu-telemetry"
        q4 = paths.RUNTIMES / "splash-m1-1.7.7-m1"
        self.production_line = f"812 {prod}/python/bin/python3 -u -P -m server.server --port 8030"
        self.q4_line = f"913 {q4}/python/bin/python3 -u -P -m server.server --port 8130"
        self.table = "\n".join(["1 /sbin/launchd", "55 /usr/bin/python3 -m http.server", self.production_line])

    def test_a_loaded_production_model_makes_q4_refuse_cleanly(self):
        found = self.rc.heavyweight_processes(self.table)
        self.assertEqual(found, [(812, "python3", "production-dwarfstar")])
        with self.assertRaisesRegex(RuntimeError, "Production DwarfStar has a model loaded \\(PID 812\\).*Q4 changed nothing"):
            self.rc.exclude_other_models(self.table, occupied_port=lambda port: False)

    def test_q4s_own_server_is_classified_as_q4(self):
        self.assertEqual(self.rc.classify_process(self.q4_line.split(" ", 1)[1]), "dsq4")
        self.assertIsNone(self.rc.classify_process("/usr/bin/python3 -m http.server"))

    @unittest.skipUnless(HAVE_PRODUCTION, "production DwarfStar checkout not present")
    def test_production_already_refuses_while_q4s_server_runs(self):
        """Production's unmodified scan (its own code, read-only) detects a Q4 Splash server and blocks its start."""
        code = ("import json\nfrom dwarfstar import runtime_control as rc\n"
                "class R:\n    stdout = %r\n" % ("1 /sbin/launchd\n" + self.q4_line + "\n") +
                "rc.run = lambda argv: R\n"
                "found = rc.heavyweight_processes()\n"
                "try:\n    rc.exclude_other_models(); refused = None\n"
                "except RuntimeError as error:\n    refused = str(error)\n"
                "print(json.dumps({'found': found, 'refused': refused}))\n")
        with tempfile.TemporaryDirectory() as folder:
            result = production_process(code, Path(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value["found"], [[913, "python3"]])
        self.assertIn("Another heavyweight runtime is running (PID 913)", value["refused"])


class ZedTests(unittest.TestCase):
    PRODUCTION_ENTRIES = {"DwarfStar Scope Vanilla LOW": {"type": "custom", "command": "/p/bin/dwarfstar-acp", "args": ["--profile", "scope-low"]},
                          "DwarfStar Cyber OFF": {"type": "custom", "command": "/p/bin/dwarfstar-acp", "args": ["--profile", "cyber-off"]}}

    def settings(self, folder: Path) -> Path:
        path = folder / "settings.json"
        path.write_text(json.dumps({"theme": "One Dark", "agent_servers": {**self.PRODUCTION_ENTRIES, **zed.entries(), "Other": {"command": "x"}}}))
        return path

    def test_prefixes_are_disjoint(self):
        self.assertEqual(zed.PREFIX, "Q4 · ")
        self.assertFalse(zed.PREFIX.startswith(Production.ZED_PREFIX) or Production.ZED_PREFIX.startswith(zed.PREFIX))
        self.assertTrue(all(not name.startswith(Production.ZED_PREFIX) for name in zed.entries()))
        self.assertFalse(any(zed.ours(name) for name in self.PRODUCTION_ENTRIES))

    def test_q4_generator_keeps_production_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(Path(folder))
            result = zed.apply(settings, backups=Path(folder) / "backups")
            document = json.loads(settings.read_text())
            for name, value in self.PRODUCTION_ENTRIES.items():
                self.assertEqual(document["agent_servers"][name], value)
            self.assertEqual(result["removed"], [])
            self.assertEqual(document["theme"], "One Dark")

    def test_apply_without_settings_targets_zed_settings_and_keeps_others(self):
        """`dsq4 zed --apply` (no --settings) writes Zed's settings file; here SETTINGS points at a temporary copy, so
        the test never touches the real file. Setup never writes it (test_setup_writes_only_q4_paths_skips_zed...)."""
        self.assertTrue(zed._is_real(identity.real_home() / ".config/zed/settings.json"))
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(Path(folder))
            before = json.loads(settings.read_text())
            with mock.patch.object(zed, "SETTINGS", settings), mock.patch.object(zed, "BACKUPS", Path(folder) / "backups"), \
                    mock.patch("builtins.print"):
                self.assertEqual(zed.main(["--apply"]), 0)
                self.assertEqual(zed.main(["--apply"]), 0)  # idempotent: still one Q4 entry
            after = json.loads(settings.read_text())
            self.assertEqual({k: v for k, v in after["agent_servers"].items() if not zed.ours(k)},
                             {k: v for k, v in before["agent_servers"].items() if not zed.ours(k)})
            self.assertEqual([k for k in after["agent_servers"] if zed.ours(k)], list(zed.entries()))
            self.assertEqual(after["theme"], "One Dark")
            self.assertTrue(zed.check(settings)["ok"])

    def test_apply_refuses_a_missing_settings_file(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(zed, "SETTINGS", Path(folder) / "absent.json"), \
                mock.patch("builtins.print"):
            self.assertEqual(zed.main(["--apply"]), 1)
            self.assertFalse((Path(folder) / "absent.json").exists())

    @unittest.skipUnless(HAVE_PRODUCTION, "production DwarfStar checkout not present")
    def test_production_generator_keeps_q4_entries(self):
        """Production DwarfStar's own `zed --apply` (read-only code, temp file and roots) leaves Q4's entries alone."""
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(Path(folder))
            code = f"import json; from pathlib import Path; from dwarfstar import zed; print(json.dumps(zed.apply(Path({str(settings)!r}))))"
            result = production_process(code, Path(folder) / "production")
            self.assertEqual(result.returncode, 0, result.stderr)
            document = json.loads(settings.read_text())
            for name, value in zed.entries().items():
                self.assertEqual(document["agent_servers"][name], value)
            self.assertEqual(json.loads(result.stdout)["removed"], [])
            # and after production's run, Q4's generator still keeps production's (fresh) entries
            produced = {k: v for k, v in document["agent_servers"].items() if k.startswith(Production.ZED_PREFIX)}
            self.assertTrue(produced)
            zed.apply(settings, backups=Path(folder) / "backups")
            self.assertEqual({k: v for k, v in json.loads(settings.read_text())["agent_servers"].items() if k.startswith(Production.ZED_PREFIX)}, produced)


class SessionTests(unittest.TestCase):
    SESSION = "0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000"

    def workspace(self, folder: Path) -> Path:
        for prefix in (".omp-dwarfstar-scope-vanilla-agent", identity.AGENT_STATE_PREFIX + "qwen4-high-agent"):
            sessions = folder / prefix / "sessions" / "-ws"
            sessions.mkdir(parents=True)
            (sessions / f"2026_{self.SESSION}.jsonl").write_text(json.dumps({"type": "session", "id": self.SESSION}) + "\n")
        return folder

    def test_session_namespaces_are_disjoint(self):
        from dsq4 import shared_sessions

        with tempfile.TemporaryDirectory() as folder:
            workspace = self.workspace(Path(folder))
            found = shared_sessions.session_files(workspace, self.SESSION)
            self.assertEqual([p.parts[-4] for p in found], [".omp-dsq4-qwen4-high-agent"])
            production = sorted(workspace.glob(f"{Production.AGENT_STATE_GLOB}/sessions/*/*_{self.SESSION}.jsonl"))
            self.assertEqual([p.parts[-4] for p in production], [".omp-dwarfstar-scope-vanilla-agent"])
        self.assertFalse(identity.AGENT_STATE_GLOB.startswith(".omp-dwarfstar-"))
        self.assertFalse(identity.WORKSPACE_STATE_PREFIX.startswith(Production.WORKSPACE_STATE_PREFIX))

    @unittest.skipUnless(HAVE_PRODUCTION, "production DwarfStar checkout not present")
    def test_production_discovery_never_finds_q4_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = self.workspace(Path(folder) / "ws")
            code = (f"import json; from pathlib import Path; from dwarfstar import shared_sessions as s; "
                    f"print(json.dumps([str(p) for p in s.session_files(Path({str(workspace)!r}), {self.SESSION!r})]))")
            result = production_process(code, Path(folder) / "production")
            self.assertEqual(result.returncode, 0, result.stderr)
            found = json.loads(result.stdout)
            self.assertEqual(len(found), 1)
            self.assertIn(".omp-dwarfstar-", found[0])
            self.assertNotIn(".omp-dsq4-", found[0])

    def test_zed_thread_discovery_lists_only_q4_threads(self):
        source = (ROOT / "src/dsq4/shared_sessions.py").read_text()
        self.assertIn('agent_id LIKE ? ", (ZED_PREFIX + "%",)', source)
        self.assertNotIn("LIKE 'DwarfStar", source)


class BackupTests(unittest.TestCase):
    def q4_backup(self, folder: Path) -> Path:
        data = folder / "q4-data"
        (data / "chats").mkdir(parents=True)
        return Path(backup.create(out=folder / "out", data=data)["backup"])

    def test_q4_backups_name_their_product(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = self.q4_backup(Path(folder))
            self.assertTrue(archive.name.startswith("DwarfStarQ4-Backup-"))
            with zipfile.ZipFile(archive) as z:
                manifest = json.loads(z.read("manifest.json"))
            self.assertEqual((manifest["kind"], manifest["product"]), ("DwarfStar Q4 backup", "dwarfstar-q4"))
            self.assertNotIn("dwarfstar_version", manifest)
            backup.read(archive)  # Q4 accepts its own

    def test_q4_refuses_a_production_backup_by_identity_not_version(self):
        with tempfile.TemporaryDirectory() as folder:
            for manifest in ({"format": 1, "kind": "DwarfStar backup", "dwarfstar_version": "1.1.1", "files": [], "schemas": {}},
                             {"format": 1, "kind": "DwarfStar backup", "dwarfstar_version": "0.0.1", "files": [], "schemas": {}},
                             {"format": 1, "kind": "DwarfStar Q4 backup", "files": [], "schemas": {}}):  # kind without product
                archive = Path(folder) / "x.zip"
                with zipfile.ZipFile(archive, "w") as z:
                    z.writestr("manifest.json", json.dumps(manifest))
                with self.assertRaises(ValueError):
                    backup.read(archive)
                archive.unlink()

    def test_backups_and_restores_never_target_production(self):
        with self.assertRaises(identity.IsolationError):
            backup.create(out=Production.roots()["assets"] / "Backups", data=Path(tempfile.gettempdir()))
        with self.assertRaises(identity.IsolationError):
            backup.restore(Path("/nonexistent.zip"), data=Production.roots()["data"], check_service=False)

    @unittest.skipUnless(HAVE_PRODUCTION, "production DwarfStar checkout not present")
    def test_cross_product_restore_is_refused_both_ways(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            q4_archive = self.q4_backup(folder)
            code = (f"import json; from pathlib import Path; from dwarfstar import backup\n"
                    f"try:\n    backup.read(Path({str(q4_archive)!r})); refused = None\n"
                    f"except ValueError as e:\n    refused = str(e)\n"
                    f"made = backup.create(out=Path({str(folder / 'prod-out')!r}))['backup']\n"
                    f"print(json.dumps({{'refused': refused, 'made': made}}))")
            result = production_process(code, folder / "production")
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout)
            self.assertIsNotNone(value["refused"], "production must refuse a Q4 backup")
            with self.assertRaisesRegex(ValueError, "production DwarfStar backup"):
                backup.read(Path(value["made"]))


class RuntimeSourceTests(unittest.TestCase):
    def test_runtime_and_source_locations_are_q4s(self):
        pin = catalog.load()["runtimes"]["runtimes"]["splash-m1-1.7.7-m1"]
        for key in ("directory", "source_directory"):
            location = paths.ASSETS / pin[key]
            self.assertIsNone(identity.overlaps_production(location))
            self.assertTrue(under(location, paths.ASSETS))
        self.assertTrue(under(paths.SPLASH_SOURCES, paths.ASSETS))
        self.assertTrue(under(paths.AGENT_RUNTIME, paths.ASSETS))

    def test_no_build_script_can_reset_a_production_checkout(self):
        self.assertFalse((ROOT / "scripts/backends").exists())
        self.assertFalse((ROOT / "backends").exists())
        for path in list((ROOT / "src").rglob("*.py")) + list((ROOT / "scripts").rglob("*")):
            if path.is_file():
                text = path.read_text(errors="ignore")
                self.assertNotIn("install-m1.sh |", text, path)
                self.assertNotIn("git checkout -q 1.6.1-m1", text, path)

    def test_the_server_command_points_only_at_q4_paths(self):
        from dsq4 import instance

        argv, env = instance.server_command("qwen4")
        for word in argv + list(env.values()):
            if word.startswith("/"):
                self.assertIsNone(identity.overlaps_production(Path(word)), word)


class ApplicationTests(unittest.TestCase):
    def test_doctor_prints_every_level(self):
        from dsq4 import diagnostics

        rows = [diagnostics._check("Isolation", n, level, "d", "r") for n, level in (("a", "ok"), ("b", "pending"), ("c", "warn"), ("d", "error"))]
        with mock.patch.object(diagnostics, "checks", return_value=rows), mock.patch.object(diagnostics, "version_info",
                                                                                            return_value={"dsq4": "0", "revision": "", "runtime": "r"}), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(diagnostics.main([]), 1)
        text = "\n".join(str(c.args[0]) for c in printed.call_args_list)
        self.assertIn("○ Isolation", text)
        self.assertIn("1 not yet validated or deferred", text)
        self.assertEqual(diagnostics.summary(rows[:3])["ready"], True)  # pending is never blocking

    def test_bundle_identity_differs(self):
        self.assertEqual(identity.BUNDLE_ID, "local.dwarfstar-q4.workstation")
        for mine, theirs in ((identity.BUNDLE_ID, Production.BUNDLE_ID), (identity.APP_BUNDLE, Production.APP_BUNDLE),
                             (identity.EXECUTABLE, Production.EXECUTABLE), (identity.WINDOW_AUTOSAVE, Production.WINDOW_AUTOSAVE)):
            self.assertNotEqual(mine, theirs)
            self.assertFalse(mine.lower() == theirs.lower())
        build = (ROOT / "app/workstation/build.py").read_text()
        self.assertIn('"CFBundleIdentifier": BUNDLE_ID', build)
        self.assertNotIn("local.dwarfstar.Workstation", build)
        swift = (ROOT / "app/workstation/Sources/main.swift").read_text()
        self.assertIn('setFrameAutosaveName("DwarfStarQ4Main")', swift)
        self.assertNotIn("DwarfStarWorkstation", swift)

    def test_installed_apps_if_present_are_distinct(self):
        import plistlib

        production = Production.roots()["app"] / "Contents/Info.plist"
        q4 = paths.workstation_app() / "Contents/Info.plist"
        if production.is_file():
            self.assertEqual(plistlib.loads(production.read_bytes())["CFBundleIdentifier"], Production.BUNDLE_ID)
        if q4.is_file():
            info = plistlib.loads(q4.read_bytes())
            self.assertEqual(info["CFBundleIdentifier"], identity.BUNDLE_ID)
            self.assertEqual(info["CFBundleExecutable"], identity.EXECUTABLE)


class GitTests(unittest.TestCase):
    def test_no_remote_points_at_production(self):
        result = subprocess.run(["git", "-C", str(ROOT), "remote", "-v"], capture_output=True, text=True)
        for word in result.stdout.split():
            self.assertFalse(identity.is_production_remote(word), word)

    def test_production_urls_are_recognised(self):
        for url in ("https://github.com/EthanChenHyland/DwarfStar.git", "git@github.com:EthanChenHyland/DwarfStar.git",
                    "https://github.com/ethanchenhyland/dwarfstar", str(PRODUCTION_CODE), "file://" + str(PRODUCTION_CODE)):
            self.assertTrue(identity.is_production_remote(url), url)
        self.assertFalse(identity.is_production_remote("https://github.com/EthanChenHyland/DwarfStar-Q4.git"))

    def test_the_tracked_push_guard_refuses_production(self):
        hook = ROOT / "scripts/git/pre-push"
        for url, code in (("https://github.com/EthanChenHyland/DwarfStar.git", 1), (str(PRODUCTION_CODE), 1),
                          ("git@github.com:EthanChenHyland/DwarfStar.git", 1), ("https://github.com/EthanChenHyland/DwarfStar-Q4.git", 0)):
            result = subprocess.run(["/bin/sh", str(hook), "origin", url], capture_output=True, text=True)
            self.assertEqual(result.returncode, code, url)


class CatalogIsolationTests(unittest.TestCase):
    def test_no_production_model_or_runtime_dependency(self):
        text = "\n".join(p.read_text() for p in (ROOT / "config").rglob("*.json"))
        for production in ("Models/Scope", "Models/Swift", "Models/Cyber", "Models/Shared", "splash-m1-1.6.1", "Qwen3.8-Flash-Next-DFlash2",
                           "mmproj-Qwen3.8", "qwen3.8-flash-next", "/Users/"):
            self.assertNotIn(production, text)

    def test_the_ui_draws_no_qwen38_facts(self):
        web = "\n".join(p.read_text() for p in (ROOT / "app/workstation/web").glob("*.js"))
        for fact in ("48 layers", "10 of 512", "512 experts", "DFlash2 DRAFT", "three models", "const EXPERTS = 512"):
            self.assertNotIn(fact, web)


class SetupTests(unittest.TestCase):
    def test_setup_writes_only_q4_paths_skips_zed_and_is_idempotent(self):
        """Setup in a throwaway home: Q4 folders only, Zed untouched, no download, the app build stubbed."""
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            zed_settings = home / ".config/zed/settings.json"
            zed_settings.parent.mkdir(parents=True)
            zed_settings.write_text(json.dumps({"agent_servers": ZedTests.PRODUCTION_ENTRIES}))
            before = zed_settings.read_bytes()
            code = ("import json\nfrom unittest import mock\nfrom dsq4 import setup, zed, diagnostics, paths\n"
                    "calls = []\n"
                    "def fake(argv):\n    calls.append(argv)\n    raise RuntimeError('app build stubbed in this test')\n"
                    "with mock.patch.object(setup, '_run', fake), mock.patch.object(zed, 'SETTINGS', paths.Path(%r)):\n"
                    "    first = setup.run()\n    second = setup.run()\n"
                    "print(json.dumps({'first': first['steps'], 'second': second['steps'], 'calls': calls, "
                    "'roots': {k: str(v) for k, v in paths.roots().items()}}))\n") % str(zed_settings)
            q4 = identity.default_roots(home)
            roots = {f"DSQ4_{k.upper()}": str(q4[k]) for k in ("assets", "data", "cache", "logs")}  # a scratch run: checkout links untouched
            result = q4_process(code, home, roots)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout)
            first = {s["step"]: s for s in value["first"]}
            second = {s["step"]: s for s in value["second"]}
            self.assertEqual(first["Configuration"]["result"], "done")
            self.assertEqual(second["Configuration"]["result"], "already done")
            self.assertEqual(first["Zed entries"]["result"], "skipped (explicit)")
            self.assertEqual(zed_settings.read_bytes(), before)
            self.assertEqual(first["Agent runtime"]["result"], "not imported")  # never copied or installed by setup
            for argv in value["calls"]:  # the only external command: building Q4's own app into the throwaway home
                self.assertIn("--install", argv)
                self.assertTrue(under(Path(argv[-1]), home / "Applications"))
                self.assertEqual(Path(argv[-1]).name, "DwarfStar Q4.app")
            created = [p for p in home.rglob("*") if p.is_dir()]
            for path in created:
                if path.is_relative_to(home / ".config") or path in (home / "AI", home / "Library", home / "Library/Application Support",
                                                                     home / "Library/Caches", home / "Library/Logs"):
                    continue
                self.assertTrue(any(under(path, q4[k]) for k in ("assets", "data", "cache", "logs")), path)


if __name__ == "__main__":
    unittest.main()
