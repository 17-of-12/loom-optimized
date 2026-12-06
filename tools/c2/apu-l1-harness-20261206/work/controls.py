#!/usr/bin/env python3
"""controls.py -- the negative controls for the L1 harness (task item 5).  (rev 2)

A harness that only ever shows green runs proves nothing: an oracle can agree with a
kernel for the wrong reason. Each control here injects one specific defect, reruns the
affected kernel through the bridge, and reports whether the harness noticed. The
evidence is the pair of captured outputs plus the verdict, written to controls.json.

REV 2. Rev 1's control A could not fire: it "skipped far_zero" by leaving the 0xff
poison in far_end, but `far` never reads far_end (its only far_end op is the view.store
of F at arm_f_small.llm:25774-25775; zero view.loads in the kernel body) and it
republishes every entry a live run covers -- probe E1 staged far_end with 0xAAAAAAAA
and all 128 entries came back 128, zero poison left. For this shape (one fully covered
run) skipping far_zero is therefore genuinely unobservable, and rev 1 said so only in
a note. Rev 2 replaces it with the control that IS observable -- ts2 branches on
far_end[anchor] (`has_far_init = far_pos > 0`, :25952-25956) and takes a different
code path:

  A  far_end consumption by ts2. A1 = the chained ts2 (far_end = 128 + far's real
     far_m/far_l/out, from chain.py); A2 = ts2 with far_end = 0 and the far state at
     poison (exactly the state far_zero leaves if far publishes nothing). Both must
     match the same oracle reference (the union of key sets is [0, pos_t] either way)
     but their `out` bytes MUST differ: identical bytes would mean ts2 never read
     far_end. A3 records the rev-1 failure mode on purpose: the original harness's
     standalone ts2 run (far_end = -1 poison + NaN far state) must come back all-NaN
     -- that is the reported failure, reproduced from the diagnosed mechanism.
  B  wrong-page (unchanged from rev 1): remap every block to (i + 1) % blocks; every
     K/V byte far reads changes, so out/far_m/far_l must change. far_end holds
     positions, not values, and is judged separately.
  C  cFAR_MIN boundary, made observable. Rev 1 regenerated the program at pool 1055
     and 1056 and ran far with context = pool: positions then only reach pool - 1 =
     1054/1055, both below cFAR_MIN = 1056, so far published NOTHING at either pool
     and far_end read back the poison in both runs -- measured, not guessed: the two
     far_end files were byte-identical. The boundary is on the run's anchor POSITION,
     which the harness controls with --context without touching the program. Rev 2
     runs the same hsaco at context 1168 (positions 1040..1167: only tile 7's anchor
     1152 is >= 1056) and context 1184 (positions 1056..1183: tile 0's anchor 1056
     is >= 1056). far_end must differ AND must match oracle.run_F_model exactly at
     both contexts.

Usage:  ./controls.py [--only A,B,C] [--out DIR] [--timeout 600]
        A needs chain.py's run dirs (runs/chain/chain_results.json); if absent it
        runs chain.py itself.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi   # noqa: E402
import oracle as orcl     # noqa: E402

DEFAULT_PROGRAM = os.path.join(HERE, "arm_f_small.llm")
CFAR_MIN = 1056          # 1024 aligned + 32, far's %cFAR_MIN (:25234)


def fingerprint(rundir, kind, chained=False):
    """sha256 of every buffer the kernel was supposed to write, plus the oracle rows."""
    spec = json.load(open(os.path.join(rundir, "spec.json")))
    fp = {a["name"]: gi.sha256_file(os.path.join(rundir, os.path.basename(a["file"])))
          for a in spec["args"]
          if a["type"] == "buffer" and a["role"] in ("output", "rw")
          and os.path.exists(os.path.join(rundir, os.path.basename(a["file"])))}
    return fp, orcl.check(rundir, kind, chained=chained)


def run_variant(tag, program, kind, mutate, out, preset, hsaco_dir, timeout,
                tokens=128, context=1280, pool=1280, command="llm_advance",
                chained=False, prespec=None):
    """One (shape, mutation) -> run dir -> emulator run -> fingerprint. Bound by timeout.

    `prespec`: optional {buffer_name: raw_file_path} staged INTO the run dir after
    write_run (before the run) -- how a chained input is fed from another kernel's
    writeback. The spec's role for such a buffer must already be input/rw."""
    sh = gi.shape_table(program, tokens, context, pool, None, command)
    arrays = mutate(gi.make_arrays(sh))
    hs = gi.find_hsaco(hsaco_dir, kind)
    # A control must be reproducible: drop whatever a previous run of this variant left
    # (run_bridge refuses a workdir that already holds outputs) and restage the fixture.
    d = os.path.join(out, preset, "%s_%s" % (kind, tag))
    if os.path.isdir(d):
        shutil.rmtree(d)
    d, _ = gi.write_run(sh, kind, preset, hs, out, arrays, suffix=tag)
    if prespec:
        for name, src in prespec.items():
            shutil.copy2(src, os.path.join(d, "%s.raw" % name))
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), preset, timeout,
                         log=os.path.join(d, "run.log"))
    fp, rows = ({}, [])
    if rc == 0:
        fp, rows = fingerprint(d, kind, chained=chained)
    return {"tag": tag, "kind": kind, "rundir": d, "run_rc": rc,
            "run": [l for l in txt.strip().split("\n") if l][-1] if txt else "",
            "outputs": fp, "oracle_rows": rows}


