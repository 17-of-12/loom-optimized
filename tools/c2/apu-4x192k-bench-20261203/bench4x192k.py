#!/usr/bin/env python3
"""bench4x192k.py — the driver for the definitive four-agent 192K window on strix-play.

Window: `tools/c2/apu-4x192k-bench-20261203/`. Runs on strix-play against
`http://127.0.0.1:8402` (`loom-serve-apu.service`, deck `inkling-apu-pool64`, program
`llm.loom 4632583b…`, `--memory_bytes=64gib`). The verdict is produced by `gate4x192k.py` from
the jsonl this file writes; the gate was committed and selftested before this driver ran a single
request, and every field the gate reads is written here.

What it does, in the shape the task prescribes:

  phase `single`  restart (optional) -> one 191,500-192,000-token request, max_tokens 512,
                  temperature 1.0 + fixed seed (BENCHMARK-METHOD.md SAMPLING) -> the same-window
                  single-session denominator and the cold TTFT the warm round is compared with.
  phase `four`    restart -> r1: four concurrent sessions (seeds 11..14, the same strings the
                  apu-pool64 and apu-concurrency windows sent), max_tokens 512;
                  -> r2: the same four sessions with --append-tokens appended to each own history
                     (same X-Loom-Session ids), so cached_tokens is measurable;
                  -> r3: one additional fresh deep request while those four are still resident.

The missing snapshot (the reason this window exists): every request thread calls a PeakTrigger,
and the moment the last in-flight request of a round emits its first token — i.e. all four rows
generating at once — one full `GET /v1/status` body is written to `status-<round>-peak.json` with
the sibling `status-<round>-peak.meta.json` (`{"rows":4,"tokens":<measured>}`, plus the four
component classes). Status bodies are also captured before and after every round, and the four
component classes (`parameters.primary.committed_bytes`, `memory.storage.committed_bytes`,
`memory.workspace.committed_bytes`, `memory.retained.committed_bytes`) are additionally sampled
into the per-round CSV so the peak is a curve and not a single point.

Prompt sizes are never estimated: every string is measured through `POST /tokenize` and the exact
measured string (sha256 recorded, every probe kept) is the string that is sent. The text comes
from the harness's own generator (`prompt_for` from $HOME/apuprof/driver.py, imported, not
copied), which is what every previous window on this box sent.

Sampling every --sample-interval s (default 5): `/proc/meminfo`, the GPU (`rocm-smi` when
present, else `/sys/class/drm/card0/device/mem_info_{vram,gtt}_used` — rocm-smi/amd-smi are not
installed on strix-play), and the pool's four component classes.

Usage (on strix-play)
  python3 bench4x192k.py --phase all --outdir $HOME/apu-4x192k-20261203 \
      --restart-cmd "sudo -n systemctl restart loom-serve-apu"
  python3 bench4x192k.py --phase single --outdir ... --tokens 4000 --max-tokens 48   # smoke
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import threading
import time
import urllib.error
import urllib.request

# chars/token measured on this box with this model (529,000 chars -> 192,021 tokens; the
# apu192k-20261203 bisection agrees: 528,964 -> 191,996). Used ONLY as the first probe of the
# sizing search — every reported number is a real POST /tokenize result for the exact string sent.
CPTS_PRIOR = 2.7549
DEFAULT_URL = "http://127.0.0.1:8402"
DEFAULT_MODEL = "inkling-apu-pool64"
DEFAULT_DRIVER = "/home/austinsr/apuprof/driver.py"   # the harness generator (imported)
# BENCHMARK-METHOD.md SAMPLING — every measurement in the project uses these, never temperature 0.
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 1234}


# ------------------------------------------------------------------ http helpers
def http_get(url, path, timeout=30):
    req = urllib.request.Request(url + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def tokenize(url, model, text, timeout=120):
    """The server's own token count for this exact string."""
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


