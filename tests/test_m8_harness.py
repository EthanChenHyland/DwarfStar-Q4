"""M8 harness-experiment machinery, model-free: the Q4-local OpenCode stays Q4-owned and local-only, production roots
are hard-denied in both OpenCode's policy and the Seatbelt profile, no global OpenCode state is used, and the temporary
Zed entry changes nothing else in the Zed settings. No OpenCode process, model or network is involved."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4.identity import Production  # noqa: E402
from dsq4.paths import CODE  # noqa: E402

HARNESS = CODE / "scripts/validate/harness"


def load(name):
    spec = importlib.util.spec_from_file_location("m8_" + name, HARNESS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


opencode = load("opencode_q4")
zed = load("zed_experiment")
Q4_ROOT = Path.home() / "AI/DwarfStar-Q4"


class OwnershipTests(unittest.TestCase):
    def test_install_and_every_state_path_are_q4_owned(self):
        paths = [opencode.TOOLS, opencode.INSTALL, opencode.BINARY, opencode.EXPERIMENT, opencode.HOME, opencode.TMP,
                 opencode.CONFIG_FILE, *opencode.XDG.values()]
        for path in paths:
            self.assertTrue(str(path).startswith(str(Q4_ROOT) + "/"), path)
        self.assertEqual(opencode.VERSION, "2.4.5")

    def test_environment_redirects_home_and_xdg_and_inherits_nothing(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test", "ANTHROPIC_API_KEY": "x", "HTTPS_PROXY": "http://proxy:1"}):
            env = opencode.environment()
        self.assertEqual(env["HOME"], str(opencode.HOME))
        self.assertNotEqual(env["HOME"], str(Path.home()))
        for key, value in opencode.XDG.items():
            self.assertEqual(env[key], str(value))
        self.assertEqual(env["TMPDIR"], str(opencode.TMP))
        for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "HTTPS_PROXY"):
            self.assertNotIn(key, env)
        for switch in ("OPENCODE_DISABLE_AUTOUPDATE", "OPENCODE_DISABLE_MODELS_FETCH", "OPENCODE_DISABLE_FREE_MODELS",
                       "OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_PROJECT_CONFIG"):
            self.assertEqual(env[switch], "1")

    def test_global_opencode_locations_are_never_named(self):
        text = json.dumps({"env": opencode.environment(), "config": opencode.config()})
        for global_path in (".config/opencode", ".local/share/opencode", ".cache/opencode", ".local/state/opencode"):
            self.assertNotIn(str(Path.home() / global_path), text)


class ProviderTests(unittest.TestCase):
    def test_only_the_local_splash_provider_is_usable(self):
        config = opencode.config()
        self.assertEqual(list(config["providers"]), ["dsq4-local"])
        self.assertEqual(config["providers"]["dsq4-local"]["settings"]["baseURL"], "http://127.0.0.1:8130/v1")
        self.assertEqual(config["model"], "dsq4-local/qwen4-35b-a3b")
        policies = config["policies"]
        self.assertEqual(policies[0], {"action": "provider.use", "resource": "*", "effect": "deny"})
        allowed = [p["resource"] for p in policies if p["action"] == "provider.use" and p["effect"] == "allow"]
        self.assertEqual(allowed, ["dsq4-local"])
        self.assertEqual(config["update"], "disable")

    def test_endpoint_override_must_stay_on_loopback(self):
        for bad in ("https://api.openai.com/v1", "http://example.com:8130/v1", "http://127.0.0.1:8130"):
            with mock.patch.dict(os.environ, {"DSQ4_M8_BASE_URL": bad}), self.assertRaises(SystemExit):
                opencode.base_url()
        with mock.patch.dict(os.environ, {"DSQ4_M8_BASE_URL": "http://127.0.0.1:8131/v1"}):
            self.assertEqual(opencode.base_url(), "http://127.0.0.1:8131/v1")

    def test_model_settings_match_the_low_agent_profile(self):
        from dsq4 import catalog

        agent = catalog.model("qwen4")["agent"]["output"]
        model = opencode.config()["providers"]["dsq4-local"]["models"]["qwen4-35b-a3b"]
        self.assertEqual(model["limit"], {"context": 131072, "output": agent["max_tokens"]})
        self.assertEqual(model["body"]["thinking_token_budget"], agent["thinking_token_budget"])
        self.assertEqual(model["body"]["reasoning_effort"], "low")
        self.assertEqual(model["body"]["chat_template_kwargs"], {"enable_thinking": True, "reasoning_effort": "low"})
        self.assertIn("image", model["capabilities"]["input"])


class PolicyTests(unittest.TestCase):
    def test_hard_denies_cover_network_tools_subagents_and_git_push(self):
        config = opencode.config()
        denied = {p["resource"] for p in config["policies"] if p["action"] == "tool.use" and p["effect"] == "deny"}
        for resource in ("webfetch:*", "websearch:*", "generate_image:*", "subagent:*", "execute:*", "browser:*",
                         "external_directory:*", "shell:git push *"):
            self.assertIn(resource, denied)
        for action in ("mcp.use", "skill.use", "websearch.use", "integration.connect"):
            self.assertIn({"action": action, "resource": "*", "effect": "deny"}, config["policies"])
        permissions = config["permissions"]
        self.assertEqual(permissions[0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertIn({"action": "external_directory", "resource": "*", "effect": "deny"}, permissions)
        self.assertEqual(permissions[-1], {"action": "shell", "resource": "git push *", "effect": "deny"})
        self.assertTrue(config["agents"]["title"]["disabled"])

    def test_production_roots_are_denied_in_policy_and_seatbelt(self):
        config = opencode.config()
        denied = {p["resource"] for p in config["policies"] if p["action"] == "tool.use" and p["effect"] == "deny"}
        roots = [str(path) for path in Production.all_roots()]
        self.assertTrue(roots)
        for root in roots:
            self.assertIn(f"read:{root}/*", denied)
            self.assertIn(f"edit:{root}/*", denied)
        with tempfile.TemporaryDirectory() as workspace:
            rules = opencode.sandbox_rules(Path(workspace))
        tail = rules[rules.rindex("(allow file-write* (subpath " + json.dumps(str(opencode.EXPERIMENT))):]
        for root in roots:
            self.assertIn("(deny file-read* file-write* (subpath " + json.dumps(root) + "))", tail)
        self.assertNotIn("(allow network-outbound)\n", rules)
        self.assertIn('(allow network-outbound (remote ip "localhost:*"))', rules)
        self.assertIn('(deny network-outbound (remote tcp "localhost:8138"))', rules)


class ZedEntryTests(unittest.TestCase):
    def test_add_and_remove_keep_every_other_entry(self):
        servers = {"DwarfStar Cyber LOW": {"type": "custom", "command": "/x/dwarfstar-acp", "args": ["--profile", "cyber-low"]},
                   "Q4 · Qwen4-35B-A3B LOW": {"type": "custom", "command": "/x/dsq4-acp", "args": ["--profile", "qwen4-low"],
                                               "env": {}, "default_config_options": {"thinking": "low"}}}
        document = {"theme": "One Dark", "agent_servers": servers, "buffer_font_size": 14}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(zed, "BACKUPS", Path(folder) / "backups"):
            settings = Path(folder) / "settings.json"
            settings.write_text(json.dumps(document))
            zed.add(settings)
            after = json.loads(settings.read_text())
            self.assertEqual({k: v for k, v in after["agent_servers"].items() if k != zed.NAME}, servers)
            self.assertEqual(after["agent_servers"][zed.NAME], zed.entry())
            self.assertEqual({k: v for k, v in after.items() if k != "agent_servers"}, {"theme": "One Dark", "buffer_font_size": 14})
            zed.remove(settings)
            self.assertEqual(json.loads(settings.read_text()), document)

    def test_entry_launches_only_the_q4_local_opencode(self):
        entry = zed.entry()
        self.assertTrue(zed.NAME.startswith("Q4 EXP · "))
        self.assertFalse(zed.NAME.startswith(Production.ZED_PREFIX))
        self.assertEqual(entry["args"][-2:], [str(HARNESS / "opencode_q4.py"), "acp"])


if __name__ == "__main__":
    unittest.main()
