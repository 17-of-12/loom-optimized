#!/usr/bin/env python3
"""compile_loop.py — compile-metric loop for the kvint8-apu-port opt lane.

Compiles one root of one program with the pinned compiler (timeout 120 s) and
extracts the resource fields the task table needs: VGPR/SGPR (final register
count + overhead + scheduled peak), LDS (memory.local_bytes), occupancy,
limiting resource, residency tiers, spills, static instruction counts
(emission.instruction_count + static_instruction_mix) and HSACO size/sha.

Usage:
  compile_loop.py --program <path> --tag <tag> --roots q1,q2,q4 [--outdir DIR]
      [--expect-json <records/l1-compile.json for baseline re-verification>]

Writes <outdir>/compile-<tag>.json (one record per root) and prints a table.
Root shorthand: q1, q2, q4, far, ts2, partial, swa (protected probe).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

COMPILER = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
TARGET = "amdgpu:gfx1151"
TIMEOUT = 120

ROOTS = {
    "q1": "g_ink_attn_split_span_q1",
    "q2": "g_ink_attn_split_span_q2",
    "q4": "g_ink_attn_split_span_q4",
    "far": "g_ink_attention_flash2_far",
    "ts2": "g_ink_attention_flash2_ts2",
    "partial": "g_ink_attention_flash2_partial",
    "swa": "g_ink_attn_split_swa",
}

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUTDIR = os.path.join(HERE, "records")
LOGDIR = os.path.join(HERE, "logs")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dig(j, path):
    node = j
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def compile_root(prog, root, tag, outdir):
    hsaco = os.path.join(outdir, "%s__%s.hsaco" % (tag, root))
    report = os.path.join(outdir, "%s__%s.report.json" % (tag, root))
    cmd = [COMPILER, prog, "--target=" + TARGET, "--format=amdgpu-hsaco",
           "--root=@" + root, "--output=" + hsaco,
           "--compile-report=details", "--compile-report-output=" + report]
    entry = dict(root=root, program=prog, program_sha256=sha256_file(prog),
                 tag=tag, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))
    t0 = time.time()
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=TIMEOUT, text=True)
    except subprocess.TimeoutExpired:
        entry.update(rc="timeout")
        return entry
    entry["rc"] = p.returncode
    entry["seconds"] = round(time.time() - t0, 2)
    os.makedirs(LOGDIR, exist_ok=True)
    with open(os.path.join(LOGDIR, "%s__%s.log" % (tag, root)), "w") as f:
        f.write("$ " + " ".join(cmd) + "\n\n" + (p.stdout or "")[-20000:])
    if p.returncode != 0:
        entry["stderr_tail"] = (p.stdout or "")[-2000:]
        return entry
    with open(report) as f:
        j = json.load(f)
    tr = j.get("target_resources", {})
    vec = tr.get("vector", {})
    scal = tr.get("scalar", {})
    res = tr.get("residency", {})
    lim = res.get("unique_limiting_resource", {}) if isinstance(res, dict) else {}
    entry.update(
        vgpr=dig(j, ("target_resources", "vector", "final", "register_count")),
        vgpr_overhead=dig(j, ("target_resources", "vector", "final", "overhead_units")),
        vgpr_peak=dig(j, ("target_resources", "vector", "scheduled_pressure",
                          "peak_live_units")),
        sgpr=dig(j, ("target_resources", "scalar", "final", "register_count")),
        sgpr_peak=dig(j, ("target_resources", "scalar", "scheduled_pressure",
                          "peak_live_units")),
        lds_bytes=dig(j, ("memory", "local_bytes")),
        occupancy_percent=tr.get("occupancy_percent"),
        limiting_resource=tr.get("limiting_resource"),
        best_tier=res.get("best_tier"),
        resident_tier=res.get("current_tier"),
        next_better_tier=res.get("next_better_tier"),
        reduction_to_next_tier=lim.get("reduction_units_to_next_better_tier"),
        spill_count=dig(j, ("allocation", "spill_count")),
        instruction_count=dig(j, ("emission", "instruction_count")),
        code_byte_count=dig(j, ("emission", "code_byte_count")),
        vector_alu=dig(j, ("static_instruction_mix", "vector_alu_count")),
        scalar_alu=dig(j, ("static_instruction_mix", "scalar_alu_count")),
        global_load=dig(j, ("static_instruction_mix", "global_load_count")),
        artifact_bytes=dig(j, ("artifact_size",)),
        hsaco_sha256=sha256_file(hsaco),
    )
    return entry


def fmt_row(e):
    if e.get("rc") != 0:
        return "%-32s rc=%s %s" % (e["root"], e.get("rc"), e.get("stderr_tail", "")[:80])
    return ("%-32s vgpr=%-4s(peak %-4s) sgpr=%-4s lds=%-6s occ=%-4s "
            "tier=%s/%s(red %-4s) spill=%s lim=%-12s icount=%-6s bytes=%s"
            % (e["root"], e.get("vgpr"), e.get("vgpr_peak"), e.get("sgpr"),
               e.get("lds_bytes"), e.get("occupancy_percent"),
               e.get("resident_tier"), e.get("best_tier"),
               e.get("reduction_to_next_tier"), e.get("spill_count"),
               e.get("limiting_resource"), e.get("instruction_count"),
               e.get("artifact_bytes")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--program", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--roots", default="q1,q2,q4")
    ap.add_argument("--outdir", default=DEFAULT_OUTDIR)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    roots = [ROOTS[r.strip()] for r in args.roots.split(",") if r.strip()]
    results, fails = {}, []
    for root in roots:
        e = compile_root(args.program, root, args.tag, args.outdir)
        results["%s:%s" % (args.tag, root)] = e
        if e.get("rc") != 0:
            fails.append(root)
        print(fmt_row(e))
    rec = dict(tag=args.tag, compiler=COMPILER, target=TARGET, timeout=TIMEOUT,
               results=results, failures=fails)
    path = os.path.join(args.outdir, "compile-%s.json" % args.tag)
    with open(path, "w") as f:
        json.dump(rec, f, indent=2, sort_keys=True)
        f.write("\n")
    print("record: %s" % path)
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()