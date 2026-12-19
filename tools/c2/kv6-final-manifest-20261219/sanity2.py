#!/usr/bin/env python3
"""Independent sanity re-runs for the campaigns added since kv6-l1-audit-20261219.

Same method as the baseline audit's sanity.py: re-run each campaign's OWN
comparator, unmodified, against a hardlink-staged copy of its run directory with
one deliberately corrupted expectation, and re-verify the original artifact's
sha256 afterwards so nothing outside this campaign is touched.

Probes per comparator:
  baseline  unmodified run dir            -> must reproduce the campaign verdict
  nan       one ACTIVE expected cell = NaN  -> a comparator that still PASSes has no
                                              non-finite guard on the expected side
  mag       one ACTIVE expected cell +1.0   -> must FAIL (not blind to everything)

Also:
  * negative-control evidence re-read from the control ARTIFACTS (not the driver's
    summary): each case must carry a real value/tolerance failure (n_over>0 or a
    nonzero mismatch count) and not merely a non-zero exit code
  * the three-way arena identity asserted by kv6-chain-writer-q1
    (writer arena file == q1 spec arena == q1 run arena)

Usage: python3 sanity2.py [--json records/sanity2.json]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import numpy as np

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
SENT32 = np.uint32(0x5A5A5A5A)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def stage(name, camp, src, sub):
    dst = os.path.join(WORK, name, "runs")
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    # real copy, NOT `cp -al`: a comparator that opens its output JSON inside the
    # staged run dir for writing would otherwise rewrite the campaign's own file
    # through the shared inode (this happened once, see records/scope-check.json).
    subprocess.run(["cp", "-r", os.path.join(C2, camp, src), dst], check=True)
    return os.path.join(dst, sub)


def rewrite_npz(path, mutate):
    z = np.load(path)
    data = {k: z[k] for k in z.files}
    mutate(data)
    tmp = path + ".tmp.npz"
    np.savez(tmp, **data)
    os.replace(tmp, path)


def rewrite_npy(path, mutate):
    a = np.load(path)
    out = mutate(a.copy())
    tmp = path + ".tmp.npy"
    np.save(tmp, out)
    os.replace(tmp, path)


def run(cmd, timeout=900):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def read_json(p):
    try:
        return json.load(open(p))
    except Exception:
        return None


def verdict_of(j):
    if not isinstance(j, dict):
        return None
    for k in ("oracle_verdict", "verdict"):
        if isinstance(j.get(k), str):
            return j[k]
    if isinstance(j.get("PASS"), bool):
        return "PASS" if j["PASS"] else "FAIL"
    return None


def n_over_of(j):
    if not isinstance(j, dict):
        return None
    for k in ("n_over_total", "n_over"):
        if isinstance(j.get(k), int):
            return j[k]
    oc = j.get("oracle_cmp")
    if isinstance(oc, dict):
        vals = [v.get("n_over") for v in oc.values() if isinstance(v, dict)]
        vals = [v for v in vals if isinstance(v, int)]
        if vals:
            return sum(vals)
    if isinstance(j.get("per_span"), list):
        return sum(v.get(n, 0) for v in j["per_span"] for n in ("pm", "pl", "po")
                   if isinstance(v.get(n), dict))
    return None


# ------------------------------------------------------------------ probes
def far_active_index(rundir):
    """One ACTIVE (token, head, split) cell of expected_att: the first non-poison."""
    a = np.load(os.path.join(rundir, "expected_att.npy"))
    cov = np.load(os.path.join(rundir, "expected_cov.npy"))
    idx = np.argwhere(cov)
    return a, tuple(idx[0]) if len(idx) else None


def probe_far(rundir, mutate=None):
    exp = os.path.join(rundir, "expected_att.npy")
    before = sha256(exp)
    a, idx = far_active_index(rundir)
    if mutate:
        def m(x):
            x[idx] = mutate(x[idx])
        rewrite_npy(exp, m)
    out = os.path.join(rundir, "cmp.json")
    rc, log = run([sys.executable, os.path.join(C2, "kv6-reader-far-fix-20261219/compare_far.py"),
                   rundir])
    return {"rc": rc, "expected_sha_before": before, "expected_sha_after": sha256(exp),
            "log_tail": log.strip().splitlines()[-2:] if log.strip() else []}


def probe_v2(rundir, mutate=None):
    exp = os.path.join(rundir, "expected.npz")
    before = sha256(exp)
    if mutate:
        rewrite_npz(exp, mutate)
    out = os.path.join(rundir, "cmp.json")
    if os.path.exists(out):
        os.remove(out)
    rc, log = run([sys.executable,
                   os.path.join(C2, "kv6-reader-dspfull-v2-20261219/compare_v2.py"),
                   rundir, "--json", out])
    j = read_json(out)
    return {"rc": rc, "verdict": verdict_of(j), "n_over": n_over_of(j),
            "expected_sha_before": before, "expected_sha_after": sha256(exp),
            "log_tail": log.strip().splitlines()[-2:] if log.strip() else []}


def probe_q2q4(rundir, mutate=None):
    exp = os.path.join(rundir, "expected.npz")
    before = sha256(exp)
    if mutate:
        rewrite_npz(exp, mutate)
    rc, log = run([sys.executable,
                   os.path.join(C2, "kv6-reader-q2q4-oracle-20261219/"
                                     "compare_q2q4_6bit.py"), "arm", rundir])
    return {"rc": rc, "expected_sha_before": before, "expected_sha_after": sha256(exp),
            "log_tail": log.strip().splitlines()[-2:] if log.strip() else []}


def probe_combine(rundir, mutate=None):
    exp = os.path.join(rundir, "expected.npz")
    before = sha256(exp)
    if mutate:
        rewrite_npz(exp, mutate)
    out = os.path.join(rundir, "cmp.json")
    if os.path.exists(out):
        os.remove(out)
    rc, log = run([sys.executable,
                   os.path.join(C2, "kv6-reader-farzero-combine-20261219/l1/combine/"
                                     "compare_combine.py"), rundir, "--json", out])
    j = read_json(out)
    return {"rc": rc, "verdict": verdict_of(j), "n_over": n_over_of(j),
            "expected_sha_before": before, "expected_sha_after": sha256(exp),
            "log_tail": log.strip().splitlines()[-2:] if log.strip() else []}


def nan_far(x):
    return np.float32(np.nan)


def mag_far(x):
    return np.float32(x) + np.float32(1.0)


def npz_nan_first_active(data):
    """pick an active (non-sentinel, non-(-3.4e38)) cell of pm and set it NaN."""
    pm = data["pm"].copy()
    flat = pm.reshape(-1)
    for i in range(flat.size):
        v = flat[i]
        if np.isfinite(v) and v != np.float32(-3.40282347e38) and v != np.float32(0.0):
            pm.reshape(-1)[i] = np.nan
            data["pm"] = pm
            return ("pm", int(i))
    raise SystemExit("no active pm cell found")


def npz_mag_first_active(data):
    pm = data["pm"].copy()
    flat = pm.reshape(-1)
    for i in range(flat.size):
        v = flat[i]
        if np.isfinite(v) and v != np.float32(-3.40282347e38) and v != np.float32(0.0):
            pm.reshape(-1)[i] = np.float32(v + 1.0)
            data["pm"] = pm
            return ("pm", int(i))
    raise SystemExit("no active pm cell found")


def combine_nan(data):
    k = "out" if "out" in data else list(data)[0]
    a = data[k].copy()
    flat = a.reshape(-1)
    for i in range(flat.size):
        if np.isfinite(flat[i]) and flat[i] != 0:
            a.reshape(-1)[i] = np.nan
            data[k] = a
            return (k, int(i))
    raise SystemExit("no active cell in " + k)


def combine_mag(data):
    k = "out" if "out" in data else list(data)[0]
    a = data[k].copy()
    flat = a.reshape(-1)
    for i in range(flat.size):
        if np.isfinite(flat[i]) and flat[i] != 0:
            a.reshape(-1)[i] = np.float32(flat[i] + 1.0)
            data[k] = a
            return (k, int(i))
    raise SystemExit("no active cell in " + k)


CASES = [
    dict(name="farfix", comparator="kv6-reader-far-fix-20261219/compare_far.py",
         camp="kv6-reader-far-fix-20261219", src="runs", sub="base",
         probe=probe_far, nan=nan_far, mag=mag_far),
    dict(name="dspfull_v2", comparator="kv6-reader-dspfull-v2-20261219/compare_v2.py",
         camp="kv6-reader-dspfull-v2-20261219", src="runs", sub="r1",
         probe=probe_v2, nan=lambda d: npz_nan_first_active(d),
         mag=lambda d: npz_mag_first_active(d)),
    dict(name="q2q4_oracle", comparator="kv6-reader-q2q4-oracle-20261219/compare_q2q4_6bit.py",
         camp="kv6-reader-q2q4-oracle-20261219", src="runs", sub="q2_base",
         probe=probe_q2q4, nan=lambda d: npz_nan_first_active(d),
         mag=lambda d: npz_mag_first_active(d)),
    dict(name="combine_listed", comparator="kv6-reader-farzero-combine-20261219/l1/combine/"
                                          "compare_combine.py",
         camp="kv6-reader-farzero-combine-20261219", src="runs", sub="cb1",
         probe=probe_combine, nan=combine_nan, mag=combine_mag),
]


# ------------------------------------------------- negative-control evidence
def neg_farfix():
    p = os.path.join(C2, "kv6-reader-far-fix-20261219/logs/neg_controls.json")
    d = json.load(open(p))
    cases = d.get("cases", [])
    rows = []
    for c in cases:
        rows.append({"case": c.get("name") or c.get("control"),
                     "rc": c.get("rc"), "verdict": c.get("verdict"),
                     "n_over": c.get("n_over"), "max_abs": c.get("max_abs_delta")})
    return {"record": "logs/neg_controls.json", "sha256": sha256(p),
            "n": len(rows), "all_failed_as_designed": d.get("all_failed_as_designed"),
            "cases": rows}


def neg_generic(rel, key="controls"):
    p = os.path.join(C2, rel)
    if not os.path.exists(p):
        return None
    d = json.load(open(p))
    rows = []
    items = d.get(key) or d
    if isinstance(items, dict):
        for k, v in items.items():
            if isinstance(v, dict):
                rows.append({"case": k, "rc": v.get("rc", v.get("compare_rc")),
                             "verdict": v.get("verdict"),
                             "n_over": v.get("n_over", v.get("n_over_total"))})
    elif isinstance(items, list):
        for c in items:
            rows.append({"case": c.get("name") or c.get("control"),
                         "rc": c.get("rc"), "verdict": c.get("verdict"),
                         "n_over": c.get("n_over")})
    value_evidence = sum(1 for r in rows
                         if isinstance(r["n_over"], int) and r["n_over"] > 0)
    return {"record": rel, "sha256": sha256(p), "n": len(rows),
            "n_with_n_over_gt0": value_evidence,
            "declared_all_failed": d.get("all_failed_as_designed") if isinstance(d, dict) else None,
            "cases": rows}


def _value_evidence(j):
    """A numeric measure that the control's FAIL came from values, not a crash."""
    if not isinstance(j, dict):
        return None, None
    n_over = n_over_of(j)
    if n_over is None:
        md = j.get("max_deltas")
        if isinstance(md, dict):
            vals = [v.get("n_over") for v in md.values() if isinstance(v, dict)]
            vals = [v for v in vals if isinstance(v, int)]
            if vals:
                n_over = sum(vals)
    if n_over is None and isinstance(j.get("mismatch_cells"), int):
        n_over = j["mismatch_cells"]
    if n_over is None and isinstance(j.get("mismatches"), int):
        n_over = j["mismatches"]
    return n_over, verdict_of(j)


