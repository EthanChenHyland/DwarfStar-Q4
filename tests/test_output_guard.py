"""M7 agent output controls, model-free: the per-request ceiling and reasoning budget reach the agent's generated
provider without touching the model's context or API ceiling, the catalog refuses unsafe values, and the repetition
guard (acp/repetition-guard.ts) passes normal and structured output, stops pathological repetition in reasoning or
reply, and never cuts a tool call. The guard fixture runs with Bun against Q4's real transport; no model, no network."""
import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import catalog, instance  # noqa: E402
from dsq4.paths import CODE  # noqa: E402

BUN = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
VENDOR = CODE / "acp" / "vendor" / "omp" / "pi-ai" / "src"


class OutputCeilingTests(unittest.TestCase):
    def test_agent_ceiling_is_below_the_model_ceiling_and_context_is_unchanged(self):
        model = catalog.model("qwen4")
        output = model["agent"]["output"]
        self.assertEqual(model["context"], 131072)
        self.assertEqual(model["max_output"], 65536)  # the direct API keeps the model's own ceiling
        self.assertLess(output["max_tokens"], model["max_output"])
        self.assertGreaterEqual(output["max_tokens"], 16384)
        self.assertLessEqual(output["thinking_token_budget"], output["max_tokens"] - 4096)

    def test_every_profile_sends_the_agent_ceiling_and_reasoning_budget(self):
        output = catalog.model("qwen4")["agent"]["output"]
        for row in catalog.profiles("qwen4"):
            text = instance.provider_yaml(row["id"])
            self.assertIn(f"maxTokens: {output['max_tokens']}\n", text)
            self.assertIn(f"thinking_token_budget: {output['thinking_token_budget']}\n", text)
            self.assertIn("contextWindow: 131072\n", text)
            self.assertNotIn("maxTokens: 65536", text)
        self.assertEqual(instance.profile_problems("qwen4"), [])  # profiles still differ only in effort

    def test_runtime_config_and_server_command_keep_the_model_ceiling(self):
        config = instance.runtime_config("qwen4")
        self.assertEqual((config["context"], config["max_output"]), (131072, 65536))
        argv, _ = instance.server_command("qwen4")
        self.assertNotIn("--thinking-token-budget", argv)  # server default untouched: the budget is the agent's

    def test_catalog_refuses_unsafe_output_settings(self):
        base = catalog.model("qwen4")
        cases = {
            "above the model ceiling": ("output", "max_tokens", 70000),
            "too small to be useful": ("output", "max_tokens", 8192),
            "no room after the reasoning": ("output", "thinking_token_budget", 31000),
            "guard disabled": ("repetition_guard", "enabled", False),
        }
        for name, (section, key, value) in cases.items():
            with self.subTest(name):
                model = copy.deepcopy(base)
                model["agent"][section][key] = value
                self.assertIsNotNone(catalog.agent_output_problem(model))
        aggressive = copy.deepcopy(base)
        aggressive["agent"]["repetition_guard"]["content"]["max_distinct_ratio"] = 0.9
        self.assertIsNotNone(catalog.agent_output_problem(aggressive))
        hasty = copy.deepcopy(base)
        hasty["agent"]["repetition_guard"]["reasoning"]["sustain_checks"] = 1
        self.assertIsNotNone(catalog.agent_output_problem(hasty))
        self.assertIsNone(catalog.agent_output_problem(base))

    def test_generated_profiles_carry_the_guard_and_the_catalog_default(self):
        registry = instance.agent_profiles("qwen4")
        guard = {k: v for k, v in catalog.model("qwen4")["agent"]["repetition_guard"].items() if k != "why"}
        self.assertEqual(registry["default"], catalog.default_profile()["id"])
        for profile in registry["profiles"].values():
            self.assertEqual(profile["output_guard"], guard)

    def test_doctor_rows_follow_the_generated_files(self):
        with mock.patch.object(instance, "instance", return_value=Path("/nonexistent-dsq4-instance")):
            controls = instance.output_controls("qwen4")
        self.assertTrue(controls["problems"])  # nothing generated: the row cannot be green
        self.assertEqual(controls["fired"], 0)


