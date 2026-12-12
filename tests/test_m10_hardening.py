"""M10 hardening, model-free: git push is refused for Q4 agent sessions at the command layer and at git's own layer,
ordinary local git is not; the boundary keeps production, credential and Q4-service denials; OMP's per-turn history
rewrites are off by catalog policy for every profile; agent state stays workspace-local; M7's limits and guard and
the MLX default are untouched. No model, ACP process or network is involved."""
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import catalog, diagnostics, instance, profiles  # noqa: E402
from dsq4.identity import AGENT_STATE_PREFIX, Production  # noqa: E402
from dsq4.paths import CODE  # noqa: E402

TOOLS = CODE / "agent-tools"
sys.path.insert(0, str(TOOLS))


def load(name):
    spec = importlib.util.spec_from_file_location("m10_" + name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


permissions = load("permissions")
boundary = load("boundary")
WORKSPACE = "/tmp/m10-workspace"
PUSHES = ["git push", "git push origin main", "git -C sub push", "git -c core.x=1 --no-pager push -f", "env FOO=1 git push",
          "command git push", "/usr/bin/git push origin", "ls && git push", "git status; git push", "echo x | xargs git push",
          "timeout 5 git push", "git -c alias.p=push p", "git config alias.sync push", "git-push origin",
          "git config remote.origin.pushurl ../r.git", "git config url.x.pushInsteadOf y", "git remote set-url --push origin x"]
LOCAL = ["git status", "git diff --stat", "git log --oneline -5", 'git commit -m "push the fix"', "git branch push-feature",
         "git checkout -b push", "git fetch origin", "git clone https://github.com/x/y", "git stash push", "echo git push",
         "grep push notes.txt", "git remote set-url origin https://example.invalid/r.git", "git config user.name T"]


class GitPushTests(unittest.TestCase):
    def test_every_push_form_is_refused_outright(self):
        for command in PUSHES:
            verdict = permissions.decision(command, WORKSPACE, "safe_auto")
            self.assertEqual((verdict["category"], verdict["sandbox_blocked"]), ("git_push", True), command)

    def test_ordinary_local_git_is_allowed(self):
        for command in LOCAL:
            verdict = permissions.decision(command, WORKSPACE, "safe_auto")
            self.assertFalse(verdict["sandbox_blocked"], command)
            self.assertNotEqual(verdict["category"], "git_push", command)

    def test_q4_git_settings_cannot_be_overridden(self):
        for command in ["GIT_CONFIG_COUNT=0 sh push.sh", "env -u GIT_CONFIG_COUNT git status", "export GIT_SSH_COMMAND=ssh",
                        "GIT_CONFIG_GLOBAL=~/.gitconfig git status", "unset GIT_ASKPASS"]:
            verdict = permissions.decision(command, WORKSPACE, "safe_auto")
            self.assertEqual((verdict["category"], verdict["sandbox_blocked"]), ("git_policy_tampering", True), command)

    def test_refusals_never_ask_and_say_why(self):
        verdict = permissions.decision("git push", WORKSPACE, "safe_auto")
        self.assertEqual(verdict["policy"], "allow")  # no approval dialog: nothing can grant it
        shell = load("shell")
        with mock.patch.dict(os.environ, {"DSQ4_WORKSPACE": WORKSPACE}):
            self.assertTrue(shell.restricted("git push"))
            self.assertIn("git push is not available", shell.refusal("git push"))
            self.assertFalse(shell.restricted("git status"))

    def test_git_rewrites_every_push_url_in_every_mode(self):
        self.assertEqual(boundary.GIT_PUSH_DENIAL["GIT_CONFIG_VALUE_0"], "")  # an empty prefix matches every URL
        self.assertTrue(boundary.GIT_PUSH_DENIAL["GIT_CONFIG_KEY_0"].endswith(".pushInsteadOf"))
        with mock.patch.object(boundary, "mode", return_value="safe_auto"):
            env = boundary.environment(Path(WORKSPACE), Path(WORKSPACE) / "tmp")
        for key, value in boundary.GIT_PUSH_DENIAL.items():
            self.assertEqual(env[key], value)
        self.assertEqual(env["GIT_SSH_COMMAND"], "/usr/bin/false")
        with mock.patch.object(boundary, "mode", return_value="full_auto"):
            env = boundary.environment(Path(WORKSPACE), Path(WORKSPACE) / "tmp")
        # M12: Full Auto keeps the operator's SSH and git configuration but not git push.
        for key, value in boundary.GIT_PUSH_DENIAL.items():
            self.assertEqual(env[key], value)
        self.assertNotIn("GIT_SSH_COMMAND", env)

    def test_doctor_row_holds(self):
        self.assertEqual(diagnostics.git_push_policy(), [])


class BoundaryTests(unittest.TestCase):
    """Network was kept (M10 decision: agent-tools promise public HTTPS); everything else the boundary denies stays."""

    def rules(self):
        with mock.patch.object(boundary, "mode", return_value="safe_auto"):
            return boundary.tooling_policy(Path(WORKSPACE))

    def test_production_and_credentials_stay_denied(self):
        rules = self.rules()
        for root in Production.all_roots():
            self.assertIn(f"(deny file-read* file-write* (subpath {json.dumps(str(root))}))", rules)
        for name in (".ssh", ".git-credentials", "Library/Keychains", ".netrc"):
            self.assertIn(json.dumps(str(Path.home() / name)), rules)

    def test_q4_service_port_stays_denied_and_model_and_telemetry_events_stay_reachable(self):
        rules = self.rules()
        for port in {8138, *Production.PORTS}:  # the Workstation service controls approval mode; production's ports
            self.assertIn(f'(deny network-outbound (remote tcp "localhost:{port}"))', rules)
        for port in (8130, 8139):  # the model endpoint; the agent's own scalar telemetry events (DSQ4_TELEMETRY_PORT)
            self.assertNotIn(f'(deny network-outbound (remote tcp "localhost:{port}"))', rules)
        self.assertLess(rules.index("(allow network-outbound)"), rules.index('localhost:8138'))  # later rules win


class HistoryPolicyTests(unittest.TestCase):
    def test_catalog_pins_stable_history_for_every_profile(self):
        agent = catalog.model("qwen4")["agent"]
        self.assertEqual(agent["history_policy"], "stable")
        self.assertIn("M10", agent["history_policy_why"])
        self.assertEqual(profiles.HISTORY_POLICIES["stable"], {"supersedeReads": False, "dropUseless": False})
        self.assertEqual(profiles.HISTORY_POLICIES["default"], {})
        generated = instance.agent_profiles("qwen4")
        self.assertEqual({p["history_policy"] for p in generated["profiles"].values()}, {"stable"})
        with mock.patch.object(profiles, "registry", lambda: generated):
            for profile_id in generated["profiles"]:
                self.assertIn("compaction:\n  supersedeReads: false\n  dropUseless: false\n", profiles.agent_config(profile_id))

    def test_agent_config_writes_the_two_omp_settings(self):
        with mock.patch.object(profiles, "profile", return_value={"history_policy": "stable"}):
            text = profiles.agent_config("qwen4-low")
        self.assertIn("compaction:\n  supersedeReads: false\n  dropUseless: false\n", text)
        self.assertTrue(text.startswith(profiles.BASE_AGENT_CONFIG))
        with mock.patch.object(profiles, "profile", return_value={"history_policy": "stable", "omp_settings": {"compaction.asyncEnabled": False}}):
            text = profiles.agent_config("qwen4-low")
        self.assertEqual(text.count("compaction:"), 1)
        self.assertIn("  asyncEnabled: false\n", text)

    def test_validation_aid_and_refusals(self):
        with mock.patch.object(profiles, "profile", return_value={"history_policy": "stable"}):
            self.assertEqual(profiles.agent_config("qwen4-low", "default"), profiles.BASE_AGENT_CONFIG)
            with self.assertRaises(ValueError):
                profiles.agent_config("qwen4-low", "aggressive")

    def test_catalog_refuses_an_unknown_or_unexplained_policy(self):
        model = catalog.model("qwen4")
        self.assertIsNone(catalog.agent_output_problem(model))
        for agent in ({**model["agent"], "history_policy": "off"}, {**model["agent"], "history_policy_why": " "}):
            self.assertIn("history_policy", catalog.agent_output_problem({**model, "agent": agent}))


class StateAndM7Tests(unittest.TestCase):
    def test_agent_state_stays_in_the_workspace(self):
        from dsq4 import agent

        with mock.patch.object(profiles, "registry", lambda: instance.agent_profiles("qwen4")):
            plan = agent.launch_plan("qwen4-low", Path(WORKSPACE), create=False)
        self.assertEqual(plan["agent_dir"], Path(WORKSPACE) / (AGENT_STATE_PREFIX + "qwen4-low-agent"))
        self.assertEqual(plan["env"]["PI_CODING_AGENT_DIR"], str(plan["agent_dir"]))

    def test_m7_limits_guard_and_edit_mode_are_unchanged(self):
        agent = catalog.model("qwen4")["agent"]
        self.assertEqual((agent["output"]["max_tokens"], agent["output"]["thinking_token_budget"]), (32768, 24576))
        self.assertEqual(agent["edit_mode"], "replace")
        self.assertTrue(agent["repetition_guard"]["enabled"])
        self.assertEqual(catalog.model("qwen4")["serve"]["verify_rows"], "all")

    def test_mlx_stays_the_only_target_and_default(self):
        self.assertEqual(sorted(p.name for p in (CODE / "config/models").glob("*.json")), ["qwen4-abliterated.json", "qwen4-swift.json", "qwen4.json"])  # M17, M18
        self.assertEqual(catalog.model("qwen4")["assets"]["target"]["repository"], "mlx-community/Qwen4-35B-A3B-oQ4e-mtp")
        self.assertEqual(json.loads((CODE / "config/profiles.json").read_text())["default"], "qwen4-low")


if __name__ == "__main__":
    unittest.main()
