#!/usr/bin/env python3
"""make_variant.py — produce the one variant program file for this lane.

Change (and only change): the split kernel's grid z dimension, from the
constant 256 to the context-bounded value

    %splits = min(ceil(%context / 8), 256)          # ceil via (c+7)/8

mirroring the device-side per-span formula in the kernel body
(%s_eff = min(ceil(n_keys/8), 256), n_keys = start+1). The host value is
derived from the deck's llm.context config value (in scope as %context in
both @llm_advance and @llm_verify, the only two roots that launch the
kernel); the deck invariant n_keys <= context makes it an upper bound on
every span's s_eff, so no live split is ever unlaunched and the combine
kernels (which read only splits [0, s_eff)) never see an unwritten entry.

The topology checker rejects an unbounded grid expression, so the def
assumes the card's context range 16 <= %context <= 1048576 (the deck's
context config is a constant per model; the card's is 196,608). A deck
with context < 16 would mis-derive %splits: out of the supported range of
this variant. Empty spans (n_keys = 0) are covered by the pre-registered
s_eff = max(ceil(n_keys/8), 1) = 1: one identity-writing split launches
instead of zero (conservative, never drops a live entry).

Edits (exact-text, fail-closed on count):
  1. kernel.def signature: (%spans: index) -> (%spans: index, %context: index)
     + grid workgroups(%spans, %cKH, %cS) -> workgroups(%spans, %cKH, %splits)
  2. all 16 launch sites:  [%spans] -> [%spans, %context] AND the trailing
     formal-type list [index] -> [index, index] (the list carries one entry
     per def formal; two formals with one type entry is a parse error).

Usage: make_variant.py <base.llm> <out.llm>
"""
import sys

BASE_DEF = """kernel.def export("g_ink_attn_split_span_l1") @g_ink_attn_split_span_l1(%spans: index) {
  %c1 = index.constant 1 : index
  %cKH = index.constant 8 : index
  %cS = index.constant 256 : index
  %lanes = index.constant 96 : index
  kernel.launch.config workgroups(%spans, %cKH, %cS) workgroup_size(%lanes, %c1, %c1) : index
}"""

VARIANT_DEF = """kernel.def export("g_ink_attn_split_span_l1") @g_ink_attn_split_span_l1(%spans: index, %context: index) {
  %c1 = index.constant 1 : index
  %c7 = index.constant 7 : index
  %c8 = index.constant 8 : index
  %cKH = index.constant 8 : index
  %cS = index.constant 256 : index
  %lanes = index.constant 96 : index
  %ctx = index.assume %context [range(%context, 16, 1048576)] : index
  %ctx8 = index.add %ctx, %c7 : index
  %s_need = index.div %ctx8, %c8 : index
  %splits = index.min %s_need, %cS : index
  kernel.launch.config workgroups(%spans, %cKH, %splits) workgroup_size(%lanes, %c1, %c1) : index
}"""

BASE_LAUNCH = "kernel.launch @g_ink_attn_split_span_l1[%spans]("
VARIANT_LAUNCH = "kernel.launch @g_ink_attn_split_span_l1[%spans, %context]("
TAIL = (" : [index](index, index, index, index, index, buffer, buffer, "
        "buffer, buffer, view<65536xi8>, buffer, buffer, buffer, buffer)")
TAIL_VAR = (" : [index, index](index, index, index, index, index, buffer, "
            "buffer, buffer, buffer, view<65536xi8>, buffer, buffer, buffer, "
            "buffer)")
FSLOTS = (5, 11, 17, 23, 29, 35, 41, 47)


def main() -> int:
    base_path, out_path = sys.argv[1], sys.argv[2]
    src = open(base_path).read()

    n_def = src.count(BASE_DEF)
    assert n_def == 1, "expected exactly 1 kernel.def match, got %d" % n_def
    n_launch = src.count(BASE_LAUNCH)
    assert n_launch == 16, "expected 16 launch sites, got %d" % n_launch
    assert VARIANT_DEF not in src and VARIANT_LAUNCH not in src

    out = src.replace(BASE_DEF, VARIANT_DEF)
    n_sites = 0
    for f in FSLOTS:
        old = (f"kernel.launch @g_ink_attn_split_span_l1[%spans](%t, %spans, "
               f"%blocks, %pool, %fslot_{f}, %metadata, %origins, %q, %r_buf, "
               f"%rbias_{f}, %arena, %pm, %pl, %po)" + TAIL)
        new = (f"kernel.launch @g_ink_attn_split_span_l1[%spans, %context](%t, "
               f"%spans, %blocks, %pool, %fslot_{f}, %metadata, %origins, %q, "
               f"%r_buf, %rbias_{f}, %arena, %pm, %pl, %po)" + TAIL_VAR)
        c = out.count(old)
        assert c == 2, "fslot_%d: expected 2 launch lines, got %d" % (f, c)
        out = out.replace(old, new)
        n_sites += c
    assert n_sites == 16
    assert out.count(VARIANT_DEF) == 1 and out.count(VARIANT_LAUNCH) == 16
    assert BASE_LAUNCH not in out
    with open(out_path, "w") as f:
        f.write(out)
    print("variant written: %s" % out_path)
    print("edits: 1 kernel.def + %d launch sites" % n_launch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
