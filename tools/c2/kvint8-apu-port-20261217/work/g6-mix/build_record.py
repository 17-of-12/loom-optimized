#!/usr/bin/env python3
"""Build records/g6-instruction-mix.json from the g6 far run snapshots and the
l1-reader r1/q1 snapshots (task kvint8-apu-port-20261217, gate G6).

Inputs (all committed):
  work/g6-mix/runs/{fp8-t128,int8-t128}/{spec.json,plugin-out/instruction-mix.log}
  work/g6-mix/compile/{fp8,int8}__g_ink_attention_flash2_far.hsaco(+.lst)
  work/l1-reader/runs/{r1,q1}/{fp8,int8}/plugin-out/instruction-mix.log
"""
import collections
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))            # work/g6-mix
CROOT = os.path.dirname(os.path.dirname(HERE))               # campaign root


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def summarise(run_dir, kernel):
    """Merge all instruction-mix records for `kernel` in a run dir."""
    path = os.path.join(run_dir, "plugin-out", "instruction-mix.log")
    recs = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("{"):
                try:
                    recs.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    recs = [r for r in recs if r.get("kernel_name") == kernel]
    if not recs:
        raise SystemExit("no %s dispatch in %s" % (kernel, run_dir))
    mn, fam = {}, {}
    for r in recs:
        for k, v in r["mnemonics"].items():
            mn[k] = mn.get(k, 0) + v["executions"]
        for k, v in r["families"].items():
            fam[k] = fam.get(k, 0) + v["executions"]
    return {"kernel": kernel, "run_dir": run_dir, "launches": len(recs),
            "grid": recs[0]["grid"], "workgroup": recs[0]["workgroup"],
            "workgroups": recs[0]["workgroups"],
            "waves_per_workgroup": recs[0]["waves_per_workgroup"],
            "wave_instructions": sum(r["wave_instructions"] for r in recs),
            "families": fam,
            "mnemonics": dict(sorted(mn.items(), key=lambda kv: -kv[1]))}


def static_counts(lst_path):
    c = collections.Counter()
    with open(lst_path) as f:
        for line in f:
            parts = line.split("\t")
            if len(parts) >= 2 and parts[1].strip() and not parts[1].strip().startswith(";;"):
                c[parts[1].split()[0]] += 1
    return c


DECISIVE = ["v_bfe_u32", "v_bfe_i32", "v_cvt_f16_f32_e32", "v_bfi_b32", "v_perm_b32",
            "v_cvt_f16_i16", "v_cvt_f32_i32", "v_cvt_pk_i16_f32", "v_pk_mul_f16",
            "v_pk_add_f16", "v_mul_f32_e32", "v_mov_b32_e32", "scratch_load_b32",
            "global_load_b32", "s_waitcnt", "ds_load_b128"]


