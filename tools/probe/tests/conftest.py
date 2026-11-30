"""Shared fixtures: a local stub loom-serve over http.server in a thread.

No network, no card. Routes are plain callables:
    handler(method, body_dict, headers_lower) -> (status, payload)
where payload is a JSON-able object (served as application/json) or a list
of ``(delay_s, event_dict)`` tuples (served as an SSE stream, terminated by
``data: [DONE]``). Every request is recorded in ``server.requests`` with
method, path, body and lower-cased headers, so tests can assert on exactly
what went over the wire.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Tuple

import pytest

Route = Callable[[str, Any, Dict[str, str]], Tuple[int, Any]]


class StubServer:
    def __init__(self, routes: Dict[str, Route]) -> None:
        self._routes = routes
        self.requests: List[Dict[str, Any]] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # silence
                pass

            def do_GET(self) -> None:  # noqa: N802
                self._route("GET", None)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = None
                self._route("POST", body)

            def _route(self, method: str, body: Any) -> None:
                server.requests.append({
                    "method": method,
                    "path": self.path,
                    "body": body,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                })
                handler = server._routes.get(self.path.split("?")[0])
                if handler is None:
                    server._send_json(self, 404, {"error": "no route for %s" % self.path})
                    return
                status, payload = handler(method, body,
                                          {k.lower(): v
                                           for k, v in self.headers.items()})
                if isinstance(payload, list) and payload and \
                        isinstance(payload[0], tuple):
                    server._send_sse(self, status, payload)
                else:
                    server._send_json(self, status, payload)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever,
                                        daemon=True)

    def start(self) -> "StubServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    # -- writer helpers; `h` is the live BaseHTTPRequestHandler -------------
    def _send_json(self, h: BaseHTTPRequestHandler, status: int,
                   obj: Any) -> None:
        data = json.dumps(obj).encode("utf-8")
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def _send_sse(self, h: BaseHTTPRequestHandler, status: int,
                  events: List[Tuple[float, Dict[str, Any]]]) -> None:
        if status != 200:
            self._send_json(h, status, {"error": "sse route returned %d" % status})
            return
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.end_headers()
        for delay, ev in events:
            if delay:
                time.sleep(delay)
            h.wfile.write(("data: " + json.dumps(ev) + "\n\n").encode("utf-8"))
            h.wfile.flush()
        h.wfile.write(b"data: [DONE]\n\n")
        h.wfile.flush()


@pytest.fixture
def make_server():
    """Build a stub server with the given routes; all are stopped at teardown."""
    servers: List[StubServer] = []

    def _make(routes: Dict[str, Route]) -> StubServer:
        s = StubServer(routes).start()
        servers.append(s)
        return s

    yield _make
    for s in servers:
        s.stop()
