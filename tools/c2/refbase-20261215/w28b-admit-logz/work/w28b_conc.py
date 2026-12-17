#!/usr/bin/env python3
"""w28b_conc.py — FORK of w6a_workload.py (lane W28-B, 2026-12-17), pre-registered
in ../PLAN.md. Pre-registered changes ONLY:
  1. per-session absolute clock receipts: t_send_mono_ns / t_send_wall_ns recorded
     immediately before urlopen (CLOCK_MONOTONIC ns — same basis as the server's logz
     time_ns, verified in PLAN §1) and t_first_mono_ns at first streamed piece, so the
     venus-side correlator can pair client sessions with server request_begin/prepared
     events. t0 (relative ttft) unchanged.
  2. summary carries t_start_mono_ns / t_start_wall_ns (workload start anchor).
All w6a gates kept verbatim: prompts-sha pin, shape gate ==D, token-count gate ==max_new,
prefix-cache gate cached==0, refusal exit codes, text sha of content + NUL + reasoning.

w6a_workload.py — concurrent decode sessions with FIXED prompts
(lane W6-A gemv-fusion window v2, 2026-12-15). A fork of
tools/c2/refbase-20261215/w5a-gemvgroup-window/bin/w5a_workload.py with
pre-registered changes (w6a PLAN.md):

  1. Shape gate parameterized: --pmin/--pmax (default 30000/34000 for the
     33k timing prompts; the equivalence gate passes 50/500 for the ~102-token
     prompts). The 33k gate is unchanged from W5-A.
  2. Token-count gate (NEW, PLAN.md §Workload): every session must return
     exactly --max-new completion tokens, else the run is refused
     (TOKEN_COUNT_REFUSED, no summary) — an early-EOS session would make the
     decode-time aggregate incomparable between arms.
  3. Prompts loader generalized: the pinned file must hold exactly --nsess
     pairwise-distinct entries of >= --min-chars characters (the 33k file holds
     4; gate files hold 4 / 2 / 1). The nsess==1 "first-only" special case of
     W5-A is gone; single-session gate runs use a pinned 1-entry file.
  4. --min-chars parameterized (default 1000; gate prompts are ~476 chars).

Kept verbatim from the W5-A fork: streaming measurement, per-session
tok_s = (completion_tokens - 1)/(t_last - t_first), aggregate = sum over the
sessions, prefix-cache gate on prompt_tokens_details.cached_tokens, prompts-sha
pin, text sha256 of content + "\\x00" + reasoning_content with byte sidecars,
decode_time_sum, and the refusal exit codes (1 = refused/failed, no summary;
2 = usage).

Usage: w6a_workload.py <label> --model <id> --prompts <prompts.json>
                     [--expect-sha <sha256>] [--max-new 256]
                     [--temperature 0.0] [--seed 7] [--nsess 4]
                     [--pmin 30000] [--pmax 34000] [--min-chars 1000]
                     [--text-dir <dir>] [--out <summary.json>]
                   | w6a_workload.py --selftest
"""
import hashlib
import json
import os
import sys
import threading
import time
import urllib.request

BASE = "http://127.0.0.1:8402"
DEFAULT_TEMPERATURE = 0.0    # pre-registered for this window (PLAN.md)
DEFAULT_SEED = 7


class Refused(Exception):
    """Named refusal: the run is not a clean measurement; no summary."""
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_prompts(path, expect_sha, nsess, min_chars):
    if expect_sha:
        actual = sha256_file(path)
        if actual != expect_sha:
            raise Refused("PROMPTS_SHA_MISMATCH — %s sha %s != pinned %s"
                          % (path, actual, expect_sha))
    prompts = json.load(open(path))
    if not isinstance(prompts, list) or len(prompts) != nsess:
        raise Refused("PROMPTS_BAD — expected a JSON list of exactly %d strings "
                      "for --nsess %d" % (nsess, nsess))
    if any(not isinstance(p, str) or len(p) < min_chars for p in prompts):
        raise Refused("PROMPTS_BAD — entries must be strings of >= %d chars"
                      % min_chars)
    if len(set(prompts)) != nsess:
        raise Refused("PROMPTS_BAD — prompts must be pairwise distinct")
    return prompts


def check_cached_tokens(usage):
    details = (usage or {}).get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens", 0)
    if not isinstance(cached, int) or isinstance(cached, bool):
        cached = int(cached or 0)
    if cached > 0:
        raise Refused("PREFIX_CACHE_REFUSED: server reported "
                      "prompt_tokens_details.cached_tokens=%d — part of the "
                      "prompt was served from the prefix cache" % cached)
    return cached


