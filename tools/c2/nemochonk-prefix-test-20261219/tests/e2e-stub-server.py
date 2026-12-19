#!/usr/bin/env python3
"""Integration test for the NemoChonk prefix-test kit: the real client and the real analyzer
against a stub loom-serve.

The stub implements the three HTTP endpoints `client.py` talks to, plus a prefix cache that
follows the documented rule (docs/PREFIX-CACHE-1151.md; prefix_cache.c:135-140 and
service.c:650-655 in the 0.3.1-dev source at /home/austinsr/prefix-src/hrx):

  * a prompt of N tokens yields one record of floor(N / prefill_capacity) * prefill_capacity
    tokens (a prompt of <= one chunk has only its final epoch and is never captured);
  * a request is answered from the longest stored record that is a strict prefix of its prompt;
  * the table holds at most `prefix_cache_capacity` records; the oldest is evicted first.

For each deck arm (cap 16 and cap 64 at draft_depth 7, plus cap 16 at draft_depth 0) the test
starts the stub, runs `client.py --mode prefix` and `--mode draft` as subprocesses, writes
`meta.json` in the layout window.sh produces, and finally runs `analyze.py --run-dir` on the
tree. That exercises the whole chain - prompt construction, SSE parsing, usage/cached_tokens
extraction, telemetry sampling, the result files and the verdict logic - against data whose
correct answer is known by construction: the cap-16 arm must show 16 retained records and
evicted probes, the cap-64 arm 23 retained records and retained probes, and the verdict must be
CONFIRMED.

Usage:
  tests/e2e-stub-server.py                      # exit 0 on pass, 1 on any failure
  TMPDIR=/path tests/e2e-stub-server.py         # choose where the scratch tree goes
"""

import http.server
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIENT = os.path.join(KIT, "client.py")
ANALYZE = os.path.join(KIT, "analyze.py")
CHECK_DECKS = os.path.join(KIT, "check-decks.py")
PREFILL_CAPACITY = 4096
TOKEN_SECONDS = 0.002          # stub pacing: ~500 tok/s, so decode numbers are finite
# (deck, prefix_cache_capacity, draft_depth) - the three arms the window can run
DECKS = [("nemochonk-p16-d7", 16, 7), ("nemochonk-p64-d7", 64, 7), ("nemochonk-p16-d0", 16, 0)]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def record_depth(prompt_tokens, chunk=PREFILL_CAPACITY):
    """The capture rule: only complete non-final epochs are ever recorded."""
    if prompt_tokens is None or prompt_tokens <= chunk:
        return 0
    return (int(prompt_tokens) // chunk) * chunk


class StubHandler(http.server.BaseHTTPRequestHandler):
    """One stub class per deck; `capacity`, `entries`, `model_id`, `requests` are class attrs."""

    protocol_version = "HTTP/1.1"
    capacity = 16
    entries = []               # [(prompt_text, record_tokens)], oldest first
    model_id = "stub-model"
    requests = []              # [("models"|"chat"|"logz", detail), ...]

    def log_message(self, *args):                       # keep the test output readable
        pass

    def _reply(self, code, body, content_type="application/json", chunked=False, delay=0.0):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if not chunked:
            self.wfile.write(raw)
            self.wfile.flush()
            return
        for line in body.splitlines():                   # one SSE event per chunk, paced
            payload = (line + "\n").encode("utf-8")
            self.wfile.write(b"%x\r\n%s\r\n" % (len(payload), payload))
            self.wfile.flush()
            if delay:
                time.sleep(delay)
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    # -- GET /v1/models and GET /logz/stream ------------------------------------------------
    def do_GET(self):
        if self.path.startswith("/v1/models"):
            self.requests.append(("models", self.model_id))
            self._reply(200, json.dumps({"object": "list",
                                         "data": [{"id": self.model_id, "object": "model",
                                                   "status": "ready"}]}))
        elif self.path.startswith("/logz/stream"):
            self.requests.append(("logz", self.model_id))
            self._reply(200, "data: " + json.dumps({
                "event": "text_memory",
                "pool": {"capacity_tokens": 1048576, "used_tokens": 0},
                "session_cache": {"capacity": 5, "endpoints": 0},
                "prefix_cache": {"capacity": self.capacity, "endpoints": len(self.entries)},
                "cache_target_bytes": 2147483648}) + "\n\n", "text/event-stream")
        else:
            self._reply(404, json.dumps({"error": "no route"}))

    # -- POST /v1/chat/completions ----------------------------------------------------------
    def _cached(self, prompt, prompt_tokens):
        """Longest stored record that is a strict token prefix of this prompt."""
        return max([record for text, record in self.entries
                    if record < prompt_tokens and prompt.startswith(text)] or [0])

    def _capture(self, prompt, prompt_tokens):
        """Store the record this prompt produces; evict the oldest beyond capacity."""
        record = record_depth(prompt_tokens)
        if not record or any(text == prompt for text, _ in self.entries):
            return
        self.entries.append((prompt, record))
        while len(self.entries) > self.capacity:
            self.entries.pop(0)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._reply(400, json.dumps({"error": "bad json"}))
            return
        if not self.path.startswith("/v1/chat/completions"):
            self._reply(404, json.dumps({"error": "no route"}))
            return
        prompt = ((body.get("messages") or [{}])[0] or {}).get("content") or ""
        max_tokens = int(body.get("max_tokens") or 1)
        prompt_tokens = int(round(load_module("nemo_client", CLIENT)
                                       .estimate_tokens(prompt)))
        cached = self._cached(prompt, prompt_tokens)
        self._capture(prompt, prompt_tokens)          # registered at admission, pre-generation
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": max_tokens,
                 "cached_tokens": cached}
        self.requests.append(("chat", prompt_tokens))
        if not body.get("stream"):
            self._reply(200, json.dumps({"choices": [{"message": {"content": "stub"}}],
                                         "usage": usage}))
        else:
            events = [{"choices": [{"delta": {"content": "stub "}}]} for _ in range(max_tokens)]
            events.append({"choices": [], "usage": usage})
            payload = "".join("data: " + json.dumps(e) + "\n" for e in events) + "data: [DONE]\n"
            self._reply(200, payload, "text/event-stream", chunked=True, delay=TOKEN_SECONDS)


