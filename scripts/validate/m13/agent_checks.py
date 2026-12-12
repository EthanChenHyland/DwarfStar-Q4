"""M13 live: one small HIGH task and M4's vision fixture through Q4's real agent, with a loopback listener in place of
the hub catching the agent's telemetry datagrams.

    PYTHONPATH=src python3 -B scripts/validate/m13/agent_checks.py OUT_DIR

Checks: HIGH is correct and its receipts say effort "high"; the vision answer is 4500 and the receipt of the request
that carried the image counts one image; every datagram is numbers and fixed enums only (no string outside the
allow-listed enums and identifiers, nothing from the reply or reasoning); every request has exactly one receipt.
"""
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "burst"))
import m12_live  # noqa: E402
from acp_client import run_session  # noqa: E402
from dsq4.telemetry import inference  # noqa: E402
from target import ID  # noqa: E402  (DSQ4_VALIDATE_MODEL; qwen4 by default)

ALLOWED_STRINGS = {"kind", "src", "model", "profile", "outcome", "effort", "reuse_end", "name", "category", "phase", "call", "approval_mode"}


def strings(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from strings(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v, path)
    elif isinstance(value, str):
        yield path, value


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.1", 0))
    listener.settimeout(0.5)
    got, stop = [], threading.Event()

    def receive():
        while not stop.is_set():
            try:
                got.append(json.loads(listener.recv(65535)))
            except socket.timeout:
                pass

    threading.Thread(target=receive, daemon=True).start()
    os.environ["DSQ4_TELEMETRY_PORT"], os.environ["DSQ4_TELEMETRY"] = str(listener.getsockname()[1]), "1"
    results = {}
    for name, profile, turn in (
        ("high", f"{ID}-high", {"text": "Create hello.py that prints the sum of the integers 1 to 10, run it with python3, and tell me the output."}),
        ("vision", f"{ID}-low", {"text": "What is the value of TIMEOUT_MS in the attached screenshot? Answer with the number.",
                                 "image": str(REPO / "tests/fixtures/vision/code.png")}),
    ):
        workspace = m12_live.fresh(f"m13-{name}")
        before = len(got)
        session = run_session(out / name, m12_live.launcher(profile), workspace, [turn], turn_timeout=900, task_id=f"m13-{name}-{profile}-{int(time.time())}")
        time.sleep(1.0)
        mine = got[before:]
        receipts = [inference.receipt(e) for e in mine if e.get("kind") == "inference_request"]
        reply = (session.get("turns") or [{}])[0].get("reply", "")
        loose = [(p, v) for e in mine for p, v in strings(e) if p not in ALLOWED_STRINGS]
        results[name] = {
            "requests_on_wire": len(session.get("wire") or []), "receipts": len(receipts),
            "efforts": sorted({r.get("effort") for r in receipts}), "images": [r.get("images") for r in receipts],
            "outcomes": [r.get("outcome") for r in receipts], "tokens_per_cycle": [round(r["tokens_per_cycle"], 2) for r in receipts if r.get("tokens_per_cycle")],
            "reasoning_tokens": [r.get("reasoning_tokens") for r in receipts],
            "reply_in_telemetry": bool(reply.strip()) and any(reply.strip()[:40] in json.dumps(e) for e in mine),
            "unexpected_strings": loose,
            "exception": session.get("exception"),
        }
        if name == "high":
            ran = m12_live.run_python(workspace, "hello.py")
            results[name]["correct"] = ran["exit"] == 0 and "55" in " ".join(ran["tail"])
        else:
            results[name]["correct"] = "4500" in reply.replace(",", "")
    stop.set()
    checks = {
        "high_correct": results["high"]["correct"], "high_effort_on_receipts": results["high"]["efforts"] == ["high"],
        "vision_correct": results["vision"]["correct"], "vision_one_image_counted": 1 in results["vision"]["images"],
        "one_receipt_per_request": all(r["receipts"] == r["requests_on_wire"] for r in results.values()),
        "numbers_and_enums_only": all(not r["unexpected_strings"] and not r["reply_in_telemetry"] for r in results.values()),
    }
    (out / "agent-checks.json").write_text(json.dumps({"checks": checks, "results": results}, indent=1))
    print(json.dumps({"checks": checks, "results": results}, indent=1))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
