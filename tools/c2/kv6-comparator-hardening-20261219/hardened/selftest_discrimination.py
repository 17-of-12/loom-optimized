#!/usr/bin/env python3
"""Discrimination self-test: ONE corrupted expected cell (or kernel cell) must
make each hardened comparator FAIL, where the original comparators are NaN-
blind. This is the check the audit's Friction section says never existed
("no 'does this gate fail-closed' test existed for any comparator").

Per comparator family (staged copy of the clean arm, originals read-only):
  clean              hardened must PASS (rc=0)          -- control on the test
  expected_nan       one active expected cell -> NaN    hardened must FAIL;
                     audit/sanity.json say the original is blind (rc=0);
                     a mismatch is a defect in THIS test and stops it
  expected_inf       one active expected cell -> +Inf   hardened must FAIL.
                     MEASURED: the original blindness is NOT NaN-specific --
                     where the bound is proportional to |ref| (l1/span/dspfull
                     pm/pl/po), bound=+Inf too and Inf > Inf is False, so the
                     originals are blind to +Inf expectations as well
                     (observed rc=0 for l1/span/dspfull; q1's flat 1e-3 pm
                     bound does catch it, rc=1). The hardened guard is
                     uniform over all non-finite values, both sides.
  expected_offset    one active expected cell -> got + 10*bound + 1
                     (guaranteed over tolerance at that cell's own bound):
                     BOTH original and hardened must FAIL -- proves the
                     harness discriminates genuine violations too
  kernel_nan         one active kernel output cell -> NaN (f32 0x7FC00000):
                     hardened must FAIL; original behaviour recorded and
                     asserted against the audit's table (reader-l1 and q1 are
                     blind here too; span and dspfull guard the kernel side)

Exit 0 iff every assertion holds. Record: records/selftest.json.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

import numpy as np

CAMP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARD = os.path.join(CAMP, "hardened")
ORIG = os.path.join(CAMP, "orig")
ST = os.path.join(CAMP, "staged", "selftest")
C2 = "/home/user/projects/loom-optimized/tools/c2"
NAN_BITS = np.uint32(0x7FC00000)

C2_L1 = os.path.join(C2, "kv6-reader-l1-20261219")
C2_Q1 = os.path.join(C2, "kv6-reader-q1-20261219")
C2_SPAN = os.path.join(C2, "kv6-reader-span-20261219")
C2_DSP = os.path.join(C2, "kv6-reader-dspfull-20261219")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def stage(src, dst):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def save_npz(path, arrays):
    tmp = path + ".tmp.npz"
    np.savez(tmp, **arrays)
    os.replace(tmp, path)


def npz_arrays(path):
    z = np.load(path)
    return {k: z[k].copy() for k in z.files}, z.files


def f32raw(path):
    return np.fromfile(path, dtype="<u4")


def set_nan_bits(path, flat_idx):
    b = f32raw(path)
    b[flat_idx] = NAN_BITS
    b.tofile(path)


# ------------------------------------------------------------- corruption --
def corrupt_expected(path, key, idx, value):
    arrays, _ = npz_arrays(path)
    arrays[key][idx] = value
    save_npz(path, arrays)


def bound_at(family, name, ref):
    if family == "l1":
        if name == "pm":
            return 1e-3 + 1e-4 * abs(ref)
        if name == "pl":
            return 1e-3 * max(1.0, abs(ref))
        return 1e-3 * max(1.0, abs(ref)) + 1e-5
    if family == "q1":
        if name == "pm":
            return 1e-3
        return 1e-2 + 1e-3 * abs(ref)
    if family == "span":
        if name == "pm":
            return 1e-3 + 1e-4 * abs(ref)
        if name == "pl":
            return 1e-3 * max(1.0, abs(ref))
        return 1e-3 * max(1.0, abs(ref)) + 1e-5
    if family == "dspfull":
        if name == "pm":
            return 1e-3 + 1e-4 * abs(ref)
        if name == "pl":
            return 1e-3 * max(1.0, abs(ref))
        return 1e-3 * max(1.0, abs(ref)) + 1e-5
    raise ValueError(family)


# ------------------------------------------------------------ comparators --
def cmp_args(family, cmp_path, rundir, json_path):
    args = [sys.executable, cmp_path, rundir]
    if family == "l1":
        args += ["--expected", "format", "--json", json_path]
    elif family == "q1":
        spec = json.load(open(os.path.join(rundir, "spec.json")))
        args += ["--start", str(spec["_meta"]["start"]), "--json", json_path]
    elif family == "dspfull":
        args += ["--json", json_path]
    # span: positional only; writes <rundir>/compare.json
    return args


def run_cmp(family, cmp_path, rundir, tag):
    jp = os.path.join(ST, tag, f"compare.{os.path.basename(cmp_path)}.json")
    os.makedirs(os.path.dirname(jp), exist_ok=True)
    rc, out, err = run(cmp_args(family, cmp_path, rundir, jp))
    if family == "span":
        shutil.copy2(os.path.join(rundir, "compare.json"), jp)
    n_over = None
    if os.path.exists(jp):
        try:
            d = json.load(open(jp))
            if "n_over_total" in d:
                n_over = d["n_over_total"]
            elif "oracle_cmp" in d:
                n_over = sum(d["oracle_cmp"][k]["n_over"] for k in ("pm", "pl", "po"))
            elif "detail" in d:
                n_over = sum(d["detail"][k]["all"]["n_over"] for k in ("pm", "pl", "po"))
        except Exception:
            pass
    return rc, n_over, jp


# ------------------------------------------------------------- arm stages --
def prep_l1():
    src = os.path.join(C2_L1, "runs")
    return {"family": "l1", "runs_src": src, "arm_rel": "r1",
            "manifest_rel": "manifest.json"}


def prep_q1():
    src = os.path.join(C2_Q1, "runs")
    return {"family": "q1", "runs_src": src, "arm_rel": "base",
            "manifest_rel": "manifest.json"}


def prep_span():
    src = os.path.join(C2_SPAN, "runs")
    return {"family": "span", "runs_src": src, "arm_rel": "span_r1",
            "manifest_rel": "manifest.json"}


def prep_dsp():
    src = os.path.join(C2_DSP, "runs")
    return {"family": "dspfull", "runs_src": src, "arm_rel": "r1",
            "manifest_rel": "manifest.json"}


def stage_case(prep, case):
    """Stage <runs manifest + arm dir> for one case under staged/selftest/<case>."""
    root = os.path.join(ST, case)
    if os.path.exists(root):
        shutil.rmtree(root)
    os.makedirs(root)
    shutil.copy2(os.path.join(prep["runs_src"], prep["manifest_rel"]),
                 os.path.join(root, prep["manifest_rel"]))
    stage(os.path.join(prep["runs_src"], prep["arm_rel"]),
          os.path.join(root, prep["arm_rel"]))
    return os.path.join(root, prep["arm_rel"])


def expected_path(family, rundir):
    if family == "l1":
        return os.path.join(rundir, "expected_format.npz")
    return os.path.join(rundir, "expected.npz")


def pick_active_cell(family, rundir):
    """Deterministic first active cell; returns (key, idx_tuple, flat_idx_in_raw)."""
    ep = expected_path(family, rundir)
    if family == "l1":
        z = np.load(ep)
        s_eff = int(z["s_eff_0"])
        assert s_eff >= 1, "no active splits in token 0"
        return ("pm", (0, 0, 0)), 0              # tok0 head0 split0 (pm [T,24,64])
    if family == "q1":
        return ("pm", (0, 0, 0)), 0               # head0 split0 (sp=0 active; pm [1,24,64])
    if family == "span":
        z = np.load(ep)
        act = z["active"]
        idx = np.argwhere(act[0])
        assert idx.size, "no active cell in token 0"
        h, s = idx[0]
        return ("pm", (0, int(h), int(s))), (int(h) * act.shape[2] + int(s))
    if family == "dspfull":
        z = np.load(ep)
        sent = z["is_sent"]
        idx = np.argwhere(~sent[0])
        assert idx.size, "no active cell in token group 0"
        h, s = idx[0]
        return ("pm", (0, int(h), int(s))), (int(h) * sent.shape[2] + int(s))
    raise ValueError(family)


def kernel_value(family, rundir, flat_idx):
    raw = f32raw(os.path.join(rundir, "pm.raw"))
    return float(raw[flat_idx].view(np.float32))


# ------------------------------------------------------------------ cases --
CASES = ["clean", "expected_nan", "expected_inf", "expected_offset", "kernel_nan"]
# original-comparator behaviour asserted from audit §4 + code reading,
# CONFIRMED by measurement below: blind = a non-finite value scores as within
# tolerance (rc=0 PASS). Where bound is proportional to |ref|, +Inf
# expectations are blind too (Inf > Inf is False); those rc values are
# recorded, not asserted, because the audit only probed NaN. The hardened
# comparator must FAIL every corruption case regardless.
ORIG_EXPECT = {
    "l1":      {"expected_nan": 0, "kernel_nan": 0},   # blind both sides (F1/F12)
    "q1":      {"expected_nan": 0, "kernel_nan": 0},   # blind both sides
    "span":    {"expected_nan": 0, "kernel_nan": 1},   # kernel guarded, expected not (F5)
    "dspfull": {"expected_nan": 0, "kernel_nan": 1},   # kernel guarded, expected not (F5)
}


def main():
    os.makedirs(ST, exist_ok=True)
    results, all_ok = {}, True
    for prep in (prep_l1(), prep_q1(), prep_span(), prep_dsp()):
        family = prep["family"]
        orig_cmp = os.path.join(ORIG, {"l1": "compare_l1.py", "q1": "compare_q1.py",
                                       "span": "compare_span.py",
                                       "dspfull": "compare_dspfull.py"}[family])
        hard_cmp = os.path.join(HARD, {"l1": "compare_l1.py", "q1": "compare_q1.py",
                                       "span": "compare_span.py",
                                       "dspfull": "compare_dspfull.py"}[family])
        fres = {"original": orig_cmp, "original_sha256": sha256(orig_cmp),
                "hardened": hard_cmp, "hardened_sha256": sha256(hard_cmp),
                "cases": {}}
        for case in CASES:
            tag = f"{family}_{case}"
            rundir = stage_case(prep, tag)
            ep = expected_path(family, rundir)
            key, flat = pick_active_cell(family, rundir)
            name, idx = key
            note = ""
            if case == "expected_nan":
                corrupt_expected(ep, name, idx, np.nan)
            elif case == "expected_inf":
                corrupt_expected(ep, name, idx, np.inf)
            elif case == "expected_offset":
                ref = float(np.load(ep)[name][idx])
                off = 10.0 * bound_at(family, name, ref) + 1.0
                corrupt_expected(ep, name, idx, kernel_value(family, rundir, flat) + off)
                note = f"offset={off} at bound={bound_at(family, name, ref)}"
            elif case == "kernel_nan":
                set_nan_bits(os.path.join(rundir, "pm.raw"), flat)
            ro, no, _ = run_cmp(family, orig_cmp, rundir, tag + ".orig")
            rh, nh, _ = run_cmp(family, hard_cmp, rundir, tag)
            ok = (rh == 1) if case != "clean" else (rh == 0 and nh == 0)
            exp_o = ORIG_EXPECT[family].get(case)
            if exp_o is not None and ro != exp_o:
                ok = False
                note += (f" DEFECT: original rc={ro}, audit expects {exp_o} "
                         f"(my model of the original is wrong -- stop and re-read)")
            if case == "expected_offset" and ro != 1:
                ok = False
                note += f" DEFECT: original did not catch a genuine violation (rc={ro})"
            all_ok &= ok
            fres["cases"][case] = {
                "corruption": case if case != "clean" else "none",
                "cell": {"key": name, "idx": list(idx), "flat": flat},
                "note": note,
                "original_rc": ro, "original_n_over": no,
                "hardened_rc": rh, "hardened_n_over": nh,
                "hardened_must": "PASS" if case == "clean" else "FAIL",
                "ok": bool(ok)}
            print(f"{tag}: orig rc={ro} n_over={no} | hardened rc={rh} n_over={nh} "
                  f"-> {'ok' if ok else 'NOT OK ' + note}")
        results[family] = fres
    rec = {"campaign": "kv6-comparator-hardening-20261219",
           "test": "discrimination self-test (one corrupted cell must FAIL)",
           "comparators": results, "all_ok": all_ok}
    out = os.path.join(CAMP, "records", "selftest.json")
    with open(out, "w") as f:
        json.dump(rec, f, indent=1)
    print("WROTE", out)
    print("SELFTEST:", "ALL OK" if all_ok else "FAILURES PRESENT")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())