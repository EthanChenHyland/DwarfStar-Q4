"""M12: one synthetic LOW agent chat through the Workstation service's API (127.0.0.1:8138), with a whole-file write.

    python3 -B scripts/validate/m12_workstation.py OUT_DIR create      # new chat; VERSION seeded; write + read back
    python3 -B scripts/validate/m12_workstation.py OUT_DIR resume ID   # after a service restart: same agent session
    python3 -B scripts/validate/m12_workstation.py OUT_DIR delete ID   # move the synthetic chat to Q4's chat trash

`VERSION` holds "1.0.0\\n"; the agent is asked to overwrite it with the write tool. The bytes on disk show whether the
file kept its final newline (acp/final-newline.ts) whatever the model's content ended with. Reasoning is not recorded.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from m3_workstation_chat import call, turn  # noqa: E402

FIRST = ("Use the write tool to overwrite the file VERSION with the new version number 1.0.1 (the whole file), then run "
         "python3 -c \"print(repr(open('VERSION').read()))\" once and tell me what it printed.")
SECOND = "Without changing any files: what version number does VERSION hold now? Answer with the number only."


def workspace(chat):
    """The chat's workspace, as the service resolves it (dsq4.chats.workspace_of)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from dsq4 import chats
    space = chats.workspace_of(chat)
    space.mkdir(parents=True, exist_ok=True)
    return space


def main(out, action, chat_id=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if action == "create":
        chat = call("POST", "/api/chats", {"profile": "qwen4-low"})["chat"]
        space = workspace(chat)
        (space / "VERSION").write_bytes(b"1.0.0\n")
        result = {"chat_id": chat["id"], "workspace": str(space), "turn": turn(chat["id"], FIRST)}
        result["version_bytes"] = (space / "VERSION").read_bytes().decode()
        writes = [t for t in result["turn"].get("tools") or [] if "write" in json.dumps(t).lower()]
        result["write_tool_calls"] = len(writes)
    elif action == "resume":
        before = call("GET", f"/api/chats/{chat_id}")["chat"]
        result = {"session_before": before.get("agent_session_id"), "turn": turn(chat_id, SECOND)}
        result["same_agent_session"] = result["turn"]["agent_session_id"] == result["session_before"]
        result["version_bytes"] = (workspace(before) / "VERSION").read_bytes().decode()
    elif action == "delete":
        result = call("POST", f"/api/chats/{chat_id}/delete", {"confirm": chat_id})
    else:
        raise SystemExit("unknown action")
    (out / f"{action}.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
