#!/usr/bin/env python3
"""five.py — the five-workload reference-diff driver for strix-play.

Window: `tools/c2/apu-reference-diff-20261203/`. Runs on strix-play against
`http://127.0.0.1:8402` (whatever deck `serve_deck.sh` is currently pointing
`loom-serve-apu.service` at: the reference package, then our arm A package).

The five workloads, matching the reference card's methodology as closely as
the card allows (card README + `bench/suite.py` from
`datayoda/Inkling-2-Mini-Swift-loom`):

  warm192    3 measured reps: short context, 192 generated tokens, T=1.0.
             The card reports "warm medians; T=1.0 for the benchmark rows";
             warm = after an unmeasured weight-load + warmup request.
  decode29k  3 measured reps: ~2,900-token context (measured via /tokenize),
             192 generated tokens, T=1.0.
  prefill29k 3 measured reps: ~2,900-token prompt, max_tokens 8;
             prefill_tps = prompt_tokens / ttft (the card's deep-line formula).
  prefill115k 3 measured reps: ~11,500-token prompt, max_tokens 8; same formula.
  deep126k   1 streaming request: ~126,852-token prompt, thinking disabled
             (reasoning_effort "none"), max_tokens 128, T=0.0 — the card's
             deep row ("one streaming request with thinking disabled and a
             128-token cap"; suite.py deep_row: prefill_tps = prompt/ttft,
             decode_tps = (completion-1)/(wall-ttft)).

What the card does NOT allow us to match: the exact prompt text of the warm /
2.9k / 11.5k rows lives in the official package's `verify_and_bench.py`, which
is not published. We use this box's established harness text
(`prompt_for` from $HOME/apuprof/driver.py, the text every previous APU window
sent), measured through `POST /tokenize` — every reported prompt size is the
server's own count for the exact string sent.

Decode tok/s formula (all decode rows): (completion_tokens - 1) / gen_s,
gen_s = wall - ttft — the reference card's own deep-line formula, so the two
columns are computed identically.

Outputs (all into --outdir):
  <tag>-<workload>.json        per-workload records (every rep, every field)
  <tag>-status-after.json      FULL /v1/status body after the runs — the
                               server-reported draft acceptance lives here
                               (the card: "Draft acceptance is reported by the
                               server's own metrics")
  <tag>-summary.json           the side-by-side table numbers
Exit code 0 iff every workload produced its measured rows.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import statistics
import time
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8402"
DEFAULT_DRIVER = os.path.expanduser("~/apuprof/driver.py")
# BENCHMARK-METHOD.md SAMPLING — the project's benchmark sampling block
# (never temperature 0, except where the reference card's own deep row uses 0).
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0}
# chars/token prior for the harness text on this box (calibrated below anyway).
CPTS_PRIOR = 2.7549


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def http_get(url, path, timeout=30):
    req = urllib.request.Request(url + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def wait_ready(url, timeout_s=600):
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
    """The server's own token count for this exact string."""
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


