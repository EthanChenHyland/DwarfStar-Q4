"""M11: how much of what Q4's agent generates is copied verbatim from text it already has: the question Burst
Speculative Editing (and Splash's own prompt lookup) can only help with.

    <runtime python> -I -B scripts/validate/burst/edit_corpus.py TOKENIZER_JSON OUT.json EVENTS...

Each ACP event log (Q4's validation recordings, .jsonl or .jsonl.gz) is replayed in order. The context grows by the
user's prompts, every tool result exactly as the harness returned it, and everything the model emitted before. Each
model output segment (a request's reasoning, its reply text, and each tool argument: replace's old_string and
new_string, write's content, bash's command) is tokenized with Qwen4's tokenizer and, token by token, matched
greedily against the context before it: a copied run is a stretch of output tokens that occurred contiguously earlier
(at least 3 tokens, the minimum Splash's lookup and DankAttn's index use). Only counts and lengths are written; no
text, and reasoning is never stored.
"""
import gzip
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

MIN_RUN = 3
BUCKETS = [(0, 8), (8, 16), (16, 32), (32, 64), (64, 128), (128, 10**9)]


class Context:
    """The tokens seen so far and a 3-gram index over them, for longest-run matching."""

    def __init__(self):
        self.tokens: list[int] = []
        self.index: dict[tuple, list[int]] = defaultdict(list)

    def extend(self, ids):
        start = len(self.tokens)
        self.tokens.extend(ids)
        for p in range(max(start - MIN_RUN + 1, 0), len(self.tokens) - MIN_RUN + 1):
            self.index[tuple(self.tokens[p:p + MIN_RUN])].append(p)

    def runs(self, ids):
        """Greedy left-to-right longest copied runs of `ids` against the context: [(start, length)], plus novel tokens."""
        out, i = [], 0
        while i < len(ids):
            best = 0
            for p in self.index.get(tuple(ids[i:i + MIN_RUN]), [])[-64:]:  # the 64 latest occurrences, as lookups bound it
                n = 0
                while i + n < len(ids) and p + n < len(self.tokens) and self.tokens[p + n] == ids[i + n]:
                    n += 1
                best = max(best, n)
            if best >= MIN_RUN:
                out.append((i, best))
                i += best
            else:
                i += 1
        return out


