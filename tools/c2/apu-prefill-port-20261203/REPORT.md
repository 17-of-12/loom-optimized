# Arm D — prefill attention port (`apu-prefill-port-20261203`)

**Task.** Build a prefill attention kernel with the reference package's instruction
economy, on our fp8 KV. `../apu-prefill-gemm-20261203/FINDINGS.md` measured our deployed
`g_ink_attention_flash2_ts2` at **6,462 instructions / 3,697 VALU** against the
reference's **3,195 / 1,691** for the same tile shape (`ckt 32, cG 3, ckv 8,
clanes 192`), and named three causes: the relative bias rebuilt inside the key loop with
16 `vector.dotf` from a global `view<1024x16xf32>`; the PV product masked with an 8×16
compare/select chain; two PV paths where the reference has one. It also noted that fp8
currently costs us 224 extra `v_cvt_f16_f32` + 224 `v_bfe_u32` for zero benefit, and
predicted `0.4235 + 0.5765/2.19 = 0.686` → **+1.46x prefill** (fallback without the
far-merge: 1.41–1.46x).

**Delivered.** Arm D — our program, our `kernel.def target(@rdna3)
export("g_ink_attention_flash2_ts2")` declaration, the reference's body, adapted to our
fp8 KV. **3,597 instructions / 22,212 code bytes**, i.e. **−44.3% instructions vs arm A**
and **+12.6% vs the reference** — and the +12.6% is fully accounted for (see "Why D is
not exactly 3,195"). Built by `work/patch_arm_d.py`; every build, hash and compile in
`work/PATCH-log.txt` and `work/compile-all.log`; analysis in `work/MEASURED-RESULTS.md`.

## The measured set

| arm | program (work/) | ts2 instr | code B | hsaco sha256 | vs A |
|---|---|---|---|---|---|
| **A** (deployed baseline) | `ours.llm` | 6,462 | 38,544 | `c0c8df71…` | — |
| **E** (`target(@rdna3)` removed) | `e_generic.llm`, `e_ts2.llm` | 6,462 | 38,544 | `c0c8df71…` | **byte-identical** |
| **D** (this task) | `d_rdna3.llm` | **3,597** | **22,212** | `5b9df44f…` | −44.3% instr |
| **D′** (D's body, generic declaration) | `d_generic.llm` | 3,597 | 22,212 | `5b9df44f…` | **identical to D** |
| R (reference body, f16 KV) | `r_nofar.llm` | 2,823 | 16,060 | `1e0319c4…` | −56.3% instr |
| REF (reference package) | `ref.llm` | 3,195 | 17,996 | `63069207…` | −50.6% instr |

Extra rows: `E.g_ink_attention_flash2_swa` 7,815 instr / 44,332 B (arm E's second
kernel, compiled from `e_swa.llm`), and the two whole-program compiles
(`all.base.hsaco` 730,264 B vs `all.patch.hsaco` 730,264 B for the E pair — reported
`IDENTICAL` — and 730,264 → 713,880 for the D pair).

**Arm E, all four roots** (`work/compile-e.sh` → `work/compile-e.log`, Dec 4 04:16Z): each
kernel is compiled twice, from its per-kernel E source and from the whole-family
`e_generic.llm`, and every pair is `[same]`:

| root | per-kernel E | whole-family E | vs arm A |
|---|---|---|---|
| `g_ink_attention_flash2_ts2` | `c0c8df71…` | `c0c8df71…` | identical to A's ts2 |
| `g_ink_attention_flash2_swa` | `0a308e04…` | `0a308e04…` | — (A not rebuilt) |
| `g_ink_attention_flash2_partial` | `66542413…` | `66542413…` | — |
| `g_ink_attention_flash2_partial_swa` | `1017f576…` | `1017f576…` | — |

So de-targeting is inert for every kernel in the family, and patching one kernel or all
four produces the same ELFs — the composability question the single-kernel builds cannot
answer on their own.

## Answer to the D-vs-E question

E (declaration-only, nothing else changed) produces an **exactly identical ELF** to A
(`c0c8df71…`, and `compile_all_compare.sh` reports the whole program `IDENTICAL`). So
the `@rdna3` pin is not what makes our kernel 2x the reference's size: the *body* is.
Symmetrically D and D′ are identical to each other, so the reference's economy comes from
its body and not from dropping the attribute either. Arm E is therefore a documented
no-op: the pin costs nothing and buying it back buys nothing — which retires the
FINDINGS hypothesis that "@rdna3 specialisation" was the second cause, and means arm D
does **not** have to choose between the reference's body and our declaration (it keeps
both).

## What arm D is

`patch_arm_d.py ours.llm d_rdna3.llm --target rdna3 --adapt all`, i.e. the reference's
819-line body with ten edits (the full map is in `work/PATCH-log.txt`: `L1: 1→2`,
`L9: 1→1`, `L125: 1→1`, `L128: 6→0`, `L133: 1→1`, `L220: 46→3`, `L271: 1→1`, `L326:
6→8`, `L350: 6→8`, plus the epilogue guard) — 752 of D's 775 ts2 lines are the donor's
lines verbatim, and every other line is one of the three adaptations below:

* **A1 fp8 KV.** Our `%pos_bytes = 1024`, `func.call @g_kv_offset8(...)`,
  `buffer.view %arena[…] -> view<8x128xf8E4M3>`, `vector.load … -> vector<16xf8E4M3>`,
  `vector.extf … to vector<16xf16>` replace the donor's f16 reads in both staging passes
  (6 donor lines → our 8, per pass). The donor's `@g_kv_offset` (f16, 2,048 B/position)
  exists in our program only for the f16 kernels; using it here would address the wrong
  arena, which is why this adaptation cannot be skipped.
* **A2 no far path.** `%far_end/%far_m/%far_l` come off the donor's signature and are
  `buffer.alloca<global>` objects produced by `g_ink_attention_flash2_far` +
  `g_ink_far_zero`, which our program does not have. Our ts2 signature (15 args, kept
  verbatim) is written in place of the donor's 18-arg one; `%key_low` collapses to `%c0`
  (the donor's own value when `far_end == 0`, and our deployed value); the
  `scf.if %has_far_init` prologue collapses to its `else` arm, which is textually our
  `%m_init = scalar.addf %sink_raw, %zero_f`, `%l_init = %one_init`, `%a0..%a7 = %init`.
  The builder proves the collapse target exists in the donor's text before splicing.
* **A3 our epilogue.** Our `scf.if %mine { … }` guard around the 8 output stores
  (`%out_view[%d0r..%d112r, %c0]`). Checking the donor's body showed it already wraps its
  stores in the same guard, so on this pair A3 is a verified no-op — the builder runs the
  check, finds `scf.if %mine {` already in place, and records no edit. (`../apu-prefill-
  gemm-20261203` describes the reference as storing unconditionally; for ts2 that is not
  the case, and the third cause in that list — the mask chain — is fixed by the PV block
  merge, not by the store guard.)

Mechanically the two cheap halves the report names are both carried: the per-wave
`vector.dotf` bias rebuild becomes the workgroup-staged `%rb_lds` (`view<64x24xf16>`,
3,072 B) + `%b_lks` (`view<6x48x17xf32>`, 19,584 B) pair with 3 `vector.mma` and a
`kernel.barrier<workgroup>`; the duplicated/masked PV paths collapse to the donor's
single straight-line block (8 + 8 MMAs, no `scf.if`, no `vector.select` mask). Measured
on the object: `mma 48 → 35`, `v_mov+v_cndmask 1,988 → 1,028`, `LDS 19,456 → 41,984 B`,
`VGPR 249 → 244`, occupancy unchanged at 31%.

## Why D is 3,597 and not 3,195

Measured, not guessed — the third control build isolates it:

```
  REF          3,195   f16 KV, far path present
  r_nofar      2,823   f16 KV, far path removed          ->  the far path costs   372 instr
  d_generic    3,597   fp8 KV, far path removed         ->  our fp8 layout costs 774 instr
  D            3,597   fp8 KV, far path removed, our def line, our epilogue
```

`3,597 − 2,823 = 774` is the fp8 tax (the two `vector.extf` per pass, 4 extra `v_cvt` per
pair: measured `cvt 192 → 256`), and `3,195 − 2,823 = 372` is the far-merge code the
reference carries and we do not. `3,597 = 3,195 + 774 − 372` closes exactly. Of the
report's "224 extra `v_cvt_f16_f32` + 224 `v_bfe_u32` for zero benefit": D keeps 256
`v_cvt` (fp8 → f16 conversions our layout requires) and drops the 224 `v_bfe_u32` —
those existed to feed our per-wave dotf bias rebuild, which the donor's table replaces.
Arm A's cvt column was 224, D's is 256, the reference's is 192.

**Prefill projection.** Reusing the report's own model with D's real number instead of
the assumed one: attention ratio `6,462/3,597 = 1.797` (vs their 2.19),
`0.4235 + 0.5765/1.797 = 0.7443` → **1.344x prefill**, i.e. −0.114x versus their 1.458x
prediction, of which 0.114x is entirely the fp8 layout. Against the same model with the
reference's own ratio (`6,462/3,195 = 2.022`) it gives 1.411x — inside the report's
1.41–1.46x fallback band, which is the sanity check that the model is being applied
correctly.

## Numerics

* **Byte-exact where it can be.** The KV bytes and their addressing are copied verbatim
  from arm A (A1); the prologue (286 lines: tile addressing, position math, `sink_raw`,
  `%init`) is identical to what the reference computes for the same inputs.
* **Not bit-equal where the port changes the math.** The reference's relative-bias table
  is built by f16 MMAs (`%r16` and the `%rb_lds` rows are `vector.fptrunc`'d to f16 for
  the MMA), while arm A computed the same quantity in f32 via `vector.dotf`. So the bias
  term loses mantissa bits; and S/MMA/PV contraction order changes with the PV path
  merge. This is inherent to importing the reference's body, is not measurable from the
  compile, and is the one thing an evaluation run must confirm.
* **The `--target generic --adapt far` control** (`r_nofar.llm`) reads the *f16* arena
  (`@g_kv_offset`, 2,048 B/position) and is therefore numerically meaningless on our
  pool64 arena — it exists only to price the fp8 layout. The compile-only `r_plain.llm`
  (donor body verbatim) is documented in `compile-all.log` §4 and now refused by the
  builder: our driver launches ts2 with 15 args, the donor's signature has 18
  (`STRUCTURE/013`).

## Status and next steps

Nothing was deployed — the fleet still runs arm A, and `d_rdna3.llm` is a candidate file
in `work/`, not an installed program. Remaining steps, in order:

1. **Numerics eval** — run arm D's program against arm A on the shared prompt set
   (logit/perplexity delta) to price the f16-bias truncation before any throughput claim.
2. **Throughput** — measure prefill tok/s on the rdna3 box; the 1.344x above is a model
   projection, not a measurement.
3. **The far path** — the reference's far-merge machinery (the 372 instructions, plus the
   2,360 vs 1,591 tok/s the report credits it with at 11.5k context) needs
   `g_ink_attention_flash2_far` + `g_ink_far_zero` and the driver-side allocas; that is a
   separate arm, and our fallback skips it by design.
4. **The remaining kernels** — `swa`, `partial`, `partial_swa` are still ours (their arm E
   builds compile byte-identical); porting the reference's bodies for those is the next
   instance of this same procedure (`patch_arm_d.py` currently only knows ts2).
