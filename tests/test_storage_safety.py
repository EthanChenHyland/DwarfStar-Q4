"""M12.5: what storage calls referenced comes from the catalog, and nothing referenced can be offered or removed.

A temporary assets root holds a directory asset (MLX target: shards, config, processor, marker), a DFlash2 draft, a
single-file asset, a pinned runtime, Q4's tools and manifests, plus a true orphan and obsolete experiments. Large
files are sparse, so nothing here depends on the real model.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import catalog, paths, storage

TARGET = "Models/Fam/org--Model-4bit@" + "a" * 40
OLD_TARGET = "Models/Fam/org--Model-4bit@" + "b" * 40
DRAFT = "Models/Fam/org--Model-Dflash2@" + "c" * 40
SINGLE = "Models/Fam/vision-projector.gguf"
RUNTIME = "Runtimes/splash-test"


def spec(name, size):
    return {"name": name, "bytes": size, "sha256": "0" * 64}


TARGET_FILES = [spec("model-00001-of-00002.safetensors", storage.LARGE + 1), spec("model-00002-of-00002.safetensors", storage.LARGE + 2),
                spec("config.json", 10), spec("preprocessor_config.json", 10), spec("tokenizer.json", 10)]
DRAFT_FILES = [spec("model.safetensors", storage.LARGE + 3), spec("config.json", 10)]
FAKE = {
    "models": {"m": {"assets": {
        "target": {"kind": "directory", "path": TARGET, "files": TARGET_FILES},
        "draft": {"kind": "directory", "path": DRAFT, "files": DRAFT_FILES},
        "projector": {"path": SINGLE, "bytes": storage.LARGE + 4},
    }}},
    "runtimes": {"runtimes": {"splash-test": {"directory": RUNTIME}}},
}


def sparse(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        stream.truncate(size)
    return path


class StorageSafetyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        a = self.assets = self.root / "assets"
        for base, files in ((TARGET, TARGET_FILES), (DRAFT, DRAFT_FILES)):
            for f in files:
                sparse(a / base / f["name"], f["bytes"])
            (a / base / catalog.COMPLETE).write_text("{}")
            sparse(a / catalog.acquisition_lock(Path(base)), 0)
        sparse(a / SINGLE, storage.LARGE + 4)
        sparse(a / RUNTIME / "engine" / "splash", storage.LARGE + 5)
        sparse(a / catalog.acquisition_lock(Path(RUNTIME)), 0)
        sparse(a / "Tools/omp/node_modules/pi.node", storage.LARGE + 6)
        sparse(a / "Manifests/models/m-target.json", 10)
        sparse(a / "Sources/splash/README", 10)
        sparse(a / "Scratch/ws/file.py", 10)
        # what must come back unreferenced
        self.orphan = sparse(a / "Models/Fam/stray-download.safetensors", storage.LARGE + 7)
        self.obsolete_revision = sparse(a / OLD_TARGET / "model-00001-of-00002.safetensors", storage.LARGE + 8)
        self.obsolete_experiment = sparse(a / "Models/Experiments/iq3-xxs.gguf", storage.LARGE + 9)
        self.old_runtime = sparse(a / "Runtimes/splash-old/engine/splash", 10).parent.parent
        names = {"ASSETS": a, "MODELS": a / "Models", "RUNTIMES": a / "Runtimes", "SOURCES": a / "Sources",
                 "MANIFESTS": a / "Manifests", "ARCHIVE": a / "Archive", "DATA": self.root / "data",
                 "CHATS": self.root / "data" / "chats", "CACHE": self.root / "cache", "LOGS": self.root / "logs"}
        for patcher in (mock.patch.multiple(paths, **names), mock.patch.object(catalog, "load", return_value=FAKE)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_active_model_and_draft_are_referenced_and_only_true_orphans_are_offered(self):
        value = storage.report()
        offered = {Path(row["path"]).resolve() for row in value["unreferenced"]}
        self.assertEqual(offered, {self.orphan, self.obsolete_revision, self.obsolete_experiment, self.old_runtime})
        rows = {row["what"]: row for row in value["referenced"]}
        self.assertEqual(rows["m target"]["bytes"], sum(f["bytes"] for f in TARGET_FILES) + 2)  # + "{}" marker
        self.assertEqual(rows["m draft"]["bytes"], sum(f["bytes"] for f in DRAFT_FILES) + 2)
        self.assertTrue(all(row["present"] for row in rows.values()))
        self.assertEqual(value["bytes"]["production models"], sum(r["bytes"] for r in rows.values() if r["kind"] == "model"))
        self.assertEqual(value["unexpected_in_assets"], [])
        self.assertEqual(value["bytes"]["unreferenced"], sum(row["bytes"] for row in value["unreferenced"]))

    def test_every_pinned_file_lock_runtime_tool_and_manifest_is_protected(self):
        protected = storage.referenced()
        must = [self.assets / base / f["name"] for base, files in ((TARGET, TARGET_FILES), (DRAFT, DRAFT_FILES)) for f in files]
        must += [self.assets / TARGET / catalog.COMPLETE, self.assets / TARGET, self.assets / DRAFT, self.assets / SINGLE,
                 self.assets / RUNTIME / "engine/splash", self.assets / catalog.acquisition_lock(Path(RUNTIME)),
                 self.assets / "Tools/omp/node_modules/pi.node", self.assets / "Manifests/models/m-target.json",
                 self.assets / "Sources/splash/README", self.assets / "Models", self.assets]  # last two hold assets
        for path in must:
            self.assertIsNotNone(storage.protected_by(path, protected), path)
            with self.assertRaises(RuntimeError):
                storage.refuse_protected(path, protected)
        for path in (self.orphan, self.obsolete_revision, self.obsolete_experiment, self.old_runtime):
            self.assertIsNone(storage.protected_by(path, protected), path)
            storage.refuse_protected(path, protected)

    def test_a_stray_file_inside_an_asset_directory_is_reported_but_never_offered(self):
        stray = sparse(self.assets / TARGET / "model-00001-of-00002.safetensors.partial", storage.LARGE + 1)
        value = storage.report()
        self.assertEqual([Path(r["path"]).resolve() for r in value["unexpected_in_assets"]], [stray])
        self.assertNotIn(stray, {Path(row["path"]).resolve() for row in value["unreferenced"]})

    def test_cache_cleanup_refuses_a_cache_root_that_holds_model_assets(self):
        with mock.patch.object(paths, "CACHE", self.assets / "Models" / "Fam"):
            with self.assertRaises(RuntimeError):
                storage.clean_cache(apply=True)
        self.assertTrue((self.assets / TARGET / TARGET_FILES[0]["name"]).is_file())
        self.assertTrue((self.assets / DRAFT / DRAFT_FILES[0]["name"]).is_file())

    def test_the_cache_dry_run_and_apply_still_remove_ordinary_cache_entries(self):
        sparse(self.root / "cache" / "scratch" / "x.bin", 100)
        self.assertEqual(storage.clean_cache(apply=False)["reclaimed_bytes"], 100)
        self.assertEqual(storage.clean_cache(apply=True)["reclaimed_bytes"], 100)
        self.assertFalse((self.root / "cache" / "scratch").exists())


class RealCatalogShapeTests(unittest.TestCase):
    """The canonical catalog, without its files: every pinned MLX and DFlash2 file is a referenced member."""

    def test_the_real_catalog_lists_every_target_and_draft_file(self):
        rows = {row["what"]: row for row in catalog.pinned_assets()}
        for role in ("target", "draft"):
            asset = catalog.model("qwen4")["assets"][role]
            row = rows[f"qwen4 {role}"]
            self.assertEqual({m.name for m in row["members"]}, {f["name"] for f in asset["files"]} | {catalog.COMPLETE})
            self.assertEqual(row["lock"].name, f".{Path(asset['path']).name}.acquire.lock")
        target = {m.name for m in rows["qwen4 target"]["members"]}
        self.assertTrue({"config.json", "preprocessor_config.json", "tokenizer.json", "model.safetensors.index.json"} <= target)
        self.assertEqual(sum(1 for name in target if name.endswith(".safetensors")), 7)
        self.assertIn("model.safetensors", {m.name for m in rows["qwen4 draft"]["members"]})
        runtimes = [row for row in rows.values() if row["kind"] == "runtime"]
        self.assertEqual([row["path"] for row in runtimes], [Path(p["directory"]) for p in catalog.load()["runtimes"]["runtimes"].values()])
        json.dumps([str(row["path"]) for row in rows.values()])


if __name__ == "__main__":
    unittest.main()
