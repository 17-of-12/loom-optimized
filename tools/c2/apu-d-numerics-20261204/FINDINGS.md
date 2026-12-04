# Arm D static numerics audit — can the ts2 port change numerics at short context, and where?

**Question.** Arm D (`g_ink_attention_flash2_ts2` body ported from the reference package,
`tools/c2/apu-prefill-port-20261203/work/d_rdna3.llm`) composed with arm B produced empty
completions on the 2k arithmetic probe where production answers `391`. Static half: could
this patch change numerics at short context, and where? Diagnosis only — no fix proposed.

**Artifacts (sha256 verified before any diff).**

| file | sha256 | role |
|---|---|---|
| `apu-prefill-port-20261203/work/ours.llm` | `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` | arm A base (matches pin) |
| `apu-prefill-port-20261203/work/d_rdna3.llm` | `36d1798cfb21d3d31628ed273fb58cf5b2de3178f8102e27bee96ec18b897480` | arm D |
| `apu-prefill-port-20261203/work/ref.llm` = `apu-prefill-gemm-20261203/work/ref.llm` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | donor (matches pin) |

**Method.** (1) `diff -u` of the two ts2 regions (`ours.llm:25209-26250` = 1,042 lines,
region sha `76d8e009…` per `work/known.json`; `d_rdna3.llm:25209-25983` = 775 lines),
hunk by hunk. (2) Index algebra over the IR expressions for every change that could move a
number. (3) Brute-force enumeration of the two equivalence claims over the transcribed
expressions (Python, `/tmp/diag_verify2.py` logic inlined in §2/§3): **2,512,896 bias cases,
0 failures; 12,288 mask cases, 0 failures**. (4) Cross-check against the measured
attribution already on this tree's HEAD (`8adaf50`, `apu-bd-deploy-20261204/RESULTS.md`
root-cause addendum) — see §6. Line numbers below are file lines: `ours.llm` = region line
+ 25208, `d_rdna3.llm` = region line + 25208, `ref.llm` ts2 region = + 1590.

## 1. Exact delta, hunk by hunk (10 hunks)

| # | where (A → D) | before → after | semantic change? |
|---|---|---|---|
| H1 | d:25210 | provenance marker comment | no |
| H2 | a:25297 → d:25298-25299 | `%group_slot = rem %pos_tile, %c2` → same with named constant `%cTS_g = 2` | no (same value) |
| H3 | a:25318-25329 → d:25320-25331 | sub-block liveness: `mine = select(is_sub1, live1, true_top)`, `pos_last = select(live1, pos_a+31, pos_a+15)` → `live_cnt = select(live1, 2, 1)`, `mine = sub < live_cnt`, `pos_last = pos_a + live_cnt*16 - 1` | **no** — case-identical for every `(sub, live1)`: sub=0 → `mine=true` both (`true_top` is `scalar.constant true`, a:25290); sub=1∧live1 → both serve `[pos_a+16, pos_a+31]`, `pos_last=pos_a+31`; sub=1∧¬live1 → both `mine=false` (outputs discarded), `pos_last=pos_a+15`. This is the donor's own text (ref.llm:1701-1708), not a port invention. |
| H4 | d:25357-25383 | new: `%rb_lds` 3,072 B + `%b_lds` 19,584 B `buffer.alloca<workgroup>`, workitem→row map (`%wi_rb_ok = workitem < 64`), `%wg_pos0_i32`, `%rb_sub_off = eff_sub*16` | new machinery (the bias hoist, §2) |
| H5 | a:25397-25409 → d:25418-25433 | new `%rh16 = fptrunc %r16 to f16`, `%rf = fragment<rhs> %rh16` (d:25421-25422); `%zero8/%init` moved from a:25405-25406 to d:25425-25426; `%l_init = addf %one_init, %zero_f` (d:25430) | `l_init` **no** (1.0+0.0 exact); `rh16/%rf` part of the bias change (§2) |
| H6 | a:25455 → d:25479 | loop header `(%l = %one_init` → `(%l = %l_init` | no (exact) |
| H7 | a:25505 → d:25529-25684 | workgroup barrier moved from after V-staging to after RB-staging; new per-tile bias staging (64 rows, `wg_has_rb` gate), 3×`vector.mma` f16 WMMA, `b_lds` stores, wave barrier | **yes — the numerics change** (§2) |
| H8 | a:25524-25624 → d:25703-25745 | `%sc0`: 8 guarded f32 `vector.dotf<reassoc\|contract>` from global `view<1024x16xf32>`, gate `has_rb0` → 8 `view.load` from `%b_lds`, gate `wg_has_rb` | **yes — precision + gate** (§2); distances/zeroing provably identical |
| H9 | a:25651-25751 → d:25769-25808 | same for `%sc1` (read-base constant 15 vs 31) | **yes** — same analysis |
| H10 | a:25831-26192 → d:25888-25925 | PV: two `scf.if %need*` blocks, each a 16-step `scf.for` compare/select chain over V (`mhi = iota16 <= thr`, `mlo = iota16 >= loe`) + unmasked 8-MMA else-arms → one straight-line 8+8 `vector.mma` block, no `scf.if`, no `vector.select` | **no** — numerically inert (§3) |

