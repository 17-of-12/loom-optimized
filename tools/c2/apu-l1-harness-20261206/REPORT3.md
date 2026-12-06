# REPORT3 — the dynamic half: the writer in the chain, geometry failures as refusals (gfx1151)

Date: 2026-12-06. Builds on REPORT2.md (kept unmodified; its chain, its numbers, its
oracle rev 2). Static half: `lean-kernel/scripts/arena-geometry-check.py`, wired as the
`arena-geometry` section of `scripts/cpu-only-check.sh`. Tooling floor:
`/home/user/projects/lean-kernel/AGENTS.md`; profiler visibility:
`docs/45-PROFILING-STACK.md` (not restated here). Host: venus; emulator via
`lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh`, preset gfx1151.

## What was asked

Extend the working reduced-shape L1 (REPORT2: `far_zero -> far -> ts2`, tokens 128,
context 1280, pool 1280, layer 0, max_abs 1.8e-3) to (1) include the writer
`g_ink_kv_prep_store` with `k_in`/`v_in` materialised and the oracle comparing what the
writer stored against what the readers view; (2) run layer 7 so the plane-15 term is
exercised — the consistent fp8 chain must pass, the variant's readers must be run against
both arena sizes; (3) a boundary page map whose physical page is `pool/16 - 1`, putting
the max-slot term on the arena's last byte; (4) show the f16 variant's split — its
readers' planes 14/15 view arena bytes the writer never wrote — then the deployed fp8
program passing; (5) bound-aware refusal: per kernel, the maximum byte offset reachable
from the fixture's constants and page map, compared against the arena the kernel was
given, refused **before running**; (6) this report, committed, plus one line to
`AGENTS.md` trap 46 in lean-kernel pointing here, committed separately.

## What I did

New files, all under `work/`: `bounds.py` (the bound-aware refusal), `chain3.py` (the
driver: `kv_prep_store -> far_zero -> far -> ts2`), `demo_r5.py` (the content-only
counterfactual). Changed: `gen_inputs.py` (writer kernel in the shape table, `k_in`/
`v_in` fixtures, layer/page-map/arena overrides, `fp8_e4m3_encode_rne`), `oracle.py`
(`writer_reference`, `reader_planes`, `expected_arena`, `score_raw`, and the page map
now reaches `att_reference`). Records: `runs/chain3/*/chain3_results.json` (sha256,
first 16: L0 `2bd061180e95b316`, L7-identity `b9f2f7b755c70194`, L7-boundary
`42740eff90d84441`, L7-pert `764e98ba9b121cd8`, variant-rfp8 `4f6977fe6efb9b47`,
variant-rf16 `2aecb855d6f519e9`, r5-demo `dd3459c6ff566331`).

Inputs (shas, full): program `arm_f_small.llm`
`db010413b9ac43bb7367bc1d88ab96c3bf0c0cda001aaa76bcd664009d08a73a`; variant program
`ours_f16.llm` `8b470204886afd5f8513fb21015372a161f8d88427897eb696bd5b2ea27fb39b`.
hsaco shas (first 16): writer `f1661d93dbe39c99` — **byte-identical in the deployed and
the variant compile dirs** (the variant patch touched reader bodies only); far_zero
`ede5a01c0a9bea0c` (identical both dirs); far `b7dd6dc7beb9b3be` deployed vs
`3256b161e9c84aa6` variant; ts2 `a3565fe98beeff40` deployed vs `32560a00a9643377`
variant. The variant readers' launch signatures are asserted equal to the reduced
program's before any variant run (`chain3.py`).

## 1. The writer model — two device-exactness corrections, both measured

`oracle.writer_reference` ports `g_ink_kv_prep_store` (arm_f_small.llm:23348): per
(token, kv head), K scaled by `min(qk_thr/(sqrt(Σk²)+eps), 1)`, V by `rsqrt(Σv²/128+eps)`,
f32, then `fptrunc` to e4m3, stored through `g_kv_offset8` at
`slot = physical*16 + pos%16`, `plane_slot = plane*pool + slot`, 1024 B rows. Getting it
to byte-exactness required two corrections, each found by measurement, not by reading:

