#!/usr/bin/env python3
"""fake_loom_serve.py — a synthetic loom-serve for the L4 offline proofs.

Serves on 127.0.0.1:8402:
  GET  /v1/status           both model ids; registration state from the mode file
                            (ready -> both ready; failed -> the C2 arm-B error block
                            verbatim on inkling-apu-pool64-c2route)
  GET  /v1/models           both ids
  GET  /health, /readyz     200
  POST /v1/chat/completions "17 x 23" -> 391
The mode file (first argv) contains "ready" or "failed" and is re-read per request.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE_FILE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/l4proof/mode"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8402

C2_ERROR_BLOCK = {
    "registration": "failed",
    "error": {"code": 12,
              "message": "source operation `buffer.alloca.init` is not representable in a "
                         "portable command schedule"},
    "preparation_duration_ns": 4600189689,
    "compilation": {"commands": 286, "kernels": 948, "reused_kernels": 2406, "entries": 3354,
                    "workers": 8, "errors": 0, "warnings": 0},
    "parameters": {"primary": {"phase": "failed", "pinned": False},
                   "image": {"phase": "failed", "pinned": False}},
}
READY_LOOM = {
    "registration": "ready",
    "compilation": {"commands": 286, "kernels": 948, "reused_kernels": 2406, "entries": 3354,
                    "workers": 8, "errors": 0, "warnings": 0},
    "parameters": {"primary": {"phase": "ready", "pinned": True},
                   "image": {"phase": "ready", "pinned": True}},
}


def mode():
    try:
        return open(MODE_FILE).read().strip()
    except OSError:
        return "failed"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health" or self.path == "/readyz":
            self._send(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self._send(200, {"data": [{"id": "inkling-apu-pool64-c2route"},
                                      {"id": "inkling-apu-pool64-d3-rebased"}]})
        elif self.path == "/v1/status":
            m = mode()
            loom_b = dict(C2_ERROR_BLOCK) if m == "failed" else dict(READY_LOOM)
            self._send(200, {"data": [
                {"id": "inkling-apu-pool64-c2route", "context_length": 196608, "loom": loom_b},
                {"id": "inkling-apu-pool64-d3-rebased", "context_length": 196608,
                 "loom": dict(READY_LOOM)}],
                "server": {"worker_count": 8, "model_capacity": 32,
                           "resources": {"pools": [{"memory": {"retained": {"limit_bytes": 68719476736}}}]}}})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/v1/chat/completions":
            self._send(200, {"choices": [{"message": {"content": "391"},
                                          "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 10, "completion_tokens": 3}})
        elif self.path == "/tokenize":
            self._send(200, {"tokens": [1, 2, 3]})
        else:
            self._send(404, {"error": "not found"})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print("fake loom-serve on 127.0.0.1:%d (mode file %s)" % (PORT, MODE_FILE), flush=True)
    srv.serve_forever()