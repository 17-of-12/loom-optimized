#!/usr/bin/env python3
"""cap262.py — the 4 x 262k capacity test for strix-play (our package, arm C deck).

Window: `tools/c2/apu-reference-diff-20261203/`. Runs on strix-play against
`http://127.0.0.1:8402` while `serve_deck.sh` points `loom-serve-apu.service` at
the capacity deck: `context_capacity` 262144, rows 4, small `max_tokens` (64),
still `--memory_bytes=64gib` (elastic pool).

Fires four concurrent streaming requests, each with a measured ~261,000-token
prompt (sized through POST /tokenize against the live server, from the
established harness text `prompt_for` in $HOME/apuprof/driver.py, seeds 11-14 —
the same strings the previous 4x192k window sent). Records:

  - admission: 4/4 accepted, or the exact HTTP error of every refusal
  - the full /v1/status body captured the instant the LAST in-flight request
    emits its first token (all rows generating = the pool peak), plus
    /v1/status captured immediately when the first request is refused
  - a 2 s-interval sampler of /v1/status: active/queued, the four pool
    component classes and retained committed/peak/cached (samples-peak.csv)
  - per-request ttft / wall / usage

The result is the same whether it admits or refuses: the pool charge at the
peak (or at refusal) with either the four walls or the exact refusal.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import threading
import time
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8402"
DEFAULT_DRIVER = os.path.expanduser("~/apuprof/driver.py")
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0}
CPTS_PRIOR = 2.7549


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def http_get(url, path, timeout=30):
    req = urllib.request.Request(url + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def wait_ready(url, timeout_s=900):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            doc = json.loads(http_get(url, "/v1/status", timeout=15))
            data = doc.get("data") or []
            if data and all((m.get("loom") or {}).get("registration") == "ready" for m in data):
                return round(time.time() - t0, 1)
        except Exception:                                  # noqa: BLE001 - keep polling
            pass
        time.sleep(3)
    raise SystemExit("server not registration=ready within %ss" % timeout_s)


def tokenize(url, model, text, timeout=300):
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


COMPONENTS = ("parameters.primary.committed_bytes", "memory.storage.committed_bytes",
              "memory.workspace.committed_bytes", "memory.retained.committed_bytes")


def status_components(doc):
    """The four component classes + retained bookkeeping from a /v1/status body
    (same layout rules as bench4x192k.py status_components)."""
    out = {c: None for c in COMPONENTS}
    data = doc.get("data") or []
    model = data[0] if data else {}
    loom = model.get("loom") or {}
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool_obj = next((p for p in pools if p.get("key") == loom.get("pool")), pools[0]) \
        if (data and pools) else (pools[0] if pools else None)
    mem = (pool_obj or {}).get("memory") or {}
    params = loom.get("parameters") or model.get("parameters") or {}
    primary = params.get("primary") or {}
    out["parameters.primary.committed_bytes"] = primary.get("committed_bytes")
    for cls in ("storage", "workspace", "retained"):
        out["memory.%s.committed_bytes" % cls] = (mem.get(cls) or {}).get("committed_bytes")
    for field in ("limit_bytes", "reserved_bytes", "peak_bytes", "cached_bytes",
                  "pending_bytes", "releasing_bytes"):
        if pool_obj is not None:
            out["memory.retained.%s" % field] = (mem.get("retained") or {}).get(field)
    return out


def read_status(url, timeout=20):
    doc = json.loads(http_get(url, "/v1/status", timeout=timeout))
    data = doc.get("data") or []
    model = data[0] if data else {}
    state = (model.get("loom") or {}).get("status") or model.get("status") or {}
    return doc, {"active_requests": state.get("active_requests"),
                 "queued_requests": state.get("queued_requests"),
                 "registrations": sorted(str((m.get("loom") or {}).get("registration"))
                                         for m in data)}


def save_status(url, path, note, rows=None, tokens=None):
    raw = http_get(url, "/v1/status", timeout=30)
    doc = json.loads(raw)
    with open(path, "w") as fh:
        fh.write(raw)
    meta = {"note": note, "rows": rows, "tokens": tokens,
            "captured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "components": status_components(doc)}
    with open(path + ".meta.json", "w") as fh:
        json.dump(meta, fh, indent=1, sort_keys=True)
    return meta


def chat(url, model, prompt, max_tokens, seed, session, on_first_token, timeout=5400):
    """One streaming chat completion. Returns the per-request record."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": SAMPLING["temperature"], "top_p": SAMPLING["top_p"],
            "top_k": SAMPLING["top_k"], "min_p": SAMPLING["min_p"], "seed": seed}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, usage, finish = None, None, None
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        http_status = resp.status
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                d = json.loads(payload)
            except ValueError:
                continue
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt_tokens": u.get("prompt_tokens"),
                         "completion_tokens": u.get("completion_tokens"),
                         "total_tokens": u.get("total_tokens"),
                         "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
            ch = ((d.get("choices") or [{}])[0])
            delta = ch.get("delta") or {}
            if delta.get("content") or delta.get("reasoning_content"):
                if first is None:
                    first = time.time()
                    on_first_token(session)
            finish = ch.get("finish_reason") or finish
        t1 = time.time()
        return {"session": session, "http_status": http_status, "ok": True,
                "ttft_s": round((first or t1) - t0, 2), "gen_s": round(t1 - (first or t1), 2),
                "wall_s": round(t1 - t0, 2), "usage": usage, "finish_reason": finish,
                "error": None}
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:1000]
        except Exception:                                    # noqa: BLE001
            err_body = ""
        return {"session": session, "http_status": exc.code, "ok": False,
                "ttft_s": None, "gen_s": None, "wall_s": round(t1 - t0, 2), "usage": None,
                "finish_reason": None,
                "error": "HTTPError %s: %s" % (exc.code, err_body)}
    except Exception as exc:                                 # noqa: BLE001
        t1 = time.time()
        return {"session": session, "http_status": None, "ok": False,
                "ttft_s": round(first - t0, 2) if first else None, "gen_s": None,
                "wall_s": round(t1 - t0, 2), "usage": usage, "finish_reason": None,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:400])}


