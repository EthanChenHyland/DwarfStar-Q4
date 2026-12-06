"""M3 fidelity, repeatable: Qwen4 prompt tokens, Splash's tool-call parsing, prefix-reuse arithmetic, the agent's
effective configuration and the preflight's model-asset check.

None of these loads the 30 GB model. Checks that need Q4's installed pieces run only where they exist and are skipped
otherwise: the official reference encoder (Q4's tokenizer environment and the pinned Qwen reference files), and Splash's
own code (the packaged runtime and its prepared tokenizer). Each runs in its own interpreter with -I -B, so nothing is
written into the runtime or the reference.
"""
import json
import os
import pwd
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DSQ4_MODEL", "qwen4")

from dsq4 import catalog, identity, preflight  # noqa: E402
from dsq4.server_metrics import expected_reuse  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIDELITY = ROOT / "scripts/validate/fidelity"
FIXTURE = json.loads((ROOT / "tests/fixtures/qwen4-prompt-tokens.json").read_text())
CASES = json.loads((FIDELITY / "cases.json").read_text())
# Q4's installed pieces, at its default roots (tests otherwise run against temporary roots); only read, never written.
INSTALLED = identity.default_roots(Path(pwd.getpwuid(os.getuid()).pw_dir))
TOKENIZER_PYTHON = INSTALLED["assets"] / "Tools/tokenizer-venv/bin/python"
REFERENCE = INSTALLED["assets"] / "Sources/qwen4-reference/Qwen--Qwen4-35B-A3B@849378c8db0d4537b7c6731738147378729d8920"


def splash_runtime():
    """The installed packaged runtime and the tokenizer Splash prepared for Qwen4, or None."""
    pin = catalog.runtime_pin("qwen4")
    runtime = INSTALLED["assets"] / "Runtimes" / pin["id"]
    python = runtime / "python/bin/python3"
    models = INSTALLED["data"] / "runtime/splash-data/models/.resolved"
    prepared = sorted(p.parent.parent for p in models.glob("*/tokenizer/tokenizer_config.json")) if models.is_dir() else []
    if python.is_file() and prepared:
        return runtime, python, prepared[0]
    return None


def run_isolated(python, script, *args, cwd=None):
    with tempfile.TemporaryDirectory(prefix="dsq4-fidelity-") as folder:
        out = Path(folder) / "out.json"
        env = {"PATH": "/usr/bin:/bin", "HOME": folder, "LANG": "en_US.UTF-8", "HF_HUB_OFFLINE": "1", "TMPDIR": folder}
        result = subprocess.run([str(python), "-I", "-B", str(script), *map(str, args), str(out)], env=env, cwd=cwd or folder,
                                capture_output=True, text=True, timeout=300)
        if result.returncode not in (0, 1) or not out.exists():
            raise AssertionError(f"{script.name} failed: {result.stderr[-2000:]}")
        return json.loads(out.read_text())


class PromptTokenFixture(unittest.TestCase):
    def test_fixture_covers_every_case(self):
        self.assertEqual(set(FIXTURE["cases"]), {case["id"] for case in CASES["cases"]})
        self.assertTrue(all(isinstance(t, int) for tokens in FIXTURE["cases"].values() for t in tokens))

    def test_control_looking_text_stays_text(self):
        # literal_control_text writes <tool_call>, <|im_end|>, <|im_start|>, </tool_call> and <think> as plain text in
        # the user message, a tool argument and a tool result. The only control tokens may be the template's framing:
        # system (with the tool declaration's <tool_call> example), user, the assistant's call, the tool turn, and
        # the generation prompt.
        start, end, think, think_end, call, call_end = 248045, 248046, 248068, 248069, 248058, 248059
        control = {start, end, think, think_end, call, call_end}
        framing = [start, call, call_end, end, start, end, start, think, think_end, call, call_end, end, start, end, start, think]
        self.assertEqual([t for t in FIXTURE["cases"]["literal_control_text"] if t in control], framing)

    @unittest.skipUnless(TOKENIZER_PYTHON.is_file() and (REFERENCE / "tiktoken.model").is_file(), "Q4 tokenizer environment not installed")
    def test_official_reference_encoder_matches_fixture(self):
        result = run_isolated(TOKENIZER_PYTHON, FIDELITY / "reference_tokens.py")
        for case_id, tokens in FIXTURE["cases"].items():
            with self.subTest(case=case_id):
                self.assertNotIn("error", result["cases"][case_id])
                self.assertEqual(result["cases"][case_id]["tokens"], tokens)

    @unittest.skipUnless(splash_runtime(), "Splash runtime or its prepared Qwen4 tokenizer not installed")
    def test_splash_generation_path_matches_fixture(self):
        runtime, python, prepared = splash_runtime()
        result = run_isolated(python, FIDELITY / "splash_tokens.py", runtime, prepared, cwd=runtime)
        for case_id, tokens in FIXTURE["cases"].items():
            with self.subTest(case=case_id):
                self.assertNotIn("error", result["cases"][case_id])
                self.assertEqual(result["cases"][case_id]["tokens"], tokens)


