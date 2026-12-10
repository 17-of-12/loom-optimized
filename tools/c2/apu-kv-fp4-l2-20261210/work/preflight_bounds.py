#!/usr/bin/env python3
"""Step 2 preflight: the L1 harness's bound-aware check (bounds.py) on the
capture-pair programs, deck worst case.

Shape (from tools/c2/apu-kv-fp4-deck-20261209/records/gate-fp4v-own-vs-pair-storage.json):
  context 196,608 | pool 4,194,304 | layer 7 | tokens = context | identity page map.

Arithmetic pinned here (not re-derived at run time):
  fp4: record 1,104 B = K half 528 B (512 payload + 8 e8m0 + 8 pad) + V half
       576 B (512 payload + 64 e8m0); position row 8 x 1,104 = 8,832 B vs fp8
       16,384 B; deck footprint 4 x 196,608 x 8,832 = 6,945,767,424 B;
       pool 4,194,304 -> arena 4,194,304 x 8 x 1,104 = 37,044,092,928 B.
  fp8: 16 planes x 1,024 B = 16,384 B/position; pool 4,194,304 ->
       arena 4,194,304 x 16 x 1,024 = 68,719,476,736 B (the 64 GiB bench).

The KV kernels (g_ink_kv_prep_store, g_ink_attention_flash2_far,
g_ink_attention_flash2_ts2) are addressed from the program itself via
bounds.kernel_geometry (pos_bytes, view, addressing model) -- no geometry is
hard-coded for a kernel. The arena size per arm is the KV POOL REGION of
@llm_storage (allocation slot 1): the private row region follows it and the
KV kernels cannot reach it (offset (pair*pool+slot)*pos_bytes < pool*8*pos_bytes).

Exit 0 with records/preflight-bounds.json on acceptance; on any refusal the
refusal is printed verbatim and the exit code is 1 (a refusal is a stop).
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(CAMPAIGN), "apu-l1-harness-20261206", "work")
sys.path.insert(0, HARNESS)
import bounds as bnd  # noqa: E402
from bounds import BoundsRefusal  # noqa: E402

import numpy as np  # noqa: E402

KINDS = {
    "kv_prep_store": "g_ink_kv_prep_store",
    "far": "g_ink_attention_flash2_far",
    "ts2": "g_ink_attention_flash2_ts2",
}

SHAPES = {
    "context": 196608,
    "pool": 4194304,
    "layer": 7,
}
ARENA = {  # the KV pool region of @llm_storage at pool = 4,194,304
    "fp4": 4194304 * 8 * 1104,   # 37,044,092,928
    "fp8": 4194304 * 16 * 1024,  # 68,719,476,736
}
assert ARENA["fp4"] == 37044092928 and ARENA["fp8"] == 68719476736

PROGRAMS = [
    ("pkg-fp8", os.path.join(HERE, "pkg-fp8/program/llm.loom"), "fp8"),
    ("pkg-fp4", os.path.join(HERE, "pkg-fp4/program/llm.loom"), "fp4"),
    ("arm-fp8", os.path.join(HERE, "arm-fp8/program/llm.loom"), "fp8"),
    ("arm-fp4", os.path.join(HERE, "arm-fp4/program/llm.loom"), "fp4"),
]


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    ctx, pool, layer = SHAPES["context"], SHAPES["pool"], SHAPES["layer"]
    blocks = (ctx + 15) // 16
    assert blocks == 12288
    origins = np.zeros(10 + blocks, dtype=np.int64)
    origins[10:10 + blocks] = np.arange(blocks, dtype=np.int64)  # identity map
    sh = {"tokens": ctx, "context": ctx, "pool": pool, "layer": layer,
          "blocks": blocks}

    out = {
        "schema": "fp4l2-preflight-bounds/1",
        "harness": HARNESS,
        "shape": dict(sh, page_map="identity",
                      far_max_f=ctx,  # the full context as the far bound
                      deck_record="tools/c2/apu-kv-fp4-deck-20261209/records/gate-fp4v-own-vs-pair-storage.json"),
        "programs": {},
    }
    failures = []
    for tag, prog, fmt in PROGRAMS:
        arena = ARENA[fmt]
        spec = {"kernel": None, "args": [{"type": "buffer", "name": "arena",
                                          "size_bytes": arena}]}
        per = {"sha256": sha256(prog), "format": fmt, "arena_bytes": arena,
               "kernels": {}}
        for kind, sym in KINDS.items():
            try:
                geom = bnd.kernel_geometry(prog, sym)
                bound = bnd.stage_bound(kind, sh, origins, geom, far_max_f=ctx)
                bound["spec_kernel"] = sym
                verdict = bnd.check_spec(spec, bound)
                per["kernels"][kind] = {
                    "symbol": sym,
                    "pos_bytes": geom["pos_bytes"],
                    "view_bytes": geom["view_bytes"],
                    "addressing": geom["addressing"]["model"],
                    "max_physical": bound["max_physical"],
                    "max_offset": bound["max_offset"],
                    "arena_bytes": arena,
                    "margin": verdict["margin"],
                    "verdict": verdict["verdict"],
                }
            except BoundsRefusal as r:
                failures.append((tag, kind, str(r)))
                per["kernels"][kind] = {"symbol": sym, "refusal": str(r)}
        out["programs"][tag] = per

    out["verdict"] = "pass" if not failures else "refused"
    dest = os.path.join(CAMPAIGN, "records", "preflight-bounds.json")
    with open(dest, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    for tag in out["programs"]:
        k = out["programs"][tag]["kernels"]
        worst = max(v["max_offset"] for v in k.values() if "max_offset" in v)
        print("%-8s %s: all pass  max_offset %s  arena %s" % (
            tag, out["programs"][tag]["format"], format(worst, ","),
            format(out["programs"][tag]["arena_bytes"], ",")))
    if failures:
        print("\nREFUSED (stop):")
        for tag, kind, msg in failures:
            print("  %s / %s: %s" % (tag, kind, msg))
        sys.exit(1)
    print("\npreflight: ACCEPTED for all four programs; record %s" % dest)


if __name__ == "__main__":
    main()