# ---------------------------------------------------------------- A
def control_a(out, preset, hdir, timeout):
    """ts2 must branch on far_end: published (128) vs zeroed (0) -> different bytes."""
    chain_json = os.path.join(HERE, "runs", "chain", "chain_results.json")
    if not os.path.exists(chain_json):
        r = subprocess.run([sys.executable, os.path.join(HERE, "chain.py"),
                            "--preset", preset, "--timeout", str(timeout)],
                           capture_output=True, text=True, timeout=4 * timeout)
        if r.returncode != 0:
            return {"control": "A_far_end_consumption", "fired": False,
                    "error": "chain.py failed: %s" % (r.stderr or r.stdout)[:400]}
    chain = json.load(open(chain_json))
    far_dir = chain["far"]["rundir"]
    a1_dir = chain["ts2"]["rundir"]
    # A1: re-fingerprint the chained ts2 (far_end = 128 + real far state)
    a1_fp, a1_rows = fingerprint(a1_dir, "ts2", chained=True)
    # A2: ts2 with far_end = 0 and the far state at poison -- the state far_zero
    # leaves behind when far publishes nothing.
    def zero_far_end(a):
        a["far_end"] = np.zeros(a["far_end"].size, np.int32)
        return a
    a2 = run_variant("A2_far_end_zero", DEFAULT_PROGRAM, "ts2", zero_far_end,
                     out, preset, hdir, timeout, chained=True)
    a1_sha = a1_fp.get("out")
    a2_sha = a2["outputs"].get("out")
    fired = bool(a1_sha and a2_sha and a1_sha != a2_sha)
    # A3: the rev-1 failure mode, read from the original standalone ts2 run
    a3 = {"note": "original harness ts2 run: far_end staged -1 (poison) + NaN "
                  "far_m/far_l/att; has_far_init true -> NaN state -> all-NaN out"}
    orig = os.path.join(HERE, "runs", "gfx1151", "ts2")
    if os.path.exists(os.path.join(orig, "out.raw")):
        fe = np.fromfile(os.path.join(orig, "far_end.raw"), dtype=np.int32)
        o = np.fromfile(os.path.join(orig, "out.raw"), dtype=np.float32)
        a3.update({"rundir": orig, "far_end_uniq": np.unique(fe)[:4].tolist(),
                   "out_all_nan": bool(np.isnan(o).all()), "out_n": int(o.size)})
    return {
        "control": "A_far_end_consumption",
        "expectation": "ts2 branches on far_end[anchor] > 0 (:25952-25956): published "
                       "(128) merges far's state, zeroed takes the sink path. Both "
                       "paths must match the oracle reference (same key union); their "
                       "out bytes must differ.",
        "A1_chained": {"rundir": a1_dir, "outputs": a1_fp, "oracle_rows": a1_rows},
        "A2_far_end_zero": a2,
        "A3_rev1_poison_repro": a3,
        "skip_far_zero_observable": False,
        "skip_far_zero_evidence": "far never reads far_end (one view.store at "
                                  ":25774-25775, zero loads in the body) and republishes "
                                  "every covered entry: probe E1 staged 0xAAAAAAAA and "
                                  "all 128 entries came back 128 (runs/probe/gfx1151/"
                                  "far_E1). For a fully covered run, skipping far_zero "
                                  "is unobservable -- stated, with the receipt.",
        "fired": fired,
    }


# ---------------------------------------------------------------- B
def control_b(out, preset, hdir, timeout):
    """Page map with a wrong physical page: block i -> page (i + 1) % blocks."""
    program = DEFAULT_PROGRAM
    base = run_variant("B_baseline_pages", program, "far", lambda a: a,
                       out, preset, hdir, timeout)

    def remap(a):
        o = a["origins"].copy()
        blocks = o.size - 10                      # word 8 holds the record, map starts at 10
        phys = np.arange(blocks, dtype=np.int32)
        o[10:10 + blocks] = (phys + 1) % max(blocks, 1)
        a["origins"] = o
        return a
    wrong = run_variant("B_wrong_page", program, "far", remap, out, preset, hdir, timeout)
    scored = [k for k in ("out", "far_m", "far_l") if k in base["outputs"]]
    same = [k for k in base["outputs"]
            if k in wrong["outputs"] and base["outputs"][k] == wrong["outputs"][k]]
    unchanged_scored = [k for k in scored if k in same]
    return {
        "control": "B_wrong_physical_page",
        "expectation": "remapping every block to the wrong physical page changes every "
                       "K/V byte the kernel reads, so every written buffer must change; "
                       "an unchanged buffer means the kernel did not read what the "
                       "harness staged",
        "baseline": base,
        "wrong_page": wrong,
        "identical_buffers": same,
        "unchanged_scored_buffers": unchanged_scored,
        # far_end holds positions, not values: it legitimately cannot change when only
        # the page map moves, so the control is judged on the value buffers.
        "fired": bool(scored) and not unchanged_scored,
    }