def events(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as stream:
        for line in stream:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(text_of(c.get("text") if isinstance(c, dict) and "text" in c else c.get("content") if isinstance(c, dict) else c)
                       for c in content)
    if isinstance(content, dict):
        return text_of(content.get("text") or content.get("content") or "")
    return ""


def new_stats() -> dict:
    return {"sessions": 0, "replace_calls": 0, "replace_failed": 0, "write_calls": 0, "replace_sizes": [], "new_from_old": 0,
            "new_tokens_total": 0,
            "segments": defaultdict(lambda: {"count": 0, "tokens": 0, "copied": 0, "sizes": [],
                                             "runs": defaultdict(lambda: {"n": 0, "tokens": 0})})}


def replay(path: Path, tok, stats: dict):
    ctx = Context()
    encode = lambda s: tok.encode(s, add_special_tokens=False).ids if s else []  # noqa: E731
    calls: dict[str, dict] = {}
    pending = {"reasoning": [], "reply": []}

    def flush():
        for kind in ("reasoning", "reply"):
            if pending[kind]:
                segment(kind, "".join(pending[kind]))
                pending[kind] = []

    def segment(kind, text, extra=None):
        ids = encode(text)
        if not ids:
            return
        runs = ctx.runs(ids)
        row = stats["segments"][kind]
        row["count"] += 1
        row["tokens"] += len(ids)
        row["copied"] += sum(n for _, n in runs)
        for _, n in runs:
            for low, high in BUCKETS:
                if low <= n < high:
                    row["runs"][f"{low}-{high if high < 10**9 else ''}"]["n"] += 1
                    row["runs"][f"{low}-{high if high < 10**9 else ''}"]["tokens"] += n
        row["sizes"].append(len(ids))
        if extra:
            extra(ids, runs)
        ctx.extend(ids)

    for e in events(path):
        sent = (e.get("sent") or {}).get("params") or {}
        if (e.get("sent") or {}).get("method") == "session/prompt":
            flush()
            ctx.extend(encode(text_of(sent.get("prompt"))))
            continue
        update = ((e.get("received") or {}).get("params") or {}).get("update") or {}
        kind = update.get("sessionUpdate")
        if kind == "agent_thought_chunk":
            pending["reasoning"].append(text_of(update.get("content")))
        elif kind == "agent_message_chunk":
            pending["reply"].append(text_of(update.get("content")))
        elif kind in ("tool_call", "tool_call_update"):
            cid = update.get("toolCallId")
            call = calls.setdefault(cid, {"done": False})
            if isinstance(update.get("rawInput"), dict) and update["rawInput"]:
                call["input"] = update["rawInput"]
            if update.get("status") in ("completed", "failed") and not call["done"]:
                flush()
                call["done"] = True
                args = call.get("input") or {}
                if "old_string" in args:
                    stats["replace_calls"] += 1
                    stats["replace_failed"] += update.get("status") == "failed"
                    sizes = {}
                    segment("old_string", args.get("old_string") or "", lambda ids, r: sizes.__setitem__("old", len(ids)))
                    old_ids = encode(args.get("old_string") or "")

                    def new_vs_old(ids, runs, old_ids=old_ids):
                        sizes["new"] = len(ids)
                        # the share of new_string that is old_string's own text, by the same greedy match
                        local = Context()
                        local.extend(old_ids)
                        stats["new_from_old"] += sum(n for _, n in local.runs(ids))
                        stats["new_tokens_total"] += len(ids)
                    segment("new_string", args.get("new_string") or "", new_vs_old)
                    stats["replace_sizes"].append(sizes)
                elif "content" in args:
                    stats["write_calls"] += 1
                    segment("write_content", args.get("content") or "")
                elif "command" in args:
                    segment("bash_command", args.get("command") or "")
                result = text_of((update.get("rawOutput") or {}).get("content") if isinstance(update.get("rawOutput"), dict) else update.get("content"))
                ctx.extend(encode(result))
    flush()


def summarize(stats: dict) -> dict:
    out = {"sessions": stats["sessions"], "replace_calls": stats["replace_calls"], "replace_failed": stats["replace_failed"],
           "write_calls": stats["write_calls"]}
    olds = [s["old"] for s in stats["replace_sizes"] if "old" in s]
    news = [s["new"] for s in stats["replace_sizes"] if "new" in s]
    out["old_string_tokens"] = {"median": statistics.median(olds) if olds else None, "mean": round(statistics.mean(olds), 1) if olds else None,
                                "p90": sorted(olds)[int(0.9 * (len(olds) - 1))] if olds else None, "max": max(olds, default=None)}
    out["new_string_tokens"] = {"median": statistics.median(news) if news else None, "mean": round(statistics.mean(news), 1) if news else None,
                                "p90": sorted(news)[int(0.9 * (len(news) - 1))] if news else None, "max": max(news, default=None)}
    out["new_string_share_copied_from_old_string"] = round(stats["new_from_old"] / stats["new_tokens_total"], 3) if stats["new_tokens_total"] else None
    total_tokens = sum(r["tokens"] for r in stats["segments"].values())
    out["output_tokens_total"] = total_tokens
    out["segments"] = {}
    for kind, row in stats["segments"].items():
        out["segments"][kind] = {"count": row["count"], "tokens": row["tokens"], "share_of_output": round(row["tokens"] / total_tokens, 3) if total_tokens else None,
                                 "copied_share": round(row["copied"] / row["tokens"], 3) if row["tokens"] else None,
                                 "median_size": statistics.median(row["sizes"]) if row["sizes"] else None,
                                 "copied_runs_by_length": {k: dict(v) for k, v in row["runs"].items()}}
    def tokens_in_runs(at_least):
        return sum(v["tokens"] for row in stats["segments"].values() for k, v in row["runs"].items() if int(k.split("-")[0]) >= at_least)
    out["output_tokens_in_copied_runs"] = {f">={n}": tokens_in_runs(n) for n in (0, 8, 16, 32, 64, 128)}
    out["share_of_output_in_copied_runs"] = {k: round(v / total_tokens, 3) for k, v in out["output_tokens_in_copied_runs"].items()} if total_tokens else {}
    return out


def main(tokenizer: str, out: str, paths: list[str]) -> int:
    from tokenizers import Tokenizer  # the runtime's Python has it; the analysis itself needs only .encode(...).ids

    tok = Tokenizer.from_file(tokenizer)
    stats = new_stats()
    for p in paths:
        replay(Path(p), tok, stats)
        stats["sessions"] += 1
    result = summarize(stats)
    Path(out).write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: result[k] for k in ("sessions", "replace_calls", "write_calls", "old_string_tokens", "new_string_tokens",
                                             "new_string_share_copied_from_old_string", "output_tokens_total", "share_of_output_in_copied_runs")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