# ------------------------------------------------------------------ prompt sizing
class Measurer:
    """Builds prompt strings and remembers the server's measured size for each one.

    No row is ever sent at a size nobody measured: `fit` searches the builder's `chars` axis
    until the measured token count is the largest value <= the target, keeps the exact text it
    measured (sha256 recorded, every probe kept) and `text()` hands that same string back.
    """

    def __init__(self, url, model):
        self.url, self.model = url, model
        self.records = []
        self.texts = {}

    def measure(self, text, key, chars, extra=None):
        rec = {"key": key, "chars": chars, "tokens": tokenize(self.url, self.model, text),
               "sha256": hashlib.sha256(text.encode()).hexdigest()}
        if extra:
            rec.update(extra)
        self.records.append(rec)
        self.texts[key] = text
        return rec

    def text(self, key):
        return self.texts[key]

    def fit(self, builder, key, target, max_tokens, context, floor=None, max_chars=None):
        """Largest measured token count <= min(target, context - max_tokens) and >= floor."""
        cap = context - max_tokens
        lo = floor if floor is not None else 0
        hi_bound = max_chars if max_chars else int(cap * CPTS_PRIOR)
        chars = max(1, min(int(round(target * CPTS_PRIOR)), hi_bound))
        tol = max(4, int(target * 0.0005))
        probes, best, last = [], None, None
        for _ in range(8):
            rec = self.measure(builder(chars), key, chars)
            probes.append({"chars": rec["chars"], "tokens": rec["tokens"]})
            if rec["tokens"] <= min(target, cap):
                if best is None or rec["tokens"] > best["tokens"]:
                    best = rec
                if target - rec["tokens"] <= tol:
                    break
                nxt = min(hi_bound, chars + max(1, int((target - rec["tokens"]) * CPTS_PRIOR)))
            else:
                cpts = chars / float(rec["tokens"])
                nxt = max(1, chars - max(1, int((rec["tokens"] - min(target, cap)) * cpts)))
            if nxt == last:
                break
            last, chars = chars, nxt
        if best is None or best["tokens"] < lo:
            raise SystemExit("cannot fit %d tokens (floor %d, cap %d) for %s: probes %s"
                             % (target, lo, cap, key, json.dumps(probes)))
        out = dict(best)
        out["target_tokens"] = target
        out["probes"] = probes
        return out


# ------------------------------------------------------------------ status / gpu reads
PEAK_COMPONENTS = ("parameters.primary.committed_bytes", "memory.storage.committed_bytes",
                   "memory.workspace.committed_bytes", "memory.retained.committed_bytes")


def status_components(doc):
    """The four component classes the byte accountant needs, from a parsed /v1/status body.

    Verified against two sources: the served body read off the box (`GET /v1/status`) and
    `tools/c2/apu-pool64-20261203/status-64gib.json`. The layout is:
      parameters  -> data[i].loom.parameters.primary.committed_bytes
                     (older bodies put the same block at data[i].parameters.primary)
      memory.*    -> server.resources.pools[j].memory.{storage,workspace,retained}.committed_bytes
    The pool a model uses is named by `data[i].loom.pool`, so the pairing is read from the body
    rather than hardcoded to index 0 (single-pool servers fall back to pools[0]).
    """
    out = {c: None for c in PEAK_COMPONENTS}
    data = doc.get("data") or []
    model = data[0] if data else {}
    loom = model.get("loom") or {}
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool_obj = next((p for p in pools if p.get("key") == loom.get("pool")), pools[0]) \
        if (data and pools) else (pools[0] if pools else None)
    mem = (pool_obj or {}).get("memory") or {}
    # `parameters.primary` lives under `loom` on the current SDK, at the model level on older ones
    params = loom.get("parameters") or model.get("parameters") or {}
    primary = params.get("primary") or {}
    out["parameters.primary.committed_bytes"] = primary.get("committed_bytes")
    for cls in ("storage", "workspace", "retained"):
        if pool_obj is not None:
            out["memory.%s.committed_bytes" % cls] = (mem.get(cls) or {}).get("committed_bytes")
    # the extra fields the byte accountant cross-checks (committed vs reserved/peak/cached)
    for field in ("reserved_bytes", "pending_bytes", "releasing_bytes", "pinned", "phase",
                  "activations", "deactivations", "pins"):
        out["parameters.primary.%s" % field] = primary.get(field)
    for field in ("limit_bytes", "reserved_bytes", "peak_bytes", "cached_bytes",
                  "abandoned_bytes", "pending_bytes", "releasing_bytes"):
        if pool_obj is not None:
            out["memory.retained.%s" % field] = (mem.get("retained") or {}).get(field)
    return out


