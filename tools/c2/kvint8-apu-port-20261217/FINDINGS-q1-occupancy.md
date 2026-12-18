# q1 occupancy gate finding (plan section 4.5 / falsifier F2)

Date: 2026-12-17. Status: OPEN design decision. Owner: campaign (plan author /
active workstream). This note is evidence + the documented fallback, not a
decision.

## Measurement (host, loom-compile 0.3.0, single --root, gfx1151)

From records/l1-compile.json, run 2026-12-17 19:47 (file state 8edab9cf,
identical result on the 19:48:57 refactor state, which still stages scales in
LDS):

| side  | def                       | VGPR | SGPR | LDS  | spill | occupancy | limiting     | tier (best/current) |
|-------|---------------------------|------|------|------|-------|-----------|--------------|---------------------|
| input | g_ink_attn_split_span_q1  |   82 |   64 | 4096 |     0 |       100 | max_waves    | 16 / 16             |
| output| g_ink_attn_split_span_q1  |  120 |   90 | 4352 |     0 |        75 | amdgpu.vgpr  | 16 / 12           |

Compile report: tmp/output__g_ink_attn_split_span_q1.report.json
(target_resources.residency: current_tier 12, reduction_units_to_next_better_tier
24, i.e. tier 16 needs VGPR <= 96). The int8+scales port costs +38 VGPR over the
f16 baseline.

All 19 other defs in the matrix: rc 0, spill 0. Protected roots: input vs output
HSACO sha256 identical for all 6.

## Gate text (MASTER-PLAN.md lines 195-197)

"Compile gate must show LDS 4352, VGPR <= 96 rounded (base 82/96), occupancy
100%, tier 16/16, spill 0, limiting max_waves. If VGPR crosses a tier or LDS
forces occupancy < 100%, **stop and redesign** (fallback: stage codes only,
load scales directly from global)."

Falsifier F2 (line 339): "q1 occupancy tier crossing: LDS 4352 or VGPR >96 ->
G4 kills; fallback section 4.5."

Current output: VGPR 120 > 96, tier 12/16, 75% -> the gate is NOT met, and the
plan's own instruction is the fallback. The script's built-in q1 gate
(gen_kvint8_apu.py ~line 1393) only checks lds_bytes == 4352; it does not
enforce the VGPR/occupancy/tier half of section 4.5.

## Fallback spec (as it would land in tx_q1)

1. R_CLDS: keep `%cLDS = index.constant 4096` (return None, no rewrite).
2. R_LDSV: retype `%ldsv` to view<2x8x2x16x8xi8> only; no `%ldss` view, no
   c4096 constant.
3. Staging stores (vector.store to %ldsv): retype to vector<8xi8> only; delete
   the per-store arena scale load + view.store-to-%ldss chain (wave 0 stages
   codes only).
4. Consumer R_EXT for loads from %ldsv: dequant with the scale loaded
   directly from the arena sidecar per position, exactly like the NEAR path:
   base = skbase (plane %c0) / svbase (plane %c1); position = 2*rb_i + hf
   (rb_i = index.assume %ri range(0,7), the existing consumer index); in-view
   [kh, c/4] over view<8x4xf16> (the _q_dequant_arena helper does all of this
   with posv=rb, hf=hf, kh=%kh). The staged data already covers only head %kh,
   which is why %kh is the head index here.
5. Script q1 LDS gate: expect 4096, not 4352.
6. Census consequence: q1 scale views/loads drop (16 staging scale stores +
   16 staging scale loads removed; 8 consumer scale loads move from %ldss to
   arena views). The 145 f8-site count is unchanged; records/l1-patch.json
   scale_views/scale_loads totals will shift accordingly (record them in the
   commit).

## Expectation and residual risk

The +38 VGPR is dominated by the dequant chains (32 NEAR + 8 FAR sites,
sitofp/mulf/splat live across the MMA region), which the fallback keeps.
Removing the LDS scale staging removes a small share only. The fallback
therefore likely still lands above 96 VGPR. If so, the plan documents no
further step: F2's terminal action is G4 (oracle) kill/accept. A deeper
redesign (e.g. splitting the q1 body to cut live-range pressure) is a campaign
decision with real effort cost, not a patcher fix.

## What is verified and what is not

Verified (this workstream, 2026-12-17):
- Patcher regenerates out/llm.int8.loom from the pinned input (sha
  bad80905...); census: 145 f8 sites eliminated (0 remaining f8E4M3 lines).
- All 19 roots compile on both sides (rc 0); 6 protected roots byte-identical
  at HSACO sha256 level; unapply round-trip + launch-config byte identity
  enforced in-patcher.
- Structural pairing: PASS (check_pairing_apu.py, failures: []).
- q1 LDS region confirmed by the compiler: local_bytes 4352; f16 scale loads
  at static offsets 4096..4352; i8 code stores at 0..4096
  (memory_analysis rows in the compile report).

Not verified (out of scope for the L1 gate, later campaign gates):
- Numerical correctness of the minted scale offsets (deferred to G4/G5
  oracle, per plan).
- q1 occupancy gate (this note).
