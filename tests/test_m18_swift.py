"""M18 (0.3.0): Swift Qwen4-35B-A3B as a third, opt-in model, and every profile's agent bound to its own model.

UkisAI's Q4_K_XL GGUF has qwen4-abliterated's tensor layout, so it serves through the same GGUF path; its n-gram shard
is byte-identical to the one the abliterated pin holds, so acquisition clones it rather than downloading it. Before
M18 every agent named qwen4's served id: a second model's provider file did not declare it, the guarded transport did
not bind and the session ran without the repetition guard, bounded recovery or receipts. Temporary roots only."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import acquire, agent, catalog, instance
from dsq4.identity import AGENT_PROVIDER
from tests.test_acquire import PAYLOAD, RangeHandler, Server, spec

CODE = Path(__file__).resolve().parents[1]
BUN = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
SWIFT_REVISION = "660ec6cb76afef682697c24d03c331ee2d9c0d05"


def shards(model_id: str) -> dict:
    """The GGUF shards of a model's target by part number ("00001", "00002")."""
    files = catalog.model(model_id)["assets"]["target"]["files"]
    return {re.search(r"-(\d{5})-of-\d{5}\.gguf$", f["name"])[1]: f for f in files if re.search(r"-of-\d{5}\.gguf$", f["name"])}


class SwiftCatalogTests(unittest.TestCase):
    def test_swift_is_opt_in_on_its_own_port_and_names(self):
        model = catalog.model("qwen4-swift")
        self.assertFalse(model["default"])
        self.assertEqual(catalog.default_profile()["id"], "qwen4-low")
        self.assertEqual((model["port"], model["served_model_id"], model["order"]), (8132, "qwen4-35b-a3b-swift", 3))
        self.assertEqual(model["format"], "gguf")
        self.assertEqual(model["reasoning_efforts"], ["off", "low", "high", "xhigh"])

    def test_the_pin_is_ukisais_q4_k_xl_gguf_at_a_full_revision(self):
        target = catalog.model("qwen4-swift")["assets"]["target"]
        self.assertEqual((target["repository"], target["revision"]), ("ukisai/Swift-Qwen4-35B-A3B-GGUF", SWIFT_REVISION))
        self.assertTrue(target["path"].endswith("@" + SWIFT_REVISION))
        self.assertEqual(target["bytes"], sum(f["bytes"] for f in target["files"]))
        self.assertTrue(all(len(f["sha256"]) == 64 for f in target["files"]))
        self.assertEqual(target["license"], "Apache-2.0 (model card)")

    def test_the_n_gram_shard_is_the_abliterated_pins_and_the_weights_are_not(self):
        swift = shards("qwen4-swift")
        abl = shards("qwen4-abliterated")
        self.assertEqual(swift["00002"]["sha256"], abl["00002"]["sha256"])
        self.assertNotEqual(swift["00001"]["sha256"], abl["00001"]["sha256"])

    def test_same_draft_and_gguf_serving_path(self):
        from dsq4.paths import ASSETS

        argv, _ = instance.server_command("qwen4-swift")
        model = catalog.model("qwen4-swift")
        target = ASSETS / model["assets"]["target"]["path"]
        self.assertEqual(model["assets"]["draft"], catalog.model("qwen4")["assets"]["draft"])
        self.assertEqual(argv[argv.index("--model-dir") + 1], str(target / "Q4_K_XL"))
        self.assertEqual(argv[argv.index("--mmproj") + 1], str(target / "mmproj-BF16.gguf"))
        self.assertEqual(argv[argv.index("--port") + 1], "8132")
        self.assertEqual(argv[argv.index("--served-model-name") + 1], "qwen4-35b-a3b-swift")

    def test_swift_claims_only_its_own_validations(self):
        shared = catalog.policy()["model_defaults"]["capability_status"]
        own = catalog.model("qwen4-swift")["capability_status"]
        self.assertEqual(set(own), set(shared))
        for key, text in own.items():
            self.assertNotEqual(text, shared[key], key)
            if text.startswith("validated"):
                self.assertRegex(text, r"^validated \(M18[,)]", key)