class AgentLaunchTests(unittest.TestCase):
    """The launcher pins the catalog's edit tool, lets the guard record its stops through the sandbox, and passes the
    validation-only overrides through only when they are set."""

    def plan(self, profile_id="qwen4-low", **env):
        from dsq4 import agent, profiles
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(profiles, "registry", lambda: instance.agent_profiles("qwen4")), \
                mock.patch.dict(os.environ, env):
            for key in ("DSQ4_EDIT_MODE_TEST", "DSQ4_WIRE_RECEIPT"):
                if key not in env:
                    os.environ.pop(key, None)
            return agent.launch_plan(profile_id, Path(folder).resolve(), create=False)

    def test_edit_mode_is_pinned_from_the_catalog(self):
        mode = catalog.model("qwen4")["agent"]["edit_mode"]
        for row in catalog.profiles("qwen4"):
            self.assertEqual(self.plan(row["id"])["env"]["PI_EDIT_VARIANT"], mode)
        self.assertEqual(self.plan(DSQ4_EDIT_MODE_TEST="patch")["env"]["PI_EDIT_VARIANT"], "patch")
        with self.assertRaises(SystemExit):
            self.plan(DSQ4_EDIT_MODE_TEST="sloppy")  # approximate matching is never offered

    def test_catalog_refuses_unknown_edit_modes(self):
        model = copy.deepcopy(catalog.model("qwen4"))
        model["agent"]["edit_mode"] = "vim"
        self.assertIsNotNone(catalog.agent_output_problem(model))

    def test_sandbox_lets_the_guard_record_only_its_own_file(self):
        rules = self.plan()["rules"]
        self.assertIn('(allow file-write* (literal "' + str(instance.instance("qwen4") / "state/output-guard.jsonl") + '"))', rules)
        self.assertNotIn('(allow file-write* (subpath "' + str(instance.instance("qwen4") / "state"), rules)
        with tempfile.TemporaryDirectory() as folder:
            receipt = str(Path(folder) / "wire.jsonl")
            self.assertIn(json.dumps(receipt), self.plan(DSQ4_WIRE_RECEIPT=receipt)["rules"])
            self.assertNotIn("wire.jsonl", self.plan()["rules"])


@unittest.skipUnless(Path(BUN).exists() and VENDOR.is_dir(), "needs Bun and Q4's Oh My Pi sources")
class RepetitionGuardFixtureTests(unittest.TestCase):
    """tests/js/repetition_guard_fixture.ts: streams A-E fed to the guard and through the real transport."""

    @classmethod
    def setUpClass(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DSQ4_GUARD", "DSQ4_WIRE", "DSQ4_LATENCY", "DSQ4_INSTANCE"))}
        result = subprocess.run([BUN, "run", str(CODE / "tests/js/repetition_guard_fixture.ts")], cwd=CODE, env=env,
                                capture_output=True, text=True, timeout=120)
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.r = json.loads(result.stdout)

    def test_a_normal_long_code_passes(self):
        self.assertGreater(self.r["words"]["A"], 8000)
        for key in ("A_code_content", "A_code_reasoning"):
            self.assertFalse(self.r["direct"][key]["tripped"], key)
        t = self.r["transport"]["A"]
        self.assertEqual((t["terminal"], t["stop_reason"], t["upstream_cancelled"]), ("done", "stop", False))
        self.assertEqual(t["chunks_sent"], t["chunks_total"])

    def test_b_repetitive_structured_data_passes(self):
        self.assertGreater(self.r["words"]["B"], 8000)
        self.assertFalse(self.r["direct"]["B_structured_content"]["tripped"])
        self.assertEqual(self.r["transport"]["B"]["terminal"], "done")

    def test_c_repeated_paragraphs_are_stopped(self):
        d = self.r["direct"]["C_repeated_paragraphs"]
        self.assertTrue(d["tripped"])
        self.assertEqual(d["trip"]["channel"], "content")
        self.assertLess(d["chars_fed"], d["chars_total"])  # stopped before the end of the stream
        t = self.r["transport"]["C"]
        self.assertEqual((t["terminal"], t["stop_reason"]), ("error", "error"))
        self.assertTrue(t["upstream_cancelled"])  # the runtime request is cancelled, not left running
        self.assertIn("repetition guard", t["error"])
        self.assertEqual(t["content_types"], [])  # the repeated reply is not kept for replay
        self.assertEqual(len(t["recorded"]), 1)
        self.assertEqual(set(t["recorded"][0]) - {"channel", "words", "distinct_ratio", "window_words", "shingle_words",
                                                  "threshold", "sustain_checks"}, set())  # scalars only

    def test_d_repeated_reasoning_is_stopped(self):
        d = self.r["direct"]["D_reasoning_loop"]
        self.assertTrue(d["tripped"])
        self.assertEqual(d["trip"]["channel"], "reasoning")
        t = self.r["transport"]["D"]
        self.assertEqual(t["terminal"], "error")
        self.assertTrue(t["upstream_cancelled"])
        self.assertNotIn("thinking", t["content_types"])  # the loop is never replayed

    def test_e_tool_call_json_is_never_truncated(self):
        for key in ("E", "E2"):
            t = self.r["transport"][key]
            self.assertEqual((t["terminal"], t["stop_reason"]), ("done", "toolUse"), key)
            self.assertEqual(len(t["tool_calls"]), 1, key)
            self.assertFalse(t["upstream_cancelled"], key)
            self.assertTrue(self.r["e_arguments_exact"][key], key)  # byte-identical arguments

    def test_a_stop_during_reasoning_leaves_no_partial_tool_call(self):
        t = self.r["transport"]["D_then_tool"]
        self.assertEqual(t["terminal"], "error")
        self.assertEqual(t["tool_calls"], [])

    def test_every_request_carries_the_agent_limits(self):
        for key, t in self.r["transport"].items():
            self.assertEqual(t["request"], {"max_tokens": 32768, "thinking_token_budget": 24576}, key)


if __name__ == "__main__":
    unittest.main()
