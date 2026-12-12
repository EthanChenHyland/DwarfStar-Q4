"""M6: the catalog's recorded measurements and the measurement-only launcher. Shapes and invariants only: benchmark
numbers are evidence (docs/M6-PERFORMANCE.md), never test assertions.
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("DSQ4_MODEL", "qwen4")

from dsq4 import catalog  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class RecordedMeasurements(unittest.TestCase):
    def setUp(self):
        self.model = catalog.model("qwen4")
        self.measured = self.model["measured"]

    def test_the_fields_the_workstation_reads(self):
        for key in ("start_s", "ttft_s", "prefill_tok_s", "prefill_32k_tok_s", "decode_range_tok_s", "peak_device_gib",
                    "tested_context_tokens", "evidence", "quality"):
            self.assertIn(key, self.measured)
        low, high = self.measured["decode_range_tok_s"]
        self.assertLess(low, high)
        self.assertTrue(all({"name", "result", "note"} <= set(q) for q in self.measured["quality"]))

    def test_ladder_is_ordered_and_within_the_native_window(self):
        sizes = [int(k) for k in self.measured["prefill_ladder_tok_s"]]
        self.assertEqual(sizes, sorted(sizes))
        self.assertEqual(set(self.measured["prefill_ladder_tok_s"]), set(self.measured["cold_ttft_ladder_s"]))
        self.assertLessEqual(max(sizes), self.model["architecture"]["native_context"])
        self.assertEqual(self.measured["tested_context_tokens"], max(sizes))

    def test_measuring_a_context_does_not_serve_it(self):
        # M6 measured to ~1M with the earlier conversion; M19 measured these weights to the served 128K. Either way the
        # product serves 128K and the default profile.
        self.assertEqual(self.model["context"], 131072)
        self.assertGreater(self.measured["tested_context_tokens"], 120000)
        self.assertLess(self.measured["tested_context_tokens"], self.model["context"])
        self.assertEqual(catalog.default_profile()["id"], "qwen4-low")
        self.assertIn("131072 served", catalog.policy()["model_defaults"]["capability_status"]["context"])

    def test_workstation_labels_device_memory_honestly(self):
        source = (ROOT / "app/workstation/web/app.js").read_text()
        self.assertIn("measured.peak_device_gib", source)
        self.assertIn("GiB in Splash", source)


class MeasurementLauncher(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts/validate/perf"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts/validate/perf"))
        import measure_serve
        self.launcher = measure_serve

    def test_only_the_context_argument_changes(self):
        config = {"argv": ["python3", "launcher.py", "serve", "--max-context", "131072", "--port", "8130"], "context": 131072, "port": 8130}
        changed = self.launcher.with_context(config, 524288)
        self.assertEqual(changed["argv"], ["python3", "launcher.py", "serve", "--max-context", "524288", "--port", "8130"])
        self.assertEqual(changed["context"], 524288)
        self.assertEqual(config["argv"][4], "131072")  # the original is not modified
        self.assertEqual({k: v for k, v in changed.items() if k not in ("argv", "context")}, {"port": 8130})

    def test_refuses_contexts_outside_the_measured_range_before_anything_starts(self):
        for tokens in (65536, 1048577):
            with self.subTest(tokens=tokens), self.assertRaises(SystemExit):
                self.launcher.start(tokens)

    def test_limit_is_the_models_native_window(self):
        self.assertEqual(self.launcher.LIMIT, catalog.model("qwen4")["architecture"]["native_context"])


if __name__ == "__main__":
    unittest.main()
