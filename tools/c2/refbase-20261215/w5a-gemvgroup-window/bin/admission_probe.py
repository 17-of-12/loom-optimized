#!/usr/bin/env python3
"""admission_probe.py — W5-A preflight falsification test for the t=8
infeasibility declaration (PLAN.md §2).

Fires 5 concurrent minimal requests (max_tokens 8) at the draft0 service and
records, per request: start/end epoch-ms, HTTP outcome, completion text
length; then computes MAX CONCURRENT SESSIONS from interval overlap.

Exit 0 iff max_concurrency <= 4 (the deck's max_sessions=4 ceiling holds and
t>4 stays unreachable on this service — t=8 remains declared infeasible).
Exit 1 if max_concurrency >= 5 (contradiction — window must stop and the
plan revised) or if every request errored (probe inconclusive — fail closed).

Usage: admission_probe.py <port> <model> <out.json>
"""
import concurrent.futures
import json
import sys
import threading
import time
import urllib.request

MAX_SESSIONS_EXPECTED = 4


def one(k, port, model):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
        "max_tokens": 8, "temperature": 0.0, "seed": 7,
    }).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % port,
                                 data=body,
                                 headers={"Content-Type": "application/json",
                                          "X-Loom-Model": model})
    rec = {"session": k, "t_start_ms": None, "t_end_ms": None, "status": None,
           "text_len": None, "error": None}
    rec["t_start_ms"] = int(time.time() * 1000)
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            ev = json.loads(r.read())
        m = ev["choices"][0]["message"]
        text = (m.get("content") or m.get("reasoning_content") or "")
        rec["status"] = "completed"
        rec["text_len"] = len(text)
    except urllib.error.HTTPError as e:
        rec["status"] = "http_%d" % e.code
        rec["error"] = str(e)[:200]
    except Exception as e:
        rec["status"] = "error"
        rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    rec["t_end_ms"] = int(time.time() * 1000)
    return rec


def max_concurrency(recs):
    """Max number of simultaneously-in-flight requests from interval overlap.
    A request admitted into decode overlaps any other request in flight."""
    events = []
    for r in recs:
        events.append((r["t_start_ms"], 1))
        events.append((r["t_end_ms"], -1))
    events.sort(key=lambda e: (e[0], -e[1]))  # starts before ends at same ts
    cur = best = 0
    for _, d in events:
        cur += d
        best = max(best, cur)
    return best


def main():
    if len(sys.argv) != 4:
        print("usage: admission_probe.py <port> <model> <out.json>", file=sys.stderr)
        return 2
    port, model, out = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(one, k, port, model) for k in range(5)]
        recs = [f.result() for f in futs]
    completed = [r for r in recs if r["status"] == "completed"]
    mc = max_concurrency(recs)
    verdict = ("CONTRADICTION (>=5 concurrent)" if mc >= MAX_SESSIONS_EXPECTED + 1
               else "INCONCLUSIVE (all errored)" if not completed
               else "CEILING HOLDS")
    doc = {"at_epoch": int(time.time()), "port": port, "model": model,
           "max_concurrency": mc, "admitted": len(completed),
           "refused_or_errored": 5 - len(completed),
           "verdict": verdict, "requests": recs}
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1)
    print("[admission] max_concurrency=%d admitted=%d refused_or_errored=%d -> %s"
          % (mc, len(completed), 5 - len(completed), verdict))
    for r in recs:
        print("  sess %d: %s (%s) %s" % (r["session"], r["status"],
                                          r["t_start_ms"], r["error"] or ""))
    if mc >= MAX_SESSIONS_EXPECTED + 1 or not completed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())