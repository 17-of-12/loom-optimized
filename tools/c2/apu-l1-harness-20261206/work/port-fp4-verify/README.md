# port-fp4-verify: host-side verification of the fp4 pair_record port

Ported into this shared L1 harness (commit: "apu-l1-harness-20261206: port the
fp4 pair_record row model ..."):

| file        | sha256 (first 12) | source                                        |
|-------------|-------------------|-----------------------------------------------|
| gen_inputs.py | f7488de1...      | commit 05879e1 tools/c2/apu-kv-fp4q-20261209/work/l1/gen_inputs.py (byte-identical) |
| chain3.py     | 002aa70c...      | same commit, .../l1/chain3.py (byte-identical) |
| bounds.py     | 5405bca4...      | same commit, .../l1/bounds.py (byte-identical) |
| oracle.py     | (4 lines differ) | same commit, .../l1/oracle.py -- see below    |

`chain-gate.py`, `chain_metric.py`, `controls.py` were already identical.

## The oracle.py deviation (4 code lines)

The fp4q copy slices the half's non-payload region as `bytes[payload:bytes]`:
for the K half (528 B = 512 payload + 8 e8m0 scale + 8 pad) that is 16 bytes,
so `fp4_record_decode` refuses with "payload 1024 values vs 16 scale bytes x
128 elems" and `fp4_record_bytes` hits a (8,) into (16,) broadcast error. The
shared-harness copy slices `bytes[payload:payload+scale]` (8 bytes) in
`fp4_record_bytes` (K and V), `fp4_record_decode`'s half(), and `_half_decode`;
the K pad stays zero. The V half is unaffected (payload+scale == bytes there).
The chain3 scoring path never calls these functions (it scores through the
1,024 B carrier view), so the fp4q A/B arm device runs were not exercising the
defective slice; this fix makes the host-side fp4 decode usable for the
follow-up work (host-side decode of the packed e2m1, comparison against the
fp8 reader).

## What the scripts check (all PASS, 2026-12-09)

- `verify_fixtures.py` (31 checks): fp8 reference fixtures byte/value-identical
  to the pre-port harness (16/18 arrays bit-identical; k_plane/v_plane
  value-identical with dtype f16 -> f32, harmless: every consumer casts to
  f64 and e4m3 values are exact in both); fp4f program (dc22eaf7) builds its
  11,305,408 B pair_record arena with no ARENA_ROW_MODEL refusal, finite
  k/v planes, finite fp4_record decode, record encode/decode round-trip within
  the e2m1 0.25*scale bound, K pad zero; clean `gen_inputs: REFUSE:
  ARENA_ROW_MODEL / ARENA_ADDRESSING` dies instead of reshape tracebacks; the
  pre-port code (extracted from git at $L1_OLD_REV, default d02af03) still
  fails the fp4 program; e2m1/e8m0 unit checks against the Lean-certified
  values (Lark/NumericFormats.lean).
- `verify_chain3_side.py` (12 checks): chain3.py's host-side pipeline verbatim
  for both maps -- shape_table -> make_arrays -> writer_reference ->
  run_F_model -> kernel_geometry -> stage_bound -> check_spec ->
  expected_arena. fp4 writer bound: model pair_record, verdict pass,
  max_offset 11,305,407 (the last arena byte, matching the committed fp4q A
  arm run record); fp8 reference: plane_major, pass, 20,971,519 of a
  20,971,520 B arena.

Run (from the loom-optimized checkout, host side only, no GPU needed):

    python3 tools/c2/apu-l1-harness-20261206/work/port-fp4-verify/verify_fixtures.py
    python3 tools/c2/apu-l1-harness-20261206/work/port-fp4-verify/verify_chain3_side.py

The `.log` files hold the 2026-12-09 output.

## Why no device stage on 2026-12-09

The loom-bridge device stage cannot run on this host anymore: the rocm-prefix
`libhsa-runtime64.so.1` now requires GLIBC_2.38 and the host is Debian 12
(glibc 2.36). The fp4q2 worktree's 13:24Z writer attempt died at run_bridge.sh
with rc=1 "GLIBC_2.38 not found (required by .../rocm-prefix/rocm/lib/
libhsa-runtime64.so.1)". The last successful device runs of exactly this
harness set pre-date the breakage: the fp4q A arm at 08:28Z (main checkout,
writer 11,258,587/11,305,408 exact, far/ts2 within tolerance, R arm
byte-exact) and the fp8 ref arm on this shared harness at 2026-12-06. Because
gen_inputs/chain3/bounds are byte-identical to the GPU-verified fp4q files and
the oracle deviation is confined to the four decode/encode slice lines above
(exercised by verify_fixtures.py), the device re-run is validation, not a
requirement of the port.
