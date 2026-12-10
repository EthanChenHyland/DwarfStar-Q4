"""M15 (0.1.1): every checkout verifies its own git-ignored links whatever the shared state says; links are created,
repaired, refused or left alone exactly as specified; Zed entries bound to another Q4 checkout are recognised; and the
agent runtime is accepted only as the pinned tree and bundle (a contaminated global tree is refused). Model-free."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import agent_patch, agent_runtime, instance, setup, zed

CODE = Path(__file__).resolve().parents[1]


class CheckoutLinkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.code = self.root / "checkout"
        (self.code / "agent-tools").mkdir(parents=True)
        (self.code / "acp").mkdir()
        self.agent = self.root / "assets/Tools/omp/node_modules/@oh-my-pi"
        self.agent.mkdir(parents=True)
        self.targets = {"agent-tools/state": self.root / "data/state/agent-tools", "agent-tools/cache": self.root / "cache/agent-tools",
                        instance.VENDOR_LINK: self.agent}

    def ensure(self, code=None, apply=True):
        return {r["link"]: r for r in instance.ensure_checkout_links(code=code or self.code, targets=self.targets, apply=apply)}

    def link(self, name):
        return self.code / name

    def test_missing_links_are_created(self):
        rows = self.ensure()
        for name, target in self.targets.items():
            self.assertEqual(rows[name]["action"], "created", name)
            self.assertEqual(Path(os.readlink(self.link(name))), target)
        self.assertTrue(self.targets["agent-tools/state"].is_dir())  # agent-tools' own folders are made

    def test_a_correct_link_is_not_rewritten(self):
        self.ensure()
        before = {name: os.lstat(self.link(name)) for name in self.targets}
        rows = self.ensure()
        for name in self.targets:
            self.assertEqual(rows[name]["action"], "none")
            after = os.lstat(self.link(name))
            self.assertEqual((after.st_ino, after.st_mtime_ns), (before[name].st_ino, before[name].st_mtime_ns), name)

    def test_broken_and_wrong_links_are_repaired(self):
        elsewhere = self.root / "old-agent"
        elsewhere.mkdir()
        self.link(instance.VENDOR_LINK).parent.mkdir(parents=True)
        self.link(instance.VENDOR_LINK).symlink_to(elsewhere)  # wrong: points at another existing folder
        self.link("agent-tools/state").symlink_to(self.root / "gone")  # broken: points at nothing
        rows = self.ensure()
        self.assertEqual((rows[instance.VENDOR_LINK]["state"], rows[instance.VENDOR_LINK]["action"]), ("wrong", "repaired"))
        self.assertEqual((rows["agent-tools/state"]["state"], rows["agent-tools/state"]["action"]), ("broken", "repaired"))
        self.assertEqual(Path(os.readlink(self.link(instance.VENDOR_LINK))), self.agent)
        self.assertTrue(elsewhere.is_dir())  # only the link was replaced, never what it pointed at

    def test_a_real_file_or_folder_in_a_links_place_is_refused_and_kept(self):
        self.link(instance.VENDOR_LINK).parent.mkdir(parents=True)
        self.link(instance.VENDOR_LINK).write_text("user notes")
        (self.link("agent-tools/cache")).mkdir()
        (self.link("agent-tools/cache") / "mine.txt").write_text("keep")
        rows = self.ensure()
        self.assertEqual(rows[instance.VENDOR_LINK]["action"], "refused")
        self.assertEqual(rows["agent-tools/cache"]["action"], "refused")
        self.assertEqual(self.link(instance.VENDOR_LINK).read_text(), "user notes")
        self.assertEqual((self.link("agent-tools/cache") / "mine.txt").read_text(), "keep")

    def test_a_dry_run_changes_nothing(self):
        rows = self.ensure(apply=False)
        self.assertEqual({r["action"] for r in rows.values()}, {"would create"})
        self.assertFalse(any(self.link(name).is_symlink() for name in self.targets))

    def test_the_vendor_link_waits_for_an_installed_agent(self):
        self.targets[instance.VENDOR_LINK] = self.root / "not-installed"
        rows = self.ensure()
        self.assertEqual(rows[instance.VENDOR_LINK]["action"], "unavailable")
        self.assertIn("agent-runtime acquire", rows[instance.VENDOR_LINK]["detail"])
        self.assertFalse(self.link(instance.VENDOR_LINK).is_symlink())

    def test_q4s_own_agent_copy_needs_its_import_record_at_the_pinned_version(self):
        runtime = self.root / "assets/Tools/omp"
        with mock.patch("dsq4.paths.AGENT_RUNTIME", runtime):
            rows = self.ensure()
            self.assertEqual(rows[instance.VENDOR_LINK]["action"], "unavailable")  # no PROVENANCE.json yet
            (runtime / agent_runtime.PROVENANCE).write_text(json.dumps({"version": agent_runtime.pin()["version"]}))
            rows = self.ensure()
            self.assertEqual(rows[instance.VENDOR_LINK]["action"], "created")

    def test_each_checkout_gets_its_own_links_without_touching_another(self):
        other = self.root / "checkout-b"
        (other / "agent-tools").mkdir(parents=True)
        self.ensure()
        before = {name: os.lstat(self.link(name)) for name in self.targets}
        rows = self.ensure(code=other)
        self.assertEqual({r["action"] for r in rows.values()}, {"created"})
        for name in self.targets:
            self.assertEqual(Path(os.readlink(other / name)), self.targets[name])
            self.assertEqual(os.lstat(self.link(name)).st_ino, before[name].st_ino)

    def test_temporary_roots_leave_the_checkout_exactly_as_found(self):
        with mock.patch.object(instance, "CODE", self.code), mock.patch.object(instance, "checkout_link_targets", return_value=self.targets), \
                mock.patch.dict(os.environ, {"DSQ4_DATA": str(self.root / "tmp-data")}):
            self.assertEqual(instance.link_agent_tool_data(), [])
        self.assertFalse(any(self.link(name).is_symlink() or self.link(name).exists() for name in self.targets))


class SecondCheckoutSetupTests(unittest.TestCase):
    """The core 0.1.1 case: the shared configuration is already prepared, and setup still links this checkout."""

    def test_setup_links_a_new_checkout_although_the_shared_configuration_is_done(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            code, agent = root / "checkout-b", root / "omp/@oh-my-pi"
            (code / "agent-tools").mkdir(parents=True)
            agent.mkdir(parents=True)
            targets = {"agent-tools/state": root / "state/agent-tools", "agent-tools/cache": root / "cache/agent-tools", instance.VENDOR_LINK: agent}
            folders = [root / name for name in ("data", "cache", "logs", "assets")]
            for path in folders:
                path.mkdir()
            app = {"installed": True, "current": True, "why": "current", "version": "0.1.1", "revision": "abc"}
            with mock.patch.object(instance, "CODE", code), mock.patch.object(instance, "checkout_link_targets", return_value=targets), \
                    mock.patch.object(instance, "temporary_roots", return_value=False), \
                    mock.patch.object(instance, "check", return_value=[]), \
                    mock.patch.object(setup.paths, "DATA", folders[0]), mock.patch.object(setup.paths, "CACHE", folders[1]), \
                    mock.patch.object(setup.paths, "LOGS", folders[2]), mock.patch.object(setup.paths, "ASSETS", folders[3]), \
                    mock.patch.object(setup.paths, "MODELS", folders[3]), mock.patch.object(setup.paths, "RUNTIMES", folders[3]), \
                    mock.patch.object(setup.paths, "SPLASH_SOURCES", folders[3]), mock.patch.object(setup.paths, "TOOLS", folders[3]), \
                    mock.patch.object(setup.paths, "MANIFESTS", folders[3]), mock.patch.object(setup.paths, "BACKUP_ROOT", folders[3]), \
                    mock.patch("dsq4.agent_patch.report", return_value={"ok": True, "state": "patched", "runtime_record": "matches"}), \
                    mock.patch.object(setup.paths, "zed_cli", return_value=root / "no-zed"), \
                    mock.patch.object(setup, "app_status", return_value=app), \
                    mock.patch.object(setup.diagnostics, "checks", return_value=[]), \
                    mock.patch.object(setup.diagnostics, "version_info", return_value={"revision": "abc"}):
                first = {s["step"]: s for s in setup.run()["steps"]}
                second = {s["step"]: s for s in setup.run()["steps"]}
            self.assertEqual(first["Configuration"]["result"], "already done")  # the shared state was prepared
            self.assertEqual(first["Checkout links"]["result"], "done")
            self.assertEqual(second["Checkout links"]["result"], "already done")
            self.assertEqual(Path(os.readlink(code / instance.VENDOR_LINK)), agent)


class ZedBoundCheckoutTests(unittest.TestCase):
    def settings(self, root: Path, command: str, args_profile: str | None = None) -> Path:
        mine = zed.entries()
        servers = {name: {**value, "command": command} for name, value in mine.items()}
        if args_profile:
            first = sorted(servers)[0]
            servers[first]["args"] = ["--profile", args_profile]
        path = root / "settings.json"
        path.write_text(json.dumps({"agent_servers": {"DwarfStar Cyber LOW": {"command": "/x"}, **servers}}))
        return path

    def test_entries_of_another_q4_checkout_are_recognised(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            other = root / "checkout-a"
            (other / "bin").mkdir(parents=True)
            (other / "src/dsq4").mkdir(parents=True)
            (other / "bin/dsq4-acp").write_text("#!/bin/sh\n")
            (other / "src/dsq4/identity.py").write_text("")
            result = zed.check(self.settings(root, str(other / "bin/dsq4-acp")))
            self.assertFalse(result["ok"])
            self.assertEqual(result["bound_to"], str(other))

    def test_anything_else_is_not_treated_as_bound(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertNotIn("bound_to", zed.check(self.settings(root, "/usr/bin/true")))  # not a Q4 launcher
            other = root / "q4"
            (other / "bin").mkdir(parents=True)
            (other / "src/dsq4").mkdir(parents=True)
            (other / "bin/dsq4-acp").write_text("")
            (other / "src/dsq4/identity.py").write_text("")
            self.assertNotIn("bound_to", zed.check(self.settings(root, str(other / "bin/dsq4-acp"), args_profile="qwen4-other")))


class PinnedAgentTests(unittest.TestCase):
    def test_apply_refuses_a_bundle_that_is_not_the_pinned_one(self):
        real = agent_patch.spec()
        stock = "\n".join(p["old"] for p in real["patches"]) + "\n"
        patched = agent_patch.patched_text(stock, real | {"stock_sha256": agent_patch.digest(stock)})
        data = real | {"stock_sha256": agent_patch.digest(stock), "patched_sha256": agent_patch.digest(patched)}
        with tempfile.TemporaryDirectory() as folder:
            cli = Path(folder) / "cli.js"
            foreign = "/*another project's edit*/" + stock  # the snippets still match: only the pin can tell
            cli.write_text(foreign)
            with mock.patch.object(agent_patch, "spec", return_value=data), mock.patch.object(agent_patch, "bundle", return_value=cli), \
                    mock.patch.object(agent_patch, "require_q4_bundle", side_effect=lambda p: p), \
                    mock.patch.object(agent_patch, "version_of", return_value=data["version"]):
                with self.assertRaisesRegex(ValueError, "not the pinned"):
                    agent_patch.apply()
            self.assertEqual(cli.read_text(), foreign)  # untouched

    def test_import_refuses_a_tree_with_foreign_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "global"
            package = source / "node_modules" / agent_runtime.PACKAGE
            (package / "dist").mkdir(parents=True)
            (package / "package.json").write_text(json.dumps({"version": agent_runtime.VERSION}))
            (package / "dist/cli.js").write_text("cli")
            (package / "src.ts").write_text("clean")
            clean = agent_runtime.tree_without_cli(agent_runtime.tree_manifest(source))
            (package / "src.ts").write_text("clean + another project's edit")
            pin = agent_runtime.pin() | {"tree_sha256_without_cli": clean[0], "files_without_cli": clean[1]}
            with mock.patch.object(agent_runtime, "pin", return_value=pin), \
                    mock.patch.object(agent_runtime.paths, "require_isolated", side_effect=lambda p, _w: Path(p)):
                with self.assertRaisesRegex(ValueError, "differs"):
                    agent_runtime.import_from(source, root / "Tools/omp")
            self.assertFalse((root / "Tools/omp").exists())
            self.assertFalse((root / "Tools/omp.partial").exists())

    def test_the_committed_patch_reproduces_the_pinned_patched_bundle(self):
        spec = agent_patch.spec()
        self.assertNotEqual(spec["stock_sha256"], spec["patched_sha256"])
        self.assertEqual(agent_runtime.pin()["version"], spec["version"])
        manifest = json.loads((CODE / "release/manifest.json").read_text())["agent"]
        self.assertEqual((manifest["stock_cli_sha256"], manifest["patched_cli_sha256"]), (spec["stock_sha256"], spec["patched_sha256"]))
        self.assertEqual(len(spec["patches"]), 4)  # p0-p3: the one approval patch, never expanded silently


if __name__ == "__main__":
    unittest.main()
