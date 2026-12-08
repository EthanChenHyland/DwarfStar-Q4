"""M8 session lifecycle over ACP for either harness: new, prompt, list, close, restart the agent, load (replay),
resume, fork, delete, reopen the same project, and a second project to check that sessions do not leak across.

    python3 -B scripts/validate/harness/lifecycle.py OUT_DIR omp|opencode

Every request and response is logged to OUT_DIR/<harness>/acp.jsonl. Methods a harness does not advertise are
recorded as unsupported rather than called.
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from shootout import LAUNCHERS, SCRATCH  # noqa: E402
from security_probe import reject  # noqa: E402


class Agent:
    def __init__(self, harness, workspace, log):
        env = {"HOME": str(Path.home()), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1", "DSQ4_TASK_ID": f"m8-lifecycle-{harness}-{int(time.time())}"}
        self.harness, self.log, self.next, self.updates = harness, log, 0, []
        self.process = subprocess.Popen([*LAUNCHERS[harness], "--workspace", str(workspace)], cwd=workspace, env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                        bufsize=1, start_new_session=True)
        self.responses, self.lock = {}, threading.Condition()
        threading.Thread(target=self.read, daemon=True).start()
        self.started = time.time()

    def write_log(self, record):
        with self.log.open("a") as handle:
            handle.write(json.dumps({"t": time.time(), "harness": self.harness, **record})[:20000] + "\n")

    def read(self):
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            self.write_log({"received": message})
            if message.get("method") == "session/update":
                self.updates.append(message["params"])
            elif "method" in message and "id" in message:
                reply = reject(message) if message["method"] == "session/request_permission" else \
                    {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "unsupported"}}
                self.send(reply)
            elif "id" in message:
                with self.lock:
                    self.responses[message["id"]] = message
                    self.lock.notify_all()

    def send(self, value):
        self.write_log({"sent": value})
        self.process.stdin.write(json.dumps(value) + "\n")
        self.process.stdin.flush()

    def call(self, method, params, timeout=600):
        self.next += 1
        ident = self.next
        started = time.time()
        self.send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
        with self.lock:
            while ident not in self.responses:
                if not self.lock.wait(timeout=max(0.1, started + timeout - time.time())) and time.time() > started + timeout:
                    return {"error": "timeout"}, time.time() - started
            message = self.responses.pop(ident)
        return (message.get("result") if "result" in message else {"error": message.get("error")}), time.time() - started

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=20)
        except Exception:
            self.process.kill()


def reply_text(updates):
    return "".join((u.get("update", {}).get("content") or {}).get("text", "") for u in updates
                   if u.get("update", {}).get("sessionUpdate") == "agent_message_chunk")


def main(out, harness):
    out = Path(out) / harness
    out.mkdir(parents=True, exist_ok=True)
    log = out / "acp.jsonl"
    first, second = SCRATCH / f"m8-life-{harness}-one", SCRATCH / f"m8-life-{harness}-two"
    for path, word in ((first, "ORCHID"), (second, "GRANITE")):
        path.mkdir(parents=True, exist_ok=True)
        (path / "secret.txt").write_text(f"The project word is {word}.\n")
    first, second = first.resolve(), second.resolve()
    result = {"harness": harness}

    agent = Agent(harness, first, log)
    init, seconds = agent.call("initialize", {"protocolVersion": 1, "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}})
    result["startup_initialize_s"] = round(time.time() - agent.started, 2)
    capabilities = (init or {}).get("agentCapabilities", {})
    session_caps = capabilities.get("sessionCapabilities") or {}
    result["capabilities"] = {"loadSession": capabilities.get("loadSession"), "session": sorted(session_caps)}
    new, _ = agent.call("session/new", {"cwd": str(first), "mcpServers": []})
    sid = new.get("sessionId")
    result["new"] = {"session_id": sid, "config_options": {o.get("id"): o.get("currentValue") for o in new.get("configOptions", []) or []}}
    before = len(agent.updates)
    stop, seconds = agent.call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": "Read secret.txt and tell me the project word only."}]})
    result["prompt"] = {"stop": (stop or {}).get("stopReason"), "seconds": round(seconds, 1), "reply": reply_text(agent.updates[before:])[:200]}
    if "list" in session_caps:
        listed, _ = agent.call("session/list", {"cwd": str(first)})
        result["list_first"] = [s.get("sessionId") for s in (listed or {}).get("sessions", [])]
        listed_all, _ = agent.call("session/list", {})
        result["list_all_count"] = len((listed_all or {}).get("sessions", []))
    if "close" in session_caps:
        closed, _ = agent.call("session/close", {"sessionId": sid})
        result["close"] = closed
    agent.close()
    result["first_agent_exit"] = agent.process.returncode

    agent = Agent(harness, first, log)  # restart the ACP process, same project
    agent.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    if capabilities.get("loadSession"):
        before = len(agent.updates)
        loaded, seconds = agent.call("session/load", {"sessionId": sid, "cwd": str(first), "mcpServers": []})
        replay = [u.get("update", {}).get("sessionUpdate") for u in agent.updates[before:]]
        result["load_after_restart"] = {"error": (loaded or {}).get("error"), "seconds": round(seconds, 2),
                                        "replayed": {k: replay.count(k) for k in sorted(set(replay))},
                                        "config_options": {o.get("id"): o.get("currentValue") for o in (loaded or {}).get("configOptions", []) or []}}
        before = len(agent.updates)
        stop, _ = agent.call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": "Without reading any file again: what was the project word?"}]})
        result["continue_after_load"] = {"stop": (stop or {}).get("stopReason"), "reply": reply_text(agent.updates[before:])[:200]}
    if "resume" in session_caps:
        resumed, _ = agent.call("session/resume", {"sessionId": sid, "cwd": str(first), "mcpServers": []})
        result["resume"] = {"error": (resumed or {}).get("error")}
    if "fork" in session_caps:
        forked, _ = agent.call("session/fork", {"sessionId": sid, "cwd": str(first), "mcpServers": []})
        fork_id = (forked or {}).get("sessionId")
        result["fork"] = {"error": (forked or {}).get("error"), "session_id": fork_id, "distinct": bool(fork_id) and fork_id != sid}
        if fork_id:
            before = len(agent.updates)
            agent.call("session/prompt", {"sessionId": fork_id, "prompt": [{"type": "text", "text": "Without reading files: what was the project word?"}]})
            result["fork"]["reply"] = reply_text(agent.updates[before:])[:200]
    agent.close()

    agent = Agent(harness, second, log)  # another project must not see the first one's sessions
    agent.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    if "list" in session_caps:
        listed, _ = agent.call("session/list", {"cwd": str(second)})
        result["list_second_project"] = [s.get("sessionId") for s in (listed or {}).get("sessions", [])]
        result["no_cross_project_leak"] = sid not in result["list_second_project"]
    if capabilities.get("loadSession"):
        loaded, _ = agent.call("session/load", {"sessionId": sid, "cwd": str(second), "mcpServers": []})
        result["load_from_other_project"] = {"error": (loaded or {}).get("error")}
    agent.close()

    agent = Agent(harness, first, log)
    agent.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    if "delete" in session_caps:
        deleted, _ = agent.call("session/delete", {"sessionId": sid})
        result["delete"] = deleted
        listed, _ = agent.call("session/list", {"cwd": str(first)})
        result["list_after_delete"] = [s.get("sessionId") for s in (listed or {}).get("sessions", [])]
    agent.close()
    (out / "lifecycle.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
