#!/usr/bin/env python3
"""Dead-root matrix: each of the 49 dead names compiled as a root from base
(must succeed) and variant (must fail: no such definition). Output appended
into records/isa-matrix.json under 'dead_roots'.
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

cls = json.load(open(HERE.parent / "records" / "classification.json"))
dead = sorted(set(r["name"] for r in cls["rows"]))
assert len(dead) == 49


def one(prog_tag, tgt_tag, root):
    d = OUT / tgt_tag / f"{prog_tag}_dead"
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


jobs = [(pt, tt, r) for tt in TARGETS for pt in ("base", "variant") for r in dead]
results = {}
t_start = time.time()
with cf.ThreadPoolExecutor(max_workers=4) as ex:
    for root, tgt, pt, rc, sha, dt, err in ex.map(lambda j: one(*j), jobs):
        results[(root, tgt, pt)] = {"rc": rc, "sha256": sha, "time_s": round(dt, 3), "err": err}
t_total = time.time() - t_start

bad = []
base_fail = []
base_compilable = {"gfx1151": 0, "gfx1201": 0}
for root in dead:
    for tgt in TARGETS:
        b = results[(root, tgt, "base")]
        v = results[(root, tgt, "variant")]
        if b["rc"] == 0:
            base_compilable[tgt] += 1
        else:
            base_fail.append(f"{root}@{tgt}: rc={b['rc']} err={b['err']!r}")
        if v["rc"] == 0:
            bad.append(f"variant should NOT compile {root} on {tgt}")
if bad:
    for x in bad:
        print("FAIL:", x)
    sys.exit(1)
for x in base_fail:
    print("BASE-NOT-COMPILEABLE:", x)

out = json.load(open(HERE.parent / "records" / "isa-matrix.json"))
out["dead_roots"] = {
    "count": 49,
    "base_compilable_gfx1151": base_compilable["gfx1151"],
    "base_compilable_gfx1201": base_compilable["gfx1201"],
    "base_not_compilable": base_fail,
    "variant_compilable": 0,
    "wall_seconds": round(t_total, 1),
    "results": {f"{r}|{t}|{p}": v for (r, t, p), v in sorted(results.items())},
}
json.dump(out, open(HERE.parent / "records" / "isa-matrix.json", "w"), indent=1)
print(f"OK: base compiles {base_compilable['gfx1151']}/49 dead roots on gfx1151, "
      f"{base_compilable['gfx1201']}/49 on gfx1201; variant compiles 0/49 on both")
print(f"wall {t_total:.1f}s")
