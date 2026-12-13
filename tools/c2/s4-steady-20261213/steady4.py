#!/usr/bin/env python3
"""steady4.py — the steady-state four-stream decode harness at 32K (BENCH, 2026-12-13).

Fills the row `docs/OFFICIAL-BENCH-COMPARISON-20261206.md` withdrew — "No valid 4-stream
comparison exists yet, in either direction" — because the historical 32.4 and the 242
measurement attempt both computed per-stream rates over windows in which the four streams
were not all decoding together. This harness records, per stream, the exact first-token and
last-token timestamps of that stream's decode phase, so the counted window is the INTERSECTION
of the four decode spans and the definition is checkable from the records, not asserted.

Design (everything here is pre-registered in PLAN.md before the first measured round):
  * four requests fired at one instant; identical size (32,000-token prompts, distinct salt per
    stream so no stream rides another's prefix cache — `cached_tokens` must read 0), identical
    `max_tokens 1024`, `temperature 1.0`, `top_p 1.0`;
  * one streaming connection per stream; EVERY SSE delta line is written to disk with a client
    timestamp and its text length, so token COUNTS come from the server's own
    `usage.completion_tokens` and token TIMES come from the stream itself;
  * the counted window W = [max_i first_i, min_i last_i]; a stream that is prefilling is not in
    W, and each stream's prefill wall time is reported separately and never added back in.

Usage
  steady4.py --model inkling-apu-pool64 --outdir DIR --stage probe
  steady4.py --model inkling-apu-pool64 --outdir DIR --stage measure --tag r1 [--rounds 3]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import sys
import time
import urllib.request

# The house corpus every previous APU concurrency window used (burstn.py imports the same
# prompt_for from ~/apuprof/driver.py). Importing it keeps the prompt text comparable with the
# measurements the withdrawn 32.4 came from instead of inventing a fifth corpus.
DEFAULT_DRIVER = "/home/austinsr/apuprof/driver.py"
DEFAULT_URL = "http://127.0.0.1:8402"
# chars/token measured on this box with this model (529,000 chars -> 192,021 tokens; the
# apu192k-20261203 bisection agrees at 2.7551). Seeds the sizing search only — every reported
# prompt size is a real POST /tokenize result.
CPTS_PRIOR = 2.7549
REF_LO, REF_MID, REF_HI = 105.7, 106.1, 108.5   # OFFICIAL-BENCH-COMPARISON-20261206.md, undrafted


# --------------------------------------------------------------------------- http helpers
def http(url, path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url + path, data=data,
        headers={"Content-Type": "application/json",
                 **({"Accept": "application/json"} if data is None else {})},
        method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def tokenize(url, model, text):
    return len(json.loads(http(url, "/tokenize", {"model": model, "content": text})[1])["tokens"])


def pool_state(url):
    try:
        doc = json.loads(http(url, "/v1/status", timeout=15)[1])
        pools = (((doc.get("server") or {}).get("resources") or {}).get("pools")) or []
        mem = pools[0].get("memory", {}).get("retained", {}) if pools else {}
        return {"limit_bytes": mem.get("limit_bytes"), "reserved_bytes": mem.get("reserved_bytes"),
                "committed_bytes": mem.get("committed_bytes"),
                "cached_bytes": mem.get("cached_bytes"), "peak_bytes": mem.get("peak_bytes"),
                "registrations": sorted(str((m.get("loom") or {}).get("registration"))
                                        for m in doc.get("data", []))}
    except Exception as exc:                                     # noqa: BLE001
        return {"error": repr(exc)[:200]}


# --------------------------------------------------------------------------- prompt fitting
_PROMPT_FOR = None


def build_prompt(driver_path, chars, seed):
    global _PROMPT_FOR
    if _PROMPT_FOR is None:
        spec = importlib.util.spec_from_file_location("apuprof_driver", driver_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PROMPT_FOR = mod.prompt_for
    return _PROMPT_FOR(chars, seed)


def fit_prompt(url, model, driver_path, seed, target_tokens, max_tokens, context,
               max_probes=6):
    """Largest prompt whose SERVER-MEASURED token count is <= target_tokens.

    Probed through the service's own /tokenize, corrected proportionally on the measured
    chars/token ratio; every probe is recorded so the report shows the search and not just the
    answer (the rule burstn.py established and AGENTS.md trap 34 enforces: a check consistent
    with a bad launch argument is still a bad check).
    """
    cap = min(target_tokens, context - max_tokens)
    chars = max(1, int(round(target_tokens * CPTS_PRIOR)))
    best, probes, seen = None, [], set()
    for _ in range(max_probes):
        if chars in seen:
            break
        seen.add(chars)
        text = build_prompt(driver_path, chars, seed)
        n = tokenize(url, model, text)
        probes.append({"chars": len(text), "tokens": n})
        if n <= cap:
            if best is None or n > best["tokens"]:
                best = {"chars": len(text), "tokens": n,
                        "sha256": hashlib.sha256(text.encode()).hexdigest()}
            if target_tokens - n <= max(4, int(target_tokens * 0.0002)):
                break
            chars = chars + max(1, int((target_tokens - n) * CPTS_PRIOR))
        else:
            cpts = chars / float(n)
            chars = max(1, chars - max(1, int((n - cap) * cpts)))
    if best is None:
        raise SystemExit("cannot fit %d tokens (probes %s)" % (target_tokens, json.dumps(probes)))
    best["target_tokens"] = target_tokens
    best["probes"] = probes
    return best


# --------------------------------------------------------------------------- one stream
def stream_request(url, model, prompt, max_tokens, temperature, top_p, session, events_path,
                   capture_text=False):
    """One streaming chat completion -> per-token timestamps + the server's own usage.

    Every SSE `data:` line is written to events_path with a client timestamp (and, when
    capture_text is set, the raw delta text), so the token TIMES come from the stream and the
    token COUNT comes from `usage.completion_tokens`. The one-token-per-event assumption is
    verified per request (n_text_events == usage.completion_tokens) instead of assumed; when a
    response batches several tokens into one event the analysis says so and falls back to the
    rate-sum definition (see PLAN.md §5).
    """
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "top_p": top_p,
            "stream": True, "stream_options": {"include_usage": True}}
    req = urllib.request.Request(
        url + "/v1/chat/completions", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream",
                 "X-Loom-Session": session})
    t_send = time.time()
    events, usage, finish, ok, err = [], None, None, True, None
    try:
        with urllib.request.urlopen(req, timeout=3600) as resp:
            for raw in resp:
                s = raw.decode("utf-8", "replace").strip()
                if not s.startswith("data:"):
                    continue
                payload = s[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    d = json.loads(payload)
                except ValueError:                               # noqa: BLE001
                    continue
                t = time.time()
                if d.get("usage"):
                    u = d["usage"]
                    usage = {"prompt": u.get("prompt_tokens"),
                             "completion": u.get("completion_tokens"),
                             "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
                for ch in d.get("choices") or []:
                    dl = ch.get("delta") or {}
                    txt = dl.get("content") or dl.get("reasoning_content") or ""
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
                    if txt:
                        e = {"t": round(t, 4),
                             "kind": ("content" if dl.get("content") else "reasoning"),
                             "chars": len(txt)}
                        if capture_text:
                            e["text"] = txt[:120]
                        events.append(e)
    except Exception as exc:                                     # noqa: BLE001 - a refusal is a result
        ok, err = False, "%s: %s" % (type(exc).__name__, str(exc)[:400])
    t_end = time.time()
    with open(events_path, "w") as fh:
        for e in events:
            fh.write(json.dumps(e) + "\n")
    return {"session": session, "ok": ok, "error": err, "events_path": events_path,
            "t_send": round(t_send, 4), "t_end": round(t_end, 4),
            "first_token": events[0]["t"] if events else None,
            "last_token": events[-1]["t"] if events else None,
            "n_text_events": len(events),
            "n_content_events": sum(1 for e in events if e["kind"] == "content"),
            "max_event_gap_s": round(max([b["t"] - a["t"] for a, b in
                                          zip(events, events[1:])] or [0.0]), 4),
            "finish": finish, "usage": usage, "wall": round(t_end - t_send, 3)}


# --------------------------------------------------------------------------- analysis
def tokens_inside(rec, S, E):
    """Tokens this stream generated inside W=(S, E], plus whether the per-token timestamps are
    exact (one SSE event == one server-counted token)."""
    n = (rec["usage"] or {}).get("completion") or 0
    times = []
    with open(rec["events_path"]) as fh:
        for line in fh:
            times.append(json.loads(line)["t"])
    one_to_one = bool(n) and (n == len(times))
    if one_to_one:
        inside = sum(1 for t in times if S - 1e-9 <= t <= E + 1e-9)
        return inside, True
    # proxy: uniform token spacing between the stream's first and last timed event.
    span = max(rec["last_token"] - rec["first_token"], 1e-9)
    inside = int(round(n * (min(E, rec["last_token"]) - S) / span)) + 1 if rec["last_token"] >= S else 0
    return inside, False


def analyze(recs, context, max_tokens):
    """Recompute the pre-registered statistics from per-stream records (see PLAN.md §4)."""
    ok = [r for r in recs if r["ok"] and r.get("usage") and r.get("first_token")]
    out = {"streams_ok": len(ok), "streams_total": len(recs),
           "context_capacity": context, "max_tokens": max_tokens,
           "reference_undrafted_32k": [REF_LO, REF_MID, REF_HI]}
    if len(ok) < len(recs):
        out["errors"] = {r["session"]: r.get("error") for r in recs if not r["ok"]}
    if not ok:
        return out
    S = max(r["first_token"] for r in ok)
    E = min(r["last_token"] for r in ok)
    out["decode_window"] = {"S": S, "E": E, "span_s": round(E - S, 3),
                            "rule": "max_i(first token) .. min_i(last token) — the only "
                                    "interval in which every measured stream is decoding"}
    per, rates, tok_in, exact = {}, [], 0, True
    for r in ok:
        n = (r["usage"] or {}).get("completion") or 0
        inside, one_to_one = tokens_inside(r, S, E)
        exact = exact and one_to_one
        rate = (n - 1) / max(r["last_token"] - r["first_token"], 1e-9) if n > 1 else None
        rates.append(rate or 0.0)
        tok_in += inside
        per[r["session"]] = {"t_send": r["t_send"], "first_token": r["first_token"],
                             "last_token": r["last_token"], "t_end": r["t_end"],
                             "prefill_wall_s": round(r["first_token"] - r["t_send"], 3),
                             "stream_wall_s": r["wall"],
                             "usage_prompt": (r["usage"] or {}).get("prompt"),
                             "usage_cached": (r["usage"] or {}).get("cached"),
                             "usage_completion": n,
                             "decode_rate_tok_s": round(rate, 4) if rate else None,
                             "tokens_inside_W": inside,
                             "token_event_one_to_one": one_to_one,
                             "max_event_gap_s": r["max_event_gap_s"],
                             "finish": r["finish"]}
    agg_window = round(tok_in / max(E - S, 1e-9), 4)
    agg_rate = round(sum(rates), 4)
    out["per_stream"] = per
    out["all_streams_one_token_per_event"] = exact
    out["tokens_in_window_total"] = tok_in
    out["aggregate_window_tok_s"] = agg_window
    out["aggregate_rate_sum_tok_s"] = agg_rate
    agg = agg_window if exact else agg_rate
    out["method_preferred"] = "window" if exact else "rate_sum (per-token timestamps inexact)"
    out["ratio_vs_reference"] = {
        "point_vs_reference_mean": round(agg / ((REF_LO + REF_MID + REF_HI) / 3.0), 4),
        "interval": [round(agg / REF_HI, 4), round(agg / REF_LO, 4)],
        "reference_mean": round((REF_LO + REF_MID + REF_HI) / 3.0, 4)}
    out["inside_reference_band"] = bool(REF_LO <= agg <= REF_HI)
    return out


# --------------------------------------------------------------------------- stages
def stage_probe(url, model, outdir):
    """The arm's load rehearsal + the instrument's structure probe (see PLAN.md §5).

    serve_deck.sh's own completion probe is non-streaming, so it cannot answer what this
    harness's rates depend on: (1) does one streaming event carry exactly one token, and (2)
    the exact chat-template overhead (usage.prompt_tokens - /tokenize(content)), which is what
    turns a 32,000-token *prompt* into the right content string. (3) does the service accept
    `top_p` — the reference protocol pins top-p 1.0 — without a 400.
    """
    os.makedirs(outdir, exist_ok=True)
    content = "What is 17 x 23? Reply with only the number."
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": 64, "temperature": 1.0, "top_p": 1.0, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    lines, texts, usage = 0, 0, None
    rec = {"model": model, "ok": False}
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            for raw in r:
                s = raw.decode("utf-8", "replace").strip()
                if not s.startswith("data:"):
                    continue
                payload = s[5:].strip()
                if payload == "[DONE]":
                    break
                lines += 1
                d = json.loads(payload)
                if d.get("usage"):
                    usage = d["usage"]
                for ch in d.get("choices") or []:
                    dl = ch.get("delta") or {}
                    if dl.get("content") or dl.get("reasoning_content"):
                        texts += 1
        rec.update({"ok": True, "top_p_accepted": True, "sse_data_lines": lines,
                    "text_bearing_events": texts, "usage": usage})
        try:
            ct = tokenize(url, model, content)
            rec["probe_content_tokens"] = ct
            if usage and usage.get("prompt_tokens") is not None:
                rec["template_overhead_tokens"] = usage["prompt_tokens"] - ct
        except Exception as exc:                                 # noqa: BLE001
            rec["tokenize_error"] = repr(exc)[:200]
    except Exception as exc:                                     # noqa: BLE001
        rec.update({"ok": False, "top_p_accepted": False,
                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:300]),
                    "sse_data_lines": lines})
    with open(os.path.join(outdir, "probe-%s.json" % model), "w") as fh:
        json.dump(rec, fh, indent=1)
    print(json.dumps(rec, indent=1))
    return rec


def template_overhead(outdir, model, driver_default=DEFAULT_DRIVER):
    path = os.path.join(outdir, "probe-%s.json" % model)
    if os.path.exists(path):
        try:
            v = json.load(open(path)).get("template_overhead_tokens")
            if isinstance(v, int) and v >= 0:
                return v
        except ValueError:
            pass
    return 0


def stage_measure(url, model, outdir, tag, rows, prompt_tokens, max_tokens, temperature,
                  top_p, context, driver, rounds=1, gap=5.0):
    os.makedirs(outdir, exist_ok=True)
    overhead = template_overhead(outdir, model)
    content_target = prompt_tokens - overhead
    fits, prompts = [], []
    for i in range(rows):
        f = fit_prompt(url, model, driver, 11 + i, content_target, max_tokens, context)
        f["session"] = "s%d" % (i + 1)
        fits.append(f)
        prompts.append(("s%d" % (i + 1), build_prompt(driver, f["chars"], 11 + i)))
    with open(os.path.join(outdir, "prompts-%s.json" % tag), "w") as fh:
        json.dump({"tag": tag, "model": model, "prompt_tokens_target": prompt_tokens,
                   "template_overhead_tokens": overhead, "content_tokens": content_target,
                   "max_tokens": max_tokens, "temperature": temperature, "top_p": top_p,
                   "context_capacity": context, "driver": driver, "sessions": fits}, fh, indent=1)

    for r_i in range(rounds):
        round_name = tag if rounds == 1 else "%s-%d" % (tag, r_i + 1)
        before = pool_state(url)
        t0 = time.time()
        with cf.ThreadPoolExecutor(max_workers=rows) as ex:
            futs = [ex.submit(stream_request, url, model, text, max_tokens, temperature, top_p,
                              "%s-%s" % (round_name, sess),
                              os.path.join(outdir, "events-%s-%s.jsonl" % (round_name, sess)))
                    for sess, text in prompts]
            recs = [f.result() for f in cf.as_completed(futs)]
        wall = time.time() - t0
        after = pool_state(url)
        for r in recs:
            r["round"] = round_name
        sm = analyze(recs, context, max_tokens)
        sm.update({"tag": round_name, "model": model, "round_wall_s": round(wall, 3),
                   "fire_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
                   "pool_before": before, "pool_after": after})
        with open(os.path.join(outdir, "summary-%s.json" % round_name), "w") as fh:
            json.dump(sm, fh, indent=1)
        print("== %s" % json.dumps({k: sm[k] for k in
                                    ("streams_ok", "decode_window", "aggregate_window_tok_s",
                                     "aggregate_rate_sum_tok_s", "method_preferred",
                                     "all_streams_one_token_per_event", "ratio_vs_reference",
                                     "inside_reference_band") if k in sm}, indent=1))
        for sess in sorted(sm.get("per_stream", {})):
            print("   %s %s" % (sess, json.dumps(sm["per_stream"][sess])))
        if r_i + 1 < rounds:
            time.sleep(gap)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--stage", choices=["probe", "measure"], required=True)
    ap.add_argument("--tag", default="r1")
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--prompt-tokens", type=int, default=32000,
                    help="per-stream prompt size the reference protocol pins (32,000). The "
                         "content string is sized to this MINUS the measured chat-template "
                         "overhead, so usage.prompt_tokens comes back at 32,000.")
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--top-p", dest="top_p", type=float, default=1.0)
    ap.add_argument("--context", type=int, default=196608)
    ap.add_argument("--driver", default=DEFAULT_DRIVER)
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--gap", type=float, default=5.0)
    a = ap.parse_args()
    if a.stage == "probe":
        if not stage_probe(a.url, a.model, a.outdir).get("ok"):
            sys.exit(1)
    else:
        stage_measure(a.url, a.model, a.outdir, a.tag, a.rows, a.prompt_tokens, a.max_tokens,
                      a.temperature, a.top_p, a.context, a.driver, rounds=a.rounds, gap=a.gap)


if __name__ == "__main__":
    main()