- **Per-head norms.** My first draft summed Σk² over the whole token; the device reduces
  inside each subgroup (one kv head per subgroup). The tell: the device's rows were the
  model's × ~1.42 ≈ √2 — the model's `kf` had been computed from 8× the per-head Σk²
  (22.627/31.9 ≈ 0.71 instead of the clipped 1.0). Fixed: `axis=1`.
- **The e4m3 rounding rule.** `gen_inputs.fp8_e4m3_encode` has a carry bug: when the
  mantissa rounds to 16 it clamps to 15 instead of carrying into the exponent (1.9987 →
  1.875, not 2.0; ~5% of values). The device's `fptrunc` is true round-to-nearest: on
  one written row it matches `fp8_e4m3_encode_rne` (new, carry-correct) 1024/1024 and
  the old encoder 977/1024. The **tie rule was probed on the device**, not assumed: a
  crafted `k_in` (`[1.9375, 22.0, 2.125, -1.9375]`, ‖k‖ = 22.27 so `kf` clips to exactly
  1.0 and `fptrunc` sees exact midpoints) stored `0x40, 0x5b, 0x40, 0xc0` — 1.9375→2.0
  (not half-down), 2.125→2.0 (not half-up) ⇒ **ties-to-even**, IEEE RNE. The arena
  FIXTURE stream stays on the old encoder on purpose: it only needs to be random fp8
  bytes, and keeping it pinned keeps REPORT2's staged bytes reproducible (verified
  below). `fp8_e4m3_encode`'s docstring now says exactly this.

With both corrections: the writer's writeback is **byte-identical to the model** —
2,621,440/2,621,440 at layer 0 and 20,971,520/20,971,520 at layer 7, all 256 written
slots byte-exact, `decoded_max_abs 0`, writeback sha256 == expected sha256 (full, L7:
see `runs/chain3/deployed-L7-identity/chain3_results.json`). The f32 accumulation-order
residual I predicted (~1e-7 relative) never surfaced as a byte difference on this
fixture: `kf` clips to exactly 1.0 for every head (‖k‖ ≈ 11 ≪ 22.627), so the stored
value is `fptrunc(k0)` and the tie rule is the whole story.

## 2. The chain, all runs

`chain3.py --mode {deployed,variant} --layer {0,7} [--page-map identity|boundary]
[--reader-arena fp8|f16] [--control-perturb-kv]`. Every stage: spec → bound check
(refuse before running) → run → score. far_zero scores 128/128 zeros everywhere
(sha `076a27c79e5ace2a`, identical to REPORT2's).

| run | stage | bounds | score (max_abs, n_exact) |
|---|---|---|---|
| deployed-L0-identity | writer | pass, margin 0 | **byte-exact 2,621,440/2,621,440** |
| | far | pass, margin 1,179,648 | out 1.837e-03 (26000/393216) — **sha-identical to REPORT2** |
| | | | far_m 2.861e-06, far_l 4.272e-04, far_end 0 — all REPORT2 shas |
| | ts2 | pass, margin 0 | out 5.294e-04 (4029/393216) |
| deployed-L7-identity | writer | pass, margin 0 | **byte-exact 20,971,520/20,971,520** |
| | far | pass, margin 1,179,648 | out 1.466e-02 (24762/393216), far_m 3.815e-06, far_l 5.493e-04, far_end 0 |
| | ts2 | pass, margin 0 | out 8.121e-04 (3768/393216) |
| deployed-L7-boundary | writer | pass, margin 0 (max_phys 79) | **byte-exact 20,971,520/20,971,520** |
| | far / ts2 | pass | out 1.466e-02 / 8.121e-04 — ≡ identity run (below) |
| variant-L7-rfp8 | far | **REFUSED OUT_OF_BOUNDS** | margin −18,612,224, not run |
| | ts2 | **REFUSED OUT_OF_BOUNDS** | margin −20,971,520, not run |
| variant-L7-rf16 | far | pass, margin 2,359,296 | out/far_m/far_l/far_end **0 vs zero-model, 100% n_exact** |
| | ts2 | pass, margin 0 | out **0 vs zero-model, 100% n_exact** |
| deployed-L7-pert | writer_pert | pass, margin 0 | byte-exact 20,971,520/20,971,520 (perturbed inputs) |
| | ts2_pert | pass, margin 0 | out 7.040e-04; **sha ≠ base ts2** (writer data reaches the reader) |

REPORT2 continuity, stated with receipts: the layer-0 far buffers are **byte-identical**
to REPORT2's (`runs/chain/gfx1151/far/`: out `3e9f60f8958dcf1c`, far_m `fe61a941b69465e7`,
far_l `f4f480910c4b8428`, far_end `8fccf3dbfc9638ef`; far_zero `076a27c79e5ace2a`) —
the writer writes slots 1152..1279, far reads slots 0..127, and the fixture stream is
unchanged (`KIND_ORDER` puts `kv_prep_store` last; `k_in`/`v_in` draw from a separate
rng, `KV_IN_SEED_DELTA`). The layer-0 ts2 sha differs from REPORT2's (`0c28f6b9…` →
`2c57002c…`) **because the chain changed**: REPORT2's ts2 read fixture-random K/V at
keys 1152..1279; REPORT3's ts2 reads the writer's stored K/V there, and its oracle
expectation is built on the writer's actual writeback. Both max_abs values (6.292e-04 →
5.294e-04) are inside the documented device-rounding class.

