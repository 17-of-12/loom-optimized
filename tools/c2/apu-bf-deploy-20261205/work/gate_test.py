#!/usr/bin/env python3
"""Synthetic gate test: exercises gate.py's verdict ladder without touching the box.
Builds data/ in a temp window dir from scenario recipes and prints GATE.txt line 1.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(HERE)  # the window dir
OUT = "/tmp/gatecases"
os.makedirs(OUT, exist_ok=True)

ANCHOR = "2026-12-05T15:00:00Z"
SHAS = {"2k": "2b913043304eb4539e9e9d61c010c567f54d371918a660476f17f740a6407a6e",
        "32k": "50824122cd9e80d7c3a6579124cedde5bbd7583826519dcc84fe2ca798b6cdc2"}
REFWS = {"2k": "ref2kws", "32k": "ref32kws"}
GIB = 1024 ** 3
TS = "2026-12-06T01:0%d:00Z"


def fresh(name):
    d = os.path.join(OUT, name)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, "data"))
    for f in ("plan.json", "gate.py", "commonbd.py"):
        shutil.copy(os.path.join(SRC, f), d)
    json.dump({"precommit_committed_utc": ANCHOR, "precommit": "f" * 40,
               "recorded_utc": ANCHOR}, open(os.path.join(d, "data", "plan_commit.json"), "w"))
    json.dump({"utc": TS % 0, "epoch": 0, "dmesg": {"count": 21}},
              open(os.path.join(d, "data", "baseline.json"), "w"))
    return d


def recs(d):
    out = []
    plan = json.load(open(os.path.join(SRC, "plan.json")))
    # rounds: positions 1..5, arms B then BF
    ttfts = {  # (arm, pos) -> ms
        ("B", 1): 41000, ("BF", 1): 35000,
        ("B", 2): 40500, ("BF", 2): 34400,
        ("B", 3): 40000, ("BF", 3): 34000,   # ratio .85
        ("B", 4): 39500, ("BF", 4): 33625,   # ratio .85127
        ("B", 5): 39000, ("BF", 5): 32130,   # ratio .82385
    }
    for pos in range(1, 6):
        for arm in ("B", "BF"):
            t = ttfts[(arm, pos)]
            out.append({"rec": "round", "arm": arm, "position": pos, "graded": pos >= 3,
                        "ok": True, "finish_reason": "stop", "prompt_tokens": 125996,
                        "cached_tokens": 0, "ttft_ms": t, "completion_tokens": 4,
                        "utc": TS % pos})
    # content: 12 checks, all matching the reference (default)
    for pos in (3, 4, 5):
        for arm in ("B", "BF"):
            for depth in ("2k", "32k"):
                out.append({"rec": "content", "arm": arm, "position": pos, "depth": depth,
                            "ok": True, "finish_reason": "stop", "max_tokens": 1024,
                            "prompt_sha256": SHAS[depth], "content_sha_ws": REFWS[depth],
                            "prompt_tokens": 1990 if depth == "2k" else 32765,
                            "cached_tokens": 0, "completion_tokens": 100,
                            "utc": TS % pos})
    return out


def write(d, records, ref=True, extra=None):
    with open(os.path.join(d, "data", "records.jsonl"), "a") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
    if extra:
        for r in extra:
            fh.write(json.dumps(r) + "\n")
    if ref:
        json.dump({"utc": TS % 2, "arm": "B", "ok": True,
                   "depths": {dep: {"content_sha_ws": REFWS[dep], "finish_reason": "stop",
                                    "completion_tokens": 100,
                                    "prompt_tokens": 1990 if dep == "2k" else 32765}
                              for dep in ("2k", "32k")}},
                  open(os.path.join(d, "data", "refcontent.json"), "w"))


def run(d):
    r = subprocess.run([sys.executable, "gate.py"], cwd=d, capture_output=True, text=True)
    first = ""
    gp = os.path.join(d, "data", "GATE.txt")
    if os.path.exists(gp):
        first = open(gp).readline().strip()
    if r.returncode != 0:
        return "CRASH: " + r.stderr.strip()[-400:]
    return first


def deploy_record(ok=True):
    steps = [{"step": s, "ok": ok} for s in
             ("preflight-prod-sha", "backup-verify", "stage-new-verify", "mv-atomic",
              "restart-serve", "wait-ready", "restart-guard", "verify")]
    return {"rec": "deploy", "utc": TS % 8, "ok": ok, "backup": "/x/llm.loom.pre-bfdeploy.1",
            "sidecar": "/x/llm.loom.pre-bfdeploy.1.sha256", "steps": steps,
            "error": None if ok else "FATAL: registration not ready"}


def soak_records(charge_gib=34.7, r1_ok=True, probe_ok=True, wall=250.0):
    recs = []
    for stage, cached, ttft in (("warm", 0, 300000), ("r1", 191000, 90000), ("r2", 191000, 95000)):
        for i, key in enumerate("abcd"):
            ok = r1_ok or stage != "r1"
            recs.append({"rec": "soak-row", "stage": stage, "arm": "BF", "key": key,
                         "ok": ok, "finish_reason": "stop" if ok else None,
                         "prompt_tokens": 191996, "cached_tokens": cached,
                         "ttft_ms": ttft, "completion_tokens": 200,
                         "content_sha256": "c%s" % key,
                         "wall_ms": ttft + 100000, "utc": TS % 9})
        pool = {"committed_bytes": int(charge_gib * GIB), "cached_bytes": 0,
                "peak_bytes": int(52 * GIB), "limit_bytes": 64 * GIB}
        recs.append({"rec": "soak-snap", "stage": stage, "arm": "BF", "utc": TS % 9,
                     "wall_s": wall, "registration": "ready", "compile_errors": 0,
                     "pool": pool, "dmesg": {"count": 21}})
    recs.append({"rec": "probe-391", "stage": "after-r2", "utc": TS % 9,
                 "content": "391", "has_391": probe_ok})
    return recs


cases = []

# a) no records at all
d = fresh("a_empty")
write(d, [], ref=True)
cases.append(("a_empty (no rounds)", run(d), "AWAITING-MEASURE"))

# b) 3 valid pairs median 0.85 + content PASS
d = fresh("b_pass")
write(d, recs(d))
cases.append(("b_pass (median .85, content ok)", run(d), "MEASURE-PASS-DEPLOY"))

# c) b + deploy ok, no soak
d = fresh("c_deployed")
write(d, recs(d) + [deploy_record(True)])
cases.append(("c_deployed (deploy ok, no soak)", run(d), "DEPLOYED-AWAITING-SOAK"))

# d) c + soak keep
d = fresh("d_keep")
write(d, recs(d) + [deploy_record(True)] + soak_records())
cases.append(("d_keep (soak clean)", run(d), "KEEP"))

# e) d but charge 40 GiB
d = fresh("e_charge")
write(d, recs(d) + [deploy_record(True)] + soak_records(charge_gib=40.0))
cases.append(("e_charge (40 GiB out of bar)", run(d), "ROLLBACK"))

# f) median ratio 0.9 (BF slower)
d = fresh("f_slow")
rs = recs(d)
for r in rs:
    if r.get("rec") == "round" and r["arm"] == "BF" and r["position"] >= 3:
        r["ttft_ms"] = int(r["ttft_ms"] * 1.08)
write(d, rs)
cases.append(("f_slow (median ~.92)", run(d), "NO-DEPLOY"))

# g) one content divergence (BF 32k pos4)
d = fresh("g_content")
rs = recs(d)
for r in rs:
    if r.get("rec") == "content" and r["arm"] == "BF" and r["position"] == 4 and r["depth"] == "32k":
        r["content_sha_ws"] = "diverged!"
write(d, rs)
cases.append(("g_content (BF 32k pos4 diverges)", run(d), "NO-DEPLOY"))

# h) only 2 valid pairs (pos5 B row fails)
d = fresh("h_insufficient")
rs = recs(d)
for r in rs:
    if r.get("rec") == "round" and r["arm"] == "B" and r["position"] == 5:
        r["ok"] = False
        r["ttft_ms"] = None
        r["finish_reason"] = None
write(d, rs)
cases.append(("h_insufficient (n=2)", run(d), "NO-DEPLOY"))

# i) deploy failed
d = fresh("i_deployfail")
write(d, recs(d) + [deploy_record(False)])
cases.append(("i_deployfail", run(d), "ROLLBACK"))

# j) precommit offender (a round before the anchor)
d = fresh("j_offender")
rs = recs(d)
rs[0]["utc"] = "2026-12-05T14:00:00Z"
write(d, rs)
out = run(d)
cases.append(("j_offender (round predates anchor)", out, "NO-DEPLOY"))

# k) no reference capture (refcontent.json absent) — must not crash, content INSUFFICIENT
d = fresh("k_noref")
with open(os.path.join(d, "data", "records.jsonl"), "a") as fh:
    for r in recs(d):
        fh.write(json.dumps(r) + "\n")
cases.append(("k_noref (no refcontent.json)", run(d), "NO-DEPLOY"))

ok = True
for name, got, want in cases:
    good = (want in got)
    ok &= good
    print("%-45s %-55s want~%-20s %s" % (name, got[:55], want, "PASS" if good else "*** MISMATCH ***"))
print()
print("ALL CASES PASS" if ok else "SOME CASES FAILED")
sys.exit(0 if ok else 1)