class AgentBindingTests(unittest.TestCase):
    def test_every_profile_asks_for_its_own_models_served_id(self):
        from dsq4 import profiles
        for model_id in catalog.models():
            with tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(profiles, "registry", lambda m=model_id: instance.agent_profiles(m)):
                for row in catalog.profiles(model_id):
                    plan = agent.launch_plan(row["id"], Path(folder).resolve(), create=False)
                    served = catalog.model(model_id)["served_model_id"]
                    self.assertEqual(plan["cmd"][plan["cmd"].index("--model") + 1], f"{AGENT_PROVIDER}/{served}")
                    self.assertIn(f"- id: {served}\n", instance.provider_yaml(row["id"]))

    @unittest.skipUnless(Path(BUN).exists() and (CODE / "acp/vendor/omp").is_dir(), "needs Bun and Q4's Oh My Pi sources")
    def test_the_real_extension_binds_every_profile_to_its_own_model_on_the_guarded_transport(self):
        for model_id in catalog.models():
            with tempfile.TemporaryDirectory() as folder:
                for name, text in instance.expected(model_id).items():
                    path = Path(folder) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text)
                for row in catalog.profiles(model_id):
                    env = {k: v for k, v in os.environ.items() if not k.startswith(("DSQ4_GUARD", "DSQ4_WIRE"))}
                    env.update(DSQ4_INSTANCE=folder, DSQ4_MODEL=model_id, DSQ4_PROFILE_ID=row["id"], DSQ4_TELEMETRY="0",
                               DSQ4_LATENCY_FILE=str(Path(folder) / "latency.jsonl"))
                    result = subprocess.run([BUN, "run", str(CODE / "tests/js/guard_binding_fixture.ts")], cwd=CODE, env=env,
                                            capture_output=True, text=True, timeout=60)
                    self.assertEqual(result.returncode, 0, result.stderr[-1500:])
                    served = catalog.model(model_id)["served_model_id"]
                    self.assertEqual(json.loads(result.stdout.splitlines()[-1]),
                                     {"bound": served, "guarded": True, "declared": [served], "failed": ""}, row["id"])
                self.assertNotIn("collection_error", (Path(folder) / "latency.jsonl").read_text())

    def test_receipts_name_every_shipped_profile(self):
        from dsq4.telemetry import inference
        for row in catalog.profiles():
            value = inference.receipt({"kind": "inference_request", "outcome": "stop", "profile": row["id"]})
            self.assertEqual(value["profile"], row["id"])
        self.assertIsNone(inference.receipt({"kind": "inference_request", "outcome": "stop", "profile": "qwen4-low; rm"}).get("profile"))

    def test_every_served_id_is_recognised_by_the_receipt_and_telemetry(self):
        for model in catalog.models().values():
            self.assertTrue(model["served_model_id"].startswith("qwen4-35b-a3b"), model["id"])


class SharedFileTests(unittest.TestCase):
    """Another model's completed directory donates a file with the same recorded SHA-256 (any repository or name)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.other = self.root / "Models/F" / ("x--other@" + "c" * 40)
        (self.other / "Q").mkdir(parents=True)
        (self.other / "Q/other-00002.gguf").write_bytes(PAYLOAD)
        (self.other / acquire.COMPLETE).write_text(json.dumps({"files": [
            {"name": "Q/other-00002.gguf", "bytes": len(PAYLOAD), "sha256": hashlib.sha256(PAYLOAD).hexdigest()}]}))
        self.first = b"swift weights\n" * 100
        self.asset = {"kind": "directory", "path": "Models/F/u--swift@" + "d" * 40, "repository": "u/swift", "revision": "d" * 40,
                      "files": [spec("Q/swift-00001.gguf", self.first), spec("Q/swift-00002.gguf", PAYLOAD)], "license": "Apache-2.0"}
        self.asset["bytes"] = sum(s["bytes"] for s in self.asset["files"])
        RangeHandler.files = {f"/u/swift/resolve/{'d' * 40}/Q/swift-00001.gguf": self.first,
                              f"/u/swift/resolve/{'d' * 40}/Q/swift-00002.gguf": PAYLOAD}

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
            plan = acquire.plan_model("qwen4-swift")
            result = acquire.acquire_model("qwen4-swift")
            fetched = sorted(path.rsplit("/", 1)[1] for path, _ in RangeHandler.requests)
        return plan, result, fetched

    def test_the_shared_shard_is_cloned_from_the_other_model_and_the_rest_downloaded(self):
        plan, result, fetched = self.acquire()
        self.assertEqual({f["file"]: f.get("reuse_from") for f in plan["files"]},
                         {"Q/swift-00001.gguf": None, "Q/swift-00002.gguf": self.other.name})
        self.assertEqual(fetched, ["swift-00001.gguf"])
        self.assertEqual(result["roles"]["target"]["reused"], {"Q/swift-00002.gguf": self.other.name})
        new = self.root / self.asset["path"]
        self.assertEqual((new / "Q/swift-00002.gguf").read_bytes(), PAYLOAD)
        self.assertEqual((new / "Q/swift-00001.gguf").read_bytes(), self.first)

    def test_a_donor_whose_bytes_changed_is_refused_and_the_file_downloaded(self):
        (self.other / "Q/other-00002.gguf").write_bytes(PAYLOAD[:-1] + b"\x01")
        _plan, result, fetched = self.acquire()
        self.assertEqual(fetched, ["swift-00001.gguf", "swift-00002.gguf"])
        self.assertEqual(result["roles"]["target"]["reused"], {})
        self.assertEqual((self.root / self.asset["path"] / "Q/swift-00002.gguf").read_bytes(), PAYLOAD)


if __name__ == "__main__":
    unittest.main()