def read_status(url, timeout=20):
    """GET /v1/status -> (raw text, parsed doc, summary dict). Raises on an unreadable body."""
    status, raw = http_get(url, "/v1/status", timeout=timeout)
    doc = json.loads(raw)
    data = doc.get("data") or []
    model = data[0] if data else {}
    loom = model.get("loom") or {}
    state = loom.get("status") or model.get("status") or {}
    err = doc.get("error")
    summ = {"http_status": status,
            "registrations": sorted(str(m.get("loom", {}).get("registration")
                                       if isinstance(m.get("loom"), dict) else None)
                                    for m in data),
            "error_code": err.get("code") if isinstance(err, dict) else err,
            "model_ids": sorted(str(m.get("id")) for m in data),
            "context_lengths": sorted(str(m.get("context_length")) for m in data),
            "status_phase": state.get("phase"),
            "active_requests": state.get("active_requests"),
            "queued_requests": state.get("queued_requests"),
            "admission": state.get("admission"),
            "held_requests": (doc.get("server") or {}).get("held_requests")}
    return raw, doc, summ


def save_status(url, path, rows, tokens, extra=None, timeout=20):
    """Fetch the FULL /v1/status body to `path`, write its .meta.json sibling, return the record.

    This is the artifact the task calls "the missing snapshot": the full body plus the annotation
    {"rows": <n>, "tokens": <measured>} and the four component classes.
    """
    raw, doc, summ = read_status(url, timeout=timeout)
    with open(path, "w") as fh:
        fh.write(raw)
    comps = status_components(doc)
    meta = {"rows": rows, "tokens": tokens}
    meta.update({"captured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 "components": comps, "registration": "|".join(summ["registrations"]),
                 "error_code": summ["error_code"], "active_requests": summ["active_requests"],
                 "queued_requests": summ["queued_requests"]})
    if extra:
        meta.update(extra)
    with open(path + ".meta.json", "w") as fh:
        json.dump(meta, fh, indent=1, sort_keys=True)
    rec = {"rec": "status", "path": os.path.basename(path), "rows": rows, "tokens": tokens,
           "registration": "|".join(summ["registrations"]), "error_code": summ["error_code"],
           "active_requests": summ["active_requests"], "queued_requests": summ["queued_requests"],
           "http_status": summ["http_status"], "components": comps}
    return rec


def gpu_mem():
    """VRAM/GTT usage bytes: rocm-smi when installed, else the sysfs counters (AGENTS.md/skill:
    rocm-smi and amd-smi are NOT installed on strix-play; sysfs answers the same numbers)."""
    out = {"vram_used_bytes": None, "gtt_used_bytes": None,
           "vram_total_bytes": None, "gtt_total_bytes": None, "src": None}
    dev = "/sys/class/drm/card0/device"
    for name, key in (("mem_info_vram_used", "vram_used_bytes"),
                      ("mem_info_gtt_used", "gtt_used_bytes"),
                      ("mem_info_vram_total", "vram_total_bytes"),
                      ("mem_info_gtt_total", "gtt_total_bytes")):
        try:
            with open(os.path.join(dev, name)) as fh:
                out[key] = int(fh.read().strip())
            out["src"] = "sysfs"
        except (OSError, ValueError):
            pass
    if shutil.which("rocm-smi"):
        try:
            txt = subprocess.run(["rocm-smi", "--showmeminfo", "vram", "--json"],
                                 capture_output=True, text=True, timeout=20).stdout
            doc = json.loads(txt)
            for _k, v in (doc.get("card0") or doc).items() if isinstance(doc, dict) else []:
                if isinstance(v, dict) and "VRAM Total Used Memory (B)" in v:
                    out["rocm_smi_vram_used_bytes"] = int(v["VRAM Total Used Memory (B)"])
                    out["src"] = "sysfs+rocm-smi"
        except Exception:                                    # noqa: BLE001 - never fatal
            pass
    return out


def meminfo():
    out = {}
    with open("/proc/meminfo") as fh:
        for line in fh:
            k, v = line.split(":", 1)
            out[k] = int(v.strip().split()[0])
    return out


