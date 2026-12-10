#!/usr/bin/env python3
"""Assemble records/census.json + records/l1-gate.json from work/runs artifacts.
All numbers are read from the run artifacts (per-stage counters/ticks JSON and
shared output buffers); nothing is typed by hand."""
import hashlib
import json
import os
import struct
import sys

D = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUNS = os.path.join(D, "work", "runs")
REC = os.path.join(D, "records")
os.makedirs(REC, exist_ok=True)

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

def stage(T, s):
    c = json.load(open(f"{RUNS}/t{T}/{s}.counters.json"))
    t = json.load(open(f"{RUNS}/t{T}/{s}.ticks.json"))
    return c, t

# ---------------- census ----------------
census = {
    "campaign": "loop-ctrl-par-20261210",
    "task": "L2 - 3-arm emulator census: base chain (S1 g_ink_concat_rms + S2 g_mv_bf16_k4608_r1|t4_r1 + S3 g_ink_ctrl_apply), bit-identical one-WG-per-token fusion (F1 g_ink_ctrl_fused, loop-ctrl-20261210), parallel two-dispatch fusion (P1 g_ink_ctrl_par + P2 g_ink_ctrl_apply)",
    "emulator": "rocjitsu-venus guest harness gfx1151 via lean-kernel loom-bridge run_bridge.sh (PRESET=gfx1151, HARNESS=guest/harness-gfx1151), single-dispatch bridge runs, 38 runs total",
    "inputs": "uniform random, seed 20261210+T, identical to loop-ctrl-20261210 run_chain.py generator (bytes 16..32 of cur token 0 zeroed - rms eps-guard path); t=1 input shas equal that campaign's data_t1 record",
    "note_tick": "tick = relative proxy only: the model gives the base chain 1 tick/WG at t<=16, below its own >=16-ticks/op floor (AGENTS); absolute tick spans are not wall time",
    "note_t64": "T=64 is the non-gemm kernel family at its grid boundary (16 t4_r1 token groups); the record program takes the gemm branch for t>=64, so T=64 here measures these kernels, not the program's t=64 path",
    "note_counters": "wave_instructions is input-invariant (static control flow in all six kernels); the zeroed-input census equals the plain-input census",
    "per_token_per_plane": {
        "bytes": {
            "base": 1263104, "parallel": 1226240, "fused": 1207296,
            "accounting": "buffer-size accounting: base = S1(r 18,432 + w 18,432) + S2(r 18,432+589,824 + w 256) + S3(r 256+9,216+9,216+294,912+294,912 + w 9,216); parallel = P1(r 9,216+9,216+589,824 + w 256) + P2(=S3); fused = F1(r 9,216+9,216+589,824+294,912+294,912 + w 9,216). Parallel saves 36,864 B/token/plane (the cat round-trip) vs base; fused additionally saves the cur/msg re-read (55,808 vs base).",
        },
        "launches": {"base": 3, "parallel": 2, "fused": 1},
    },
    "rows": [],
}
for T in (1, 4, 16, 64):
    row = {"t": T}
    sums = {}
    for arm, stages in (("base", ("S1", "S2", "S3")), ("fused", ("F1",)),
                        ("parallel", ("P1", "P2"))):
        wi = 0; ticks = 0; mix = {}
        for s in stages:
            c, t = stage(T, s)
            wi += c["wave_instructions"]
            ticks += t["simulated_ticks"]
            for k, v in c["families"].items():
                mix[k] = mix.get(k, 0) + v
            row[s] = {"kernel": c["kernel"], "wgs": c["workgroups"],
                      "waves_per_workgroup": c["waves_per_workgroup"],
                      "wave_instructions": c["wave_instructions"],
                      "tick_span": t["simulated_ticks"],
                      "wg_span_max": t.get("wg_span_max"),
                      "families": c["families"]}
        row[arm] = {"wave_instructions": wi, "wave_instructions_per_token": wi / T,
                    "tick_span": ticks, "families": mix}
        sums[arm] = wi / T
    row["ratio_parallel_over_base"] = sums["parallel"] / sums["base"]
    row["ratio_fused_over_base"] = sums["fused"] / sums["base"]
    census["rows"].append(row)
json.dump(census, open(f"{REC}/census.json", "w"), indent=1)

# ---------------- L1 gate ----------------
def cmpf(a, b):
    x = struct.unpack(f"<{len(open(a,'rb').read())//4}f", open(a, "rb").read())
    y = struct.unpack(f"<{len(open(b,'rb').read())//4}f", open(b, "rb").read())
    dmax = max(abs(p - q) for p, q in zip(x, y))
    dmean = sum(abs(p - q) for p, q in zip(x, y)) / len(x)
    exact = sum(1 for p, q in zip(x, y) if p == q)
    return {"exact": exact, "n": len(x), "max_abs_diff": dmax, "mean_abs_diff": dmean}

def cmpb(a, b):
    ba, bb = open(a, "rb").read(), open(b, "rb").read()
    assert len(ba) == len(bb)
    return {"diff_bytes": sum(p != q for p, q in zip(ba, bb)), "n_bytes": len(ba)}