def neg_controls_all():
    out = {}
    # 1. far-fix: 18 cases, each with an embedded compare block
    p = os.path.join(C2, "kv6-reader-far-fix-20261219/logs/neg_controls.json")
    d = json.load(open(p))
    rows, withval = [], 0
    for c in d.get("cases", []):
        n_over, ver = _value_evidence(c.get("compare") or c)
        ok = isinstance(n_over, int) and n_over > 0
        withval += ok
        rows.append({"case": c.get("case"), "rc": c.get("compare_rc", c.get("rc")),
                     "verdict": c.get("verdict") or ver, "n_over": n_over,
                     "value_evidence": ok})
    out["kv6-reader-far-fix-20261219"] = {
        "record": "logs/neg_controls.json", "sha256": sha256(p), "n": len(rows),
        "n_with_value_evidence": withval,
        "declared_all_failed": d.get("all_failed_as_designed"), "cases": rows}

    # 2. campaigns that keep one compare.json per control directory
    for camp in ("kv6-reader-dspfull-v2-20261219", "kv6-reader-q2q4-oracle-20261219",
                 "kv6-reader-farzero-combine-20261219"):
        runs = os.path.join(C2, camp, "runs")
        rows, withval, crash_only = [], 0, []
        for fn in sorted(os.listdir(runs)):
            if not fn.startswith("neg_"):
                continue
            dpath = os.path.join(runs, fn)
            if not os.path.isdir(dpath):
                continue
            cj = None
            for cand in ("compare.json", "cmp.json"):
                q = os.path.join(dpath, cand)
                if os.path.exists(q):
                    cj = read_json(q)
                    break
            n_over, ver = _value_evidence(cj)
            recomputed = False
            if cj is None:
                # the campaign kept no compare.json for this control: re-derive the
                # value evidence here from the staged expected.npz vs the clean outputs
                rc, log = run([sys.executable,
                               os.path.join(C2, camp, "compare_q2q4_6bit.py"),
                               "arm", dpath], timeout=300)
                m = re.search(r"n_over (\d+)", log)
                n_over = int(m.group(1)) if m else None
                ver = "FAIL" if rc == 1 else ("PASS" if rc == 0 else None)
                recomputed = True
            ok = isinstance(n_over, int) and n_over > 0
            withval += ok
            if ver == "FAIL" and not ok:
                crash_only.append(fn)
            rows.append({"case": fn, "compare_json": bool(cj), "recomputed_here": recomputed,
                         "verdict": ver, "n_over": n_over, "value_evidence": ok})
        out[camp] = {"n": len(rows), "n_with_value_evidence": withval,
                     "fail_without_value_evidence": crash_only, "cases": rows}

    # 3. chain-writer-q1: max_deltas per arm in the record, plus per-control compare.json
    p = os.path.join(C2, "kv6-chain-writer-q1-20261219/records/neg-controls-q1.json")
    d = json.load(open(p))
    rows, withval = [], 0
    for cname, c in (d.get("controls") or {}).items():
        n_over, ver = _value_evidence(c)
        ok = isinstance(n_over, int) and n_over > 0
        withval += ok
        rows.append({"case": cname, "rc": c.get("compare_rc"),
                     "verdict": c.get("verdict"), "n_over": n_over,
                     "value_evidence": ok})
    extras = d.get("extras") or {}
    out["kv6-chain-writer-q1-20261219"] = {
        "record": "records/neg-controls-q1.json", "sha256": sha256(p),
        "n": len(rows), "n_with_value_evidence": withval,
        "declared_all_failed": d.get("all_failed_as_designed"),
        "extras_not_counted": sorted(extras) if isinstance(extras, dict) else extras,
        "cases": rows}
    return out


