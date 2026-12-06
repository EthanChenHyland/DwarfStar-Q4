"""M3: one synthetic agent chat through the Q4 Workstation service's own HTTP API (127.0.0.1:8138), end to end.

    python3 -B scripts/validate/m3_workstation_chat.py OUT_DIR create      # new chat, first turn
    python3 -B scripts/validate/m3_workstation_chat.py OUT_DIR resume ID   # after a service restart: second turn
    python3 -B scripts/validate/m3_workstation_chat.py OUT_DIR delete ID   # move the synthetic chat to Q4's chat trash

The chat runs in its own Q4 workspace (<Q4 data>/chats/<id>/workspace). Records what the chat stored, where the agent
session lives, and whether the second turn resumed the same agent session. Reasoning text is never recorded.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8138"
FIRST = "Create a file named greet.py with a function greet(name) that returns 'Hello, <name>!', then run it once with python3 to show it works."
SECOND = "Without changing any files, tell me in one sentence what greet('Q4') returns, based on the file you created."


def call(method, path, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def wait(chat_id, limit=600):
    started, phases = time.time(), []
    while time.time() - started < limit:
        value = call("GET", f"/api/chats/{chat_id}")
        progress = value.get("progress")
        if progress and progress.get("phase") not in phases:
            phases.append(progress.get("phase"))
        if not progress and value["chat"]["messages"] and value["chat"]["messages"][-1]["role"] in ("assistant", "error"):
            return value["chat"], phases, round(time.time() - started, 1)
        time.sleep(1)
    raise TimeoutError("chat did not finish")


def turn(chat_id, text):
    accepted = call("POST", f"/api/chats/{chat_id}/messages", {"text": text})
    chat, phases, elapsed = wait(chat_id)
    last = chat["messages"][-1]
    return {"accepted": accepted, "phases": phases, "elapsed_s": elapsed, "role": last["role"], "text": last.get("text"),
            "tools": last.get("tools"), "stop": last.get("stop"), "usage": last.get("usage"),
            "notices": [m.get("text") for m in chat["messages"] if m["role"] == "notice"],
            "agent_session_id": chat.get("agent_session_id"), "context": chat.get("context")}


def main(out, action, chat_id=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if action == "create":
        chat = call("POST", "/api/chats", {"profile": "qwen4-high"})["chat"]
        result = {"chat": chat, "turn": turn(chat["id"], FIRST)}
    elif action == "resume":
        before = call("GET", f"/api/chats/{chat_id}")["chat"]
        result = {"session_before": before.get("agent_session_id"), "turn": turn(chat_id, SECOND)}
        result["same_agent_session"] = result["turn"]["agent_session_id"] == result["session_before"]
    elif action == "delete":
        result = call("POST", f"/api/chats/{chat_id}/delete", {"confirm": chat_id})
    else:
        raise SystemExit("unknown action")
    (out / f"{action}.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1)[:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
