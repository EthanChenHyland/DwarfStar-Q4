"""M14 release smoke tests through the Workstation service's own API (127.0.0.1:8138). Synthetic chats only.

    python3 -B scripts/validate/release/smoke.py OUT watch SECONDS        # record the live event stream (numbers only)
    python3 -B scripts/validate/release/smoke.py OUT workstation IMAGE    # A-B, D-G: LOW chat, fix + test, follow-up, image
    python3 -B scripts/validate/release/smoke.py OUT resume CHAT_ID       # C: after a service restart, same agent session
    python3 -B scripts/validate/release/smoke.py OUT profiles             # OFF, LOW, HIGH, XHIGH: one tiny turn each
    python3 -B scripts/validate/release/smoke.py OUT delete CHAT_ID...    # move synthetic chats to Q4's chat trash

Reasoning text is never recorded; answers are recorded to check correctness.
"""
import base64
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
from m3_workstation_chat import BASE, call, wait  # noqa: E402

CALC = "def add(a, b):\n    return a - b\n"
TEST = ("import unittest\nfrom calc import add\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n\n\nif __name__ == '__main__':\n    unittest.main()\n")
FIX = "The test in test_calc.py fails. Fix the bug in calc.py with a minimal edit, then run python3 -m unittest and tell me the result."
FOLLOW = "Without changing any files: what does add(2, 3) return now? Answer with the number only."
IMAGE = "What is the value of TIMEOUT_MS in the attached screenshot? Answer with the number only."
RESUME = "Without changing any files: which file did you edit earlier in this chat? Answer with the file name only."
TINY = "What is 17 + 25? Answer with the number only."


def turn(chat_id, text, images=None):
    body = {"text": text} | ({"images": images} if images else {})
    accepted = call("POST", f"/api/chats/{chat_id}/messages", body)
    chat, phases, elapsed = wait(chat_id, limit=900)
    last = chat["messages"][-1]
    tools = [{"title": t.get("title"), "kind": t.get("kind"), "status": t.get("status")} for t in last.get("tools") or []]
    return {"accepted": accepted.get("ok", accepted), "phases": phases, "elapsed_s": elapsed, "role": last["role"],
            "text": last.get("text"), "tools": tools, "stop": last.get("stop"), "usage": last.get("usage"),
            "notices": [m.get("text") for m in chat["messages"] if m["role"] == "notice"],
            "agent_session_id": chat.get("agent_session_id"), "profile": chat.get("profile")}


def live():
    value = call("GET", "/api/live")["live"]
    return {"inference_state": (value.get("inference") or {}).get("state"),
            "inference_instance": ((value.get("inference") or {}).get("runtime") or {}).get("instance"),
            "receipt": value.get("inference_request"), "hub_events": (value.get("hub") or {}).get("events"),
            "tools": (value.get("tools") or {}).get("count")}


def workspace(chat):
    from dsq4 import chats
    space = chats.workspace_of(chat)
    space.mkdir(parents=True, exist_ok=True)
    return space


