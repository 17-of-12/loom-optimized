#!/usr/bin/env python3
"""gen_shape.py — generate an l1 fixture that the shared generator does not ship.

Imports the canonical input generator
(scripts/rocjitsu-qual/loom-bridge/gen_split_inputs.py) and injects extra
SHAPES entries, so the buffers/spec are byte-for-byte what the bridge expects
(identical packing, identical seed rule) without editing the shared script.

Shape rationale (l1-full4) — the shipped `l1-4sess` fixture has single-token
spans at pos 2000/3000/1/1100, so the per-workgroup chunk is 8/12/1/8 keys and
the page it covers always has n_in_pg != 16: `scf.if %full_pg` is false for
every workgroup and the 4 KiB LDS staging arm never executes (confirmed by the
dispatch mix reporting lds=0). The deployed benchmark shape (4x192K) does run
it. `l1-full4` keeps the same workgroup count (4 spans x 8 kh x 256 sp) but puts
every span at pos = 4096k-1, so chunk = 16k and each workgroup covers whole
16-key pages: the LDS arm runs, and the far/near split keeps the same 3:1 mix of
far (LDS) to near (scalar) pages that l1-4sess has.

Usage: gen_shape.py <shape> <workdir> [hsaco_name]
"""
import sys

sys.path.insert(0, "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge")
import gen_split_inputs as G  # noqa: E402

EXTRA = {
    # Every span at pos 4096*k-1 -> n_keys = 4096*k -> s_eff 256 -> chunk 16*k
    # keys per workgroup, i.e. exactly k whole 16-key pages, so n_in_pg == 16
    # and scf.if %full_pg is TRUE. pool 16384 = 1024 pages x 16 keys, so the
    # origins map (blocks=1024, the maximum for that pool) covers all four.
    "l1-full4": {
        "kind": "l1",
        "kernel": "g_ink_attn_split_span_l1",
        "tokens": 4, "spans": 4, "blocks": 1024, "pool": 16384, "layer": 0,
        "spans_spec": [(1, 4095, 0, 0), (1, 8191, 0, 1),
                       (1, 12287, 0, 2), (1, 16383, 0, 3)],
    },
    # One span, pos 4095, chunk 16: 192 of the 256 splits are far (LDS arm),
    # 64 are near (scalar tail) - the cheapest fixture that is LDS-dominated.
    "l1-full1": {
        "kind": "l1",
        "kernel": "g_ink_attn_split_span_l1",
        "tokens": 1, "spans": 1, "blocks": 256, "pool": 4096, "layer": 0,
        "spans_spec": [(1, 4095, 0, 0)],
    },
}
G.SHAPES.update(EXTRA)


def main() -> int:
    shape, workdir = sys.argv[1], sys.argv[2]
    hsaco = sys.argv[3] if len(sys.argv) > 3 else "kernel.hsaco"
    sys.argv = ["gen_split_inputs.py", workdir, shape, "--spec",
                "%s/spec.json" % workdir, "--hsaco", hsaco]
    G.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
