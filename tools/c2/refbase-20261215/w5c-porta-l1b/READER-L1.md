# READER-L1 — `inkling_attn_tile` run in the rocjitsu emulator (lane W5-C, 2026-12-15)

Implements `../w4c-porta-l1/bridge/attn_tile-spec.md`, which W4-C wrote but **never ran**. It
offered two first variants and named the first as recommended ("bit-identical differential vs the
pristine f16 reader"); that is what W5-C ran, and it is the strongest of the two because it needs no
new oracle: any difference between the two arms can only be the port. The oracle-expected variant
(`L1.2`, a numpy reference for the tile math) is still open — see *What this does not cover*.

## 1. What ran (3 runs, all rc 0)

| work dir | kernel binary (hsaco sha256) | purpose |
|---|---|---|
| `bridge/r-fp8-global` | `2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14` (29 664 B, patched `tmp_ref` build, = Q2 `skel_fp8_attn_tile.hsaco`) | the port's fp8 reader |
| `bridge/r-f16-global` | `c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741` (25 568 B, pristine `tmp_ref_ref` build) | the reference f16 reader |
| `bridge/r-fp8-mutate` | `2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14` | sensitivity control (§5) |

```
$ QUAL=/home/austinsr/rocjitsu-venus \
    bash /home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh \
         "$PWD" "$PWD/spec.json" 1200                      # run from each work dir
DEVICE name=AMD Radeon AI PRO R9700 arch=gfx1201 cus=32 wave=32 lds_kb=64 global_mem_gi=29.9 uuid=36393934626638323538363632633030
harness: ok kernel=inkling_attn_tile grid=[1,24,1] block=[128,1,1] args=20
```
(stdout per run: `OK kernel=inkling_attn_tile grid=1,24,1 block=128,1,1`; wall time 0.23 s per run;
full manifest with every spec, sha and plugin-log hash: `records/bridge-runs.json`)

Grid/block derivation from the source, not copied from W4-C's writer spec: `grid_x` = tile count =
`ceil(len/16)` = 1 (`@inkling_attn_find_tile`: `tiles = (length+15)/16`), `grid_y` = 24 query heads
(`%head = min(wg_y, 23)`), `grid_z` = 1 (mode 0 ignores the split axis: `%sb0 = %b_lo`,
`%sb1 = %b_end` for every `wg_z`), `block` = 128 = `@inkling_attn_tile`'s `workgroup_size(%threads
= 4×32)`. All 20 launch args in signature order (`attn_tile.loom:211`): 7 `index`, 1 `offset`,
12 `buffer` (10 inputs, 2 outputs) — the shape W4-C's spec doc prescribes.

## 2. The fixture (`bridge/gen_reader_inputs.py` → `bridge/fixtures.json`)

One fixture set, byte-identical in both arms except `%state`:

| input | bytes | note |
|---|---|---|
| `state.raw` (fp8 arm) | 131 072 | **sha `3b418cce664ce5c2cec27093cce0717bd72cd5668bb6dcf58ad0cbbc56ef5fd7` = the exact page W4-C's writer run put in `w4c-porta-l1/bridge/w-global/state.raw`**, and equal to the page regenerated locally from the oracle encoder (`local_expected_fp8_page_sha256` in `fixtures.json`) |
| `state.raw` (f16 arm) | 262 144 | the same cache re-laid out at the f16 page layout: f16 **element i = `fp8_e4m3_decode`(fp8 byte i)** — the 8 192 B fp8 sub-block → 16 384 B f16 sub-block remap the spec prescribes (f16 element index == fp8 byte index, since the sub-block sizes differ by exactly the element size). sha `615f561093fd79fb18286f8642f5663ebfd49cb9851cdcf5740ce927298ab3e3` |
| `k_act.raw`, `v_act.raw` | 16 384 each | sha-identical to W4-C's (`3782b24cd8ae…`, `8a5f2b3bf16d…`) — regenerated with the same seed 20261215 and draw order, then hash-compared |
| `rows.raw` | 44 | sha-identical to W4-C's (`d02622f2b775…`): row 0 record + page map `{page 0}` at byte 40 |
| `spans.raw` | 48 | header `{count 1, live 8}` + record `{first 0, len 8, wlo 0, whi 0, pos 8, row 0}` |
| `q.raw` `r.raw` `sink.raw` `gate.raw` `rel_bias.raw` | 98 304 / 12 288 / 768 / 98 304 / 65 536 | seeded (`SEED+1`), same bytes in both arms |
| `out.raw` `partial.raw` (outputs) | 98 304 / 13 056 | `init 0xAA` in both arms so an unwritten region is detectable |

Index args: `cap_in 8, span_cap 1, mode 0 (prefill), global 1, split_blocks 1, max_splits 1,
max_blocks 1, kv_origin 0`.

**Why `pos = 8` and not `0`** (the one deliberate deviation from W4-C's writer fixture): the reader
reads keys `< pos0` from the cache and keys `≥ pos0` from `k_act`/`v_act`. With `pos0 = 0` every
visible key would come from the activations and `out.raw` would be blind to the KV bytes — the
differential would pass even if the fp8 load path returned garbage. With `pos0 = 8, len = 8` the
visible key range is 8…15 while `kmin = 0`, so keys 0…7 are staged **from the cache** and 8…15 from
the activations: both staging paths exercised *and* the cache values feed the mma. All indices stay
in range (`tok = min(begin+rel, cap-1)` ≤ 7 ✓; `q_col = row_head*128+channel` ≤ 3071 ✓; the fp8
view `cache_off + kvh*16384 + kind*8192 + 8192` ≤ 131 072 ✓ exactly; the f16 view ≤ 262 144 ✓ exactly).

## 3. The gate — bit-identical, not "close"

`bridge/check_reader_pair.py` → `records/reader-pair-check.json`:

```
"gate": "PASS"
"out_raw_fp8_vs_f16": {
  "bytes_a": 98304, "bytes_b": 98304,
  "sha_a": "00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777",
  "sha_b": "00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777",
  "identical": true,
  "n_values": 24576, "n_finite_both": 24576, "n_nan_a": 0, "n_nan_b": 0,
  "max_abs_diff": 0.0, "max_rel_diff": 0.0, "mean_rel_diff": 0.0, "rel_l2": 0.0,
  "values_differing": 0 }
