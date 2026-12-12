"""The catalog is the single source of truth: these tests pin its Q4 shape (one model, Qwen4-35B-A3B, not installed)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import catalog, instance, zed
from dsq4.identity import MODEL_PORT, ZED_PREFIX, Production


class CatalogTests(unittest.TestCase):
    def test_one_model_four_reasoning_profiles(self):
        self.assertEqual(list(catalog.models()), ["qwen4", "qwen4-abliterated", "qwen4-swift"])  # M17 abliterated, M18 Swift
        self.assertEqual([p["id"] for p in catalog.profiles()], [f"{m}-{e}" for m in ("qwen4", "qwen4-abliterated", "qwen4-swift") for e in ("off", "low", "high", "xhigh")])
        self.assertTrue(catalog.model("qwen4")["default"])
        self.assertFalse(catalog.model("qwen4-abliterated")["default"] or catalog.model("qwen4-swift")["default"])
        self.assertEqual(catalog.default_profile()["id"], "qwen4-low")  # M5's measured choice
        for row in catalog.load()["profile_file"]["profiles"]:
            self.assertLessEqual(set(row), {"id", "model", "reasoning_effort", "policy"})

    def test_no_profile_or_label_mentions_a_context_size(self):
        for profile in catalog.profiles():
            for token in ("32K", "64K", "128K", "1M"):
                self.assertNotIn(token, profile["label"])

    def test_the_model_is_the_pinned_mlx_conversion_of_the_official_release(self):
        model = catalog.model("qwen4")
        self.assertEqual(model["source"]["repository"], "Qwen/Qwen4-35B-A3B")
        self.assertEqual(model["source"]["revision"], "849378c8db0d4537b7c6731738147378729d8920")
        self.assertEqual(model["format"], "mlx-affine")
        target = model["assets"]["target"]
        self.assertEqual((target["repository"], target["revision"]), ("mlx-community/Qwen4-35B-A3B-oQ4e-mtp", "b2ba2a33a33b9885ec2795ad418bcf54735499d1"))
        self.assertEqual(target["bytes"], 35229380815)
        self.assertEqual(len(target["files"]), 18)
        self.assertIn("vision tower (BF16)", target["contains"])  # the vision-capable package, kept whole
        self.assertTrue(any(f["name"] == "preprocessor_config.json" for f in target["files"]))
        self.assertEqual(model["port"], MODEL_PORT)
        self.assertEqual(model["served_model_id"], "qwen4-35b-a3b")
        self.assertEqual(model["context"], 131072)  # 1M is not advertised

    def test_the_draft_is_radixarks_pinned_qwen4_draft_and_never_qwen38(self):
        model = catalog.model("qwen4")
        self.assertEqual(sorted(model["assets"]), ["draft", "target"])
        draft = model["assets"]["draft"]
        self.assertEqual((draft["repository"], draft["revision"]), ("RadixArk/Qwen4-35B-A3B-Dflash2", "162f0a55c9d0649a91eaf7d4514df15f6c5c95c8"))
        self.assertEqual(draft["bytes"], 790345432)  # 0.1.2: the licensed revision adds LICENSE; the weights are unchanged
        self.assertTrue(draft["license"].startswith("Apache-2.0"))
        self.assertIn("never redistributed", draft["license"])
        self.assertEqual(model["capabilities"], [])
        text = json.dumps(model).lower()
        for qwen38 in ("qwen3.8", "flash-next", '"layers": 48', '"experts_per_layer": 512', '"experts_active": 10'):
            self.assertNotIn(qwen38, text)

    def test_assets_are_q4_relative_paths_never_production(self):
        for model in catalog.models().values():
            for asset in model["assets"].values():
                self.assertFalse(asset["path"].startswith(("/", "~")), "asset paths are relative to Q4's assets root")
                self.assertTrue(asset["path"].startswith("Models/Qwen4-35B-A3B/"))
                self.assertTrue(asset["path"].endswith("@" + asset["revision"]))
                for production in ("Models/Scope", "Models/Swift", "Models/Cyber", "Models/Shared", "AI/DwarfStar/"):
                    self.assertNotIn(production, asset["path"])

    def test_tracked_config_has_no_machine_paths(self):
        for path in list((catalog.CONFIG / "models").glob("*.json")) + [catalog.CONFIG / "profiles.json", catalog.CONFIG / "runtimes.json",
                                                                         catalog.CONFIG / "runtime-policy.json"]:
            self.assertNotIn("/Users/", path.read_text(), path.name)

    def test_install_state_follows_the_completion_markers(self):
        state = catalog.install_state("qwen4")  # temporary roots in tests: nothing installed there
        self.assertEqual(state["state"], "not_installed")
        self.assertEqual(set(state["assets"]), {"target", "draft"})

    def test_every_pinned_file_has_a_size_and_hash_and_a_full_commit(self):
        for role, asset in catalog.model("qwen4")["assets"].items():
            self.assertEqual(len(asset["revision"]), 40, role)
            for spec in asset["files"]:
                self.assertTrue(spec.get("sha256") or spec.get("git_blob_sha1"), spec["name"])
                self.assertIsInstance(spec["bytes"], int)
            large = [s for s in asset["files"] if s["bytes"] > 50_000_000]
            self.assertTrue(all(s.get("sha256") for s in large), "large files are pinned by LFS SHA-256")

    def test_a_production_port_or_model_id_or_unpinned_asset_is_rejected(self):
        import copy

        base = catalog.model("qwen4")
        bad_path = copy.deepcopy(base["assets"]); bad_path["target"]["path"] = str(Production.roots()["assets"] / "Models/Scope")
        branch = copy.deepcopy(base["assets"]); branch["target"]["revision"] = "main"
        unhashed = copy.deepcopy(base["assets"]); unhashed["draft"]["files"][0] = {"name": unhashed["draft"]["files"][0]["name"], "bytes": 1}
        for change in ({"port": 8030}, {"port": Production.SERVICE_PORT}, {"served_model_id": "qwen3.8-flash-next"},
                       {"assets": bad_path}, {"assets": branch}, {"assets": unhashed}):
            raw = {**catalog.load(), "models": {"qwen4": {**copy.deepcopy(base), **change}}}
            with self.assertRaises(catalog.CatalogError, msg=str(change)[:80]):
                catalog._validate(raw)

class GeneratedFilesTests(unittest.TestCase):
    def test_provider_pins_the_effort(self):
        text = instance.provider_yaml("qwen4-high")
        self.assertIn("efforts: [high]", text)
        self.assertIn("reasoning_effort: high", text)
        self.assertIn(f"baseUrl: http://127.0.0.1:{MODEL_PORT}/v1", text)
        self.assertIn("contextWindow: 131072", text)
        self.assertIn("qwen4-35b-a3b", text)

    def test_agent_registry_lists_only_the_models_profiles(self):
        registry = instance.agent_profiles("qwen4")
        self.assertEqual(registry["active_profiles"], ["qwen4-off", "qwen4-low", "qwen4-high", "qwen4-xhigh"])
        for profile_id, row in registry["profiles"].items():
            self.assertEqual(row["provider_config"], f"acp/providers/{profile_id}.yml")

    def test_server_command_serves_the_mlx_directory_with_its_tower_and_draft(self):
        from dsq4.paths import ASSETS, CACHE, DATA

        argv, env = instance.server_command("qwen4")
        joined = " ".join(argv)
        model = catalog.model("qwen4")
        self.assertEqual(argv[argv.index("--model-dir") + 1], str(ASSETS / model["assets"]["target"]["path"]))
        self.assertEqual(argv[argv.index("--draft-model") + 1], str(ASSETS / model["assets"]["draft"]["path"]))
        self.assertNotIn("--language-only", argv)  # M4: the BF16 tower in the target directory is served
        self.assertNotIn("--mmproj", argv)  # an MLX target keeps its tower in its checkpoint
        self.assertIn(f"--port {MODEL_PORT}", joined)
        self.assertIn("--max-context 131072", joined)
        self.assertIn("--verify-rows all", joined)
        self.assertIn("--offline", argv)
        self.assertEqual(env["HOME"], str(DATA / "runtime/splash-home"))
        self.assertEqual(env["SPLASH_DATA_DIR"], str(DATA / "runtime/splash-data"))
        self.assertTrue(env["TMPDIR"].startswith(str(CACHE)))
        self.assertTrue(env["HF_HOME"].startswith(env["HOME"]))
        self.assertEqual(env["HF_HUB_OFFLINE"], "1")

    def test_server_command_serves_a_gguf_from_its_shard_folder_with_its_projector(self):
        from dsq4.paths import ASSETS

        argv, _ = instance.server_command("qwen4-abliterated")
        model = catalog.model("qwen4-abliterated")
        target = ASSETS / model["assets"]["target"]["path"]
        self.assertEqual(argv[argv.index("--model") + 1], "SC117/Qwen4-35B-A3B-abliterated-UD-GGUF")
        self.assertEqual(argv[argv.index("--model-dir") + 1], str(target / "UD-Q4_K_XL"))
        self.assertEqual(argv[argv.index("--mmproj") + 1], str(target / "mmproj-BF16.gguf"))
        self.assertEqual(argv[argv.index("--draft-model") + 1], str(ASSETS / catalog.model("qwen4")["assets"]["draft"]["path"]))
        self.assertEqual(argv[argv.index("--port") + 1], "8131")
        self.assertNotIn("--language-only", argv)
        for name in ("UD-Q4_K_XL/Qwen4-35B-A3B-abliterated-UD-Q4_K_XL-00001-of-00002.gguf", "mmproj-BF16.gguf"):
            self.assertIn(name, [f["name"] for f in model["assets"]["target"]["files"]])


class EditorEntriesTests(unittest.TestCase):
    def test_one_entry_per_profile_with_the_q4_prefix(self):
        entries = zed.entries()
        efforts = ["off", "low", "high", "xhigh"]
        names = [ZED_PREFIX + label + " " + e.upper() for label in ("Qwen4-35B-A3B", "Qwen4-35B-A3B Abliterated", "Swift Qwen4-35B-A3B") for e in efforts]
        self.assertEqual(list(entries), names)
        for (model, effort), value in zip([(m, e) for m in ("qwen4", "qwen4-abliterated", "qwen4-swift") for e in efforts], entries.values()):
            self.assertTrue(value["command"].endswith("bin/dsq4-acp"))
            self.assertEqual(value["args"], ["--profile", f"{model}-{effort}"])
            self.assertEqual(value["default_config_options"], {"thinking": effort})

    def test_apply_replaces_only_q4_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / "settings.json"
            settings.write_text(json.dumps({"theme": "x", "agent_servers": {
                "Other Agent": {"command": "other"}, ZED_PREFIX + "Old": {"command": "old"},
                "DwarfStar Scope Vanilla LOW": {"command": "production"}}}))
            result = zed.apply(settings, backups=Path(folder) / "backups")
            document = json.loads(settings.read_text())
            self.assertEqual(document["theme"], "x")
            self.assertEqual(document["agent_servers"]["Other Agent"], {"command": "other"})
            self.assertEqual(document["agent_servers"]["DwarfStar Scope Vanilla LOW"], {"command": "production"})
            self.assertEqual(result["removed"], [ZED_PREFIX + "Old"])
            self.assertTrue(zed.check(settings)["ok"])


class PolicyTests(unittest.TestCase):
    def test_only_the_added_models_override_the_shared_policy_and_only_their_statuses(self):
        self.assertEqual({m: sorted(model["overrides"]) for m, model in catalog.models().items()},
                         {"qwen4": [], "qwen4-abliterated": ["capability_status"], "qwen4-swift": ["capability_status"]})

    def test_a_model_claims_only_its_own_validations(self):
        # M17: the shared statuses record qwen4's MLX validations (M3-M13); the GGUF must not inherit them.
        shared = catalog.policy()["model_defaults"]["capability_status"]
        own = catalog.model("qwen4-abliterated")["capability_status"]
        self.assertEqual(set(own), set(shared))
        for key, text in own.items():
            if text.startswith("validated"):
                self.assertRegex(text, r"^validated \((M17|0\.2\.1)[,)]", key)
            self.assertNotEqual(text, shared[key], key)

    def test_the_abliterated_models_validated_surfaces_are_its_own(self):
        # 0.2.1: every surface the abliterated GGUF was checked on, Zed image included, and nothing past 32K.
        own = catalog.model("qwen4-abliterated")["capability_status"]
        for key in ("text_generation", "reasoning", "tool_calls", "vision", "vision_workstation",
                    "vision_agent", "vision_zed", "agent", "telemetry"):
            self.assertTrue(own[key].startswith("validated ("), key)
        self.assertIn("Zed text", own["agent"])
        self.assertIn("validated through 32K", own["context"])
        self.assertIn("beyond 32K are not validated", own["context"])

    def test_the_policy_is_q4s(self):
        policy = catalog.policy()["model_defaults"]
        self.assertEqual(policy["runtime"], "splash-m1-1.7.7-m1")
        self.assertEqual((policy["cache"]["k_cache_dtype"], policy["cache"]["v_cache_dtype"]), ("INT8", "INT8"))
        self.assertEqual(policy["capabilities"], [])
        self.assertIn("required by Splash", policy["capability_status"]["speculative_decoding"])
        self.assertTrue(policy["capability_status"]["vision"].startswith("validated (M4)"))

    def test_an_override_without_a_reason_is_rejected(self):
        defaults = catalog.policy()["model_defaults"]
        with self.assertRaises(catalog.CatalogError):
            catalog._apply_policy({"id": "x", "max_output": 1024}, defaults)
        with self.assertRaises(catalog.CatalogError):
            catalog._apply_policy({"id": "x", "context": defaults["context"]}, defaults)
        with self.assertRaises(catalog.CatalogError):
            catalog._apply_policy({"id": "x", "override_reasons": {"context": "because"}}, defaults)

    def test_one_memory_formula(self):
        reserve = catalog.policy()["memory"]["system_reserve_gib"]
        with mock.patch("dsq4.paths.metal_info", return_value={}):
            for model_id, model in catalog.models().items():
                plan = catalog.memory_plan(model_id)
                memory = model["memory"]
                expected = memory["resident_model_gib"] + memory.get("draft_gib", 0) + memory["kv_gib"] + memory["buffers_gib"] + memory["projector_gib"]
                self.assertAlmostEqual(plan["planned_gib"], expected, places=2)
                self.assertAlmostEqual(plan["required_gib"], expected + reserve, places=2)
                self.assertGreater(plan["metal_headroom_gib"], 0)


class RuntimeTests(unittest.TestCase):
    def test_the_runtime_is_the_pinned_packaged_splash_177(self):
        runtimes = catalog.load()["runtimes"]
        self.assertEqual(set(runtimes["runtimes"]), {"splash-m1-1.7.7-m1"})
        self.assertEqual(runtimes["source"]["commit"], "cfffd2a35c9794ef33eab85664c33eb8f177c944")
        self.assertEqual(runtimes["source"]["tag"], "1.7.7-m1")
        pin = runtimes["runtimes"]["splash-m1-1.7.7-m1"]
        self.assertEqual(pin["install_state"], "installed")
        self.assertEqual(pin["binary_sha256"], "2828572a72224143b3b9e64023895649a23b54fdcb1b0d5877547baea7d8358f")
        self.assertEqual(pin["binary_sha256"], pin["published_hashes"]["engine/splash"])  # the packaged, published engine
        self.assertEqual(pin["shader_sha256"]["splash.metallib"], pin["published_hashes"]["engine/splash.metallib"])
        self.assertEqual(pin["release_artifacts"][pin["release_tarball"]]["sha256"],
                         "81d82add18263a8cbe487519361edafbec955fb1344f58cb7a0fcbe5152704f2")
        self.assertTrue(pin["directory"].startswith("Runtimes/") and pin["source_directory"].startswith("Sources/splash-m1/"))
        self.assertEqual(pin["release_artifacts"]["install-m1.sh"]["use"], "forbidden: global installer")
        model = catalog.model("qwen4")
        self.assertEqual(model["backend"]["telemetry"], {"inference": "status", "dflash": "none", "routing": "unavailable", "routing_levels": [], "ple": "none"})


if __name__ == "__main__":
    unittest.main()
