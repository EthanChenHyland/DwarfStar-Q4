"""M14 release readiness: restore stays inside its root and is all-or-nothing, the agent runtime is reproducible from
the committed lockfile without the global install, the release manifest is deterministic and matches the checkout,
and release-check's new invariants classify what they should. Model-free; no network."""
import hashlib
import json
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from dsq4 import agent_runtime, backup, chats, paths, release_manifest

CODE = Path(__file__).resolve().parents[1]


def _archive(path: Path, files: dict[str, bytes], **manifest) -> Path:
    entries = [{"path": name, "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()} for name, blob in files.items()]
    head = {"format": 1, "kind": "DwarfStar Q4 backup", "product": "dwarfstar-q4", "created_utc": "2026-12-10T00:00:00Z",
            "dsq4_version": "0.1.0", "schemas": {}, "files": entries, **manifest}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(head))
        for name, blob in files.items():
            archive.writestr(name, blob)
    return path


class RestoreRootTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data, self.code = self.root / "data", self.root / "code"
        (self.code / "src").mkdir(parents=True)
        for patcher in (mock.patch.object(backup, "CODE", self.code), mock.patch.object(chats, "ROOT", self.data / "chats")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_an_archive_cannot_write_into_the_checkout_or_outside_the_data_root(self):
        for name in ("code/src/dsq4/service.py", "code/bin/dsq4", "config/permission-runtime.json", "state/other.json",
                     "chats/c1/notes.txt", "catalog/sub/x.json", "Library/LaunchAgents/x.plist"):
            with self.subTest(name=name):
                archive = _archive(self.root / "crafted.zip", {name: b"x"})
                with self.assertRaisesRegex(ValueError, "unexpected path"):
                    backup.read(archive)
                self.assertFalse((self.code / "src" / "dsq4" / "service.py").exists())

    def test_traversal_and_absolute_names_are_refused(self):
        for name in ("chats/c1/workspace/../../../../escape.txt", "/etc/escape", "chats\\c1\\chat.json"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    backup.read(_archive(self.root / "crafted.zip", {name: b"x"}))
        self.assertFalse((self.root / "escape.txt").exists())

    def test_everything_a_real_backup_holds_is_allowed(self):
        for name in ("chats/c1/chat.json", "chats/c1/images/ab.png", "chats/c1/workspace/report.md", "chats/c1/workspace/.omp-dsq4-qwen4-low-agent/sessions/-ws/a.jsonl",
                     "chats/.deleted/c2/chat.json", "chats/.deleted/c2/workspace/a.txt", "chats/folders.json",
                     "config/approval.json", "state/workstation.json", "code/config/local.json", "catalog/profiles.json"):
            self.assertTrue(backup._allowed(name), name)

    def test_a_failure_while_moving_files_into_place_undoes_the_ones_already_moved(self):
        (self.data / "config").mkdir(parents=True)
        (self.data / "state").mkdir()
        approval, state = self.data / "config/approval.json", self.data / "state/workstation.json"
        approval.write_text('{"schema": 1, "approval_mode": "ask"}')
        state.write_text('{"schema": 1, "selected_profile": "qwen4-low"}')
        staging = self.data / ".restore-test"
        staging.mkdir()
        staged = []
        for name, text in (("config/approval.json", '{"schema": 1, "approval_mode": "workspace_auto"}'),
                           ("chats/c9/chat.json", "{}"), ("state/workstation.json", '{"schema": 1, "selected_profile": "qwen4-high"}')):
            (staging / name).parent.mkdir(parents=True, exist_ok=True)
            (staging / name).write_text(text)
            staged.append((staging / name, self.data / name))
        real, calls = os.replace, []

        def failing(source, target):
            calls.append(target)
            if Path(target) == state:
                raise OSError("disk full")
            return real(source, target)

        with mock.patch.object(backup.os, "replace", side_effect=failing):
            with self.assertRaisesRegex(OSError, "disk full"):
                backup._commit(staged, staging)
        self.assertEqual(json.loads(approval.read_text())["approval_mode"], "ask")  # put back
        self.assertFalse((self.data / "chats/c9/chat.json").exists())  # added file removed
        self.assertEqual(json.loads(state.read_text())["selected_profile"], "qwen4-low")  # never replaced


class ImageBackupTests(unittest.TestCase):
    def test_attached_images_are_backed_up_and_restored_byte_identical(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with mock.patch.object(chats, "ROOT", root / "data/chats"), mock.patch.object(backup, "CODE", root / "code"):
                record = chats.new_record("qwen4-low")
                png = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
                stored = chats.store_images(record["id"], [{"mimeType": "image/png", "data": __import__("base64").b64encode(png).decode()}])
                chats.add_message(record, "user", "what is this?", images=stored)
                chats._write(record)
                archive = Path(backup.create(out=root / "out", data=root / "data")["backup"])
                self.assertIn(f"chats/{record['id']}/images/{stored[0]['file']}", zipfile.ZipFile(archive).namelist())
                with mock.patch.object(chats, "ROOT", root / "fresh/chats"):
                    backup.restore(archive, data=root / "fresh", check_service=False)
                self.assertEqual((root / "fresh/chats" / record["id"] / "images" / stored[0]["file"]).read_bytes(), png)


class AgentRuntimeAcquireTests(unittest.TestCase):
    """A fake Bun that 'installs' a fixture tree, recording its environment, stands in for the network."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.target, self.cache = self.root / "assets/Tools/omp", self.root / "cache"
        self.bun = self.root / "bin/bun"
        self.bun.parent.mkdir()
        self.bun.write_text(f"""#!/bin/sh
env > "{self.root}/bun-env.txt"
pwd > "{self.root}/bun-cwd.txt"
mkdir -p node_modules/@oh-my-pi/pi-coding-agent/dist
printf 'module' > node_modules/@oh-my-pi/pi-coding-agent/index.js
printf '{{"version": "18.4.5"}}' > node_modules/@oh-my-pi/pi-coding-agent/package.json
printf 'cli' > node_modules/@oh-my-pi/pi-coding-agent/dist/cli.js
""")
        self.bun.chmod(self.bun.stat().st_mode | stat.S_IEXEC)
        for patcher in (mock.patch.object(paths, "CACHE", self.cache),
                        mock.patch.object(agent_runtime.paths, "require_isolated", side_effect=lambda p, _w: Path(p))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def expected_pin(self, extra: dict | None = None) -> dict:
        tree = {"package.json": hashlib.sha256((agent_runtime.LOCK / "package.json").read_bytes()).hexdigest(),
                "bun.lock": hashlib.sha256((agent_runtime.LOCK / "bun.lock").read_bytes()).hexdigest(),
                "node_modules/@oh-my-pi/pi-coding-agent/index.js": hashlib.sha256(b"module").hexdigest(),
                "node_modules/@oh-my-pi/pi-coding-agent/package.json": hashlib.sha256(b'{"version": "18.4.5"}').hexdigest(),
                **(extra or {})}
        digest, count = agent_runtime.tree_without_cli(tree)
        return agent_runtime.pin() | {"tree_sha256_without_cli": digest, "files_without_cli": count}

    def test_without_yes_nothing_is_installed(self):
        result = agent_runtime.acquire(yes=False, target=self.target, bun=self.bun)
        self.assertIn("plan", result["result"])
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root / "bun-env.txt").exists())

    def test_a_matching_install_is_imported_and_patched_using_only_q4_caches(self):
        with mock.patch.object(agent_runtime, "pin", return_value=self.expected_pin()), \
                mock.patch("dsq4.agent_patch.apply", return_value={"ok": True, "after": "patched"}) as apply:
            result = agent_runtime.acquire(yes=True, target=self.target, bun=self.bun)
        self.assertEqual(result["result"], "acquired")
        self.assertEqual(result["imported"]["pin"], "matches")
        apply.assert_called_once()
        self.assertTrue((self.target / "node_modules/@oh-my-pi/pi-coding-agent/dist/cli.js").is_file())
        env = dict(line.split("=", 1) for line in (self.root / "bun-env.txt").read_text().splitlines() if "=" in line)
        self.assertTrue(env["BUN_INSTALL_CACHE_DIR"].startswith(str(self.cache)))
        self.assertTrue(env["HOME"].startswith(str(self.cache)))
        self.assertNotIn(str(Path.home() / ".bun/install"), (self.root / "bun-env.txt").read_text())
        self.assertFalse((self.cache / "agent-runtime-acquire").exists())  # work folder removed after success

    def test_a_tree_that_differs_from_the_pin_is_never_imported(self):
        with mock.patch.object(agent_runtime, "pin", return_value=self.expected_pin({"extra.js": "0" * 64})):
            with self.assertRaisesRegex(RuntimeError, "differs"):
                agent_runtime.acquire(yes=True, target=self.target, bun=self.bun)
        self.assertFalse(self.target.exists())
        self.assertTrue((self.cache / "agent-runtime-acquire").exists())  # left for inspection

    def test_an_existing_copy_is_never_replaced(self):
        self.target.mkdir(parents=True)
        (self.target / "keep").write_text("valid")
        result = agent_runtime.acquire(yes=True, target=self.target, bun=self.bun)
        self.assertEqual(result["result"], "already present")
        self.assertEqual((self.target / "keep").read_text(), "valid")

    def test_importing_from_another_q4_copy_does_not_record_its_provenance_file(self):
        source = self.root / "source"
        (source / "node_modules/@oh-my-pi/pi-coding-agent/dist").mkdir(parents=True)
        (source / "node_modules/@oh-my-pi/pi-coding-agent/package.json").write_text('{"version": "18.4.5"}')
        (source / "node_modules/@oh-my-pi/pi-coding-agent/dist/cli.js").write_text("cli")
        (source / agent_runtime.PROVENANCE).write_text('{"old": true}')
        with mock.patch.object(agent_runtime, "pin_state", return_value="matches"):  # M15: import requires the pinned tree
            agent_runtime.import_from(source, self.target)
        record = json.loads((self.target / agent_runtime.PROVENANCE).read_text())
        self.assertNotIn(agent_runtime.PROVENANCE, record["manifest"])
        self.assertNotIn("old", record)

    def test_the_committed_lockfile_matches_its_pin(self):
        pin = agent_runtime.pin()
        self.assertEqual(hashlib.sha256((agent_runtime.LOCK / "bun.lock").read_bytes()).hexdigest(), pin["lockfile_sha256"])
        self.assertEqual(json.loads((agent_runtime.LOCK / "package.json").read_text())["dependencies"],
                         {"@oh-my-pi/pi-coding-agent": "^18.4.5"})


class ReleaseManifestTests(unittest.TestCase):
    def test_deterministic_and_free_of_personal_paths(self):
        first, second = release_manifest.serialize(release_manifest.build()), release_manifest.serialize(release_manifest.build())
        self.assertEqual(first, second)
        text = first.decode()
        self.assertNotIn(str(Path.home()), text)
        self.assertNotIn("/Users/", text)

    def test_the_committed_manifest_is_this_checkouts_pins(self):
        committed = json.loads((CODE / "release" / "manifest.json").read_text())
        self.assertEqual(committed, release_manifest.build(), "run `bin/dsq4 release-manifest --write` after changing a pin")

    def test_it_names_the_release_and_its_provenance(self):
        value = release_manifest.build()
        self.assertEqual(value["tag"], f"v{value['version']}")
        self.assertEqual(value["provenance"]["ancestor_commit"], "7645db7d36692ff119c4e077fab3e3f8944735ba")
        self.assertEqual(value["profiles"]["default"], "qwen4-low")
        self.assertEqual(set(value["profiles"]["available"]), {f"{m}-{e}" for m in ("qwen4", "qwen4-abliterated", "qwen4-swift") for e in ("off", "low", "high", "xhigh")})
        self.assertEqual(value["identity"]["ports"], {"models": {"qwen4": 8130, "qwen4-abliterated": 8131, "qwen4-swift": 8132}, "service": 8138, "telemetry": 8139})
        for role in ("target", "draft"):
            self.assertTrue(all("sha256" in f or "git_blob_sha1" in f for f in value["models"]["qwen4"]["assets"][role]["files"]))

    def test_verify_names_a_wrong_app_identity(self):
        with mock.patch.object(release_manifest, "_app_identity", return_value={"bundle_id": "local.dwarfstar.workstation",
                                                                                "executable": "DwarfStar", "name": "DwarfStar", "version": "1.1.1"}), \
                mock.patch("dsq4.acquire.verify_model", return_value={"ok": True, "roles": {}}), \
                mock.patch("dsq4.agent_runtime.verify", return_value={"ok": True}), \
                mock.patch.object(release_manifest, "_sha", side_effect=lambda b: hashlib.sha256(b).hexdigest()):
            committed = release_manifest.build()
            with mock.patch.object(release_manifest, "build", return_value=committed):
                result = release_manifest.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(any("bundle_id" in p for p in result["problems"]))


class OfflineAcquisitionTests(unittest.TestCase):
    def test_no_network_keeps_the_partial_and_promotes_nothing(self):
        import urllib.error

        from dsq4 import acquire

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "model-00001.safetensors"
            target.with_name(target.name + ".partial").write_bytes(b"x" * 1000)  # an earlier interrupted run
            spec = {"name": target.name, "bytes": 5000, "sha256": "0" * 64}
            with mock.patch.object(acquire, "_open", side_effect=urllib.error.URLError("nodename nor servname provided")), \
                    mock.patch.object(acquire.time, "sleep"):
                with self.assertRaisesRegex(acquire.AcquisitionError, "kept for a resume"):
                    acquire.download("https://huggingface.co/x/resolve/0/f", target, spec, attempts=2)
            self.assertFalse(target.exists())
            self.assertEqual(target.with_name(target.name + ".partial").stat().st_size, 1000)  # nothing lost


class ReleaseCheckTests(unittest.TestCase):
    def test_listener_parsing(self):
        from dsq4 import release_check

        table = "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\nPython 1 me 3u IPv4 0x1 0t0 TCP 127.0.0.1:8138 (LISTEN)\n"
        with mock.patch.object(release_check.subprocess, "run", return_value=mock.Mock(stdout=table)):
            self.assertIn(("Python", "127.0.0.1:8138"), release_check._listeners())


if __name__ == "__main__":
    unittest.main()