Layer-7 far max_abs (1.466e-02) is larger than layer-0's (1.837e-03) for a mundane
reason: far reads slots 0..127 of plane 14, which at layer 7 are fixture-random (the
writer writes 1152..1279) — the residual scales with the data, not the geometry. The
oracle comparison is against the same bytes the device read, so the chain passes.

## 3. Boundary page map

`gen_inputs.page_map_of(..., "boundary")` reverses the run's referenced pages
(72..79): the run's first tokens land on physical 79, so the writer's max-slot term
(`madd(15, 1280, 1279)` at plane 15) sits on the arena's **last byte**: bound
`max_offset 20,971,519 == arena_bytes − 1`, margin 0, `max_physical 79`
(`runs/chain3/deployed-L7-boundary/chain3_results.json`). The writer is byte-exact
under the map; the chain passes. Boundary ≡ identity in the readers' outputs
(far 1.466e-02, ts2 8.121e-04, same n_exact) — correctly so: the map permutes *where*
each token's K/V lives, but writer and reader agree on the map, so every key position
still reads its own token's K/V, and softmax is permutation-invariant. The writer's
writeback bytes do differ between the two maps (receipt: sha inequality in the run
dirs) — the map is exercised, not vacuous.

## 4. The variant's split, and the deployed pass

Geometry facts, from the variant program's own constants (`chain3.py` records them):
readers `pos_bytes 2048`, `arena_elem f16`; writer 1024/f8E4M3. At layer 7, pool 1280:
the readers' plane-15 window starts at `15 × 1280 × 2048 = 39,321,600` — **1.875×**
the fp8-declared arena (16 × 1280 × 1024 = 20,971,520), exactly as the task states.

- **Against the fp8-declared arena** (`--reader-arena fp8`): both readers are refused
  before running (§5). Writer window vs reader window, planes 14/15:
  `[18,350,080..19,660,800)` / `[19,660,800..20,971,520)` vs `[36,700,160..39,321,600)` /
  `[39,321,600..41,943,040)` — **overlap 0 bytes**. The readers' planes 14/15 view arena
  bytes the writer never wrote, arithmetically, before any run.
- **Against an arena at their own geometry** (`--reader-arena f16`: writer writeback at
  fp8 offsets + 20,971,520 B zero tail): in bounds, runs, and the outputs are the
  **zero model to 100% n_exact** (far out/far_m/far_l/far_end, ts2 out — all max_abs 0,
  all 393216/393216 or 3072/3072 or 128/128). The readers compute exactly what their
  addressing names: the unwritten tail. Variant far out and ts2 out are both all-zero
  (sha `106f0647ae10…`, identical).
- **The split** vs the deployed chain on the same fixture: far.out max_abs 508.1,
  far.far_l 695.1, far.far_m 15.96, ts2.out 3.079 (variant − deployed, f32). The
  deployed fp8 program passes at the same layer (§2), which is the other side of the
  split: geometry-consistent readers see the writer's data; the variant's see nothing.

## 5. Bound-aware refusal — and why content cannot do this job

