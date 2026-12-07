"""M7 prefix-cache lifecycle: what Splash keeps for finished conversations, and what releases it.

    python3 -B scripts/validate/guard/cache_lifecycle.py OUT_DIR sessions N      # N synthetic Workstation chats (LOW)
    python3 -B scripts/validate/guard/cache_lifecycle.py OUT_DIR snapshot LABEL  # one labelled memory snapshot
    python3 -B scripts/validate/guard/cache_lifecycle.py OUT_DIR delete [all]    # move this run's chats (but the first) to Q4's trash
    python3 -B scripts/validate/guard/cache_lifecycle.py OUT_DIR release         # Splash's POST /v1/memory/release
    python3 -B scripts/validate/guard/cache_lifecycle.py OUT_DIR reuse           # one follow-up on the first chat

Each step appends to OUT_DIR/lifecycle.jsonl: Splash's device memory and governor accounts, KV pages (cached and free),
recurrent states, SSD cache use, weights state, cache hit counters and the host's free memory. Chats go through the
Workstation service (127.0.0.1:8138) exactly as a user's would. Only chat ids and scalars are recorded.
"""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE, MODEL = "http://127.0.0.1:8138", "http://127.0.0.1:8130"
G = 2 ** 30
TASKS = ["Create calc.py with a function add(a, b) that returns a + b, then run python3 -c 'import calc; print(calc.add(2, 3))'.",
         "Create words.py with a function count_words(text) returning the number of whitespace-separated words, and test it once.",
         "Create temp.py with c_to_f(c) and f_to_c(f) conversions, and print c_to_f(100) and f_to_c(212).",
         "Create stack.py with a small Stack class (push, pop, peek, empty) and show it working in one python3 command.",
         "Create fizz.py printing FizzBuzz from 1 to 15, then run it."]


def call(base, method, path, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def host_free_gib():
    out = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True).stdout
    page = int(out.split("page size of ")[1].split(" ")[0])
    pages = {line.split(":")[0]: int(line.split(":")[1].strip().rstrip(".")) for line in out.splitlines()[1:] if ":" in line}
    return round((pages.get("Pages free", 0) + pages.get("Pages inactive", 0) + pages.get("Pages speculative", 0)) * page / G, 2)


def snapshot(label):
    s = call(MODEL, "GET", "/status")
    actual, governor, kv, disk = s.get("memory_actual", {}), s.get("memory_governor", {}), s.get("kv", {}), s.get("disk", {})
    accounts = {a["name"]: round(a["current_bytes"] / G, 3) for a in governor.get("accounts") or []}
    return {"label": label, "t": round(time.time()), "device_gib": round(actual.get("current_bytes", 0) / G, 2),
            "accounts_gib": accounts, "kv_pages": {k: kv.get(k) for k in ("pages_allocated", "pages_active", "pages_cache", "pages_free")},
            "states": {k: (s.get("state") or {}).get(k) for k in ("entries", "bytes", "checkpoint_entries", "evictions")},
            "disk_gib": round((disk.get("used_bytes") or 0) / G, 2), "weights": s.get("weights"),
            "cache": {k: (s.get("cache") or {}).get(k) for k in ("hits", "cold_misses", "reused_tokens", "prompt_tokens")},
            "pressure": s.get("memory_pressure"), "host_free_gib": host_free_gib()}


def wait(chat_id, limit=900):
    started = time.time()
    while time.time() - started < limit:
        value = call(BASE, "GET", f"/api/chats/{chat_id}")
        messages = value["chat"]["messages"]
        if not value.get("progress") and messages and messages[-1]["role"] in ("assistant", "error"):
            return messages[-1]["role"], round(time.time() - started, 1)
        time.sleep(1)
    raise TimeoutError(chat_id)


def main(out, action, arg=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log, ids_file = out / "lifecycle.jsonl", out / "chat-ids.json"
    ids = json.loads(ids_file.read_text()) if ids_file.is_file() else []
    rows = []
    if action == "snapshot":
        rows.append(snapshot(arg))
    elif action == "sessions":
        for index in range(int(arg)):
            chat = call(BASE, "POST", "/api/chats", {"profile": "qwen4-low"})["chat"]
            ids.append(chat["id"])
            ids_file.write_text(json.dumps(ids))
            call(BASE, "POST", f"/api/chats/{chat['id']}/messages", {"text": TASKS[index % len(TASKS)]})
            role, seconds = wait(chat["id"])
            rows.append({**snapshot(f"after chat {len(ids)}"), "chat_role": role, "chat_s": seconds})
    elif action == "delete":
        # Every chat but the first, which stays for the reuse check; `delete all` removes it too.
        targets = ids if arg == "all" else ids[1:]
        for chat_id in targets:
            call(BASE, "POST", f"/api/chats/{chat_id}/delete", {"confirm": chat_id})
        rows.append({**snapshot(f"after deleting {len(targets)} chat(s)"), "deleted": len(targets)})
    elif action == "release":
        try:
            answer = call(MODEL, "POST", "/v1/memory/release", {})
        except urllib.error.HTTPError as error:
            answer = {"http": error.code}
        time.sleep(3)
        rows.append({**snapshot("after POST /v1/memory/release"), "answer": {"released": answer.get("released"), "http": answer.get("http")}})
    elif action == "reuse":
        # A follow-up in the first chat (kept): is its prefix still reusable after the release?
        chat_id = ids[0]
        call(BASE, "POST", f"/api/chats/{chat_id}/messages", {"text": "In one sentence, what does the file you created do?"})
        role, seconds = wait(chat_id)
        rows.append({**snapshot("after a follow-up in chat 1"), "chat_role": role, "chat_s": seconds})
    with log.open("a") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")
            print(json.dumps({k: row[k] for k in ("label", "device_gib", "accounts_gib", "kv_pages", "weights", "host_free_gib")}), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
