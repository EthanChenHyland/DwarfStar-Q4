"""The Workstation's Models page renders from the service's real catalog document (tests/js/models_smoke.mjs).

It drew a fixed list of production DwarfStar's GGUF-era assets (main, ple, draft, vision) and threw on Q4's MLX
catalog, which has a target directory and a draft, so the page stayed empty."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dsq4 import catalog, service

ROOT = Path(__file__).resolve().parents[1]


class ModelsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node is not installed")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "catalog.json"
            path.write_text(json.dumps(service.Service.catalog_document(None)))
            result = subprocess.run([node, str(ROOT / "tests/js/models_smoke.mjs"), str(path)], capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.out = json.loads(result.stdout)

    def test_every_section_renders_without_a_broken_value(self):
        self.assertEqual(self.out["sections"], ["Qwen4-35B-A3B", "Identity", "Quantization", "Memory", "Storage", "Measured quality"])
        self.assertEqual(self.out["bad"], [])

    def test_storage_lists_the_catalogs_own_assets(self):
        storage = self.out["storage"]
        for role, asset in catalog.model("qwen4")["assets"].items():
            self.assertIn(Path(asset["path"]).name, storage, role)
        self.assertIn("Draft model", storage)
        self.assertIn("vision tower", storage)


if __name__ == "__main__":
    unittest.main()
