"""M5 reasoning profiles, model-free: definitions, effort mappings, that profiles differ in nothing but their effort,
Zed entries, Workstation labels, the default and the doctor's honesty. Live comparisons are in scripts/validate/profiles/.
"""
import copy
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")

from dsq4 import agent, catalog, diagnostics, instance, zed  # noqa: E402
from dsq4.identity import AGENT_STATE_PREFIX, Production, ZED_PREFIX  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EFFORTS = ["off", "low", "high", "xhigh"]


class Definitions(unittest.TestCase):
    def test_exactly_the_four_efforts_qwen4_distinguishes(self):
        self.assertEqual(catalog.model("qwen4")["reasoning_efforts"], EFFORTS)
        self.assertEqual([(p["id"], p["reasoning_effort"]) for p in catalog.profiles("qwen4")], [(f"qwen4-{e}", e) for e in EFFORTS])
        self.assertNotIn("medium", catalog.EFFORTS)  # Splash renders medium as high for Qwen4: not offered

    def test_labels_and_namespaces(self):
        for effort in EFFORTS:
            profile = catalog.profile(f"qwen4-{effort}")
            self.assertEqual(profile["label"], f"Qwen4-35B-A3B {effort.upper()}")
            self.assertEqual(profile["state_namespace"], f"qwen4-{effort}")
        self.assertEqual(len({catalog.profile(f"qwen4-{e}")["state_namespace"] for e in EFFORTS}), 4)

    def test_same_model_context_and_port_everywhere(self):
        rows = catalog.profiles("qwen4")
        self.assertEqual({(p["model"], p["context"], p["max_output"], p["port"]) for p in rows}, {("qwen4", 131072, 65536, 8130)})

    def test_default_is_low(self):
        self.assertEqual(catalog.default_profile()["id"], "qwen4-low")
        self.assertEqual([p["id"] for p in catalog.profiles() if p["default"]], ["qwen4-low"])

    def test_a_profile_cannot_change_anything_but_the_effort(self):
        raw = copy.deepcopy(catalog.load())
        raw["profile_file"]["profiles"][0]["context"] = 262144
        with self.assertRaises(catalog.CatalogError):
            catalog._validate(raw)


class ProviderMappings(unittest.TestCase):
    def test_each_provider_pins_its_effort(self):
        off = instance.provider_yaml("qwen4-off")
        for line in ("reasoning: false", "reasoning_effort: none", "enable_thinking: false"):
            self.assertIn(line, off)
        self.assertNotIn("enable_thinking: true", off)
        for effort in ("low", "high", "xhigh"):
            text = instance.provider_yaml(f"qwen4-{effort}")
            self.assertIn(f"efforts: [{effort}]", text)
            self.assertIn(f"defaultLevel: {effort}", text)
            self.assertIn(f"chat_template_kwargs: {{enable_thinking: true, reasoning_effort: {effort}}}", text)
            self.assertNotIn("reasoning: false", text)

    def test_profiles_differ_only_in_their_effort(self):
        self.assertEqual(instance.profile_problems("qwen4"), [])
        texts = {e: [l for l in instance.provider_yaml(f"qwen4-{e}").splitlines() if not instance.EFFORT_LINE.search(l)] for e in EFFORTS}
        self.assertEqual(len({tuple(t) for t in texts.values()}), 1)
        for needle in ("baseUrl: http://127.0.0.1:8130/v1", "- id: qwen4-35b-a3b", "contextWindow: 131072", "input: [text, image]"):
            self.assertTrue(all(needle in "\n".join(t) for t in texts.values()), needle)

    def test_a_drifting_profile_is_reported(self):
        real = instance.provider_yaml

        def drifting(profile_id):
            text = real(profile_id)
            return text.replace("contextWindow: 131072", "contextWindow: 65536") if profile_id == "qwen4-xhigh" else text
        with mock.patch.object(instance, "provider_yaml", drifting):
            self.assertIn("profiles differ in more than their reasoning effort", instance.profile_problems("qwen4"))

    def test_launch_plans_keep_profiles_apart(self):
        from dsq4 import profiles
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(profiles, "registry", lambda: instance.agent_profiles("qwen4")):
            workspace = Path(folder).resolve()
            dirs = set()
            for effort in EFFORTS:
                plan = agent.launch_plan(f"qwen4-{effort}", workspace, create=False)
                agent_dir = Path(plan["env"]["PI_CODING_AGENT_DIR"])
                self.assertEqual(agent_dir.name, f"{AGENT_STATE_PREFIX}qwen4-{effort}-agent")
                self.assertEqual(plan["cmd"][plan["cmd"].index("--thinking") + 1], effort)
                dirs.add(agent_dir)
            self.assertEqual(len(dirs), 4)
            self.assertEqual(list(workspace.iterdir()), [])