# ---------------------------------------------------------------- C
def control_c(out, preset, timeout):
    """The cFAR_MIN boundary on the run anchor position: context 1168 vs 1184.

    Same hsaco, same program, same tile list (positions 1040+t and 1056+t are both
    16-aligned, so g_attention_fallback_list authors [8, 0, 16, ..., 112] at both --
    verified by probe_fallback.py for the base shape and modeled by
    oracle.tile_starts). At context 1168 only tile 7's anchor (position 1152) is
    >= cFAR_MIN; at 1184 tile 0's anchor (1056) is too. far_end must differ and must
    match oracle.run_F_model exactly at both."""
    rows = {}
    # context 1168 -> positions 1040..1167 (tile-0 anchor 1040 < 1056);
    # context 1184 -> positions 1056..1183 (tile-0 anchor 1056 >= 1056).
    # Both keep 16-aligned positions, so the authored tile list [8, 0, 16, ..., 112]
    # is what g_attention_fallback_list writes at either context.
    for ctx in (1168, 1184):
        r = run_variant("C_ctx%d" % ctx, DEFAULT_PROGRAM, "far", lambda a: a,
                        out, preset, os.path.join(HERE, "compile1151_small"), timeout,
                        context=ctx, chained=False)
        rows[ctx] = r
    ok = all(r["run_rc"] == 0 for r in rows.values())
    fired = False
    exact = False
    if ok:
        fe = {}
        for ctx, r in rows.items():
            p = os.path.join(r["rundir"], "far_end.raw")
            fe[ctx] = np.fromfile(p, dtype=np.int32)
        fired = not np.array_equal(fe[1168], fe[1184])
        # exactness: every entry must equal the run_F_model prediction
        exact = True
        for ctx, r in rows.items():
            sh = gi.shape_table(DEFAULT_PROGRAM, 128, ctx, 1280, None, "llm_advance")
            arrays = gi.make_arrays(sh)
            info = arrays["info"].reshape(128, 4)
            exp, cov = orcl.run_F_model(info, arrays["tiles"], 128)
            exp = np.where(cov, exp, -1).astype(np.int32)
            if not np.array_equal(fe[ctx], exp):
                exact = False
    return {
        "control": "C_cfar_min_boundary_on_position",
        "cFAR_MIN": CFAR_MIN,
        "expectation": "far publishes only for runs whose anchor position >= 1056; "
                       "context 1168 (anchors 1040..1152) publishes tile 7's F = 128 "
                       "over tokens 112..127; context 1184 (anchors 1056..1168) "
                       "publishes tile 0's F = 32 over tokens 0..95 and tile 6's "
                       "F = 128 over 96..127. The two far_end files must differ AND "
                       "match oracle.run_F_model entry for entry.",
        "context_1168": rows.get(1168),
        "context_1184": rows.get(1184),
        "fired": bool(fired),
        "matches_run_F_model_exactly": bool(exact and ok),
        "rev1_note": "rev 1 varied pool (1055/1056) with context = pool: positions "
                     "only reached 1054/1055, both < 1056, so far published nothing "
                     "and both far_end files were the identical poison -- the control "
                     "could not fire. Measured, see runs/controls/gfx1151/far_C_pool*/.",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="A,B,C")
    ap.add_argument("--out", default=os.path.join(HERE, "runs"))
    ap.add_argument("--preset", default="gfx1151")
    ap.add_argument("--hsaco-dir", default=os.path.join(HERE, "compile1151_small"))
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args()

    results = []
    for which in [w.strip().upper() for w in a.only.split(",") if w.strip()]:
        if which == "A":
            results.append(control_a(a.out, a.preset, a.hsaco_dir, a.timeout))
        elif which == "B":
            results.append(control_b(a.out, a.preset, a.hsaco_dir, a.timeout))
        elif which == "C":
            results.append(control_c(a.out, a.preset, a.timeout))
        else:
            gi.die("unknown control %r" % which)
    path = os.path.join(a.out, "controls.json")
    os.makedirs(a.out, exist_ok=True)
    with open(path, "w") as f:
        json.dump(results, f, indent=2)
        f.write("\n")
    print(json.dumps([{k: r[k] for k in ("control", "fired") if k in r} | (
        {"matches_run_F_model_exactly": r["matches_run_F_model_exactly"]}
        if "matches_run_F_model_exactly" in r else {}) for r in results], indent=2))
    print("controls: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