# ------------------------------------------------------------------ sampler
class Sampler(threading.Thread):
    """Every --interval s: /proc/meminfo + GPU counters + the four pool component classes.

    Writes `samples-<round>.csv` (full history) and keeps the troughs/maxima the gate grades.
    """
    COLUMNS = ["ts", "mem_available_kb", "mem_free_kb", "swap_free_kb",
               "vram_used_bytes", "vram_total_bytes", "gtt_used_bytes", "gtt_total_bytes",
               "parameters.primary.committed_bytes", "parameters.primary.reserved_bytes",
               "memory.storage.committed_bytes", "memory.workspace.committed_bytes",
               "memory.retained.committed_bytes", "memory.retained.limit_bytes",
               "memory.retained.reserved_bytes", "memory.retained.peak_bytes",
               "memory.retained.cached_bytes",
               "pool_http_status", "registrations", "status_error"]

    MAX_KEYS = ("vram_used_bytes", "gtt_used_bytes",
                "parameters.primary.committed_bytes",
                "memory.storage.committed_bytes",
                "memory.workspace.committed_bytes",
                "memory.retained.committed_bytes",
                "memory.retained.peak_bytes")

    def __init__(self, url, path, interval):
        super().__init__(daemon=True)
        self.url, self.path, self.interval = url, path, interval
        self.stop = threading.Event()
        self.n = 0
        self.errors = 0
        self.min_mem_available_kb = None
        self.max = {k: None for k in self.MAX_KEYS}

    def _observe(self, key, value):
        if isinstance(value, int):
            cur = self.max.get(key)
            self.max[key] = value if cur is None else max(cur, value)

    def summary(self):
        """The `memsample` jsonl record: trough + every component-class maximum."""
        rec = {"rec": "memsample", "interval_s": self.interval, "count": self.n,
               "error_count": self.errors,
               "min_mem_available_kb": self.min_mem_available_kb,
               "min_mem_available_gib": round(self.min_mem_available_kb / 1048576.0, 3)
               if isinstance(self.min_mem_available_kb, int) else None}
        alias = {"vram_used_bytes": "max_vram_used_bytes",
                 "gtt_used_bytes": "max_gtt_used_bytes",
                 "parameters.primary.committed_bytes": "max_parameters_primary_committed_bytes",
                 "memory.storage.committed_bytes": "max_memory_storage_committed_bytes",
                 "memory.workspace.committed_bytes": "max_memory_workspace_committed_bytes",
                 "memory.retained.committed_bytes": "max_memory_retained_committed_bytes",
                 "memory.retained.peak_bytes": "max_memory_retained_peak_bytes"}
        for key, name in alias.items():
            rec[name] = self.max.get(key)
        # `max_pool_committed_bytes` is the pool's committed total (the retained class), which is
        # the field the pool64 window recorded as `pool committed` - keep the same name.
        rec["max_pool_committed_bytes"] = self.max.get("memory.retained.committed_bytes")
        return rec

    def sample_once(self, fh):
        m = meminfo()
        g = gpu_mem()
        row = {"ts": int(time.time()), "mem_available_kb": m.get("MemAvailable"),
               "mem_free_kb": m.get("MemFree"), "swap_free_kb": m.get("SwapFree"),
               "status_error": ""}
        try:
            _raw, doc, summ = read_status(self.url, timeout=15)
            comps = status_components(doc)
            row["pool_http_status"] = summ["http_status"]
            row["registrations"] = "|".join(summ["registrations"]).replace(",", ";")
            row.update(comps)                                # every component class, in the csv
            for key in self.MAX_KEYS:
                self._observe(key, comps.get(key))
        except Exception as exc:                             # noqa: BLE001 - recorded, not fatal
            self.errors += 1
            row["status_error"] = repr(exc)[:120]
        row.update(g)
        self.n += 1
        if isinstance(row.get("vram_used_bytes"), int):
            self._observe("vram_used_bytes", row["vram_used_bytes"])
        if isinstance(row.get("gtt_used_bytes"), int):
            self._observe("gtt_used_bytes", row["gtt_used_bytes"])
        if isinstance(row.get("mem_available_kb"), int):
            cur = self.min_mem_available_kb
            self.min_mem_available_kb = row["mem_available_kb"] if cur is None \
                else min(cur, row["mem_available_kb"])
        fh.write(",".join("" if row.get(c) is None else str(row.get(c))
                          for c in self.COLUMNS) + "\n")

    def run(self):
        with open(self.path, "w") as fh:
            fh.write(",".join(self.COLUMNS) + "\n")
            while not self.stop.is_set():
                try:
                    self.sample_once(fh)
                except Exception as exc:                     # noqa: BLE001
                    self.errors += 1
                    fh.write("%d,,,,,,SAMPLER_ERROR %s\n" % (int(time.time()), repr(exc)[:80]))
                fh.flush()
                self.stop.wait(self.interval)


