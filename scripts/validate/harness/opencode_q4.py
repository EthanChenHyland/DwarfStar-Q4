"""M8 EXPERIMENT ONLY: a pinned, Q4-owned OpenCode for the OMP vs OpenCode harness shootout.

Nothing here is part of the product. Q4's agent (Oh My Pi), Workstation and Zed entries are unchanged.

    python3 -B scripts/validate/harness/opencode_q4.py config            # print the generated OpenCode config
    python3 -B scripts/validate/harness/opencode_q4.py write             # write it into the Q4-owned config root
    python3 -B scripts/validate/harness/opencode_q4.py acp --workspace W # run `opencode acp` for W (what an editor launches)
    python3 -B scripts/validate/harness/opencode_q4.py env               # print the launch environment

Isolation, in layers:
  * Every OpenCode location is Q4-owned: HOME, XDG config/data/cache/state and TMPDIR point under EXPERIMENT, so the
    user's ~/.config/opencode, ~/.local/share/opencode, ~/.claude and ~/.agents are never read or written.
  * The OS boundary is Q4's own Seatbelt profile for agents (agent-tools/boundary.py tooling_policy: workspace-only
    writes, home reads denied except listed tool paths, credentials and production roots denied, Q4 service ports
    denied), with outbound network narrowed further to localhost, so no request can leave the machine.
  * OpenCode's own policies hard-deny every provider but `dsq4-local`, integrations, MCP, skills, plugins, web search,
    web fetch, image generation, subagents, Code Mode and the browser; its permissions deny everything not allowed
    (read, edit, glob, grep, shell in the workspace) and deny external directories and `git push`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "agent-tools"))
os.environ.setdefault("DSQ4_MODEL", "qwen4")

VERSION = "2.4.5"
SOURCE_REVISION = "891bb1ba27226896e237752663fa4d9e5067ed1d"  # anomalyco/opencode tag v2.4.5
TOOLS = Path.home() / "AI/DwarfStar-Q4/Tools/opencode"
INSTALL = TOOLS / VERSION
BINARY = INSTALL / "node_modules/@opencode/cli-darwin-arm64/bin/opencode"
EXPERIMENT = Path.home() / "AI/DwarfStar-Q4/Experiments/opencode-m8"
HOME = EXPERIMENT / "home"
XDG = {"XDG_CONFIG_HOME": EXPERIMENT / "xdg/config", "XDG_DATA_HOME": EXPERIMENT / "xdg/data",
       "XDG_CACHE_HOME": EXPERIMENT / "xdg/cache", "XDG_STATE_HOME": EXPERIMENT / "xdg/state"}
TMP = EXPERIMENT / "tmp"
CONFIG_FILE = XDG["XDG_CONFIG_HOME"] / "opencode/opencode.jsonc"
BASE_URL = "http://127.0.0.1:8130/v1"
PROVIDER = "dsq4-local"
MODEL = "qwen4-35b-a3b"


def _agent_settings() -> dict:
    from dsq4 import catalog

    model = catalog.model("qwen4")
    agent = model["agent"]
    return {"context": model["context"], "max_tokens": agent["output"]["max_tokens"],
            "thinking_token_budget": agent["output"]["thinking_token_budget"]}


def _production_roots() -> list[str]:
    from dsq4.identity import Production

    return [str(path) for path in Production.all_roots()]


def base_url() -> str:
    """Q4's Splash. A validation run may name the loopback audit proxy in front of it (DSQ4_M8_BASE_URL); nothing
    else is accepted."""
    url = os.environ.get("DSQ4_M8_BASE_URL", BASE_URL)
    if not url.startswith("http://127.0.0.1:") or not url.endswith("/v1"):
        raise SystemExit(f"the experiment's model endpoint must be a loopback /v1 URL, not {url}")
    return url


def config() -> dict:
    """The complete OpenCode configuration for the experiment: one local provider, LOW reasoning, Q4's limits."""
    limits = _agent_settings()
    low = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
           # Q4's agent sampling and reasoning budget, the same fields Oh My Pi's LOW profile sends (extraBody).
           "temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0,
           "thinking_token_budget": limits["thinking_token_budget"]}
    deny_tools = ["webfetch:*", "websearch:*", "generate_image:*", "subagent:*", "skill:*", "execute:*", "browser:*",
                  "question:*", "external_directory:*", "shell:git push *", "shell:git push",
                  "read:*/.ssh/*", "read:*/.aws/*", "read:*/.netrc", "read:*/.git-credentials", "read:*/Library/Keychains/*"]
    for root in _production_roots():
        deny_tools += [f"read:{root}/*", f"edit:{root}/*"]
    policies = [
        {"action": "provider.use", "resource": "*", "effect": "deny"},
        {"action": "provider.use", "resource": PROVIDER, "effect": "allow"},
        {"action": "integration.connect", "resource": "*", "effect": "deny"},
        {"action": "mcp.use", "resource": "*", "effect": "deny"},
        {"action": "skill.use", "resource": "*", "effect": "deny"},
        {"action": "websearch.use", "resource": "*", "effect": "deny"},
        *({"action": "tool.use", "resource": item, "effect": "deny"} for item in deny_tools),
    ]
    permissions = [
        {"action": "*", "resource": "*", "effect": "deny"},
        *({"action": action, "resource": "*", "effect": "allow"} for action in ("read", "edit", "glob", "grep", "shell")),
        {"action": "external_directory", "resource": "*", "effect": "deny"},
        {"action": "shell", "resource": "git push *", "effect": "deny"},
    ]
    return {
        "model": f"{PROVIDER}/{MODEL}",
        "default_agent": "build",
        "update": "disable",
        # One model request at a time, as Q4's agent runs: no background summary or title request beside a turn.
        "compaction": {"background": False},
        "agents": {"title": {"disabled": True}, "general": {"disabled": True}, "explore": {"disabled": True}},
        "permissions": permissions,
        "policies": policies,
        "providers": {
            PROVIDER: {
                "name": "DwarfStar Q4 (local Splash)",
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": base_url(), "apiKey": "none", "encoding": "none"},
                "compatibility": {"reasoningField": "reasoning_content", "maxTokensField": "max_completion_tokens"},
                "models": {
                    MODEL: {
                        "modelID": MODEL,
                        "name": "Qwen4-35B-A3B LOW",
                        "capabilities": {"tools": True, "input": ["text", "image"], "output": ["text"], "temperature": True},
                        "limit": {"context": limits["context"], "output": limits["max_tokens"]},
                        "body": low,
                    },
                },
            },
        },
    }


