# W4-C — L1 bridge spec for the patched `inkling_attn_tile` reader (written, NOT run)

Status: **not run in this lane.** The bridge itself was proven able to run a reference
kernel from the w2d patched tree (`bridge/w-global`, `bridge/w-local` — writer, both
PASS). The reader spec is written here instead of executed because its *oracle* is not
an L1.1 deliverable: asserting the reader's `out`/`partial` requires a numpy reference
for the reference tile math (wmma dot + rel_bias + sink/gate + online softmax + the
partial-split merge protocol) — that oracle is PLAN.md's **L1.2** step ("numeric
equivalence vs an f16 oracle run of the same package"), and no such reference exists in
this lane yet. The L1.1 property of the read path — `vector.extf e4m3->f16` is exact
because the fp8 value set is a subset of f16 — is proven in `oracle/oracle.py` group1
(all 253 finite codes round-trip bit-exactly) and is a property of the conversion pair,
not of the kernel body. The patched reader's compiled artifact is also already hashed
equal to Q2's record (w2d REPORT: `build/tmp_ref/inkling_attn_tile.hsaco` ==
`q2-fp8kv/reports/skel_fp8_attn_tile.hsaco`).

## Exact command

```bash
# from /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w4c-porta-l1/bridge
HSACO=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/build/tmp_ref/inkling_attn_tile.hsaco \
QUAL=/home/austinsr/rocjitsu-venus \
  bash /home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh \
       r-global r-global/spec.json 1800
```

## Spec shape (args verbatim from the launch signature, `attn_tile.loom:209-211`)

```json
{
  "hsaco": "inkling_attn_tile.hsaco",
  "kernel": "inkling_attn_tile",
  "grid":  [<grid_x>, <grid_y>, <grid_z>],
  "block": [128, 1, 1],
  "args": [
    {"type": "index",  "value": <cap_in>},
    {"type": "index",  "value": <span_cap>},
    {"type": "index",  "value": <mode>},            // 0 = from k_act/v_act, 1 = from cache
    {"type": "index",  "value": <global>},
    {"type": "index",  "value": <split_blocks>},
    {"type": "index",  "value": <max_splits>},
    {"type": "index",  "value": <max_blocks>},
    {"type": "index",  "value": <kv_origin>},       // offset arg = i64 slot in the ABI (proven by the writer run)
    {"type": "buffer", "role": "input",  "file": "spans.raw"},
    {"type": "buffer", "role": "input",  "file": "rows.raw"},
    {"type": "buffer", "role": "input",  "file": "state.raw"},          // the fp8 cache the writer produced (reuse bridge/w-global/state.raw)
    {"type": "buffer", "role": "input",  "file": "q.raw"},              // view<[cap]x3072xf32>      (attn_tile.loom:316)
    {"type": "buffer", "role": "input",  "file": "r.raw"},              // view<[cap]x384xf32>       (:317)
    {"type": "buffer", "role": "input",  "file": "k_act.raw"},          // view<[cap]x1024xf16>      (:42)
    {"type": "buffer", "role": "input",  "file": "v_act.raw"},          // (:42 sibling, mode 0)
    {"type": "buffer", "role": "input",  "file": "rel_bias.raw"},       // view<1024x16xf32>         (:109)
    {"type": "buffer", "role": "input",  "file": "sink.raw"},           // view<[cap]x24xf32>        (:318)
    {"type": "buffer", "role": "input",  "file": "gate.raw"},           // view<[cap]x3072xf32>      (:319)
    {"type": "buffer", "role": "output", "file": "out.raw",     "size_bytes": <cap*3072*4>},   // :320
    {"type": "buffer", "role": "output", "file": "partial.raw", "size_bytes": <partial_elements*4>}  // :521 formula
  ]
}
```

`grid_x/y/z`, `cap_in`, `split_blocks`, `max_splits` and `partial_elements` are a
function of the launch recipe in `dispatch/model.loom` (per-span x per-head x
per-split); the reader run should reuse one fixture row from the writer fixture (cap=8,
span_cap=1) so `state.raw` is exactly the bytes whose oracle is already checked.

## Expected acceptance numbers (pre-registered)

1. launch rc 0, all output buffers copy back;
2. `out.raw` vs the L1.2 numpy reference: per-head rel L2 ≤ the tolerance in
   REPORT.md §Tolerance (≤ 4.5e-2 mean, ≤ 7.0e-2 max);
3. differential variant (cheaper, exact): run the **pristine** f16 reader
   (`build/tmp_ref_ref/inkling_attn_tile.hsaco`) with an f16 state holding
   `fp8_e4m3_decode(state.raw)` values at the f16 page layout and identical q/r/bias —
   the two `out.raw` should be **bit-identical** (the patched reader sees exactly the
   f16 values the pristine reader sees; any difference is a port bug, not numerics).
   This variant needs only the layout remap 8192 B fp8 sub-block -> 16384 B f16
   sub-block and no numpy attention oracle, so it is the recommended next-run.