Not a hunk: the epilogue (`scf.if %mine` + 8 stores + return, a:26193-26250 = d:25926-25983)
is diff context — the donor already had the guard, so A3 is a verified no-op.

The KV staging path is **not** in the diff: A1's fp8 reads (`@g_kv_offset8`,
`view<8x128xf8E4M3>`, `vector.extf`) are byte-identical context in both (a:25461-25468 /
d:25485-25492), and invalid keys are zero-staged in both (`scf.yield %kz, %kz`, a:25471 /
d:25495). The score mask, softmax, P-fragment and rescale code are all diff context —
identical text. D changes **no** loop-bound, budget or length logic (`%key_tiles`,
`scf.for` bounds identical).

## 2. The bias hoist — same function, same offsets; **not** the same dtype/rounding

**Indexing: provably the same function of the same inputs.** Definitions (both kernels,
shared prologue): `query_pos = pos0 + lane_col` (a:25425), `row_off = iota(lane_half, 2)`
(a:25431), `pos0 = pos_a + 16·[sub=1∧live1]`, lane_col ∈ [0,15], lane_half ∈ {0,1}.

- **A inline** (a:25532-25543): element *e* of sub-block *s* gets
  `dotf_f32(r16, rb_view[d])`, `d = qp32 - (tf32+16s) - lane_half - 2e`, zeroed unless
  `d <_u 1024` (a:25535-25536), whole sub-block skipped when `has_rb_s` false (a:25528-25531).
- **D staged** (d:25529-25551): per key tile, `dlo = pos_a - tf32 - 31` (d:25531);
  workitems 0..63 store `rb_lds[m] = f16(rb_view[dlo+m])`, zeroed unless `dlo+m <_u 1024`
  (d:25539-25549); workgroup barrier (d:25552); each wave WMMA-multiplies staged rows
  `[16·eff_sub, 16·eff_sub+47]` by `rf = f16(r16)` (d:25554-25563) into wave-private
  `b_lds[wave, 0..47, lane_col]` (d:25564-25683), wave barrier (d:25684); read-back
  `sc_s[e] = b_lds[wave, (31-16s) + lane_col - lane_half - 2e, lane_col]` (d:25707-25711).

  Staged row *r* of a wave with `eff_sub = σ` is global distance `dlo + 16σ + r`, so the
  distance a read at sub-block *s*, element *e* fetches is
  `d_got = dlo + 16σ + 31 - 16s + lane_col - lane_half - 2e = pos_a + 16σ + lane_col - tf32 - 16s - lane_half - 2e`,
  and A's is `d_req = pos0 + lane_col - tf32 - 16s - lane_half - 2e`. For every live wave
  `σ = [sub=1∧live1]`, so **d_got = d_req exactly** — verified by brute force over
  pos_a ∈ {0,15,16,1000,1023,1024,2047,5000} × live1 × kt ∈ [0,70) × key_low × wave ×
  lane_col × lane_half × s × e: **2,512,896 cases, 0 failures** (the only mismatch class
  in the first run was dead sub-1 waves when `live1=false`, whose outputs are discarded by
  `scf.if %mine`, d:25939 — and even there the expression stays in range).
- **Coverage:** read distances span `[dlo, dlo+62]`, staged window is `[dlo, dlo+63]` —
  full coverage with one row of slack; read rows stay in `[0,47]` (the `index.assume
  range(…, 0, 47)` guards at d:25708 etc. hold).
- **"Staged once per workgroup reads a different slice per key tile":** the table is
  **re-staged inside the key loop every tile** (d:25536-25543 sits in the `scf.for` body,
  `dlo` depends on `tf32(kt)`), with a workgroup barrier before the WMMA reads (d:25552)
  and a wave barrier before the `b_lds` reads (d:25684). Read offsets are tile-invariant
  while the content shifts with `dlo(kt)` — so each tile does read a different slice, and
  the algebra above holds for every kt. All barriers are under uniform predicates
  (`wg_has_rb` depends only on workgroup-uniform `pos_a`/`tf32`; the key loop runs on all
  192 workitems — `%mine` guards only the epilogue stores), so no divergent barrier.
