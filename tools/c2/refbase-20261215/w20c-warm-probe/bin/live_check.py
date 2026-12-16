#!/usr/bin/env python3
"""live_check.py — exercise warm_probe.py's `live` mode against a stub loom-serve (W20-C).

Why this exists: warm_probe.py's own `--selftest` is network-free by design (it replays saved
/v1/status bodies through `--mode status-json`), so it cannot cover the branch that actually talks
to a service. W20-C had no card and no service, so this harness stands up a stub HTTP server on
127.0.0.1 that answers `GET /v1/status` with a status body assembled from the repo's saved fixtures
and `POST /v1/chat/completions` with a canned body, then runs the real CLI in --mode live and prints
(rc, verdict). The receipts it writes are committed next to it under ../records/.

Usage:
  live_check.py <case> <out-receipt>        default case: warm
  cases: warm | cold | probe-failed | registration-failed | unreachable

`unreachable` runs with no server at all (port 1), which is how the REGISTRATION-TIMEOUT branch is
covered without waiting out a 900 s poll. Stdlib-only, python3.
"""
import copy
import http.server
import json
import os
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
# HERE = tools/c2/refbase-<date>/<lane>/bin -> the repo root is four levels up
REPO = os.path.abspath(os.path.join(HERE, *([".."] * 5)))
WARM_PROBE = os.path.join(REPO, "tools", "c2", "windowlib", "warm_probe.py")
FIXTURES = {
    "active": os.path.join(REPO, "tools/c2/refbase-20261215/w18a-deck-deploy/evidence/"
                                  "casper-work/status_soak_r1.json"),
    "inactive": os.path.join(REPO, "tools/c2/apu192k-20261203/attempts/attempt2/"
                                    "status-SMK-B.json"),
}
PROBE_BODY = {"choices": [{"index": 0,
                           "message": {"role": "assistant", "content": "READY"},
                           "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 8, "completion_tokens": 8, "total_tokens": 16}}
PORTS = {"warm": 8941, "cold": 8942, "probe-failed": 8943, "registration-failed": 8944}


def status_doc(kind):
    """The /v1/status body a case serves, built from the repo's saved fixtures."""
    if kind == "registration-failed":
        doc = copy.deepcopy(json.load(open(FIXTURES["active"])))
        doc["data"][0]["loom"]["registration"] = "failed"
        doc["data"][0]["loom"]["error"] = {
            "code": 12,
            "message": "source operation 'buffer.alloca.init' is not representable in a portable "
                       "command schedule"}
        return doc
    return json.load(open(FIXTURES["active" if kind != "cold" else "inactive"]))


class Stub(http.server.BaseHTTPRequestHandler):
    status_json = "{}"
    probe_code = 200
    probe_body = "{}"

    def log_message(self, *args):
        pass

    def _send(self, code, body):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, self.status_json) if self.path == "/v1/status" else self._send(404, "{}")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        request = json.loads(self.rfile.read(length) or b"{}")
        # The stub only answers a well-formed probe; anything else is a server-side failure, which
        # is what makes the PROBE-FAILED case a real one rather than a stubbed verdict.
        ok = (self.path == "/v1/chat/completions" and request.get("max_tokens") == 8
              and request.get("temperature") == 0
              and request.get("messages", [{}])[0].get("content") == "Reply with exactly: READY")
        self._send(self.probe_code if ok else 400,
                   self.probe_body if ok else json.dumps({"error": "unexpected probe: %s" % request}))


def run_case(case, out_path):
    if case == "unreachable":
        url, server = "http://127.0.0.1:1", None
    else:
        doc = status_doc({"warm": "active", "cold": "cold", "probe-failed": "active",
                          "registration-failed": "registration-failed"}[case])
        Stub.status_json = json.dumps(doc)
        Stub.probe_code = 500 if case == "probe-failed" else 200
        Stub.probe_body = (json.dumps({"error": "model residency is waiting for capacity"})
                           if case == "probe-failed" else json.dumps(PROBE_BODY))
        server = http.server.HTTPServer(("127.0.0.1", PORTS[case]), Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:%d" % PORTS[case]
    try:
        proc = subprocess.run([sys.executable, WARM_PROBE, "--url", url, "--model-any",
                               "--timeout", "2", "--interval", "0.5", "--out", out_path],
                              capture_output=True, text=True, timeout=120)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
    receipt = json.load(open(out_path))
    return proc.returncode, receipt


def main(argv):
    cases = argv[1:] or ["warm", "cold", "probe-failed", "registration-failed", "unreachable"]
    rc_all = 0
    for case in cases:
        out = os.path.join(HERE, "..", "records", "live-%s.json" % case)
        if not os.path.isdir(os.path.dirname(out)):
            sys.stderr.write("live_check: no records dir at %s\n" % os.path.dirname(out))
            return 2
        rc, receipt = run_case(case, out)
        print("%-22s rc=%-3s verdict=%-22s ready=%-5s warm=%-5s forced=%-5s probe_rc=%s"
              % (case, rc, receipt["verdict"], receipt["ready"], receipt["warm"],
                 receipt["activation_forced"], receipt["probe_rc"]))
        if receipt["exit_code"] != rc:
            sys.stderr.write("live_check: %s exit_code %r != process rc %s\n"
                             % (case, receipt["exit_code"], rc))
            rc_all = 1
    return rc_all


if __name__ == "__main__":
    sys.exit(main(sys.argv))
