"""Release gate (M15): an existing DwarfStar Q4 installation plus a fresh checkout.

    python3 -B scripts/validate/release/second_checkout.py REF WORK EVIDENCE

Clones this repository at REF (a tag or commit) into WORK/checkout, points that checkout's app at WORK/app (its own
git-ignored config/local.json, so the installed ~/Applications app is never replaced), and runs ordinary
`bin/dsq4 setup` twice against this Mac's real Q4 roots: the shared models, runtime, agent copy and data. It
requires: setup succeeds; the checkout's links exist and point at the shared installation; the second run changes
nothing; doctor has no blocking or pending row; the release manifest verifies; no model, draft, runtime or agent file
was modified (mtimes), and Zed's settings and the installed app are byte-identical. With REF v0.1.0 it records the old
behaviour (expected to fail). WORK is removed at the end.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[3]
HOME = Path.home()
ASSETS = HOME / "AI/DwarfStar-Q4"
LINKS = ("acp/vendor/omp", "agent-tools/state", "agent-tools/cache")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shared_mtimes() -> dict:
    files = [p for root in ("Models", "Runtimes") for p in (ASSETS / root).rglob("*") if p.is_file()]
    files += [ASSETS / "Tools/omp/PROVENANCE.json", ASSETS / "Tools/omp/node_modules/@oh-my-pi/pi-coding-agent/dist/cli.js"]
    return {str(p): p.stat().st_mtime_ns for p in files}


def main(ref: str, work: Path, evidence: Path) -> int:
    work, evidence = work.resolve(), evidence.resolve()
    shutil.rmtree(work, ignore_errors=True)
    evidence.mkdir(parents=True, exist_ok=True)
    checkout = work / "checkout"
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(CODE), str(checkout)], check=True)
    subprocess.run(["git", "-C", str(checkout), "checkout", "-q", ref], check=True)
    (checkout / "config/local.json").write_text(json.dumps({"workstation_app": str(work / "app/DwarfStar Q4.app")}) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DSQ4_", "DWARFSTAR_"))}  # this Mac's real roots
    app = HOME / "Applications/DwarfStar Q4.app/Contents/MacOS/DwarfStarQ4"
    zed = HOME / ".config/zed/settings.json"
    before = {"mtimes": shared_mtimes(), "zed": sha(zed) if zed.is_file() else None, "app": sha(app) if app.is_file() else None,
              "canonical_links": {name: os.readlink(CODE / name) for name in LINKS if (CODE / name).is_symlink()}}

    def run(name, *args):
        result = subprocess.run([str(checkout / "bin/dsq4"), *args], cwd=checkout, env=env, capture_output=True, text=True)
        (evidence / f"{name}.txt").write_text(result.stdout + result.stderr)
        return result

    first, second = run("setup-1", "setup"), run("setup-2", "setup")
    doctor = run("doctor", "doctor")
    manifest = run("manifest-verify", "release-manifest", "--verify") if (checkout / "src/dsq4/release_manifest.py").is_file() else None
    links = {name: (os.readlink(checkout / name) if (checkout / name).is_symlink() else None) for name in LINKS}
    summary_line = next((l for l in doctor.stdout.splitlines() if " ready · " in l), "")
    after = {"mtimes": shared_mtimes(), "zed": sha(zed) if zed.is_file() else None, "app": sha(app) if app.is_file() else None,
             "canonical_links": {name: os.readlink(CODE / name) for name in LINKS if (CODE / name).is_symlink()}}
    second_steps = [l for l in second.stdout.splitlines() if l.startswith(("done", "would run", "failed"))]
    checks = {
        "setup_succeeds": first.returncode == 0,
        "links_present": all(links.values()) and links["acp/vendor/omp"] == str(ASSETS / "Tools/omp/node_modules/@oh-my-pi"),
        "second_run_changes_nothing": second.returncode == 0 and not [l for l in second_steps if "Workstation app" not in l],
        "doctor_all_ready": " 0 not yet validated" in summary_line and " 0 blocking" in summary_line and " 0 optional missing" in summary_line,
        "manifest_verifies": manifest is not None and manifest.returncode == 0,
        "no_shared_asset_modified": before["mtimes"] == after["mtimes"],
        "zed_unchanged": before["zed"] == after["zed"],
        "installed_app_unchanged": before["app"] == after["app"],
        "other_checkout_links_unchanged": before["canonical_links"] == after["canonical_links"],
    }
    result = {"ref": ref, "ok": all(checks.values()), "checks": checks, "links": links, "doctor": summary_line,
              "setup_1": [l for l in first.stdout.splitlines() if l and not l.startswith(" ")][:8],
              "setup_2": [l for l in second.stdout.splitlines() if l and not l.startswith(" ")][:8],
              "doctor_problems": [l for l in doctor.stdout.splitlines() if l[:1] in ("✗", "○", "!")]}
    (evidence / "summary.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print(json.dumps(result, indent=1, ensure_ascii=False))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])))
