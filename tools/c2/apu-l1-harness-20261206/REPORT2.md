# REPORT2 — the reduced-shape L1, made trustworthy (gfx1151, arm F far chain)

Date: 2026-12-06. Builds on REPORT.md (kept unmodified; it records the rev-1 failure).
Tooling floor: `/home/user/projects/lean-kernel/AGENTS.md`; profiler visibility:
`docs/45-PROFILING-STACK.md` (not restated here). Host: venus; emulator via
`lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh`, preset gfx1151.

## What was asked

REPORT.md's reduced-shape run failed its oracle: `far` max_abs 401.76 (`out`), 15.19
(`far_m`), 577.08 (`far_l`), `far_end` written as the constant 128 while the oracle
expected `context - tokens` = 1152; `ts2`'s `out` entirely NaN; two negative controls
did not fire. The hypothesis on record: the reduced program may not author the prefill
tile section, so the kernels run on empty work. Task: state what the program actually
authors; diagnose `far_end == 128` and ts2's NaN; re-run to a passing L1 (or prove
precisely why the shape cannot carry one); make the controls fire; write this report.

## What the hypothesis got wrong (one line)

The program authors the full prefill section and the kernels run on it. Both failures
were harness bugs: rev-1's oracle modeled the wrong kernel semantics for `far`, and
rev-1's staging ran `ts2` standalone on the NaN poison instead of on far's outputs.
Nothing in the program needed changing; nothing in the kernels needed changing.

## 1. What the reduced program actually authors (task 1)

All measured, not assumed, for the shape (tokens=128, context=1280, pool=1280, layer=0):

- **info** (t,4) i32: per token `[row=0, absolute position 1152..1279, live=1, 0]` —
  128 positions, the last `tokens` entries of the context (`gen_inputs.context_pos`).
