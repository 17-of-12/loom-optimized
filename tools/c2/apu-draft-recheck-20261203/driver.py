#!/usr/bin/env python3
"""driver.py — paired draft_depth 0 vs 3 recheck on strix-play (20261203).

Window: `tools/c2/apu-draft-recheck-20261203/`. Runs ON strix-play against
`http://127.0.0.1:8402` (`loom-serve-apu.service`, package `$HOME/models/Inkling-attnv2-pool64`,
program llm.loom `4632583b…`, `--memory_bytes=64gib`).

Question: does DSpark drafting help NOW (post-LDS-attention context, 64gib pool), at two shapes?

  arm A = draft_depth 0, deck `$HOME/loom-decks/inkling-apu-pool64.json`      (model id inkling-apu-pool64)
  arm B = draft_depth 3, deck `$HOME/loom-decks/inkling-apu-pool64-d3.json`   (model id inkling-apu-pool64-d3)

Both decks are byte-identical except name/draft_depth/notes; both run the same program and the
same package, so the drafter file (`parameter/dspark-Inkling-2-Mini-Q8_0.gguf`) comes from OUR
package (preflight-verified present). No reference-package weights are borrowed.

Shapes (task-prescribed):
  short: one request, ~2,900-token prompt (measured via POST /tokenize), max_tokens 192
  long : 4 concurrent rows, 4 x ~191,996-token prompts (seeds 11..14, the pool64 prompt set),
         max_tokens 256 per row, one round each

Protocol:
  short: 4 pairs, strictly alternating arm order:
         p1=(A,B) p2=(B,A) p3=(A,B) p4=(B,A)  -> 8 deploys, 1 scored run per deploy
  long : the prefix cache is per-process, so every deck switch (restart) kills it; a fresh
         4-row cold round (~20 min prefill) re-warms it. To keep the budget sane each deploy
         runs ONE uncounted warm round (max_tokens 8) then TWO counted rounds on the same
         four byte-identical prompts (new session ids). Pairs are built across deploys:
         deploys A1,B1,A2,B2 -> p1=(A1.r1,B1.r1) p2=(A1.r2,B1.r2) p3=(A2.r1,B2.r1) p4=(A2.r2,B2.r2).
         A counted long round is valid iff every row: ok, finish in {stop,length},
         cached_tokens >= 180000, ttft <= 120 s (the spanl1-lds decode-only validity bounds).

Every deploy goes through `~/pool64-20261203/serve_deck.sh` (backups units, restarts, polls
registration=ready, checks compile errors, runs the 17x23->391 completion probe, auto-restores
on failure). PROBE_TIMEOUT=2400 (the first d3 registration compiles draft kernels).

Per scored run this driver records: pool retained committed/cached/reserved/peak + the four
component classes before and after, the seven `loom_serve_model_observation_total` fields
(incl. `draft_proposed_tokens` / `draft_accepted_inputs` — the acceptance counters) before and
after, per-request ttft/gen_s/chunks/usage/finish, and any non-200 error body verbatim
(code 3 prepare refusal / code 8 pool refusal land here). It also captures /logz/stream
during every B scored round and greps `journalctl -u loom-serve-apu` for draft/accept/reject
lines after every scored round.

Restore is a trap: any exception or signal runs the final restore (production deck via
serve_deck.sh) and writes restore.json; a failed restore is the first line printed.

Usage (on strix-play):
  python3 driver.py --outdir $HOME/apu-draft-recheck-20261203
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import statistics
import subprocess
import threading
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8402"
SERVE_DECK = "/home/austinsr/pool64-20261203/serve_deck.sh"
MEM = "64gib"
DECK_A = "/home/austinsr/loom-decks/inkling-apu-pool64.json"
MODEL_A = "inkling-apu-pool64"
DECK_B = "/home/austinsr/loom-decks/inkling-apu-pool64-d3.json"
MODEL_B = "inkling-apu-pool64-d3"
DRIVER = "/home/austinsr/apuprof/driver.py"   # prompt_for (the text every window on this box sent)
SERVE_TIMEOUT = 3600
REQ_TIMEOUT = 3600
PROBE_TIMEOUT = 2400                          # env for serve_deck.sh (first d3 compile)
LONG_MIN_CACHED = 180000                      # decode-only validity (spanl1-lds bound)
LONG_MAX_TTFT = 120.0
CPTS_PRIOR = 2.7549

# BENCHMARK-METHOD.md sampling: every measurement in the project uses these, never temperature 0.
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 1234}

SHORT_SEED, SHORT_TARGET, SHORT_MAX = 31, 2900, 192
LONG_SEEDS, LONG_TARGET, LONG_MIN, LONG_MAX = (11, 12, 13, 14), 191996, 191500, 256
CONTEXT = 196608

ARMS = {"A": (DECK_A, MODEL_A, 0), "B": (DECK_B, MODEL_B, 3)}
SHORT_ORDER = [("A", "p1"), ("B", "p1"), ("B", "p2"), ("A", "p2"),
               ("A", "p3"), ("B", "p3"), ("B", "p4"), ("A", "p4")]
LONG_ORDER = [("A", "a1"), ("B", "b1"), ("A", "a2"), ("B", "b2")]


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


class W:
    """Window state: outdir, jsonl append, heartbeat, live-model read-back."""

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


# ------------------------------------------------------------------ http helpers
def http_get(url, path, timeout=30):
    req = urllib.request.Request(url + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def tokenize(url, model, text, timeout=120):
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


OBS_RE = re.compile(r'^loom_serve_model_observation_total\{([^\}]+)\} (\d+)$')
FIELDPART = re.compile(r'field="([^"]+)"')
MODELPART = re.compile(r'model="([^"]+)"')
INCARNPART = re.compile(r'incarnation="([^"]+)"')


def metrics_observations(url, model, timeout=30):
    """All loom_serve_model_observation_total fields for this model, plus incarnation."""
    _s, raw = http_get(url, "/metrics", timeout=timeout)
    out, incarnation = {}, None
    for line in raw.splitlines():
        m = OBS_RE.match(line)
        if not m:
            continue
        tags, val = m.group(1), int(m.group(2))
        mp = MODELPART.search(tags)
        if mp is None or mp.group(1) != model:
            continue
        f = FIELDPART.search(tags)
        if f:
            out[f.group(1)] = val
            inc = INCARNPART.search(tags)
            if inc:
                incarnation = inc.group(1)
    return {"model": model, "incarnation": incarnation, "fields": out}


def status_components(doc, model):
    """Pool retained class + the four component classes, from a parsed /v1/status body."""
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


def save_status(w, url, model, tag, rows, tokens, timeout=20):
    doc, comps = read_status(url, model, timeout=timeout)
    path = os.path.join(w.outdir, "status-%s.json" % tag)
    with open(path, "w") as fh:
        fh.write(json.dumps(doc))
    meta = {"rows": rows, "tokens": tokens, "when_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                      time.gmtime())}
    with open(path + ".meta.json", "w") as fh:
        json.dump(dict(comps, **meta), fh, indent=1, sort_keys=True)
    rec = dict(comps, rec="status", tag=tag, rows=rows, tokens=tokens)
    w.emit(rec)
    return comps


def settle_fetch(fn, tries=5, delay=15):
    """Retry a status/counters fetch: the unit may be mid-restart right after a round."""
    last = None
    for _ in range(tries):
        try:
            return fn(), None
        except Exception as exc:                        # noqa: BLE001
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


# ------------------------------------------------------------------ deployment
def serve_deck(w, arm, label):
    """serve_deck.sh for this arm; returns (ok, output). Auto-restores on its own failure."""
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
    except subprocess.TimeoutExpired as exc:
        out = "TIMEOUT after %ds: %s" % (SERVE_TIMEOUT, (exc.stdout or b"")[:2000])
        r = None
    with open(logpath, "w") as fh:
        fh.write(out)
    ok = r is not None and r.returncode == 0 and "OK:" in out
    w.emit({"rec": "deploy", "arm": arm, "depth": depth, "label": label, "deck": deck,
            "model": model, "ok": ok, "wall_s": round(time.time() - t0, 1),
            "log": os.path.basename(logpath), "tail": out[-800:]})
    log("deploy arm %s label=%s: %s (%.0fs)" % (arm, label, "OK" if ok else "FAILED",
                                                time.time() - t0))
    return ok, out


def verify_live(w, arm, label):
    """Read-back: which model is live, its registration/context/incarnation."""
    _deck, model, depth = ARMS[arm]
    try:
        doc, comps = read_status(URL, model)
        live = comps["registration"] == "ready"
        w.emit({"rec": "verify", "arm": arm, "label": label, "model": model,
                "registration": comps["registration"], "context_length": comps["context_length"],
                "incarnation": comps["incarnation"], "live": live})
        return live, comps
    except Exception as exc:                                  # noqa: BLE001
        w.emit({"rec": "verify", "arm": arm, "label": label, "model": model, "error": repr(exc)})
        return False, {}


# ------------------------------------------------------------------ requests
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
        except Exception:                                     # noqa: BLE001
            err_body = ""
        return {"session": sess, "http_status": exc.code, "ok": False, "finish_reason": None,
                "content_head": "", "usage": None, "ttft_s": None, "gen_s": None, "chunks": 0,
                "decode_tok_s": None, "ms_tok": None, "wall_s": round(t1 - t0, 3),
                "error": "HTTPError %s %s" % (exc.code, err_body)}
    except Exception as exc:                                  # noqa: BLE001
        t1 = time.time()
        return {"session": sess, "http_status": None, "ok": False, "finish_reason": None,
                "content_head": content_head, "usage": usage,
                "ttft_s": round((first or t0) - t0, 3) if first else None, "gen_s": None,
                "chunks": n, "decode_tok_s": None, "ms_tok": None,
                "wall_s": round(t1 - t0, 3),
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:400])}


# ------------------------------------------------------------------ acceptance probes
def ws_probe(path, timeout=8):
    """Raw-socket WebSocket handshake to /v1/observe; record whatever comes back."""
    out = {}
    try:
        import base64
        s = socket.create_connection(("127.0.0.1", 8402), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:8402\r\nUpgrade: websocket\r\n"
                   "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                   "Sec-WebSocket-Version: 13\r\n\r\n" % (path, key)).encode())
        data = b""
        try:
            while len(data) < 65536:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        except socket.timeout:
            pass
        s.close()
        out = {"ok": True, "raw": data.decode("utf-8", "replace")[:1500]}
    except Exception as exc:                                  # noqa: BLE001
        out = {"ok": False, "error": repr(exc)}
    return out


class LogzTap(threading.Thread):
    """SSE capture of /logz/stream for the life of a run (stop_evt ends it)."""

    def __init__(self, w, tag, stop_evt, budget):
        super().__init__(daemon=True)
        self.w, self.tag, self.stop, self.budget = w, tag, stop_evt, budget

    def run(self):
        events = []
        try:
            req = urllib.request.Request(URL + "/logz/stream",
                                         headers={"Accept": "text/event-stream"})
            with urllib.request.urlopen(req, timeout=self.budget + 30) as resp:
                t0 = time.time()
                for raw in resp:
                    if self.stop.is_set() or time.time() - t0 > self.budget:
                        break
                    line = raw.decode("utf-8", "replace").strip()
                    if line.startswith("data:"):
                        events.append(line[5:].strip())
        except Exception as exc:                              # noqa: BLE001
            events.append(json.dumps({"capture_error": repr(exc)}))
        draftish = [e for e in events
                    if re.search(r"draft|accept|specul|dspark", e, re.I)]
        with open(os.path.join(self.w.outdir, "logz-%s.log" % self.tag), "w") as fh:
            fh.write("\n".join(events) + "\n")
        with open(os.path.join(self.w.outdir, "logz-%s-draft.log" % self.tag), "w") as fh:
            fh.write("\n".join(draftish) + "\n")
        self.result = {"events": len(events), "draft_events": len(draftish),
                       "draft_sample": draftish[:5]}

    def finish(self, settle=3.0):
        time.sleep(settle)
        self.stop.set()
        self.join(timeout=30)
        return getattr(self, "result", {"events": None, "note": "capture did not finish"})


def journal_probe(w, tag, since_epoch):
    """journalctl -u loom-serve-apu since `since_epoch`; keep the draft/reject-relevant lines."""
    out = {"ok": False}
    try:
        r = subprocess.run(["sudo", "-n", "journalctl", "-u", "loom-serve-apu",
                            "--since", "@%d" % since_epoch, "--no-pager", "-o", "short-iso"],
                           capture_output=True, text=True, timeout=90)
        lines = r.stdout.splitlines()
        filt = [l for l in lines if re.search(
            r"draft|accept|specul|dspark|reject|refus|diagnostic|code 3|code 8|pool", l, re.I)]
        with open(os.path.join(w.outdir, "journal-%s.log" % tag), "w") as fh:
            fh.write("\n".join(lines) + "\n")
        with open(os.path.join(w.outdir, "journal-%s-draft.log" % tag), "w") as fh:
            fh.write("\n".join(filt) + "\n")
        out = {"ok": r.returncode == 0, "lines": len(lines), "filtered": len(filt),
               "sample": filt[:10]}
    except Exception as exc:                                  # noqa: BLE001
        out = {"ok": False, "error": repr(exc)}
    return out


def acceptance_probes(w, arm, model, label, since_epoch):
    """The acceptance-counter hunt (task step 3): metrics + observe + variants + logz + journal."""
    rec = {"rec": "acceptance_probes", "arm": arm, "label": label}
    try:
        rec["metrics"] = metrics_observations(URL, model)
    except Exception as exc:                                  # noqa: BLE001
        rec["metrics"] = {"error": repr(exc)}
    rec["v1_observe_ws"] = ws_probe("/v1/observe")
    try:
        body = json.dumps({"model": model}).encode()
        req = urllib.request.Request(URL + "/v1/models/variants", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            rec["v1_models_variants_post"] = resp.read().decode("utf-8", "replace")[:800]
    except urllib.error.HTTPError as exc:
        try:
            rec["v1_models_variants_post"] = ("HTTP %s " % exc.code) + \
                exc.read().decode("utf-8", "replace")[:400]
        except Exception:                                     # noqa: BLE001
            rec["v1_models_variants_post"] = "HTTP %s" % exc.code
    except Exception as exc:                                  # noqa: BLE001
        rec["v1_models_variants_post"] = repr(exc)
    return rec


# ------------------------------------------------------------------ rounds
def run_short_round(w, arm, label, prompt, pkey, max_tokens=SHORT_MAX, timeout=REQ_TIMEOUT):
    deck, model, depth = ARMS[arm]
    tag = "short-%s-%s" % (arm, label)
    log("short round arm=%s %s (depth %d)" % (arm, label, depth))
    since_epoch = int(time.time())
    comps_before = save_status(w, URL, model, tag + "-before", 1, SHORT_TARGET)
    obs_before = metrics_observations(URL, model)
    counters_before = obs_before["fields"]
    sess = "drc-%s-%s" % (arm, label)
    tap_stop = threading.Event()
    tap = LogzTap(w, tag, tap_stop, 900)
    tap.start()
    t0 = time.time()
    r = chat(URL, model, prompt, max_tokens, sess, timeout=timeout)
    tap.finish()
    obs_after = settle_fetch(lambda: metrics_observations(URL, model))[0]
    counters_after = obs_after["fields"]
    comps_after = settle_fetch(lambda: save_status(w, URL, model, tag + "-after", 1, SHORT_TARGET))[0]
    r.update(rec="request", arm=arm, shape="short", label=label, depth=depth, model=model,
             prompt_key=pkey, prompt_tokens=SHORT_TARGET)
    delta = {f: counters_after.get(f, 0) - counters_before.get(f, 0) for f in set(
        counters_before) | set(counters_after)}
    w.emit(r)
    w.emit({"rec": "run", "arm": arm, "shape": "short", "label": label, "depth": depth,
            "wall_s": round(time.time() - t0, 2), "ok": r["ok"],
            "pool_before": pool_line(comps_before), "pool_after": pool_line(comps_after),
            "committed_before": comps_before.get("memory_retained_committed_bytes"),
            "committed_after": comps_after.get("memory_retained_committed_bytes"),
            "cached_before": comps_before.get("memory_retained_cached_bytes"),
            "cached_after": comps_after.get("memory_retained_cached_bytes"),
            "counters_before": counters_before, "counters_after": counters_after,
            "counters_delta": delta, "incarnation": obs_after.get("incarnation")})
    log("short arm=%s %s: ok=%s ttft=%s tok_s=%s ms/tok=%s usage=%s | %s -> %s"
        % (arm, label, r["ok"], r.get("ttft_s"), r.get("decode_tok_s"), r.get("ms_tok"),
           r.get("usage"), pool_line(comps_before), pool_line(comps_after)))
    if arm == "B" or label == "p1":
        w.emit(acceptance_probes(w, arm, model, tag, since_epoch))
    if hasattr(tap, "result"):
        w.emit(dict(tap.result, rec="logz", arm=arm, shape="short", label=label))
    w.emit(dict(journal_probe(w, tag, since_epoch), rec="journal", arm=arm,
                shape="short", label=label))
    return r


def run_long_round(w, arm, label, prompts, max_tokens=LONG_MAX, warm=False, timeout=1800):
    """One 4-row round: `prompts` = [(sess, pkey, text, tokens)] fired concurrently."""
    _deck, model, depth = ARMS[arm]
    kind = "warm" if warm else "scored"
    tag = "long-%s-%s" % (arm, label)
    rows = len(prompts)
    total = sum(p[3] for p in prompts)
    log("long round arm=%s %s %s (depth %d, %d rows)" % (arm, label, kind, depth, rows))
    since_epoch = int(time.time())
    comps_before = save_status(w, URL, model, tag + "-before", rows, total)
    obs_before = metrics_observations(URL, model)
    counters_before = obs_before["fields"]
    tap_stop = threading.Event()
    tap = LogzTap(w, tag, tap_stop, 3600)
    tap.start()
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=rows) as ex:
        futs = {ex.submit(chat, URL, model, text, max_tokens, sess, timeout=timeout):
                (sess, pkey, mtok) for sess, pkey, text, mtok in prompts}
        results = []
        for fut in cf.as_completed(futs):
            sess, pkey, mtok = futs[fut]
            res = fut.result()
            res.update(prompt_key=pkey, requested_tokens=mtok)
            results.append(res)
    tap.finish()
    obs_after = settle_fetch(lambda: metrics_observations(URL, model))[0]
    counters_after = obs_after["fields"]
    comps_after = settle_fetch(
        lambda: save_status(w, URL, model, tag + "-after", rows, total))[0]
    for r in sorted(results, key=lambda x: x["session"]):
        r.update(rec="request", arm=arm, shape="long", kind=kind, label=label, depth=depth,
                 model=model)
        w.emit(r)
    wall = time.time() - t0
    ok_rows = [r for r in results if r["ok"]]
    rates = [r["decode_tok_s"] for r in ok_rows if isinstance(r.get("decode_tok_s"), (int, float))]
    ms = [r["ms_tok"] for r in ok_rows if isinstance(r.get("ms_tok"), (int, float))]
    ttfts = [r["ttft_s"] for r in results if isinstance(r.get("ttft_s"), (int, float))]
    cacheds = [(r.get("usage") or {}).get("cached") for r in ok_rows]
    valid = (not warm) and len(ok_rows) == rows and \
        all(c is not None and c >= LONG_MIN_CACHED for c in cacheds) and \
        all(t <= LONG_MAX_TTFT for t in ttfts) and \
        all((r.get("finish_reason") in ("stop", "length")) for r in ok_rows)
    delta = {f: counters_after.get(f, 0) - counters_before.get(f, 0) for f in set(
        counters_before) | set(counters_after)}
    run_rec = {"rec": "run", "arm": arm, "shape": "long", "kind": kind, "label": label,
               "depth": depth, "rows": rows, "wall_s": round(wall, 2),
               "requests_ok": len(ok_rows), "valid": valid,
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
               "counters_before": counters_before, "counters_after": counters_after,
               "counters_delta": delta, "incarnation": obs_after.get("incarnation"),
               "errors": {r["session"]: r["error"] for r in results if not r["ok"]}}
    w.emit(run_rec)
    logz = tap.result if hasattr(tap, "result") else None
    if logz:
        run_rec["logz"] = logz
        w.emit(dict(logz, rec="logz", arm=arm, shape="long", label=label, kind=kind))
    log("long arm=%s %s %s: ok=%d/%d wall=%.0fs agg=%s tok/s median_ms_tok=%s valid=%s | %s -> %s"
        % (arm, label, kind, len(ok_rows), rows, wall, run_rec["aggregate_decode_tok_s"],
           run_rec["median_ms_tok"], valid, pool_line(comps_before), pool_line(comps_after)))
    for r in results:
        if not r["ok"]:
            log("  ERROR %s: %s" % (r["session"], r["error"]))
    if arm == "B" or label in ("a1-r1", "a2-r1"):
        w.emit(acceptance_probes(w, arm, model, tag, since_epoch))
    w.emit(dict(journal_probe(w, tag, since_epoch), rec="journal", arm=arm,
                shape="long", label=label, kind=kind))
    return run_rec


# ------------------------------------------------------------------ prompts
def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def fit(w, prompt_for, url, model, chars_builder, key, target, max_tokens, floor):
    """Largest measured token count <= min(target, context-max_tokens) and >= floor (bench4x192k)."""
    cap = CONTEXT - max_tokens
    hi_bound = int(cap * CPTS_PRIOR)
    chars = max(1, min(int(round(target * CPTS_PRIOR)), hi_bound))
    tol = max(4, int(target * 0.0005))
    probes, best, last = [], None, None
    for _ in range(8):
        text = chars_builder(chars)
        tok = tokenize(url, model, text)
        sha = hashlib.sha256(text.encode()).hexdigest()
        probes.append({"chars": len(text), "tokens": tok})
        w.emit({"rec": "prompt", "key": key, "chars": len(text), "tokens": tok, "sha256": sha})
        if tok <= min(target, cap):
            if best is None or tok > best["tokens"]:
                best = {"tokens": tok, "chars": len(text), "sha256": sha, "text": text}
            if target - tok <= tol:
                break
            nxt = min(hi_bound, chars + max(1, int((target - tok) * CPTS_PRIOR)))
        else:
            cpts = len(text) / float(tok)
            nxt = max(1, chars - max(1, int((tok - min(target, cap)) * cpts)))
        if nxt == last:
            break
        last, chars = chars, nxt
    if best is None or best["tokens"] < floor:
        raise SystemExit("cannot fit %d tokens (floor %d) for %s: %s"
                         % (target, floor, key, json.dumps(probes)))
    return best


def plan_prompts(w):
    prompt_for = load_prompt_for(DRIVER)
    plan = {}
    plan["short"] = fit(w, prompt_for, URL, MODEL_A,
                        lambda c: prompt_for(c, SHORT_SEED), "short-s%d" % SHORT_SEED,
                        SHORT_TARGET, SHORT_MAX, 0)
    for i, seed in enumerate(LONG_SEEDS):
        key = "long-s%d" % seed
        plan[key] = fit(w, prompt_for, URL, MODEL_A,
                        lambda c, s=seed: prompt_for(c, s), key,
                        LONG_TARGET, LONG_MAX, LONG_MIN)
    with open(os.path.join(w.outdir, "prompts.json"), "w") as fh:
        json.dump({"model": MODEL_A, "url": URL, "sampling": SAMPLING,
                   "planned_with_model": MODEL_A,
                   "short": {"seed": SHORT_SEED, "tokens": plan["short"]["tokens"],
                             "chars": plan["short"]["chars"], "sha256": plan["short"]["sha256"],
                             "max_tokens": SHORT_MAX},
                   "long": [{
                       "seed": seed, "tokens": plan["long-s%d" % seed]["tokens"],
                       "chars": plan["long-s%d" % seed]["chars"],
                       "sha256": plan["long-s%d" % seed]["sha256"], "max_tokens": LONG_MAX}
                       for seed in LONG_SEEDS]}, fh, indent=1)
    return plan


# ------------------------------------------------------------------ restore / main
def restore_production(w, reason):
    log("RESTORE: restoring production (reason: %s)" % reason)
    ok, out = serve_deck(w, "A", "restore-%s" % time.strftime("%H%M%S", time.gmtime()))
    live, comps = verify_live(w, "A", "restore-verify")
    model_listed = None
    try:
        _s, raw = http_get(URL, "/v1/models")
        model_listed = json.dumps(json.loads(raw))[:400]
    except Exception as exc:                                  # noqa: BLE001
        model_listed = "error: %r" % exc
    device = None
    try:
        r = subprocess.run(["sudo", "-n", "fuser", "-v", "/dev/kfd"],
                           capture_output=True, text=True, timeout=30)
        device = (r.stdout + r.stderr).strip()
    except Exception as exc:                                  # noqa: BLE001
        device = "fuser error: %r" % exc
    rec = {"rec": "restore", "reason": reason, "serve_ok": ok, "registration": comps.get(
        "registration"), "context_length": comps.get("context_length"),
           "model_listed": model_listed, "kfd_holders": device, "tail": out[-600:],
           "ok": ok and live}
    w.emit(rec)
    with open(os.path.join(w.outdir, "restore.json"), "w") as fh:
        json.dump(rec, fh, indent=1)
    if not rec["ok"]:
        print("RESTORE FAILED: production not verified after restore (see restore.json)",
              flush=True)
    else:
        print("RESTORE OK: production verified (registration ready, 391 probe in serve_deck)",
              flush=True)
    return rec


def probe391(model):
    body = {"model": model,
            "messages": [{"role": "user", "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=600))
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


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

    try:
        # ---- phase 0: preflight on the live (production) model ----------------
        log("phase 0: preflight on live production model")
        live, comps = verify_live(w, "A", "preflight")
        if not live:
            raise SystemExit("production model not live at start: %s" % comps)
        answer = probe391(MODEL_A)
        w.emit({"rec": "preflight", "answer_391": answer, "ok": "391" in answer})
        log("preflight 391 probe -> %r" % answer)
        if "391" not in answer:
            raise SystemExit("preflight 391 probe failed on production: %r" % answer)
        w.emit(acceptance_probes(w, "A", MODEL_A, "preflight", int(time.time())))

        plan = plan_prompts(w)
        short_text = plan["short"]["text"]
        log("prompts planned: short %d tokens; long %s" % (
            plan["short"]["tokens"],
            json.dumps({k: v["tokens"] for k, v in plan.items() if k.startswith("long")})))

        # ---- phase 1: short shape, 4 pairs, strict alternation ----------------
        for arm, label in SHORT_ORDER:
            if w.aborted:
                raise SystemExit("aborted during short phase")
            ok, _out = serve_deck(w, arm, "s-%s" % label)
            if not ok:
                if arm == "B":
                    raise SystemExit("arm B (draft_depth 3) deploy failed on short %s — "
                                     "stopping the d3 arm per task boundary" % label)
                raise SystemExit("arm A deploy failed on short %s" % label)
            run_short_round(w, arm, label, short_text, "short-s%d" % SHORT_SEED)

        # ---- phase 2: long shape: 4 deploys, each ONE warm + TWO scored rounds ----
        long_prompts = [
            ("drc-%s-%s-s%d" % (arm, label, seed), "long-s%d" % seed,
             plan["long-s%d" % seed]["text"], plan["long-s%d" % seed]["tokens"])
            for seed in LONG_SEEDS
        ]
        for arm, label in ("A", "a1"), ("B", "b1"), ("A", "a2"), ("B", "b2"):
            if w.aborted:
                raise SystemExit("aborted during long phase")
            ok, _out = serve_deck(w, arm, "l-%s" % label)
            if not ok:
                if arm == "B":
                    raise SystemExit("arm B deploy failed on long %s — stopping the d3 arm" % label)
                raise SystemExit("arm A deploy failed on long %s" % label)
            warm_prompts = [
                ("drc-%s-%s-warm-s%d" % (arm, label, seed), "long-s%d" % seed,
                 plan["long-s%d" % seed]["text"], plan["long-s%d" % seed]["tokens"])
                for seed in LONG_SEEDS
            ]
            run_long_round(w, arm, label + "-warm", warm_prompts, max_tokens=8, warm=True)
            run_long_round(w, arm, label + "-r1", long_prompts, max_tokens=LONG_MAX)
            run_long_round(w, arm, label + "-r2", long_prompts, max_tokens=LONG_MAX)

        log("all scored rounds complete")
    except BaseException as exc:                              # noqa: BLE001
        failed["msg"] = failed["msg"] or "%s: %s" % (type(exc).__name__, str(exc)[:300])
        log("FAILURE: %s" % failed["msg"])
    finally:
        restore_production(w, failed["msg"] or "completed — final production restore")
        with open(os.path.join(w.outdir, "DONE"), "w") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n" +
                     (failed["msg"] or "completed clean") + "\n")


if __name__ == "__main__":
    main()
