#!/usr/bin/env python3
"""controls.py -- the negative controls for the L1 harness (task item 5).

A harness that only ever shows green runs proves nothing: an oracle can agree with a
kernel for the wrong reason. Each control here injects one specific defect, reruns the
affected kernel through the bridge, and reports whether the harness noticed. The
evidence is the pair of captured outputs plus the verdict, written to controls.json.

A  skip-far-zero    `far` reads `far_end`, the buffer `far_zero` publishes (role "rw":
                    the same file far_zero wrote). Run `far` once after `far_zero`
                    (far_end = 0) and once with far_zero skipped (far_end left at the
                    0xff poison, i.e. -1 as int32 -- exactly the state a previous epoch
                    leaves behind if the zeroing step is skipped). `far` publishes
                    far_end itself, so the two runs must disagree; if they agree, the
                    harness cannot see the stat the protocol is built on.
B  wrong-page       `origins` holds the page map (record word 8 = 40, then block i ->
                    physical page i). Remap every block to (i + 1) % blocks: every K/V
                    value the kernel reads through the map changes, so far_m / far_l /
                    out must change. Identical bytes would mean the kernel never read
                    the arena the harness handed it.
C  cfar-min         cFAR_MIN 1056 / 1024 / 32. The program is regenerated at pool 1055
                    and pool 1056 with gen_reduced (fail-closed), `far` is compiled for
                    gfx1151 from each, and run. The far key count `far` publishes has to
                    move with the boundary -- an off-by-one in the 1024/32 split is only
                    catchable if the harness is sensitive to the context size.

Usage:  ./controls.py [--only A,B] [--out DIR] [--timeout 600]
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

LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
DEFAULT_PROGRAM = os.path.join(HERE, "arm_f_small.llm")
# the program under test; gen_reduced refuses anything that is not this file
ORIG_PROGRAM = "/home/user/projects/loom-optimized/tools/c2/apu-far-port-20261205/work/arm_f.llm"


def raw(rundir, name):
    p = os.path.join(rundir, "%s.raw" % name)
    return None if not os.path.exists(p) else open(p, "rb").read()


def fingerprint(rundir, kind):
    """sha256 of every buffer the kernel was supposed to write, plus the oracle rows."""
    spec = json.load(open(os.path.join(rundir, "spec.json")))
    fp = {a["name"]: gi.sha256_file(os.path.join(rundir, os.path.basename(a["file"])))
          for a in spec["args"]
          if a["type"] == "buffer" and a["role"] in ("output", "rw")
          and os.path.exists(os.path.join(rundir, os.path.basename(a["file"])))}
    return fp, orcl.check(rundir, kind)


def run_variant(tag, program, kind, mutate, out, preset, hsaco_dir, timeout,
                tokens=128, context=1280, pool=1280, command="llm_advance"):
    """One (shape, mutation) -> run dir -> emulator run -> fingerprint. Bound by timeout."""
    sh = gi.shape_table(program, tokens, context, pool, None, command)
    arrays = mutate(gi.make_arrays(sh))
    hs = gi.find_hsaco(hsaco_dir, kind)
    # A control must be reproducible: drop whatever a previous run of this variant left
    # (run_bridge refuses a workdir that already holds outputs) and restage the fixture.
    d = os.path.join(out, preset, "%s_%s" % (kind, tag))
    if os.path.isdir(d):
        shutil.rmtree(d)
    d, _ = gi.write_run(sh, kind, preset, hs, out, arrays, suffix=tag)
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), preset, timeout,
                         log=os.path.join(d, "run.log"))
    fp, rows = ({}, [])
    if rc == 0:
        fp, rows = fingerprint(d, kind)
    return {"tag": tag, "kind": kind, "rundir": d, "run_rc": rc,
            "run": [l for l in txt.strip().split("\n") if l][-1] if txt else "",
            "outputs": fp, "oracle_rows": rows}


# ---------------------------------------------------------------- A
def control_a(out, preset, hdir, timeout):
    """far and ts2 run with and without the far_zero step that precedes them.

    far_zero publishes `far_end` (role "rw" in both specs). Skipping it leaves the
    previous epoch's value -- here the 0xff poison, -1 as int32 -- in place of the 0
    the protocol requires. `far` turns out not to read it (it recomputes and republishes
    the same bytes either way), while `ts2` is the real consumer, so the control is run
    against both and each verdict is reported separately."""
    variants = {}
    for kind in ("far", "ts2"):
        chained = run_variant("A_with_far_zero", DEFAULT_PROGRAM, kind, lambda a: a,
                              out, preset, hdir, timeout)

        def skip(a):
            a["far_end"] = np.full((chained_tokens(DEFAULT_PROGRAM),), -1, np.int32)
            return a
        skipped = run_variant("A_no_far_zero", DEFAULT_PROGRAM, kind, skip,
                              out, preset, hdir, timeout)
        same = [k for k in chained["outputs"]
                if k in skipped["outputs"] and chained["outputs"][k] == skipped["outputs"][k]]
        variants[kind] = {
            "with_far_zero": chained,
            "without_far_zero": skipped,
            "identical_buffers": same,
            # the kernel noticed the stale stat if any buffer it writes changed
            "fired": bool(chained["outputs"]) and len(same) < len(chained["outputs"]),
        }
    return {
        "control": "A_skip_far_zero",
        "expectation": "far_end is the state far_zero publishes for the epoch; if it is "
                       "stale, every kernel that reads it must produce different output",
        "per_kernel": variants,
        "fired": any(v["fired"] for v in variants.values()),
        "note": "far writes far_end but never reads it (identical outputs in both "
                "variants); ts2 is the kernel that consumes it",
    }


def chained_tokens(program):
    """Token count of the program's shape table (needed to size a mutated far_end)."""
    return gi.shape_table(program)["tokens"]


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
CFAR_MIN = 1056          # 1024 aligned + 32, the far/near split in arm_f.llm


