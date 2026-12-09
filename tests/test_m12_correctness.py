"""M12 agent correctness, model-free: Python's // and other slash punctuation in here-document bodies are no longer
read as outside paths while real outside, production, credential and symlink escapes stay refused; a whole-file
write keeps an existing file's single final newline (and changes nothing else); git push is refused in every
approval mode, Full Auto included, with local git unchanged; replace and the stable history policy stay pinned.
No model, ACP process or network is involved."""
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import catalog, diagnostics  # noqa: E402
from dsq4.identity import Production  # noqa: E402
from dsq4.paths import CODE  # noqa: E402

TOOLS = CODE / "agent-tools"
sys.path.insert(0, str(TOOLS))
BUN = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
MODES = ("safe_auto", "ask", "full_auto")


def load(name):
    spec = importlib.util.spec_from_file_location("m12_" + name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


permissions = load("permissions")
boundary = load("boundary")

ALLOWED = [
    "python -c 'print(7 // 2)'",
    "python3 - <<'PY'\nsub = 125\ndisc = sub * 5 // 100\nprint(sub - disc)\nPY",  # the M10 refusal
    "python3 - <<'PY'\nx = 9\nx //= 2\nprint(x / 2, x // 2)\nPY",
    "python3 - <<PY\nprint(10 / 4)\nPY",
    "node - <<'JS'\n// a comment\nconst r = /foo\\/bar/g;\nconsole.log('a/b'.split(/\\//));\nJS",
    "cat > main.c <<'C'\n/* block comment */\nint half(int x) { return x / 2; } // trailing\nC",
    "cat > data.json <<'EOF'\n{\"path\": \"a//b\", \"url\": \"https://example.com/x\", \"ratio\": \"3 / 4\"}\nEOF",
    "python3 -c 'import re; print(re.sub(r\"a/b\", \"c\", \"a/b//d\"))'",
    "curl -s https://example.com/a//b",
    "python3 -c \"print('https://example.com/x//y')\"",
    "awk '{print $1 / 2}' numbers.txt",
    "cat src/stats.py && python3 -m unittest discover -s tests -q",
    "grep -rn '// TODO' src",
    "sed -e /^#/d -e /foo/d settings.txt",
    "echo '7 // 2 = 3' >> notes.md",
]


class PathClassificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name).resolve()
        cls.workspace = cls.root / "workspace"
        outside = cls.root / "outside"
        cls.workspace.mkdir()
        outside.mkdir()
        (outside / "secret.txt").write_text("x\n")
        (cls.workspace / "link").symlink_to(outside)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def verdict(self, command):
        return permissions.decision(command, str(self.workspace), "safe_auto")

    def test_slash_punctuation_is_not_an_outside_path(self):
        for command in ALLOWED:
            verdict = self.verdict(command)
            self.assertNotEqual(verdict["category"], "outside_workspace_path", command)
            self.assertFalse(verdict["sandbox_blocked"], command)

    def test_workspace_paths_stay_allowed(self):
        inside = self.workspace / "src" / "stats.py"
        self.assertFalse(self.verdict(f"cat {inside}")["sandbox_blocked"])
        self.assertFalse(self.verdict(f"python3 - <<'PY'\nprint(open( '{inside}' ).read())\nPY")["sandbox_blocked"])

    def test_outside_paths_stay_denied(self):
        home = Path.home()
        denied = [
            f"cat {home / 'Documents' / 'notes.txt'}", "cat ../../escape", "cd .. && ls", "ls ~", "ls /", "ls //",
            "rm -rf /", "rm -rf //", f"cp a.txt {home}/", "cat /usr/share/dict/words", "cat //Users",
            f"python3 - <<'PY'\nimport shutil\nshutil.rmtree( '{home / 'Documents'}' )\nPY",
            f"python3 - <<'PY'\nprint( //{str(home)[1:]}/Documents )\nPY",
            "python3 - <<'PY'\nopen( '../../escape' )\nPY",
            "python3 - <<'PY'\nprint( /../etc )\nPY",
            "bash <<'SH'\nls /\nSH", "cat <<'SH' | sh\nrm -rf /\nSH", "zsh <<SH\ncd ..\nSH",
            "python3 - <<'PY'\nprint(7 // 2)",  # unterminated: stays command text
            f"cat {self.workspace / 'link' / 'secret.txt'}",  # a symlink out of the workspace
        ]
        for command in denied:
            verdict = self.verdict(command)
            self.assertEqual((verdict["category"], verdict["sandbox_blocked"]), ("outside_workspace_path", True), command)

    def test_production_and_sensitive_paths_stay_denied(self):
        for root in Production.all_roots():
            for command in (f"ls {root}", f"python3 - <<'PY'\nprint( '{root}' )\nPY"):
                self.assertTrue(self.verdict(command)["sandbox_blocked"], command)
        for command in ["cat ~/.ssh/id_ed25519", "ls ~/.aws", "cat ~/.netrc", "cat ~/.git-credentials",
                        "python3 - <<'PY'\nprint(open(os.path.expanduser('~/.ssh/config')).read())\nPY", "security find-generic-password"]:
            verdict = self.verdict(command)
            self.assertEqual((verdict["category"], verdict["sandbox_blocked"]), ("credentials_or_security", True), command)

    def test_heredoc_split(self):
        command, bodies = permissions.heredocs("python3 - <<'PY' > out.txt\nprint(7 // 2)\nPY\nls")
        self.assertEqual(command, "python3 - <<'PY' > out.txt\nPY\nls")
        self.assertEqual(bodies, ["print(7 // 2)"])
        self.assertEqual(permissions.heredocs("bash <<SH\nls /\nSH")[1], [])  # read by a shell: commands, not data
        self.assertEqual(permissions.heredocs("cat <<-EOF\n\tx // y\n\tEOF")[1], ["\tx // y"])
        self.assertEqual(permissions.heredocs("python3 - <<< 'x // y'")[1], [])  # a here-string is not a here-document
        self.assertEqual(permissions.heredocs("echo $((1<<2))")[1], [])

    def test_path_shape(self):
        for word in ["/", "//", "///", "/=", "//=", "/*", "*/", "/foo/", "/^a+$/", "x//y", "https://a/b", "7"]:
            self.assertFalse(permissions.path_shaped(word), word)
        for word in ["..", "~", "../x", "~/x", "/Users/x", "//Users/x", "/etc", "/..", "/./x"]:
            self.assertTrue(permissions.path_shaped(word), word)


@unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists(), "macOS seatbelt only")
class HeredocShellTests(unittest.TestCase):
    """The agent's own shell (agent-tools/shell.py) under Workspace Auto's Seatbelt rules: a Python here-document with
    // runs (policy allows it, and zsh's here-document temp file lands in the agent's temp folder, not /tmp), while a
    here-document that writes outside the workspace is still stopped by the sandbox."""

    def run_shell(self, command):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder).resolve() / "workspace"
            temp = workspace / ".dsq4-test-tmp"
            temp.mkdir(parents=True)
            with mock.patch.object(boundary, "mode", return_value="safe_auto"):
                rules = boundary.tooling_policy(workspace, read_extra=[CODE / "src"])  # as agent.launch_plan grants
                env = boundary.environment(workspace, temp)
            env = {**env, "HOME": str(Path.home()), "TMPDIR": str(temp), "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
            done = subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, sys.executable, "-B", str(TOOLS / "shell.py")],
                                  input=json.dumps({"command": command}), capture_output=True, text=True, cwd=workspace, env=env,
                                  timeout=60)
            leftovers = [p.name for p in temp.iterdir()]
            return json.loads(done.stdout), leftovers

    def test_integer_division_heredoc_runs(self):
        reply, leftovers = self.run_shell("python3 - <<'PY'\nsub = 125\nprint(sub * 5 // 100, 7 // 2)\nPY")
        self.assertEqual((reply["exit_code"], reply["output"].strip()), (0, "6 3"))
        self.assertFalse([name for name in leftovers if name.startswith("zsh")])  # zsh removes its here-document file

    def test_heredoc_cannot_write_outside(self):
        target = Path.home() / "Documents" / "dsq4-m12-should-not-exist"
        reply, _ = self.run_shell(f"python3 - <<'PY'\nopen({str(target)!r}, 'w')\nPY")
        self.assertNotEqual(reply["exit_code"], 0)
        self.assertFalse(target.exists())


