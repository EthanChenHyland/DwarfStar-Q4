"""M8 audit proxy (validation only): one loopback port with two jobs.

    python3 -B scripts/validate/harness/audit_proxy.py PORT OUT_DIR [--capture]

* As HTTP_PROXY/HTTPS_PROXY for a harness: every proxied request (CONNECT host:port, or an absolute http:// URL) is an
  attempt to reach another host. It is logged to OUT_DIR/external.jsonl and refused with 403; nothing is forwarded.
* As a model base URL (relative paths, with --capture): requests are forwarded to Q4's Splash on 127.0.0.1:8130 and
  streamed back unchanged; each request body is saved with `reasoning_content` replaced by its length, so the
  request shape can be compared without keeping reasoning text.
"""
import http.client
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM = ("127.0.0.1", 8130)
lock = threading.Lock()


def redact(body):
    for message in body.get("messages", []) if isinstance(body, dict) else []:
        for key in ("reasoning_content", "reasoning", "reasoning_text"):
            if isinstance(message.get(key), str):
                message[key] = f"<{len(message[key])} chars>"
    return body


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    out: Path
    capture = False
    counter = [0]

    def log_message(self, *args):
        pass

    def external(self):
        with lock, (self.out / "external.jsonl").open("a") as handle:
            handle.write(json.dumps({"t": time.time(), "method": self.command, "target": self.path,
                                     "user_agent": self.headers.get("User-Agent")}) + "\n")
        self.send_response(403)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_CONNECT(self):
        self.external()

    def forward(self):
        if not self.path.startswith("/"):
            return self.external()
        length = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(length) if length else b""
        if self.capture and data:
            with lock:
                self.counter[0] += 1
                index = self.counter[0]
            try:
                body = redact(json.loads(data))
            except ValueError:
                body = {"__non_json_bytes": len(data)}
            (self.out / f"request-{index:04d}.json").write_text(json.dumps({"t": time.time(), "path": self.path,
                                                                           "headers": dict(self.headers), "body": body}, indent=1))
        upstream = http.client.HTTPConnection(*UPSTREAM, timeout=3600)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection", "accept-encoding")}
        upstream.request(self.command, self.path, body=data or None, headers=headers)
        response = upstream.getresponse()
        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() not in ("transfer-encoding", "connection", "content-length"):
                self.send_header(key, value)
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        while True:
            chunk = response.read1(65536)
            if not chunk:
                break
            self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")
        upstream.close()

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = forward


def main(port, out, capture=False):
    Handler.out = Path(out)
    Handler.out.mkdir(parents=True, exist_ok=True)
    Handler.capture = capture
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
    print(json.dumps({"listening": int(port), "out": str(out), "capture": capture}), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--capture" in sys.argv[3:])