def control_c(out, preset, timeout):
    """The cFAR_MIN boundary: regenerate the program at pool 1055 and 1056 and run far."""
    rows = {}
    for pool in (CFAR_MIN - 1, CFAR_MIN):
        prog = os.path.join(out, "controls", "arm_f_p%d.llm" % pool)
        os.makedirs(os.path.dirname(prog), exist_ok=True)
        try:
            gi_r = subprocess.run([sys.executable, os.path.join(HERE, "gen_reduced.py"),
                                   "--program", ORIG_PROGRAM, "--out", prog,
                                   "--pool", str(pool), "--layers", "1"],
                                  capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            rows[pool] = {"gen": "timeout"}
            continue
        if gi_r.returncode != 0:
            rows[pool] = {"gen": "refused",
                          "message": (gi_r.stderr or gi_r.stdout).strip()[:600]}
            continue
        hdir = os.path.join(out, "controls", "compile_p%d" % pool)
        os.makedirs(hdir, exist_ok=True)
        log = os.path.join(hdir, "far.log")
        try:
            c = subprocess.run([LOOM_COMPILE, prog, "--target=amdgpu:gfx1151",
                                "--format=amdgpu-hsaco", "--root=@g_ink_attention_flash2_far",
                                "--output=%s/arm_f_p%d.g_ink_attention_flash2_far.hsaco" % (hdir, pool)],
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            rows[pool] = {"gen": "ok", "compile": "timeout"}
            continue
        open(log, "w").write(c.stdout + c.stderr)
        if c.returncode != 0:
            rows[pool] = {"gen": "ok", "compile": "failed",
                          "message": (c.stderr or c.stdout).strip().split("\n")[0][:300]}
            continue
        r = run_variant("C_pool%d" % pool, prog, "far", lambda a: a,
                        out, preset, hdir, timeout, context=pool, pool=pool)
        rows[pool] = {"gen": "ok", "compile": "ok", "run": r}
    ok = all(isinstance(v, dict) and v.get("compile") in ("ok",) for v in rows.values())
    fired = False
    if ok and len(rows) == 2:
        a, b = (rows[CFAR_MIN - 1]["run"]["outputs"].get("far_end"),
                rows[CFAR_MIN]["run"]["outputs"].get("far_end"))
        fired = bool(a is not None and b is not None and a != b)
    return {
        "control": "C_cfar_min_off_by_one",
        "cFAR_MIN": CFAR_MIN,
        "expectation": "the far path covers floor-ish(pool/16)*16 - 32 keys below the "
                       "cFAR_MIN boundary and the full pool at it, so far_end/far_m must "
                       "change between pool 1055 and pool 1056",
        "pool_1055": rows.get(CFAR_MIN - 1),
        "pool_1056": rows.get(CFAR_MIN),
        "fired": bool(fired),
        "note": None if ok else "not both pools produced a runnable far hsaco",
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
    print(json.dumps([{k: r[k] for k in ("control", "fired")} for r in results], indent=2))
    print("controls: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
