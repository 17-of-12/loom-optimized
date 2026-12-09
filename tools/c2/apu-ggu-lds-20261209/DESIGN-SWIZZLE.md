# LDS swizzle design for the gu kernel (derived 2026-12-09, before any variant)

`work/bank_model.py` is a bank-coverage model over the kernel's **actual** access patterns, taken from
the base ISA (16-row windows at multiples of 16 for loads and x stores; 8-row windows at multiples of
8 for w stores; one block per load instruction, {j, j+4} per x store, {h, h+2, h+4, h+6} per w store).

**Calibration first, because a bank model that has not reproduced a measurement is worthless:**

| case | model | measured |
|---|---|---|
| base W=72 (36,864 B, padding) | **1.00x** every class (conflict-free) | tier 6, 37 %, the current kernel |
| W=64 unpadded (32,768 B) | **8.00x** on loads | **-50.6 % prefill**, 24/24 pairs, p~6e-8 |

Both reproduced, so the model is trusted for the thing it has not seen.

**Result.** At W=64 with `phys_block = k ^ (r & 7)`, every one of the three access classes lands at
**1.00x** — conflict-free at the smaller tile. That is the experiment: tier 8 without the conflict cost.

**And the control the brief asked for is not available.** No single `h` is ideal at both widths: at
W=72 the row stride already contributes `4*(r mod 8)` to the starting bank, and for a swizzle to
cancel it would require a complete mapping of Z8, which does not exist (the sum argument: a bijection
on Z8 sums to 4 mod 8, an orthomorphism would need 0). Measured candidates at W=72: `r&7` -> 8x,
`(r + a*(r//8))&7` -> 4x, `(3r + r//8)&7` -> 2x, against the base's 1x. So the honest design is:

- **card arm**: base (W=72, tier 6, conflict-free) vs **W=64 + `k ^ (r&7)`** (tier 8, conflict-free) —
  both conflict-free, differing in occupancy alone, which is the effect worth isolating;
- **W=72 + swizzle**: model-only, expected *worse* than base, and not worth a card slot.

**Falsifiers.** (a) sweep outputs must be **byte-identical** to base — a permutation preserves values,
so any difference is a bug in the permutation, not a numerical effect; (b) if the card shows no gain,
either the occupancy tier does not matter at this kernel's IPC or the model's per-class classification
is wrong, and the ISA must be re-read to say which.

## Outcome (2026-12-09): the tier-8 form is unreachable, and the space is closed

The swizzle was applied (27/27 sites, `k ^ (r&7)`, 56/56 LDS addresses XOR-derived in the ISA,
142/142 chain-gate outputs byte-identical, 9/9 controls refusing) and measured. Two refutations,
both with mechanisms:

1. **The design's tier-8 prediction is refuted at the compile gate.** The compiler hoisted all 56
   permuted addresses into registers: VGPR 152 → **208** (+56 exactly), so the kernel is **tier 7 at
   43 %**, not tier 8 at 50 %, and its limiting resource becomes **VGPR instead of LDS**. The bank
   model has no register-cost term; that omission is the whole error.
2. **The reachable form is net-negative**: 24/24 adjacent pairs slower on prefill, median **-0.74 %**
   (INCONCLUSIVE against the 2.5 % bar, but sign p ~ 6e-8), because the permuted address is
   recomputed in-loop: **+32.7 % wave instructions** (+55 % vector), which slightly outweighs the
   +16 % waves the extra tier buys.

**The gu LDS/occupancy space is therefore closed**, by three measured refutations rather than by
argument: unpadded (**-50.6 %**), reshaped at W=68 (2,048 B short of the tier, no better), swizzled
(tier 7 and -0.74 %). The padding stays. The lesson generalises past this kernel: **in a kernel that
is already register-tight, any address permutation trades the occupancy it buys for the registers it
needs**, and the compile report's residency model will not say so.
