# HANDOFF — swa-lds-staging window for the bench lane

From: L3 build lane (this campaign, `swastage/build-20261211`) · To: bench lane · Date: 2026-12-11
Status: **8-page build NOT to be run on the card** (residency cliff, see `REPORT.md` §5 F5).
This handoff is the **1-page / 4,608 B rebuild** with its prediction.

## 1. What to build (exact delta from the committed 8-page patcher)

`patch_swa_staging.py`, four changes, everything else identical:

1. `PGS = 8` → `PGS = 1` (page-slot count).
2. K/V staging views: `view<"1x8x32x4xf16">` with the `[%pg8]` slot index → single-slot views
   `view<"1x8x32x4xf16">` indexed by a constant `%c0` (drop the `mul + rem` slot computation and
   its `range(x, 0, 7)` assume; keep the `range(x, 0, PGS-1)` = `[0,0]`-degenerate loop as a
   single-iteration page loop or unroll it — either compiles; the fp text is untouched).
3. Row-bias page view: `view<"1x8x16xf32">` slot index → `%c0`.
4. Workgroup buffer size 36,864 → **4,608** (K page 2,048 + V page 2,048 + bias 512… recompute:
   per slot K = 8×32×4×2 B = 2,048, V = 2,048, bias = 8×16×4 = 512 → total 4,608 B).

LDS layout per slot is unchanged from the 8-page build (only the slot count collapses). The
staging/consume structure, barrier placement (2 per page), wave-0 staging predicate, and all fp
text are **verbatim** from the committed, L1-verified 8-page variant.

Expected compile outcome (predictable from the tier ladder, `REPORT.md` §2): LDS 4,608 B,
resident subgroups/SIMD back to the `max_waves` tier (16) — verify against the compile report
before any card step; **if the variant's limiting resource is not `max_waves` or its residency is
below 14, stop and report** (the prediction's precondition has failed).

## 2. Gate sequence (all local, no card, ~20 min measured for the 8-page build)

1. `python3 patch_swa_staging.py base.loom variant1p.loom --expect-sha256 c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
2. `loom-compile variant1p.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split_swa` → residency check (§1).
3. `allocation-check.py` standalone + `--compare base.loom variant1p.loom` → 0 findings both,
   `command_parameters` / launch sites identical (the C1 wedge guard).
4. `python3 run_l1.py near` and `python3 run_l1.py deep` with the 1-page hsaco → byte-identical
   pm/pl/po at both shapes (the near shape's partial-page guard and the deep shape's wrap are
   already exercised by the structure; expect the same pass as the 8-page arm,
   `records/l1-{near,deep}.json`).
5. Emulator mix + tick span at the deep shape, same extraction as `records/emulator-{mix,ticks}.json`.
   Expect: global loads ≈ the 8-page arm's (−63.4 % class), tick span materially better than
   ×11 (concurrency restored to ~16 WGs/CU; per-WG span still ~2× by structure).
6. Commit records before any card window (AGENTS.md §3).

Card window (only after 1–5 all pass): standard APU procedure — one `loom-serve` per device,
stop/serve/measure/restore/verify; 4 × 192K-class or 127K-class decode, 16 adjacent ABBA pairs,
HAL dispatch-event table for the per-kernel `g_ink_attn_split_swa` line (the F2 instrument).

## 3. Prediction (pre-registered here, before the window)

Shape choice first: **127K-class recommended.** The wall model's own bar arithmetic
(`WALL-TIME-MODEL-20261211` §6): at the 2.5 % bar a 192K-shape window does not pass on this
arithmetic (max −2.16 %); the 127K point is −3.1 %.

- **Point: −3.1 % wall at 127K-class; −1.3 % at 192K-class. Interval [−5.7 %, −1.1 %].**
  Basis (all wall-model inputs, none new): split_swa 4,314 µs/step (AP §2) × the V2-class
  LDS-staging kernel cut −48.6 % (AT §5, measured on the sibling global kernel that this variant
  reproduces at −63.4 % of the loop's global loads, residency held) = 2,096.6 µs/step kernel
  delta, pass-through 1.0 (AT §5), against the two wall bases.
- **Per-kernel line (the F2 instrument):** split_swa HAL device time **−40 % … −55 %**.
  Rationale: the S52 sibling measured −48.6 % with the same 3-fetches→1 structure; the 1-page
  variant's per-WG memory path is one wave's staging (same as S52's staging wave), so its
  per-kernel ratio should sit at the S52 point ± the barrier-serialization overhead.
- **Falsifiers (inherited, unchanged):** F1 |Δ| ≤ 1 % either shape (transfer dead) · F2
  per-kernel < −20 % while wall ≥ 2.5 % (bytes tier didn't fire) · F3 median outside
  [−5.7 %, −1.1 %] (arithmetic wrong) · F4 staging below bar while fusion lands at its
  census-priced bound (ranks 1/4 invert).
- **New stop rule (from the 8-page negative):** if the per-kernel line reads **positive** at
  either shape, the barrier-serialized single-wave staging path costs more than the dedup saves
  at this kernel's shape — retire LDS staging for `g_ink_attn_split_swa` and return the lever to
  `sconv1_swa_kv_prep` only (which has no 3-wave duplication structure to collide with).

## 4. What the 8-page negative record is worth

The committed 8-page build is the first datum that prices the residency cliff for this kernel
family: 36,864 B → 3 subgroups/SIMD (compile, 2-CU domain) / 1 WG/CU (device 64 KB) vs 16 at
base, ×11 simulated ticks deep. If the bench lane ever wants to spend a window on a
large-budget variant of *any* attention kernel on this part, the cliff is at 25,600 B (tier 4)
per the compile ladder and the device figure is the binding one.

## Friction

- The window's bar (2.5 %) is set for instruction-class levers; the wall model itself notes this
  lever's 192K point (−1.3 %) cannot pass it. The bench lane should pre-register the shape (127K)
  or the bar, not discover it after the window.
- No per-kernel profiler exists on the APU (`profile.c:633 UNIMPLEMENTED`); the F2 instrument is
  the HAL dispatch-events table, which the bench lane already collects — named here so the window
  spec doesn't drop it.
