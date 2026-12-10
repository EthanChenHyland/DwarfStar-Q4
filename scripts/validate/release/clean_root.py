"""Clean-root install simulation for a release (M14): a new Mac's setup path against fresh Q4 roots, without
re-downloading the ~31 GiB model.

    python3 -B scripts/validate/release/clean_root.py ROOT EVIDENCE

ROOT is an empty folder on the same APFS volume as Q4's assets; EVIDENCE receives one JSON file per step.
Every command runs through bin/dsq4 with a minimal environment (PATH /usr/bin:/bin:/usr/sbin:/sbin, the real HOME
for ~/Applications and Zed, no DWARFSTAR_* or shell state) and DSQ4_ASSETS/DATA/CACHE/LOGS inside ROOT.

The large transfers are the one thing not exercised: the verified model, draft and runtime are placed with APFS
clones (`cp -c`: copy-on-write, no extra space, independent of the originals), which is exactly the state
acquisition's "already present and verified" path handles, and then re-verified in full in the new root. The agent
runtime is imported from Q4's verified copy and must match the committed pin. Then: setup twice (the second run must
do nothing), doctor, the release manifest, a seal, and the seal's tamper / restore / mutable-data checks.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

CODE = Path(__file__).resolve().parents[3]
ASSETS = Path.home() / "AI/DwarfStar-Q4"
RUNTIME = "Runtimes/splash-m1-1.7.7-m1"
MODELS = "Models/Qwen4-35B-A3B"


def main(root: Path, evidence: Path) -> int:
    root, evidence = root.resolve(), evidence.resolve()
    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"{root} must be empty")
    evidence.mkdir(parents=True, exist_ok=True)
    roots = {name: root / name for name in ("assets", "data", "cache", "logs")}
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8",
           **{f"DSQ4_{k.upper()}": str(v) for k, v in roots.items()}}
    summary = []

    def dsq4(name: str, *args: str, ok_codes=(0,)) -> dict:
        start = time.time()
        result = subprocess.run([str(CODE / "bin/dsq4"), *args], env=env, capture_output=True, text=True, cwd=root)
        try:
            body = json.loads(result.stdout[result.stdout.index("{"):]) if "{" in result.stdout and "--json" not in args[1:] and result.stdout.lstrip().startswith("{") else None
        except ValueError:
            body = None
        row = {"step": name, "argv": ["bin/dsq4", *args], "exit": result.returncode, "seconds": round(time.time() - start, 1),
               "ok": result.returncode in ok_codes, "stdout": result.stdout[-6000:], "stderr": result.stderr[-2000:], "json": body}
        (evidence / f"{len(summary) + 1:02d}-{name}.json").write_text(json.dumps(row, indent=1))
        summary.append({k: row[k] for k in ("step", "exit", "seconds", "ok")})
        print(f"{'ok ' if row['ok'] else 'BAD'} {name:<34} exit {result.returncode} {row['seconds']}s", flush=True)
        return row

    def clone(relative: str) -> None:
        target = roots["assets"] / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["/bin/cp", "-c", "-R", "-p", str(ASSETS / relative), str(target)], check=True)

    dsq4("setup-dry-run-empty", "setup", "--dry-run", ok_codes=(0, 1))
    dsq4("runtime-plan-empty", "runtime", "acquire")
    dsq4("model-plan-empty", "model", "acquire")
    dsq4("agent-plan-empty", "agent-runtime", "acquire")
    dsq4("doctor-empty", "doctor", ok_codes=(0, 1))

    clone(RUNTIME)
    for folder in sorted((ASSETS / MODELS).iterdir()):
        clone(f"{MODELS}/{folder.name}")
    dsq4("runtime-plan-present", "runtime", "acquire")
    dsq4("model-plan-present", "model", "acquire")
    dsq4("model-verify-full", "model", "verify", "--full")
    dsq4("agent-import", "agent-runtime", "import", str(ASSETS / "Tools/omp"))
    dsq4("setup-1", "setup")
    dsq4("setup-2", "setup")
    dsq4("agent-verify", "agent-runtime", "verify")
    dsq4("doctor", "doctor")
    dsq4("manifest-verify", "release-manifest", "--verify")
    dsq4("seal", "seal")
    dsq4("seal-verify", "seal", "--verify")

    adapter = roots["assets"] / RUNTIME / "install/gguf.py"
    original = adapter.read_bytes()
    adapter.write_bytes(original + b"\n# tampered\n")  # the clone's own blocks: the canonical runtime is untouched
    dsq4("seal-verify-tampered", "seal", "--verify", ok_codes=(1,))
    adapter.write_bytes(original)
    dsq4("seal-verify-restored", "seal", "--verify")

    chat = roots["data"] / "chats/c0000000000000000000000000000001"
    chat.mkdir(parents=True)
    (chat / "chat.json").write_text(json.dumps({"schema": 3, "id": chat.name, "title": "synthetic", "messages": []}))
    (roots["data"] / "state").mkdir(exist_ok=True)
    (roots["data"] / "state/telemetry-sessions").mkdir(exist_ok=True)
    (roots["data"] / "state/telemetry-sessions/x.jsonl").write_text('{"kind":"runtime"}\n')
    (roots["logs"] / "service.log").write_text("log\n")
    (roots["assets"] / "Scratch/m99-synthetic").mkdir(parents=True)
    (roots["assets"] / "Scratch/m99-synthetic/a.py").write_text("print(1)\n")
    (roots["cache"] / "bun-install-cache").mkdir(parents=True, exist_ok=True)
    dsq4("seal-verify-mutable-data", "seal", "--verify")
    dsq4("storage", "storage", "--json")

    leftovers = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.name.endswith((".partial", ".rejected")))
    result = {"ok": all(r["ok"] for r in summary), "steps": summary, "partial_files": leftovers,
              "app_untouched_note": "setup reports the installed app current for this checkout; it is not rebuilt"}
    (evidence / "summary.json").write_text(json.dumps(result, indent=1))
    print(json.dumps({"ok": result["ok"], "partial_files": leftovers}))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
