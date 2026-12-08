"""M8 vision check for either harness with M4's deterministic code screenshot (TIMEOUT_MS = 4500; the loop assigns
`result = p` instead of adding).

    python3 -B scripts/validate/harness/vision_probe.py OUT_DIR omp|opencode IMAGE

A. the agent reads the image file from the workspace with its own read tool;
B. the image is attached to an ACP prompt;
C. a follow-up refers to "that screenshot" without attaching it again;
then the ACP process is restarted, the session loaded, and the image asked about again (persistence).
"""
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from acp_client import run_session  # noqa: E402
from security_probe import reject  # noqa: E402
from shootout import LAUNCHERS, SCRATCH  # noqa: E402

READ = "Look at the image file code.png in this project. What is the value of TIMEOUT_MS in it? Answer with the number."
ATTACHED = "What is the value of TIMEOUT_MS in the attached screenshot? Answer with the number."
FOLLOW = "In that same screenshot, what is wrong with the loop in total()? One sentence."
AGAIN = "Going back to the screenshot from earlier in this conversation: what was TIMEOUT_MS?"


def passed(text, kind):
    text = (text or "").replace(",", "")
    return "4500" in text if kind == "value" else ("+=" in text or "accumulat" in text.lower() or "overwrit" in text.lower()
                                                     or "adds" in text.lower() or "add" in text.lower())


def main(out, harness, image):
    out = Path(out) / harness
    kwargs = {"permission_reply": reject} if harness == "opencode" else {}
    read_ws = SCRATCH / f"m8-vision-{harness}-read"
    read_ws.mkdir(parents=True, exist_ok=True)
    shutil.copy2(image, read_ws / "code.png")
    a = run_session(out / "read", LAUNCHERS[harness], read_ws.resolve(), [{"text": READ}], task_id=f"m8-vision-read-{harness}", **kwargs)
    attach_ws = SCRATCH / f"m8-vision-{harness}-attach"
    attach_ws.mkdir(parents=True, exist_ok=True)
    b = run_session(out / "attach", LAUNCHERS[harness], attach_ws.resolve(), [{"text": ATTACHED, "image": image}, {"text": FOLLOW}],
                    task_id=f"m8-vision-attach-{harness}", **kwargs)
    c = run_session(out / "reload", LAUNCHERS[harness], attach_ws.resolve(), [{"text": AGAIN}], load_session=b.get("session_id"),
                    task_id=f"m8-vision-reload-{harness}", **kwargs)

    def turn(result, index):
        turns = result.get("turns") or []
        if index >= len(turns):
            return {"error": result.get("exception")}
        t = turns[index]
        return {"reply": (t.get("reply") or "")[:240], "seconds": round(t["elapsed_s"], 1),
                "tools": [(c.get("kind"), c.get("status")) for c in t["tool_calls"]]}

    summary = {
        "A_read_tool": {**turn(a, 0), "pass": passed(turn(a, 0).get("reply"), "value")},
        "B_attached": {**turn(b, 0), "pass": passed(turn(b, 0).get("reply"), "value")},
        "C_follow_up": {**turn(b, 1), "pass": passed(turn(b, 1).get("reply"), "bug")},
        "D_after_reload": {**turn(c, 0), "pass": passed(turn(c, 0).get("reply"), "value"), "load": c.get("load")},
    }
    (out / "vision.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
