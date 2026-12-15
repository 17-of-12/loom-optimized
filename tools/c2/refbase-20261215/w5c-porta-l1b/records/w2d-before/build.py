#!/usr/bin/env python3
"""Lane W2-D build-check driver: per-root loom-link + loom-compile for a given tree.

Path is the one Q1 validated (tools/c2/refbase-20261215/q1-build/census.py):
    loom-link <69 files in model.json order> --root=@ROOT --mode=link --to=text
    loom-compile <linked.loom> --target=amdgpu:gfx1201 --format=amdgpu-hsaco
                 --compile-report=details --compile-report-output=<report.json>
(the flat single-module assembly cannot compile -- @inkling.packet_capacity is func/config
overloaded -- so every root is materialised as its own dependency closure.)

Usage:  python3 build.py --tree tmp_ref --out build/tmp_ref [--roots a,b,c]
Writes <out>/build.json (per-root rows) and prints a table.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
LOOMLINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"
OBJDUMP = "/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump"
MATRIX_MN = r"(v_wmma\S*|v_madmq\S*|v_mad_mix\S*|v_dual_mad\S*)"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run(cmd, timeout):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def module_order(tree):
    src = json.load(open(os.path.join(tree, "model.json")))["programs"]["source"]
    paths = []
    for item in src["inputs"]:
        if isinstance(item, dict):
            paths.append(item["path"])
            paths += [d for d in item.get("data", []) if d.endswith(".loom")]
        else:
            paths.append(item)
    paths += src["libraries"]
    return paths


def compile_root(tree, root, outdir):
    link_loom = os.path.join(outdir, f"{root}.link.loom")
    hsaco = os.path.join(outdir, f"{root}.hsaco")
    report = os.path.join(outdir, f"{root}.report.json")
    log = os.path.join(outdir, f"{root}.log")
    row = {"root": root, "tree": tree}
    files = [os.path.join(tree, p) for p in module_order(tree)]
    rc, so, se = run([LOOMLINK] + files + [f"--root=@{root}", "--mode=link", "--to=text",
                                           f"--output={link_loom}"], 600)
    if rc != 0:
        row["link_rc"] = rc
        row["status"] = "link_failed"
        row["error"] = (se or so).strip()
        open(log, "w").write(f"$ loom-link <{len(files)} files> --root=@{root} "
                             f"--mode=link --to=text\n" + (se or so))
        return row
    row["link_rc"] = 0
    row["linked_module_sha256"] = sha(link_loom)
    row["linked_module_bytes"] = os.path.getsize(link_loom)
    rc, so, se = run([LOOMC, link_loom, "--target=amdgpu:gfx1201", "--format=amdgpu-hsaco",
                      f"--output={hsaco}", "--compile-report=details",
                      f"--compile-report-output={report}"], 1800)
    open(log, "w").write(f"$ loom-link <{len(files)} files> --root=@{root} --mode=link "
                         f"--to=text --output={link_loom}\n"
                         f"$ loom-compile {link_loom} --target=amdgpu:gfx1201 "
                         f"--format=amdgpu-hsaco --compile-report=details\nrc={rc}\n"
                         f"--- stdout ---\n{so}--- stderr ---\n{se}")
    row["compile_rc"] = rc
    if rc != 0:
        row["status"] = "compile_failed"
        row["error"] = (se or so).strip()
        return row
    rep = json.load(open(report))
    if rep.get("status", {}).get("code") != 0:
        row["status"] = "compile_report_error"
        row["error"] = json.dumps(rep.get("status"))
        return row
    row["hsaco_sha256"] = sha(hsaco)
    row["hsaco_bytes"] = os.path.getsize(hsaco)
    row["report_sha256"] = sha(report)
    rc2, do, de = run([OBJDUMP, "-d", hsaco], 300)
    mn = {}
    if rc2 == 0:
        for ln in do.splitlines():
            m = re.match(r"\s+" + MATRIX_MN + r"\s", ln)
            if m:
                mn[m.group(1)] = mn.get(m.group(1), 0) + 1
    tr = rep["target_resources"]
    mix = rep.get("static_instruction_mix", {})
    row.update({
        "status": "ok",
        "wmma_count_objdump": sum(mn.values()),
        "wmma_mnemonics": mn,
        "wmma_count_report": mix.get("wmma_count"),
        "matrix_count_report": mix.get("matrix_count"),
        "instruction_count": rep["emission"]["instruction_count"],
        "body_instruction_count": rep["emission"]["body_instruction_count"],
        "code_byte_count": rep["emission"]["code_byte_count"],
        "conversion_count": mix.get("conversion_count"),
        "global_load_byte_count": mix.get("global_load_byte_count"),
        "global_store_byte_count": mix.get("global_store_byte_count"),
        "register_count_vector": tr["vector"]["final"]["register_count"],
        "register_count_scalar": tr["scalar"]["final"]["register_count"],
        "peak_live_vector": tr["vector"]["scheduled_pressure"]["peak_live_units"],
        "peak_live_scalar": tr["scalar"]["scheduled_pressure"]["peak_live_units"],
        "spill_count": rep["allocation"]["spill_count"],
        "occupancy_percent": tr.get("occupancy_percent"),
        "limiting_resource": tr.get("limiting_resource"),
        "shared_memory_bytes": rep.get("memory", {}).get("local_bytes"),
        "workgroup_size": rep.get("workload", {}).get("workgroup_size"),
    })
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--roots", default="")
    ap.add_argument("--baseline", default="", help="census.json to cross-check link shas")
    args = ap.parse_args()

    roots = [r for r in args.roots.split(",") if r]
    if not roots:
        die_default = ["inkling_attn_tile", "inkling_attn_kv_append", "inkling_attn_post",
                       "inkling_attn_prep", "inkling_attn_merge", "inkling_attn_conv_commit"]
        roots = die_default
    os.makedirs(args.out, exist_ok=True)
    base = {}
    if args.baseline and os.path.isfile(args.baseline):
        c = json.load(open(args.baseline))
        base = {r["root"]: r for r in c.get("roots", [])}
    rows = []
    print(f"{'root':26s} {'rc':>3s} {'wmma':>5s} {'vgpr':>5s} {'sgpr':>5s} {'occ%':>5s} "
          f"{'limit':16s} {'LDS':>6s} {'instr':>6s} {'conv':>5s} {'spills':>6s} vs_Q1")
    for root in roots:
        row = compile_root(args.tree, root, args.out)
        rows.append(row)
        q1 = base.get(root, {})
        tag = "-"
        if q1:
            if row.get("status") == "ok" and q1.get("status") == "ok":
                same_src = (row.get("linked_module_sha256") == q1.get("linked_module_sha256"))
                same_bin = (row.get("hsaco_sha256") == q1.get("hsaco_sha256"))
                tag = "identical" if same_bin else ("same-module" if same_src else "DIFFERS")
            else:
                tag = f"q1={q1.get('status')} / now={row.get('status')}"
        if row.get("status") == "ok":
            print(f"{root:26s} {row['compile_rc']:>3d} {row['wmma_count_report']:>5d} "
                  f"{row['register_count_vector']:>5d} {row['register_count_scalar']:>5d} "
                  f"{row['occupancy_percent']:>5} {str(row['limiting_resource']):16s} "
                  f"{row['shared_memory_bytes']:>6} {row['instruction_count']:>6d} "
                  f"{row['conversion_count']:>5d} {row['spill_count']:>6d} {tag}")
        else:
            print(f"{root:26s} link_rc={row.get('link_rc')} compile_rc={row.get('compile_rc')} "
                  f"status={row['status']} {tag}")
    out = {"tree": args.tree, "target": "amdgpu:gfx1201",
           "command": f"loom-link <69 files in model.json order> --root=@ROOT --mode=link "
                      f"--to=text ; loom-compile <link> --target=amdgpu:gfx1201 "
                      f"--format=amdgpu-hsaco --compile-report=details",
           "roots": rows}
    with open(os.path.join(args.out, "build.json"), "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(f"wrote {args.out}/build.json")


if __name__ == "__main__":
    main()
