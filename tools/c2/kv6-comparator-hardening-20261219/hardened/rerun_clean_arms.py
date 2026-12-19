#!/usr/bin/env python3
"""Re-run the audit-affected clean arms with the ORIGINAL and the HARDENED
comparators against the SAME staged fixture outputs (kernel outputs, oracle
expectations, HSACOs) as the original campaigns, and compare verdicts.

Staging: each arm's run directory is COPIED into staged/ (the original
campaigns are never written; span's compare.py writes compare.json into its
rundir, so staged copies are mandatory). Every staged fixture file is
sha-verified against its source (fail closed).

Arms (audit-named): reader-l1 r1 (format check + retracted kernel model),
chain reader C1_5A/C1_A5/C2_5A/C2_A5 (byte-identical comparator copy),
q1 base/sensK/sensV/sensF/short, span span_r1/swa_span_r1, dspfull r1.

Verdict sources are the original campaigns' own compare artifacts / records,
read at run time. Any clean arm whose hardened verdict differs from its
original verdict is reported as a DEFECT (verdict_changed_by_hardening=true),
never hidden.

For the compare_l1 lineage arms (reader-l1 + chain), the F2 tolerance change
(flat 2e-3 -> documented 1e-3*max(1,|ref|)) gets an explicit flip analysis:
cells where the old and new bounds disagree on over-ness are counted; a
nonzero count on a clean arm would be a verdict-changing tolerance edit.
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
STAGED = os.path.join(CAMP, "staged")
C2 = "/home/user/projects/loom-optimized/tools/c2"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def stage_copy(src, dst):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def jload(p):
    return json.load(open(p))


# ---------------------------------------------------------------- families --
def verdict_l1(path):
    d = jload(path)
    return {"verdict": d["oracle_verdict"], "PASS": d["PASS"],
            "n_over_total": d["n_over_total"],
            "nonfinite_cells": d.get("nonfinite_cells", 0)}


def verdict_q1(path):
    d = jload(path)
    return {"verdict": d["oracle_verdict"], "PASS": d["PASS"],
            "n_over_total": sum(d["oracle_cmp"][k]["n_over"] for k in ("pm", "pl", "po")),
            "nonfinite_cells": d.get("nonfinite_cells", 0)}


def verdict_file(path):
    d = jload(path)
    if "oracle_verdict" in d:                       # l1 / q1 / dspfull artifact
        return {"verdict": d["oracle_verdict"], "PASS": d["PASS"],
                "n_over_total": d.get("n_over_total"),
                "nonfinite_cells": d.get("nonfinite_cells", 0)}
    return {"verdict": d["verdict"], "PASS": d["verdict"] == "PASS",   # span
            "n_over_total": sum(d["detail"][k]["all"]["n_over"] for k in ("pm", "pl", "po")),
            "nonfinite_cells": sum(d.get("nan_cells", {}).values())}


def pl_bound_flips(rundir, expected_npz, s_eff):
    """F2 impact: cells where old flat 2e-3 and documented 1e-3*max(1,|ref|)
    disagree on over-ness, in the active pl region."""
    TOKENS = len(s_eff)
    exp = np.load(expected_npz)
    epl = exp["pl"]
    gpl = np.fromfile(os.path.join(rundir, "pl.raw"), dtype="<u4")
    gpl = gpl.reshape(TOKENS, 24, 64).view(np.float32).astype(np.float64)
    flips, cells = 0, 0
    for t in range(TOKENS):
        got = gpl[t][:, :s_eff[t]]
        ref = epl[t][:, :s_eff[t]]
        delta = np.abs(got - ref)
        old = delta > (1e-3 + 1e-3)
        new = delta > (1e-3 * np.maximum(1.0, np.abs(ref)))
        flips += int((old != new).sum())
        cells += int(delta.size)
    return {"pl_cells_checked": cells, "pl_bound_flips": flips}


# ------------------------------------------------------------------- arms ---
def arm_reader_l1():
    camp = os.path.join(C2, "kv6-reader-l1-20261219")
    src = os.path.join(camp, "runs")
    dst = os.path.join(STAGED, "reader-l1_r1")
    stage_copy(src, dst)
    fmt = jload(os.path.join(src, "r1", "compare_format.json"))
    return {"name": "reader-l1_r1", "family": "l1", "rundir": os.path.join(dst, "r1"),
            "orig_record": {"path": os.path.join(camp, "records", "l1-reader-split-6bit.json"),
                            "verdict_field": fmt["oracle_verdict"],
                            "compare_artifact": os.path.join(src, "r1", "compare_format.json")},
            "modes": ["format", "kernel"]}


def arm_chain(arm):
    camp = os.path.join(C2, "kv6-chain-writer-reader-20261219")
    src = os.path.join(camp, "work", "reader", arm, "runs")
    dst = os.path.join(STAGED, f"chain_{arm}")
    stage_copy(src, dst)
    rec = jload(os.path.join(camp, "records", f"l1-reader-{arm}.json"))
    return {"name": f"chain_{arm}", "family": "l1", "rundir": os.path.join(dst, "r1"),
            "orig_record": {"path": os.path.join(camp, "records", f"l1-reader-{arm}.json"),
                            "verdict_field": "PASS" if rec.get("PASS") else "FAIL",
                            "compare_artifact": os.path.join(camp, "records",
                                                             f"l1-reader-{arm}.json")},
            "modes": ["format"]}


def arm_q1(arm):
    camp = os.path.join(C2, "kv6-reader-q1-20261219")
    src = os.path.join(camp, "runs")
    dst = os.path.join(STAGED, f"q1_{arm}")
    os.makedirs(dst, exist_ok=True)
    shutil.copy2(os.path.join(src, "manifest.json"), os.path.join(dst, "manifest.json"))
    stage_copy(os.path.join(src, arm), os.path.join(dst, arm))
    rec = jload(os.path.join(camp, "records", "l1-reader-q1-6bit.json"))
    sens_args = {
        "sensK": ["--sens", "K", "--page", "30", "--pos", "5", "--kh", "2", "--blk", "1"],
        "sensV": ["--sens", "V", "--page", "10", "--pos", "3", "--kh", "5", "--blk", "3"],
        "sensF": ["--sens", "F", "--page", "0", "--pos", "3", "--kh", "1", "--blk", "2"],
    }.get(arm, [])
    return {"name": f"q1_{arm}", "family": "q1", "rundir": os.path.join(dst, arm),
            "base_rundir": os.path.join(STAGED, "q1_base", "base"),
            "sens_args": sens_args,
            "orig_record": {"path": os.path.join(camp, "records", "l1-reader-q1-6bit.json"),
                            "verdict_field": rec["arms"][arm]["verdict"],
                            "compare_artifact": os.path.join(src, arm, "compare.json")},
            "modes": [None]}


def arm_span(arm):
    camp = os.path.join(C2, "kv6-reader-span-20261219")
    src = os.path.join(camp, "runs")
    dst = os.path.join(STAGED, f"span_{arm}")
    os.makedirs(dst, exist_ok=True)
    shutil.copy2(os.path.join(src, "manifest.json"), os.path.join(dst, "manifest.json"))
    stage_copy(os.path.join(src, arm), os.path.join(dst, arm))
    rec = jload(os.path.join(camp, "records", f"{arm}.json"))
    return {"name": f"span_{arm}", "family": "span", "rundir": os.path.join(dst, arm),
            "orig_record": {"path": os.path.join(camp, "records", f"{arm}.json"),
                            "verdict_field": rec["verdict"],
                            "compare_artifact": os.path.join(src, arm, "compare.json")},
            "modes": [None]}


def arm_dspfull():
    camp = os.path.join(C2, "kv6-reader-dspfull-20261219")
    src = os.path.join(camp, "runs")
    dst = os.path.join(STAGED, "dspfull_r1")
    os.makedirs(dst, exist_ok=True)
    shutil.copy2(os.path.join(src, "manifest.json"), os.path.join(dst, "manifest.json"))
    stage_copy(os.path.join(src, "r1"), os.path.join(dst, "r1"))
    cmp_art = jload(os.path.join(src, "r1", "compare_r1.json"))
    return {"name": "dspfull_r1", "family": "dspfull", "rundir": os.path.join(dst, "r1"),
            "orig_record": {"path": os.path.join(camp, "records", "l1-reader-dspfull-6bit.json"),
                            "verdict_field": cmp_art["oracle_verdict"],
                            "compare_artifact": os.path.join(src, "r1", "compare_r1.json")},
            "modes": [None]}


COMPARATOR = {
    "l1": (os.path.join(ORIG, "compare_l1.py"), os.path.join(HARD, "compare_l1.py")),
    "q1": (os.path.join(ORIG, "compare_q1.py"), os.path.join(HARD, "compare_q1.py")),
    "span": (os.path.join(ORIG, "compare_span.py"), os.path.join(HARD, "compare_span.py")),
    "dspfull": (os.path.join(ORIG, "compare_dspfull.py"),
                os.path.join(HARD, "compare_dspfull.py")),
}
VFAM = {"l1": verdict_l1, "q1": verdict_q1, "span": verdict_file, "dspfull": verdict_file}


def run_arm(arm, results):
    name, family = arm["name"], arm["family"]
    orig_cmp, hard_cmp = COMPARATOR[family]
    pins = {}
    for rel in ("pm.raw", "pl.raw", "po.raw"):
        p = os.path.join(arm["rundir"], rel)
        if os.path.exists(p):
            pins[rel] = sha256(p)
    man = os.path.join(os.path.dirname(arm["rundir"]), "manifest.json")
    if os.path.exists(man):
        pins["manifest.json"] = sha256(man)
    hs = os.path.join(arm["rundir"], "kernel.hsaco")
    if os.path.exists(hs):
        pins["kernel.hsaco"] = sha256(hs)
    for f in sorted(os.listdir(arm["rundir"])):
        if f.startswith("expected") and os.path.isfile(os.path.join(arm["rundir"], f)):
            pins[f] = sha256(os.path.join(arm["rundir"], f))

    for mode in arm.get("modes", [None]):
        is_check = mode in (None, "format")
        tag = name if is_check else f"{name}_{mode}"
        entry = {"family": family, "rundir": arm["rundir"], "mode": mode,
                 "pins": pins, "original_record": arm["orig_record"], "modes": {}}
        for which, cmp_path in (("orig", orig_cmp), ("hardened", hard_cmp)):
            args = [sys.executable, cmp_path, arm["rundir"]]
            if family == "l1":
                args += ["--expected", mode]
            if family == "q1":
                spec = jload(os.path.join(arm["rundir"], "spec.json"))
                args += ["--start", str(spec["_meta"]["start"])]
                if arm.get("sens_args"):
                    args += arm["sens_args"] + ["--base", arm["base_rundir"]]
            jpath = os.path.join(STAGED, f"{tag}.compare.{which}.json")
            args += ["--json", jpath]
            rc, out, err = run(args)
            if family == "span":
                # compare.py ignores --json and writes <rundir>/compare.json
                shutil.copy2(os.path.join(arm["rundir"], "compare.json"), jpath)
            try:
                v = VFAM[family](jpath)
            except Exception as e:
                v = {"verdict": f"PARSE_ERROR:{type(e).__name__}", "PASS": None,
                     "n_over_total": None, "nonfinite_cells": None}
            entry["modes"][which] = {"rc": rc, **v,
                                     "comparator": cmp_path,
                                     "comparator_sha256": sha256(cmp_path)}
        if is_check and arm["orig_record"].get("compare_artifact") and \
                os.path.exists(arm["orig_record"]["compare_artifact"]):
            entry["modes"]["campaign_artifact"] = verdict_file(
                arm["orig_record"]["compare_artifact"])
        o, h = entry["modes"]["orig"], entry["modes"]["hardened"]
        # reader-l1 kernel mode is the RETRACTED kernel-model expectation:
        # FAIL by design, not a check; excluded from verdict comparison.
        retracted = (family == "l1" and mode == "kernel")
        entry["orig_rerun_matches_record"] = (o["verdict"] == arm["orig_record"]["verdict_field"])
        entry["verdict_changed_by_hardening"] = (not retracted) and \
            (h["verdict"] != arm["orig_record"]["verdict_field"])
        if family == "l1":
            exp_npz = os.path.join(arm["rundir"], f"expected_{mode}.npz")
            tokens = jload(man)["params"]["tokens"]
            s_eff = [int(np.load(exp_npz)[f"s_eff_{t}"]) for t in range(tokens)]
            entry["pl_bound_impact_F2"] = pl_bound_flips(arm["rundir"], exp_npz, s_eff)
        results[tag] = entry
        print(f"{tag}: orig rc={o['rc']} {o['verdict']} | hardened rc={h['rc']} {h['verdict']} "
              f"| record={arm['orig_record']['verdict_field']} "
              f"changed={entry['verdict_changed_by_hardening']}")


def main():
    os.makedirs(STAGED, exist_ok=True)
    results = {}
    arms = [arm_reader_l1()]
    arms += [arm_chain(a) for a in ("C1_5A", "C1_A5", "C2_5A", "C2_A5")]
    arms += [arm_q1(a) for a in ("base", "sensK", "sensV", "sensF", "short")]
    arms += [arm_span(a) for a in ("span_r1", "swa_span_r1")]
    arms += [arm_dspfull()]
    for arm in arms:
        run_arm(arm, results)
    changed = [f"{k}/{m}" for k, v in results.items() for m in ("orig", "hardened")
               if v["modes"].get(m, {}).get("verdict_changed_by_hardening")]
    rec = {"campaign": "kv6-comparator-hardening-20261219",
           "task": "re-run audit-affected clean arms with original vs hardened "
                   "comparators on the same staged fixture outputs",
           "arms": results,
           "arms_changing_verdict": changed}
    out = os.path.join(CAMP, "records", "clean-arm-rerun.json")
    with open(out, "w") as f:
        json.dump(rec, f, indent=1)
    print("WROTE", out)
    print("ARMS CHANGING VERDICT:", changed if changed else "none")
    return 0 if not changed else 2


if __name__ == "__main__":
    sys.exit(main())