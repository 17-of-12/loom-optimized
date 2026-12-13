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