- **tiles**: `[8, 0, 16, 32, 48, 64, 80, 96, 112]` — count 8, then each 16-token
  tile's start token. The harness hand-authors this; the program's own
  `@g_attention_fallback_list` (compiled from the same arm_f_small.llm for gfx1151,
  run on the fixture's info) writes exactly the same list:
  `probe_fallback.py` → `tiles_match: true`,
  tiles sha256 `e6ff0370d9f70198af2c8b8ee37b998908745dc369fa8f3f779b446290701fb2`,
  fallback `count = 0` (no short runs). The "empty work" hypothesis is refuted:
  the tile section is authored and consumed.
- **origins**: 40-byte row record (word 8 = 40 = page-map origin, in bytes) + the
  identity page map, block i → physical page i, 80 blocks.
- **far_end**: one value per token, published by `far` (not by the tile section):
  the run's F = `((pos_anchor - 1024) / 32) * 32` (arm_f_small.llm:25277-25285).
  Single contiguous run anchored at position 1152 → **F = 128 for all 128 tokens**.
  That is the consequence the task asked for: 128, not 1152.

## 2. `far_end == 128` is the kernel working (task 2)

- The write: `view.store %F_i32, %fe_v[%q_token]` at arm_f_small.llm:25775, inside
  `scf.if %live0` and `scf.if %mine`; F computed at :25277-25285. The kernel's only
  far_end op is this store — zero loads (far never reads far_end).
- ISA (llvm-objdump of the deployed hsaco, /tmp/far_dis.txt):
  `s_sub_u32 s60, s45, s52` (pos_a − 1024) at 0x12D0, `s_lshr_b32 s60, s60, 5` at
  0x12D4, `s_lshl_b32 s52, s60, 5` at 0x12F0, stored by `global_store_b32` at 0x429C.
- Coverage: tile 0 is the run's owner (gslot = 72 % 8 = 0 → is_slot0, :25265-25271);
  its 8 subtile waves (sub 0..7, chain at :25303-25313) each write F = 128 into their
  own 16-token slice → all 128 entries 128. Not an uninitialised value, not a chunk
  size: the authored F of the single run.
- Direct probes (`probe_far.py`, runs/probe/): E3 (all positions 2048) → far_end =
  1024 everywhere; E4 (positions 1152 + 2t, non-contiguous) → per-tile staircase
  128, 160, ..., 352 (each tile's own F over its own slice — sub-0 waves always
  store, broken chains cover only the anchor slice). E1 (far_end init 0xAAAAAAAA) →
  all 128 entries overwritten, zero poison left.
- Oracle (rev 2) `run_F_model` — a faithful port of the owner/chain predicates —
  predicts the deployed run's far_end **128/128 exact, max_abs 0.0**.

Rev-1's expectation (`context - tokens` = 1152) was a guess with no listing basis;
it is removed. The fix was to the harness, as the task allowed: the write is not
unconditional, it is run-conditional, and the fixture's run makes it 128.

## 3. ts2's all-NaN `out` (task 3)

Mechanism, from the listing (ts2 body :25831+):

1. Rev-1 staged ts2 **standalone**: `far_end` = −1 (poison), `far_m`/`far_l`/`att` =
   NaN (poison).
2. `has_far_init = far_pos > 0` (:25956): −1 as unsigned is huge → **true** → ts2
   loads far_m = NaN, far_l = NaN, att = NaN → `l_init`/`o_init` NaN.
3. `key_low = far_pos` (:25962) = 0xFFFFFFFF → negative key span → the key loop
   contributes nothing (the original run finished rc 0 quickly).
4. Epilogue `out = (o/l)·sigmoid(gate)` (:26859-26874) = NaN/NaN → **all-NaN out**.

So: poisoned inputs reaching the accumulators — not an unwritten buffer. Confirmed
deliberately (control A3): the original standalone run's `far_end.raw` is uniq `[−1]`
and its `out.raw` is `out_all_nan: true` over 393216 elements. In the real program the
three kernels share one scratch inside one `llm_advance` command; `chain.py` (§4)
reproduces that dataflow and the NaN disappears.

## 4. The passing L1 (task 4)

`chain.py`: far_zero (far_end output, memset 255) → far (far_end role patched
"output"→"rw", staged from far_zero's writeback; publishes out/far_m/far_l/far_end)
→ ts2 (far_end/out/far_m/far_l staged from far's writeback files; out role "rw").
All three runs rc 0 on the gfx1151 emulator. Oracle rev 2 scores them
(`runs/chain/chain_results.json`, sha256
`d16c5a088b8b3dc43ebf951506ff20762caaed5966f5fdc55e2892779c75e32a`):

| kernel   | buffer  | max_abs   | mean_abs  | n_exact    | n>1e-3 | n>1e-2 | sha256 (first 16)  |
|----------|---------|-----------|-----------|------------|--------|--------|--------------------|
| far_zero | far_end | 0         | 0         | 128/128    | 0      | 0      | 076a27c79e5ace2a   |
| far      | out     | 1.837e-03 | 3.811e-06 | 26000/393216 | 134  | 0      | 3e9f60f8958dcf1c   |
| far      | far_m   | 2.861e-06 | 3.379e-07 | 1548/3072  | 0      | 0      | fe61a941b69465e7   |
| far      | far_l   | 4.272e-04 | 1.061e-05 | 369/3072   | 0      | 0      | f4f480910c4b8428   |
| far      | far_end | 0         | 0         | 128/128    | 0      | 0      | 8fccf3dbfc9638ef   |
| ts2      | out     | 6.292e-04 | 1.393e-05 | 184/393216 | 0      | 0      | 0c28f6b906833a6c   |

(Rev-1 numbers for the same kernels: far out 401.76, far_m 15.19, far_l 577.08;
ts2 out all-NaN. The reduction is 5-6 orders of magnitude.)

What oracle rev 2 models that rev 1 did not — every item read out of the listing,
each verified by the numbers above:

- **far's operands**: no r/rel_bias/sinks/gate/sliding at all (launch signature
  :25216). Rev-1 applied the ts2-family reference (sinks init, bias, sigmoid) to far.
- **far's keys**: arena rows [0, F) through the page map, F = 128 — not 0..pos_t.
- **far's score domain**: log2. q pre-scaled by log2(e)/√128 = 0.12751743082459868
  **before** the f16 round-trip (:25393-25442), `vector.exp2f`, m init −3e38, l init 0.
- **lazy max**: the running max ratchets only when a 32-key tile's max exceeds m by
  TAU = 8.0 in the log2 domain (:25456, :25650-25653). far_m is therefore NOT the
  strict max (head 1: strict 13.5341, lazy 8.1000 — the deployed value is 8.1000·ln2).
  The softmax stays exact: (l, o) are normalised at their epoch's m, and ts2
  re-normalises at mi = max(far_m, sinks). This was the largest single source of
  rev-1's far_m error and is now matched to 2.9e-06.
- **far's out is unnormalised o** (no divf/rcp anywhere in far); far_l sums the f32 p
  **before** the P→f16 truncation that only the PV mma sees (:25675/:25696). Modeling
  the P truncation moved `out` max_abs from 0.0995 to 1.8e-03 (mean 3.8e-06); the
  residual is f32 accumulation order + exp2f ≤ 2 ulp, the roundings fixtures.py lists.
- **ts2's positions**: rev-1's reference put token i at position i; the fixture's
  positions are 1152..1279 (info col 1). With real positions, the causal mask and the
  bias distances (dist = p_q − p_k, lane decode at :26296-26330) are the ones the
  kernel computes. ts2's expected value is the full-causal reference: its keys
  [far_end, pos_last] ∪ far's [0, far_end) = [0, pos_t], and every far key has
  dist ≥ 1025 (far_end ≤ pos_anchor − 1024), so bias never touches a far key either
  way. ts2's own internal max schedule is irrelevant to `out` (shift invariance).

**Claim**: `tested` (L1 emulator, content-level) — the chained far_zero→far→ts2 run
on the reduced shape matches the reference within the documented device roundings,
far_end/far_m exact-or-near-exact, no element over 1e-2 on any written buffer.
`proved_symbolic`: the oracle's far_end/run_F and ts2-merge semantics are ports of
the listing's predicates (run_F_model validated entry-for-entry at three contexts).
Not claimed: L2 (content-only at depth per AGENTS.md; no L2 instrument ran), real
hardware, or any shape other than the three exercised below.

## 5. Controls that fire (task 5)

`controls.py` rev 2 → `runs/controls.json` (sha256
`360198b783c922b1bf43e668df0410c240802c3c669874416fe1953701859410`):

- **A — far_end consumption by ts2 (replaces skip-far-zero): FIRED.**
  A1 = chained ts2 (far_end 128 + far's real state), out sha `0c28f6b9…`, oracle
  max_abs 6.29e-04. A2 = ts2 with far_end = 0 + poison far state (the state far_zero
  leaves when far publishes nothing), out sha `252e7a4f…`, oracle max_abs 1.07e-04.
  Both match the same reference (same key union); the bytes differ → ts2 read
  far_end and branched. A3 = the rev-1 failure reproduced on purpose (above).
  **Skipping far_zero is unobservable at this shape — stated with the receipt**: far
  never reads far_end (one store, zero loads) and republishes every covered entry
  (E1: 0xAAAAAAAA init → all 128 entries overwritten). A control that cannot fail
  was replaced, not defended.
- **B — wrong physical page (unchanged): FIRED.** Map block i → (i+1) % 80: out /
  far_m / far_l all change; only far_end is identical (positions, not values — it
  legitimately cannot move). Identical value bytes would have meant the kernel never
  read the staged arena.
- **C — cFAR_MIN boundary, made observable: FIRED, and exact.** Rev-1 varied pool
  (1055/1056) with context = pool: positions only reached 1054/1055, both < 1056, so
  far published nothing at either pool — measured: both far_end files were the
  identical poison (uniq [−1], runs/gfx1151/far_C_pool105{5,6}). The boundary is on
  the run's anchor **position**, which `--context` controls without touching the
  program. Rev-2 runs the same hsaco at context 1168 (positions 1040..1167) and
  1184 (positions 1056..1183; both keep 16-aligned positions, so the authored tile
  list is valid at both):
  - ctx 1168: far_end = poison×112 + 128×16 (only tile 7's anchor 1152 ≥ 1056),
  - ctx 1184: far_end = 32×96 + 128×32 (tile 0's anchor 1056 ≥ 1056 → F = 32 over
    tokens 0..95; tile 6's anchor 1152 → F = 128 over 96..127),
  - both differ, and both match `oracle.run_F_model` **128/128 entries exact**
    (`matches_run_F_model_exactly: true`).

## What I could not determine

- The exact f32 accumulation order inside the wmma pipeline: the residual (out
  max_abs 1.8e-03 / 6.3e-04, mean ~1e-05) is bounded by P→f16 + exp2f + ordering;
  P→f16 is modeled, ordering is not. No element exceeds 1e-2 anywhere.
- Shapes beyond the three exercised (base chain, ctx 1168/1184 far, E4's stride-2
  far_end pattern). In particular ts2 with a far boundary that moves *inside* a
  tile pair is untested; the predicates suggest it cannot arise (live1 ⇒ adjacent
  ⇒ same run ⇒ same F, so far_end[anchor] is consistent across the pair), but that
  is `proved_symbolic` on the predicate text, not `tested`.
- Whether the lazy-max TAU = 8 ever changes far_l's f32 range behaviour at scales
  beyond this fixture (p ≤ 2^TAU by construction; no overflow observed here).

## Friction

Unclear directions: none — the task's hypothesis (#1) was testable and was refuted
by measurement; the task allowed "fix the harness input, not the kernel, unless the
write is genuinely unconditional", and the write turned out run-conditional, which
settled it.
Surprising defaults: the far kernel's lazy max (TAU = 8 hysteresis) is invisible
without reading the loop body — a strict-max oracle is off by O(1) in far_m and
O(100) in far_l, which is exactly the size of rev-1's errors; and rev-1's oracle
docstring claimed its semantics were "the documented kernel semantics of the
Flash2 family" from fixtures.py, which are ts2-family semantics — far is a different
kernel with a different operand set.
Missing tooling: none new. (Carried from REPORT.md: no bin/ script files a named
target's per-kernel hsaco + log; fixture builder only knows C2's three shapes —
the context-swept control C needed shapes derived by hand, now encoded in
oracle.run_F_model instead.)
