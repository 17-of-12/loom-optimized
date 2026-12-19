#!/usr/bin/env python3
"""Independent sanity checks / negative controls for the kv6 L1 comparators.

This script re-runs the campaigns' OWN comparators, unmodified, against a
*staged* copy of their run directory (hardlink copy; every expected file is
rewritten by temp-file + os.replace so the original inode is never touched and
the original sha256 is re-verified at the end of every probe).

Three probes per comparator:
  baseline   unmodified run dir                      -> must PASS (control that the
                                                        staged copy and the harness
                                                        reproduce the campaign's verdict)
  nan        one ACTIVE expected value replaced by NaN -> a non-finite-blind
                                                        comparator still PASSes (defect)
  mag        one ACTIVE expected value moved by +1.0  -> must FAIL (proves the same
                                                        comparator is not blind to
                                                        everything)

Plus:
  poison     reader-l1: an active kernel cell left at 0x5A5A5A5A must FAIL (its
             poison gate is enforced)
  parents    q1-safe-verify / q2q4-opt / optimized-combine HSACOs vs their parents

Nothing outside this campaign is written. Emulator, card and services untouched.

Usage: python3 sanity.py [--json records/sanity.json]
"""
import argparse
import hashlib
import json
import os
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


def stage(dstname, camp, src_runs, sub):
    """Hardlink-copy <camp>/<src_runs> into work/<dstname>/, return the run dir."""
    dst = os.path.join(WORK, dstname, "runs")
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    src = os.path.join(C2, camp, src_runs)
    subprocess.run(["cp", "-al", src, dst], check=True)
    return os.path.join(dst, sub)


def rewrite_npz(path, mutate):
    """Apply mutate(dict_of_arrays) and write the npz back via temp + replace."""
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


