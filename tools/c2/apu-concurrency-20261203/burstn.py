#!/usr/bin/env python3
"""burstn.py — N concurrent, server-measured chat requests against one loom-serve endpoint.

This is the "four concurrent long-context agent sessions" harness for the APU. Every earlier
harness (~/apuprof/driver.py, apu192k-20261203/driver.py.patched) issues requests ONE AT A
TIME, so it measures single-session decode but can never answer the programme's decisive
question: four rows in flight on one APU.

It reuses the harness's own prompt generator (`prompt_for` from ~/apuprof/driver.py — imported,
not copied, so the text is byte-identical to the text every previous window sent) and keeps the
window's measurement rule: a prompt's size comes from the server's own POST /tokenize, never
from a chars/token estimate. max_tokens is small (default 64) so a row measures prefill + a
short decode instead of generation length.

Modes
-----
  --mode fresh  N distinct prompts of --tokens tokens each, all fired at one instant
                (--rows 4 --tokens 48000, --rows 4 --tokens 192000)
  --mode head   a shared head (--head-tokens = system prompt + tool schema + repo context) plus
                a per-session tail, round 1 at --tokens total per session, then round 2 with
                --append-tokens appended to each session's own history. Reports
                usage.cached_tokens per session, which is the only way to see whether the shared
                head was actually served from the prefix cache.

Artifacts (all written to --outdir):
  prompts-<tag>.json        every prompt built, with its server-measured token count + sha256
  requests-<tag>.jsonl      one record per request (ttft, decode rate, usage, errors)
  samples-<tag>-<round>.csv the 5 s sampler: /proc/meminfo + pool retained + registrations
  summary-<tag>-<round>.json  one round: wall, aggregate, per-session table, pool/mem extremes
  all-<tag>.json            all rounds' summaries

Usage
-----
  burstn.py --url http://127.0.0.1:8402 --model inkling-apu-agent-v2 --tag b48 \
            --outdir /home/austinsr/apu-conc-20261203 --mode fresh --rows 4 --tokens 48000
  burstn.py --url ... --tag head --outdir ... --mode head --rows 4 --head-tokens 44000 \
            --tokens 188000 --append-tokens 3000 --max-tokens 64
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
import urllib.request

DEFAULT_DRIVER = "/home/austinsr/apuprof/driver.py"
# chars/token measured on this box with this model: 529,000 -> 192,021 (2.7549). The
# apu192k-20261203 bisection (528,964 -> 191,996 = 2.7551) agrees; used only as the first
# probe of the sizing search — every number reported is a real /tokenize result.
CPTS_PRIOR = 2.7549

PROMPT_FOR = None  # set in main() from --driver


# ------------------------------------------------------------------ harness plumbing
def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def http(url, path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def tokenize(url, model, text):
    """The server's own token count for this exact string."""
    return len(json.loads(http(url, "/tokenize", {"model": model, "content": text})[1])["tokens"])


class Measurer:
    """Builds prompt strings and remembers the server's measured size for each one.

    A prompt is never sent at a size nobody measured: `fit` searches the builder's `chars`
    axis until the measured token count is the largest value <= the target, keeps the exact
    text it measured (sha256 recorded), and `text()` hands that same string back to be sent.
    """

    def __init__(self, url, model):
        self.url, self.model = url, model
        self.records = []
        self.texts = {}

    def measure(self, text, key, chars):
        rec = {"key": key, "chars": chars, "tokens": tokenize(self.url, self.model, text),
               "sha256": hashlib.sha256(text.encode()).hexdigest()}
        self.records.append(rec)
        self.texts[key] = text
        return rec

    def text(self, key):
        return self.texts[key]

    def fit(self, builder, key, target, max_tokens, context, max_chars=None):
        """builder(chars) -> text. Size the string so the MEASURED token count is as close as
        possible to `target` without exceeding min(target, context - max_tokens). Probes are
        corrected proportionally on the measured chars/token ratio (2-3 probes converge), and
        every probe is recorded so the report can show the search, not just the answer."""
        cap = context - max_tokens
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
        if best is None:
            raise SystemExit("cannot fit %d tokens under cap %d for %s (probes %s)"
                             % (target, cap, key, json.dumps(probes)))
        out = dict(best)
        out["target_tokens"] = target
        out["probes"] = probes
        return out


