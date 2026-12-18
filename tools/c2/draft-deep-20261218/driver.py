#!/usr/bin/env python3
"""Driver for draft-deep-20261218: draft_depth 0 vs 3 at 4x192K on strix-play.

Runs ON strix-play. Measures long-shape decode only (4 concurrent rows, cached prefix):
  4 deploys in counterbalanced order: A1, B1, B2, A2
  each deploy: ONE uncounted warm round (max_tokens=8) then TWO scored rounds (max_tokens=256)
  A = draft_depth 0 deck  /home/austinsr/loom-decks/inkling-apu-pool64.json
  B = draft_depth 3 deck  /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
  pairs: p1=(A a1-r1, B b1-r1) p2=(A a1-r2, B b1-r2)
         p3=(A a2-r1, B b2-r1) p4=(A a2-r2, B b2-r2)

Every deploy uses the staged shared serve_deck.sh. Production is arm B (d3); the
finally-block restores B, verifies shas/units/registration/probe and writes restore.json.
No verdict is made here; analyze.py is the sole interpreter.
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import signal
import subprocess
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8402"
SERVE_DECK = "/home/austinsr/kvint8-apu-port-20261217/serve_deck.sh"
MEM = "64gib"
DECK_A = "/home/austinsr/loom-decks/inkling-apu-pool64.json"
MODEL_A = "inkling-apu-pool64"
DECK_B = "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json"
MODEL_B = "inkling-apu-pool64-d3-rebased"
PROGRAM = "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom"
STORAGE = "/home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom"
PROMPTS = "/home/austinsr/prompts-4x192k.json"
SHA = {
    PROGRAM: "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe",
    STORAGE: "8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce",
    DECK_A: "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
    DECK_B: "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
    PROMPTS: "348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507",
}
SERVE_TIMEOUT = 3600
REQ_TIMEOUT = 1800
PROBE_TIMEOUT = 900
LONG_MIN_CACHED = 180000
LONG_MAX_TTFT = 120.0
LONG_MAX = 256
WARM_MAX = 8
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 1234}
ARMS = {"A": (DECK_A, MODEL_A, 0), "B": (DECK_B, MODEL_B, 3)}
DEPLOY_ORDER = [("A", "a1"), ("B", "b1"), ("B", "b2"), ("A", "a2")]
PROD_ARM = "B"

OBS_RE = re.compile(r'^loom_serve_model_observation_total\{([^\}]+)\} ([\d.eE+-]+)$')
FIELDPART = re.compile(r'field="([^"]+)"')
MODELPART = re.compile(r'model="([^"]+)"')
INCARNPART = re.compile(r'incarnation="([^"]+)"')


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class W:
    def __init__(self, outdir):
        self.outdir = outdir
        os.makedirs(outdir, exist_ok=True)
        self.jsonl = os.path.join(outdir, "requests.jsonl")
        self.lock = threading.Lock()
        self.aborted = False
        self._hb = threading.Thread(target=self._heartbeat, daemon=True)
        self._hb.start()

    def _heartbeat(self):
        while True:
            with open(os.path.join(self.outdir, "HEARTBEAT"), "w") as fh:
                fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
            time.sleep(10)

    def emit(self, rec):
        with self.lock:
            with open(self.jsonl, "a") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")

    def stop(self):
        self.aborted = True


def http_get(url, path, timeout=30):
    req = urllib.request.Request(url + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def metrics_observations(url, model, timeout=30):
    _s, raw = http_get(url, "/metrics", timeout=timeout)
    out, incarnation = {}, None
    lines = []
    for line in raw.splitlines():
        m = OBS_RE.match(line)
        if not m:
            continue
        tags, val = m.group(1), float(m.group(2))
        mp = MODELPART.search(tags)
        if mp is None or mp.group(1) != model:
            continue
        f = FIELDPART.search(tags)
        if f:
            out[f.group(1)] = int(val)
            inc = INCARNPART.search(tags)
            if inc:
                incarnation = inc.group(1)
            lines.append(line)
    return {"model": model, "incarnation": incarnation, "fields": out}, "\n".join(lines) + "\n"


def status_components(doc, model):
    data = doc.get("data") or []
    model_doc = next((m for m in data if m.get("id") == model), data[0] if data else {})
    loom = model_doc.get("loom") or {}
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool_obj = next((p for p in pools if p.get("key") == loom.get("pool")),
                    pools[0] if pools else None)
    mem = (pool_obj or {}).get("memory") or {}
    params = (loom.get("parameters") or model_doc.get("parameters") or {}).get("primary") or {}
    out = {"registration": loom.get("registration"),
           "context_length": model_doc.get("context_length"),
           "incarnation": loom.get("incarnation"),
           "params_primary_committed_bytes": params.get("committed_bytes"),
           "memory_storage_committed_bytes": (mem.get("storage") or {}).get("committed_bytes"),
           "memory_workspace_committed_bytes": (mem.get("workspace") or {}).get("committed_bytes")}
    ret = mem.get("retained") or {}
    for k in ("limit_bytes", "reserved_bytes", "committed_bytes", "cached_bytes",
              "pending_bytes", "releasing_bytes", "peak_bytes"):
        out["memory_retained_%s" % k] = ret.get(k)
    return out


def read_status(url, model, timeout=20):
    _s, raw = http_get(url, "/v1/status", timeout=timeout)
    doc = json.loads(raw)
    return doc, status_components(doc, model)


def save_status(w, url, model, tag, rows=4, tokens=None):
    doc, comps = read_status(url, model)
    path = os.path.join(w.outdir, "status-%s.json" % tag)
    with open(path, "w") as fh:
        fh.write(json.dumps(doc))
    meta = {"rows": rows, "tokens": tokens,
            "when_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with open(path + ".meta.json", "w") as fh:
        json.dump(dict(comps, **meta), fh, indent=1, sort_keys=True)
    w.emit(dict(comps, rec="status", tag=tag, rows=rows, tokens=tokens))
    return comps


def settle_fetch(fn, tries=5, delay=10):
    last = None
    for _ in range(tries):
        try:
            return fn(), None
        except Exception as exc:
            last = exc
            time.sleep(delay)
    raise last


def pool_line(comps):
    g = lambda b: None if b is None else round(b / 2 ** 30, 3)
    return "committed=%sGiB cached=%sGiB peak=%sGiB reserved=%sGiB" % (
        g(comps.get("memory_retained_committed_bytes")),
        g(comps.get("memory_retained_cached_bytes")),
        g(comps.get("memory_retained_peak_bytes")),
        g(comps.get("memory_retained_reserved_bytes")))


def probe391(model):
    body = {"model": model,
            "messages": [{"role": "user", "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 128, "temperature": 0.0, "stream": False}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=600))
    msg = ((d.get("choices") or [{}])[0].get("message") or {})
    txt = (msg.get("content") or "") + "\n" + (msg.get("reasoning_content") or "")
    return txt.strip()


def verify_arm(w, arm, tag):
    _deck, model, _depth = ARMS[arm]
    doc, comps = read_status(URL, model)
    compile_errors = None
    for m in (doc.get("data") or []):
        if m.get("id") == model:
            compile_errors = (((m.get("loom") or {}).get("compilation") or {})
                              .get("errors"))
            break
    live = (comps.get("registration") == "ready" and comps.get("context_length") == 196608
            and compile_errors == 0)
    w.emit({"rec": "verify", "arm": arm, "tag": tag, "model": model,
            "registration": comps.get("registration"),
            "context_length": comps.get("context_length"),
            "compile_errors": compile_errors,
            "live": live})
    return live, comps


def serve_deck(w, arm, label):
    deck, model, depth = ARMS[arm]
    tag = "serve-%s-%s" % (arm, label)
    logpath = os.path.join(w.outdir, tag + ".log")
    env = dict(os.environ, PROBE_TIMEOUT=str(PROBE_TIMEOUT))
    log("deploy arm %s (depth %d) label=%s deck=%s" % (arm, depth, label, deck))
    t0 = time.time()
    try:
        r = subprocess.run(["bash", SERVE_DECK, deck, model, MEM, label],
                           capture_output=True, text=True, timeout=SERVE_TIMEOUT, env=env)
        out = r.stdout + "\n--- stderr ---\n" + r.stderr
        rc = r.returncode
    except subprocess.TimeoutExpired as exc:
        out = "TIMEOUT after %ds: %s" % (SERVE_TIMEOUT, (exc.stdout or b"")[:2000])
        rc = -1
    with open(logpath, "w") as fh:
        fh.write(out)
    ok = (rc == 0 and "OK:" in out)
    live = False
    comps = {}
    if ok:
        live, comps = verify_arm(w, arm, "post-deploy-" + label)
        ok = bool(live)
    w.emit({"rec": "deploy", "arm": arm, "depth": depth, "label": label, "deck": deck,
            "model": model, "ok": ok, "rc": rc, "live": live,
            "wall_s": round(time.time() - t0, 1), "log": os.path.basename(logpath),
            "tail": out[-800:]})
    log("deploy arm %s label=%s: %s (%.0fs)" % (arm, label, "OK" if ok else "FAILED",
                                                time.time() - t0))
    return ok, out


def chat(url, model, prompt, max_tokens, sess, timeout=REQ_TIMEOUT):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True}}
    body.update(SAMPLING)
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
    content_head = ""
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
            ch = (d.get("choices") or [{}])[0]
            delta = ch.get("delta") or {}
            c, r = delta.get("content"), delta.get("reasoning_content")
            if c or r:
                if first is None:
                    first = time.time()
                n += 1
                if c and len(content_head) < 80:
                    content_head = (content_head + c)[:80]
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "total": u.get("total_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        gen = t1 - (first or t1)
        comp = (usage or {}).get("completion")
        return {"session": sess, "http_status": http_status, "ok": True, "finish_reason": finish,
                "content_head": content_head, "usage": usage,
                "ttft_s": round((first or t1) - t0, 3), "gen_s": round(gen, 3), "chunks": n,
                "decode_tok_s": round(comp / max(gen, 1e-9), 3) if comp else None,
                "ms_tok": round(1000.0 * gen / comp, 3) if comp else None,
                "wall_s": round(t1 - t0, 3), "error": None}
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:800]
        except Exception:
            err_body = ""
        return {"session": sess, "http_status": exc.code, "ok": False, "finish_reason": None,
                "content_head": "", "usage": None, "ttft_s": None, "gen_s": None, "chunks": 0,
                "decode_tok_s": None, "ms_tok": None, "wall_s": round(t1 - t0, 3),
                "error": "HTTPError %s %s" % (exc.code, err_body)}
    except Exception as exc:
        t1 = time.time()
        return {"session": sess, "http_status": None, "ok": False, "finish_reason": None,
                "content_head": content_head, "usage": usage,
                "ttft_s": round((first or t0) - t0, 3) if first else None, "gen_s": None,
                "chunks": n, "decode_tok_s": None, "ms_tok": None,
                "wall_s": round(t1 - t0, 3),
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:400])}


def run_long_round(w, arm, label, prompts, max_tokens=LONG_MAX, warm=False):
    _deck, model, depth = ARMS[arm]
    kind = "warm" if warm else "scored"
    tag = "long-%s-%s" % (arm, label)
    rows = len(prompts)
    total = sum(p[3] for p in prompts)
    log("long round arm=%s %s %s (depth %d, %d rows, max_tokens=%d)" % (
        arm, label, kind, depth, rows, max_tokens))
    comps_before = save_status(w, URL, model, tag + "-before", rows, total)
    obs_before, raw_before = metrics_observations(URL, model)
    with open(os.path.join(w.outdir, "metrics-%s-before.txt" % tag), "w") as fh:
        fh.write(raw_before)
    t0 = time.time()
    results = []
    with cf.ThreadPoolExecutor(max_workers=rows) as ex:
        futs = {}
        for sess, pkey, text, tok in prompts:
            futs[ex.submit(chat, URL, model, text, max_tokens, sess)] = (sess, pkey, tok)
        for fut in cf.as_completed(futs):
            sess, pkey, mtok = futs[fut]
            res = fut.result()
            res.update(prompt_key=pkey, requested_tokens=mtok)
            results.append(res)
    wall = time.time() - t0
    obs_after, raw_after = settle_fetch(lambda: metrics_observations(URL, model))[0]
    with open(os.path.join(w.outdir, "metrics-%s-after.txt" % tag), "w") as fh:
        fh.write(raw_after)
    comps_after = settle_fetch(
        lambda: save_status(w, URL, model, tag + "-after", rows, total))[0]
    for r in sorted(results, key=lambda x: x["session"]):
        r.update(rec="request", arm=arm, shape="long", kind=kind, label=label, depth=depth,
                 model=model)
        w.emit(r)
    ok_rows = [r for r in results if r["ok"]]
    rates = [r["decode_tok_s"] for r in ok_rows if isinstance(r.get("decode_tok_s"), (int, float))]
    ms = [r["ms_tok"] for r in ok_rows if isinstance(r.get("ms_tok"), (int, float))]
    ttfts = [r["ttft_s"] for r in results if isinstance(r.get("ttft_s"), (int, float))]
    cacheds = [(r.get("usage") or {}).get("cached") for r in ok_rows]
    valid = ((not warm) and len(ok_rows) == rows and
             all(c is not None and c >= LONG_MIN_CACHED for c in cacheds) and
             all(t <= LONG_MAX_TTFT for t in ttfts) and
             all((r.get("finish_reason") in ("stop", "length")) for r in ok_rows) and
             all((r.get("usage") or {}).get("completion") == LONG_MAX for r in ok_rows))
    cb, ca = obs_before["fields"], obs_after["fields"]
    keys = set(cb) | set(ca)
    delta = {k: (ca[k] - cb[k] if k in cb and k in ca else None) for k in keys}
    run_rec = {"rec": "run", "arm": arm, "shape": "long", "kind": kind, "label": label,
               "depth": depth, "rows": rows, "wall_s": round(wall, 2),
               "requests_ok": len(ok_rows), "valid": bool(valid),
               "max_tokens": max_tokens, "sampling": SAMPLING,
               "aggregate_decode_tok_s": round(sum(rates), 3) if rates else None,
               "mean_per_row_tok_s": round(sum(rates) / len(rates), 3) if rates else None,
               "median_ms_tok": round(statistics.median(ms), 3) if ms else None,
               "ttft_p50_s": round(statistics.median(ttfts), 3) if ttfts else None,
               "cached_tokens": sorted(c for c in cacheds if c is not None),
               "pool_before": pool_line(comps_before), "pool_after": pool_line(comps_after),
               "committed_before": comps_before.get("memory_retained_committed_bytes"),
               "committed_after": comps_after.get("memory_retained_committed_bytes"),
               "cached_before": comps_before.get("memory_retained_cached_bytes"),
               "cached_after": comps_after.get("memory_retained_cached_bytes"),
               "counters_before": cb, "counters_after": ca, "counters_delta": delta,
               "incarnation": obs_after.get("incarnation"),
               "draft_proposed_tokens_present": "draft_proposed_tokens" in cb and "draft_proposed_tokens" in ca,
               "errors": {r["session"]: r["error"] for r in results if not r["ok"]}}
    w.emit(run_rec)
    log("long arm=%s %s %s: ok=%d/%d wall=%.0fs agg=%s tok/s median_ms_tok=%s valid=%s | %s -> %s" % (
        arm, label, kind, len(ok_rows), rows, wall, run_rec["aggregate_decode_tok_s"],
        run_rec["median_ms_tok"], valid, pool_line(comps_before), pool_line(comps_after)))
    for r in results:
        if not r["ok"]:
            log("  ERROR %s: %s" % (r["session"], r["error"]))
    return run_rec


def restore_production(w, reason, restart=True):
    log("RESTORE: restoring production arm %s (reason: %s, restart=%s)" % (
        PROD_ARM, reason, restart))
    if restart:
        ok, out = serve_deck(w, PROD_ARM, "restore-%s" % time.strftime("%H%M%S", time.gmtime()))
        if not ok:
            log("RESTORE: first restore attempt failed; retrying once")
            ok, out = serve_deck(w, PROD_ARM, "restore-retry-%s" % time.strftime("%H%M%S", time.gmtime()))
    else:
        ok, out = True, "no restart needed (window did not change the arm)"
    live, comps = verify_arm(w, PROD_ARM, "restore-verify")
    answer = ""
    probe_ok = False
    try:
        answer = probe391(ARMS[PROD_ARM][1])
        probe_ok = "391" in answer
    except Exception as exc:
        answer = "probe error: %r" % exc
    shas = {p: sha256_file(p) for p in (PROGRAM, STORAGE, DECK_A, DECK_B)}
    pins_ok = all(shas[p] == SHA[p] for p in SHA if p in shas)
    units = {}
    for u in ("loom-serve-apu", "loom-pool-guard-apu"):
        try:
            r = subprocess.run(["systemctl", "is-active", u], capture_output=True, text=True, timeout=20)
            units[u] = r.stdout.strip()
        except Exception as exc:
            units[u] = "error: %r" % exc
    rec = {"rec": "restore", "reason": reason, "serve_ok": ok, "live": live,
           "registration": comps.get("registration"), "context_length": comps.get("context_length"),
           "probe_391": probe_ok, "probe_tail": answer[-200:], "pins_ok": pins_ok,
           "shas": shas, "units": units, "tail": out[-600:],
           "ok": bool(ok and live and probe_ok and pins_ok and
                      all(v == "active" for v in units.values()))}
    w.emit(rec)
    with open(os.path.join(w.outdir, "restore.json"), "w") as fh:
        json.dump(rec, fh, indent=1)
    if rec["ok"]:
        print("RESTORE OK: production verified (model %s, shas, units, 391 probe)" % MODEL_B,
              flush=True)
    else:
        print("RESTORE FAILED: production not verified after restore (see restore.json)", flush=True)
    return rec


def preflight(w):
    log("phase 0: preflight")
    shas = {p: sha256_file(p) for p in SHA}
    for p, want in SHA.items():
        if shas[p] != want:
            raise SystemExit("pin mismatch %s: got %s want %s" % (p, shas[p], want))
    a = json.load(open(DECK_A))
    b = json.load(open(DECK_B))
    def flat(d, p=""):
        o = {}
        for k, v in d.items():
            kk = p + "." + k if p else k
            if isinstance(v, dict):
                o.update(flat(v, kk))
            else:
                o[kk] = v
        return o
    fa, fb = flat(a), flat(b)
    diffs = sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))
    allowed = {"name", "definition.draft_depth", "definition.options.notes"}
    if not set(diffs) <= allowed:
        raise SystemExit("deck diff beyond allowed fields: %s" % diffs)
    if a["definition"].get("draft_depth") != 0 or b["definition"].get("draft_depth") != 3:
        raise SystemExit("deck draft_depth pins wrong")
    doc = json.load(open(PROMPTS))
    ps = []
    for p in doc.get("prompts") or []:
        txt = p["text"]
        if hashlib.sha256(txt.encode()).hexdigest() != p["sha256"]:
            raise SystemExit("prompt sha drift %s" % p.get("key"))
        ps.append({"key": p["key"], "chars": len(txt), "sha256": p["sha256"]})
    if len(ps) != 4:
        raise SystemExit("expected 4 prompts, got %d" % len(ps))
    live, comps = verify_arm(w, PROD_ARM, "preflight")
    if not live:
        raise SystemExit("production arm not live at start: %s" % comps)
    answer = probe391(MODEL_B)
    if "391" not in answer:
        raise SystemExit("preflight 391 probe failed: %r" % answer[-300:])
    plan_path = os.path.join(w.outdir, "plan.json")
    plan_sha = sha256_file(plan_path) if os.path.exists(plan_path) else None
    w.emit({"rec": "preflight", "ok": True, "plan_sha256": plan_sha, "shas": shas,
            "deck_diff": diffs, "prompt_meta": ps, "probe_391": True,
            "production_model": MODEL_B, "production_registration": comps.get("registration")})
    log("preflight OK; production=%s shas pinned; prompts=%s" % (MODEL_B, [x["key"] for x in ps]))
    return [x for x in doc["prompts"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    w = W(args.outdir)
    failed = {"msg": None}

    def on_sig(signum, _frame):
        w.stop()
        failed["msg"] = failed["msg"] or ("signal %d" % signum)
    signal.signal(signal.SIGTERM, on_sig)
    signal.signal(signal.SIGINT, on_sig)

    touched = {"changed": False}
    try:
        prompts_doc = preflight(w)
        prompts = [("dd-%s-%s-%s-%s" % ("WARM", "x", "x", p["key"]), p["key"],
                    p["text"], 191996) for p in prompts_doc]  # tokens placeholder only for info
        # actual prompt token counts are read from usage; token placeholder is not used in verdict
        for arm, label in DEPLOY_ORDER:
            if w.aborted:
                raise SystemExit("aborted during long phase")
            touched["changed"] = True
            ok, _out = serve_deck(w, arm, label)
            if not ok:
                raise SystemExit("deploy failed arm %s label %s" % (arm, label))
            warm_prompts = [("dd-%s-%s-warm-%s" % (arm, label, p["key"]), p["key"],
                             p["text"], 191996) for p in prompts_doc]
            scored1 = [("dd-%s-%s-r1-%s" % (arm, label, p["key"]), p["key"],
                        p["text"], 191996) for p in prompts_doc]
            scored2 = [("dd-%s-%s-r2-%s" % (arm, label, p["key"]), p["key"],
                        p["text"], 191996) for p in prompts_doc]
            run_long_round(w, arm, label + "-warm", warm_prompts, max_tokens=WARM_MAX, warm=True)
            run_long_round(w, arm, label + "-r1", scored1, max_tokens=LONG_MAX)
            run_long_round(w, arm, label + "-r2", scored2, max_tokens=LONG_MAX)
        log("all scored rounds complete")
    except BaseException as exc:
        failed["msg"] = failed["msg"] or "%s: %s" % (type(exc).__name__, str(exc)[:300])
        log("FAILURE: %s" % failed["msg"])
    finally:
        rec = restore_production(w, failed["msg"] or "completed — final production restore",
                                 restart=touched["changed"])
        with open(os.path.join(w.outdir, "DONE"), "w") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n" +
                     (failed["msg"] or "completed clean") + "\n")
        if not rec.get("ok"):
            failed["msg"] = failed["msg"] or "restore verification failed"
    if failed["msg"]:
        log("DRIVER EXIT FAILURE: %s" % failed["msg"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