# ------------------------------------------------------------------ the peak trigger
class PeakTrigger:
    """Fires exactly once, when the LAST in-flight request of a round emits its first token.

    That instant is the peak the byte accountant needs: every row the round was asked to run is
    admitted and generating simultaneously. The full /v1/status body captured there is written by
    `save_status`; the resulting record is collected into the round's jsonl.
    """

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


# ------------------------------------------------------------------ one request
def chat(url, model, prompt, max_tokens, sess, sampling, on_first_token=None):
    """One streaming chat completion -> HTTP status, ttft, decode rate, usage, output sizes.

    Includes `stream_options.include_usage` (driver.py's first version omitted it and recorded
    usage null on every request — apu192k-20261203 §9.1) and the project SAMPLING block, so the
    number is a non-greedy, seeded measurement (BENCHMARK-METHOD.md §0, AGENTS.md trap 18).
    """
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True}}
    body.update(sampling)
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
    content_chars = reasoning_chars = 0
    content_head = ""
    try:
        resp = urllib.request.urlopen(req, timeout=3600)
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
                continue                                     # a partial line is not a result
            choices = d.get("choices") or [{}]
            ch = choices[0] if choices else {}
            delta = ch.get("delta") or {}
            c, r = delta.get("content"), delta.get("reasoning_content")
            if c or r:
                if first is None:
                    first = time.time()
                    if on_first_token:
                        on_first_token(sess)
                n += 1
            if c:
                content_chars += len(c)
                if len(content_head) < 80:
                    content_head = (content_head + c)[:80]
            if r:
                reasoning_chars += len(r)
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "total": u.get("total_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        gen = t1 - (first or t1)
        return {"session": sess, "http_status": http_status, "ok": True,
                "finish_reason": finish, "content_chars": content_chars,
                "reasoning_chars": reasoning_chars, "content_head": content_head,
                "usage": usage, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
                "ttft_s": round((first or t1) - t0, 3), "gen_s": round(gen, 3), "chunks": n,
                "decode_tok_s": round(n / max(gen, 1e-9), 3), "wall_s": round(t1 - t0, 3),
                "error": None}
    except urllib.error.HTTPError as exc:                    # a refused request is a result
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:400]
        except Exception:                                    # noqa: BLE001
            err_body = ""
        return {"session": sess, "http_status": exc.code, "ok": False, "finish_reason": None,
                "content_chars": 0, "reasoning_chars": 0, "content_head": "", "usage": None,
                "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
                "ttft_s": None, "gen_s": None, "chunks": 0, "decode_tok_s": None,
                "wall_s": round(t1 - t0, 3),
                "error": "HTTPError %s %s" % (exc.code, err_body)}
    except Exception as exc:                                 # noqa: BLE001
        t1 = time.time()
        return {"session": sess, "http_status": None, "ok": False, "finish_reason": None,
                "content_chars": content_chars, "reasoning_chars": reasoning_chars,
                "content_head": content_head[:80], "usage": usage,
                "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
                "ttft_s": round((first or t1) - t0, 3) if first else None,
                "gen_s": None, "chunks": n, "decode_tok_s": None,
                "wall_s": round(t1 - t0, 3), "error": "%s: %s" % (type(exc).__name__,
                                                                  str(exc)[:300])}