def arena_identity():
    """kv6-chain-writer-q1: writer arena file == q1 spec arena == q1 run arena."""
    rows = []
    for arm in ("S1_A5", "S1_5A", "P1_A5", "P1_5A"):
        base = os.path.join(C2, "kv6-chain-writer-q1-20261219")
        paths = [f"work/fixtures/{arm}/arena.out.raw", f"work/q1runs/{arm}/arena.raw"]
        shas = {}
        for rel in paths:
            p = os.path.join(base, rel)
            if os.path.exists(p):
                shas[rel] = sha256(p)
        spec = os.path.join(base, f"records/q1run-spec-{arm}.json")
        rec = os.path.join(base, f"records/q1-{arm}.json")
        spec_arena = rec_arena = None
        if os.path.exists(spec):
            spec_arena = json.load(open(spec)).get("arena_sha256")
        if os.path.exists(rec):
            j = json.load(open(rec))
            rec_arena = j.get("arena_sha256") or j.get("arena")
        vals = list(shas.values()) + [v for v in (spec_arena, rec_arena) if v]
        rows.append({"arm": arm, "file_shas": shas, "spec_arena_sha256": spec_arena,
                     "q1_record_arena_sha256": rec_arena,
                     "n_distinct": len(set(vals)),
                     "identical": len(set(vals)) == 1})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(HERE, "records/sanity2.json"))
    a = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)

    out = {"campaign": "kv6-final-manifest-20261219",
           "task": "comparator NaN-guard probes, negative-control evidence and arena "
                   "identity for the campaigns added since kv6-l1-audit-20261219",
           "date": "2026-12-19",
           "tool_sha256": sha256(os.path.abspath(__file__)),
           "cases": {}}

    for case in CASES:
        rows = {}
        # baseline
        rd = stage(case["name"], case["camp"], case["src"], case["sub"])
        rows["baseline"] = case["probe"](rd)
        # NaN expectation
        rd = stage(case["name"], case["camp"], case["src"], case["sub"])
        try:
            rows["nan"] = case["probe"](rd, case["nan"])
        except SystemExit as e:
            rows["nan"] = {"error": str(e)}
        # +1.0 expectation
        rd = stage(case["name"], case["camp"], case["src"], case["sub"])
        try:
            rows["mag"] = case["probe"](rd, case["mag"])
        except SystemExit as e:
            rows["mag"] = {"error": str(e)}
        rows["blind_to_nan_expected"] = (rows["baseline"].get("rc") == 0
                                         and rows["nan"].get("rc") == 0)
        rows["discriminates_magnitude"] = rows["mag"].get("rc") not in (0, None)
        # originals untouched
        untouched = True
        for sub in (case["src"],):
            for dirpath, _, filenames in os.walk(os.path.join(C2, case["camp"], sub)):
                for fn in filenames:
                    if fn in ("expected.npz", "expected_att.npy"):
                        orig = os.path.join(dirpath, fn)
                        if sha256(orig) not in (rows["baseline"].get("expected_sha_before"),
                                               rows["nan"].get("expected_sha_before"),
                                               rows["mag"].get("expected_sha_before")):
                            untouched = False
        rows["originals_untouched"] = untouched
        out["cases"][case["name"]] = {"campaign": case["camp"],
                                      "comparator": case["comparator"], **rows}
        print("%-14s baseline rc=%s  nan rc=%s  mag rc=%s  blind_to_nan=%s  "
              "mag_discriminates=%s"
              % (case["name"], rows["baseline"].get("rc"), rows["nan"].get("rc"),
                 rows["mag"].get("rc"), rows["blind_to_nan_expected"],
                 rows["discriminates_magnitude"]))

    out["negative_controls"] = neg_controls_all()
    for camp, v in out["negative_controls"].items():
        print("neg-controls %-34s n=%s with_value_evidence=%s%s" %
              (camp, v.get("n"), v.get("n_with_value_evidence"),
               "" if not v.get("fail_without_value_evidence")
               else " crash-only=%s" % v["fail_without_value_evidence"]))
    out["arena_identity"] = arena_identity()
    for r in out["arena_identity"]:
        print("arena identity %-6s identical=%s distinct=%d" %
              (r["arm"], r["identical"], r["n_distinct"]))

    with open(a.json, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print("-> " + a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())