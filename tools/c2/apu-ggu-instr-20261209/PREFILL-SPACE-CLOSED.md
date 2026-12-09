# The gu kernel's prefill space is closed: four refutations, and the lever they point at

Recorded 2026-12-09. `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` carries **83 % of prefill**. Four
candidate optimizations were tried and all four are dead, three of them measured on the card:

| # | change | result | mechanism |
|---|---|---|---|
| 1 | remove the 72-wide (+8 f16/row) LDS padding — 32,768 B, tier 8 | **-50.6 %** prefill, 24/24 pairs, p~6e-8 | removing padding costs conflict-free access on all 48 tile loads/iter |
| 2 | reshape to W=68 | no better, tier 6 | 34,816 B is 2,048 B short of the 32,768 clamp |
| 3 | LDS swizzle `k ^ (r&7)` at W=64 | tier 7 not 8, **-0.74 %**, 24/24 pairs | the compiler hoists all 56 permuted addresses: VGPR 152 -> 208, so the limiting resource moves to VGPR and the tier gain evaporates; the in-loop recomputation costs +32.7 % wave instructions |
| 4 | hoist the 48 `%wr*` index defs out of the `scf.for` | **byte-identical HSACO** | the backend already rematerialises them — nothing in the Loom IR moves them |

Closed from both directions, then: layout (1-3) and instruction count (4). A fifth lever of the same
family does not exist, and this lane's own data says why micro-optimisation here is the wrong tool:
the swizzle bought +16 % waves and lost them to +32.7 % instructions, so instruction count is worth
almost nothing on this kernel.

## What the attribution says instead

312 executed instruction slots per K-loop iteration, per family: **vector 178.0 (51 %)**, lds 56.5,
control 44.7, matrix 32.0, scalar 28.2, global 9.3. The arithmetic core is **32 `v_wmma` per
iteration against 48 `ds_load_b128`** — the kernel issues more LDS loads than MMA operations, and
half its instructions are vector ALU.

That is an **arithmetic-intensity** problem, not a scheduling one. The remaining lever is therefore a
different tile shape that raises work-per-load — more WMMA per staged tile — which is a structural
rewrite of the kernel, costed in weeks, not a variant. It is recorded here as the named reason no
further micro-optimisation of this kernel is proposed, so that the next agent does not spend a fifth
window re-testing the four that are already refuted.