# ------------------------------------------------------------------ one round
def run_round(args, prompt_set, round_name, phase, restart_cmd=None):
    """prompt_set: [(session, prompt_key, text, measured_tokens)] fired simultaneously.

    Writes the round's artifacts (status bodies + meta, sampler csv, request records, round
    summary record) into args.outdir and appends every record to args.jsonl.
    """
    outdir, jsonl = args.outdir, args.jsonl
    rows = len(prompt_set)
    tokens = sum(p[3] for p in prompt_set)
    log("phase=%s round=%s: %d row(s), %d measured prompt tokens" % (phase, round_name, rows, tokens))

    def emit(rec):
        with open(jsonl, "a") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")

    for _round, key, text, mtok in prompt_set:
        emit({"rec": "prompt", "round": round_name, "key": key, "chars": len(text),
              "tokens": mtok,
              "sha256": hashlib.sha256(text.encode()).hexdigest()})

    if restart_cmd:
        t0 = time.time()
        subprocess.run(restart_cmd, shell=True, check=True)
        ready_after = None
        while time.time() - t0 < args.restart_wait:
            try:
                _raw, doc, summ = read_status(args.url, timeout=20)
                if summ["registrations"] and all(r == "ready" for r in summ["registrations"]):
                    ready_after = round(time.time() - t0, 1)
                    break
            except Exception:                                # noqa: BLE001 - keep polling
                pass
            time.sleep(2)
        pre = save_status(args.url, os.path.join(outdir, "status-%s-pre-restart.json" % round_name),
                          rows, tokens, extra={"restart_cmd": restart_cmd})
        emit({"rec": "restart", "round": round_name, "cmd": restart_cmd,
              "ready_after_s": ready_after, "status_path": os.path.basename(pre["path"]),
              "registration": pre["registration"], "error_code": pre["error_code"],
              "components": pre["components"]})
        if ready_after is None:
            raise SystemExit("restart did not reach registration=ready within %ss (%s)"
                             % (args.restart_wait, json.dumps(pre)))

    pre = save_status(args.url, os.path.join(outdir, "status-%s-before.json" % round_name),
                      rows, tokens, extra={"phase": phase})
    pre["round"] = round_name
    pre["when"] = "before"
    emit(pre)

    sampler = Sampler(args.url, os.path.join(outdir, "samples-%s.csv" % round_name),
                      args.sample_interval)
    sampler.start()
    t0 = time.time()
    results = []

    def on_peak():
        path = os.path.join(outdir, "status-%s-peak.json" % round_name)
        rec = save_status(args.url, path, rows, tokens,
                          extra={"phase": phase,
                                 "note": "captured the instant the last row of %s emitted its first "
                                         "token; all %d rows generating" % (round_name, rows)})
        rec["round"], rec["when"] = round_name, "peak"
        with args.lock:
            args.pending_peak[round_name] = rec

    trigger = PeakTrigger(rows, on_peak) if rows > 0 else None
    with cf.ThreadPoolExecutor(max_workers=max(1, rows)) as ex:
        futs = {ex.submit(chat, args.url, args.model, text, args.max_tokens, sess,
                          SAMPLING, (trigger.notify if trigger else None)): (sess, key, mtok)
                for sess, key, text, mtok in prompt_set}
        for fut in cf.as_completed(futs):
            sess, key, mtok = futs[fut]
            rec = fut.result()
            rec.update(round=round_name, prompt_key=key, requested_tokens=mtok)
            results.append(rec)
    # the peak capture runs in its own thread; give it a moment to finish writing
    deadline = time.time() + 30
    while trigger and not trigger.fired and time.time() < deadline:
        time.sleep(0.5)
    while time.time() < deadline and round_name not in getattr(args, "pending_peak", {}):
        time.sleep(0.5)
    time.sleep(1.0)
    sampler.stop.set()
    sampler.join(timeout=args.sample_interval + 20)
    wall = time.time() - t0

    with args.lock:
        peak = args.pending_peak.pop(round_name, None)
    if peak:
        emit(peak)
    post = save_status(args.url, os.path.join(outdir, "status-%s-after.json" % round_name),
                       rows, tokens, extra={"phase": phase})
    post["round"], post["when"] = round_name, "after"
    emit(post)

    for r in sorted(results, key=lambda x: x["session"]):
        emit(dict(r, rec="request"))

    ok_rows = [r for r in results if r["ok"] and r.get("usage")]
    rates = [r["decode_tok_s"] for r in ok_rows if isinstance(r.get("decode_tok_s"), (int, float))]
    ttfts = [r["ttft_s"] for r in results if isinstance(r.get("ttft_s"), (int, float))]
    rnd_rec = {"rec": "round", "round": round_name, "phase": phase, "rows": rows,
               "requested_tokens_total": tokens,
               "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
               "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 + wall)),
               "wall_s": round(wall, 2), "requests_ok": len(ok_rows),
               "requests_error": len(results) - len(ok_rows),
               "max_tokens": args.max_tokens, "sampling": SAMPLING,
               "prompt_tokens_reported_total": sum((r.get("usage") or {}).get("prompt") or 0
                                                   for r in ok_rows),
               "cached_tokens_reported_total": sum((r.get("usage") or {}).get("cached") or 0
                                                   for r in ok_rows),
               "completion_tokens_reported_total": sum((r.get("usage") or {}).get("completion")
                                                       or 0 for r in ok_rows),
               "aggregate_decode_tok_s": round(sum(rates), 3) if rates else None,
               "mean_per_row_decode_tok_s": round(sum(rates) / len(rates), 3) if rates else None,
               "ttft_p50_s": round(statistics.median(ttfts), 3) if ttfts else None,
               "ttft_min_s": min(ttfts) if ttfts else None,
               "ttft_max_s": max(ttfts) if ttfts else None,
               "errors": {r["session"]: r["error"] for r in results if not r["ok"]}}
    emit(rnd_rec)
    emit(dict(sampler.summary(), round=round_name))
    print("== %s: ok %d/%d wall %.1fs aggregate %s tok/s ttft_p50 %s (%s)"
          % (round_name, rnd_rec["requests_ok"], rows, rnd_rec["wall_s"],
             rnd_rec["aggregate_decode_tok_s"], rnd_rec["ttft_p50_s"],
             json.dumps({r["session"]: (r["ttft_s"], r["decode_tok_s"],
                                        (r.get("usage") or {}).get("prompt"),
                                        (r.get("usage") or {}).get("cached"))
                         for r in sorted(results, key=lambda x: x["session"])})), flush=True)
    return rnd_rec


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