def chat(url, model, prompt, max_tokens, sampling, session, extra=None, timeout=3600):
    """One streaming chat completion -> the fields the workloads report."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True}}
    body.update(sampling)
    if extra:
        body.update(extra)
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, usage, finish = None, None, None
    content_chars = reasoning_chars = 0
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
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt_tokens": u.get("prompt_tokens"),
                         "completion_tokens": u.get("completion_tokens"),
                         "total_tokens": u.get("total_tokens"),
                         "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
            choices = d.get("choices") or [{}]
            ch = choices[0] if choices else {}
            delta = ch.get("delta") or {}
            c, r = delta.get("content"), delta.get("reasoning_content")
            if c or r:
                if first is None:
                    first = time.time()
            if c:
                content_chars += len(c)
                if len(content_head) < 80:
                    content_head = (content_head + c)[:80]
            if r:
                reasoning_chars += len(r)
            finish = ch.get("finish_reason") or finish
        t1 = time.time()
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:500]
        except Exception:                                    # noqa: BLE001
            err_body = ""
        return {"http_status": exc.code, "ok": False, "ttft_s": None, "gen_s": None,
                "wall_s": round(t1 - t0, 3), "usage": None, "finish_reason": None,
                "error": "HTTPError %s %s" % (exc.code, err_body),
                "content_chars": 0, "reasoning_chars": 0}
    except Exception as exc:                                 # noqa: BLE001
        t1 = time.time()
        return {"http_status": None, "ok": False,
                "ttft_s": round(first - t0, 3) if first else None, "gen_s": None,
                "wall_s": round(t1 - t0, 3), "usage": usage, "finish_reason": None,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:300]),
                "content_chars": content_chars, "reasoning_chars": reasoning_chars}
    gen = t1 - (first or t1)
    rec = {"http_status": http_status, "ok": True,
           "ttft_s": round((first or t1) - t0, 3), "gen_s": round(gen, 3),
           "wall_s": round(t1 - t0, 3), "usage": usage, "finish_reason": finish,
           "content_chars": content_chars, "reasoning_chars": reasoning_chars,
           "content_head": content_head, "error": None}
    if usage and isinstance(usage.get("completion_tokens"), int) and gen > 0:
        rec["decode_tps"] = round((usage["completion_tokens"] - 1) / gen, 2)
    if usage and isinstance(usage.get("prompt_tokens"), int) and rec["ttft_s"]:
        rec["prefill_tps"] = round(usage["prompt_tokens"] / rec["ttft_s"], 1)
    return rec


def median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.median(xs), 2) if xs else None


class Measurer:
    """Builds prompt strings and remembers the server's measured size (see
    bench4x192k.py Measurer — same fit loop, same no-estimate rule)."""

    def __init__(self, url, model):
        self.url, self.model = url, model
        self.records = []
        self.texts = {}

    def measure(self, text, key, chars):
        rec = {"key": key, "chars": chars,
               "tokens": tokenize(self.url, self.model, text),
               "sha256": hashlib.sha256(text.encode()).hexdigest()}
        self.records.append(rec)
        self.texts[key] = text
        return rec

    def fit(self, builder, key, target, max_tokens, context, floor=None, cpts=None):
        cap = context - max_tokens
        lo = floor if floor is not None else 0
        if cpts is None:
            probe = builder(10000)
            cpts = 10000.0 / max(1, tokenize(self.url, self.model, probe))
        hi_bound = max(2000, int(cap * cpts))
        chars = max(1, min(int(round(target * cpts)), hi_bound))
        tol = max(4, int(target * 0.0005))
        probes, best, last = [], None, None
        for _ in range(9):
            text = builder(chars)
            rec = self.measure(text, key, chars)
            probes.append({"chars": rec["chars"], "tokens": rec["tokens"]})
            if rec["tokens"] <= min(target, cap):
                if best is None or rec["tokens"] > best["tokens"]:
                    best = rec
                if target - rec["tokens"] <= tol:
                    break
                chars = min(hi_bound, chars + max(1, int((target - rec["tokens"]) * cpts)))
            else:
                cpts = chars / float(rec["tokens"])
                chars = max(1, chars - max(1, int((rec["tokens"] - min(target, cap)) * cpts)))
            if chars == last:
                break
            last = chars
        if best is None or best["tokens"] < lo:
            raise SystemExit("cannot fit %d tokens (floor %d, cap %d) for %s: probes %s"
                             % (target, lo, cap, key, json.dumps(probes)))
        out = dict(best)
        out["target_tokens"] = target
        out["probes"] = probes
        return out

    def text(self, key):
        return self.texts[key]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--driver", default=DEFAULT_DRIVER)
    ap.add_argument("--context", type=int, required=True,
                    help="the deck's context_capacity for the currently served deck")
    ap.add_argument("--deep-tokens", type=int, default=126852)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    spec = importlib.util.spec_from_file_location("harness_driver", args.driver)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    prompt_for = mod.prompt_for

    ready_s = wait_ready(args.url)
    log("ready in %ss (model %s, deck context %d)" % (ready_s, args.model, args.context))

    def out(path, doc):
        with open(os.path.join(args.outdir, path), "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)

    # ---- unmeasured warmup: first request after (re)start loads weights lazily ----
    warm = []
    for i in range(2):
        body = {"model": args.model,
                "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                "max_tokens": 16, "stream": False}
        body.update(SAMPLING)
        body["seed"] = 5 + i
        req = urllib.request.Request(args.url + "/v1/chat/completions",
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=1800) as resp:
                d = json.loads(resp.read().decode())
            warm.append({"i": i, "ok": True, "wall_s": round(time.time() - t0, 2),
                         "usage": d.get("usage")})
        except Exception as exc:                                 # noqa: BLE001
            warm.append({"i": i, "ok": False, "wall_s": round(time.time() - t0, 2),
                         "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])})
    log("warmup: %s" % json.dumps(warm))

    # ---- probe how this server takes "thinking disabled" --------------------------
    probe = chat(args.url, args.model, "What is 17 x 23? Reply with only the number.",
                 64, dict(SAMPLING, seed=7), "five-thinkprobe",
                 extra={"reasoning_effort": "none"})
    think = {"accepted": probe["ok"], "reasoning_chars": probe.get("reasoning_chars"),
             "content_head": probe.get("content_head"), "usage": probe.get("usage")}
    log("thinking probe (reasoning_effort=none): %s" % json.dumps(think))

    meas = Measurer(args.url, args.model)
    summary = {"tag": args.tag, "model": args.model, "url": args.url,
               "deck_context": args.context, "sampling": SAMPLING,
               "decode_formula": "(completion_tokens - 1) / (wall_s - ttft_s)",
               "prompt_text": "prompt_for(chars, seed) from $HOME/apuprof/driver.py "
                              "(every prompt measured through POST /tokenize)",
               "warmup": warm, "thinking_probe": think, "workloads": {}}
    all_ok = True

    def run_workload(name, target_tokens, gen_tokens, reps, seeds, extra=None,
                     floor=None, cpts=None, max_tokens_override=None, sampling=None):
        nonlocal all_ok
        log("== %s: target %d prompt tokens, %d generated, %d rep(s)"
            % (name, target_tokens, gen_tokens, reps))
        mtok = max_tokens_override if max_tokens_override is not None else gen_tokens
        rec = meas.fit(lambda chars: prompt_for(chars, seeds[0]), name + "-prompt",
                       target_tokens, mtok, args.context, floor=floor, cpts=cpts)
        text = meas.text(name + "-prompt")
        log("   measured %d tokens for %s (%d chars)" % (rec["tokens"], name, rec["chars"]))
        runs = []
        for i in range(reps):
            s = dict(sampling if sampling is not None else SAMPLING, seed=seeds[i])
            r = chat(args.url, args.model, text, mtok, s, "five-%s-%d" % (name, i),
                     extra=extra)
            r.update({"rep": i, "seed": seeds[i],
                      "measured_prompt_tokens": rec["tokens"]})
            runs.append(r)
            log("   rep %d: ok=%s ttft=%s gen=%s decode_tps=%s prefill_tps=%s usage=%s%s"
                % (i, r["ok"], r["ttft_s"], r["gen_s"], r.get("decode_tps"),
                   r.get("prefill_tps"), r.get("usage"),
                   " ERROR=%s" % r["error"] if r["error"] else ""))
        doc = {"name": name, "target_prompt_tokens": target_tokens,
               "generated_tokens": gen_tokens, "max_tokens": mtok, "reps": reps,
               "prompt": {"tokens": rec["tokens"], "chars": rec["chars"],
                          "sha256": rec["sha256"], "probes": rec["probes"]},
               "runs": runs}
        if extra:
            doc["extra"] = extra
        if sampling is not None:
            doc["sampling"] = {k: sampling.get(k) for k in ("temperature", "top_p", "top_k", "min_p")}
        doc["summary"] = {"decode_tps_median": median([r.get("decode_tps") for r in runs]),
                          "prefill_tps_median": median([r.get("prefill_tps") for r in runs]),
                          "ttft_median_s": median([r["ttft_s"] for r in runs]),
                          "ok_reps": sum(1 for r in runs if r["ok"])}
        out("%s-%s.json" % (args.tag, name), doc)
        summary["workloads"][name] = doc["summary"]
        all_ok &= doc["summary"]["ok_reps"] == reps
        time.sleep(2.0)
        return doc

    # 1. warm decode over 192 generated tokens (short context)
    run_workload("warm192", 512, 192, 3, [101, 102, 103])
    # 2. decode at ~2.9k context
    run_workload("decode29k", 2900, 192, 3, [111, 112, 113])
    # 3. prefill at ~2.9k
    run_workload("prefill29k", 2900, 8, 3, [121, 122, 123])
    # 4. prefill at ~11.5k
    run_workload("prefill115k", 11500, 8, 3, [131, 132, 133])
    # 5. the deep row: ~126,852 tokens, thinking disabled, 128-token cap, T=0.0
    #    (the reference card's own deep-line parameters, from bench/suite.py)
    run_workload("deep126k", args.deep_tokens, 128, 1, [141],
                 extra={"reasoning_effort": "none"},
                 cpts=2.7549, floor=args.deep_tokens - 200,
                 sampling={"temperature": 0.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0})

    # ---- the server's own metrics, after the runs (draft acceptance) --------------
    raw = http_get(args.url, "/v1/status", timeout=30)
    with open(os.path.join(args.outdir, "%s-status-after.json" % args.tag), "w") as fh:
        fh.write(raw)
    doc = json.loads(raw)

    def find_keys(obj, needles, path=""):
        hits = {}
        if isinstance(obj, dict):
            for k, v in obj.items():
                p = path + "." + k
                if any(n in k.lower() for n in needles):
                    hits[p] = v if not isinstance(v, (dict, list)) else "<%s>" % type(v).__name__
                hits.update(find_keys(v, needles, p))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                hits.update(find_keys(v, needles, "%s[%d]" % (path, i)))
        return hits

    draft_fields = find_keys(doc, ("draft", "speculat", "accept", "mtp"))
    summary["draft_fields_in_status"] = draft_fields
    summary["all_ok"] = all_ok
    out("%s-summary.json" % args.tag, summary)
    log("DONE tag=%s all_ok=%s draft_fields=%s" % (args.tag, all_ok, json.dumps(draft_fields)))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