class StubServer:
    """Context manager: a fresh stub (own cache and model id) on a free localhost port."""

    def __init__(self, capacity, model_id):
        self.handler = type("Stub", (StubHandler,), {"capacity": capacity, "entries": [],
                                                     "model_id": model_id, "requests": []})
        self.server = None
        self.thread = None
        self.base_url = ""

    def __enter__(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self.handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        return False


def write_meta(directory, deck, capacity, depth, model_id, sha_seed=None):
    """Write meta.json in the layout window.sh writes (its own writer is covered by
    `window.sh --selftest`)."""
    payload = {"deck": deck, "deck_file": os.path.join(KIT, "decks", f"{deck}.json"),
               "deck_sha256": sha_seed or ("0" * 64), "prefix_cache_capacity": capacity,
               "draft_depth": depth, "status": "ok", "ready_seconds": 4, "model_id": model_id,
               "started_utc": "2026-12-19T00:00:00Z", "finished_utc": "2026-12-19T00:10:00Z",
               "serve_log": os.path.join(directory, "serve.log")}
    path = os.path.join(directory, "meta.json")
    with open(path, "w") as fh:
        json.dump(payload, fh, indent=1, sort_keys=True)
        fh.write("\n")
    return path


def run_client(args):
    completed = subprocess.run([sys.executable, CLIENT] + args, capture_output=True, text=True,
                               timeout=600)
    return completed.returncode, completed.stdout


class Checks:
    def __init__(self):
        self.total = 0
        self.failures = []

    def check(self, name, condition, detail=""):
        self.total += 1
        if condition:
            print(f"ok   {name}")
        else:
            print(f"FAIL {name} {detail}")
            self.failures.append(name)

    def report(self):
        print(f"e2e stub-server test: {'PASS' if not self.failures else 'FAIL'} "
              f"({self.total} checks, {len(self.failures)} failure(s))")
        return 0 if not self.failures else 1


def run_arm(checks, root, deck, capacity, depth):
    """Run one deck window against a fresh stub and assert what the stub promised."""
    with StubServer(capacity, f"stub-{deck}") as stub:
        directory = os.path.join(root, f"run-{deck}")
        os.makedirs(directory, exist_ok=True)
        write_meta(directory, deck, capacity, depth, stub.handler.model_id)

        rc, prefix_out = run_client(["--mode", "prefix", "--deck", deck,
                                     "--base-url", stub.base_url,
                                     "--out", os.path.join(directory, "prefix.json")])
        checks.check(f"{deck}: client --mode prefix exits 0", rc == 0, f"rc={rc}")
        checks.check(f"{deck}: one client report line per planned request (26)",
                     len(re.findall(r"^\[\s*(?:chain|fan|probe)\s+\d+\] prompt=\d+", prefix_out,
                                    flags=re.M)) == 26, prefix_out[:200])
        rc, draft_out = run_client(["--mode", "draft", "--deck", deck,
                                    "--base-url", stub.base_url,
                                    "--out", os.path.join(directory, "draft.json")])
        checks.check(f"{deck}: client --mode draft exits 0", rc == 0, f"rc={rc}")
        checks.check(f"{deck}: draft client reports the measured slots",
                     bool(re.search(r"\[draft m1\] prompt=\d+ completion=\d+ "
                                    r"decode_tok_s=[\d.]+ wall_tok_s=[\d.]+ "
                                    r"prefill_tok_s=[\d.]+", draft_out)), draft_out[:200])

        expected_chats = 29   # 26 prefix requests + the draft warm-up and two measured slots
        checks.check(f"{deck}: the stub served every chat request it was asked for",
                     len([k for k, _ in stub.handler.requests if k == "chat"]) == expected_chats,
                     f"{len(stub.handler.requests)} != {expected_chats}")

    with open(os.path.join(directory, "prefix.json")) as fh:
        prefix_doc = json.load(fh)
    checks.check(f"{deck}: every recorded request has HTTP 200 and usage",
                 all(r.get("status") == 200 and (r.get("usage") or {}).get("prompt_tokens")
                     for r in prefix_doc["requests"]), json.dumps(prefix_doc["requests"][:1])[:200])
    prompts = [r for r in prefix_doc["requests"] if r["phase"] in ("chain", "fan")]
    capturable = sum(1 for r in prompts if record_depth(r["usage"]["prompt_tokens"]))
    expected_entries = min(capacity, capturable)
    checks.check(f"{deck}: the stub kept exactly prefix_cache_capacity-worth of records",
                 len(stub.handler.entries) == expected_entries,
                 f"stub={len(stub.handler.entries)} expected={expected_entries}")
    first = prefix_doc["requests"][0]["telemetry"]["prefix_cache"]
    checks.check(f"{deck}: paired telemetry reports capacity={capacity} after the first request",
                 first.get("capacity") == capacity and first.get("endpoints") == 1,
                 json.dumps(first)[:160])
    return prefix_doc


def main():
    root_base = os.environ.get("TMPDIR", os.path.join(KIT, "tmp"))
    os.makedirs(root_base, exist_ok=True)
    root = tempfile.mkdtemp(prefix="e2e-", dir=root_base)
    checks = Checks()
    try:
        # 1. the kit's own checker must accept every deck the window can run
        completed = subprocess.run([sys.executable, CHECK_DECKS, "--decks-dir",
                                    os.path.join(KIT, "decks"), "--quiet"],
                                   capture_output=True, text=True)
        checks.check("check-decks.py accepts the kit decks", completed.returncode == 0,
                     (completed.stdout + completed.stderr)[:300])

        # 2. the arms this test drives are the arms the kit ships, with the declared numbers
        for deck, capacity, depth in DECKS:
            with open(os.path.join(KIT, "decks", f"{deck}.json")) as fh:
                definition = json.load(fh)["definition"]
            checks.check(f"{deck}.json declares prefix_cache_capacity={capacity} draft_depth={depth}",
                         [definition["prefix_cache_capacity"], definition["draft_depth"]] ==
                         [capacity, depth], json.dumps(definition)[:160])

        # 3. drive a window per arm against the stub
        for deck, capacity, depth in DECKS:
            run_arm(checks, root, deck, capacity, depth)

        # 4. analyze the tree exactly the way window.sh does
        out_json = os.path.join(root, "analysis.json")
        completed = subprocess.run([sys.executable, ANALYZE, "--run-dir", root,
                                    "--json", out_json], capture_output=True, text=True)
        checks.check("analyze.py --run-dir --json exits 0", completed.returncode == 0,
                     (completed.stdout + completed.stderr)[:300])
        summary = json.load(open(out_json)) if os.path.exists(out_json) else {}
        checks.check("analysis.json covers all three decks",
                     sorted(d["deck"] for d in summary.get("decks", [])) ==
                     sorted(d for d, _, _ in DECKS), str(summary)[:160])
        verdicts = summary.get("verdicts", {})

        checks.check("prefix lever verdict is CONFIRMED",
                     verdicts.get("prefix_cache_capacity", {}).get("verdict", "")
                     .startswith("CONFIRMED"), json.dumps(verdicts)[:300])
        checks.check("evidence cites 23 vs 16 retained records",
                     any("23 vs 16" in e
                         for e in verdicts.get("prefix_cache_capacity", {}).get("evidence", [])),
                     json.dumps(verdicts.get("prefix_cache_capacity", {}).get("evidence"))[:300])
        checks.check("draft lever verdict is derived, not UNTESTED",
                     verdicts.get("draft_depth", {}).get("verdict", "") != "UNTESTED",
                     json.dumps(verdicts.get("draft_depth"))[:200])

        by_deck = {d["deck"]: d for d in summary.get("decks", [])}
        for deck, capacity, _ in DECKS:
            entry = by_deck.get(deck) or {}
            with open(os.path.join(root, f"run-{deck}", "prefix.json")) as fh:
                raw = json.load(fh)
            chain = [r for r in raw["requests"] if r["phase"] == "chain"]
            checks.check(f"{deck}: analyzed chain series matches the recorded responses",
                         entry.get("prefix", {}).get("chain_cached_series") ==
                         [r["cached_tokens"] for r in chain],
                         json.dumps(entry.get("prefix", {}).get("chain_cached_series"))[:160])
            if capacity == 64:
                checks.check(f"{deck}: no plateau, and every probe retained",
                             entry["prefix"]["plateau_index"] is None and
                             all(p["verdict"] == "retained" for p in entry["prefix"]["probes"]),
                             json.dumps(entry["prefix"]["probes"])[:220])
                checks.check(f"{deck}: all 11 chain rows match their predicted record",
                             entry["prefix"]["chain_expectation_matches"] == 11,
                             str(entry["prefix"]["chain_expectation_matches"]))
            if capacity == 16:
                # Neither re-sent chain prompt may return at full depth: the 16-slot table has
                # replaced them. Chain 1 answers 0 (evicted); chain 2 answers 4096 because the
                # probe of chain 1 has just re-registered that record, so it reads "shallow".
                chained = [p for p in entry["prefix"]["probes"] if p["probe_of"] == "chain"]
                checks.check(f"{deck}: neither re-sent chain prompt is retained at full depth",
                             len(chained) == 2 and
                             all(p["verdict"] != "retained" for p in chained) and
                             any(p["verdict"] == "evicted" for p in chained),
                             json.dumps(entry["prefix"]["probes"])[:400])

        checks.check("rendered analysis includes the lever section and every deck heading",
                     all(needle in completed.stdout
                         for needle in ["## Lever verdicts"] + [f"## deck {d}" for d, _, _ in DECKS]),
                     completed.stdout[:200])
        return checks.report()
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
