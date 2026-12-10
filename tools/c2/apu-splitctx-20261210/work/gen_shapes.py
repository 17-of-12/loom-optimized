#!/usr/bin/env python3
"""gen_shapes.py — splitctx shapes: base (grid z=256) and variant (grid
z=C_eff) bridge specs for g_ink_attn_split_span_l1.

The base spec is exactly what the shared bridge generator
(lean-kernel/scripts/rocjitsu-qual/loom-bridge/gen_split_inputs.py) emits:
grid fixed at [spans, 8, 256] regardless of depth.

The variant spec is byte-identical input buffers with spec["grid"][2]
replaced by

    C_eff = min(max over spans of ceil(n_keys / 8), 256),  n_keys = start + 1

i.e. the device-side formula (per-span s_eff in the kernel body) applied to
the longest span of the launch. The Loom-runtime analogue is
min(ceil(context/8), 256) from the deck's llm.context config value; the deck
invariant n_keys <= context makes the host value an upper bound on every
span's s_eff, so no live split is ever unlaunched.

Usage: gen_shapes.py <shape> <workdir> <base|var>
"""
import json
import os
import sys

LB = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge"
sys.path.insert(0, LB)
import gen_split_inputs as G  # noqa: E402

EXTRA = {
    # (from apu-spanl1-attr-20261209/work/gen_shape.py, unchanged: same
    # workgroup count 4x8x256, every span at pos 4096k-1 so chunk = 16k and
    # the LDS staging arm runs; s_eff 256 for all four -> C_eff 256, the
    # unchanged case for the L1 byte-identity gate.)
    "l1-full4": {
        "kind": "l1", "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 1024, "pool": 16384, "layer": 0,
        "spans_spec": [(1, 4095, 0, 0), (1, 8191, 0, 1),
                       (1, 12287, 0, 2), (1, 16383, 0, 3)],
    },
    # Production-like decode: 4 rows, all at depth ctx-1 (n_keys = ctx).
    # ctx 1024: s_eff = ceil(1024/8) = 128 -> C_eff 128 (grid halves).
    "l1-ctx1024": {
        "kind": "l1", "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 128, "pool": 2048, "layer": 0,
        "spans_spec": [(1, 1023, 0, 0), (1, 1023, 0, 1),
                       (1, 1023, 0, 2), (1, 1023, 0, 3)],
    },
    # ctx 8192: s_eff = min(ceil(8192/8), 256) = 256 -> C_eff 256 (unchanged:
    # the cap binds above ctx 2048).
    "l1-ctx8192": {
        "kind": "l1", "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 512, "pool": 8192, "layer": 0,
        "spans_spec": [(1, 8191, 0, 0), (1, 8191, 0, 1),
                       (1, 8191, 0, 2), (1, 8191, 0, 3)],
    },
    # ctx 196608 (the APU deck context): s_eff = 256, C_eff 256, unchanged.
    "l1-ctx196608": {
        "kind": "l1", "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 16384, "pool": 262144, "layer": 0,
        "spans_spec": [(1, 196607, 0, 0), (1, 196607, 0, 1),
                       (1, 196607, 0, 2), (1, 196607, 0, 3)],
    },
    # L1 gate: ctx < 256. s_eff = 32, C_eff 32 - the base over-splits 8x.
    "l1-ctx256": {
        "kind": "l1", "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 32, "pool": 512, "layer": 0,
        "spans_spec": [(1, 255, 0, 0), (1, 255, 0, 1),
                       (1, 255, 0, 2), (1, 255, 0, 3)],
    },
    # L1 gate: mixed depths. Two spans at 255 (s_eff 32), two at 1023
    # (s_eff 128). C_eff = 128 (the longest span binds the grid).
    "l1-mixed128": {
        "kind": "l1", "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 128, "pool": 2048, "layer": 0,
        "spans_spec": [(1, 255, 0, 0), (1, 255, 0, 1),
                       (1, 1023, 0, 2), (1, 1023, 0, 3)],
    },
}
G.SHAPES.update(EXTRA)


def c_eff(shape: str) -> int:
    spec = G.SHAPES[shape]["spans_spec"]
    n = max(s + 1 for (_, s, _, _) in spec)  # n_keys = start + 1
    return min((n + 7) // 8, 256)


def main() -> int:
    shape, workdir, arm = sys.argv[1], sys.argv[2], sys.argv[3]
    assert arm in ("base", "var"), arm
    sys.argv = ["gen_split_inputs.py", workdir, shape,
                "--spec", "spec.json",
                "--hsaco", "kernel.hsaco"]
    G.main()
    p = os.path.join(workdir, "spec.json")
    spec = json.load(open(p))
    if arm == "var":
        g = c_eff(shape)
        spans = spec["args"][1]["value"]
        assert spec["grid"] == [spans, 8, 256], spec["grid"]
        assert 1 <= g <= 256
        spec["grid"][2] = g
        json.dump(spec, open(p, "w"), indent=2)
        print("variant grid z: 256 ->", g)
    return 0


if __name__ == "__main__":
    sys.exit(main())
