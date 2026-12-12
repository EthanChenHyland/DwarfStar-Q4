"""M9 quantization-study machinery, model-free: the GSQ-RCO IQ3_XXS candidate is pinned to an exact revision and
hashes, lives only under Q4's Experiments, is never a catalog model, profile or default, serves with the qwen4
configuration changed in exactly --model and --model-dir, and refuses to start on missing, partial, foreign or
wrong-size files. No download, model or network is involved."""
import importlib.util
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4.identity import overlaps_production  # noqa: E402
from dsq4.paths import CODE  # noqa: E402

spec = importlib.util.spec_from_file_location("m9_candidate", CODE / "scripts/validate/quant/candidate.py")
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)
MANIFEST = candidate.manifest()
BASE_ARGV = ["/runtime/python/bin/python3", "-u", "/runtime/install/launcher.py", "serve", "--model", "mlx-community/Qwen4-35B-A3B-4bit",
             "--model-dir", "/assets/Models/mlx", "--draft-model", "/assets/Models/draft", "--offline", "--no-webui", "--host",
             "127.0.0.1", "--port", "8130", "--max-context", "131072", "--served-model-name", "qwen4-35b-a3b", "--verify-rows", "all"]


class PinTests(unittest.TestCase):
    def test_exact_revision_and_hashes(self):
        self.assertRegex(MANIFEST["revision"], r"^[0-9a-f]{40}$")
        self.assertEqual(MANIFEST["repository"], "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF")
        roles = {f["role"]: f for f in MANIFEST["files"]}
        self.assertEqual(set(roles), {"target", "ngram", "projector"})
        for f in MANIFEST["files"]:
            self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(f["bytes"], 0)
        self.assertIn("IQ3_XXS", roles["target"]["source"])
        self.assertTrue(roles["ngram"]["source"].startswith("ngram/") and "BF16" in roles["ngram"]["source"])
        # The n-gram table is the build's second split part, under the name Splash's split loader requires.
        self.assertEqual(roles["ngram"]["name"], roles["target"]["name"].replace("-00001-of-00002", "-00002-of-00002"))

    def test_only_the_primary_variant_is_acquired(self):
        names = " ".join(f["source"] for f in MANIFEST["files"])
        for other in ("IQ3_S-", "IQ2_S", "Q2_K_XL", "Q8_0"):
            self.assertNotIn(other, names)
        self.assertTrue(any("IQ3_S" in n for n in MANIFEST["not_acquired"]))

    def test_hub_url_never_follows_a_branch(self):
        url = candidate.acquire.hub_url(MANIFEST["repository"], MANIFEST["revision"], MANIFEST["files"][0]["source"])
        self.assertIn("/resolve/" + MANIFEST["revision"] + "/", url)
        with self.assertRaises(candidate.acquire.AcquisitionError):
            candidate.acquire.hub_url(MANIFEST["repository"], "main", MANIFEST["files"][0]["source"])


class IsolationTests(unittest.TestCase):
    def test_directory_is_under_q4_experiments_and_not_production(self):
        with tempfile.TemporaryDirectory() as root:
            where = candidate.directory(MANIFEST, Path(root))
            self.assertTrue(where.is_relative_to(Path(root).resolve() / "Experiments"))
        real = candidate.directory(MANIFEST, Path.home() / "AI/DwarfStar-Q4")
        self.assertIsNone(overlaps_production(real))
        self.assertNotIn("Models/", MANIFEST["directory"])  # never beside, or over, the MLX target

    def test_directory_outside_experiments_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(candidate.CandidateError):
                candidate.directory({**MANIFEST, "directory": "Models/Qwen4-35B-A3B/x"}, Path(root))
            with self.assertRaises(candidate.CandidateError):
                candidate.directory({**MANIFEST, "directory": "Experiments/../Models/x"}, Path(root))


class CatalogTests(unittest.TestCase):
    def test_not_a_catalog_model_profile_or_default(self):
        self.assertEqual(sorted(p.name for p in (CODE / "config/models").glob("*.json")), ["qwen4-abliterated.json", "qwen4-swift.json", "qwen4.json"])  # M17, M18
        profiles = json.loads((CODE / "config/profiles.json").read_text())
        self.assertEqual(profiles["default"], "qwen4-low")
        ids = [p["id"] for p in profiles["profiles"]]
        self.assertEqual(ids, [f"{m}-{e}" for m in ("qwen4", "qwen4-abliterated", "qwen4-swift") for e in ("off", "low", "high", "xhigh")])
        self.assertFalse(any("iq3" in i or "gsq" in i for i in ids))
        self.assertNotIn(MANIFEST["profile"], ids)
        model = json.loads((CODE / "config/models/qwen4.json").read_text())
        self.assertEqual(model["assets"]["target"]["repository"], "mlx-community/Qwen4-35B-A3B-oQ4e-mtp")  # M19

    def test_rejected_after_m9_and_same_agent_profile(self):
        self.assertEqual(MANIFEST["status"], "rejected")
        self.assertIn("KEEP MLX", MANIFEST["decision"])
        self.assertEqual(MANIFEST["agent_profile"], "qwen4-low")
        self.assertEqual(MANIFEST["base_model"], "qwen4")


