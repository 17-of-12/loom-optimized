#!/usr/bin/env python3
"""census_ours.py — full per-kernel census of OUR clean decode step (1,982 dispatches) with grids.

Input (read-only): tools/c2/refbase-20261215/w2c-our-attr/dispatches.json, the dispatch-events pager
output for the same capture casper-profwin-20261214 profiled (86,837 records, span 31.26 s,
bundle sha256 d9471d38...). Window 80974:82956 is the window analyze.py of casper-profwin-20261214
used for its "clean" step, so the family totals must agree with its evidence/analysis.json.

Writes evidence/our_census.json and prints the dense/mv rows.
"""
import collections, hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2c-our-attr/dispatches.json"
OUT = os.path.join(HERE, "evidence", "our_census.json")
A, B = 80974, 82956          # the clean-step window casper-profwin-20261214/analyze.py used


def fam(k):
    """The casper-profwin-20261214 family map, verbatim, so the totals are comparable."""
    if ("attn" in k) or ("attention" in k):
        return "attention"
    if "moe" in k:
        return "moe"
    if k.startswith(("g_mv_", "g_gemm", "g_head", "g_quant", "g_embed", "g_token")):
        return "dense/mv"
    if ("kv_" in k) or ("swa_" in k):
        return "kv-store/commit"
    return "norm/other"


rows = json.load(open(SRC))
seg = rows[A:B]
busy = sum(r["end"] - r["start"] for r in seg)
per = collections.defaultdict(lambda: {"n": 0, "ns": 0.0, "grids": collections.Counter(),
                                       "workgroups": collections.Counter()})
for r in seg:
    e = per[r["kernel"]]
    e["n"] += 1
    e["ns"] += r["end"] - r["start"]
    e["grids"][r["grid"]] += 1
    e["workgroups"][r["workgroup"]] += 1

fam_ms = collections.defaultdict(float)
fam_n = collections.Counter()
for k, e in per.items():
    fam_ms[fam(k)] += e["ns"] / 1e6
    fam_n[fam(k)] += e["n"]

out = {
    "source": SRC,
    "source_sha256": hashlib.sha256(open(SRC, "rb").read()).hexdigest(),
    "window": [A, B],
    "n": len(seg),
    "busy_ms": busy / 1e6,
    "family": {f: {"ms": fam_ms[f], "launches": fam_n[f]} for f in fam_ms},
    "kernels": {k: {"n": e["n"], "ms": e["ns"] / 1e6,
                    "us_per_call": e["ns"] / 1e3 / e["n"],
                    "family": fam(k),
                    "grids": dict(e["grids"]), "workgroups": dict(e["workgroups"])}
                for k, e in sorted(per.items(), key=lambda kv: -kv[1]["ns"])},
}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(out, open(OUT, "w"), indent=1, sort_keys=False)

print(f"records={len(rows)} step={len(seg)} busy_ms={busy/1e6:.4f}")
for f in sorted(out["family"], key=lambda f: -out["family"][f]["ms"]):
    v = out["family"][f]
    print(f"  {f:18s} {v['ms']:8.3f} ms {v['launches']:5d} launches")
print("\ndense/mv kernels:")
for k, e in out["kernels"].items():
    if e["family"] == "dense/mv":
        print(f"  {k:32s} n={e['n']:4d} {e['ms']:8.4f} ms {e['us_per_call']:7.2f} us/call "
              f"grid={e['grids']} wg={e['workgroups']}")