# MEASURED-RESULTS — apu-prefill-port-20261203

Everything here comes from `work/compile-all.log` (single-kernel `loom-compile 0.3.0`
runs, `--target=amdgpu:gfx1151 --format=amdgpu-hsaco --compile-report=details`, plus
the two whole-program `compile_all_compare.sh` runs) and the `extract.py` rows in that
log.  Sources and their sha256 are in `work/PATCH-log.txt`; the ELF hashes above are
reproduced from `sha256sum` over the produced `.hsaco` files.  No runtime benchmark is
claimed — the service still runs arm A.

## 1. the four builds, side by side

| arm | ts2 source            | `kernel.def` declaration    | instr | code B | mma | valu | gld | cvt | vgpr | LDS B  | hsaco sha (truncated) |
|-----|-----------------------|-----------------------------|-------|--------|-----|------|-----|-----|------|--------|------------------------|
| A   | ours.llm              | `target(@rdna3)`            | 6,462 | 38,544 | 48  | 3,697| 183 | 224 | 249  | 19,456 | `c0c8df71` |
| E   | e_ts2.llm             | *(none — generic)*          | 6,462 | 38,544 | 48  | 3,697| 183 | 224 | 249  | 19,456 | `c0c8df71` (== A) |
| D   | d_rdna3.llm           | `target(@rdna3)`            | 3,597 | 22,212 | 35  | 2,333| 123 | 256 | 244  | 41,984 | `5b9df44f` |
| D′  | d_generic.llm         | *(none — generic)*          | 3,597 | 22,212 | 35  | 2,333| 123 | 256 | 244  | 41,984 | `5b9df44f` (== D) |
| R   | r_nofar.llm           | *(none — generic)*          | 2,823 | 16,060 | 35  | 1,588| 127 | 192 | 244  | 41,984 | `1e0319c4` |
| REF | ref.llm               | *(none — generic)*          | 3,195 | 17,996 | 35  | 1,691| 194 | 192 | 255  | 41,984 | `63069207` |

Rows A and E are the *same ELF* (byte-identical), as are D and D′.  Row R is the donor
body with our epilogue and **f16** KV reads — the control that separates the fp8 tax
from everything else.  Row R also answers the question the reference's own numbers
raise: with the far path removed, the reference body is 2,823 instructions, *not* 3,195.

For arm E, the whole-program compare is the strongest form of the same result:

    ## ours.llm vs e_generic.llm
    # combined hsaco: base 730264 sha 3259a482…  patch 730264 sha 3259a482…
    # RESULT: IDENTICAL — the patch changes no machine code in any compared kernel

while the same tool on the D pair reports `base 730264 / patch 713880 → DIFFERENT`.

## 2. D vs E — the question the task asks

Arm E is the pure `target(@rdna3)`-attribute experiment and it changes **nothing**: the
ELF is byte-identical to arm A, both for ts2 (46,064 B, sha `c0c8df71…`) and for every
other kernel of the program (730,264 B, sha `3259a482…`).  So the 2x instruction count
of arm A is *not* the target profile: it is the body.

D reaches 3,597 instructions with our declaration (`target(@rdna3)`) and 3,597 with the
reference's declaration — byte-identical ELFs again (`5b9df44f…`).  Two consequences:

* the whole 1.80x instruction reduction (6,462 → 3,597) comes from the body port, and
* it is **not** coupled to abandoning `target(@rdna3)`, so the rdna3 pool64 entry keeps
  its declaration and arm E can be dropped from the matrix as a no-op.

## 3. where D's remaining 402 instructions come from (exact arithmetic)

    D       3,597  (fp8 KV, no far, our epilogue, our declaration)
    R       2,823  (f16 KV, no far, our epilogue, donor declaration)   -> fp8 tax  = +774
    REF     3,195  (f16 KV, far path present)                          -> far path = +372
    D - REF  +402  ==  +774 (fp8)  -  372 (far we drop)                (exact)

So arm D lands 12.6% above the reference's instruction count, and the *whole* difference
is the fp8 KV layout plus the far merge we do not have — not sloppiness in the port.
The fp8 tax shows up as it should: `cvt` 192 → 256 (+64 `v_cvt_f16_f32`, the
`vector.extf` of the four fp8 loads per key tile) while `gld` goes 194 → 123 (fp8 rows
are 1,024 B, f16 rows 2,048 B, so the same tile needs fewer, narrower loads — this is
the part of the fp8 path that *pays*).

`../apu-prefill-gemm-20261203` predicted 3,195 instructions for D and +1.46x prefill
(`0.4235 + 0.5765/2.19 = 0.686`).  Feeding the measured 3,597 through the same model:

    attention ratio      6,462 / 3,597      = 1.797
    prefill time ratio   0.4235 + 0.5765 / 1.797 = 0.7443   -> 1.344x prefill

i.e. the fp8 KV costs 1.458 → 1.344 of the predicted gain (−0.114x).  With the pure f16
reference number (2.022x attention) the same formula gives 1.411x, matching the report's
"fallback captures 1.41–1.46x" band — which is the sanity check that the model being
applied is the right one.

## 4. the other two named differences, as measured on ts2

| difference                     | arm A | arm D | source of truth |
|--------------------------------|-------|-------|-----------------|
| `vector.mma` count             | 48    | 35    | report table / both reports |
| `v_cvt_f16_f32` + `v_bfe_u32`  | 224   | 256   | `cvt` column; +64 from the fp8 `vector.extf`, see §3 |
| LDS bytes                       | 19,456| 41,984| the donor's `%rb_lds` 3,072 B + `%b_lks` 19,584 B table pair (22,656 B) is now allocated; occupancy is unchanged at 31% and still `amdgpu.vgpr`-limited (249 → 244 VGPR) |
| `v_mov` + `v_cndmask`          | 1,988 | 1,028 | the 8x16 compare/select mask chain and the duplicated PV path are gone |
| global loads (`gld`)           | 183   | 123   | matches the report's claim that ours and the reference issue the same global-load work per tile; D is *below* the reference's 194 because fp8 rows are half the bytes |

## 5. what is not measured here

* No throughput number.  Nothing was deployed; `./bin/status` still reports arm A
  (`Inkling-attnv2-pool64`) as the running program.  The 1.344x is arithmetic on the
  FINDINGS model, not a tok/s measurement.
* The other three flash2 kernels (`swa`, `partial`, `partial_swa`) were compiled for arm
  E only (`e_swa.llm`: 7,815 instr / 44,332 B, identical to arm A's by the whole-program
  hash) — porting the reference's `swa`/`partial` bodies is a separate task.
* Numerics.  See REPORT.md "Numerics": the fp8 reads and the bias reconstruction are
  byte-exact against arm A's, but the dot-product/reduction *order* changes (3 MMAs +
  LDS read-back vs 16 per-wave dotf), so results are bit-equal only up to reassociation.