# ------------------------------------------------------------------ phases
def plan_single(args, meas):
    """One request: seed 99, the same size band as the four-session rounds."""
    rec = meas.fit(lambda chars: args.prompt_for(chars, 99), "s99", args.tokens,
                   args.max_tokens, args.context, floor=args.min_tokens)
    return [("single", [("4x192k-s99", "s99", meas.text("s99"), rec["tokens"])])], "single"


def plan_four_rounds(args, meas):
    """r1: four distinct seeds 11..14 (the strings every previous window on this box sent).
    r2: the same four sessions, same X-Loom-Session ids, --append-tokens appended to each history.
    r3: one fresh deep request (seed 21) while those four are resident."""
    r1, r2 = [], []
    for i in range(args.rows):
        key = "s%d" % (i + 1)
        rec = meas.fit(lambda chars, seed=11 + i: args.prompt_for(chars, seed), key,
                       args.tokens, args.max_tokens, args.context, floor=args.min_tokens)
        r1.append(("4x192k-%s" % key, key, meas.text(key), rec["tokens"]))
        extra = meas.fit(lambda chars, seed=401 + i: args.prompt_for(chars, seed),
                         "%s-extra" % key, args.append_tokens, args.max_tokens,
                         args.context - rec["tokens"])
        joined = meas.measure(meas.text(key) + "\n" + meas.text("%s-extra" % key),
                              "%s-r2" % key, len(meas.text(key)) + 1 + len(meas.text("%s-extra" % key)))
        if joined["tokens"] + args.max_tokens > args.context:
            raise SystemExit("%s r2 %d + %d > %d" % (key, joined["tokens"], args.max_tokens,
                                                     args.context))
        r2.append(("4x192k-%s" % key, "%s-r2" % key, meas.text("%s-r2" % key), joined["tokens"]))
    r3rec = meas.fit(lambda chars: args.prompt_for(chars, 21), "s5", args.tokens,
                     args.max_tokens, args.context, floor=args.min_tokens)
    r3 = [("4x192k-s5", "s5", meas.text("s5"), r3rec["tokens"])]
    return [("r1", r1), ("r2", r2), ("r3", r3)], "four"


def prompt_table_from_jsonl(path):
    """{round -> [prompt records]} for every `prompt` record in a run jsonl."""
    table = {}
    with open(path) as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("rec") == "prompt":
                table.setdefault(rec["round"], []).append(rec)
    for rows in table.values():
        rows.sort(key=lambda r: r["key"])
    return table


def prompt_table_from_records(records):
    """{round -> [records]} from `Measurer.records` - the same dicts the jsonl `prompt` rows carry."""
    table = {}
    for rec in records:
        table.setdefault(rec["round"], []).append(rec)
    for rows in table.values():
        rows.sort(key=lambda r: r["key"])
    return table


