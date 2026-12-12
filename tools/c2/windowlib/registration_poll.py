#!/usr/bin/env python3
"""registration_poll.py — the ONE readiness poll every window driver shares (L4 contract).

The defect this closes (docs/50 row 116, loom-optimized:tools/c2/apu-c2-20261211/REPORT.md §5/§7):
serve_deck.sh polled /v1/status for `registration == "ready"` and ignored
`registration == "failed"`, so C2's treatment arm (program b3690433, rejected by the
command-schedule check with error code 12) cost the full 900 s probe timeout — 921.7 s of
card time for a failure the status object already stated after ~4.6 s
(`preparation_duration_ns: 4600189689`). C1's arm wedged the iGPU on a launch-ABI drift;
its first load also happened inside the measured window. The contract now:

  1. FAIL FAST. A poll stops the instant /v1/status says the registration is terminal
     (`failed` or `refused`), pastes the model's `error` block verbatim, and exits 10.
     It never waits out the timeout for a state the server has already decided.
  2. REHEARSE. Every window driver that serves a treatment arm runs a probe-only serve
     (serve, poll, one real completion, restore, write a record) BEFORE the measured
     block, so the arm's first-ever load never happens inside measured rounds.

Usage:
  registration_poll.py [--url URL] [--model MODEL | --model-any]
                       [--timeout S] [--interval S] [--status-file PATH]

  --url          base URL of the service (default http://127.0.0.1:8402)
  --model        the model id to wait for; with --model-any, the FIRST model in the
                 list is used (single-model services: casper's loom-serve-gfx12)
  --timeout      seconds to keep polling a NON-terminal state (default 900)
  --interval     seconds between polls (default 3)
  --status-file  offline replay: read this saved /v1/status body ONCE instead of
                 polling (the synthetic-proof path; same verdict logic, same exit codes)

Exit codes:
  0   registration == ready          (prints the ready line + compilation summary)
  10  registration == failed/refused (TERMINAL: prints the error block verbatim, stops)
  1   timeout, or the model never appeared, or the server stayed unreachable
  2   usage error

The poller is stdlib-only and dependency-free so every driver on every host (strix-play,
casper, a worktree) can call it with the system python3. It is the single implementation
of "wait for a model to register"; the drivers that used to carry their own loops
(serve_deck.sh, jobB/partB window.sh, deploy_program.py, window-nq3.sh, serve-variant.sh,
kl_arm_c1.sh) now delegate to it. arm_cell.sh / partA cell.sh already broke on
failed|ready|refused; they keep their own loop (they poll CPU ticks and save every status
sample) and gained only the error-block paste.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

TERMINAL = ("failed", "refused")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def fetch_status(url, timeout=10):
    """One GET /v1/status; returns (parsed_json_or_None, raw_text, error_string)."""
    req = urllib.request.Request(url.rstrip("/") + "/v1/status",
                                 headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 — unreachable server is a poll outcome, not a crash
        return None, "", "%s: %s" % (type(exc).__name__, exc)
    try:
        return json.loads(raw), raw, None
    except Exception as exc:  # noqa: BLE001
        return None, raw, "unparseable body: %s" % exc


def model_entry(doc, model):
    """The data[] entry for `model` (or the first entry when model is None)."""
    for m in (doc or {}).get("data", []) or []:
        mid = m.get("id") or m.get("model_id")
        if model is None or mid == model:
            return m, mid
    return None, None


def verdict(doc, model):
    """(state, entry, mid): state in ready|failed|refused|pending|missing."""
    m, mid = model_entry(doc, model)
    if m is None:
        return "missing", None, None
    reg = ((m.get("loom") or {}).get("registration")) or ""
    if reg in TERMINAL:
        return reg, m, mid
    if reg == "ready":
        return "ready", m, mid
    return "pending", m, mid


def paste_error_block(entry):
    """The verbatim JSON a future lane needs: error + compilation + parameters."""
    loom = (entry or {}).get("loom") or {}
    block = {k: loom.get(k) for k in ("registration", "error", "registration_error",
                                      "compilation", "parameters", "preparation_duration_ns")
             if k in loom}
    print("--- registration error block (verbatim from /v1/status) ---")
    print(json.dumps(block, indent=1))
    print("--- end error block ---")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://127.0.0.1:8402")
    ap.add_argument("--model", default=None)
    ap.add_argument("--model-any", action="store_true",
                    help="wait for the FIRST model in the list (single-model services)")
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--status-file", default=None,
                    help="offline replay: read this saved /v1/status body once")
    args = ap.parse_args()
    if args.model is not None and args.model_any:
        print("usage: --model and --model-any are mutually exclusive", file=sys.stderr)
        return 2
    model = None if args.model_any else args.model
    if model is None and not args.model_any:
        print("usage: --model MODEL or --model-any is required", file=sys.stderr)
        return 2

    t0 = time.monotonic()

    if args.status_file:
        try:
            raw = open(args.status_file).read()
            doc = json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            print("registration=unreadable — --status-file %s: %s" % (args.status_file, exc))
            return 1
        state, entry, mid = verdict(doc, model)
        elapsed = 0.0
    else:
        state, entry, mid, doc, raw, last_err = "missing", None, None, None, "", None
        polls = 0
        while True:
            polls += 1
            doc, raw, last_err = fetch_status(args.url)
            state, entry, mid = verdict(doc, model)
            if state in ("ready",) or state in TERMINAL:
                break
            elapsed = time.monotonic() - t0
            if elapsed >= args.timeout:
                break
            time.sleep(args.interval)
        elapsed = time.monotonic() - t0

    if state == "ready":
        comp = ((entry or {}).get("loom") or {}).get("compilation") or {}
        print("registration=ready after %.1fs (model %s; compilation: commands=%s kernels=%s "
              "errors=%s)" % (elapsed, mid, comp.get("commands"), comp.get("kernels"),
                              comp.get("errors")))
        return 0
    if state in TERMINAL:
        print("registration=%s after %.1fs (model %s) — TERMINAL rejection; not waiting out "
              "the timeout" % (state, elapsed, mid))
        paste_error_block(entry)
        return 10
    if state == "missing":
        print("registration=missing after %.1fs (model %r never appeared in /v1/status; last: %s)"
              % (elapsed, model, (last_err or raw[:300] or "no error")))
        return 1
    print("registration=pending after %.1fs — TIMEOUT after %.0fs (model %s never reached a "
          "terminal state; last: %s)" % (elapsed, args.timeout, model,
                                         last_err or raw[:300] or "no error"))
    if raw:
        print("--- last /v1/status body (head) ---")
        print(raw[:1500])
        print("--- end head ---")
    return 1


if __name__ == "__main__":
    sys.exit(main())