# ------------------------------------------------------------------ one request
def chat(url, model, prompt, max_tokens, sess, temperature=1.0):
    """One streaming chat completion -> ttft / decode rate / usage (driver.py's protocol,
    including stream_options.include_usage, which the shipped driver.py omitted).

    temperature used to be hardcoded 0.0 (the greedy regime BENCHMARK-METHOD.md forbids and that
    AGENTS.md trap 18 records for c4_ladder.py); it is now an argument, default 1.0, and every
    summary records the value that was used."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
    try:
        for raw in urllib.request.urlopen(req, timeout=3600):
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                d = json.loads(pl)
            except Exception:  # noqa: BLE001 - a partial line is not a result
                continue
            ch = (d.get("choices") or [{}])[0]
            dl = ch.get("delta") or {}
            if dl.get("reasoning_content") or dl.get("content"):
                if first is None:
                    first = time.time()
                n += 1
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        gen = t1 - (first or t1)
        return {"ok": True, "session": sess, "started": round(t0, 3),
                "ttft": round((first or t1) - t0, 3), "gen_s": round(gen, 3), "chunks": n,
                "tok_s": round(n / max(gen, 1e-9), 3), "finish": finish, "usage": usage,
                "wall": round(t1 - t0, 3)}
    except Exception as exc:  # noqa: BLE001 - a refused request is a result, not a crash
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # noqa: BLE001
                body_txt = ""
        return {"ok": False, "session": sess, "started": round(t0, 3), "ttft": None,
                "gen_s": None, "chunks": n, "tok_s": None, "finish": finish, "usage": None,
                "wall": round(t1 - t0, 3),
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:400],
                                       " body=" + body_txt if body_txt else "")}


# ------------------------------------------------------------------ pool / memory sampler
def meminfo():
    out = {}
    with open("/proc/meminfo") as fh:
        for line in fh:
            k, v = line.split(":", 1)
            out[k] = int(v.strip().split()[0])
    return out


def pool(url):
    try:
        doc = json.loads(http(url, "/v1/status", timeout=15)[1])
        pools = (((doc.get("server") or {}).get("resources") or {}).get("pools")) or []
        r = pools[0].get("memory", {}).get("retained", {}) if pools else {}
        return {"limit": r.get("limit_bytes"), "reserved": r.get("reserved_bytes"),
                "committed": r.get("committed_bytes"), "cached": r.get("cached_bytes"),
                "peak": r.get("peak_bytes"),
                "registrations": sorted(str((m.get("loom") or {}).get("registration"))
                                        for m in doc.get("data", []))}
    except Exception as exc:  # noqa: BLE001 - an unreadable status is recorded, not fatal
        return {"error": repr(exc)[:200]}


class Sampler(threading.Thread):
    """Sample /proc/meminfo + pool state every --sample-interval s while the workload runs."""

    def __init__(self, url, path, interval):
        super().__init__(daemon=True)
        self.url, self.path, self.interval = url, path, interval
        self.stop = threading.Event()
        self.min_mem_avail_kb = None
        self.max_committed = self.max_cached = self.max_peak = None
        self.n = 0

    def run(self):
        with open(self.path, "w") as fh:
            fh.write("ts,mem_available_kb,mem_free_kb,swap_free_kb,pool_committed,"
                     "pool_cached,pool_peak,registrations\n")
            while not self.stop.is_set():
                m = meminfo()
                p = pool(self.url)
                self.n += 1
                self.min_mem_avail_kb = m["MemAvailable"] if self.min_mem_avail_kb is None \
                    else min(self.min_mem_avail_kb, m["MemAvailable"])
                for key, attr in (("committed", "max_committed"), ("cached", "max_cached"),
                                  ("peak", "max_peak")):
                    if p.get(key) is not None:
                        cur = getattr(self, attr)
                        setattr(self, attr, p[key] if cur is None else max(cur, p[key]))
                fh.write("%d,%d,%d,%d,%s,%s,%s,%s\n" % (
                    int(time.time()), m["MemAvailable"], m["MemFree"], m.get("SwapFree", -1),
                    p.get("committed"), p.get("cached"), p.get("peak"),
                    "|".join(p.get("registrations", [])).replace(",", ";")))
                fh.flush()
                self.stop.wait(self.interval)


# ------------------------------------------------------------------ one round
def run_round(url, model, prompts, max_tokens, round_name, interval, outdir, tag, context,
              temperature=1.0):
    """prompts: [(session, prompt_key, text, measured_tokens)] fired simultaneously."""
    before_status, before_mem = pool(url), meminfo()
    sampler = Sampler(url, os.path.join(outdir, "samples-%s-%s.csv" % (tag, round_name)),
                      interval)
    sampler.start()
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=len(prompts)) as ex:
        futs = {ex.submit(chat, url, model, text, max_tokens, sess, temperature): (sess, key, mtok)
                for sess, key, text, mtok in prompts}
        results = []
        for fut in cf.as_completed(futs):
            sess, key, mtok = futs[fut]
            rec = fut.result()
            rec.update(prompt_key=key, measured_prompt_tokens=mtok, round=round_name)
            results.append(rec)
    wall = time.time() - t0
    sampler.stop.set()
    sampler.join(timeout=interval + 15)
    after = pool(url)
    results.sort(key=lambda r: r["session"])
    ok = [r for r in results if r["ok"] and r.get("usage")]
    sm = {
        "tag": tag, "round": round_name, "model": model, "max_tokens": max_tokens,
        "temperature": temperature,
        "context_capacity": context, "concurrency": len(prompts), "wall_s": round(wall, 2),
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
        "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 + wall)),
        "requests_ok": len(ok), "requests_error": len(results) - len(ok),
        "prompt_tokens_total": sum((r["usage"] or {}).get("prompt") or 0 for r in ok),
        "cached_tokens_total": sum((r["usage"] or {}).get("cached") or 0 for r in ok),
        "completion_tokens_total": sum((r["usage"] or {}).get("completion") or 0 for r in ok),
        "aggregate_tok_s_wall": round(sum((r["usage"] or {}).get("completion") or 0
                                          for r in ok) / max(wall, 1e-9), 3),
        "ttft_s": {r["session"]: r["ttft"] for r in results},
        "decode_tok_s": {r["session"]: r["tok_s"] for r in results},
        "prompt_tokens_reported": {r["session"]: (r["usage"] or {}).get("prompt")
                                   for r in results},
        "cached_tokens_reported": {r["session"]: (r["usage"] or {}).get("cached")
                                   for r in results},
        "errors": {r["session"]: r.get("error") for r in results if not r["ok"]},
        "pool_before": before_status, "pool_after": after,
        "meminfo_before_kb": {"MemTotal": before_mem["MemTotal"],
                              "MemAvailable": before_mem["MemAvailable"]},
        "meminfo_min_kb_during_run": sampler.min_mem_avail_kb,
        "meminfo_after_kb": meminfo()["MemAvailable"],
        "pool_max_committed_during_run": sampler.max_committed,
        "pool_max_cached_during_run": sampler.max_cached,
        "samples_taken": sampler.n,
        "requests": results,
    }
    with open(os.path.join(outdir, "summary-%s-%s.json" % (tag, round_name)), "w") as fh:
        json.dump(sm, fh, indent=1)
    return sm


def print_round(sm):
    print("== %s %s: ok %d/%d wall %.1fs aggregate %.3f tok/s "
          "(prompt %s, cached %s, completion %s)"
          % (sm["tag"], sm["round"], sm["requests_ok"],
             sm["requests_ok"] + sm["requests_error"], sm["wall_s"], sm["aggregate_tok_s_wall"],
             sm["prompt_tokens_total"], sm["cached_tokens_total"], sm["completion_tokens_total"]))
    for sess in sorted(sm["ttft_s"]):
        print("   %-10s ttft=%-8s tok/s=%-8s prompt=%-8s cached=%-8s err=%s"
              % (sess, sm["ttft_s"][sess], sm["decode_tok_s"][sess],
                 sm["prompt_tokens_reported"][sess], sm["cached_tokens_reported"][sess],
                 sm["errors"].get(sess)))
    print("   pool before %s" % json.dumps(sm["pool_before"]))
    print("   pool after  %s" % json.dumps(sm["pool_after"]))
    print("   MemAvailable kB before %s min %s after %s (samples %d)"
          % (sm["meminfo_before_kb"]["MemAvailable"], sm["meminfo_min_kb_during_run"],
             sm["meminfo_after_kb"], sm["samples_taken"]))


def plain(seed):
    """prompt builder over the harness's own log-shaped text, seeded."""
    return lambda chars: PROMPT_FOR(chars, seed)


