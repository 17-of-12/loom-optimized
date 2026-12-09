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
