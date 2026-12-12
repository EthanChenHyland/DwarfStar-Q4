"""M19 (0.4.0): the default model's target is the mixed-precision conversion, with its tokenizer files from a second pin."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import acquire, catalog
from tests.test_acquire import RangeHandler, Server

EARLIER = ("mlx-community/Qwen4-35B-A3B-4bit", "8f55c0174eea7d6ee46ccaefdc1b59b219800209")
TOKENIZER_FILES = {"tokenizer.json", "tokenizer_config.json", "chat_template.jinja", "preprocessor_config.json", "video_preprocessor_config.json"}


def blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


class CatalogPin(unittest.TestCase):
    def setUp(self):
        self.target = catalog.model("qwen4")["assets"]["target"]

    def test_prompt_files_come_from_the_earlier_pin_and_everything_else_from_the_conversion(self):
        borrowed = {f["name"] for f in self.target["files"] if acquire.file_source(self.target, f) == EARLIER}
        self.assertEqual(borrowed, TOKENIZER_FILES)
        for spec in self.target["files"]:
            if spec["name"] not in borrowed:
                self.assertEqual(acquire.file_source(self.target, spec), (self.target["repository"], self.target["revision"]))

    def test_no_remote_code_is_pinned(self):
        self.assertFalse([f["name"] for f in self.target["files"] if f["name"].endswith((".py", ".pyc", ".so"))])

    def test_a_file_from_another_repository_needs_both_its_repository_and_a_full_commit(self):
        for change in ({"revision": None}, {"revision": "main"}, {"repository": None}):
            raw = copy.deepcopy(catalog.load())
            spec = next(f for f in raw["models"]["qwen4"]["assets"]["target"]["files"] if f["name"] == "tokenizer.json")
            for key, value in change.items():
                spec.pop(key) if value is None else spec.update({key: value})
            with self.assertRaises(catalog.CatalogError, msg=str(change)):
                catalog._validate(raw)


class SecondSource(unittest.TestCase):
    """Acquisition of a directory whose small files come from another pinned repository."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.weights, self.template = b"weights\n" * 1000, b"{{ messages }}\r\n"
        self.asset = {"kind": "directory", "path": "Models/F/u--mixed@" + "d" * 40, "repository": "u/mixed", "revision": "d" * 40, "license": "Apache-2.0",
                      "files": [{"name": "model.safetensors", "bytes": len(self.weights), "sha256": hashlib.sha256(self.weights).hexdigest()},
                                {"name": "chat_template.jinja", "bytes": len(self.template), "git_blob_sha1": blob(self.template),
                                 "repository": "u/plain", "revision": "e" * 40}]}
        self.asset["bytes"] = sum(f["bytes"] for f in self.asset["files"])
        RangeHandler.files = {f"/u/mixed/resolve/{'d' * 40}/model.safetensors": self.weights,
                              f"/u/plain/resolve/{'e' * 40}/chat_template.jinja": self.template}

    def acquire(self):
        RangeHandler.requests = []
        with Server() as s, mock.patch.object(acquire.paths, "ASSETS", self.root), \
                mock.patch.object(acquire.paths, "MODELS", self.root / "Models"), \
                mock.patch.object(acquire.paths, "MANIFESTS", self.root / "Manifests"), \
                mock.patch.object(acquire, "require_isolated", side_effect=lambda p, _w: Path(p)), \
                mock.patch.object(acquire, "directory_assets", return_value={"target": self.asset}), \
                mock.patch.object(acquire, "hub_url", side_effect=lambda r, v, n: f"{s.base}/{r}/resolve/{v}/{n}"), \
                mock.patch.object(acquire, "free_bytes", return_value=1 << 50), \
                mock.patch("dsq4.instance.verify_assets", return_value={"verified": True, "errors": []}):
            result = acquire.acquire_model("qwen4")
            return result["roles"]["target"], sorted(path for path, _ in RangeHandler.requests)

    def test_a_fresh_install_fetches_each_file_from_its_own_pin(self):
        result, fetched = self.acquire()
        self.assertEqual(fetched, sorted(RangeHandler.files))
        self.assertEqual(result["reused"], {})
        self.assertEqual((self.root / self.asset["path"] / "chat_template.jinja").read_bytes(), self.template)

    def test_an_upgrade_clones_the_small_files_it_already_has(self):
        earlier = self.root / "Models/F" / ("u--plain@" + "e" * 40)
        earlier.mkdir(parents=True)
        (earlier / "chat_template.jinja").write_bytes(self.template)
        (earlier / acquire.COMPLETE).write_text(json.dumps({"files": [
            {"name": "chat_template.jinja", "bytes": len(self.template), "git_blob_sha1": blob(self.template),
             "sha256": hashlib.sha256(self.template).hexdigest()}]}))
        result, fetched = self.acquire()
        self.assertEqual(result["reused"], {"chat_template.jinja": earlier.name})
        self.assertEqual([p.rsplit("/", 1)[1] for p in fetched], ["model.safetensors"])


if __name__ == "__main__":
    unittest.main()
