"""M16 (0.1.2): the DFlash2 draft is pinned at the licensed revision; an existing installation adopts byte-identical
files from the earlier pin (APFS clone, re-hashed against the new pin, never trusted by name) and downloads only what
changed; a fresh installation downloads everything from the licensed revision; the earlier directory is removed only
through the validated superseded cleanup. Local HTTP server and temporary roots only; nothing leaves the Mac."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import acquire, catalog, storage
from tests.test_acquire import PAYLOAD, RangeHandler, Server, spec

OLD, NEW = "a" * 40, "b" * 40
LICENSED = "162f0a55c9d0649a91eaf7d4514df15f6c5c95c8"
CODE = Path(__file__).resolve().parents[1]


def blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class DraftPinTests(unittest.TestCase):
    def test_the_draft_is_pinned_at_the_licensed_revision_with_unchanged_weights(self):
        draft = catalog.model("qwen4")["assets"]["draft"]
        self.assertEqual((draft["repository"], draft["revision"]), ("RadixArk/Qwen4-35B-A3B-Dflash2", LICENSED))
        self.assertTrue(draft["path"].endswith("@" + LICENSED))
        files = {f["name"]: f for f in draft["files"]}
        self.assertEqual(set(files), {".gitattributes", "LICENSE", "README.md", "config.json", "model.safetensors"})
        self.assertEqual(files["model.safetensors"]["sha256"], "50dd263ecee4e8e8ec26c1a7c3d3b9630450305483c35cad2f4b60cb7ad3dc9d")
        self.assertEqual(files["config.json"]["git_blob_sha1"], "b2daeb1fd1a7ba4cd3949be7a999338747fe97ee")
        self.assertEqual(draft["bytes"], sum(f["bytes"] for f in draft["files"]))
        self.assertTrue(draft["license"].startswith("Apache-2.0"))
        self.assertIn("never redistributed", draft["license"])

    def test_a_fresh_installation_fetches_from_the_licensed_revision(self):
        draft = catalog.model("qwen4")["assets"]["draft"]
        for f in draft["files"]:
            self.assertIn(f"/resolve/{LICENSED}/", acquire.hub_url(draft["repository"], draft["revision"], f["name"]))

    def test_the_release_manifest_records_the_licensed_revision(self):
        manifest = json.loads((CODE / "release/manifest.json").read_text())
        draft = manifest["models"]["qwen4"]["assets"]["draft"]
        self.assertEqual(draft["revision"], LICENSED)


class AdoptionTests(unittest.TestCase):
    """An earlier pin's directory donates the files whose pinned identity is unchanged; the rest is downloaded."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config, self.readme_old, self.readme_new, self.license = b'{"layers": 5}\n', b"# card\n", b"---\nlicense: apache-2.0\n---\n# card\n", b"Apache License 2.0\n"
        self.old_files = {"model.safetensors": PAYLOAD, "config.json": self.config, "README.md": self.readme_old}
        self.new_files = {"model.safetensors": PAYLOAD, "config.json": self.config, "README.md": self.readme_new, "LICENSE": self.license}
        self.old_dir = self.root / "Models/T" / ("r--m@" + OLD)
        self.old_dir.mkdir(parents=True)
        identities = []
        for name, data in self.old_files.items():
            (self.old_dir / name).write_bytes(data)
            row = {"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            if name != "model.safetensors":
                row["git_blob_sha1"] = blob(data)
            identities.append(row)
        (self.old_dir / acquire.COMPLETE).write_text(json.dumps({"revision": OLD, "files": identities}))
        listing = [spec("model.safetensors", PAYLOAD)] + [
            {"name": n, "bytes": len(d), "git_blob_sha1": blob(d)} for n, d in self.new_files.items() if n != "model.safetensors"]
        self.asset = {"kind": "directory", "path": "Models/T/r--m@" + NEW, "repository": "r/m", "revision": NEW,
                      "files": listing, "bytes": sum(s["bytes"] for s in listing), "license": "Apache-2.0"}
        RangeHandler.files = {f"/r/m/resolve/{NEW}/{n}": d for n, d in self.new_files.items()}

    def acquire(self):
        with Server() as s, mock.patch.object(acquire.paths, "ASSETS", self.root), \
                mock.patch.object(acquire.paths, "MODELS", self.root / "Models"), \
                mock.patch.object(acquire.paths, "MANIFESTS", self.root / "Manifests"), \
                mock.patch.object(acquire, "require_isolated", side_effect=lambda p, _w: Path(p)), \
                mock.patch.object(acquire, "directory_assets", return_value={"draft": self.asset}), \
                mock.patch.object(acquire, "hub_url", side_effect=lambda r, v, n: f"{s.base}/{r}/resolve/{v}/{n}"), \
                mock.patch.object(acquire, "free_bytes", return_value=1 << 50), \
                mock.patch("dsq4.instance.verify_assets", return_value={"verified": True, "errors": []}):
            plan = acquire.plan_model("qwen4")
            result = acquire.acquire_model("qwen4")
            fetched = sorted(path.rsplit("/", 1)[1] for path, _ in RangeHandler.requests)
        return plan, result, fetched

    def test_identical_files_are_cloned_and_only_changed_ones_downloaded(self):
        plan, result, fetched = self.acquire()
        self.assertEqual({f["file"] for f in plan["files"] if f.get("reuse_from")}, {"model.safetensors", "config.json"})
        self.assertEqual(fetched, ["LICENSE", "README.md"])
        role = result["roles"]["draft"]
        self.assertEqual(set(role["reused"]), {"model.safetensors", "config.json"})
        self.assertEqual(role["downloaded_bytes"], len(self.readme_new) + len(self.license))
        new_dir = self.root / self.asset["path"]
        marker = json.loads((new_dir / acquire.COMPLETE).read_text())
        self.assertEqual(marker["revision"], NEW)
        self.assertEqual(set(marker["reused_from"]), {"model.safetensors", "config.json"})
        for name, data in self.new_files.items():
            self.assertEqual((new_dir / name).read_bytes(), data)
        self.assertFalse(list(new_dir.glob("*.reuse")))

    def test_a_donor_file_whose_bytes_do_not_match_is_never_used(self):
        (self.old_dir / "model.safetensors").write_bytes(PAYLOAD[:-1] + b"\x01")  # its marker still claims the pinned hash
        plan, result, fetched = self.acquire()
        self.assertIn("model.safetensors", fetched)  # re-hashing refused the clone, so it was downloaded
        self.assertNotIn("model.safetensors", result["roles"]["draft"]["reused"])
        self.assertEqual((self.root / self.asset["path"] / "model.safetensors").read_bytes(), PAYLOAD)

    def test_without_a_donor_everything_comes_from_the_new_revision(self):
        import shutil

        shutil.rmtree(self.old_dir)
        plan, result, fetched = self.acquire()
        self.assertEqual(fetched, sorted(self.new_files))
        self.assertEqual(result["roles"]["draft"]["reused"], {})
        self.assertFalse(any(f.get("reuse_from") for f in plan["files"]))


class SupersededCleanupTests(AdoptionTests):
    def cleanup(self, apply):
        with mock.patch.object(storage.paths, "ASSETS", self.root), mock.patch.object(acquire.paths, "ASSETS", self.root), \
                mock.patch.object(acquire, "directory_assets", return_value={"draft": self.asset}), \
                mock.patch.object(storage.catalog, "models", return_value={"qwen4": {}}), \
                mock.patch.object(storage, "referenced", return_value={(self.root / self.asset["path"]).resolve(): "qwen4 draft"}):
            return storage.remove_superseded(apply=apply)

    def test_nothing_is_removed_before_the_new_pin_is_complete(self):
        result = self.cleanup(apply=True)
        self.assertEqual(result["removed"], [])
        self.assertIn("not complete", result["kept"][0]["why"])
        self.assertTrue(self.old_dir.is_dir())

    def test_a_dry_run_lists_and_apply_removes_only_the_earlier_pin(self):
        self.acquire()
        dry = self.cleanup(apply=False)
        self.assertEqual([r["revision"] for r in dry["removed"]], [OLD])
        self.assertTrue(self.old_dir.is_dir())
        done = self.cleanup(apply=True)
        self.assertEqual([r["revision"] for r in done["removed"]], [OLD])
        self.assertFalse(self.old_dir.exists())
        self.assertEqual((self.root / self.asset["path"] / "model.safetensors").read_bytes(), PAYLOAD)  # clones keep their data

    def test_a_new_pin_that_no_longer_verifies_keeps_the_earlier_one(self):
        self.acquire()
        (self.root / self.asset["path"] / "config.json").write_bytes(b"{}\n" + b" " * (len(self.config) - 3))
        result = self.cleanup(apply=True)
        self.assertEqual(result["removed"], [])
        self.assertIn("does not verify", result["kept"][0]["why"])
        self.assertTrue(self.old_dir.is_dir())


class PublicationRemoteTests(unittest.TestCase):
    """The intended public remote passes Q4's tracked pre-push guard; production DwarfStar stays refused in every form."""

    def push(self, remote: str, url: str) -> int:
        import subprocess

        return subprocess.run(["/bin/sh", str(CODE / "scripts/git/pre-push"), remote, url], capture_output=True, text=True).returncode

    def test_the_intended_remote_is_allowed_in_every_url_form(self):
        for url in ("https://github.com/EthanChenHyland/DwarfStar-Q4.git", "https://github.com/EthanChenHyland/DwarfStar-Q4",
                    "git@github.com:EthanChenHyland/DwarfStar-Q4.git", "ssh://git@github.com/EthanChenHyland/DwarfStar-Q4.git",
                    "https://github.com/ethanchenhyland/dwarfstar-q4.git"):
            self.assertEqual(self.push("origin", url), 0, url)

    def test_production_dwarfstar_stays_refused(self):
        for url in ("https://github.com/EthanChenHyland/DwarfStar.git", "https://github.com/EthanChenHyland/DwarfStar",
                    "git@github.com:EthanChenHyland/DwarfStar.git", "https://github.com/ethanchenhyland/dwarfstar/"):
            self.assertEqual(self.push("origin", url), 1, url)


if __name__ == "__main__":
    unittest.main()