# ------------------------------------------------------------------ main
def main():
    global PROMPT_FOR
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://127.0.0.1:8402")
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--driver", default=DEFAULT_DRIVER,
                    help="harness driver to import prompt_for from")
    ap.add_argument("--mode", choices=["fresh", "head"], default="fresh")
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--tokens", type=int, default=48000,
                    help="prompt tokens per row (round-1 total in head mode)")
    ap.add_argument("--head-tokens", type=int, default=44000,
                    help="shared head size in tokens (head mode)")
    ap.add_argument("--append-tokens", type=int, default=3000,
                    help="tokens appended to each session's history for round 2 (head mode)")
    ap.add_argument("--max-tokens", type=int, default=64)
    ap.add_argument("--temperature", type=float, default=1.0,
                    help="sampling temperature sent with every request (was hardcoded 0.0, the "
                         "greedy regime BENCHMARK-METHOD.md forbids - AGENTS.md trap 18)")
    ap.add_argument("--context", type=int, default=196608)
    ap.add_argument("--sample-interval", type=float, default=5.0)
    ap.add_argument("--round-gap", type=float, default=2.0,
                    help="seconds between round 1 and round 2 (head mode)")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    PROMPT_FOR = load_prompt_for(args.driver)
    m = Measurer(args.url, args.model)
    specs = []  # provenance for every prompt the run sends

    if args.mode == "fresh":
        prompts = []
        for i in range(args.rows):
            rec = m.fit(plain(11 + i), "s%d" % (i + 1), args.tokens, args.max_tokens,
                        args.context)
            prompts.append(("%s-s%d" % (args.tag, i + 1), rec["key"], m.text(rec["key"]),
                            rec["tokens"]))
            specs.append({"session": "%s-s%d" % (args.tag, i + 1), "prompt": rec})
        rounds = [("r1", prompts)]
    else:
        # one head string, measured once, reused verbatim by every session
        head = m.fit(plain(7), "head", args.head_tokens, args.max_tokens, args.context)
        head_text = m.text("head")
        rounds = [("r1", []), ("r2", [])]
        for i in range(args.rows):
            sess = "%s-s%d" % (args.tag, i + 1)
            # the tail is sized so head + tail lands on --tokens; the concatenation is then
            # measured as one string, which is the number reported for that round-1 prompt.
            tail = m.fit(plain(101 + i), "s%d-tail" % (i + 1), args.tokens - head["tokens"],
                         args.max_tokens, args.context - head["tokens"])
            r1_text = head_text + "\n" + m.text("s%d-tail" % (i + 1))
            r1 = m.measure(r1_text, "s%d-r1" % (i + 1), len(r1_text))
            if r1["tokens"] + args.max_tokens > args.context:
                raise SystemExit("%s round1 %d + %d > %d" % (sess, r1["tokens"],
                                                             args.max_tokens, args.context))
            extra = m.fit(plain(401 + i), "s%d-extra" % (i + 1), args.append_tokens,
                          args.max_tokens, args.context - r1["tokens"])
            r2_text = m.text("s%d-r1" % (i + 1)) + "\n" + m.text("s%d-extra" % (i + 1))
            r2 = m.measure(r2_text, "s%d-r2" % (i + 1), len(r2_text))
            if r2["tokens"] + args.max_tokens > args.context:
                raise SystemExit("%s round2 %d + %d > %d" % (sess, r2["tokens"],
                                                             args.max_tokens, args.context))
            rounds[0][1].append((sess, r1["key"], m.text(r1["key"]), r1["tokens"]))
            rounds[1][1].append((sess, r2["key"], m.text(r2["key"]), r2["tokens"]))
            specs.append({"session": sess, "head": head, "tail": tail, "round1": r1,
                          "extra": extra, "round2": r2})

    with open(os.path.join(args.outdir, "prompts-%s.json" % args.tag), "w") as fh:
        json.dump({"tag": args.tag, "mode": args.mode, "model": args.model,
                   "max_tokens": args.max_tokens, "context_capacity": args.context,
                   "driver": args.driver, "head_tokens": args.head_tokens,
                   "append_tokens": args.append_tokens, "sessions": specs,
                   "all_measurements": m.records}, fh, indent=1)

    summaries = []
    with open(os.path.join(args.outdir, "requests-%s.jsonl" % args.tag), "w") as fh:
        for ri, (round_name, prompts) in enumerate(rounds):
            if ri:
                time.sleep(args.round_gap)
            sm = run_round(args.url, args.model, prompts, args.max_tokens, round_name,
                           args.sample_interval, args.outdir, args.tag, args.context,
                           args.temperature)
            summaries.append(sm)
            for r in sm["requests"]:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
    for sm in summaries:
        print_round(sm)
    json.dump(summaries, open(os.path.join(args.outdir, "all-%s.json" % args.tag), "w"),
              indent=1)


if __name__ == "__main__":
    main()
