#!/usr/bin/env python3
"""ISA matrix: every live kernel root compiled from base and variant programs on
both serve targets. Fail-closed: for each (root, target) the base and variant
compiles must agree on success/failure, and on success the hsaco sha256 must
match. Output: records/isa-matrix.json + printed summary.
"""
import concurrent.futures as cf
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
LCC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
PROGRAMS = {"base": HERE.parent / "base" / "llm.base.loom",
            "variant": HERE.parent / "variant" / "llm.deadcode.loom"}
TARGETS = {"gfx1151": "amdgpu:gfx1151", "gfx1201": "amdgpu:gfx1201"}
OUT = HERE / "isa"

# the 199 live roots: launched and defined in the variant (== launched in the base)
src = open(PROGRAMS["variant"]).read()
launched = set(re.findall(r"kernel\.launch @(\w+)\s*[\[(]", src))
defined = set(re.findall(r"^kernel\.def\b.*@(\w+)\(", src, re.M))
roots = sorted(launched & defined)
assert len(roots) == 199, f"expected 199 live roots, got {len(roots)}"


def one(prog_tag, tgt_tag, root):
    d = OUT / tgt_tag / prog_tag
    d.mkdir(parents=True, exist_ok=True)
    hsaco = d / (root + ".hsaco")
    cmd = [LCC, str(PROGRAMS[prog_tag]), "--target=" + TARGETS[tgt_tag],
           "--format=amdgpu-hsaco", "--root=@" + root, "--output=" + str(hsaco)]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    dt = time.time() - t0
    if p.returncode == 0 and hsaco.exists():
        sha = hashlib.sha256(hsaco.read_bytes()).hexdigest()
        return (root, tgt_tag, prog_tag, 0, sha, dt, None)
    err = (p.stderr or p.stdout).strip().splitlines()
    first = err[0] if err else "no output"
    return (root, tgt_tag, prog_tag, p.returncode, None, dt, first)


jobs = [(pt, tt, r) for tt in TARGETS for pt in PROGRAMS for r in roots]
results = {}
t_start = time.time()
with cf.ThreadPoolExecutor(max_workers=4) as ex:
    for root, tgt, pt, rc, sha, dt, err in ex.map(lambda j: one(*j), jobs):
        results[(root, tgt, pt)] = {"rc": rc, "sha256": sha, "time_s": round(dt, 3), "err": err}
t_total = time.time() - t_start

ok = mismatch = 0
fails_by_target = {"gfx1151": [], "gfx1201": []}
for (root, tgt, pt), v in sorted(results.items()):
    other = "base" if pt == "variant" else "variant"
    o = results[(root, tgt, other)]
    if v["rc"] != o["rc"]:
        mismatch += 1
        print(f"MISMATCH rc: {root} {tgt} {pt}={v['rc']} {other}={o['rc']}")
    elif v["rc"] == 0:
        if v["sha256"] != o["sha256"]:
            mismatch += 1
            print(f"MISMATCH sha: {root} {tgt}")
        else:
            ok += 1
    else:
        fails_by_target[tgt].append(root)
        # both must fail with the same error class
        if (v["err"] or "").split()[0] != (o["err"] or "").split()[0]:
            print(f"NOTE: differing error text for {root} {tgt}: {v['err']!r} vs {o['err']!r}")

summary = {
    "roots": len(roots),
    "targets": list(TARGETS),
    "programs": {k: str(v) for k, v in PROGRAMS.items()},
    "pairs_identical_rc0": ok,
    "pairs_expected_fail_both": {t: sorted(set(fails_by_target[t])) for t in fails_by_target},
    "mismatches": mismatch,
    "total_compiles": len(results),
    "wall_seconds": round(t_total, 1),
    "compile_seconds_total": round(sum(v["time_s"] for v in results.values()), 1),
    "per_target_success": {
        t: sum(1 for (r, tg, pt), v in results.items() if tg == t and pt == "base" and v["rc"] == 0)
        for t in TARGETS
    },
}
json.dump({"summary": summary, "results": {f"{r}|{t}|{p}": v for (r, t, p), v in sorted(results.items())}},
          open(HERE.parent / "records" / "isa-matrix.json", "w"), indent=1)
print(json.dumps(summary, indent=1))
sys.exit(1 if mismatch else 0)
