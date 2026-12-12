"""M11 Burst feasibility tooling, model-free: the copied-span analysis finds exactly the runs a lookup could verify
(and nothing shorter than its 3-token minimum), counts replace and write calls once per call id from a synthetic ACP
log, never needs the model or Splash; the edit-economics fixtures are deterministic with exactly one target line, and
an edit applies only where old_string occurs once. M11 built no experimental runtime: nothing listens on an experiment
port and the canonical runtime keeps its pinned hashes."""
import gzip
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import catalog  # noqa: E402
from dsq4.paths import CODE  # noqa: E402

BURST = CODE / "scripts/validate/burst"


def load(name):
    spec = importlib.util.spec_from_file_location("m11_" + name, BURST / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


corpus = load("edit_corpus")
economics = load("edit_economics")


class WordTokenizer:
    """Whitespace tokens with stable ids, standing in for Qwen4's tokenizer."""

    def __init__(self):
        self.vocab = {}

    def encode(self, text, add_special_tokens=False):
        ids = [self.vocab.setdefault(word, len(self.vocab)) for word in text.split()]
        return type("Encoding", (), {"ids": ids})()


class CopiedRunTests(unittest.TestCase):
    def test_runs_are_longest_greedy_matches_of_at_least_three(self):
        ctx = corpus.Context()
        ctx.extend([1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(ctx.runs([2, 3, 4, 5, 9, 9, 6, 7, 8]), [(0, 4), (6, 3)])
        self.assertEqual(ctx.runs([1, 2, 9, 7, 8]), [])  # two-token matches are not runs
        self.assertEqual(ctx.runs([]), [])

    def test_context_growth_is_indexed_across_extends(self):
        ctx = corpus.Context()
        ctx.extend([10, 11])
        ctx.extend([12, 13])
        self.assertEqual(ctx.runs([10, 11, 12, 13]), [(0, 4)])

    def test_synthetic_log_counts_each_call_once_and_stores_no_text(self):
        tool_result = "def area ( r ) : return 3.14 * r * r"
        lines = [
            {"sent": {"method": "session/prompt", "params": {"prompt": [{"type": "text", "text": "fix area please"}]}}},
            {"received": {"params": {"update": {"sessionUpdate": "tool_call", "toolCallId": "c1", "rawInput": {"path": "a.py"}}}}},
            {"received": {"params": {"update": {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "completed",
                                                "rawOutput": {"content": [{"type": "text", "text": tool_result}]}}}}},
            {"received": {"params": {"update": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "use math pi"}}}}},
            {"received": {"params": {"update": {"sessionUpdate": "tool_call", "toolCallId": "c2", "rawInput": {}}}}},
            {"received": {"params": {"update": {"sessionUpdate": "tool_call_update", "toolCallId": "c2",
                                                "rawInput": {"path": "a.py", "old_string": "return 3.14 * r * r", "new_string": "return math.pi * r * r"}}}}},
            {"received": {"params": {"update": {"sessionUpdate": "tool_call_update", "toolCallId": "c2", "status": "completed",
                                                "rawOutput": {"content": [{"type": "text", "text": "ok"}]}}}}},
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "acp-events.jsonl.gz"
            with gzip.open(path, "wt") as stream:
                stream.write("\n".join(json.dumps(line) for line in lines) + "\n")
            stats = corpus.new_stats()
            corpus.replay(path, WordTokenizer(), stats)
            stats["sessions"] += 1
            result = corpus.summarize(stats)
        self.assertEqual((result["replace_calls"], result["write_calls"]), (1, 0))
        self.assertEqual(result["segments"]["old_string"]["copied_share"], 1.0)  # copied whole from the read result
        self.assertEqual(result["new_string_share_copied_from_old_string"], 0.667)  # "* r * r": 4 of its 6 tokens
        self.assertNotIn("math", json.dumps(result))  # counts and lengths only


class EconomicsFixtureTests(unittest.TestCase):
    def test_fixtures_are_deterministic_with_one_target_line(self):
        sizes = {name: len(text.splitlines()) for name, text in economics.FILES.items()}
        self.assertTrue(90 <= sizes["small"] <= 110 and 280 <= sizes["medium"] <= 320 and 780 <= sizes["large"] <= 830)
        for text in economics.FILES.values():
            self.assertEqual(text.count("RETRY_LIMIT = 3"), 1)
        self.assertEqual(economics.module(13, 1), economics.FILES["small"])

    def test_edit_applies_only_to_a_unique_old_string(self):
        text = "a = 1\nb = 2\nb = 2\n"
        self.assertEqual(economics.apply(text, "edit", {"old_string": "a = 1", "new_string": "a = 5"}), "a = 5\nb = 2\nb = 2\n")
        self.assertIsNone(economics.apply(text, "edit", {"old_string": "b = 2", "new_string": "b = 3"}))
        self.assertIsNone(economics.apply(text, "edit", {"old_string": "", "new_string": "x"}))
        self.assertEqual(economics.apply(text, "write", {"content": "z\n"}), "z\n")

    def test_requests_carry_the_agent_limits(self):
        self.assertEqual((economics.LOW["max_completion_tokens"], economics.LOW["thinking_token_budget"]), (32768, 24576))
        self.assertEqual(economics.BASE, "http://127.0.0.1:8130")


class NoExperimentRuntimeTests(unittest.TestCase):
    def test_no_experiment_port_or_runtime_in_the_product(self):
        ports = {m["port"] for m in catalog.models().values()}
        self.assertEqual(ports, {8130, 8131, 8132})  # qwen4, qwen4-abliterated (M17) and qwen4-swift (M18); never an experiment's
        self.assertFalse(any("burst" in str(p).lower() for p in (CODE / "config").rglob("*.json")))
        runtimes = json.loads((CODE / "config/runtimes.json").read_text())
        self.assertNotIn("burst", json.dumps(runtimes).lower())


if __name__ == "__main__":
    unittest.main()
