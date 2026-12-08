"""M8 model-free runaway simulation: a loopback OpenAI-compatible endpoint that streams one pathological response.

    python3 -B scripts/validate/harness/fake_stream.py PORT OUT_DIR reasoning|content [WORDS]

Every /v1/chat/completions request gets the same deterministic stream, like M7's repetition-guard fixtures: a paragraph
repeated in the reasoning channel (`reasoning`) or the reply channel (`content`) until WORDS words, then
finish_reason "length". Each request is logged (time, message count, max tokens) so a harness's reaction (stop,
continue, retry) can be counted. No model is involved.
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PARAGRAPH = ("Let me reconsider the approach once more. The function needs to handle the edge case first, then the "
             "main loop, and finally the return value. I should check the edge case again before writing anything. ")
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    out: Path
    channel = "reasoning"
    words = 12000

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({"object": "list", "data": [{"id": "qwen4-35b-a3b", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        started = time.time()
        sent, finished = 0, "length"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        tokens = PARAGRAPH.split(" ")
        try:
            while sent < self.words:
                piece = " ".join(tokens[sent % len(tokens):sent % len(tokens) + 8]) + " "
                sent += 8
                delta = {"reasoning_content": piece} if self.channel == "reasoning" else {"content": piece}
                chunk = {"id": "fake", "object": "chat.completion.chunk", "model": "qwen4-35b-a3b",
                         "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.flush()
                time.sleep(0.002)
            end = {"id": "fake", "object": "chat.completion.chunk", "model": "qwen4-35b-a3b",
                   "choices": [{"index": 0, "delta": {}, "finish_reason": finished}],
                   "usage": {"prompt_tokens": 1000, "completion_tokens": int(sent * 1.3), "total_tokens": 1000 + int(sent * 1.3)}}
            self.wfile.write(b"data: " + json.dumps(end).encode() + b"\n\ndata: [DONE]\n\n")
            self.wfile.flush()
            outcome = "completed"
        except (BrokenPipeError, ConnectionResetError):
            outcome = "client_closed"
        with lock, (self.out / "requests.jsonl").open("a") as handle:
            handle.write(json.dumps({"t": started, "elapsed_s": round(time.time() - started, 2), "messages": len(data.get("messages", [])),
                                     "max_completion_tokens": data.get("max_completion_tokens"), "words_sent": sent,
                                     "outcome": outcome}) + "\n")


def main(port, out, channel, words=12000):
    Handler.out = Path(out)
    Handler.out.mkdir(parents=True, exist_ok=True)
    Handler.channel, Handler.words = channel, int(words)
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
    print(json.dumps({"listening": int(port), "channel": channel, "words": int(words)}), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(*sys.argv[1:])