- **Gate equivalence:** A's per-sub-block skip `has_rb_s = (pos0 < base_s+1039) ∧
  (base_s ≤ pos15)` is false only when every one of its distances is outside [0,1024)
  (all-negative or all-≥1024), i.e. when the bias would be exactly zero anyway; D's
  `wg_has_rb = (dlo+63 ≥_s 0) ∧ (dlo <_u 1024)` (d:25532-25535) false ⇒ every staged row
  in the window is zero and every read distance is out of range ⇒ zero bias. Algebra:
  `has_rb_s` true ⇒ `tf32 ∈ (pos0-1039, pos15]` ⇒ `dlo ∈ [-62, 1008]` ⇒ `wg_has_rb` true;
  brute force confirms 0 "wg-gate" failures (cases where one kernel adds bias and the
  other does not).
- **dtype/rounding — this is the delta.** Before: f32 table rows × f32 `r16`,
  `vector.dotf<reassoc|contract>` (a:25538). After: **both operands truncated to f16**
  (`fptrunc` at d:25544 and d:25421) and contracted by `vector.mma`
  f16×f16→f32 (d:25561-25563) in the MMA's fixed order. Dominant error ≈ 2⁻¹¹ relative
  per operand on the bias term; accumulation stays f32. This is a real, deterministic
  numerics change — the one REPORT.md "Numerics" flags.
- **Residual premise (not D-specific):** the WMMA accumulator-element ↔ lhs-row layout
  that makes the store∘load composition land on the right distance is the donor's design
  premise; it is shared with the reference package's working kernel and with this
  kernel's QK/PV MMAs. Statically it is an assumption, not a proof about hardware.
- **Tail risk (unsupported):** A's f32 path cannot overflow; D's f16 staging turns any
  `|rel_bias| > 65504` into ±inf → NaN scores. Trained relative-bias weights are O(1);
  no evidence for this regime, listed for completeness.

## 3. The mask collapse — **no case.** The chain was redundant in A.

- The score mask is **byte-identical** in A and D (diff context): `causal0 = kpos ≤ qp`,
  `inwin0 = kpos ≥ qp-1023`, `winok0 = inwin0 ∨ ¬sliding`, `masked0 = select(valid0, sc0,
  -3.0e38)` (a:25628-25632 = d:25746-25750; sub-block 1: a:25759 = d:25816), and P is
  forced to `+0.0` on invalid lanes in both: `%p0 = vector.select %valid0, %pe0, %zero_v8`
  (a:25770 = d:25827).
- A's PV chain predicates are the **same predicate** per (query, key) pair:
  `mhi = col ≤ thr = qc - base_s` ⇔ `base_s+col ≤ qc` ⇔ causal; `mlo = col ≥ thr-1023`
  ⇔ `kpos ≥ qp-1023`, or `loe = -1000000` when ¬sliding (a:25840-25853). Brute force over
  every (query, key, sliding) in tiles: **12,288 cases, 0 failures**.
- Case-by-case for short context:
  - **Final partial tile / `n_keys < tile`:** keys `> pos_last` are staged **zero** in both
    (a:25458-25471 / d:25482-25495, `scf.yield %kz, %kz`) *and* fail the causal score mask
    (`kpos > pos_last ≥ qp`). Doubly protected, identically.
  - **First tile:** full unless `key_count < 32` — same zero-staging + causal handling.
  - **In-range future keys:** causal score mask ⇒ P = +0.0 exact ⇒ PV term is ±0.0 either
    way; A additionally zeroed V there — redundant.
  - **Sliding window lower bound:** `inwin` score mask (identical) covers what the chain's
    `mlo` covered; at 2k non-sliding `winok = true` in both.
  - **A's unmasked fallback** (`need_s` false, a:25835-25839): taken only when
    `base_s > pos15` (all keys future ⇒ causal already zeroed every P) or no diagonal in
    range (⇒ only window-oldest keys, already masked by `inwin`). Never leaves a nonzero
    contribution unmasked.
- Only residual difference: in an all-invalid row, D's unmasked `V×0` can leave a `-0.0`
  where A's zeroed V leaves `+0.0`. ±0.0 additions are exact; this cannot change any
  downstream value. **Verdict: the collapse is value-preserving; the reference's
  "rely on the -inf score mask" is exactly what our kernel already does.**

## 4. The far merge — D excludes it (A2); inert at every context in our program.

- Our program has **no** `g_ink_attention_flash2_far` / `g_ink_far_zero` (0 matches in
  `ours.llm`), and the driver launches ts2 with 15 args — a body keeping the donor's
  18-arg far signature is refused (`STRUCTURE/013`, measured on `r_plain.llm`,
  `work/FRICTION.md` §3). There is no code path by which far state could exist.
- Donor far path (ref.llm:1717-1722, 1728, 1828-1858): `far_end > 0` ⇒ merge far partial
  m/l/o rescaled by `exp(far_m - max)`; `far_end == 0` ⇒ the `else` arm yields
  `sink_raw / one_init / zero-fragments` (ref.llm:1857-1858) and `key_low` falls back to
  `%c0` non-sliding. D's collapse keeps **exactly that else arm** (d:25425-25430, loop
  init `%init` at d:25479) — the patcher proves the else-arm text exists in the donor
  before splicing (`patch_arm_d.py` `REF_ELSE_YIELD` check).
- **At 2k, in each case:** with far (reference design) — `far_end == 0`, nothing to merge,
  ts2 covers `[key_low, pos_last]` itself; without far (D) — identical, because the far
  mechanism cannot activate. Partial tiles at short context are handled by zero-staging +
  score mask (§3), which neither case touches.
- **Which could produce a wrong-but-plausible score:** neither at 2k. The wrong-but-
  plausible risk belongs to a *far-enabled* arm whose `%far_m/%far_l` partials were stale
  or missing (wrong running max/normalizer ⇒ plausible wrong weights). D has no far path
  to get wrong; A never had one.

## 5. Predicted API-level signatures

| candidate | mechanism | 2k signature | 32k signature | deterministic across reps? |
|---|---|---|---|---|
| 1. f16 bias truncation + MMA contraction order | score perturbation ≈ 2⁻¹¹ relative on the bias term | wrong number **or** near-tie argmax flip in the reasoning channel → path divergence; if the flipped path is longer: reasoning never ends → **empty content, finish=length at the token cap** | same per-token perturbation; at cap-overflowing depths the content channel is masked on both arms | **yes** — temp 0, identical rounding every rep |
| 2. PV collapse signed-zero edge | cannot change a value | none | none | n/a |
| 3. nofar collapse | inert (no far buffers exist) | none | none | n/a |
| 4. sub/liveness refactor, `l_init` | exact | none | none | n/a |
| 5. f16 overflow of `rel_bias` (>65504) | NaN scores | garbage/empty, deterministic | same | yes — but **unsupported**: requires pathological weights |

Non-numeric note: D changes no budget/length logic (loop bounds, `%key_tiles`, cap
handling all diff context), so D alone cannot produce a *budget* empty — an empty at a
fixed `max_tokens` is path divergence hitting the cap, not a changed budget.

## 6. Ranking — likelihood that D alone broke the 2k greedy answer

1. **f16 bias truncation + contraction-order shift** — the *only* numeric delta in the
   diff; independently identified here by elimination (candidates 2-5 are value-preserving
   or inert). The measured attribution already on this tree (`8adaf50`,
   `apu-bd-deploy-20261204/RESULTS.md` addendum) confirms it dynamically: span-L1-only
   reproduces production's 231-token `391` path on the exact BD probe; the composite's
   only program-level difference is this ts2 port; reasoning channels diverge after 305
   identical chars (near-tie at ~output token 90), arm B exhausts the 256 cap,
   finish=length, 3/3 reps — deterministic, exactly candidate 1's predicted signature.
2. **PV-collapse signed-zero edge** — ~0; provably cannot change a value.
3. **nofar collapse** — ~0; inert (no far path exists in our program at any context).
4. **sub/liveness refactor + `l_init`** — ~0; exact for every input.
5. **f16 overflow tail** — unsupported; no evidence of weights in that regime.

**Bottom line:** yes — this patch could change numerics at short context, at exactly one
site: the relative-bias term (f16 staging + WMMA contraction, d:25529-25684, read-back
d:25706-25810). Every other change in the 10-hunk delta is provably value-preserving.
The bias *indexing* is correct (same distances, same zeroing, same coverage, per-tile
re-staging with correct barriers); the bias *precision* is not (f32 → f16 operands).
Whether a given 2k greedy answer flips is a knife-edge property of the prompt, not of the
patch structure — which is why the measured attribution needed the exact probe, and why
the empty-completion signature (cap exhaustion after a reasoning-channel flip) is
candidate 1's, not a budget artefact of D's doing.

## Verification receipts

- Region extraction: `sed -n '25209,26250p' ours.llm` (1,042 lines, sha
  `76d8e0093e340636ba5563eb4353bb6e5bce0aa8a170b67e48beea5e4f5fb687` = `known.json`),
  `sed -n '25209,25983p' d_rdna3.llm` (775 lines); `diff -u` → 10 hunks, 934 lines.
- Brute force: bias 2,512,896 cases / 0 failures (live waves; dead-wave rows in range,
  outputs discarded); mask 12,288 cases / 0 failures (both sliding modes).
- Claim vocabulary: index/mask equivalence = **proved on the IR-expression model**
  (bounded enumeration, conditional on the donor's WMMA fragment-layout premise, §2);
  candidate ranking's causal claim = **tested** on the card by `8adaf50`'s attribution
  probe (not re-run here — venus only, read-only); f16 overflow risk = **unsupported**.