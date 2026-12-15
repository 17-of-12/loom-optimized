#!/usr/bin/env python3
"""w5a_workload.py — four concurrent decode sessions with FIXED prompts
(lane W5-A gemv-group fusion window, 2026-12-15). A fork of
tools/c2/attnvar-window-20261213/workload.py (sha
960dc56dc2d8f3198825f985a272b8454c5b64faf408f596d6f93311fcb9f713) with
pre-registered changes (w5a PLAN.md):

  1. Full response text capture: per-session sha256 of
     content + "\\x00" + reasoning_content (text_sha256) in the summary, plus
     byte sidecar files <text_dir>/<label>.sess<k>.content.txt /
     .reason.txt for the equivalence phase (E0/E1/E2) and forensics. The
     attnvar fork truncated text to 60 chars; this window's equivalence gate
     needs byte-identical comparison across arms.
  2. --first-only: run a single session (prompts[0] of the pinned file) for
     the t=1 no-regression probes. The pin is still checked against the full
     4-prompt file's sha.
  3. decode_time_sum in the summary (sum of per-session decode_s) — the
     decode-only time aggregate the PREREG decision rule applies to.

Kept verbatim from the attnvar fork: streaming measurement, per-session
tok_s = (completion_tokens - 1)/(t_last - t_first), aggregate = sum over the
sessions, SHAPE gate prompt_tokens in [30000, 34000], PREFIX_CACHE gate on
prompt_tokens_details.cached_tokens, prompts-sha pin, and the refusal exit
codes (1 = refused/failed, no summary; 2 = usage).

Usage: w5a_workload.py <label> --model <id> --prompts <prompts.json>
                     [--expect-sha <sha256>] [--max-new 256]
                     [--temperature 0.0] [--seed 7] [--nsess 4]
                     [--first-only] [--text-dir <dir>] [--out <summary.json>]
                   | w5a_workload.py --selftest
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
P_MIN, P_MAX = 30000, 34000  # pre-registered shape gate on prompt_tokens


class Refused(Exception):
    """Named refusal: the run is not a clean measurement; no summary."""
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_prompts(path, expect_sha, nsess):
    if expect_sha:
        actual = sha256_file(path)
        if actual != expect_sha:
            raise Refused("PROMPTS_SHA_MISMATCH — %s sha %s != pinned %s"
                          % (path, actual, expect_sha))
    prompts = json.load(open(path))
    if not isinstance(prompts, list) or len(prompts) != 4:
        raise Refused("PROMPTS_BAD — expected a JSON list of 4 strings "
                      "(the pinned file always holds 4)")
    if any(not isinstance(p, str) or len(p) < 1000 for p in prompts):
        raise Refused("PROMPTS_BAD — entries must be long strings")
    if len(set(prompts)) != 4:
        raise Refused("PROMPTS_BAD — prompts must be pairwise distinct")
    if nsess == 1:
        return [prompts[0]]
    if len(prompts) != nsess:
        raise Refused("PROMPTS_BAD — expected a JSON list of %d strings" % nsess)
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


def check_shape(prompt_tokens):
    if not isinstance(prompt_tokens, int) or isinstance(prompt_tokens, bool):
        raise Refused("SHAPE_REFUSED: prompt_tokens %r is not an int"
                      % (prompt_tokens,))
    if not (P_MIN <= prompt_tokens <= P_MAX):
        raise Refused("SHAPE_REFUSED: prompt_tokens=%r outside [%d, %d]"
                      % (prompt_tokens, P_MIN, P_MAX))
    return prompt_tokens


def one(k, prompt, model, max_new, temperature, seed):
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
           "cached_tokens": None}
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
                if d.get("content"):
                    out["content"] += d["content"]
                elif d.get("reasoning_content"):
                    out["reason"] += d["reasoning_content"]
    end = time.monotonic()
    out["cached_tokens"] = check_cached_tokens(usage)
    out["prompt_tokens"] = check_shape((usage or {}).get("prompt_tokens"))
    out["ttft"] = None if first is None else round(first - t0, 3)
    out["tokens"] = (usage or {}).get("completion_tokens")
    out["text_sha256"] = hashlib.sha256(
        (out["content"] + "\x00" + out["reason"]).encode("utf-8")).hexdigest()
    if out["tokens"] and first is not None and end > first:
        out["decode_s"] = round(end - first, 3)
        out["full_s"] = round(end - t0, 3)
        out["tok_s"] = round((out["tokens"] - 1) / (end - first), 4)
        out["all_tok_s"] = round(out["tokens"] / (end - t0), 4)
    return out


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w5a-workload-selftest-")
    # shape gate
    assert check_shape(P_MIN) == P_MIN
    assert check_shape(P_MAX) == P_MAX
    for bad in (P_MIN - 1, P_MAX + 1, None, "32000", True):
        try:
            check_shape(bad)
            raise AssertionError("shape accepted %r" % (bad,))
        except Refused as e:
            assert str(e).startswith("SHAPE_REFUSED")
    print("[selftest] ok: shape gate [%d, %d]" % (P_MIN, P_MAX))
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
    # prompts loader: pin, count, distinctness, first-only
    p = os.path.join(tmp, "prompts.json")
    good = ["Report %d of four. " % k + "x" * 5000 for k in range(4)]
    json.dump(good, open(p, "w"))
    sha = sha256_file(p)
    assert load_prompts(p, sha, 4) == good
    assert load_prompts(p, None, 1) == [good[0]]      # first-only
    assert load_prompts(p, sha, 1) == [good[0]]
    try:
        load_prompts(p, "0" * 64, 4)
        raise AssertionError("wrong prompts sha accepted")
    except Refused as e:
        assert "PROMPTS_SHA_MISMATCH" in str(e)
    json.dump(good[:3], open(p, "w"))
    try:
        load_prompts(p, None, 4)
        raise AssertionError("3-prompt file accepted")
    except Refused as e:
        assert "PROMPTS_BAD" in str(e)
    dup = good[:3] + [good[0]]
    json.dump(dup, open(p, "w"))
    try:
        load_prompts(p, None, 4)
        raise AssertionError("duplicate prompts accepted")
    except Refused as e:
        assert "PROMPTS_BAD" in str(e)
    print("[selftest] ok: prompts loader (pin, count, distinctness, first-only)")
    # text sha is order-separating
    a = hashlib.sha256(("abc" + "\x00" + "").encode()).hexdigest()
    b = hashlib.sha256(("" + "\x00" + "abc").encode()).hexdigest()
    assert a != b
    print("[selftest] ok: text_sha256 separator")
    print("w5a_workload.py --selftest: PASS (5 checks)")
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
    first_only = False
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
        elif rest[i] == "--first-only":
            first_only = True; nsess = 1; i += 1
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
    try:
        prompts = load_prompts(prompts_path, expect_sha, nsess)
    except Refused as e:
        print("REFUSING: %s" % e, file=sys.stderr)
        return 1
    if text_dir:
        os.makedirs(text_dir, exist_ok=True)

    results = {}
    refused = []
    threads = []
    t_start = time.monotonic()
    for k, p in enumerate(prompts):
        def target(k=k, p=p):
            try:
                results[k] = one(k, p, model, max_new, temperature, seed)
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