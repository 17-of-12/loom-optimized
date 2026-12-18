# REPORT — kvint8-apu-port-20261217 opt variants: q1/q2/q4 VGPR/occupancy + q1 vectorized scale staging

## What I was asked

Explore optimization variants in `work/opt/` only (pinned `gen_kvint8_apu.py` and
`out/llm.int8.loom` untouched; no git, no card, no service): per-variant compile numbers
for q1/q2/q4 VGPR/occupancy + q1 vectorized scale staging; best variant with exact diff
and compile table; no semantic weakening; whether the MASTER-PLAN §4.5 q1 occupancy gate
can be met and at what cost.

## What I did

1. `apply_variant.py` (sha256 `61dbff34…284`): anchored, fail-closed patcher. Reads the
   pinned program (sha verified `adf6f0d0…f48`), applies named transforms to the q1/q2/q4
   def bodies only, then verifies: bytes outside touched bodies identical (masked
   compare), a same-body dominance scan over every `%name` (subsumes "every scf.yield
   operand defined"), brace balance, per-def added/removed accounting. Anchor drift dies
   with a named error. Records: `records/apply-*.json`.
2. Transforms: `q1_near_interleave`/`q24_near_interleave` reorder the NEAR page body from
   `[Ksites0-7][Vsites0-7][Kcons0-7][middle][Vcons0-7]` to
   `[Ksite0,Kcons0 … Ksite7,Kcons7][middle][Vsite0,Vcons0 … Vsite7,Vcons7]` — pure
   reordering of pure ops; each f16 dequant intermediate (16 `vector<8xf16>` live across
   the region today) dies at its point of use; no arithmetic operand changes order.
   `q1_vecstage` = plan §4.2 one-shot scale staging: 32 wave-0 lanes × `vector<4xf16>`
   (256 B exactly) replace the scalar scale chains inside the `%si` loop; same arena
   addresses, LDS layout, barriers, `%cLDS` 4352. `q1_far_sharepos` = delete the duplicate
   `2*rb_i+hf` chain behind the FAR V scale load. `q1_fallback` = §4.5 fallback (codes-only
   LDS 4096, scales from the arena sidecar). Combinations `q1_all`, `q24_all`, `all`.
3. `compile_loop.py` (sha256 `45543594…88d2`): compiles q1/q2/q4 roots per variant with
   the pinned compiler (timeout 120 s/call, all ≈0.3 s), extracts resource fields incl.
   residency rows, writes `records/compile-<tag>.json`.
4. L1 differential: each q1 variant hsaco run under the campaign's rocjitsu gfx1151
   emulator bridge on venus (no card): `QUAL=… PRESET=gfx1151 HARNESS=…/harness-gfx1151
   timeout 960 bash …/loom-bridge/run_bridge.sh <rundir> <spec.json> 900`, on the R8
   fixture (pool=1056, blocks=66, tokens=1, spans=1, length=1, start=1040); outputs
   compared bitwise against the pinned baseline run. Record: `records/l1-opt-variants.json`.

## What I measured

### Compile table (gfx1151, pinned compiler; VGPR raw / rounded-allocation / occ / tier; ic = static icount)

| program | q1 | q2 | q4 |
|---|---|---|---|
| base s52 | 82 / 96 / 100% / 16, ic 3863 | 107 / 120 / 75% / 12, ic 4874 | 176 / 192 / 50% / 8, ic 7846 |
| current int8 (pinned) | 113 / 120 / 75% / 12, ic 2519 | 131 / 144 / 62% / 10, ic 3657 | 198 / 216 / 43% / 7, ic 6269 |
| q1_near_interleave | **92 / 96 / 100% / 16**, ic 2562 | =current | =current |
| q1_vecstage | 113 / 120 / 75% / 12, ic 2538 | =current | =current |
| q1_far_sharepos | 113 / 120 / 75% / 12, ic 2519 | =current | =current |
| q1_fallback | 113 / 120 / 75% / 12, LDS 4096, ic 2622 | =current | =current |
| q24_near_interleave | =current | **120 / 120 / 75% / 12**, ic 3706 | **172 / 192 / 50% / 8**, ic 6249 |
| **all (best)** | **92 / 96 / 100% / 16**, ic 2581 | **120 / 120 / 75% / 12**, ic 3706 | **172 / 192 / 50% / 8**, ic 6249 |

All rows spill 0. `all` q1 limiting resource = `max_waves` (q2/q4 still `amdgpu.vgpr`).
Rounded units from `residency_constraints` (granularity 24) match the task's baseline
table exactly. `all` rounded VGPR units 96/120/192 = base s52's exactly — the int8
occupancy regression is fully erased on all three kernels. Determinism: `all` q1 hsaco
`42cad520…a8bf0` on two compiles (`records/determinism-*`).

### Negative results (with the number that kills them)

- `q1_far_sharepos`: q1 hsaco **byte-identical** to the pinned baseline hsaco
  (`17b5011f…da63a` both) — the compiler already CSEs the duplicate pos chain; icount and
  VGPR delta 0. Dead transform.
- `q1_vecstage` alone: no resource change (113/120/75%/12) — the scalar chains were not
  the VGPR bottleneck. But executed wave_instructions on the fixture fell 2,722,864 →
  2,721,504 (−1,360, −0.05%): vector staging is cheaper to execute.
- `q1_fallback`: VGPR stays 113 (rounded 120) — confirms FINDINGS-q1-occupancy.md's note
  that the §4.5 fallback does not reach ≤96; LDS 4352→4096 does not help, VGPR limits occ.

### L1 equivalence (venus emulator, R8 fixture, outputs pm/pl/po)

All five q1 runs rc=0; outputs **bit-identical** to the pinned baseline (`pm 7f1031db…`,
`pl 9a87b33a…`, `po 45d55932…`): q1_near_interleave, q1_vecstage, q1_far_sharepos,
q1_fallback, q1_all. Claim: **tested** at L1 emulator level, scope = this one fixture.
q2/q4: **not_attempted** — q2 requires length==2, q4 length==4 (`%len_ok`); the length=1
fixture drives both all-inactive and no length-2/4 fixture exists on venus. Their
equivalence is structural only (same anchored engine + dominance scan + compile
acceptance): unsupported at L1/L2, not refuted.

### Run-level instruction counts (emulator wave_instructions, same fixture)

baseline 2,722,864 · q1_all 2,788,584 (+2.41%) · near_interleave 2,789,944 (+2.46%) ·
vecstage 2,721,504 (−0.05%) · fallback 2,726,576 (+0.14%). The interleave's +43 static
instructions amplify through the hot NEAR loop; the emulator cannot price latency hiding.

## What I conclude

1. **The §4.5 q1 occupancy gate CAN be met.** Gate wording (§4.2 compile-gate sentence):
   "LDS 4352, VGPR ≤ 96 rounded (base 82/96), occupancy 100%, tier 16/16, spill 0,
   limiting max_waves." `q1_near_interleave` (and `q1_all`) hits every condition: LDS
   4352, VGPR 92 raw / 96 rounded, occ 100%, tier 16/16, spill 0, limiting `max_waves`.
   Cost: +43 static icount (+1.7%), +2.46% executed instructions on the fixture; no
   semantic weakening — only pure ops reordered, dominance scan proves no forward ref.
2. **Best variant: `all`** (`variants/all.loom` sha256 `5ade575f…a59`; diff
   `diffs/all-vs-current.diff` sha256 `a5a23fc8…9a49e6`, 258+/255− lines — the q1 vecstage
   hunk 17+/8− is the only new semantics, the rest is reordering; q2/q4 diff:
   `diffs/q24_all-vs-current.diff`). All three kernels at base occupancy: q1
   92/100%/16, q2 120/75%/12, q4 172/50%/8.
3. Keep `q1_vecstage` for its execution-cost win (−0.05% wave_instructions) though it
   buys no occupancy alone; `q1_far_sharepos` is dead (byte-identical hsaco); the §4.5
   fallback is refuted as a gate-meeting path (VGPR 113).
4. Mechanism: int8's f16 dequant intermediates for all 8 K + 8 V NEAR sites were
   simultaneously live across the region; interleaving site with consumption shortens the
   live ranges (q1 −21, q2 −11, q4 −26 raw VGPR).

## What I could not determine

- Net decode throughput: occupancy vs +2.46% instruction cost needs an APU decode window
  (card) — not attempted, out of task scope. Gate met; runtime target movement is open.
- q2/q4 value-equivalence beyond structure (no emulator fixture); whether the emulator
  wave_instructions ranking transfers to gfx1151 silicon.

## Friction

Unclear directions: MASTER-PLAN F2 reads "LDS 4352 or VGPR >96 → G4 kills" but 4352 B is
the plan's own §4.1 design point; I applied the §4.2 compile-gate sentence instead —
worth a one-line clarification in the plan. Surprising defaults: the rocjitsu bridge runs
a fixture in <1 s — L1 differentials are far cheaper than planning docs imply. Missing
tooling: no q2/q4 reader fixture (length==2/4); reader generators are hardcoded per
kernel. Also: `index.cmp` takes `: index` annotations, not `: i1` — cost one compile
cycle to learn; undocumented in the campaign docs I could find.