def watch(out, seconds):
    """Subscribe to /api/events (this also makes the sampler read /status) and keep inference events, numbers only."""
    kept, started = [], time.time()
    request = urllib.request.Request(BASE + "/api/events")
    try:
        with urllib.request.urlopen(request, timeout=seconds + 30) as stream:
            for raw in stream:
                if time.time() - started > seconds:
                    break
                line = raw.decode().strip()
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:])
                except ValueError:
                    continue
                if event.get("kind") in ("inference", "inference_request", "runtime", "tool", "agent"):
                    kept.append({"t": round(time.time() - started, 2), **event})
    except Exception as error:  # the service stopping ends the stream
        kept.append({"t": round(time.time() - started, 2), "kind": "stream-ended", "error": str(error)})
    (out / f"watch-{int(started)}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in kept))
    states = [e.get("state") for e in kept if e.get("kind") == "inference"]
    print(json.dumps({"events": len(kept), "states": sorted(set(s for s in states if s)),
                      "receipts": sum(1 for e in kept if e.get("kind") == "inference_request")}))


def main(out, action, *args):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if action == "watch":
        return watch(out, float(args[0]))
    if action == "workstation":
        chat = call("POST", "/api/chats", {"profile": "qwen4-low"})["chat"]
        space = workspace(chat)
        (space / "calc.py").write_text(CALC)
        (space / "test_calc.py").write_text(TEST)
        result = {"chat_id": chat["id"], "profile": chat.get("profile"), "live_before": live()}
        result["fix"] = turn(chat["id"], FIX)
        result["calc_after"] = (space / "calc.py").read_text()
        result["follow_up"] = turn(chat["id"], FOLLOW)
        image = Path(args[0]).read_bytes()
        result["image"] = turn(chat["id"], IMAGE, [{"mimeType": "image/png", "data": base64.b64encode(image).decode()}])
        stored = call("GET", f"/api/chats/{chat['id']}")["chat"]["messages"]
        user_images = [i for m in stored if m["role"] == "user" for i in m.get("images") or []]
        result["stored_images"] = [{k: i.get(k) for k in ("file", "mimeType", "bytes")} for i in user_images]
        if user_images:  # the stored copy in the chat's own folder is byte-identical to what was attached
            result["stored_image_identical"] = (space.parent / "images" / user_images[0]["file"]).read_bytes() == image
        result["live_after"] = live()
        tools = [t for k in ("fix", "follow_up", "image") for t in result[k]["tools"]]
        result["checks"] = {
            "fixed": "a + b" in result["calc_after"], "tests_passed": "OK" in (result["fix"]["text"] or "") or "pass" in (result["fix"]["text"] or "").lower(),
            "edit_tool_used": any((t["title"] or "").lower().startswith(("edit", "replace")) or t["kind"] == "edit" for t in result["fix"]["tools"]),
            "shell_used": any(t["kind"] == "execute" for t in result["fix"]["tools"]),
            "follow_up_5": "5" in (result["follow_up"]["text"] or ""), "image_4500": "4500" in (result["image"]["text"] or ""),
            "no_failed_tools": all(t.get("status") in (None, "completed") for t in tools),
            "no_denial_notices": not any("denied" in (n or "").lower() or "refused" in (n or "").lower()
                                         for k in ("fix", "follow_up", "image") for n in result[k]["notices"]),
            "same_session": len({result[k]["agent_session_id"] for k in ("fix", "follow_up", "image")}) == 1,
        }
    elif action == "resume":
        before = call("GET", f"/api/chats/{args[0]}")["chat"]
        result = {"chat_id": args[0], "session_before": before.get("agent_session_id"), "turn": turn(args[0], RESUME), "live_after": live()}
        result["checks"] = {"same_session": result["turn"]["agent_session_id"] == result["session_before"],
                            "remembers_calc": "calc.py" in (result["turn"]["text"] or "")}
    elif action == "profiles":
        result = {}
        for profile in ("qwen4-off", "qwen4-low", "qwen4-high", "qwen4-xhigh"):
            chat = call("POST", "/api/chats", {"profile": profile})["chat"]
            done = turn(chat["id"], TINY)
            space = workspace(chat)
            receipt = live()["receipt"] or {}
            result[profile] = {"chat_id": chat["id"], "turn": done, "receipt": receipt,
                               "agent_state_dirs": sorted(p.name for p in space.iterdir() if p.name.startswith(".omp-dsq4-"))}
            result[profile]["checks"] = {"correct": "42" in (done["text"] or ""), "receipt_profile": receipt.get("profile") == profile,
                                         "receipt_effort": receipt.get("effort"),
                                         "reasoning_tokens": receipt.get("reasoning_tokens"),
                                         "own_agent_state": result[profile]["agent_state_dirs"] == [f".omp-dsq4-{profile}-agent"]}
    elif action == "delete":
        result = {chat_id: call("POST", f"/api/chats/{chat_id}/delete", {"confirm": chat_id}) for chat_id in args}
    else:
        raise SystemExit("unknown action")
    (out / f"{action}.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result.get("checks") or {k: v.get("checks") for k, v in result.items() if isinstance(v, dict)}, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]) or 0)
