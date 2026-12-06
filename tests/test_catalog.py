"""The catalog is the single source of truth: these tests pin its Q4 shape (one model, Qwen4-35B-A3B, not installed)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import catalog, instance, zed
from dsq4.identity import MODEL_PORT, ZED_PREFIX, Production


class CatalogTests(unittest.TestCase):
    def test_one_model_one_profile(self):
        self.assertEqual(list(catalog.models()), ["qwen4"])
        self.assertEqual([p["id"] for p in catalog.profiles()], ["qwen4-high"])
        self.assertEqual(catalog.default_profile()["id"], "qwen4-high")
        for row in catalog.load()["profile_file"]["profiles"]:
            self.assertLessEqual(set(row), {"id", "model", "reasoning_effort", "policy"})

    def test_no_profile_or_label_mentions_a_context_size(self):
        for profile in catalog.profiles():
            for token in ("32K", "64K", "128K", "1M"):
                self.assertNotIn(token, profile["label"])

    def test_the_model_is_the_official_qwen4_release_and_not_installed(self):
        model = catalog.model("qwen4")
        self.assertEqual(model["source"]["repository"], "Qwen/Qwen4-35B-A3B")
        self.assertEqual(model["source"]["revision"], "849378c8db0d4537b7c6731738147378729d8920")
        self.assertEqual(model["install_state"], "not_installed")
        self.assertEqual(model["port"], MODEL_PORT)
        self.assertEqual(model["served_model_id"], "qwen4-35b-a3b")
        self.assertEqual(model["reasoning_efforts"], ["high"])
        self.assertEqual(model["context"], 131072)  # moderate bring-up target; 1M is not advertised
        self.assertIsNone(model["measured"])

    def test_no_draft_vision_or_qwen38_values(self):
        model = catalog.model("qwen4")
        self.assertEqual(sorted(model["assets"]), ["main", "ple"])
        self.assertEqual(model["backend"]["speculative"], "unconfigured")
        self.assertEqual(model["capabilities"], [])
        text = json.dumps(model).lower()
        for qwen38 in ("qwen3.8", "dflash2", "flash-next", '"layers": 48', '"experts_per_layer": 512', '"experts_active": 10'):
            self.assertNotIn(qwen38, text)

    def test_assets_are_q4_relative_paths_never_production(self):
        for model in catalog.models().values():
            for asset in model["assets"].values():
                self.assertFalse(asset["path"].startswith(("/", "~")), "asset paths are relative to Q4's assets root")
                self.assertTrue(asset["path"].startswith("Models/Qwen4-35B-A3B/"))
                for production in ("Models/Scope", "Models/Swift", "Models/Cyber", "Models/Shared", "AI/DwarfStar/"):
                    self.assertNotIn(production, asset["path"])

    def test_tracked_config_has_no_machine_paths(self):
        for path in list((catalog.CONFIG / "models").glob("*.json")) + [catalog.CONFIG / "profiles.json", catalog.CONFIG / "runtimes.json",
                                                                         catalog.CONFIG / "runtime-policy.json"]:
            self.assertNotIn("/Users/", path.read_text(), path.name)

    def test_install_state_reports_missing_files_without_error(self):
        state = catalog.install_state("qwen4")
        self.assertEqual(state["state"], "not_installed")
        self.assertFalse(state["runtime"])
        self.assertEqual(set(state["assets"]), {"main", "ple"})

    def test_a_production_port_or_model_id_is_rejected(self):
        base = json.loads((catalog.CONFIG / "models/qwen4.json").read_text())
        for change in ({"port": 8030}, {"port": Production.SERVICE_PORT}, {"served_model_id": "qwen3.8-flash-next"},
                       {"assets": {**base["assets"], "main": {**base["assets"]["main"], "path": str(Production.roots()["assets"] / "Models/Scope/a.gguf")}}}):
            raw = {**catalog.load(), "models": {"qwen4": {**catalog.model("qwen4"), **change}}}
            with self.assertRaises(catalog.CatalogError, msg=str(change)):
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
        self.assertEqual(registry["active_profiles"], ["qwen4-high"])
        for profile_id, row in registry["profiles"].items():
            self.assertEqual(row["provider_config"], f"acp/providers/{profile_id}.yml")

    def test_server_command_is_text_only_without_a_draft(self):
        from dsq4.paths import ASSETS, DATA

        argv, env = instance.server_command("qwen4")
        joined = " ".join(argv)
        self.assertIn("--language-only", argv)
        self.assertNotIn("--mmproj", argv)
        self.assertNotIn("--draft-model", argv)
        self.assertIn(f"--port {MODEL_PORT}", joined)
        self.assertIn("--max-context 131072", joined)
        self.assertEqual(argv[argv.index("--model-dir") + 1], str(ASSETS / catalog.model("qwen4")["assets"]["main"]["path"]))
        self.assertEqual(env["HOME"], str(DATA / "runtime/splash-home"))


class EditorEntriesTests(unittest.TestCase):
    def test_one_entry_per_profile_with_the_q4_prefix(self):
        entries = zed.entries()
        self.assertEqual(list(entries), [ZED_PREFIX + "Qwen4-35B-A3B HIGH"])
        value = next(iter(entries.values()))
        self.assertTrue(value["command"].endswith("bin/dsq4-acp"))
        self.assertEqual(value["args"], ["--profile", "qwen4-high"])
        self.assertEqual(value["default_config_options"], {"thinking": "high"})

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
    def test_no_model_overrides_the_shared_policy(self):
        self.assertEqual({m: sorted(model["overrides"]) for m, model in catalog.models().items()}, {"qwen4": []})

    def test_the_policy_is_q4s(self):
        policy = catalog.policy()["model_defaults"]
        self.assertEqual(policy["runtime"], "splash-m1-1.7.7-m1")
        self.assertEqual((policy["cache"]["k_cache_dtype"], policy["cache"]["v_cache_dtype"]), ("INT8", "INT8"))
        self.assertEqual(policy["capabilities"], [])
        self.assertIn("unconfigured", policy["capability_status"]["speculative_decoding"])
        self.assertIn("disabled", policy["capability_status"]["vision"])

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
                expected = memory["resident_model_gib"] + memory["kv_gib"] + memory["buffers_gib"] + memory["projector_gib"]
                self.assertAlmostEqual(plan["planned_gib"], expected, places=2)
                self.assertAlmostEqual(plan["required_gib"], expected + reserve, places=2)
                self.assertGreater(plan["metal_headroom_gib"], 0)


class RuntimeTests(unittest.TestCase):
    def test_the_runtime_is_the_pinned_stock_splash_177_and_not_installed(self):
        runtimes = catalog.load()["runtimes"]
        self.assertEqual(set(runtimes["runtimes"]), {"splash-m1-1.7.7-m1"})
        self.assertEqual(runtimes["source"]["commit"], "cfffd2a35c9794ef33eab85664c33eb8f177c944")
        self.assertEqual(runtimes["source"]["tag"], "1.7.7-m1")
        pin = runtimes["runtimes"]["splash-m1-1.7.7-m1"]
        self.assertEqual(pin["install_state"], "not_installed")
        self.assertIsNone(pin["binary_sha256"])
        self.assertTrue(pin["directory"].startswith("Runtimes/") and pin["source_directory"].startswith("Sources/splash-m1/"))
        self.assertEqual(pin["release_artifacts"]["install-m1.sh"]["use"], "forbidden: global installer")
        model = catalog.model("qwen4")
        self.assertEqual(model["backend"]["telemetry"], {"dflash": "none", "routing": "unavailable", "routing_levels": [], "ple": "none"})


if __name__ == "__main__":
    unittest.main()