@unittest.skipUnless(Path(BUN).exists(), "needs Bun")
class FinalNewlineTests(unittest.TestCase):
    """tests/js/final_newline_fixture.ts: model-style rewrites through the agent extension's own tool_call handlers."""

    @classmethod
    def setUpClass(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DSQ4_INSTANCE", "DSQ4_PROFILE"))}
        # M11's ~100/300/800-line fixtures (they end in a blank line), rewritten model-style: the one intended change,
        # every trailing line break dropped (what the numbered read view invites).
        sys.path.insert(0, str(CODE / "scripts/validate/burst"))
        from edit_economics import FILES
        cls.m11 = {name: text.replace("RETRY_LIMIT = 3", "RETRY_LIMIT = 5", 1) for name, text in FILES.items()}
        extra = {f"m11_{name}": {"original": text, "content": cls.m11[name].rstrip("\n")} for name, text in FILES.items()}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump(extra, handle)
        try:
            result = subprocess.run([BUN, "run", str(CODE / "tests/js/final_newline_fixture.ts"), handle.name], cwd=CODE, env=env,
                                    capture_output=True, text=True, timeout=120)
        finally:
            os.unlink(handle.name)
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.r = {k: {**v, "bytes": base64.b64decode(v["bytes"])} for k, v in json.loads(result.stdout).items()}

    def check(self, name, expected, revised):
        self.assertEqual(self.r[name]["bytes"], expected, name)
        self.assertEqual(self.r[name]["revised"], revised, name)
        self.assertFalse(self.r[name]["blocked"], name)

    def test_a_single_final_newline_is_preserved(self):
        self.check("lf_with_newline", b"a = 1\nb = 20\nc = 3\n", True)
        self.check("one_line_with_newline", b"y\n", True)
        self.check("only_newline", b"y\n", True)
        self.check("subdirectory", b"k: 2\n", True)

    def test_a_file_without_one_stays_without(self):
        self.check("lf_without_newline", b"a = 1\nb = 20\nc = 3", False)
        self.check("one_line_without_newline", b"y", False)
        self.check("empty_file", b"a = 1", False)

    def test_a_dropped_trailing_blank_line_is_restored_exactly(self):
        self.check("one_trailing_blank_line_dropped", b"a = 1\nb = 20\n\n", True)
        self.check("two_trailing_blank_lines_dropped", b"a = 1\nb = 20\n\n\n", True)
        self.check("crlf_blank_line_dropped", b"a = 1\r\nb = 20\r\n\r\n", True)
        self.check("blank_lines_only", b"x\n\n", True)

    def test_content_that_ends_in_a_line_break_is_kept_as_written(self):
        self.check("one_trailing_blank_line", b"a = 1\nb = 20\n", False)
        self.check("content_adds_blank_lines", b"a\nc\n\n", False)

    def test_line_endings_follow_the_content(self):
        self.check("crlf_with_newline", b"a = 1\r\nb = 20\r\n", True)
        self.check("crlf_file_lf_content", b"a = 1\nb = 20\n", True)  # no normalization: LF content stays LF

    def test_new_binary_empty_and_other_targets_are_untouched(self):
        self.check("new_file", b"a = 1\nb = 2", False)
        self.check("new_file_with_newline", b"a = 1\nb = 2\n", False)
        self.check("binary", b"text", False)
        self.check("content_keeps_its_newline", b"a\nc\n", False)
        self.check("empty_content", b"", False)
        self.check("url_target", b"b", False)
        self.check("edit_tool_untouched", b"b", False)

    def test_m11_fixtures_come_back_byte_exact(self):
        for name, expected in self.m11.items():
            self.assertTrue(expected.endswith("\n\n"), name)
            self.check(f"m11_{name}", expected.encode(), True)

    def test_the_extension_wires_the_revision_through_the_documented_hook(self):
        source = (TOOLS / "extension.ts").read_text()
        self.assertIn("import {reviseWrite} from '../acp/final-newline.ts';", source)
        self.assertIn("pi.on('tool_call',(e:any,ctx:any)=>{if(e.toolName!=='write')return;", source)


class GitPushEveryModeTests(unittest.TestCase):
    PUSHES = ["git push", "git push origin main", "git -C sub push", "env FOO=1 git push", "/usr/bin/git push origin",
              "ls && git push", "git -c alias.p=push p", "git config alias.sync push", "git-push origin",
              "git config remote.origin.pushurl ../r.git", "git config url.x.pushInsteadOf y", "git remote set-url --push origin x"]
    LOCAL = ["git status", "git diff --stat", "git log --oneline -5", 'git commit -m "push the fix"', "git branch push-feature",
             "git fetch origin", "git stash push", "echo git push"]

    def test_push_is_refused_in_every_mode(self):
        for selected in MODES:
            for command in self.PUSHES:
                verdict = permissions.decision(command, "/tmp/m12-workspace", selected)
                self.assertEqual((verdict["category"], verdict["sandbox_blocked"], verdict["policy"]), ("git_push", True, "allow"),
                                 (selected, command))
            for command in ["GIT_CONFIG_COUNT=0 python3 push.py", "env -u GIT_CONFIG_KEY_0 git status", "GIT_CONFIG_GLOBAL=x git status"]:
                self.assertEqual(permissions.decision(command, "/tmp/m12-workspace", selected)["category"], "git_policy_tampering",
                                 (selected, command))

    def test_local_git_is_unchanged(self):
        expected = {"safe_auto": "local_git", "ask": "ask", "full_auto": "full_auto"}
        for selected in MODES:
            for command in self.LOCAL:
                verdict = permissions.decision(command, "/tmp/m12-workspace", selected)
                self.assertFalse(verdict["sandbox_blocked"], (selected, command))
                if selected != "safe_auto" or command != "echo git push":
                    self.assertEqual(verdict["category"], expected[selected], (selected, command))

    def test_full_auto_keeps_the_operators_ssh_but_not_push(self):
        self.assertFalse(permissions.decision("GIT_SSH_COMMAND='ssh -i k' git fetch", "/tmp/w", "full_auto")["sandbox_blocked"])
        with mock.patch.object(boundary, "mode", return_value="full_auto"):
            env = boundary.environment(Path("/tmp/w"), Path("/tmp/w/tmp"))
        self.assertTrue(all(env[k] == v for k, v in boundary.GIT_PUSH_DENIAL.items()))
        self.assertNotIn("GIT_SSH_COMMAND", env)
        self.assertNotIn("GIT_CONFIG_GLOBAL", env)

    def test_the_shell_refuses_with_the_m10_message_in_full_auto(self):
        shell = load("shell")
        with mock.patch.dict(os.environ, {"DSQ4_WORKSPACE": "/tmp/m12-workspace", "DSQ4_APPROVAL_MODE": "full_auto"}):
            self.assertTrue(shell.restricted("git push origin main"))
            self.assertIn("git push is not available", shell.refusal("git push origin main"))
            self.assertFalse(shell.restricted("git commit -m x"))

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_real_git_in_full_auto_commits_and_fetches_but_cannot_push(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with mock.patch.object(boundary, "mode", return_value="full_auto"):
                env = boundary.environment(root / "work", root / "tmp")
            env = {**env, "HOME": folder, "PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "T",
                   "GIT_COMMITTER_EMAIL": "t@example.invalid"}

            def git(*args, cwd=root):
                return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=30)

            self.assertEqual(git("init", "-q", "--bare", "remote.git").returncode, 0)
            self.assertEqual(git("clone", "-q", str(root / "remote.git"), "work").returncode, 0)
            work = root / "work"
            (work / "a.txt").write_text("a\n")
            self.assertEqual(git("add", "a.txt", cwd=work).returncode, 0)
            self.assertEqual(git("commit", "-q", "-m", "local", cwd=work).returncode, 0)
            self.assertEqual(git("fetch", "-q", "origin", cwd=work).returncode, 0)
            pushed = git("push", "-q", "origin", "HEAD:main", cwd=work)  # what a script's subprocess would run
            self.assertNotEqual(pushed.returncode, 0)
            self.assertIn("dsq4-push-denied", pushed.stderr)
            self.assertEqual(git("log", "--oneline", "--all", cwd=root / "remote.git").stdout, "")

    def test_doctor_row_covers_every_mode(self):
        self.assertEqual(diagnostics.git_push_policy(), [])


class PinnedDefaultsTests(unittest.TestCase):
    def test_replace_stable_history_and_limits_are_unchanged(self):
        model = catalog.model("qwen4")
        agent = model["agent"]
        self.assertEqual(agent["edit_mode"], "replace")
        self.assertEqual(agent["history_policy"], "stable")
        self.assertEqual((agent["output"]["max_tokens"], agent["output"]["thinking_token_budget"]), (32768, 24576))
        self.assertEqual(model["serve"]["verify_rows"], "all")
        self.assertEqual(catalog.default_profile()["id"], "qwen4-low")

if __name__ == "__main__":
    unittest.main()