class ZedEntries(unittest.TestCase):
    def test_one_entry_per_profile(self):
        entries = zed.entries()
        pairs = [(m, e) for m in ("qwen4", "qwen4-abliterated", "qwen4-swift") for e in EFFORTS]
        label = {"qwen4": "Qwen4-35B-A3B", "qwen4-abliterated": "Qwen4-35B-A3B Abliterated", "qwen4-swift": "Swift Qwen4-35B-A3B"}
        self.assertEqual(list(entries), [f"{ZED_PREFIX}{label[m]} {e.upper()}" for m, e in pairs])
        for (model, effort), value in zip(pairs, entries.values()):
            self.assertEqual(value["args"], ["--profile", f"{model}-{effort}"])
            self.assertEqual(value["default_config_options"], {"thinking": effort})
            self.assertTrue(value["command"].endswith("bin/dsq4-acp"))
        self.assertFalse(any(name.startswith(Production.ZED_PREFIX) for name in entries))

    def test_apply_replaces_the_old_single_entry_without_duplicates(self):
        production = {"DwarfStar Cyber OFF": {"type": "custom", "command": "/p/bin/dwarfstar-acp", "args": ["--profile", "cyber-off"]}}
        old = {f"{ZED_PREFIX}Qwen4-35B-A3B HIGH": zed.entries()[f"{ZED_PREFIX}Qwen4-35B-A3B HIGH"], f"{ZED_PREFIX}Retired": {"command": "x"}}
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / "settings.json"
            settings.write_text(json.dumps({"agent_servers": {**production, **old}}))
            result = zed.apply(settings, backups=Path(folder) / "b")
            servers = json.loads(settings.read_text())["agent_servers"]
        self.assertEqual(result["removed"], [f"{ZED_PREFIX}Retired"])
        self.assertEqual([k for k in servers if zed.ours(k)], list(zed.entries()))
        self.assertEqual({k: v for k, v in servers.items() if not zed.ours(k)}, production)


class Workstation(unittest.TestCase):
    def test_every_level_has_one_line_of_guidance(self):
        source = (ROOT / "app/workstation/web/app.js").read_text()
        block = re.search(r"const LEVELS = \{(.*?)\n\};", source, re.S).group(1)
        self.assertEqual(re.findall(r"^\s*(\w+):", block, re.M), EFFORTS)
        self.assertIn("p.default", source)  # the default is read from the catalog, not hard-coded
        self.assertNotIn("vision disabled", source)

    def test_catalog_summary_gives_the_ui_labels_and_default(self):
        profiles = catalog.summary()["profiles"]
        self.assertEqual([(p["label"], p["default"]) for p in profiles if p["model"] == "qwen4"],
                         [(f"Qwen4-35B-A3B {e.upper()}", e == "low") for e in EFFORTS])


class DoctorHonesty(unittest.TestCase):
    def row(self):
        return next(r for r in diagnostics.checks() if r["name"].endswith("reasoning profiles"))

    def test_ready_only_with_validation_recorded(self):
        self.assertEqual(self.row()["level"], "ok")
        real = catalog.models

        def unvalidated():
            value = copy.deepcopy(real())
            for model in value.values():
                model.setdefault("capability_status", {})["reasoning"] = "basic (M2): not profiled"
            return value
        with mock.patch.object(catalog, "models", unvalidated):
            self.assertEqual(self.row()["level"], "pending")

    def test_broken_profiles_are_an_error_even_when_validated(self):
        with mock.patch.object(instance, "profile_problems", return_value=["qwen4-low: its provider does not pin reasoning effort low"]):
            row = self.row()
        self.assertEqual(row["level"], "error")
        self.assertIn("does not pin", row["detail"])


if __name__ == "__main__":
    unittest.main()
