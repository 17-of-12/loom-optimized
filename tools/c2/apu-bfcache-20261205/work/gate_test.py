#!/usr/bin/env python3
"""gate_test.py — synthetic end-to-end test of the apu-bfcache-20261205 gate.

Builds synthetic records.jsonl in a throwaway window copy (no service, no box)
and asserts the verdict ladder. Run: python3 work/gate_test.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WIN = os.path.dirname(HERE)
GIB = 1024 ** 3
KEYS = ["s1", "s2", "s3", "s4"]
TS = "2026-12-05T23:00:00Z"  # after the anchor


def make_window(tmp):
    for f in ("plan.json", "gate.py", "commonbd.py"):
        shutil.copy(os.path.join(WIN, f), os.path.join(tmp, f))
    os.makedirs(os.path.join(tmp, "data"))
    json.dump({"precommit": "0" * 40, "precommit_committed_utc": "2026-12-05T22:40:00Z"},
              open(os.path.join(tmp, "data", "plan_commit.json"), "w"))
    json.dump({"utc": TS, "epoch": None, "dmesg": {"count": 21}},
              open(os.path.join(tmp, "data", "baseline.json"), "w"))
    return os.path.join(tmp, "data")


def row(stage, arm, key, cached, ttft_s, ok=True, finish="length", attempt=1):
    return {"rec": "soak-row", "stage": stage, "arm": arm, "model": "m",
            "max_tokens": 256, "key": key, "seed": 1, "attempt": attempt,
            "utc": TS, "session": "s", "live_sha256": "x", "live_deck": "d",
            "prompt_sha256": "p", "ok": ok, "ttft_ms": ttft_s * 1000 if ok else None,
            "gen_s": 1.0, "chunks": 5, "finish_reason": finish if ok else None,
            "usage_raw": None, "wall_ms": ttft_s * 1000, "content": "c",
            "reasoning": "", "prompt_tokens": 191996, "cached_tokens": cached,
            "completion_tokens": 256, "content_sha256": "cs"}


def snap(stage, arm, wall_s, committed_gib, cached_gib=0.1, reg="ready", errs=0, dmesg=21):
    return {"rec": "soak-snap", "stage": stage, "arm": arm, "utc": TS,
            "wall_s": wall_s, "models": [["m", reg]], "registration": reg,
            "compile_errors": errs,
            "pool": {"limit_bytes": 64 * GIB, "committed_bytes": int(committed_gib * GIB),
                     "cached_bytes": int(cached_gib * GIB), "peak_bytes": int(committed_gib * GIB)},
            "active_requests": 0, "readyz": 200, "dmesg": {"count": dmesg}}


def probe(arm, ok=True):
    return {"rec": "probe-391", "arm": arm, "stage": "after-repeat", "model": "m",
            "utc": TS, "live_sha256": "x", "content": "391" if ok else "nope",
            "has_391": ok}


def swap(arm, ok=True):
    return {"rec": "swap", "arm": arm, "utc": TS, "deck": "d", "deck_sha256": "s",
            "model": "m", "cache_gib": 8, "rc": 0 if ok else 4, "duration_s": 30.0,
            "tail": "OK:", "ok": ok, "post_readback": "x",
            "post_pool": {"committed_bytes": 20 * GIB}, "post_registration": "ready"
            if ok else "failed", "post_compile_errors": 0 if ok else 9}


def rounds(arm, cached_warm=0, cached_rep=188413, wall_warm=950.0, wall_rep=80.0,
           committed_warm=34.7, committed_rep=39.3, ok=True, finish="length"):
    recs = []
    for k in KEYS:
        recs.append(row("warm", arm, k, cached_warm, 900, ok=ok, finish=finish))
    recs.append(snap("warm", arm, wall_warm, committed_warm))
    for k in KEYS:
        recs.append(row("repeat", arm, k, cached_rep, 11 if cached_rep >= 180000 else 660,
                        ok=ok, finish=finish))
    recs.append(snap("repeat", arm, wall_rep, committed_rep))
    recs.append(probe(arm, ok=True))
    return recs


def arm_full(arm, **kw):
    return [swap(arm)] + rounds(arm, **kw)


def run_gate(data, recs):
    with open(os.path.join(data, "records.jsonl"), "w") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    win = os.path.dirname(data)
    out = subprocess.run([sys.executable, os.path.join(win, "gate.py")],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise AssertionError("gate exited %d\n%s\n%s" % (out.returncode, out.stdout, out.stderr))
    first = out.stdout.splitlines()[0]
    return first


def verdict(first):
    return first.split()[2]


CASES = 0


def check(name, data, recs, want):
    global CASES
    CASES += 1
    got = verdict(run_gate(data, recs))
    status = "ok" if got == want else "MISMATCH (want %s)" % want
    print("%2d %-52s %s -> %s %s" % (CASES, name, got, "PASS" if got == want else "FAIL",
                                     status if got != want else ""))
    if got != want:
        raise SystemExit(1)


def main():
    tmp = tempfile.mkdtemp(prefix="bfcache-gate-")
    try:
        d = make_window(tmp)
        check("no records -> AWAITING", d, [], "AWAITING")
        check("only B8 baseline (healthy) -> KEEP-B", d, arm_full("B8"), "KEEP-B")
        check("B8 + BF16 4/4 -> DEPLOY-BF16",
              d, arm_full("B8") + arm_full("BF16"), "DEPLOY-BF16")
        # 3/4 cached at 16, 4/4 at 24
        r16 = arm_full("BF16")
        r16 = [r for r in r16 if not (r.get("rec") == "soak-row" and r.get("stage") == "repeat"
                                      and r.get("key") == "s4")]
        r16.append(row("repeat", "BF16", "s4", 4094, 660))
        check("B8 + BF16 3/4 + BF24 4/4 -> DEPLOY-BF24",
              d, arm_full("B8") + r16 + arm_full("BF24"), "DEPLOY-BF24")
        # all fail: BF16 3/4, BF24 3/4, BF32 3/4
        r24 = arm_full("BF24")
        r24 = [r for r in r24 if not (r.get("rec") == "soak-row" and r.get("stage") == "repeat"
                                      and r.get("key") == "s2")]
        r24.append(row("repeat", "BF24", "s2", 4095, 660))
        r32 = arm_full("BF32")
        r32 = [r for r in r32 if not (r.get("rec") == "soak-row" and r.get("stage") == "repeat"
                                      and r.get("key") == "s4")]
        r32.append(row("repeat", "BF32", "s4", 4095, 660))
        check("B8 + BF16 3/4 + BF24 3/4 + BF32 3/4 -> KEEP-B",
              d, arm_full("B8") + r16 + r24 + r32, "KEEP-B")
        # wall too long
        rw = arm_full("BF16", wall_rep=400.0)
        check("BF16 wall 400s -> KEEP-B", d, arm_full("B8") + rw, "KEEP-B")
        # pool too big
        rp = arm_full("BF16", committed_rep=59.0)
        check("BF16 pool 59 GiB -> KEEP-B", d, arm_full("B8") + rp, "KEEP-B")
        # warm carried a full prefix -> invalid warm
        rc = arm_full("BF16", cached_warm=188413)
        check("BF16 warm carried-in full prefix -> KEEP-B", d, arm_full("B8") + rc, "KEEP-B")
        # warm with a concurrent sibling's ~4k header match -> still a valid warm
        rh = arm_full("BF16", cached_warm=4096)
        check("BF16 warm header-match (4096) -> DEPLOY-BF16", d, arm_full("B8") + rh, "DEPLOY-BF16")
        # row not ok
        ro = arm_full("BF16", ok=False)
        check("BF16 row not ok -> KEEP-B", d, arm_full("B8") + ro, "KEEP-B")
        # probe fails
        rf = arm_full("BF16")
        rf = [r for r in rf if r.get("rec") != "probe-391"] + [probe("BF16", ok=False)]
        check("BF16 probe no-391 -> KEEP-B", d, arm_full("B8") + rf, "KEEP-B")
        # serve failed
        rs = [swap("BF16", ok=False)]
        check("BF16 serve failed -> KEEP-B", d, arm_full("B8") + rs, "KEEP-B")
        # dmesg grew
        rd = arm_full("BF16")
        rd.append(snap("repeat", "BF16", 80.0, 39.3, dmesg=22))
        check("BF16 new dmesg line -> KEEP-B", d, arm_full("B8") + rd, "KEEP-B")
        # deploy ok + post (two rounds) ok -> DEPLOY-OK
        recs = arm_full("B8") + arm_full("BF16")
        recs.append({"rec": "deploy", "utc": TS, "ts": "t", "cap": 16, "ok": True,
                     "steps": [{"step": "s", "ok": True, "detail": ""}]})
        recs += [row("post-warm", "BF16", k, 0, 900) for k in KEYS]
        recs.append(snap("post-warm", "BF16", 950.0, 34.7))
        recs += [row("post-repeat", "BF16", k, 188413, 11) for k in KEYS]
        recs.append(snap("post-repeat", "BF16", 75.0, 39.3))
        check("deploy ok + post 4/4 -> DEPLOY-OK", d, recs, "DEPLOY-OK")
        # deploy ok + post-repeat 3/4 -> ROLLBACK
        recs2 = arm_full("B8") + arm_full("BF16")
        recs2.append({"rec": "deploy", "utc": TS, "ts": "t", "cap": 16, "ok": True,
                      "steps": [{"step": "s", "ok": True, "detail": ""}]})
        recs2 += [row("post-warm", "BF16", k, 0, 900) for k in KEYS]
        recs2.append(snap("post-warm", "BF16", 950.0, 34.7))
        recs2 += [row("post-repeat", "BF16", k, 188413 if k != "s3" else 4094,
                      11 if k != "s3" else 660) for k in KEYS]
        recs2.append(snap("post-repeat", "BF16", 700.0, 39.3))
        check("deploy ok + post-repeat 3/4 -> ROLLBACK", d, recs2, "ROLLBACK")
        # deploy ok + post-warm invalid (carried-in full prefix) -> ROLLBACK
        recs3 = arm_full("B8") + arm_full("BF16")
        recs3.append({"rec": "deploy", "utc": TS, "ts": "t", "cap": 16, "ok": True,
                      "steps": [{"step": "s", "ok": True, "detail": ""}]})
        recs3 += [row("post-warm", "BF16", k, 188413, 11) for k in KEYS]
        recs3.append(snap("post-warm", "BF16", 90.0, 39.3))
        recs3 += [row("post-repeat", "BF16", k, 188413, 11) for k in KEYS]
        recs3.append(snap("post-repeat", "BF16", 75.0, 39.3))
        check("deploy ok + post-warm invalid -> ROLLBACK", d, recs3, "ROLLBACK")
        print("gate_test: %d/%d scenarios pass" % (CASES, CASES))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
