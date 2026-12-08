"""M9: long-context retrieval of facts placed near the BEGINNING of the prompt, against Q4's Splash (127.0.0.1:8130).

    python3 -B scripts/validate/quant/early_retrieval.py OUT_DIR SIZE [SIZE ...]      sizes in tokens, e.g. 32768 128000

M6's prefill.py places its needles at 35% and 70% depth. Here the same deterministic documents (prefill.document, a
different seed so the prompt is cold) carry two needles at 2% and 6% depth, then the whole log, then the question: the
answer depends on tokens about 120K positions before it at 128K. The cold request asks for the first; a follow-up in
the same conversation asks for the second (prefix reuse). Measurement is prefill.measure's, unchanged.
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "perf"))
import prefill  # noqa: E402

DEPTHS = (0.02, 0.06)


def early_document(size: int) -> dict:
    doc = prefill.document(size + 1)  # a different seed from M6's cold documents
    rng = random.Random(size * 104729 + 3)
    lines = [line for line in doc["text"].split("\n") if "access code of locker" not in line]
    lockers = (rng.randint(1000, 9999), rng.randint(1000, 9999))
    codes = tuple(f"{rng.choice(prefill.COLORS)}-{rng.randint(1000, 9999)}" for _ in lockers)
    for depth, locker, code in zip(DEPTHS, lockers, codes):
        lines.insert(int(len(lines) * depth), f"Entry {rng.randint(10, 99)}: the access code of locker {locker} is {code}.")
    question = f"\n\nThe text above is a log. What is the access code of locker {lockers[0]}? Answer with the code only."
    return {"text": "\n".join(lines), "question": question, "lockers": lockers, "codes": codes, "entries": len(lines)}


def main(out: str, sizes: list[int]) -> int:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = max(prefill.LOGS.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    for size in sizes:
        doc = early_document(size)
        messages = [{"role": "user", "content": doc["text"] + doc["question"]}]
        result = {"target_tokens": size, "depths": DEPTHS, "expected": doc["codes"]}
        result["cold"] = prefill.measure(messages, log)
        result["cold"]["correct"] = doc["codes"][0] in result["cold"]["answer"]
        follow = messages + [{"role": "assistant", "content": result["cold"]["answer"]},
                             {"role": "user", "content": f"And what is the access code of locker {doc['lockers'][1]}? Answer with the code only."}]
        result["follow_up"] = prefill.measure(follow, log)
        result["follow_up"]["correct"] = doc["codes"][1] in result["follow_up"]["answer"]
        print(json.dumps({"size": size, "prompt_tokens": (result["cold"]["usage"] or {}).get("prompt_tokens"),
                          "cold_correct": result["cold"]["correct"], "cold_answer": result["cold"]["answer"][:40],
                          "follow_correct": result["follow_up"]["correct"], "follow_answer": result["follow_up"]["answer"][:40],
                          "follow_cached": (result["follow_up"]["splash"] or {}).get("cached")}), flush=True)
        (out / f"early-{size}.json").write_text(json.dumps(result, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], [int(a) for a in sys.argv[2:]]))