class PeakTrigger:
    """Fires once when the LAST of the expected sessions emits its first token."""

    def __init__(self, expected, cb):
        self.expected, self.cb = expected, cb
        self.lock = threading.Lock()
        self.started = set()
        self.fired = False

    def notify(self, session):
        with self.lock:
            if session in self.started:
                return
            self.started.add(session)
            if self.fired or len(self.started) < self.expected:
                return
            self.fired = True
        threading.Thread(target=self.cb, daemon=True).start()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--driver", default=DEFAULT_DRIVER)
    ap.add_argument("--tokens", type=int, default=261000)
    ap.add_argument("--floor", type=int, default=260500)
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=64)
    ap.add_argument("--context", type=int, default=262144)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    spec = importlib.util.spec_from_file_location("harness_driver", args.driver)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    prompt_for = mod.prompt_for

    ready_s = wait_ready(args.url)
    log("ready in %ss (model %s, deck context %d)" % (ready_s, args.model, args.context))

    # ---- unmeasured warmup (lazy weight load on the first request) ----------------
    for i in range(2):
        body = {"model": args.model,
                "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                "max_tokens": 16, "stream": False,
                "temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 5 + i}
        req = urllib.request.Request(args.url + "/v1/chat/completions",
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=1800) as resp:
                resp.read()
            log("warmup %d ok" % i)
        except Exception as exc:                             # noqa: BLE001
            log("warmup %d error: %s: %s" % (i, type(exc).__name__, str(exc)[:200]))

    # ---- size the four prompts through POST /tokenize ------------------------------
    prompt_set = []
    for i in range(args.rows):
        seed = 11 + i
        target = args.tokens
        cap = args.context - args.max_tokens
        cpts = CPTS_PRIOR
        chars = int(round(target * cpts))
        best, last = None, None
        for _ in range(9):
            text = prompt_for(chars, seed)
            toks = tokenize(args.url, args.model, text)
            if toks <= min(target, cap):
                if best is None or toks > best[1]:
                    best = (text, toks, chars, hashlib.sha256(text.encode()).hexdigest())
                if target - toks <= max(4, int(target * 0.0005)):
                    break
                chars = min(int(cap * cpts), chars + max(1, int((target - toks) * cpts)))
            else:
                cpts = chars / float(toks)
                chars = max(1, chars - max(1, int((toks - min(target, cap)) * cpts)))
            if chars == last:
                break
            last = chars
        if best is None or best[1] < args.floor:
            raise SystemExit("row %d: cannot fit %d tokens (floor %d, cap %d)"
                             % (i, target, args.floor, cap))
        prompt_set.append(("cap262-s%d" % seed, seed, best[0], best[1], best[3]))
        log("row %d (seed %d): %d measured tokens, %d chars, sha %s…"
            % (i, seed, best[1], best[2], best[3][:12]))
    tokens_total = sum(p[3] for p in prompt_set)
    with open(os.path.join(args.outdir, "prompts.json"), "w") as fh:
        json.dump({"model": args.model, "context": args.context,
                   "max_tokens": args.max_tokens, "target_tokens": args.tokens,
                   "rows": [{"session": s, "seed": sd, "tokens": t, "chars": len(txt),
                             "sha256": h}
                            for s, sd, txt, t, h in prompt_set]}, fh, indent=1, sort_keys=True)

    save_status(args.url, os.path.join(args.outdir, "status-before.json"),
                "before the four 261k requests", args.rows, tokens_total)

    peak_path = os.path.join(args.outdir, "status-peak.json")
    fired = {"n": 0}

    def on_peak():
        fired["n"] += 1
        log("PEAK: last row emitted its first token; capturing /v1/status")
        save_status(args.url, peak_path,
                    "captured the instant the last of %d rows emitted its first token; "
                    "all rows generating (pool peak)" % args.rows, args.rows, tokens_total)

    def on_first_token(session):
        log("first token: %s" % session)

    trigger = PeakTrigger(args.rows, on_peak)
    refusal_path = os.path.join(args.outdir, "status-at-refusal.json")
    refusal_done = {"n": 0}
    lock = threading.Lock()

    def sample_on_refusal(session, error):
        with lock:
            if refusal_done["n"]:
                return
            refusal_done["n"] += 1
        log("REFUSAL/ERROR on %s: %s" % (session, error[:200]))
        try:
            save_status(args.url, refusal_path,
                        "captured immediately after first request failure (%s)" % session,
                        args.rows, tokens_total)
        except Exception as exc:                             # noqa: BLE001
            log("status capture after refusal failed: %s" % exc)

    # ---- sampler: /v1/status every 2 s ---------------------------------------------
    csv_path = os.path.join(args.outdir, "samples-peak.csv")
    stop = threading.Event()

    def sampler():
        cols = ["ts", "active", "queued", "registrations"] + list(COMPONENTS) + \
               ["memory.retained.limit_bytes", "memory.retained.peak_bytes",
                "memory.retained.cached_bytes"]
        with open(csv_path, "w") as fh:
            fh.write(",".join(cols) + "\n")
            while not stop.is_set():
                try:
                    doc, summ = read_status(args.url, timeout=15)
                    comp = status_components(doc)
                    row = {"ts": int(time.time()), "active": summ["active_requests"],
                           "queued": summ["queued_requests"],
                           "registrations": "|".join(summ["registrations"]).replace(",", ";")}
                    row.update(comp)
                    for k in ("limit_bytes", "peak_bytes", "cached_bytes"):
                        row["memory.retained.%s" % k] = comp.get("memory.retained.%s" % k)
                    fh.write(",".join("" if row.get(c) is None else str(row.get(c))
                                      for c in cols) + "\n")
                except Exception as exc:                     # noqa: BLE001
                    fh.write("%d,SAMPLER_ERROR,%s\n" % (int(time.time()), repr(exc)[:120]))
                fh.flush()
                stop.wait(2.0)

    st = threading.Thread(target=sampler, daemon=True)
    st.start()

    t0 = time.time()
    results = []
    with cf.ThreadPoolExecutor(max_workers=args.rows) as ex:
        futs = {}
        for sess, seed, text, toks, _sha in prompt_set:
            def run(session=sess, prompt=text, s=seed, on_err=sample_on_refusal):
                def on_first(session=session):
                    on_first_token(session)
                    trigger.notify(session)
                r = chat(args.url, args.model, prompt, args.max_tokens, s, session, on_first)
                if not r["ok"]:
                    on_err(session, r.get("error") or "unknown")
                return r
            futs[ex.submit(run)] = sess
        for fut in cf.as_completed(futs):
            r = fut.result()
            results.append(r)
            log("done %s: ok=%s ttft=%s wall=%s usage=%s%s"
                % (r["session"], r["ok"], r.get("ttft_s"), r.get("wall_s"),
                   r.get("usage"), " ERROR=%s" % r["error"][:200] if r.get("error") else ""))
    wall = time.time() - t0
    stop.set()
    st.join(timeout=15)

    deadline = time.time() + 30
    while not trigger.fired and time.time() < deadline:
        time.sleep(0.5)
    post = save_status(args.url, os.path.join(args.outdir, "status-after.json"),
                       "after the four 261k requests finished", args.rows, tokens_total)

    results.sort(key=lambda r: r["session"])
    with open(os.path.join(args.outdir, "requests.json"), "w") as fh:
        json.dump(results, fh, indent=1, sort_keys=True)
    ok = [r for r in results if r["ok"]]
    summary = {
        "model": args.model, "context": args.context, "rows": args.rows,
        "max_tokens": args.max_tokens, "target_tokens": args.tokens,
        "prompt_tokens_per_row": [r["tokens"] for r in json.load(open(os.path.join(args.outdir, "prompts.json")))["rows"]],
        "prompt_tokens_total": tokens_total,
        "admitted": "%d/%d" % (len(ok), args.rows),
        "round_wall_s": round(wall, 2),
        "per_request": [{
            "session": r["session"], "ok": r["ok"], "http_status": r["http_status"],
            "ttft_s": r.get("ttft_s"), "wall_s": r.get("wall_s"),
            "usage": r.get("usage"), "error": r.get("error")} for r in results],
        "peak_status": "status-peak.json" if os.path.exists(peak_path) else None,
        "refusal_status": "status-at-refusal.json" if os.path.exists(refusal_path) else None,
        "after_components": post["components"],
        "peak_components": json.load(open(peak_path + ".meta.json"))["components"]
        if os.path.exists(peak_path + ".meta.json") else None,
        "refusal_components": json.load(open(refusal_path + ".meta.json"))["components"]
        if os.path.exists(refusal_path + ".meta.json") else None,
    }
    with open(os.path.join(args.outdir, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, sort_keys=True)
    log("DONE admitted=%s wall=%.1fs peak_components=%s"
        % (summary["admitted"], wall, json.dumps(summary["peak_components"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