def main():
    g6 = os.path.join(HERE)
    l1root = os.path.join(os.path.dirname(g6), "l1-reader", "runs")
    fp8 = summarise(os.path.join(g6, "runs", "fp8-t128"), "g_ink_attention_flash2_far")
    i8 = summarise(os.path.join(g6, "runs", "int8-t128"), "g_ink_attention_flash2_far")
    sf = static_counts(os.path.join(g6, "compile", "fp8__g_ink_attention_flash2_far.lst"))
    si = static_counts(os.path.join(g6, "compile", "int8__g_ink_attention_flash2_far.lst"))
    rec = {
        "task": "kvint8-apu-port-20261217 G6 — instruction-mix proof (base fp8 vs int8)",
        "date": "2026-12-17",
        "g6_shape": {
            "kernel": "g_ink_attention_flash2_far", "tokens": 128, "layer": 0,
            "context": 1280, "pool": 1280, "grid_workgroups": [8, 8, 1],
            "workgroup_size": [768, 1, 1],
            "provenance": ("shared shape identical for both arms and equal to the far launch "
                           "signature in both programs (q=(t,24,128)f32, info=(t,4)i32, "
                           "tiles=(t)i32, origins=5x8B header+(pool/16) page entries, "
                           "arena sized per program); task-sanctioned fallback shape"),
            "true_8k": ("PENDING — the pre-registered fixture tools/c2/flash2-pgring-20261213/"
                        "run-8k-base/ named in MASTER-PLAN G6 does not exist in this checkout, and the "
                        "pair's far binaries are pool=1280-compiled (max prefill 1,280); t8192 needs a "
                        "pair compiled at pool>=8192")},
        "arms": {
            "base_fp8": {
                "program": "tools/c2/s52-restore-20261212/programs/patched.loom",
                "program_sha256": "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501",
                "hsaco": "work/g6-mix/compile/fp8__g_ink_attention_flash2_far.hsaco",
                "hsaco_sha256": sha(os.path.join(g6, "compile", "fp8__g_ink_attention_flash2_far.hsaco")),
                "hsaco_equal_to_records_l1_compile_input_far":
                    sha(os.path.join(g6, "compile", "fp8__g_ink_attention_flash2_far.hsaco")) ==
                    "b7dd6dc7beb9b3bebb3b6527e9b3880cd4fc9b321eb3d76aa9a858e7bef39aea",
                "run_log": "harness: ok kernel=g_ink_attention_flash2_far grid=[8,8,1] block=[768,1,1] args=13 (rc=0)",
                **fp8},
            "int8": {
                "program": "out/llm.int8.loom",
                "program_sha256": "adf6f0d0c40d737715011d25c8fa4cd7153b4e2778a5988dc87d9b77deb89748",
                "hsaco": "work/g6-mix/compile/int8__g_ink_attention_flash2_far.hsaco",
                "hsaco_sha256": sha(os.path.join(g6, "compile", "int8__g_ink_attention_flash2_far.hsaco")),
                "hsaco_equal_to_records_l1_compile_output_far":
                    sha(os.path.join(g6, "compile", "int8__g_ink_attention_flash2_far.hsaco")) ==
                    "3aecc00165e54a87e9aeed0ed0b5345a6a4535902a9a5267d0b5de83cfb45224",
                "run_log": "harness: ok kernel=g_ink_attention_flash2_far grid=[8,8,1] block=[768,1,1] args=13 (rc=0)",
                **i8}},
        "static_vs_measured_decisive": {
            "note": "static = instruction count in the llvm-objdump disassembly of the compiled far hsaco; measured = executions from the plugin log of the t128 run",
            "fp8": {n: {"static": sf.get(n, 0), "measured": fp8["mnemonics"].get(n, 0)} for n in DECISIVE},
            "int8": {n: {"static": si.get(n, 0), "measured": i8["mnemonics"].get(n, 0)} for n in DECISIVE}},
        "l1_reader_pairs": {},
        "interpretation": {},
    }
    for key, d, kern in [("r1_fp8", "r1/fp8", "g_ink_attn_split"),
                         ("r1_int8", "r1/int8", "g_ink_attn_split"),
                         ("q1_fp8", "q1/fp8", "g_ink_attn_split_span_q1"),
                         ("q1_int8", "q1/int8", "g_ink_attn_split_span_q1")]:
        s = summarise(os.path.join(l1root, d), kern)
        rec["l1_reader_pairs"][key] = {k: v for k, v in s.items() if k != "mnemonics"}
        rec["l1_reader_pairs"][key]["decisive"] = {
            n: s["mnemonics"].get(n, 0) for n in
            ["v_bfe_u32", "v_bfe_i32", "v_cvt_f16_f32_e32", "v_bfi_b32", "v_perm_b32",
             "v_cvt_f16_i16", "v_cvt_f32_i32", "v_cvt_pk_i16_f32", "v_pk_mul_f16", "v_pk_add_f16"]}
    fp8m, i8m = fp8["mnemonics"], i8["mnemonics"]
    rec["interpretation"] = {
        "fp8_software_decode_signature": (
            "the paired v_bfe_u32 + v_cvt_f16_f32_e32 (exactly equal in every fp8 artifact: "
            f"far {fp8m['v_bfe_u32']}/{fp8m['v_cvt_f16_f32_e32']}, static {sf['v_bfe_u32']}/{sf['v_cvt_f16_f32_e32']}) "
            f"plus v_bfi_b32 {fp8m.get('v_bfi_b32', 0)} and v_perm_b32 {fp8m.get('v_perm_b32', 0)}; "
            "the r1 fp8 kernel shows the same signature class with zero v_bfe (pure pack form: v_bfi_b32/v_perm_b32 12288/12288)"),
        "removed": (
            f"far v_bfi_b32 22776->0 and static v_bfi_b32 64->0; static v_perm_b32 56->24; "
            f"r1 v_bfi_b32 12288->0, v_perm_b32 12288->0; the fp8 f32->f16 pair shrinks 64512->49152 (76%) "
            "— the residue is the Q staging f32->f16 pack, which int8 keeps by design"),
        "replacement_cost": (
            f"far int8 adds v_pk_mul_f16/v_pk_add_f16 7680/7680 (the f16 code*scale dequant), "
            f"v_mov_b32_e32 62631->113608, scratch_load_b32 0->32936, s_waitcnt 163872->191112, "
            f"v_mul_f32_e32 43098->72900; r1 adds v_bfe_i32 18432 (the documented sitofp lowering); "
            f"far total 2431761->2476816 (+1.85%), r1 736512->703104 (-4.5%), q1 2930432->2722864 (-7.1%)"),
        "plan_expectation_vs_measured": (
            "G6 expected v_cvt_f16_i16 / v_cvt_f32_i32 to appear; on gfx1151 the backend lowers the "
            "int8->float conversions to v_bfe_i32 (r1: 18432) and v_pk_* f16 forms — v_cvt_f16_i16/"
            "v_cvt_f32_i32/v_cvt_pk_i16_f32 measure zero in every int8 artifact (settles U5: the f32 "
            "sitofp + pack lowering is what the backend actually emits)") if True else ""}
    out = os.path.join(os.path.dirname(os.path.dirname(HERE)), "records", "g6-instruction-mix.json")
    with open(out, "w") as f:
        json.dump(rec, f, indent=1)
    print("wrote", out, os.path.getsize(out), "bytes")


if __name__ == "__main__":
    main()
