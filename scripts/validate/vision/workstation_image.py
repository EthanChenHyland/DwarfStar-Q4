"""M4: one synthetic image through the Q4 Workstation service's own chat API (127.0.0.1:8138), end to end.

    python3 -B scripts/validate/vision/workstation_image.py OUT_DIR create IMAGE    # new chat; message with the image
    python3 -B scripts/validate/vision/workstation_image.py OUT_DIR resume CHAT_ID  # after a service restart: follow-up
    python3 -B scripts/validate/vision/workstation_image.py OUT_DIR delete CHAT_ID  # move the synthetic chat to the trash

Records what the chat stored (the image's name, type and size, never its bytes), that the stored image is served back
byte-identical from the chat's own folder, the answer, and whether the follow-up resumed the same agent session.
"""
import base64
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from target import ID  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)

BASE = "http://127.0.0.1:8138"
FIRST = "What is the value of TIMEOUT_MS in the attached screenshot? Answer with the number."
SECOND = "Looking at the same screenshot from my previous message: what is wrong with the function total()? One sentence."


def call(method, path, body=None, timeout=30, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read() if raw else json.load(response)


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


def turn(chat_id, text, images=None):
    body = {"text": text, **({"images": images} if images else {})}
    accepted = call("POST", f"/api/chats/{chat_id}/messages", body)
    chat, phases, elapsed = wait(chat_id)
    user = [m for m in chat["messages"] if m["role"] == "user"][-1]
    last = chat["messages"][-1]
    return {"accepted": accepted, "phases": phases, "elapsed_s": elapsed, "user_images": user.get("images"), "role": last["role"],
            "text": last.get("text"), "tools": last.get("tools"), "stop": last.get("stop"), "usage": last.get("usage"),
            "notices": [m.get("text") for m in chat["messages"] if m["role"] == "notice"], "agent_session_id": chat.get("agent_session_id")}


def main(out, action, arg):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if action == "create":
        payload = Path(arg).read_bytes()
        chat = call("POST", "/api/chats", {"profile": f"{ID}-high"})["chat"]
        result = {"chat_id": chat["id"], "image_sha256": hashlib.sha256(payload).hexdigest(), "image_bytes": len(payload),
                  "turn": turn(chat["id"], FIRST, [{"mimeType": "image/png", "data": base64.b64encode(payload).decode()}])}
        stored = result["turn"]["user_images"][0]
        served = call("GET", f"/api/chats/{chat['id']}/images/{stored['file']}", raw=True)
        result["served_back_identical"] = served == payload
        result["pass"] = "4500" in (result["turn"]["text"] or "").replace(",", "")
    elif action == "resume":
        before = call("GET", f"/api/chats/{arg}")["chat"]
        stored = [i for m in before["messages"] for i in m.get("images") or []]
        result = {"session_before": before.get("agent_session_id"), "images_listed_after_restart": stored,
                  "image_served_after_restart": all(len(call("GET", f"/api/chats/{arg}/images/{i['file']}", raw=True)) == i["bytes"] for i in stored),
                  "turn": turn(arg, SECOND)}
        result["same_agent_session"] = result["turn"]["agent_session_id"] == result["session_before"]
        answer = (result["turn"]["text"] or "").lower()
        result["pass"] = result["same_agent_session"] and ("+=" in answer or any(w in answer for w in ("overwrit", "accumulat", "replac", "sum", "last")))
    elif action == "delete":
        result = call("POST", f"/api/chats/{arg}/delete", {"confirm": arg})
    else:
        raise SystemExit("unknown action")
    (out / f"{action}.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1)[:5000])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