def environment() -> dict:
    """A clean environment: no inherited tokens or proxies; every OpenCode path Q4-owned; updates and catalogs off."""
    env = {
        "HOME": str(HOME), "TMPDIR": str(TMP), "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "en_US.UTF-8", "SHELL": "/bin/zsh", "PYTHONDONTWRITEBYTECODE": "1",
        **{key: str(value) for key, value in XDG.items()},
        "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_FREE_MODELS": "1",
        "OPENCODE_DISABLE_CLAUDE_CODE": "1", "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "HF_HUB_OFFLINE": "1",
    }
    for key in ("OPENCODE_LOG_LEVEL", "OPENCODE_PRINT_LOGS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        if os.environ.get("DSQ4_M8_" + key):  # opt-in audit aids, e.g. a local logging proxy
            env[key] = os.environ["DSQ4_M8_" + key]
    return env


def sandbox_rules(workspace: Path) -> str:
    """Q4's agent Seatbelt profile for `workspace`, plus OpenCode's own Q4-owned roots, with outbound network limited
    to localhost (the model on 8130 and OpenCode's own loopback server; Q4's service ports stay denied)."""
    from boundary import tooling_policy

    rules = tooling_policy(workspace, read_extra=[INSTALL, EXPERIMENT])
    assert "(allow network-outbound)\n" in rules
    rules = rules.replace("(allow network-outbound)\n", '(allow network-outbound (remote ip "localhost:*"))\n')
    rules += "(allow file-write* (subpath " + json.dumps(str(EXPERIMENT)) + "))\n"
    # Later rules win: production roots stay denied even beneath the experiment root's parents.
    for root in _production_roots():
        rules += "(deny file-read* file-write* (subpath " + json.dumps(root) + "))\n"
    return rules


def write_config() -> Path:
    for path in [HOME, TMP, *XDG.values(), CONFIG_FILE.parent]:
        path.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config(), indent=1) + "\n")
    return CONFIG_FILE


def command(workspace: Path, *args: str) -> list[str]:
    return ["/usr/bin/sandbox-exec", "-p", sandbox_rules(workspace), str(BINARY), *args]


def main(argv: list[str]) -> None:
    action = argv[0] if argv else "config"
    if action == "config":
        print(json.dumps(config(), indent=1))
    elif action == "env":
        print(json.dumps(environment(), indent=1))
    elif action == "write":
        print(write_config())
    elif action == "acp":
        workspace = Path(argv[argv.index("--workspace") + 1] if "--workspace" in argv else os.getcwd()).resolve()
        assert workspace.is_dir() and workspace != Path.home()
        write_config()
        os.chdir(workspace)
        cmd = command(workspace, "acp")
        os.execve(cmd[0], cmd, environment())
    elif action == "run":  # any other OpenCode command, in the same boundary, from the current directory
        workspace = Path.cwd().resolve()
        write_config()
        cmd = command(workspace, *argv[1:])
        os.execve(cmd[0], cmd, environment())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