def check_shape(prompt_tokens, pmin, pmax):
    if not isinstance(prompt_tokens, int) or isinstance(prompt_tokens, bool):
        raise Refused("SHAPE_REFUSED: prompt_tokens %r is not an int"
                      % (prompt_tokens,))
    if not (pmin <= prompt_tokens <= pmax):
        raise Refused("SHAPE_REFUSED: prompt_tokens=%r outside [%d, %d]"
                      % (prompt_tokens, pmin, pmax))
    return prompt_tokens


def check_token_count(tokens, max_new):
    if tokens != max_new:
        raise Refused("TOKEN_COUNT_REFUSED: completion_tokens=%r != max_new=%d "
                      "(early EOS would make the decode-time aggregate "
                      "incomparable)" % (tokens, max_new))
    return tokens


def one(k, prompt, model, max_new, temperature, seed, pmin, pmax):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_new,
        "temperature": temperature,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
    }).encode()
    req = urllib.request.Request(
        BASE + "/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json", "X-Loom-Model": model})
    out = {"session": k, "ttft": None, "decode_s": None, "tokens": None,
           "prompt_tokens": None, "content": "", "reason": "",
           "cached_tokens": None,
           # W28-B receipts (NEW): absolute clock anchors for logz correlation
           "t_send_mono_ns": time.monotonic_ns(),
           "t_send_wall_ns": time.time_ns(),
           "t_first_mono_ns": None}
    t0 = time.monotonic()
    first = None
    usage = None
    with urllib.request.urlopen(req, timeout=3600) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                ev = json.loads(payload)
            except Exception:
                continue
            if ev.get("usage"):
                usage = ev["usage"]
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or {}
                # this model streams reasoning_content before content; both
                # are generated tokens, so both arm the decode clock
                piece = d.get("content") or d.get("reasoning_content") or ""
                if piece and first is None:
                    first = time.monotonic()
                    out["t_first_mono_ns"] = time.monotonic_ns()
                if d.get("content"):
                    out["content"] += d["content"]
                elif d.get("reasoning_content"):
                    out["reason"] += d["reasoning_content"]
    end = time.monotonic()
    out["cached_tokens"] = check_cached_tokens(usage)
    out["prompt_tokens"] = check_shape((usage or {}).get("prompt_tokens"), pmin, pmax)
    out["tokens"] = check_token_count((usage or {}).get("completion_tokens"), max_new)
    out["ttft"] = None if first is None else round(first - t0, 3)
    out["text_sha256"] = hashlib.sha256(
        (out["content"] + "\x00" + out["reason"]).encode("utf-8")).hexdigest()
    if first is not None and end > first:
        out["decode_s"] = round(end - first, 3)
        out["full_s"] = round(end - t0, 3)
        out["tok_s"] = round((out["tokens"] - 1) / (end - first), 4)
        out["all_tok_s"] = round(out["tokens"] / (end - t0), 4)
    return out


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w6a-workload-selftest-")
    # shape gate (33k default + short range)
    assert check_shape(30000, 30000, 34000) == 30000
    assert check_shape(34000, 30000, 34000) == 34000
    assert check_shape(102, 50, 500) == 102
    for bad in (29999, 34001, None, "32000", True):
        try:
            check_shape(bad, 30000, 34000)
            raise AssertionError("shape accepted %r" % (bad,))
        except Refused as e:
            assert str(e).startswith("SHAPE_REFUSED")
    try:
        check_shape(102, 30000, 34000)
        raise AssertionError("short run accepted under 33k gate")
    except Refused as e:
        assert str(e).startswith("SHAPE_REFUSED")
    print("[selftest] ok: shape gate [30000,34000] + [50,500]")
    # cache gate
    assert check_cached_tokens({"prompt_tokens_details": {"cached_tokens": 0}}) == 0
    assert check_cached_tokens(None) == 0
    for cached in (1, 183984):
        try:
            check_cached_tokens({"prompt_tokens_details": {"cached_tokens": cached}})
            raise AssertionError("cache accepted %d" % cached)
        except Refused as e:
            assert str(e).startswith("PREFIX_CACHE_REFUSED")
    print("[selftest] ok: prefix-cache gate")
    # token-count gate (NEW in W6-A)
    assert check_token_count(256, 256) == 256
    for bad in (255, 0, None, "256"):
        try:
            check_token_count(bad, 256)
            raise AssertionError("token gate accepted %r" % (bad,))
        except Refused as e:
            assert str(e).startswith("TOKEN_COUNT_REFUSED")
    print("[selftest] ok: token-count gate (== max_new)")
    # prompts loader: pin, exact count == nsess, distinctness, min-chars
    p = os.path.join(tmp, "prompts.json")
    good = ["Report %d of four. " % k + "x" * 5000 for k in range(4)]
    json.dump(good, open(p, "w"))
    sha = sha256_file(p)
    assert load_prompts(p, sha, 4, 1000) == good
    one_file = [good[0]]
    p1 = os.path.join(tmp, "prompts1.json")
    json.dump(one_file, open(p1, "w"))
    assert load_prompts(p1, sha256_file(p1), 1, 1000) == one_file
    try:
        load_prompts(p, sha, 2, 1000)
        raise AssertionError("4-file accepted for nsess=2")
    except Refused as e:
        assert "PROMPTS_BAD" in str(e)
    try:
        load_prompts(p, sha, 1, 1000)
        raise AssertionError("4-file accepted for nsess=1")
    except Refused as e:
        assert "PROMPTS_BAD" in str(e)
    try:
        load_prompts(p, "0" * 64, 4, 1000)
        raise AssertionError("wrong prompts sha accepted")
    except Refused as e:
        assert "PROMPTS_SHA_MISMATCH" in str(e)
    two = good[:2]
    p2 = os.path.join(tmp, "prompts2.json")
    json.dump(two, open(p2, "w"))
    assert load_prompts(p2, sha256_file(p2), 2, 1000) == two
    json.dump(two + [good[0]], open(p2, "w"))
    try:
        load_prompts(p2, None, 2, 1000)
        raise AssertionError("duplicate prompts accepted")
    except Refused as e:
        assert "PROMPTS_BAD" in str(e)
    short = ["Report %d of four. " % k + "y" * 300 for k in range(4)]
    p3 = os.path.join(tmp, "prompts3.json")
    json.dump(short, open(p3, "w"))
    try:
        load_prompts(p3, None, 4, 1000)
        raise AssertionError("short strings accepted under min-chars 1000")
    except Refused as e:
        assert "PROMPTS_BAD" in str(e)
    assert load_prompts(p3, None, 4, 100) == short
    print("[selftest] ok: prompts loader (pin, exact count, distinctness, min-chars)")
    # text sha is order-separating
    a = hashlib.sha256(("abc" + "\x00" + "").encode()).hexdigest()
    b = hashlib.sha256(("" + "\x00" + "abc").encode()).hexdigest()
    assert a != b
    print("[selftest] ok: text_sha256 separator")
    # W28-B (NEW): absolute clock receipts are sane and same-base comparable
    m1 = time.monotonic_ns()
    w1 = time.time_ns()
    assert m1 > 0 and w1 > 1_600_000_000_000_000_000
    m2 = time.monotonic_ns()
    assert m2 >= m1
    src = open(os.path.abspath(__file__)).read()
    for gate in ("PREFIX_CACHE_REFUSED", "SHAPE_REFUSED", "TOKEN_COUNT_REFUSED",
                 "PROMPTS_SHA_MISMATCH", "t_send_mono_ns", "t_first_mono_ns"):
        assert gate in src, gate
    print("[selftest] ok: W28-B clock receipts + gates carried")
    print("w28b_conc.py --selftest: PASS (7 check groups)")
    return 0