`bounds.py` computes, per kernel, the maximum byte offset reachable from the program's
own constants and the fixture's page map: the kernel's `%pos_bytes`, its `layer*2`
plane term, its `index.assume` pool range, and the page map's maximum physical page for
the kernel's key domain (far: keys [0, F), F predicted host-side by the run model;
ts2/writer: the run's positions). It reuses the static gate's interval machinery
(`E`/`Caps`/`Address`, imported from
`lean-kernel/scripts/arena-geometry-check.py`) and cross-checks every closed-form bound
against the gate's `E.apply` propagation — a disagreement raises `BOUNDS_INCONSISTENT`
instead of reporting a number. Verdict convention is the gate's: `max_offset >=
arena_bytes` ⇒ `OUT_OF_BOUNDS`, refused **before running** (`refused_before_run: true`
in every refusal record). Margins at layer 7, fp8 geometry: writer 0, ts2 0, far
1,179,648 (far reads only slots 0..127). Variant geometry vs the fp8 arena: far
−18,612,224, ts2 −20,971,520. Refusal message (verbatim, far):

> g_ink_attention_flash2_far at layer 7 reaches byte 39,583,743 of a 20,971,520-byte
> arena (margin -18,612,224) - refusing before running (max_offset >= arena_bytes, the
> static gate's convention)

**The R5 demo** (`demo_r5.py --probe`, `runs/chain3/r5-demo/r5_results.json`): the
writer at layer 7 handed a layer-0-sized (2-plane, 2,621,440 B) arena. Every store
lands in planes 14/15, entirely outside it (overlay offsets 19,529,728..20,971,519), so
a content-only comparison sees **zero expected difference — it would PASS**. The
bound-aware check refuses: margin −18,350,080. And the emulator probe: the writer ran
against the too-small arena anyway (bypassing the gate) — **rc 0, "harness: ok"**,
writeback identical to the staged zeros: the device **silently drops** the out-of-bounds
stores. No content-level instrument and no device error can see this; the bound check is
the only detector. That is the dynamic half's reason to exist.

## 6. Control: the writer's data really reaches the reader

`--control-perturb-kv` (deployed L7): perturbed `k_in`/`v_in` (separate rng), writer
rerun — byte-exact against the perturbed-input model (20,971,520/20,971,520) — then ts2
on the perturbed writeback: **sha differs from the base ts2** (`7ea95a3394f3…` vs
`666106d24d28…`) and matches the perturbed overlay oracle (max_abs 7.040e-04,
n_over_1e-2 = 0). far's out sha is unchanged between the base and perturbed runs
(`1e7eff966435…` both) — far reads only slots 0..127, which the writer never writes, so
the perturbation cannot reach it, and it does not. The chain is not vacuous: change the
writer's input and ts2's output moves, exactly where the geometry says it should.

## Claims and scope

- `tested` (L1 emulator, content-level, gfx1151 preset): the writer's stored bytes
  (byte-exact, two layers, both page maps, perturbed control); the deployed chain at
  layers 0 and 7 (within the documented device roundings); the variant readers' zero-model
  match (100% n_exact); the split magnitudes; the tie rule (device probe); the RNE
  encoder (1024/1024 + 2.6M/2.6M and 20.9M/20.9M byte-exact).
- The bound arithmetic itself is exact integer algebra over the programs' parsed
  constants and the fixture's page map — no floats — cross-checked against the static
  gate's interval propagation on every kernel it bounds. The refusals are host-side
  verdicts; no device run backs them (that is the point), and the R5 probe shows the
  emulator would not have complained.
- **Unproven / out of scope**: hardware silicon (everything is the L1 emulator); shapes
  other than tokens 128 / context 1280 / pool 1280 (REPORT2's scope); layers other than
  0 and 7 (the bound formula is layer-parameterised, but only these two ran); the
  device's fptrunc saturation above 448 (no fixture value comes near); the device's
  out-of-bounds behaviour beyond the single R5 probe (one kernel, one arena size);
  reasoning-text reproducibility at ≥8k context (the L2 instrument is content-only at
  depth, per the standing note).

## What I could not determine / existing findings

- The static gate's **self-test is red on this tree** (pre-existing; `scripts/` is
  clean in git, I touched none of it): `SELFTEST: FAIL (2)` — `pool-not-admitted`
  expects `POOL_NOT_ADMITTED`, got `pass`; `pair:f16-window-base` expects
  `refuse:POOL_NOT_ADMITTED`, got `pass`. The `--pairs` wiring that
  `cpu-only-check.sh` runs is green for the variant's `STRIDE_MISMATCH` refusal, but it
  reports `f16-window-base pass (None)` where the gate's own self-test expects a
  refusal — the two disagree, and the pool-admission check does not fire. Not fixed
  here (this task is the dynamic half); recorded so the red is not mistaken for mine.
- One harness behaviour worth a trap: an `rw`/`input` buffer whose staged file is
  smaller than the spec's `size_bytes` is **not rejected** — the harness reads the file
  into the buffer and the kernel reads whatever follows (my rev-1 variant run measured
  garbage past a truncated arena: far.out max_abs 30.19 vs the zero model, before I
  found the truncation). The bound check now refuses those cases before they can happen,
  but the harness itself stays silent about size mismatches.

## Friction

Unclear directions: the task's item 5 was truncated mid-sentence in my brief ("refuse
before…"); I read it as "before running" — which is what the static gate's convention
and the R5 demo both support.
Surprising defaults: the emulator silently drops out-of-bounds stores (rc 0); the
harness silently accepts a staged file smaller than the declared buffer; the static
gate's self-test disagrees with its own `--pairs` wiring on `f16-window-base`.
Missing tooling: a harness-level buffer-size check (spec `size_bytes` vs staged file)
would catch the truncation class without the bound model; until then `bounds.py` covers
it for the chain's kernels.

---

## Addendum (2026-12-07): the `n_exact` column above, and the gate that now reads it

Nothing in the tables above changed. This addendum states what the recorded scores
mean, because they were recorded by a harness that never judged them.

`n_exact` is elementwise bit-equality (`a == e`, cast to f64) of the device buffer
against the host oracle's expected value. It is a **rounding fingerprint**, not a
correctness rate, and `oracle.py`'s own docstring says the distributions are
"reported ... rather than pass-fail at an invented tolerance". Two consequences, both
visible in the tables above and both measured, not assumed:

* A **correct** arm scores low: the deployed chain's `ts2.out` is 3,768/393,216 exact
  (0.96%) and the rebased arm's is 1,661/393,216 — both are inside the documented
  device-rounding class (max_abs 8.1e-4 / 8.4e-4, every element <= 1e-3, zero elements
  > 1e-2). Read as a match-rate, a correct kernel looks broken.
* The **known-bad** arm scores 100%: the variant's readers (2,048 B/plane) view bytes
  the writer never wrote, and `chain3.py` scored them against the expectation built
  from *those* bytes — the zero model. `out/far_m/far_l/far_end 393,216/393,216 exact,
  max_abs 0` (§4 above) is the readers agreeing with their own addressing, not with
  the chain. Read as a match-rate, the split looks perfect. That is why the recorded
  metric is **inverted for the controls**.

The corrected metric now lives in the tree as a command: **`work/chain-gate.py`** (with
`work/chain_metric.py` for the metric and thresholds, `work/diag_de.py` for the
rounding-class diagnostic; promoted from the 913fd366 prototype, thresholds unchanged).
It compares each device buffer against the **chain-contract** oracle — what the readers
must output if they see the writer's stored K/V — and returns ACCEPT / REFUSE /
BOUNDS-REFUSED, with `--controls` as the calibration battery (known-good ACCEPT,
known-bad REFUSE, bounds-refusal reported, never faked). Current results, committed
under `records/`: deployed ACCEPT (exit 0), rebase-fp8 ACCEPT, rebase-fp8-honest
(`c8ab834b...`, the assume-narrowed program) ACCEPT, variant-rf16 REFUSE (exit 1:
far.out max_abs 508.1 vs a 5.0e-2 threshold), variant-rfp8 BOUNDS-REFUSED (exit 2:
margins -18,612,224 / -20,971,520). The patched-vs-unpatched device delta is exactly
zero on every scored buffer (`records/patched-vs-unpatched-l1.json`): the assume patch
changed ts2/writer codegen (ts2 vgpr 256->240, sgpr 75->68, spill rows 9->46) without
moving a single device bit at this shape.