class ToolCallParsing(unittest.TestCase):
    @unittest.skipUnless(splash_runtime(), "Splash runtime or its prepared Qwen4 tokenizer not installed")
    def test_splash_parses_rendered_calls_back_byte_exact(self):
        runtime, python, prepared = splash_runtime()
        result = run_isolated(python, FIDELITY / "splash_tool_parse.py", runtime, prepared, cwd=runtime)
        for name, case in result["cases"].items():
            with self.subTest(case=name):
                self.assertTrue(case["ok"], case)
        self.assertIn("argument_stress", result["cases"])


class PrefixReuse(unittest.TestCase):
    def test_m2_follow_up(self):
        self.assertEqual(expected_reuse(45, 44), 64)  # 89 tokens, 64 resumed

    def test_stop_token_is_not_kept(self):
        self.assertEqual(expected_reuse(2507, 85), 2560)  # 2592 is a whole page, but only 2591 tokens are kept

    def test_measured_agent_session(self):
        # (prompt, output) of each request, then the cached tokens Splash reported for the next one (M3 agent session)
        session = [(2507, 85), (4560, 86), (4756, 81), (5228, 233), (5575, 77), (5949, 222), (6247, 72), (6484, 105)]
        cached_next = [2560, 4640, 4832, 5440, 5632, 6144, 6304, 6560]
        self.assertEqual([expected_reuse(p, o) for p, o in session], cached_next)

    def test_rewritten_history_resumes_before_the_change(self):
        # The follow-up turn's agent elided an old read result that began at token ~4837
        self.assertEqual(expected_reuse(6775, 150, common_prefix=4837), 4832)

    def test_nothing_before_the_first_page(self):
        self.assertEqual(expected_reuse(20, 5), 0)
        self.assertEqual(expected_reuse(0, 0), 0)


class AgentConfiguration(unittest.TestCase):
    def test_effective_agent_configuration_is_q4_only(self):
        """The launcher's own plan (launch_plan, create=False) for a generated instance in fresh temporary roots."""
        code = ("import json, sys; from pathlib import Path; from dsq4 import instance; instance.generate('qwen4'); "
                f"sys.path.insert(0, {str(ROOT / 'scripts/validate')!r}); from agent_config_audit import audit; "
                "print(json.dumps(audit(Path(sys.argv[1]).resolve())))")
        with tempfile.TemporaryDirectory(prefix="dsq4-agent-audit-") as folder:
            scratch = Path(folder)
            roots = {name: scratch / name for name in ("assets", "data", "cache", "logs", "home", "workspace")}
            for path in roots.values():
                path.mkdir()
            env = {"PATH": "/usr/bin:/bin", "HOME": str(roots["home"]), "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1",
                   "DSQ4_IGNORE_LOCAL_OVERRIDES": "1", "DSQ4_MODEL": "qwen4", "DSQ4_ASSETS": str(roots["assets"]),
                   "DSQ4_DATA": str(roots["data"]), "DSQ4_CACHE": str(roots["cache"]), "DSQ4_LOGS": str(roots["logs"])}
            result = subprocess.run([sys.executable, "-B", "-c", code, str(roots["workspace"])], env=env, cwd=folder,
                                    capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr[-2000:])
            self.assertEqual(sorted(p.name for p in roots["workspace"].iterdir()), [], "the audit must not create agent state")
        audit = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual([k for k, v in audit["checks"].items() if v is False], [])
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["effective"]["endpoint"], "http://127.0.0.1:8130/v1")
        self.assertEqual(audit["effective"]["model"], "dsq4-local/qwen4-35b-a3b")


class PreflightModelAssets(unittest.TestCase):
    def test_file_and_completed_directory_assets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "weights.gguf").write_bytes(b"x")
            complete, partial = root / "target", root / "draft"
            complete.mkdir()
            partial.mkdir()
            (complete / "DSQ4-COMPLETE.json").write_text("{}")
            self.assertTrue(preflight.model_assets_present({"a": str(root / "weights.gguf"), "b": str(complete)}))
            self.assertFalse(preflight.model_assets_present({"a": str(complete), "b": str(partial)}))
            self.assertFalse(preflight.model_assets_present({"a": str(root / "missing")}))
            self.assertFalse(preflight.model_assets_present({}))


if __name__ == "__main__":
    unittest.main()