def main():
    args = sys.argv[1:]
    if args and args[0] == "--selftest":
        return selftest()
    if len(args) < 1:
        print("usage: see module docstring", file=sys.stderr)
        return 2
    label = args[0]
    model = None
    prompts_path = None
    expect_sha = None
    max_new = 256
    temperature = DEFAULT_TEMPERATURE
    seed = DEFAULT_SEED
    nsess = 4
    pmin, pmax = 30000, 34000
    min_chars = 1000
    text_dir = None
    outfile = None
    rest = args[1:]
    i = 0
    while i < len(rest):
        if rest[i] == "--model":
            model = rest[i + 1]; i += 2
        elif rest[i] == "--prompts":
            prompts_path = rest[i + 1]; i += 2
        elif rest[i] == "--expect-sha":
            expect_sha = rest[i + 1]; i += 2
        elif rest[i] == "--max-new":
            max_new = int(rest[i + 1]); i += 2
        elif rest[i] == "--temperature":
            temperature = float(rest[i + 1]); i += 2
        elif rest[i] == "--seed":
            seed = int(rest[i + 1]); i += 2
        elif rest[i] == "--nsess":
            nsess = int(rest[i + 1]); i += 2
        elif rest[i] == "--pmin":
            pmin = int(rest[i + 1]); i += 2
        elif rest[i] == "--pmax":
            pmax = int(rest[i + 1]); i += 2
        elif rest[i] == "--min-chars":
            min_chars = int(rest[i + 1]); i += 2
        elif rest[i] == "--text-dir":
            text_dir = rest[i + 1]; i += 2
        elif rest[i] == "--out":
            outfile = rest[i + 1]; i += 2
        else:
            print("unknown argument: %s" % rest[i], file=sys.stderr)
            return 2
    if not model or not prompts_path or nsess < 1 or max_new < 1:
        print("REFUSING: --model and --prompts are required; nsess>=1, max-new>=1",
              file=sys.stderr)
        return 2
    if pmin > pmax:
        print("REFUSING: --pmin > --pmax", file=sys.stderr)
        return 2
    try:
        prompts = load_prompts(prompts_path, expect_sha, nsess, min_chars)
    except Refused as e:
        print("REFUSING: %s" % e, file=sys.stderr)
        return 1
    if text_dir:
        os.makedirs(text_dir, exist_ok=True)

    results = {}
    refused = []
    threads = []
    t_start = time.monotonic()
    t_start_mono_ns = time.monotonic_ns()
    t_start_wall_ns = time.time_ns()
    for k, p in enumerate(prompts):
        def target(k=k, p=p):
            try:
                results[k] = one(k, p, model, max_new, temperature, seed, pmin, pmax)
            except Refused as e:
                refused.append((k, str(e)))
            except Exception as e:   # HTTP/timeout/etc: the run failed, no summary
                refused.append((k, "RUN_ERROR: %s: %s" % (type(e).__name__, e)))
        th = threading.Thread(target=target)
        threads.append(th)
        th.start()
    for th in threads:
        th.join()
    wall = time.monotonic() - t_start

    if refused:
        for k, err in sorted(refused):
            print("REFUSING session %d: %s" % (k, err), file=sys.stderr)
        print("REFUSING: %s — no summary written" % label, file=sys.stderr)
        return 1

    rows = [results[k] for k in sorted(results)]
    if text_dir:
        for r in rows:
            k = r["session"]
            with open(os.path.join(text_dir, "%s.sess%d.content.txt" % (label, k)), "w") as fh:
                fh.write(r["content"])
            with open(os.path.join(text_dir, "%s.sess%d.reason.txt" % (label, k)), "w") as fh:
                fh.write(r["reason"])
    print("\n== %s  (%d concurrent, %s, temperature %.3f, seed %d) ==" % (
        label, nsess, model, temperature, seed))
    print("  sess  prompt_tok  cached  ttft_s  decode_s   tok/s  text_sha256[:12]")
    for r in rows:
        print("  %4d  %10s  %6s  %6s  %8s  %7s  %s" % (
            r["session"], r.get("prompt_tokens"), r.get("cached_tokens"),
            r["ttft"], r["decode_s"], r.get("tok_s"), r["text_sha256"][:12]))
    ok = [r for r in rows if r.get("tok_s")]
    if not ok:
        print("REFUSING: %s — no decode measurement" % label, file=sys.stderr)
        return 1
    agg = sum(r["tok_s"] for r in ok)
    dsum = sum(r["decode_s"] for r in ok)
    prompt_total = sum(r.get("prompt_tokens") or 0 for r in ok)
    print("  aggregate decode: %.2f tok/s across %d streams (prompt tokens %d, "
          "decode_s sum %.2fs, wall %.1fs)" % (agg, len(ok), prompt_total, dsum, wall))
    summary = {"label": label, "model": model, "nsess": nsess,
               "max_new": max_new,
               "t_start_mono_ns": t_start_mono_ns,
               "t_start_wall_ns": t_start_wall_ns,
               "sampler": {"temperature": temperature, "seed": seed,
                           "note": "temperature 0 pre-registered for the paired "
                                   "window; no campaign number claimed"},
               "prompts_sha": sha256_file(prompts_path),
               "aggregate_tok_s": round(agg, 4),
               "decode_time_sum": round(dsum, 3),
               "wall_s": round(wall, 1),
               "cached_tokens_all_zero": True,
               "rows": [{k: v for k, v in r.items()} for r in rows]}
    if outfile:
        with open(outfile, "w") as fh:
            json.dump(summary, fh, indent=1)
        print("  written: %s" % outfile)
    return 0


if __name__ == "__main__":
    sys.exit(main())