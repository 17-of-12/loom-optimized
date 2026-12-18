# kvint8-apu-port-20261217 — opt2: scale_out (block scales out of q1/q2/q4 vector dequant)

Date 2026-12-18 (venus, local only). Work confined to `work/opt2/`; no git, no card, no service, no casper;
every compile/emulator call under `timeout`. Deployed pins read back unchanged: `out/llm.int8.loom` =
`5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59`, `out/storage.int8.loom` = `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce`.

## What I was asked

Push the per-32-element f16 block scale out of the q1/q2/q4 int8-KV vector dequant: int8 codes straight to
f32, dot/fmaf in f32, scale applied once as scalar `f32(extf(scale))` — per 8-chunk for K (`scalar.mulf` on
the dot), per token for V (`scalar.mulf(p, scale)` before the splat). Gate: q1 occ 100%, tier 16, spill 0,
limiting `max_waves`, rounded VGPR ≤ 96. L1: l1-reader q1 int8 baseline + variant; `compare.json` PASS;
outputs bit-identical or within recorded tolerance. q2/q4: structural + compile acceptance (no fixture).

## What I did

1. **Transform** `apply_scaleout.py` (sha `e1cc9979…`) → `variants/scaleout.loom` (sha `7f5aefe6…`),
   diff `diffs/scaleout-vs-base.diff` (sha `d1e75efc…`). Anchored pattern matching on the deployed
   program's exact site shapes; fail-closed on any miss, duplicate, or dominance violation.
   Selftest: identity + positive + **5 negative controls** — ALL PASS. **54 sites** converted
   (q1/q2/q4 × 18 = 9 K + 9 V incl. FAR): per site `vector.splat f16` → `scalar.extf f16→f32`,
   `sitofp …8xf16` → `…8xf32`, `vector.mulf`/`vector.extf` deleted; K `vector.dotf` re-pointed at
   the raw-code vector + scalar `scalar.mulf(dot, scale)`; V consumer `scalar.mulf(p, scale)`
   before the splat, fmaf re-pointed at the raw code. Record `records/apply-scaleout.json`
   (sha `70d8e36c…`): 90/108/144 edits. Absorbed structural fact: deployed FAR **V** sites carry
   **no** index chain (prior `far_sharepos` shares the K site's `2*rb_i+hf`), so chains accept
   0 or 2 index lines — nothing else.
2. **Compile table** `compile_table.py` (sha `904fda4d…`), pinned compiler SDK 0.3.0, target gfx1151,
   record `compile/compile-table.json` (sha `e09694fd…`). Base rows reproduce the task's pinned
   table **exactly** (automated provenance check, `provenance.ok=true`).
3. **L1**: both arms via the recorded invocation (`PRESET=gfx1151 HARNESS=…harness-gfx1151 timeout
   980 bash run_bridge.sh <rundir> <spec> 900`), same sha-pinned fixture as
   `work/l1-reader/runs/q1/int8`, oracle compare via `compare_q1.py`. Record
   `records/l1-scaleout.json` (sha `5fd7118e…`). Determinism: scaleout q1 hsaco identical on
   recompile (`5a417466…` twice).

## What I measured

### Compile table (gfx1151; VGPR raw/rounded-24, occ, tier, spill, limiting, static icount)

| program | kernel | VGPR | occ | tier | spill | limiting | icount |
|---|---|---|---|---|---|---|---|
| base | q1 | 92 / 96 | 100% | 16/16 | 0 | max_waves | 2581 |
| base | q2 | 120 / 120 | 75% | 12/16 | 0 | amdgpu.vgpr | 3706 |
| base | q4 | 172 / 192 | 50% | 8/16 | 0 | amdgpu.vgpr | 6249 |
| **scaleout** | q1 | **88 / 96** | **100%** | **16/16** | **0** | **max_waves** | **2461** (−120) |
| scaleout | q2 | 120 / 120 | 75% | 12/16 | 0 | amdgpu.vgpr | 3608 (−98) |
| scaleout | q4 | **168 / 168** | **56%** | **9/16** | 0 | amdgpu.vgpr | 6232 (−17) |

**Gate: PASS** — q1 occ 100%, tier 16/16, spill 0, limiting `max_waves`, rounded VGPR 96 ≤ 96 (raw
88, −4; rounded unchanged, granularity 24). q4 side win: raw 172→168, rounded 192→168, occ 50%→56%, tier 8→9.

### L1 (venus emulator, R8 fixture: pool=1056 blocks=66 tokens=1 spans=1 length=1 start=1040)

Both arms bridge rc=0. Base outputs **bit-identical to the recorded baseline** (`pm 7f1031db…`,
`pl 9a87b33a…`, `po 45d55932…`) — third confirmation after `records/l1-reader-int8.json` and the
prior lane's `baseline_outputs`. Oracle deltas (tolerances: pm 1e-3 abs; pl/po 1e-2 abs + 1e-3 rel):

| arm | pm max_abs | pl max_abs | po max_abs | n_over | sentinel | inactive_exact |
|---|---|---|---|---|---|---|
| base | 1.7671e-8 | 4.5187e-6 | 1.8614e-7 | 0 | ok | ok (33 active) |
| scaleout | **1.7494e-8** | 4.5187e-6 | **1.6654e-7** | 0 | ok | ok (33 active) |

`compare.json` verdict **PASS** both (shas `7d8d05be…`, `4d688ce9…`). **Not bit-identical, by construction**:
scaleout vs base max abs delta pm 2.2352e-8, pl 3.8147e-6, po 2.3842e-7 (n_diff 290/792, 40/792, 60,078/101,376)
— f16-epsilon level, ~4 orders inside tolerance; scaleout lands *closer* to the f32 oracle on pm/po, identical
on pl. Claim: **tested** at L1 emulator level, scope = this one fixture; equivalence is within-tolerance, not bit-level.

### Dynamic instruction count (emulator wave_instructions, q1 dispatch 11)

| arm | wave_instructions | note |
|---|---|---|
| pre-opt int8 (recorded baseline, program `0d5b2b20`) | 2,722,864 | scaleout is 2.44% below it |
| deployed `all` (= my base arm) | 2,788,584 | the +2.41% cost prior lane reported |
| **scaleout** | **2,656,560** | **−132,024 (−4.73%) vs base** |

The deployed `all` variant's known +2.41% cost (prior REPORT.md:92) is recovered and over-compensated. Mix delta
(per wave): removed `v_cvt_f32_f16` −177,408, `v_perm_b32`/`v_pk_add_f16`/`v_pk_mul_f16` −101,376 each,
`v_xor_b32_e32` −50,688, `s_delay_alu` −42,072; added `v_cvt_f32_i32_e32` +202,752, `v_bfe_i32` +152,064,
`v_ashrrev_i32_e32` +50,688, `v_fmac_f32_e32` +23,376, `s_waitcnt` +14,040 — the i8→f32 software sequence on
gfx1151 replaces a longer f16 dequant chain. Tick-span (simulated ticks, **not** cycles): per-wg spans 852,440 →
844,248 (−0.96%); dispatch envelope 3,074 in both arms. Secondary.

## What I conclude

- **scale_out is compile-clean and gate-passing on all three kernels** (q1 gate exact; q2 neutral;
  q4 occupancy-improving), **tested** on the q1 L1 fixture within recorded tolerance, and runs
  **−4.73% fewer dynamic wave instructions than the deployed program** (`tested`, emulator, one
  fixture, artifact `5a417466…`).
- It completes the prior lane's trade: they met the q1 occupancy gate at +2.41% instruction cost;
  this keeps every resource win and removes the cost.
- Recommendation: candidate for a pre-registered APU window (decode, 4×33K family) before any
  deployment; nothing here prices latency hiding, and the emulator cannot.

## What I could not determine

- Net decode throughput on gfx1151 silicon (no card in scope); the ranking may not transfer
  (s_waitcnt +14,040/wave is a stall-side signal the emulator does not price).
- q2/q4 value equivalence beyond structure — no length-2/4 fixture; **unsupported** at L1, not refuted.
- Whether the FAR V sites' shared position index behaves identically on other shapes (only R8 fixture exercised).

## Friction

Unclear directions: none — the task's fallback clause (q2/q4 structural) resolved the fixture gap. Surprising
defaults: `run_bridge.sh` resolves relative spec paths against the workdir, and the l1-reader manifest's
`kernel.hsaco` pin (`17b5011f…`) belongs to the *older* program generation (`0d5b2b20`), not the deployed
`5ade575f` — recompiling both arms from current pins was required. Missing tooling: none.

## Pre-existing findings

- l1-reader manifest `kernel.hsaco` pin (`17b5011f…`) stale w.r.t. deployed `5ade575f…`:
  `runs/q1/int8/kernel.hsaco` no longer matches production code.
- `records/l1-opt-variants.json` pins baseline program `adf6f0d0…` while `records/l1-reader-int8.json`
  pins `0d5b2b20…` — two "baseline" shas in one campaign (outputs identical; lineage ambiguous).
- `compare_q1.py` tolerances are absolute-dominated (pl/po 1e-2 abs vs po values ~0.1–0.3): a
  bit-level regression below 1e-2 passes the oracle gate silently.
- Deployed `all` variant carries a known +2.41% executed-instruction cost on the q1 fixture
  (prior REPORT.md:92), shipped without a recorded re-derivation; scale_out removes it.
- Prior `q1_far_sharepos` was a codegen no-op (byte-identical hsaco) yet remains in deployed source
  — why FAR V sites carry no index chain; future matchers must accept 0-or-2 lines.