def write_prompt_table(path, args, table):
    """Write the prompt table: every prompt the window measured, keyed by round.

    `prompts.json` is always regenerated, never reused - a stale table from a previous window in
    the same outdir would otherwise be reported as this window's (`tmp/lark` AGENTS.md trap 36:
    "a gate that reads a fixed log path can read a previous session's log").
    """
    with open(path, "w") as fh:
        json.dump({"model": args.model, "url": args.url, "max_tokens": args.max_tokens,
                   "sampling": SAMPLING,
                   "rows_per_round": {rnd: len(rows) for rnd, rows in sorted(table.items())},
                   "rounds": {rnd: rows for rnd, rows in sorted(table.items())}}, fh, indent=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--phase", choices=["single", "four", "all"], default="all")
    ap.add_argument("--driver", default=DEFAULT_DRIVER,
                    help="harness driver to import prompt_for from (the text every previous "
                         "window on this box sent)")
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--tokens", type=int, default=191996,
                    help="target prompt size per row (measured through POST /tokenize)")
    ap.add_argument("--min-tokens", type=int, default=191500,
                    help="refuse a prompt smaller than this (the task's band is 191,500-192,000)")
    ap.add_argument("--append-tokens", type=int, default=2000,
                    help="tokens appended to each session's own history for round 2")
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--context", type=int, default=196608)
    ap.add_argument("--sample-interval", type=float, default=5.0)
    ap.add_argument("--round-gap", type=float, default=2.0)
    ap.add_argument("--restart-cmd", default=None,
                    help='e.g. "sudo -n systemctl restart loom-serve-apu"; run before each phase')
    ap.add_argument("--restart-wait", type=int, default=900)
    ap.add_argument("--jsonl", default=None,
                    help="defaults to <outdir>/requests.jsonl (the file gate4x192k.py reads)")
    ap.add_argument("--smoke", action="store_true",
                    help="size prompts down to --tokens/--max-tokens as given and tag the jsonl "
                         "smoke-requests.jsonl instead of requests.jsonl")
    ap.add_argument("--rebuild-prompts", action="store_true",
                    help="derive the prompt table from the existing jsonl and exit (no requests); "
                         "regenerates prompts.json for a window that has already been run")
    args = ap.parse_args()

    if args.smoke:
        args.min_tokens = 0 if args.tokens < args.min_tokens else args.min_tokens
    os.makedirs(args.outdir, exist_ok=True)
    args.jsonl = args.jsonl or os.path.join(args.outdir,
                                            "smoke-requests.jsonl" if args.smoke else "requests.jsonl")
    args.lock = threading.Lock()
    args.pending_peak = {}
    args.prompt_for = load_prompt_for(args.driver)
    table_path = os.path.join(args.outdir,
                              "smoke-prompts.json" if args.smoke else "prompts.json")

    if args.rebuild_prompts:
        write_prompt_table(table_path, args, prompt_table_from_jsonl(args.jsonl))
        print(table_path)
        return

    meas = Measurer(args.url, args.model)
    phases = ["single", "four"] if args.phase == "all" else [args.phase]
    plans = []
    for phase in phases:
        # Everything is sized through /tokenize BEFORE the first request is sent, so a sizing
        # failure aborts the window instead of aborting it mid-round.
        rounds, name = (plan_single(args, meas) if phase == "single"
                        else plan_four_rounds(args, meas))
        plans.append((name, rounds))

    # Everything measured in the planning phase is recorded before any request goes out.
    write_prompt_table(table_path, args,
                       prompt_table_from_records(meas.records))

    for name, rounds in plans:
        for idx, (round_name, prompt_set) in enumerate(rounds):
            if idx:
                time.sleep(args.round_gap)
            # the restart belongs to the first round of a phase: round 1 must be cold, and the
            # single-session reference is measured on a freshly restarted server too.
            cmd = args.restart_cmd if idx == 0 else None
            run_round(args, prompt_set, round_name, name, restart_cmd=cmd)
    # the table is rewritten from the jsonl once the window is done, so it carries the rounds in
    # the shape the requests actually had (and matches what gate4x192k.py read)
    write_prompt_table(table_path, args, prompt_table_from_jsonl(args.jsonl))


if __name__ == "__main__":
    main()
