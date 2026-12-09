#!/usr/bin/env python3
"""compile_counts.py -- step 2: compile the 13 KV kernels for base and retyped, gfx1151.

Copied forward from `../apu-kv-fp4r-views-20261209/work/compile_counts.py`; the only change
is the retyped default (`work/out/llm.fp4f-final.loom`) and the header. Note that `--root`
does not scope loom-compile's verification: the compiler verifies every `kernel.def` in the
program, so a root row is a compile of the whole program's def set, and one row per root is
the only way to see every root's object without re-running the shared verification per def.

The 13 roots are the `kernel.def`s of the pair-patch site table (the fp8-KV surface:
every kernel that reads a K or V array). `base` is the pair program the patcher consumes
(`work/llm.f4e2m1-pair-kv.loom`, sha 26b5ff49...); `retyped` is this tool's output
(`work/out/llm.fp4f-final.loom`). Both are compiled with the production SDK
(`hrx_loom 0.3.0`, the venv /opt/loom/venv03 runs) at `--target=amdgpu:gfx1151`, the only
target the f4e2m1 record lowers on (gfx1201 dies on ERR_TARGET_052, unchanged by this
work -- see apu-kv-fp4b-patch-20261208/compile/SUMMARY.md).

Instruction counts come from `llvm-objdump -d` on the produced object (the same measuring
stick as the 20261208 compile table); register/occupancy facts come from the SDK's own
`--compile-report=details` JSON. Both artifacts are written to work/compile/ and the
table to compile/SUMMARY.md + records/compile-counts.json.

Usage: python3 work/compile_counts.py [--only ROOT] [--keep-failing]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
COMPILER = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
OBJDUMP = "/usr/bin/llvm-objdump"
TARGET = "amdgpu:gfx1151"
BASE_LOOM = os.path.join(ROOT, "..", "apu-kv-fp4b-patch-20261208", "work",
                          "llm.f4e2m1-pair-kv.loom")
BASE_SHA = "26b5ff49f44029bfe9210170ddc5140ffbc247f5ae92dab936684a87988e799c"
RETIPE_LOOM = os.path.join(HERE, "out", "llm.fp4f-final.loom")

# the 13 kernel.defs that carry an f8E4M3 KV view (the pair-patch site table minus
# g_kv_offset8, which is a func.def and is compiled as part of every kernel that calls it)
ROOTS = [
    "g16_ink_attn_split_listed",
    "g_ink_attn_direct",
    "g_ink_attn_split",
    "g_ink_attn_split_span",
    "g_ink_attn_split_span_q1",
    "g_ink_attn_split_span_q2",
    "g_ink_attn_split_span_q4",
    "g_ink_attention_flash2_far",
    "g_ink_attention_flash2_partial",
    "g_ink_attention_flash2_ts2",
    "g_ink_kv_prep_store",
    "g_ink_kv_prep_store_lv",
    "g_ink_sconv1_dyn_kv_prep_store",
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def die(code, msg):
    sys.stderr.write(msg.rstrip() + "\n")
    sys.exit(code)


def instructions(hsaco):
    """Instruction count of the object, counted the way 20261208 counted it."""
    out = subprocess.run([OBJDUMP, "-d", hsaco], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, universal_newlines=True)
    if out.returncode != 0:
        return None, out.stderr.strip()[:200]
    # `llvm-objdump -d` prints "\t<mnemonic> <ops>   // 000000001000: 7E020280"; the
    # address sits after the `//`, so count the encoded-instruction comments (older
    # objdump printed "addr:" at line start -- matching only that form counts 0).
    n = sum(1 for l in out.stdout.splitlines()
            if re.search(r"//\s*[0-9a-fA-F]+:\s", l))
    return n, None


def resource(report_path, *path):
    """Dig a value out of the compile report without assuming its nesting order."""
    try:
        with open(report_path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    node = doc
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def compile_one(program, tag, root, outdir, timeout=900):
    hsaco = os.path.join(outdir, "%s.%s.hsaco" % (tag, root))
    rep = os.path.join(outdir, "%s.%s.report.json" % (tag, root))
    cmd = [COMPILER, program, "--target=%s" % TARGET, "--format=amdgpu-hsaco",
           "--root=@%s" % root, "--output=%s" % hsaco, "--compile-report=details",
           "--compile-report-output=%s" % rep]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"root": root, "status": "TIMEOUT", "seconds": timeout}
    row = {"root": root, "status": "OK" if r.returncode == 0 else "FAIL",
           "exit": r.returncode}
    if r.returncode != 0:
        row["error"] = (r.stdout or "").strip().splitlines()[:3]
        return row
    n, err = instructions(hsaco)
    row["instructions"] = n
    if err:
        row["objdump_error"] = err
    tr = "target_resources"
    row["sgpr"] = resource(rep, tr, "scalar", "final", "register_count")
    row["vgpr"] = resource(rep, tr, "vector", "final", "register_count")
    row["occupancy_percent"] = resource(rep, "occupancy_percent")
    row["limiting_resource"] = resource(rep, "limiting_resource")
    row["hsaco_bytes"] = os.path.getsize(hsaco)
    row["hsaco_sha256"] = sha256(hsaco)
    row["report_sha256"] = sha256(rep)
    return row


def main():
    ap = argparse.ArgumentParser(prog="compile_counts.py")
    ap.add_argument("--only", default=None, help="compile a single root (smoke test)")
    ap.add_argument("--retyped", default=RETIPE_LOOM)
    ap.add_argument("--base", default=os.path.abspath(BASE_LOOM))
    ap.add_argument("--outdir", default=os.path.join(HERE, "compile"))
    ap.add_argument("--json", default=os.path.join(ROOT, "records", "compile-counts.json"))
    ap.add_argument("--markdown", default=os.path.join(ROOT, "compile", "SUMMARY.md"))
    args = ap.parse_args()

    if not os.path.exists(args.retyped):
        die(2, "NO_RETIPEd_PROGRAM %s (run work/retype_views.py first)" % args.retyped)
    if os.path.isabs(args.base) and sha256(args.base) != BASE_SHA:
        die(1, "BASE_SHA_MISMATCH %s != %s (the pair program moved under us)"
            % (args.base, BASE_SHA))
    os.makedirs(args.outdir, exist_ok=True)
    os.makedirs(os.path.dirname(args.markdown), exist_ok=True)

    roots = [args.only] if args.only else ROOTS
    doc = {"schema": "fp4f-compile-counts-v1", "target": TARGET,
           "compiler": COMPILER, "sdk": "hrx_loom 0.3.0",
           "programs": {"base": {"path": args.base, "sha256": BASE_SHA},
                        "retyped": {"path": args.retyped,
                                    "sha256": sha256(args.retyped)}},
           "roots": len(roots), "results": []}
    for root in roots:
        for tag, program in (("base", args.base), ("retyped", args.retyped)):
            row = compile_one(program, tag, root, args.outdir)
            row["program"] = tag
            doc["results"].append(row)
            print("%-34s %-8s %s" % (root, tag, json.dumps(
                {k: v for k, v in row.items() if k in
                 ("status", "instructions", "sgpr", "vgpr", "occupancy_percent",
                  "limiting_resource")})))

    with open(args.json, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")
    rows = {(r["root"], r["program"]): r for r in doc["results"]}
    with open(args.markdown, "w", encoding="utf-8") as fh:
        fh.write("# compile evidence -- CPU only, SDK hrx_loom 0.3.0, `--target=%s`\n\n"
                 % TARGET)
        fh.write("```\n%s <PROGRAM> --target=%s --format=amdgpu-hsaco --root=@<ROOT> \\\n"
                 "  --output=<tag>.<ROOT>.hsaco --compile-report=details \\\n"
                 "  --compile-report-output=<tag>.<ROOT>.report.json\n```\n\n"
                 % (COMPILER, TARGET))
        fh.write("`base` = the pair program `%s`; `retyped` = this tool's output `%s` "
                 "(sha256 `%s`).\nInstruction counts are `llvm-objdump -d` instruction "
                 "lines; register/occupancy facts are the SDK's own\n`--compile-report="
                 "details` JSON. Objects and reports are in `work/compile/`.\n\n"
                 % (BASE_SHA[:12], os.path.basename(args.retyped),
                    doc["programs"]["retyped"]["sha256"][:12]))
        fh.write("| root | program | status | instructions | SGPR | VGPR | occupancy "
                 "| limiting |\n|---|---|---|---:|---:|---:|---:|---|\n")
        for root in roots:
            for tag in ("base", "retyped"):
                r = rows.get((root, tag), {})
                fh.write("| `%s` | %s | %s | %s | %s | %s | %s | %s |\n" % (
                    root, tag, r.get("status", "-"),
                    r.get("instructions", "-"), r.get("sgpr", "-"), r.get("vgpr", "-"),
                    r.get("occupancy_percent", "-"), r.get("limiting_resource", "-")))
        ok = sum(1 for r in doc["results"] if r["status"] == "OK")
        fh.write("\n%d/%d compilations OK.\n" % (ok, len(doc["results"])))
    print("wrote %s and %s" % (args.json, args.markdown))


if __name__ == "__main__":
    main()
