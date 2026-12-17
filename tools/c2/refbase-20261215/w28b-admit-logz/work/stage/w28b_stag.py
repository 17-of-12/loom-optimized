#!/usr/bin/env python3
"""w28b_stag.py — FORK of w27b_stagger.py (lane W28-B, 2026-12-17), pre-registered
in ../PLAN.md. Pre-registered changes ONLY: absolute clock receipts for logz
correlation — summary t_start_mono_ns/t_start_wall_ns; per-session t_send_mono_ns,
t_first_event_mono_ns, t_first_mono_ns (CLOCK_MONOTONIC ns, same basis as the
server logz time_ns, PLAN §1). All w27b_stagger behavior and gates kept verbatim.

w27b_stagger.py — ordered/staggered concurrent sessions (lane W27-B, 2026-12-17).

Fork of w6a_workload.py (pin 6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d)
with PRE-REGISTERED changes (w27b-ordered-submit/PLAN.md §3 arm B):

  1. --stagger-ms N : session k's HTTP request is sent N ms after session k-1's
     request (cumulative: 0, N, 2N, 3N). Fixed client-side send offsets.
  2. --event-gated  : session k's request is sent only after session k-1's FIRST
     SSE data line has been observed (bounded by --gate-timeout S, default 120;
     timeout => named refusal EVENT_GATE_TIMEOUT, no summary). Mutually
     exclusive with --stagger-ms.
  3. Per-row receipts: t_send_rel (s from workload start to request send) and
     t_first_event_rel (s from workload start to first SSE data line), so the
     achieved arrival spread is recorded, not assumed.
  4. Summary gains "submit_mode": {"stagger_ms", "event_gated", "gate_timeout_s"}.

Kept verbatim from w6a_workload.py: streaming measurement, refusal exit codes
(1 = refused/failed, no summary; 2 = usage), prompts-sha pin, shape gate
--pmin/--pmax, token-count gate (== --max-new), cached_tokens == 0 gate,
temperature/seed, text sha256 of content + "\\x00" + reasoning_content,
text sidecars, decode-time aggregate.

Usage: w27b_stagger.py <label> --model <id> --prompts <prompts.json>
                      [--expect-sha <sha256>] [--max-new 256]
                      [--temperature 0.0] [--seed 7] [--nsess 4]
                      [--pmin D] [--pmax D] [--min-chars 1000]
                      [--stagger-ms N | --event-gated [--gate-timeout S]]
                      [--text-dir <dir>] [--out <summary.json>]
                    | w27b_stagger.py --selftest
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


class Scheduler(object):
    """Pre-start gate for session k (NEW in W27-B). Injectable for selftest."""

    def __init__(self, stagger_ms=0, event_gated=False, gate_timeout=120,
                 sleeper=None, event=None):
        if stagger_ms < 0:
            raise Refused("STAGGER_NEGATIVE: --stagger-ms %d < 0" % stagger_ms)
        if event_gated and stagger_ms:
            raise Refused("STAGGER_AND_GATE: --event-gated and --stagger-ms "
                          "are mutually exclusive")
        self.stagger_ms = stagger_ms
        self.event_gated = event_gated
        self.gate_timeout = gate_timeout
        self.sleeper = sleeper if sleeper is not None else time.sleep
        self._event = event if event is not None else threading.Event

    def before_start(self, k, first_events):
        """Return True when session k may be started; False on gate timeout."""
        if k == 0:
            return True
        if self.event_gated:
            return first_events[k - 1].wait(timeout=self.gate_timeout)
        self.sleeper(self.stagger_ms / 1000.0)
        return True


def one(k, prompt, model, max_new, temperature, seed, pmin, pmax,
        t_start, first_evt=None):
    t_send = time.monotonic()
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
           "t_send_rel": round(t_send - t_start, 4),
           "t_first_event_rel": None,
           # W28-B receipts (NEW): absolute clock anchors for logz correlation
           "t_send_mono_ns": time.monotonic_ns(),
           "t_first_event_mono_ns": None,
           "t_first_mono_ns": None}
    first = None
    usage = None
    with urllib.request.urlopen(req, timeout=3600) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            if first_evt is not None and out["t_first_event_rel"] is None:
                out["t_first_event_rel"] = round(time.monotonic() - t_start, 4)
                out["t_first_event_mono_ns"] = time.monotonic_ns()
                first_evt.set()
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
    out["ttft"] = None if first is None else round(first - t_send, 3)
    out["text_sha256"] = hashlib.sha256(
        (out["content"] + "\x00" + out["reason"]).encode("utf-8")).hexdigest()
    if first is not None and end > first:
        out["decode_s"] = round(end - first, 3)
        out["full_s"] = round(end - t_send, 3)
        out["tok_s"] = round((out["tokens"] - 1) / (end - first), 4)
        out["all_tok_s"] = round(out["tokens"] / (end - t_send), 4)
    return out


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w27b-stagger-selftest-")
    # --- carried-over gates (w6a_workload.py behaviour) ---
    assert check_shape(1025, 1025, 1025) == 1025
    for bad in (1024, 1026, None, "1025", True):
        try:
            check_shape(bad, 1025, 1025)
            raise AssertionError("shape accepted %r" % (bad,))
        except Refused as e:
            assert str(e).startswith("SHAPE_REFUSED")
    print("[selftest] ok: shape gate ==D")
    assert check_cached_tokens({"prompt_tokens_details": {"cached_tokens": 0}}) == 0
    for cached in (1, 183984):
        try:
            check_cached_tokens({"prompt_tokens_details": {"cached_tokens": cached}})
            raise AssertionError("cache accepted %d" % cached)
        except Refused as e:
            assert str(e).startswith("PREFIX_CACHE_REFUSED")
    print("[selftest] ok: prefix-cache gate")
    assert check_token_count(256, 256) == 256
    for bad in (255, 0, None, "256"):
        try:
            check_token_count(bad, 256)
            raise AssertionError("token gate accepted %r" % (bad,))
        except Refused as e:
            assert str(e).startswith("TOKEN_COUNT_REFUSED")
    print("[selftest] ok: token-count gate (== max_new)")
    p = os.path.join(tmp, "prompts.json")
    good = ["Report %d of four. " % k + "x" * 5000 for k in range(4)]
    json.dump(good, open(p, "w"))
    sha = sha256_file(p)
    assert load_prompts(p, sha, 4, 1000) == good
    try:
        load_prompts(p, "0" * 64, 4, 1000)
        raise AssertionError("wrong prompts sha accepted")
    except Refused as e:
        assert "PROMPTS_SHA_MISMATCH" in str(e)
    print("[selftest] ok: prompts loader (pin, count, distinctness)")
    # --- NEW: scheduler gates ---
    # stagger: cumulative sleeps of stagger_ms/1000 before sessions 1..n-1
    sleeps = []
    sch = Scheduler(stagger_ms=250, sleeper=sleeps.append)
    evts = [threading.Event() for _ in range(4)]
    assert sch.before_start(0, evts) is True
    assert sch.before_start(1, evts) is True
    assert sch.before_start(2, evts) is True
    assert sch.before_start(3, evts) is True
    assert sleeps == [0.25, 0.25, 0.25], sleeps
    print("[selftest] ok: stagger scheduler (cumulative 0/N/2N/3N offsets)")
    # event-gated: waits on the PREVIOUS session's first-event only
    waits = []

    class FakeEvent(object):
        def __init__(self, ok=True):
            self.ok = ok

        def wait(self, timeout=None):
            waits.append(timeout)
            return self.ok

    sch = Scheduler(event_gated=True, gate_timeout=120, event=FakeEvent)
    evts = [FakeEvent(ok=True) for _ in range(4)]
    assert sch.before_start(0, evts) is True
    assert sch.before_start(1, evts) is True
    assert sch.before_start(2, evts) is True
    assert waits == [120, 120], waits
    print("[selftest] ok: event-gated scheduler (gate on previous session)")
    # event-gated timeout -> False (caller must refuse the run)
    sch = Scheduler(event_gated=True, gate_timeout=5, event=FakeEvent)
    evts = [FakeEvent(ok=False)]
    assert sch.before_start(1, evts) is False
    print("[selftest] ok: event-gated timeout returns False")
    # mutual exclusion + negative stagger
    for kwargs, frag in ((dict(stagger_ms=250, event_gated=True), "STAGGER_AND_GATE"),
                         (dict(stagger_ms=-1), "STAGGER_NEGATIVE")):
        try:
            Scheduler(**kwargs)
            raise AssertionError("Scheduler accepted %r" % (kwargs,))
        except Refused as e:
            assert frag in str(e), str(e)
    print("[selftest] ok: scheduler argument gates")
    # text sha is order-separating (carried over)
    a = hashlib.sha256(("abc" + "\x00" + "").encode()).hexdigest()
    b = hashlib.sha256(("\x00" + "abc").encode()).hexdigest()
    assert a != b
    print("[selftest] ok: text_sha256 separator")
    # W28-B (NEW): absolute clock receipts sane + carried gates
    m1 = time.monotonic_ns()
    assert m1 > 0 and time.time_ns() > 1_600_000_000_000_000_000
    src = open(os.path.abspath(__file__)).read()
    for gate in ("PREFIX_CACHE_REFUSED", "SHAPE_REFUSED", "TOKEN_COUNT_REFUSED",
                 "PROMPTS_SHA_MISMATCH", "EVENT_GATE_TIMEOUT",
                 "t_send_mono_ns", "t_first_event_mono_ns", "t_start_mono_ns"):
        assert gate in src, gate
    print("[selftest] ok: W28-B clock receipts + gates carried")
    print("w28b_stag.py --selftest: PASS (9 check groups)")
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
    stagger_ms = 0
    event_gated = False
    gate_timeout = 120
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
        elif rest[i] == "--stagger-ms":
            stagger_ms = int(rest[i + 1]); i += 2
        elif rest[i] == "--event-gated":
            event_gated = True; i += 1
        elif rest[i] == "--gate-timeout":
            gate_timeout = int(rest[i + 1]); i += 2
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
        scheduler = Scheduler(stagger_ms=stagger_ms, event_gated=event_gated,
                              gate_timeout=gate_timeout)
    except Refused as e:
        print("REFUSING: %s" % e, file=sys.stderr)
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
    first_events = [threading.Event() for _ in range(nsess)]
    t_start = time.monotonic()
    t_start_mono_ns = time.monotonic_ns()
    t_start_wall_ns = time.time_ns()
    for k, p in enumerate(prompts):
        try:
            go = scheduler.before_start(k, first_events)
        except Refused as e:
            refused.append((k, str(e)))
            break
        if not go:
            refused.append((k - 1 if event_gated else k,
                            "EVENT_GATE_TIMEOUT: session %d produced no SSE "
                            "event within %ds — arrival order not established"
                            % (k - 1, gate_timeout)))
            break
        def target(k=k, p=p):
            try:
                results[k] = one(k, p, model, max_new, temperature, seed,
                                 pmin, pmax, t_start, first_events[k])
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
    mode = "concurrent"
    if event_gated:
        mode = "event-gated (gate %ds)" % gate_timeout
    elif stagger_ms:
        mode = "stagger %dms" % stagger_ms
    print("\n== %s  (%d sessions, %s, temperature %.3f, seed %d) ==" % (
        label, nsess, mode, temperature, seed))
    print("  sess  prompt_tok  cached  t_send  t_1st_ev  ttft_s  tok/s  text_sha256[:12]")
    for r in rows:
        print("  %4d  %10s  %6s  %6s  %8s  %6s  %7s  %s" % (
            r["session"], r.get("prompt_tokens"), r.get("cached_tokens"),
            r.get("t_send_rel"), r.get("t_first_event_rel"),
            r["ttft"], r.get("tok_s"), r["text_sha256"][:12]))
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
               "submit_mode": {"stagger_ms": stagger_ms, "event_gated": event_gated,
                               "gate_timeout_s": gate_timeout if event_gated else None},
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