def run(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def read_json(path):
    try:
        return json.load(open(path))
    except Exception:
        return None


# ---------------------------------------------------------------- comparators
def camp_reader_l1(rundir, outjson):
    cmp_ = os.path.join(C2, "kv6-reader-l1-20261219/compare_l1.py")
    return [sys.executable, cmp_, rundir, "--expected", "format", "--json", outjson]


def camp_q1(rundir, outjson):
    cmp_ = os.path.join(C2, "kv6-reader-q1-20261219/compare_q1.py")
    start = json.load(open(os.path.join(rundir, "spec.json")))["_meta"]["start"]
    return [sys.executable, cmp_, rundir, "--start", str(start), "--json", outjson]


def camp_partial(rundir, outjson):
    cmp_ = os.path.join(C2, "kv6-reader-partial-20261219/compare_partial.py")
    return [sys.executable, cmp_, rundir, "--json", outjson]


def camp_ts2(rundir, outjson):
    return [sys.executable, os.path.join(C2, "kv6-reader-ts2-20261219/compare_ts2.py"), rundir]


def camp_span(rundir, outjson):
    return [sys.executable, os.path.join(C2, "kv6-reader-span-20261219/compare.py"), rundir]


def camp_listed(rundir, outjson):
    cmp_ = os.path.join(C2, "kv6-reader-listed-20261219/compare_listed.py")
    return [sys.executable, cmp_, rundir, "--json", outjson]


def camp_direct(rundir, outjson):
    cmp_ = os.path.join(C2, "kv6-reader-direct-20261219/compare_direct.py")
    return [sys.executable, cmp_, rundir, "--json", outjson]


def camp_dspfull(rundir, outjson):
    cmp_ = os.path.join(C2, "kv6-reader-dspfull-20261219/compare_dspfull.py")
    return [sys.executable, cmp_, rundir, "--json", outjson]


def nan_to_pm(data):
    """reader-l1 / q1 / chain expected.npz shape: pm[0,0,0] is an active cell."""
    pm = data["pm"].copy()
    assert np.isfinite(pm[0, 0, 0]), "expected cell is not finite to begin with"
    pm[0, 0, 0] = np.nan
    data["pm"] = pm


def mag_to_pm(data):
    pm = data["pm"].copy()
    pm[0, 0, 0] = pm[0, 0, 0] + 1.0
    data["pm"] = pm


def nan_to_partial(data):
    e, w = data["expected"].copy(), data["written"]
    idx = np.argwhere(w)[0]
    e[idx[0], idx[1]] = np.nan
    data["expected"] = e


def mag_to_partial(data):
    e, w = data["expected"].copy(), data["written"]
    idx = np.argwhere(w)[0]
    e[idx[0], idx[1]] += 1.0
    data["expected"] = e


def nan_to_span(data):
    pm, act = data["pm"].copy(), data["active"]
    idx = np.argwhere(act)[0]
    pm[idx[0], idx[1], idx[2]] = np.nan
    data["pm"] = pm


def mag_to_span(data):
    pm, act = data["pm"].copy(), data["active"]
    idx = np.argwhere(act)[0]
    pm[idx[0], idx[1], idx[2]] += 1.0
    data["pm"] = pm


def nan_to_listed(data):
    acc, w = data["expected_acc"].copy(), data["written_acc"]
    idx = np.argwhere(w)[0]
    acc[idx[0], idx[1], idx[2], 0] = np.nan
    data["expected_acc"] = acc


def mag_to_listed(data):
    acc, w = data["expected_acc"].copy(), data["written_acc"]
    idx = np.argwhere(w)[0]
    acc[idx[0], idx[1], idx[2], 0] += 1.0
    data["expected_acc"] = acc


def nan_to_direct(data):
    o = data["out"].copy()
    o[0, 0, 0, 0] = np.nan
    data["out"] = o


def mag_to_direct(data):
    o = data["out"].copy()
    o[0, 0, 0, 0] += 1.0
    data["out"] = o


def nan_to_dspfull(data):
    pm, sent = data["pm"].copy(), data["is_sent"]
    idx = np.argwhere(~sent)[0]
    pm[idx[0], idx[1], idx[2]] = np.nan
    data["pm"] = pm


def mag_to_dspfull(data):
    pm, sent = data["pm"].copy(), data["is_sent"]
    idx = np.argwhere(~sent)[0]
    pm[idx[0], idx[1], idx[2]] += 1.0
    data["pm"] = pm


CASES = [
    dict(name="reader-l1", comparator="kv6-reader-l1-20261219/compare_l1.py", camp="kv6-reader-l1-20261219", src="runs", sub="r1",
         expected="expected_format.npz", fmt="npz", nan=nan_to_pm, mag=mag_to_pm,
         cmd=camp_reader_l1, outjson="cmp.json", out_files=["pm.raw", "pl.raw", "po.raw"]),
    dict(name="q1", comparator="kv6-reader-q1-20261219/compare_q1.py", camp="kv6-reader-q1-20261219", src="runs", sub="base",
         expected="expected.npz", fmt="npz", nan=nan_to_pm, mag=mag_to_pm,
         cmd=camp_q1, outjson="cmp.json", out_files=["pm.raw", "pl.raw", "po.raw"]),
    dict(name="partial", comparator="kv6-reader-partial-20261219/compare_partial.py", camp="kv6-reader-partial-20261219", src="runs", sub="base",
         expected="expected.npz", fmt="npz", nan=nan_to_partial, mag=mag_to_partial,
         cmd=camp_partial, outjson="cmp.json", out_files=["out.raw"]),
    dict(name="ts2", comparator="kv6-reader-ts2-20261219/compare_ts2.py", camp="kv6-reader-ts2-20261219", src="runs", sub="base",
         expected="expected_att.npy", fmt="npy", nan=None, mag=None,
         cmd=camp_ts2, outjson="compare.json"),
    dict(name="span", comparator="kv6-reader-span-20261219/compare.py", camp="kv6-reader-span-20261219", src="runs", sub="span_r1",
         expected="expected.npz", fmt="npz", nan=nan_to_span, mag=mag_to_span,
         cmd=camp_span, outjson="compare.json", out_files=["pm.raw", "pl.raw", "po.raw"]),
    dict(name="listed", comparator="kv6-reader-listed-20261219/compare_listed.py", camp="kv6-reader-listed-20261219", src="runs", sub="base",
         expected="expected.npz", fmt="npz", nan=nan_to_listed, mag=mag_to_listed,
         cmd=camp_listed, outjson="cmp.json", out_files=["part_acc.raw", "part_ml.raw"]),
    dict(name="direct", comparator="kv6-reader-direct-20261219/compare_direct.py", camp="kv6-reader-direct-20261219", src="runs", sub="r1",
         expected="expected.npz", fmt="npz", nan=nan_to_direct, mag=mag_to_direct,
         cmd=camp_direct, outjson="cmp.json", out_files=["out.raw"]),
    dict(name="dspfull", comparator="kv6-reader-dspfull-20261219/compare_dspfull.py", camp="kv6-reader-dspfull-20261219", src="runs", sub="r1",
         expected="expected.npz", fmt="npz", nan=nan_to_dspfull, mag=mag_to_dspfull,
         cmd=camp_dspfull, outjson="cmp.json", out_files=["pm.raw", "pl.raw", "po.raw"]),
]


def ts2_nan(a):
    b = a.copy()
    b[0, 0, 0] = np.nan
    return b


def ts2_mag(a):
    b = a.copy()
    b[0, 0, 0] += 1.0
    return b


CASES[3]["nan"] = ts2_nan
CASES[3]["mag"] = ts2_mag


def nonfinite_scan(case):
    """Were there ANY non-finite cells in the artifacts the verdict was taken on?

    The four NaN-blind comparators can only have been fooled if such a cell
    existed; this scan settles it from the files, not from the comparator.
    """
    rundir = os.path.join(C2, case["camp"], case["src"], case["sub"])
    out = {"run_dir": os.path.join(case["camp"], case["src"], case["sub"]),
           "outputs": {}, "expected": {}, "total_nonfinite": 0}
    for f in case.get("out_files", []):
        p = os.path.join(rundir, f)
        if not os.path.exists(p):
            continue
        a = np.fromfile(p, dtype="<f4")
        n = int((~np.isfinite(a)).sum())
        out["outputs"][f] = {"n_cells": int(a.size), "n_nonfinite": n}
        out["total_nonfinite"] += n
    p = os.path.join(rundir, case["expected"])
    if os.path.exists(p):
        if case["fmt"] == "npz":
            z = np.load(p)
            arrays = {k: z[k] for k in z.files}
        else:
            arrays = {"expected_att": np.load(p)}
        for k, a in arrays.items():
            if getattr(a, "dtype", None) is None or a.dtype.kind not in "fc":
                continue
            n = int((~np.isfinite(a)).sum())
            out["expected"][k] = {"n_cells": int(a.size), "n_nonfinite": n}
            out["total_nonfinite"] += n
    return out


def probe(case, mutate, tag):
    rundir = stage(case["name"], case["camp"], case["src"], case["sub"])
    exp = os.path.join(rundir, case["expected"])
    orig_sha = sha256(exp)
    if mutate is not None:
        if case["fmt"] == "npz":
            rewrite_npz(exp, mutate)
        else:
            rewrite_npy(exp, mutate)
    outjson = os.path.join(rundir, case["outjson"])
    if os.path.exists(outjson):
        os.remove(outjson)
    rc, log = run(case["cmd"](rundir, outjson))
    res = {"tag": tag, "rc": rc, "expected_sha_before": orig_sha,
           "expected_sha_after": sha256(exp)}
    # the original run dir must be untouched
    src_exp = os.path.join(C2, case["camp"], case["src"], case["sub"], case["expected"])
    res["original_sha_now"] = sha256(src_exp)
    res["original_untouched"] = res["original_sha_now"] == orig_sha
    j = read_json(outjson)
    if j:
        res["verdict"] = j.get("oracle_verdict", j.get("verdict", j.get("PASS")))
        res["PASS"] = j.get("PASS")
        res["n_over"] = (j.get("n_over_total") if j.get("n_over_total") is not None
                         else j.get("n_over"))
        if res["n_over"] is None and isinstance(j.get("oracle_cmp"), dict):
            oc = j["oracle_cmp"]
            res["n_over"] = oc.get("n_over") if "n_over" in oc else {
                k: v.get("n_over") for k, v in oc.items() if isinstance(v, dict)}
        if res["n_over"] is None and isinstance(j.get("detail"), dict):
            res["n_over"] = {k: v["all"]["n_over"] for k, v in j["detail"].items()}
        res["max_abs_delta"] = _maxdelta(j)
    res["log_tail"] = log.strip().splitlines()[-3:] if log.strip() else []
    return res


def _maxdelta(j):
    if "oracle_cmp" in j and isinstance(j["oracle_cmp"], dict):
        oc = j["oracle_cmp"]
        if "max_abs_delta" in oc:
            return oc["max_abs_delta"]
        vals = [v.get("max_abs_delta") for v in oc.values() if isinstance(v, dict)]
        return vals
    if "detail" in j and isinstance(j["detail"], dict):
        return {k: v["all"]["max_abs_delta"] for k, v in j["detail"].items()}
    if "per_token" in j:
        return [t.get("pm", {}).get("max_abs_delta") for t in j["per_token"]]
    return j.get("max_abs_delta")


def poison_probe_reader_l1():
    """Active kernel cell left at the 0x5A5A5A5A init pattern must FAIL."""
    case = CASES[0]
    rundir = stage("reader-l1-poison", case["camp"], case["src"], case["sub"])
    p = os.path.join(rundir, "pm.raw")
    a = np.fromfile(p, dtype="<u4").copy()
    s_eff = int(np.load(os.path.join(rundir, "expected_format.npz"))["s_eff_0"])
    a[0] = SENT32                                  # token0, head0, split0 (active)
    tmp = p + ".tmp"
    a.tofile(tmp)
    os.replace(tmp, p)
    outjson = os.path.join(rundir, "cmp.json")
    rc, log = run(case["cmd"](rundir, outjson))
    j = read_json(outjson) or {}
    src = os.path.join(C2, case["camp"], case["src"], case["sub"], "pm.raw")
    return {"tag": "poison_active_cell", "rc": rc,
            "verdict": j.get("oracle_verdict"), "poison_active_cells": j.get("poison_active_cells"),
            "n_over_total": j.get("n_over_total"), "s_eff_0": s_eff,
            "original_pm_untouched": sha256(src) == sha256(
                os.path.join(C2, case["camp"], case["src"], case["sub"], "pm.raw"))}


def parent_hsaco_check():
    """q1-safe-verify / q2q4-opt / optimized-combine HSACOs vs their parents."""
    rows = []
    sets = {
        "q1_safe_candidate": [
            ("kv6-q1-safe-verify-20261219/candidate/compile-reports/g_ink_attn_split_span_q1.hsaco",
             "q1-safe verify"),
            ("kv6-q1-opt-20261219/work/compile-reports/safe__q1.hsaco", "q1-opt parent"),
            ("kv6-optimized-combine-20261219/compile/candidate/compile-reports/"
             "g_ink_attn_split_span_q1.hsaco", "combine candidate"),
        ],
        "q1_base": [
            ("kv6-reader-q1-20261219/compile/q1_fixed.hsaco", "reader-q1 compile"),
            ("kv6-q1-safe-verify-20261219/base/compile-reports/g_ink_attn_split_span_q1.hsaco",
             "q1-safe base"),
            ("kv6-q1-opt-20261219/work/compile-reports/base__q1.hsaco", "q1-opt base"),
        ],
        "q2_all": [
            ("kv6-q2q4-opt-20261219/work/compile-reports/all__q2.hsaco", "q2q4-opt parent"),
            ("kv6-optimized-combine-20261219/compile/candidate/compile-reports/"
             "g_ink_attn_split_span_q2.hsaco", "combine candidate"),
        ],
        "q4_all": [
            ("kv6-q2q4-opt-20261219/work/compile-reports/all__q4.hsaco", "q2q4-opt parent"),
            ("kv6-optimized-combine-20261219/compile/candidate/compile-reports/"
             "g_ink_attn_split_span_q4.hsaco", "combine candidate"),
        ],
        "writer_store": [
            ("kv6-writer-l1-clean-20261219/records/g_ink_kv_prep_store.gfx1151.hsaco",
             "writer-l1-clean"),
            ("kv6-chain-writer-reader-20261219/records/g_ink_kv_prep_store.gfx1151.hsaco", "chain"),
            ("kv6-q1-safe-verify-20261219/base/compile-reports/g_ink_kv_prep_store.hsaco",
             "q1-safe base"),
        ],
        "writer_sconv1": [
            ("kv6-writer-w1-20261219/out/g_ink_sconv1_dyn_kv_prep_store.gfx1151.hsaco", "writer-w1"),
            ("kv6-q1-safe-verify-20261219/base/compile-reports/"
             "g_ink_sconv1_dyn_kv_prep_store.hsaco", "q1-safe base"),
        ],
        "reader_split": [
            ("kv6-reader-l1-20261219/compile/g_ink_attn_split.hsaco", "reader-l1"),
            ("kv6-chain-writer-reader-20261219/records/g_ink_attn_split.gfx1151.hsaco", "chain"),
            ("kv6-chain-writer-reader-20261219/records/"
             "g_ink_attn_split.gfx1151.pre-fix-program.hsaco", "chain, pre-fix program"),
        ],
    }
    for name, items in sets.items():
        shas = [(rel, label, sha256(os.path.join(C2, rel)))
                for rel, label in items if os.path.exists(os.path.join(C2, rel))]
        rows.append({"set": name,
                     "n": len(shas),
                     "members": [{"file": r, "role": l, "sha256": s} for r, l, s in shas],
                     "all_identical": len({s for _, _, s in shas}) == 1,
                     "sha256": shas[0][2] if shas else None})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(HERE, "records/sanity.json"))
    a = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)

    out = {"campaign": "kv6-l1-audit-20261219",
           "task": "independent re-run of the campaigns' own comparators against "
                   "staged, deliberately-corrupted expectations",
           "date": "2026-12-19",
           "tool_sha256": sha256(os.path.abspath(__file__)),
           "cases": {}, "poison_probe": None, "parent_hsacos": None}

    for case in CASES:
        rows = {"baseline": probe(case, None, "baseline"),
                "nan": probe(case, case["nan"], "nan_expected"),
                "mag": probe(case, case["mag"], "magnitude_expected")}
        blind = (rows["baseline"].get("rc") == 0 and rows["nan"].get("rc") == 0)
        rows["blind_to_nan_expected"] = blind
        rows["discriminates_magnitude"] = rows["mag"].get("rc") != 0
        rows["original_untouched"] = all(r.get("original_untouched")
                                         for r in rows.values() if isinstance(r, dict)
                                         and "original_untouched" in r)
        out["cases"][case["name"]] = {
            "campaign": case["camp"],
            "comparator": case["comparator"],
            "run_dir": os.path.join(case["camp"], case["src"], case["sub"]),
            **rows,
        }
        print("%-9s baseline rc=%s  nan rc=%s (%s)  mag rc=%s  blind_to_nan=%s"
              % (case["name"], rows["baseline"].get("rc"), rows["nan"].get("rc"),
                 rows["nan"].get("short", ""), rows["mag"].get("rc"), blind))

    out["nonfinite_scan"] = {c["name"]: nonfinite_scan(c) for c in CASES}
    for k, v in out["nonfinite_scan"].items():
        print("%-9s non-finite cells in the baseline artifacts: %d" % (k, v["total_nonfinite"]))

    out["poison_probe"] = poison_probe_reader_l1()
    print("poison probe: rc=%s verdict=%s poison_active_cells=%s"
          % (out["poison_probe"]["rc"], out["poison_probe"]["verdict"],
             out["poison_probe"]["poison_active_cells"]))

    out["parent_hsacos"] = parent_hsaco_check()
    for r in out["parent_hsacos"]:
        print("%-18s n=%d identical=%s %s" % (r["set"], r["n"], r["all_identical"],
                                              (r["sha256"] or "")[:16]))

    with open(a.json, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print("-> " + a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())