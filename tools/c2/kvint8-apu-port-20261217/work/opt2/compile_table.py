#!/usr/bin/env python3
"""compile_table.py — compile base + scaleout for q1/q2/q4 on gfx1151 with the
pinned compiler (SDK 0.3.0), extract resource fields, evaluate the task gate,
write work/opt2/compile-table.json.

Gate (task kvint8-apu-port-20261217 opt2): q1 must stay occupancy 100%,
tier 16, spill 0, limiting max_waves (or better), VGPR rounded-allocation
<= 96.  Any failure prints GATE: FAIL and exits 1.
"""
import argparse
import hashlib
import json
import math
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
}
HERE = os.path.dirname(os.path.abspath(__file__))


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
    if p.returncode != 0:
        entry["stderr_tail"] = (p.stdout or "")[-2000:]
        return entry
    with open(report) as f:
        j = json.load(f)
    tr = j.get("target_resources", {})
    res = tr.get("residency", {})
    lim = res.get("unique_limiting_resource", {}) if isinstance(res, dict) else {}
    vgpr_gran = None
    for row in (j.get("residency_constraints", {}) or {}).get("rows", []) or []:
        if row.get("name") == "amdgpu.vgpr":
            vgpr_gran = row.get("allocation_granularity")
    raw = dig(j, ("target_resources", "vector", "final", "register_count"))
    rounded = (None if raw is None or not vgpr_gran
               else int(math.ceil(raw / vgpr_gran) * vgpr_gran))
    entry.update(
        vgpr=raw,
        vgpr_rounded=rounded,
        vgpr_granularity=vgpr_gran,
        vgpr_overhead=dig(j, ("target_resources", "vector", "final", "overhead_units")),
        sgpr=dig(j, ("target_resources", "scalar", "final", "register_count")),
        lds_bytes=dig(j, ("memory", "local_bytes")),
        occupancy_percent=tr.get("occupancy_percent"),
        limiting_resource=tr.get("limiting_resource"),
        best_tier=res.get("best_tier"),
        resident_tier=res.get("current_tier"),
        reduction_to_next_tier=lim.get("reduction_units_to_next_better_tier"),
        spill_count=dig(j, ("allocation", "spill_count")),
        instruction_count=dig(j, ("emission", "instruction_count")),
        code_byte_count=dig(j, ("emission", "code_byte_count")),
        artifact_bytes=dig(j, ("artifact_size",)),
        hsaco_sha256=sha256_file(hsaco),
    )
    return entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--programs", nargs="+", required=True,
                    help="tag=path pairs, e.g. base=variants/base.loom")
    ap.add_argument("--outdir", default=os.path.join(HERE, "compile"))
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    results, fails = {}, []
    for spec in args.programs:
        tag, path = spec.split("=", 1)
        for rk, root in ROOTS.items():
            e = compile_root(path, root, tag, args.outdir)
            results["%s:%s" % (tag, rk)] = e
            if e.get("rc") != 0:
                fails.append("%s:%s" % (tag, rk))
            if e.get("rc") == 0:
                print("%-10s %-3s vgpr=%-4s(rounded %-4s) sgpr=%-4s lds=%-6s occ=%-4s "
                      "tier=%s/%s spill=%s lim=%-12s icount=%s" %
                      (tag, rk, e.get("vgpr"), e.get("vgpr_rounded"),
                       e.get("sgpr"), e.get("lds_bytes"), e.get("occupancy_percent"),
                       e.get("resident_tier"), e.get("best_tier"),
                       e.get("spill_count"), e.get("limiting_resource"),
                       e.get("instruction_count")))
            else:
                print("%-10s %-3s rc=%s %s" % (tag, rk, e.get("rc"),
                                               e.get("stderr_tail", "")[:120]))
    # ---- provenance: base must reproduce the pinned compile table --------
    # task pins: q1 VGPR 92/occ100/tier16/LDS4352; q2 120/occ75/tier12;
    # q4 172/occ50/tier8
    # tiers are ints (loom-compile reports emit current_tier as int); keep
    # expected and got the same type so consumers can raw-compare
    pinned = {"q1": (92, 100, 16, 4352), "q2": (120, 75, 12, 0),
              "q4": (172, 50, 8, 0)}
    prov_ok, prov_rows = True, []
    for rk, (v, o, t, lds) in sorted(pinned.items()):
        e = results.get("base:%s" % rk, {})
        row_ok = (e.get("rc") == 0 and e.get("vgpr") == v
                  and e.get("occupancy_percent") == o
                  and e.get("resident_tier") == t
                  and (e.get("lds_bytes") or 0) == lds)
        prov_ok = prov_ok and row_ok
        prov_rows.append(dict(kernel=rk, expected=[v, o, t, lds],
                              got=[e.get("vgpr"), e.get("occupancy_percent"),
                                   e.get("resident_tier"), e.get("lds_bytes")],
                              ok=row_ok))
    print("provenance (base vs pinned table):", "OK" if prov_ok else "MISMATCH",
          json.dumps(prov_rows))

    # ---- gate ------------------------------------------------------------
    gate = {}
    q1 = results.get("scaleout:q1", {})
    if q1.get("rc") != 0:
        gate = dict(pass_=False, reason="scaleout q1 did not compile")
    else:
        rounded = q1.get("vgpr_rounded")
        gate = dict(occupancy=q1.get("occupancy_percent"),
                    tier=q1.get("resident_tier"),
                    best_tier=q1.get("best_tier"),
                    spill=q1.get("spill_count"),
                    limiting=q1.get("limiting_resource"),
                    vgpr_raw=q1.get("vgpr"),
                    vgpr_granularity=q1.get("vgpr_granularity"))
        ok = (q1.get("occupancy_percent") == 100 and q1.get("resident_tier") == 16
              and q1.get("spill_count") == 0
              and (q1.get("limiting_resource") or "").endswith("max_waves")
              and rounded is not None and rounded <= 96)
        gate["rounded_vgpr_le_96"] = dict(value=rounded, ok=bool(rounded is not None and rounded <= 96))
        gate["pass"] = bool(ok)
    rec = dict(compiler=COMPILER, target=TARGET, timeout=TIMEOUT,
               results=results, failures=fails,
               provenance=dict(ok=prov_ok, rows=prov_rows), gate=gate)
    path = os.path.join(args.outdir, "compile-table.json")
    with open(path, "w") as f:
        json.dump(rec, f, indent=2, sort_keys=True)
        f.write("\n")
    print("\nGATE:", "PASS" if gate.get("pass") else "FAIL", json.dumps(gate))
    print("record:", path)
    if fails or not gate.get("pass") or not prov_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()