class RejectedTests(unittest.TestCase):
    """M10: the rejected candidate's assets are deleted; nothing may start or download it, and nothing needs them."""

    def test_rejected_candidate_never_starts_or_downloads(self):
        with self.assertRaises(candidate.CandidateError):
            candidate.require_experimental(MANIFEST)
        with self.assertRaises(candidate.CandidateError):
            candidate.acquire_all(True)
        candidate.require_experimental({**MANIFEST, "status": "experimental"})

    def test_no_active_configuration_refers_to_the_candidate(self):
        texts = [p.read_text() for p in [*(CODE / "config/models").glob("*.json"), CODE / "config/profiles.json",
                                         CODE / "config/runtimes.json", CODE / "config/runtime-policy.json"]]
        texts += [p.read_text() for p in (CODE / "src/dsq4").rglob("*.py")]
        for text in texts:
            self.assertNotIn("gsq-rco", text.lower())
            self.assertNotIn("Experiments/", text)


class ArgvTests(unittest.TestCase):
    def test_only_model_assets_change(self):
        where = Path("/assets/Experiments/gsq-rco-iq3-xxs/target")
        derived = candidate.derive_argv(BASE_ARGV, MANIFEST, where)
        self.assertEqual(candidate.changed_values(BASE_ARGV, derived), ["--mmproj", "--model", "--model-dir"])
        self.assertEqual(derived[derived.index("--model") + 1], MANIFEST["splash_model_name"])
        self.assertEqual(derived[derived.index("--mmproj") + 1], str(where / "mmproj-Qwen4-35B-A3B-BF16.gguf"))
        self.assertEqual(derived[:4], BASE_ARGV[:4])
        for flag, value in (("--verify-rows", "all"), ("--max-context", "131072"), ("--served-model-name", "qwen4-35b-a3b"),
                            ("--draft-model", "/assets/Models/draft"), ("--port", "8130")):
            self.assertEqual(derived[derived.index(flag) + 1], value)

    def test_ambiguous_base_argv_is_refused(self):
        with self.assertRaises(candidate.CandidateError):
            candidate.derive_argv([a for a in BASE_ARGV if a != "--model-dir"], MANIFEST, Path("/x"))
        with self.assertRaises(candidate.CandidateError):
            candidate.derive_argv(BASE_ARGV + ["--model", "y"], MANIFEST, Path("/x"))
        with self.assertRaises(candidate.CandidateError):
            candidate.derive_argv(BASE_ARGV + ["--mmproj", "/elsewhere.gguf"], MANIFEST, Path("/x"))

    def test_changed_values_sees_any_other_difference(self):
        other = list(BASE_ARGV)
        other[other.index("--verify-rows") + 1] = "auto"
        self.assertEqual(candidate.changed_values(BASE_ARGV, other), ["--verify-rows"])
        self.assertEqual(candidate.changed_values(BASE_ARGV, BASE_ARGV + ["--language-only"]), ["--language-only"])


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.where = Path(self.tmp.name)
        self.manifest = {"files": [{"name": "a-00001-of-00002.gguf", "bytes": 3, "sha256": "0" * 64},
                                   {"name": "a-00002-of-00002.gguf", "bytes": 2, "sha256": "0" * 64}]}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        (self.where / name).write_bytes(data)

    def test_missing_wrong_size_partial_and_unverified_are_refused(self):
        self.assertTrue(any("missing" in p for p in candidate.check_files(self.where, self.manifest)))
        self.write("a-00001-of-00002.gguf", b"abc")
        self.write("a-00002-of-00002.gguf", b"x")
        self.assertTrue(any("bytes" in p for p in candidate.check_files(self.where, self.manifest)))
        self.write("a-00002-of-00002.gguf", b"xy")
        self.assertTrue(any(candidate.COMPLETE in p for p in candidate.check_files(self.where, self.manifest)))
        self.write("a-00002-of-00002.gguf.partial", b"")
        self.assertTrue(any("unexpected" in p for p in candidate.check_files(self.where, self.manifest)))
        (self.where / "a-00002-of-00002.gguf.partial").unlink()
        self.write(candidate.COMPLETE, b"{}")
        self.assertEqual(candidate.check_files(self.where, self.manifest), [])
        self.assertTrue(any("SHA-256" in p for p in candidate.check_files(self.where, self.manifest, full=True)))

    def test_start_refuses_without_ready_files(self):
        self.assertTrue(candidate.check_files(self.where / "absent", self.manifest))


class TaskTests(unittest.TestCase):
    def test_holdout_task_is_new_and_checked(self):
        spec = importlib.util.spec_from_file_location("m9_tasks", CODE / "scripts/validate/harness/tasks.py")
        tasks = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tasks)
        self.assertEqual(tasks.TASKS["E"]["name"], "bookings")
        self.assertTrue(tasks.TASKS["E"]["checks"] and tasks.TASKS["C"]["checks"])
        for code in (tasks.LEDGER_CHECK, tasks.BOOKINGS_CHECK):
            self.assertFalse(re.search(r"\d+\.\d+\s*(tok/s|s\b)", code))  # behaviour, never timings


if __name__ == "__main__":
    unittest.main()
