# opt4 — reduce q1 non-dequant overhead after scale_out (analysis + candidate)

Lane: kvint8-apu-port-20261217 / opt4. Scope: q1 only, this directory.
Input pin: `../base.loom` = `out/llm.int8so.loom` sha256
`7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe` (verified at start).
**Label note (2026-12-18):** this lane's "base" arm is opt2's **scale-out** program
(`7f5aefe6…` / hsaco `5a417466…`, the deployed `llm.int8so.loom`) — NOT opt2's unoptimised
base (`5ade575f…` / hsaco `42cad520…`, `work/opt2/runs/q1/base/`). Every per-arm program
pin for `records/compare_*.json` is in `records/PROVENANCE.md`.
No card, no service, no git. All compiles SDK 0.3.0 (`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`),
target gfx1151, `--root=@g_ink_attn_split_span_q1`. Emulator: gfx1151 preset, fixture
`../opt2/runs/q1/scaleout` (sha-pinned copy; arena sha `9a057f7c…` identical to opt2's).

## Headline

| arm | source sha256 (12) | hsaco sha (16) | wave instr | Δ% | L1 |
|---|---|---|---|---|---|
| base | 7f5aefe6f9d1 | 5a417466b92fb5ea | 2,656,560 | — | PASS |
| **p1** (pdepth 3→1) | 71703037531c | 0e9142c2779a9e1d | **2,628,504** | **−1.06%** | PASS |
| s (scaleflat) | 97881376fe13 | 4dea9f97b98604fc | 2,656,560 | **0.00%** | PASS |
| c (codeflat) | fbbc527e31e2 | **5a417466b92fb5ea (= base)** | (= base, code-identical) | 0.00% | n/a (not run: same code object as base) |
| v_all (p1+s+c) | b627af7ac941 | 6a6cc70cc76d860b | 2,628,384 | −1.06% | PASS |

All arms: outputs **bit-identical** (pm `076e47e1b935`, pl `b7d14e3f7ec2`, po `070dbc718158`),
oracle deltas identical to opt2 **scaleout** (pm 1.749e-08 / pl 4.519e-06 / po 1.665e-07 —
`work/opt2/runs/q1/scaleout/compare.json`; opt2's unoptimised base `5ade575f` reports
different pm/po: 1.767e-08 / 1.861e-07, `work/opt2/runs/q1/base/compare.json`),
sentinel_ok + inactive_exact + n_active=33 in all four compares (`records/compare_*.json`).

**Candidate: p1 alone.** It is the controller's quick experiment, re-verified here
(2,628,504 exactly reproduces the controller's number; compile deterministic on recompile:
`0e9142c2…` twice), now with an L1 PASS this lane had not had before. NOT claimed as a new
discovery. s and c are refuted (below) and are NOT part of the candidate.

## Compile gates (all five arms)

raw VGPR 88, rounded 96 (granularity 24), occupancy 100%, tier 16, spill 0, LDS 4,352 B,
limiting `max_waves` — every arm inside the pinned gate (raw ≤ 96, rounded ≤ 96, occ 100,
tier 16, spill 0). Static body icount: base/s/c 2,461; p1/v_all 2,223/2,221 (FAR loop shrink).
Source: `compile/*.report.json`; table extracted with the walk in this report's transcript.

## Analysis: where the non-dequant overhead lives

q1 R8 fixture shape: `pos_0=1040`, 1 FAR page + 65 NEAR pages → the NEAR loop dominates
(1,560 NEAR page iterations per dispatch; FAR staging is wave-0-only, ~3 executions).

Per NEAR iteration the final lowered IR (dump: `irdump/ir/000071-after-low-dce.loom`, base)
rebuilds, for **each of the 32 page-load sites** (16 scale `global_load_d16_b16_vaddr` +
16 code `global_load_b64_vaddr`), a full 64-bit vaddr chain from the original components:

```
%906 = v_lshlrev %phys,10   %907 = v_lshrrev %phys,22     ; phys<<10 hi/lo
%914/915 = kh<<3  pair      %920/921 = chunk<<1 pair      %926/927 = hf<<6 pair
%908,909 = v_add_co   (scalar prefix + phys<<10)
%911,912 = v_add_co_ci …    ; 4 × (v_add_co + v_add_co_ci) + 2 v_mov + concat
%kv8_45 = global_load_d16_b16_vaddr %932 {offset = 64*j}  ; per-site const folded
```

Dynamic totals (base, `records/mix_table.json`): `v_add_co_u32` 200,360 + `v_add_co_ci_u32`
200,360 = 400,720 (15.1%); ≈ 257 pairs/iteration ≈ 8 pairs per site × 32 sites. Plus
`v_mov_b32_e32` 201,616 (7.6%), `s_delay_alu` 187,304 (7.0%), scalar 64-bit prefix ops
(`s_add_u32` 144,288 + `s_addc_u32` 123,344 + `s_lshl_b64` 28,176 + `s_mov_b64` 28,088).
The scalar prefix is re-derived per site — `pool<<14` appears 9× per iteration and sites in
different basic blocks (K region vs V region after bb33) get *different* derivations of the
same page base, so even low-cse cannot merge the chains. The dequant sequence
(`v_cvt_f32_i32` 202,752 + `v_bfe_i32` 152,064 + `v_ashrrev` 50,688 = 405,504, 15.3%) is
hardware lowering, out of scope per the brief, and indeed unchanged in every arm.

## Refuted candidate V-S / V-C: flat-view reshape (mechanism + evidence)

Hypothesis: replace `view<16x8x4xf16>[2j+hf, kh, chunk]` and `view<8x2x8x16x8xi8>[si, hf, kh, c, 0]`
with flat `view<512xf16>[lin_j]` / `view<2048x8xi8>[g, 0]` at the SAME displacements, with a
named hand-LICM base (`o4_lane = 32*hf+4*kh+chunk`, `o8_lane = 128*hf+16*kh+c`) and per-site
constant deltas — then the per-site chain should collapse to base + single 32-bit offset.
Transform: `apply_opt4.py` (sha `f0542231…`), fail-closed site counts (19 ops for s, 23 for c),
residual-use and new-def checks, brace-balance check, q1-extent scoping (q2/q4 carry identical
anchor text and are guarded by extent scoping; selftest N5 proves no line outside q1 changes).
Selftest 10/10 PASS (identity, 4 positives, 5 negative controls incl. pdepth-mutant, site-removed,
view-type-mutant, anchor-removed, scope-guard).

**Result: the compiler erases the reshape.**

1. **c (codeflat): HSACO byte-identical to base** (`5a417466…` both) — the flat code view is
   re-expanded to the exact same code object. (Emulator run skipped for c: identical code
   object ⇒ identical behavior by definition.)
2. **s (scaleflat): final IR site chains byte-identical to base.** Diff of
   `irdump/s/ir/000071-after-low-dce.loom` vs base: SSA renumbering + ONE surviving named
   value (`%o4_k4 = s_lshl_b32_rhs_inline %kh, 2`). The j=0 scale site chain
   (phys<<10 / kh<<3 / chunk<<1 / hf<<6 + 4 add_co pairs) is character-for-character the
   base chain. `o4_lane`, `o4_sflat`, `o4v_flat` do not appear in the final IR at all.
3. **Dynamically zero**: s wave instructions 2,656,560 = base exactly; every address mnemonic
   identical (`v_add_co` 200,360 both, `v_mov` 201,616 both, `s_delay_alu` 187,304 both).
   v_all − s = −120 instructions (0.005%) — scheduling noise from s's renumbering, not
   structure.

**Mechanism**: the view lowering redistributes the linear index (`lin*2` → `64*hf + 8*kh +
2*chunk`), rebuilds per-component shift pairs, and materializes the view-base 64-bit prefix
per site (re-deriving `pool<<14`/displacement arithmetic differently per basic block). The
per-site duplication lives in the lowering's carry-chain construction and its per-site prefix
materialization — neither is reachable from source-level index reshaping. The compiler already
folds the per-site constant (`{offset = 64*j}`) and CSEs the component shifts across sites;
what it does NOT share is the 64-bit add tree and the scalar prefix.

## V-P1: pdepth 3→1 (verified, controller-originated)

One site: FAR loop `%sp_pdepth = index.constant 3` → `1` (q1 extent, line 45821 of base).
−28,056 wave instr (−1.06%): FAR read-ahead pipeline depth 3 keeps 2 extra pages of index/
address state live and re-derives their chains per iteration; depth 1 removes them. Gates and
L1 as per headline table. Recompile-deterministic (`0e9142c2…` twice).

## Remaining lever (NOT implemented, priced for a future lane)

The only source-visible way to kill the per-site 64-bit chains is to move the NEAR page
scale/code reads to **LDS** (32-bit addressing: `ds_read_u16`/`ds_read_b64` with a VGPR
offset = 1–2 instr, no carry chain) — exactly what the FAR path already does
(`ds_read_u16 {offset=4096…}` in the base mix). Design: stage the 1,024 B/page scale block
per NEAR page iteration (coalesced b128 loads), `s_barrier`, then per-site `ds_read` with
the loop-invariant per-lane offset. Priced upside ≈ 16 sites × ~16 instr × 1,560 iter
≈ 400k instr (~15%) on the scale path alone. Risks that keep it out of this lane:
(a) it introduces a per-page barrier into a currently barrier-free loop (wave-drift
serialization — not measurable without a card); (b) LDS 4,352 → 5,376 B/wg may cost
occupancy tier (needs a compile gate check; tier 16 currently sits at the LDS/max_waves
boundary); (c) staging correctness (all-waves-visible) needs the barrier semantics proven.
This is a design note, not a claim.

## What did not work

- Flat-view reshape (V-S, V-C): zero dynamic change; codeflat byte-identical HSACO. Killed by
  the final-IR byte-diff and the emulator mix, numbers above.
- Up-front hoisting of all 15 per-site indices (first transform draft): rejected before
  compile — +14 live VGPRs across the loop body against 8 VGPRs of headroom to the rounded-96
  gate; replaced by per-site recomputation (+2 liveness). (Draft reasoning; the per-site
  form is what shipped and what was measured.)
- First codeflat draft compiled with 1 offset on a rank-2 view: `SUBRANGE/001` ("Provide
  exactly 2 offsets") — rank-2 `vector.load` needs `[%g, %c0]`. Fixed; selftest now carries a
  rank-2-offsets guard so it cannot regress silently.

## Records

- `apply_opt4.py` sha256 `f054223119009599f77d746a581bef908072fec6143f4d5d7130f8d12aca2830`,
  selftest 10/10 (output in transcript; rerun: `python3 apply_opt4.py --selftest --base variants/base.loom`)
- `records/apply_{p1,s,c,v_all}.json` — per-op site records
- `compile/{base,p1,s,c,v_all}.{hsaco,report.json}` (+ `p1-recompile` determinism)
- `runs/{base,p1,s,v_all}/` — spec, fixture copies, plugin-out mixes, bridge logs;
  `records/compare_*.json` (per-arm program pins in `records/PROVENANCE.md`), `records/mix_table.json`
- IR dumps: `irdump/ir` (base, prior session), `irdump/{s,c}/ir` (this session, 72 passes each)

## Friction

Unclear directions: none — the brief's pins (mix numbers, gate values, pdepth quick-experiment
result) all reproduced exactly on first attempt.
Surprising defaults: `vector.load` on a rank-2 view demands one offset per dimension
(`[%g, %c0]`), not just the group index — the error (`SUBRANGE/001`) is clear but the rule is
not in the brief's context; cost one compile cycle. The compile report's gate fields are
nested under `entries.rows[0].target_resources` + `allocation` + `independent_tier`/`rounded_units`
dig paths, not a flat per-kernel record.
Missing tooling: no source-level way to observe "which lowering pass re-expanded my flat view"
— I inferred it by diffing 72 pass-boundary IR dumps; a `--dump-ir-after=<pass>` bisect helper
would cut that to minutes.

## Pre-existing findings

- `view.load %o4_sflat[%o4_lane] : view<512xf16> -> f16` and rank-2 `vector.load [%g, %c0]`
  forms are accepted by loom-compile 0.3.0 but fully erased by view lowering when the index is
  an affine sum — flat-view reshape is dead as an optimization lever for per-lane addressing;
  recorded here so a later lane does not rebuild it. — `work/opt4/irdump/{s,c}/ir/` — refuted,
  evidence in this report.
- q1 NEAR scale/code sites rebuild a 64-bit vaddr chain per site (257 add_co pairs/iter;
  `pool<<14` re-derived 9×/iter; sites in different BBs get different prefix derivations) —
  `irdump/ir/000071-after-low-dce.loom:1294-1316` (base j=0 site) — compiler-internal, not
  source-reachable; only LDS staging removes it (see "Remaining lever").
- opt2 `REPORT.md:105` notes `run_bridge.sh` resolves relative spec paths against the workdir;
  my runs passed absolute spec paths as required — the relative-path footgun (trap 5) is still
  live in the script.
