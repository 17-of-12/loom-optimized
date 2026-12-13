# A prefill kernel design, not a body diff: page bases out of the inner loop

Written 2026-12-13. Status: **design proposal, not measured.** The per-category instruction audit that
would confirm the estimates below was started and not finished; the numbers marked (est.) are derived
from the published instruction mix, not from a run of the counting script.

## Why this exists

Prefill is our worst row (1,307 tok/s at 12K against the reference's 2,693) and
`g_ink_attention_flash2_far` is **46.1 %** of the device round. Two measured facts constrain any
design:

1. Both our far kernel and the reference's spend **~61 % of instructions in scalar+control**
   against ~30 % in vector+matrix (`tools/c2/flash2-tile64-20261213/`).
2. **Wider tiles are refuted**: a 64-key fp8 tile cost +3.4 % wave-instructions and +12.5 %
   simulated ticks, because its working set parks in per-wave scratch. The register file, not the
   tile count, is the binding constraint.

So the lever is not "do more per tile". It is "stop spending instructions on finding the data".

## D1 — page bases hoisted into a workgroup ring

**Current inner loop, per wave per iteration (est., from the mix):** 2 scalar loads of the page map,
2 broadcasts, 2 range assumes, 2 casts, 2 scales by `page_bytes`, 1 select, 2 address adds — ~13
operations, of which 2 are memory and 11 are address arithmetic, repeated by all 24 waves.

**D1:** a `buffer.alloca<workgroup>` ring of **64 page-base pairs (512 B)**, filled cooperatively
(each of the 24 waves loads ~6 of the 128 i32 entries) and refilled once per 64 iterations. The inner
loop becomes 2 LDS reads + 1 select + 2 adds.

The refill is placed at the **end** of each 64-iteration block, so it reuses the barrier the loop
already executes — no new synchronisation, and no read-before-write hazard, because the block's last
ring read precedes that barrier.

**Predicted effect (est.):** ~60 % fewer scalar loads (2 per wave-iteration become 2 per 64
iterations, cooperatively), ~11 address-arithmetic ops per wave-iteration removed, LDS +512 B
(occupancy-neutral: 18,944 + 512 B still fits three workgroups per CU), register delta ≈ 0 because the
removed address chain frees what the ring counter needs.

**Failure modes:** register cliff at the tier boundary (compile report catches it); LDS thrash if the
ring is too small (64 is the chosen middle: one barrier per 64 iterations); and the ring index
arithmetic eating the saving, which the A/B measures directly.

## D2 — coarser ratchet (the alternative, not chosen)

Check the running max every R iterations instead of every iteration, rescaling once per block. Removes
(R−1)/R of the ratchet's ~11 ops. **Not chosen**: it changes the reduction order, so it loses the
bit-identical correctness argument D1 keeps, and it carries a precision risk (exp2 values up to 2^τ
too large inside a block) that D1 does not have.

## Why D1 keeps bit-identity

The page bases are the same values, computed in a different place: `map[pg] × page_bytes` in the
prologue and the refill instead of per iteration, i32 stored and loaded exactly. Identical `po0`/`po1`
⇒ identical arena addresses ⇒ identical K/V loads ⇒ identical mma and identical output bytes. The L1
chain should show **max_abs 0** against the base, not a tolerance — a stronger claim than the tile64
lane's ratchet-invariant `o/l` comparison, and it is the reason D1 is the smaller-risk candidate.

## What would confirm it

1. The per-category audit: split the 61 % into page-map, ratchet, loop/address and masking.
2. Compile both bodies: VGPR, occupancy tier, limiting resource, spill rows — the tile64 refutation
   showed a register->scratch materialisation is what actually killed that variant.
3. Emulator A/B at the 12K prefill shape: wave-instructions, and wave-instructions per key.
4. L1: expect max_abs 0.
5. Only then a card window, which is the *first* prefill window this programme would have run — every
   window to date has been decode.

## Outcome (2026-12-13): D1 refuted, and the three refutations together find the wall

D1 was built, compiled and measured (`tools/c2/flash2-pgring-20261213/`, commit `644cd37`). It is
**bit-identical** — `max_abs` exactly 0 on all four outputs at all three shapes, every oracle row
sha-identical — and it is **slower at every shape**: +12.5 % ticks at the reduced shape, **+6.73 %** at
4,096 tokens, **+7.07 %** at 8,192.

**The design's premise was wrong, and the measurement says why.** The per-iteration page recompute is
**scalar-pipeline work on a wave-uniform 64-bit index**, so it lives in SGPRs — `s_mul_i32`,
`s_mul_hi_u32`, `s_and` — and runs alongside the vector pipe at almost no cost. The "13-15 ops" in the
proposal above counted scalar ops as if they competed with vector work. Hoisting them into LDS traded
free SGPR arithmetic for **VGPR** pressure: 238 → **240** VGPR, which crosses an allocation cliff and
makes the backend materialise **9 full-loop spill slots** (36 B). The churn is visible as
`scratch_load/store` +9.47 M each and `v_mov_b32_e32` **+75.9 M** — 77 % of the total delta — against
the ≈−31 M instructions the recompute cost. The ring's own reads are a clean 1:1 swap.

## The wall the three refutations describe

| attempt | VGPR | occupancy | outcome | mechanism of loss |
|---|---|---|---|---|
| base (`arm_f_small` far) | 238 | 37 % | — | — |
| 64-key tile | 238 → **208** | 37 % → **43 %** | +3.4 % instr, +12.5 % ticks | working set parks in per-wave **scratch** |
| page ring | 238 → **240** | 37 % | +2.4..+10.4 % instr, **+6.7..+7.1 % ticks** | crosses the allocation cliff, **9 spill slots** |

Both directions lose. Going *down* in registers buys occupancy and pays scratch; going *up* by two pays
spills. **240 VGPR is a hard wall** — the 768-workitem workgroup needs 6 resident waves per SIMD,
workgroup-atomically, 24 waves over 4 SIMDs, and that is not tunable from the kernel body. The base
body is a local optimum in its own neighbourhood, and no perturbation of it is going to pay.

## What that means for the 2x

The reference's far kernel differs from ours mainly in **view width (64 vs 32 keys) and KV element type
(f16 vs fp8)** — and tile width is now refuted on our side at equal representation. So the most likely
reading is that **the 2x prefill gap is the f16 KV trade, not the kernel structure**: f16 needs no
per-element `vector.extf` in the inner loop and can afford the wide tile because each element is
already the right width for the MMA.

That trade is not available to us without giving back the depth row (the representation is chosen at
registration) and without standing up an f16 arena that wedged this box twice (AGENTS trap 46).

## The design directions that remain, in order of what they cost

1. **Reduce the per-element conversion cost inside fp8** — count `vector.extf` in the far mix and see
   whether the conversion can be done per tile rather than per element. Cheap to measure, no register
   pressure added.
2. **Two-pass far**: pass one computes QK scores to global, pass two does softmax·V. Halves the live
   working set and so escapes the 240-VGPR wall entirely, at the cost of writing and re-reading the
   score tile. This is the first candidate that changes the *structure* rather than perturbing it, and
   it is the only one that can plausibly move a register-walled kernel.
3. **f16 KV for prefill only** — not available: one representation per registration, plus trap 46.