"partial_raw_fp8_vs_f16": { "identical": true, "bytes_a": 13056, "bytes_b": 13056, ... }
```

* The two `out.raw` are the **same 98 304 bytes** (24 576 f32 values, all finite, 0 differing). This
  is the expected result: the port's only change on the read path is `vector.extf f8E4M3 → f16`,
  which is exact, so the fp8 arm must reproduce the f16 arm's numbers exactly. A near-miss would
  have been a port bug; there is none.
* `out.raw` is genuinely written and not the init fill: 24 573 distinct f32 bit patterns out of
  24 576, min −0.15587875, max 0.14699852, mean −2.258e−4 (and ≠ sha of the 0xAA fill).
* `partial.raw` is the untouched `0xAA` fill in both arms — consistent with mode 0 (prefill writes
  the partial only on the decode/split path), so the kernel provably took the prefill branch.

## 4. Emulator counters for the two kernel dispatches (`records/plugin-counters.json`)

| | patched fp8 reader | pristine f16 reader |
|---|---|---|
| dispatch id | 14 | 14 |
| grid / workgroup / workgroups | `[128,24,1]` / `[128,1,1]` / 24 | `[128,24,1]` / `[128,1,1]` / 24 |
| waves per workgroup | 4 | 4 |
| **wave_instructions** | **345 408** | **305 472** |
| unique mnemonics | 106 | 105 |
| matrix (`v_wmma_f32_16x16x16_f16`) | 1 / 1 536 | 1 / 1 536 |
| lds family | 7 / 23 616 | 7 / 23 616 |
| global family | 8 / 10 656 | 8 / 10 656 |
| `global_load_b128` / `b64` / `b32` | 4 992 / 1 632 / 1 440 | 6 528 / 96 / 1 440 |
| `v_cvt_f16_f32_e32` / `v_bfe_u32` | 14 592 / 14 592 | 2 304 / 2 304 |
| wall / MIPS | 0.0530 s / 6.52 | 0.0324 s / 9.42 |

One extra mnemonic in the fp8 binary and 39 936 extra wave instructions (+13.1 %), concentrated
exactly where the port changed: 6.3× as many f32→f16 conversions (`v_cvt_f16_f32_e32` 14 592 vs
2 304 — the `vector.extf` on the e4m3 lanes and the f32 rescale path) plus 6.3× more `v_bfe_u32`
(bit-field extract, the e4m3 decode sequence) and a shift of the load widths from 16 B to 8 B
(`global_load_b128` 4 992 vs 6 528, `global_load_b64` 1 632 vs 96) because the KV elements are 1 B
instead of 2 B. The matrix family (1 536 `v_wmma_f32_16x16x16_f16`), the LDS family (23 616) and the
global *byte* totals are identical — the same tile math over the same amount of data, reached with a
different element path.

## 5. Sensitivity control (`bridge/r-fp8-mutate`, `records/mutation-control.json`)

A bit-identical differential can still be vacuous if the arm never reads the bytes in question. So
the patched run was repeated on a fixture with **one** fp8 code changed —
`state.raw` byte 0 (token 0, kv head 0, K kind, row 0) `0x3e → 0x38` (e4m3 +0.25):

```
"out_unmutated_sha": "00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777",
"out_mutated_sha":   "8270a411a17ed3c39090c54c6a2ef84c7854eee669212b8902c3ee56d9283a7e",
"values_changed": 3072, "of_values": 24576,
"changed_tokens": [0,1,2,3,4,5,6,7], "changed_query_heads": [0,1,2],
"max_abs_change": 0.0021463073790073395, "max_rel_change": 27.343921661376953
```

3 072 = 8 tokens × 3 query heads × 128 dims, and the changed heads are exactly **{0,1,2}** — the
three query heads that share kv head 0 under the GQA 3:1 mapping. One K byte reaches exactly its own
head group and nothing else: the patched reader's output is a function of the fp8 page, addressed per
the patched layout. (That `0x3e` is what the oracle encoder produced for that K value, and the arm
also agrees with W4-C's writer byte-for-byte.)

## 6. What this does **not** cover

1. **`L1.2` oracle for the tile math** — no numpy reference for the tile kernel here; the gate is
   patched-vs-pristine binary equality, not "the math is right". (W4-C's oracle covers the fp8
   round-trip and attention math, and the tile kernel is unchanged in its math.)
2. **The decode / split arm** — mode 1 (`dc_single`, `len == 1`) and the `partial.raw` accumulation
   path never executed (the partial stayed at its init fill).
3. **The pool arm with a non-zero `kv_origin`** — both arms used page 0 (`kv_origin = 0`), where the
   global and local address formulas coincide; the `(visit/6)*pool_bytes` vs `(visit − visit/6)*
   ring_visit` divergence (checked statically by L0 A5) is not exercised dynamically.
4. **Multi-span / multi-tile grids** — 1 span, 1 tile, 8 tokens; a 16-token tile and the
   masked-tail path (`pad_rows` → `0xFF` staged keys) are covered only by the arm where the tail is
   empty.
5. **3 of the 9 build roots still don't compile** (Pre-existing findings #2) — Port A's L1 for
   `inkling_capture_rows` / `inkling_fork_state` / `inkling_prep_spans` cannot exist until the
   upstream `config.decl` blockage clears.
6. **`w-local` reader** — W4-C ran the writer in both `w-global` and `w-local`; the reader pair here
   is the `global` variant (page-map addressing) only.