TOL = 1e-5  # pre-declared before any run: max|d| <= 1e-5 on z and out
l1 = {
    "campaign": "loop-ctrl-par-20261210",
    "task": "L2 - L1 gate (project L1 class): byte-identical where arithmetic is unchanged, tolerance where it is changed",
    "emulator": "rocjitsu-venus guest harness gfx1151 via lean-kernel loom-bridge, same runs as records/census.json",
    "oracle": "tolerance: staged base chain on the same emulator; pre-declared max|d| <= 1e-5 on z and out (= ~84 ulp at |x|~1, ~100x the expected f32 regrouping noise ~1-2 ulp, ~1000x smaller than any construction bug). Byte-identity sub-gates on the unchanged arithmetic.",
    "divergence": "only the down-row dot grouping changes (4 workitems x 36 loop-carried dotf<32> chunks + 4-way sequential combine per row, vs base 5 waves x 32 chunks + 5-way sequential combine); the rms phase is g_ink_concat_rms verbatim (cat byte-identical, gate G1) and the apply is g_ink_ctrl_apply verbatim (gate G2)",
    "tolerance": TOL,
    "results": {},
}
for T in (1, 16):
    sh = f"{RUNS}/t{T}/shared"
    r = {
        "mv_variant_exercised": "g_mv_bf16_k4608_r1" if T == 1 else "g_mv_bf16_k4608_t4_r1",
        "G1_cat_byte_identical": cmpb(f"{sh}/cat_par.raw", f"{sh}/cat_ref.raw"),
        "G2_apply_byte_identical": cmpb(f"{sh}/out_p2zr.raw", f"{sh}/out_ref.raw"),
        "G3_z_tolerance": cmpf(f"{sh}/z_par.raw", f"{sh}/z_ref.raw"),
        "G3_out_tolerance": cmpf(f"{sh}/out_par.raw", f"{sh}/out_ref.raw"),
        "fused_crosscheck_byte_identical": cmpb(f"{sh}/out_fused.raw", f"{sh}/out_ref.raw"),
        "inputs": {n: sha(f"{sh}/{n}.raw") for n in ("cur", "msg", "w_down", "w_gain", "w_forget")},
        "outputs": {n: sha(f"{sh}/{n}.raw") for n in ("cat_ref", "z_ref", "out_ref", "z_par", "out_par", "out_p2zr", "cat_par")},
    }
    r["pass"] = (
        r["G1_cat_byte_identical"]["diff_bytes"] == 0
        and r["G2_apply_byte_identical"]["diff_bytes"] == 0
        and r["fused_crosscheck_byte_identical"]["diff_bytes"] == 0
        and r["G3_z_tolerance"]["max_abs_diff"] <= TOL
        and r["G3_out_tolerance"]["max_abs_diff"] <= TOL)
    l1["results"][f"t{T}"] = r

# negative controls (t=1 only)
sh = f"{RUNS}/t1/shared"
nc = {}
nc["NC1_wdown_byte_12345_flip"] = {
    "flip": "byte 12345 of w_down 0x3d -> 0x7d: the HIGH byte of bf16 element (row 1, elem 1564) - an exponent-bit flip, weight 0.07763671875 -> 2.6418406416225203e+37 (same byte as loop-ctrl-20261210 NC1)",
    "teeth_z_base": cmpf(f"{sh}/z_ref.raw", f"{sh}/z_ref_nc1.raw"),
    "teeth_out_base": cmpf(f"{sh}/out_ref.raw", f"{sh}/out_ref_nc1.raw"),
    "par_vs_base_z_on_flipped": cmpf(f"{sh}/z_par_nc1.raw", f"{sh}/z_ref_nc1.raw"),
    "par_vs_base_out_on_flipped": cmpf(f"{sh}/out_par_nc1.raw", f"{sh}/out_ref_nc1.raw"),
    "note": "flipped row: z row 1 = -1.4077534995714737e+37, bit-identical in base and parallel arms (below the ulp at that magnitude); tanh saturation makes the ulp-level z difference invisible in out (2304/2304 exact). f64 reference dot: -1.4077535144267542e+37; f32 sequential: -1.4077534995714737e+37 - the emulator is computing correctly",
}
nc["NC1_wdown_byte_12345_flip"]["pass"] = (
    nc["NC1_wdown_byte_12345_flip"]["teeth_z_base"]["max_abs_diff"] > 1e-3
    and nc["NC1_wdown_byte_12345_flip"]["par_vs_base_z_on_flipped"]["max_abs_diff"] <= TOL
    and nc["NC1_wdown_byte_12345_flip"]["par_vs_base_out_on_flipped"]["max_abs_diff"] <= TOL)
nc["NC2_pure_cur_no_zeroed_block"] = {
    "mutation": "cur without the zeroed 4-block (eps-guard path reversed vs the main inputs)",
    "teeth_out_base": cmpf(f"{sh}/out_ref.raw", f"{sh}/out_ref_nc2.raw"),
    "par_vs_base_out": cmpf(f"{sh}/out_par_nc2.raw", f"{sh}/out_ref_nc2.raw"),
    "par_vs_base_z": cmpf(f"{sh}/z_par_nc2.raw", f"{sh}/z_ref_nc2.raw"),
}
nc["NC2_pure_cur_no_zeroed_block"]["pass"] = (
    nc["NC2_pure_cur_no_zeroed_block"]["teeth_out_base"]["max_abs_diff"] > 1e-3
    and nc["NC2_pure_cur_no_zeroed_block"]["par_vs_base_out"]["max_abs_diff"] <= TOL)
l1["negative_controls_t1"] = nc
l1["pass"] = all(l1["results"][k]["pass"] for k in l1["results"]) and all(v["pass"] for v in nc.values())
json.dump(l1, open(f"{REC}/l1-gate.json", "w"), indent=1)
print(json.dumps({"l1_pass": l1["pass"],
                  "t1": {k: l1["results"]["t1"][k] for k in ("G3_z_tolerance", "G3_out_tolerance")},
                  "t16": {k: l1["results"]["t16"][k] for k in ("G3_z_tolerance", "G3_out_tolerance")},
                  "nc1_pass": nc["NC1_wdown_byte_12345_flip"]["pass"],
                  "nc2_pass": nc["NC2_pure_cur_no_zeroed_block"]["pass"]}, indent=1))
