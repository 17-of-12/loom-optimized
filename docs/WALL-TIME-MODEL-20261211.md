# WALL-TIME-MODEL-20261211 — why cutting instructions did not cut time (L5 synthesis)

Read-only: no card, no service, no kernel change, one document. Every figure is read back from a committed record (§0); where the dispatch brief and a record disagree the record wins and the gap is named. Two rows are gfx1201/casper measurements and are labelled — part transferability is part of the answer (§7.3). This revision supersedes the 2026-12-11 02:26 draft: it adds the C1 prediction (§6) and corrects that draft's S52 instruction pair ("1,406 → 1,761", unbacked) to the committed reports (1,068 → 1,385, `tools/c2/apu-spanl1-lds-20261203/{base,patched_a}.report.json`); the S53 weight-family direction is corrected here against `tools/c2/apu-rebase-batch-20261206/REPORT.md` — the winning arm's output weight **doubled** (259,275,168 → 492,106,752 B), which at the 228 GB/s bucket floor is a +1.021 ms/token **handicap**, not a benefit.

## 0. Records used (key → path → part)

**GGM** `loom-optimized:tools/c2/apu-ggu-window-20261209/` (`RESULT.md`, `records/instr-mix.json`, `results/decision.json`, `PREDICTION.md`, `PREREGISTRATION.md:215`) — gfx1151. The brief cites "`inkling:kernel-autotune/RESULTS.md` rows 96-97": rows 96-97 exist in `lean-kernel:docs/50-OPEN-ITEMS.md` (96 = tile2's `−1.06 %`, no committed record; 97 = a shape brief whose whole axis was retired) and they point at this window; inkling RESULTS has no rows 96/97 for this axis.

**M16** inkling §46 + `tools/c2/moe16-win-20261127/evidence/results.json` — gfx1201. **E45** inkling §45 + `docs/DECODE-ATTN-BOTTLENECK.md:58` (640 GB/s peak) — gfx1201. **LCP** `tools/c2/apu-night-20261210/records/jobB-card-window.json` + `REPORT.md` + `tools/c2/loop-ctrl-par-20261210/records/{census.json,ERRATUM-20261211.md}` — gfx1151. **NTH** `tools/c2/nt-hint-20261210/records/RESULT.md` (+ `results/verdict.json`) — gfx1201. **SPL** `tools/c2/apu-splitctx-20261210/FINDINGS.md` (+ `records/{emulator-table,tick-span}.json`) — gfx1151 preset.

**S52** inkling §52 + `tools/c2/apu-spanl1-lds-20261203/` (`REPORT.md:17-18`, `data/bar-decision.json`, `base.report.json`, `patched_a.report.json`). **S53** inkling §53 + `tools/c2/apu-rebase-batch-20261206/` (`REPORT.md`, `onbox/results/20261207T012038Z/runs.jsonl`). **C1** `tools/c2/c1-relbias-20261210/` (`NOTES.md`, `records/{emulator-cost,abi-wiring,l1-matrix,pre-registration}-20261211.json`) + `tools/c2/apu-windows-20261211/REPORT.md` — gfx1151.

Instruments: **AT** `docs/APU-TIMING-20261202.md` (launch census, µs/launch microbench, §0 correction, §5) · **AP** `tools/c2/apu-profile-20261202/reports/REPORT-20261201.md` (§3 latency model :45-53, §5 :69) · **RL** `bench/roofline-inkling-strix-halo.json` · **BA** `tools/c2/byte-accounting/` · **PS** `docs/PROFILE-STATIC.md` · **SC** `tools/c2/apu-scaling-20261203/REPORT.md` §8 · **HC** `docs/HANDOFF-CURRENT.md:36` · **MT** `docs/MCP-TOOLING-AUDIT.md` · **C2R** `tools/c2/c2-route-20261210/REPORT.md` · **O50** `lean-kernel:docs/50-OPEN-ITEMS.md`.

## 1. The model, stated before the evidence

For one step, `wall ≈ Σ_kernels max(bytes_k / BW(k), issue_k / ISSUE) + F_k`, where `bytes_k` is what that kernel must move and `BW(k)` is the rate the **serving tier can deliver to that kernel** — capped by in-flight bytes per CU ÷ latency (`AP` §3: 10 subgroups × ~2 cache lines ≈ 2.5 KB → 30-90 GB/s against the 228 GB/s ceiling `RL` uses) and by residency (`max/resident_subgroups_per_simd`, compile report); `issue_k` is what *that* kernel must issue (1 instr/cycle/SIMD); `F_k` is per-dispatch device service (~3 µs, `AT` §2) plus per-tile fixed cost. **An instruction cut reaches the wall only if it changes `bytes_k`, or if the kernel already runs at its deliverable rate so the issue pole binds (`E45`), or if it removes a dispatch.** Everything else is latency-hidden. All five closures, both wins and the one priced ALU case fit that single line.

## 2. Evidence table — the axis moved; here is what the wall did

| direction | measured axis (record) | wall Δ (record statistic) | attribution |
|---|---|---|---|
| ggu prefill instr axis (**GGM**) | dispatched instr **−18.074 %** (14,459,072 → 11,845,696), waves 1,152 → 576, `global_load_b128` 165,888 → 82,944, LDS 36,864 → 55,296 B, VGPR 152 → 232 | pooled prefill 24 pairs **−0.03 %** (bar 2.5 %, 10+/13−, INCONCLUSIVE); pf12 −0.01 %, pf78 −0.06 %, dec32 −0.10 %, dec132 −2.26 % | work removed sat off the binding pole; the record retires instruction models of this kernel outright (`RESULT.md:126-128`) |
| MoE M=16 tile (**M16**, gfx1201) | chain wave work ×0.74; per kernel gu ×0.79, dn ×0.65 | chain −2.010 % mean paired, 6/6 slots negative but **controls gate FAILS** → NEUTRAL vs the −5 % WIN bar; **the touched gu kernel itself +0.26 % (t64) / −0.48 % (t256)** vs ×0.79 predicted | the cleanest null on the board: the changed kernel's own device time, not a wall that could hide it |
| `loop_ctrl` parallel fusion (**LCP**) | wave-instr par/base **0.7605 at t≥4** (−24 % at the shipped shape; the 0.5919 headline was the t=1 branch — `ERRATUM §1`); bytes/token/plane 1,263,104 → 1,226,240 (−2.9 %); launches 3 → 2; per-WG span 18,433 → 4,097; **occupancy 37 % → 75 %** | **−0.43 %** paired median, 6/16 favour the variant, exact p = 0.4545, INCONCLUSIVE; the record states a 1:1 reading of 0.761 would predict ≈ +31 % | neither the instruction cut, nor the doubled occupancy, nor the removed dispatch reached the wall |
| NT cache hints (**NTH**, gfx1201) | `th:TH_LOAD_NT` on the dn kernel, **identical opcode histogram → zero instruction change**; the L2-eviction thesis | **−5.783 %** paired median, 2/16 favour NT, one-sided p = 0.99974, ROLLBACK (2.3× the 2.5 % floor, wrong direction) | a pure cache-path change moved the wall ~190× further than the −18 % instruction cut did |
| `prefix_splits` (**SPL**) | at the deployed ctx 196,608: identical 8,192 workgroups, identical 3,254,564,352 wave-instructions, identical 1,176,641,536 ticks — **the axis moved 0** | 0 (no card window; the record states the lever buys nothing at the production shape) | the one direction where the offline prediction and the outcome agree trivially |
| **`span_l1` LDS staging (S52) — WIN** | instructions **+29.7 %** (descriptors 1,068 → 1,385), VGPR 75 → 96, **LDS 0 → 4,096 B**, resident subgroups/SIMD unchanged at 16 both arms; 3 duplicate KV fetches → 1 | decode 4×192K **189.294 → 143.398 ms/token per row (−24.2 %)**, 16/16 paired, p = 1.5e-5, shipped (gate KEEP) | more instructions, less time: falsifies "fewer instructions ⇒ faster" on its own — the bytes tier moved |
| **rebase-fp8 composite (S53) — WIN** | weight family: `output.weight` 259,275,168 → 492,106,752 B — the **winning arm's output weight doubled** (program 5,909,119 → 8,017,381 B) | composite **×1.2797** (P12 ×1.4492, P78 ×1.3391, D32 ×1.2096, D132 ×1.1424; MDE 0.035), SHIP by the pre-registered rule | the bytes term moved **against** the winner: +1.021 ms/token at the 228 GB/s bucket floor (§3); the win is program-side, net of that handicap — the record forbids spending it as a patch claim, and the decomposition is still owed (§7.4) |
| E1 dot4 per-key ALU (**E45**, gfx1201) | inner-loop ALU −20 % class; static mix 350 → 330 vector ALU + 6 `v_dot4`; **achieved DRAM 541 → 621 GB/s** (84 % → 97 % of the 640 GB/s peak) | **−12.9 %** on the identity cell (2.79 → 2.43 ms); −5.1 % on the paged cell | the only measured case where instructions *were* priced — and only because the kernel sat at its deliverable rate, so the removed ALU had been competing with loads for the issue slot |

**GGM vs S52 is the experiment that answers the title question:** −18 % instructions bought −0.03 %, **+29.7 %** instructions bought −24.2 %. Wall time on this part is not priced in instructions.

## 3. The four competing explanations, tested per direction

(a) memory-bound, instructions free · (b) dispatch/launch path dominates · (c) occupancy already sufficient, removed work latency-hidden · (d) the emulator's axis is not the card's.

- **GGM** — (a) **supported**, in the record's words: this kernel is "hypersensitive to LDS residency/contention and nearly insensitive to dispatched instruction count". (c) **supported**: the arm left LDS worse (36,864 → 55,296 B) and the wall held, so the removed work was latency-hidden. (b) **refuted** for prefill: a pf78 block wall is 42.66-42.83 s while `AT` §5 prices *all* removable launch cost at ≈6.8 ms/step at 1K and ≈1.7 ms at 10K, and the record isolates an arm-independent block-position effect (0.1-0.2 %, later block slower) larger than the arm effect. (d) **strongly supported**: the only instruction→wall constant ever fitted here (0.185×, tile2) predicted −3.3 % here and −2.4 % at the next point against −0.03 % measured, and is retired (`RESULT.md:126`).
- **M16** — (a) **supported** verbatim ("the card's gu/dn are not wave-issue-bound … the per-tile fixed cost … dominates"), and the decisive evidence is per-kernel: gu is 63.1-63.2 % of chain time and moved **+0.26 % / −0.48 %** against ×0.79; dn −4.32 % / −4.57 % against ×0.65. (c) **supported** for gu. (b) **refuted**: all four chain members were measured (−1,840 / −820 / −2,600 / −17,667 ns), none is a launch path. (d) **supported in the form that matters**: the t=512 diagnostic confirmed the emulator's *tile count* on the card to within 1 % (1.316 vs 1.331 predicted) while its time call missed by ~21 points — it counts correctly and prices wrongly.
- **LCP** — the direct test of (c), and it **refutes occupancy as a lever here**: the parallel design removed exactly the term that killed the bit-identical fusion (per-WG span 18,433 → 4,097, occupancy 37 % → 75 %) and the kernel still did not move. (a) and (d) **supported**: a 1:1 reading of 0.7605 prices ≈ +31 % against −0.43 % measured, and `ERRATUM §3` kills the tick instrument arithmetically (base reports 1 tick for 2,672 → 5.4M instructions; par holds 4,097 while instructions grow 64× across t — both under the model's own ≥16-ticks/op floor). (b) **partly supported and still negative** — it also removed one dispatch of three, worth up to the ~5 % at 10K that `AT` §5 prices, and none of it appeared.
- **NTH** — (a) **refuted in its strong form**: a change with an *identical opcode histogram* moved the wall −5.78 % while −18 % of instructions moved −0.03 %, so "instructions are free" and "memory is the pole" cannot be one answer — the priced quantity is the **cache path**, not the count. (d) n/a (the record makes no emulator claim); the L2-eviction thesis fell to the wall alone because nothing measures L2 for Loom here (`HC:36`: `profile.c:633 UNIMPLEMENTED; unsupported GPU profiling data families 0x400`; `MT` lists `memory.l2_hit_rate` only as a metric of a tool unusable on this box). Disclosed caveat: the two base blocks agree to 0.2 %, the two NT blocks differ 4.4 %, and the window ran as two harness invocations after a deploy-lock defect.
- **SPL** — all four are vacuous (the axis moved 0), but the record supplies the mechanism under (d): a dead workgroup costs **3.28 ticks at ctx 256 and 25.0 at ctx 1,024 vs 2,049 for a live one**, so "over-splitting is nearly free in the tick model" — the emulator prices launch slots as free, the same thing `AT` §2 measures at ~3 µs and that GGM/M16/LCP failed to price.
- **S52 / S53** — (a) is the only explanation that survives on the winners: S52 moved the bytes the step fetches (3 duplicate KV fetches → 1) at an unchanged residency tier and `AT` §5 shows the kernel delta passing through in full (−48.6 % kernel at 127K, e2e = 8 × 1.697 ms, +35.7 %); S53 moved the weight family's bytes in the direction **against the winner** (259,275,168 → 492,106,752 B — the winning arm's output weight doubled; `RL` prices that bucket's floor at 228 GB/s = 1.137 → 2.158 ms/token, a **+1.021 ms/token handicap, not a benefit**) and its own report forbids using it to price either factor alone — so the program side of the move must carry the entire ×1.2797 and the handicap with it.
- **E45** — the control case: instructions **were** priced (−12.9 %) exactly when the kernel sat at 84 % of its DRAM peak, because per-key VALU and per-key loads share one issue slot; the paged cell, whose memory pole carries a latency/transaction component ALU removal cannot reach, gained only −5.1 %. "Instructions free" is true only **off** the binding pole — which is every gfx1151 row above.

## 4. Ranked predictors, and the instrument that measures each without a card window

1. **Bytes the step must fetch, and the tier that serves them** (LDS vs L1/L2 vs LPDDR5X), capped by in-flight bytes per CU ÷ latency. First because it moved in the S52 win, in the one regression (NTH), and in the only closed-form agreement in the programme (S53's win went against its own weight-bytes term — +1.021 ms/token at this same floor, §3 — which is what makes the program side of that move worth the composite plus the handicap) (`E45`: 1.508 GB × (1/541 − 1/621) GB⁻¹ = 0.36 ms = the measured 0.36 ms delta). *Instruments:* `BA` (`account.py` + `verify_program.py`; card row −0.6 % off the measured anchor, 571.5 modelled vs 575 GB/s), `RL` (per-bucket `floor_ms`), `AT` §1 (per-kernel µs/step, so bytes are attributed to the kernel that moves them).
2. **The device time of the kernel you actually touch** — the ceiling on any win. *Instrument:* the HAL dispatch-events / IRPF per-dispatch table (`AT` §1: 1,338.8 launches/step with µs/launch per kernel; `HC`: host wall agrees within 3-5 %). Every null in §2 is invisible at whole-step granularity and unmistakable per kernel (M16's gu row).
3. **Occupancy and its limiting resource** (`max/resident_subgroups_per_simd`, VGPR, LDS — all from the compile report; `PS`: LDS-bound on 30 of 34 roots). Predicts the winners' mechanism; capped in *effect* by LCP (37 % → 75 % bought −0.43 %) and by `AP` §5 ("All decode hot kernels are at or near max occupancy — the problem is in-flight bytes + per-token critical path, not occupancy").
4. **Dispatches per step.** *Instrument:* the launch census (`AT` §1; `C2R` `work/def-launch-census.json`). Priced and bounded: ≈6.8 ms/step at 1K (11 %), ≈1.7 ms at 10K (5 %); per-launch *host* cost is structurally zero (one command buffer, one `iree_hal_queue_execute` per step — `AT` §0).
5. **Dispatched / wave instructions (emulator).** Measured in five closures: priced once, on gfx1201 at its DRAM ceiling (`E45`), never on gfx1151; the one fitted conversion factor (0.185×) failed to reproduce and was retired (GGM). Keep as a **guard**, never a target — `C2R`'s merged route kernel raises wave_instructions ~2.1× while removing a dispatch, so an instruction-only screen rejects a candidate on the wrong axis.
6. **Emulator tick span.** Refuted as a cost measure: 1 tick for up to 5.4M instructions, under the model's own ≥16-ticks/op floor (`LCP ERRATUM §3`), and 3.28 ticks for a dead workgroup versus 2,049 for a live one (`SPL`).
7. **L2 hit rate.** No usable instrument on this part (`HC:36`, `MT`); one datum (NTH) and it is negative.

## 5. Levers that act on the winning quantity

1. **Finish the read-path program — stage the remaining attention kernels into LDS.** `g_ink_attn_split_swa` and `g_ink_sconv1_swa_kv_prep_store` (the `AT` §1 census row abbreviates the second as `sconv1_swa_kv_prep`; 40.2 launches/step each, `AT` §1; 4,314 µs/step and 107.4 µs/launch, `AP`:34) are the un-staged siblings of the shipped `span_l1` kernel: S52 is the transfer evidence (−24.2 %, 16/16, shipped) and `AT` §5 the arithmetic (−48.6 % kernel → e2e 8 × 1.697 ms, +35.7 %).
2. **Weight bytes per token.** S53 is the second winner, but its bytes term moved against the winner (the winning arm's output weight doubled, +1.021 ms/token at the 228 GB/s floor, §3) — the win is program-side, and the decomposition is still owed. The experiment first named for it (`llm.rebase-fp8.loom` vs `llm.rebase-fp8.honest.loom`, one package, one weight policy) was smoke-tested 2026-12-11 and does not isolate the confound: the pair differs in 25 index.assume clauses (16 bodies), and both declare the same q8 weight family (17 × 492,106,752 B) — the deployed p40 flavor is 15 × 259,275,168 + 6 × 492,106,752 (`s53-isolate-20261211/records/s53-isolate-smoke-20261211.json`). The build that would settle it: a **p40-flavored rebase program** — the deployed p40 head policy (`view<259275168xi8>`) grafted onto `c8ab834b…` — A/B against the deployed p40 arm in one package, one weight policy; its delta prices the program side, and the residual against ×1.2797 prices the weight family (expected ≈ the +1.021 ms/token floor handicap). Until it runs, ×1.2797 cannot be spent as a patch claim.
3. **Residency without an instruction story** — cut VGPR to raise resident subgroups/SIMD, which is what raises the deliverable rate in §1's formula (`AP` §3 converts it: 10 subgroups × ~2 lines ≈ 2.5 KB → 30-90 GB/s vs 44 GB/s measured). C1 buys this by accident; see §6.
4. **Launch fusion, capped and priced at 5-11 %** (`AT` §5): `C2R` exists with L1 5/5 and a pre-registered window; its price comes from the census, not from the emulator.
5. **Do not fund:** further instruction-axis work on m128i ("the axis is now closed at its ceiling" — GGM) or cache hints (NTH, refuted at 2.3× the floor in the wrong direction). The prior on an instruction-only candidate is one priced case in five, and that one is on the other part.

## 6. The C1 prediction (stated so the window can falsify the model, not the lever)

What C1's records cost (`tools/c2/c1-relbias-20261210/records/`): `g_ink_attn_split_span` at span-4tok 504,096 → 438,312 wave-ins (**−13.05 %**, emulator wall −20.72 %) and at span-far 22,255,500 → 21,078,012 (**−5.29 %**, emulator wall −18.4 %), producer +9,120 / +154,944 → net **−11.2 % / −4.6 %**; L1 EXACT at 12/12 shapes; VGPR `split_span` 144 → 72, `swa_span` 144 → 68, `split_swa` 56 → 24 (qN ±1-4), subgroups/SIMD **10 → 16** on the span pair. The window is 4 × 192K decode, 16 adjacent pairs; PASS iff median(d)/median(A) ≥ 2.5 % and ≥ 13/16 pairs positive.

**Predicted verdict: FAIL.** `median(d)/median(A) = +0.4 %`, interval −0.7 % … +1.6 %, ~9/16 pairs positive (k = 13 needed); P(PASS) ≈ 0.15, P(INSUFFICIENT via the suspect-round exclusion) ≈ 0.10. Why: (i) every instruction-only arm measured at this shape returned |Δ| ≤ 2.3 % (GGM dec32 −0.10 %, dec132 −2.26 %; LCP −0.43 %; M16 −2.0 % with a control-gated null), and the retired 0.185× factor would price the −4.6 % net at ≈ +0.8 % anyway; (ii) the costed −13.05 % belongs to `g_ink_attn_split_span`, which `abi-wiring-20261211.json` lists with **0 launch sites** in the deployed program — the launched family's (`_split_swa` 80 sites, `_swa_span` 80, qN 64) instruction delta was never costed, so the arm's real axis at the measured shape is unmeasured; (iii) the `E45` condition for pricing instructions (kernel at its deliverable rate) is not met at 192K on gfx1151 — `AP` §3 measures 44 GB/s against a 30-90 GB/s modelled band under a 228 GB/s ceiling, so the latency pole binds and freed issue slots buy nothing; (iv) the 96 extra producer dispatches cost ≈240 µs on a ≈190 ms step (`AT` §1/§5, ~2.5 µs per small launch) — negligible in both directions. The small positive, rather than GGM's flat zero, is the residency route: 10 → 16 subgroups/SIMD is a real lever on §1's formula, and LCP measured a comparable occupancy doubling worth −0.43 %.

Falsification, pre-committed: a **PASS with ≥ 13/16** falsifies §4's ordering in a named way — instructions *on the softmax recurrence* are priced on gfx1151 too (the E45 issue-slot rule transfers to dependent-load removal), which promotes predictor 5 above predictor 3; because C1 moves instructions and residency together, a PASS obliges one attribution run (a qN-only arm: 1-4 VGPR ⇒ pure instruction cut at fixed occupancy). **|Δ| ≤ 0.5 %** is the cleanest confirmation available — the instruction axis and the occupancy hypothesis die in the same window, as LCP began and `AP` §5 already asserts.

## 7. What the model does not explain

1. **GGM moved bytes too and still did nothing** (`global_load_b128` 165,888 → 82,944, wall −0.03 %): a byte model ranks candidates only for kernels already at their achievable rate; read per kernel it says "unchanged rate", which is what the wall agreed with — but it did not *predict* the indifference.
2. **Most of gfx1151 decode is unexplained by any bandwidth model.** `SC` §8: one 191,996-token row moves 68.52 GB/s of KV and 126.66 GB/s of step — 0.49× the 256 GB/s ceiling, inside the 205-230 GB/s achievable band — and rows add no rate (21.783 / 18.967 / 18.927 / 20.756 tok/s at M = 1/2/3/4); `AP` §3 attributes 78 % of the step to non-bandwidth causes. The model gives the ceiling, not a kernel's distance from it, and that gap is the bulk of the step.
3. **Part transferability.** E45's arithmetic, M16 and NTH are gfx1201/casper; coefficients do not move to gfx1151. GGM's retired 0.185× proves a fitted instruction-to-wall constant is part-specific, and by extension so is any bytes-to-wall constant.
4. **S53's confound** — program and weight family changed together, so ×1.2797 prices neither separately; the sign of the bytes term is now known (the winner carried a +1.021 ms/token weight-bytes handicap, §2/§3), so the program side of the move must be worth strictly more than the composite implies — the isolating build (a p40-flavored rebase program, §5) is named and un-run.
5. **Absolute wall is known only to ~±2×** — `AP` records a 2.1× per-arm swing for the same fp8 package at 127K (18.23 vs 12.48 tok/s) with uncollected sclk/mclk, and `AT` never got a quiet window; only within-session ABBA pairs are usable, which is why every §2 number is a paired statistic.
6. **Sampling chaos at T = 1.0** — 24/24 decode text-hash mismatches in GGM's pairs (12/12 and 11/11 in the byte-identical lds pairs) and M16's real, unexplained, excluded 12.68-12.77 % arm-B-faster control drift at t64: decode arms cannot be checked for equivalence from output text.
7. **Unbacked numbers still in circulation** — the tile2 −1.06 % prefill figure (`O50` row 96, open) and the superseded draft's S52 instruction pair (corrected in the header from the committed reports).

## 8. The answer, in one line

Wall time on this part is priced in **bytes and the tier that delivers them** — then in the device time of the specific kernel, then in residency and dispatch count — and not in dispatched instructions, which the programme has now falsified four times and once inverted; buy read-path bytes, stop buying card windows for instruction-count candidates, and let tonight's C1 window settle whether the 10 → 16 subgroups/SIMD route is worth anything on its own.

## Status (2026-12-11, L4 enforcement lane — `tools/c2/model-20261211/`)

This section is the only part of the document the enforcement lane may write. Everything above it
is as committed at `9c5ae5a`/`4978c84`; the score table, the two executable invariants and the new
prediction live here and in `tools/c2/model-20261211/` (`SCORE.md`, `lever_axis.py`,
`unknowns_check.py`, `records/*.json`).

### C1 closed DEPLOY-FAILED; the §6 numeric prediction is UNTESTED

The window ran 2026-12-11 22:30:20Z → 23:04:39Z on strix-play (`tools/c2/apu-c1-20261211/REPORT.md`).
Arm A completed 16/16 valid rounds, median decode 143.801 ms/tok, mad_ratio 0.00328
(`work/results-window/bar-decision.json`). Arm B never served: the variant program `bbdd8e01a197…`
— L1 EXACT at 12/12 shapes, 0 compile errors — wedged the iGPU on serve (journal `DATA_LOSS(15)`
at `gpu.event_wait`, amdgpu coredump, `GPU reset(11) succeeded`, device wedged but recovered).
The gate returned FAIL (G1/G2/G4 FAIL, G3 PASS), which is the plan's **DEPLOY-FAILED** case, not a
measurement. **The §6 prediction — median(d)/median(A) = +0.4 %, interval −0.7 % … +1.6 %, ~9/16
pairs positive, P(PASS) ≈ 0.15 — was never tested. It stays UNTESTED.** The gate's FAIL must not be
quoted as a confirmation of +0.4 %. The §6 falsifier (a PASS with ≥13/16) did not fire; it stays
armed. §8's closing clause ("let tonight's C1 window settle whether the 10 → 16 subgroups/SIMD
route is worth anything on its own") is stale: the window settled nothing, and the residency route
is open.

### SWA staging window (2026-12-12): the rank-1 prediction is REFUTED

The bench lane ran the prediction's own pre-registered shape. Window `apu-swa1p-20261212`,
2026-12-12 04:24:09Z → 05:00:31Z: 4 × 127,000 tokens (127K-class), `max_tokens` 256, context
capacity 196,608, 16 adjacent pairs, bar 0.975. Arm B = the 1-page rebuild (`f38d9917…`,
workgroup buffer 4,608 B): the 8-page build the prediction inherited from (36,864 B) cut the
same loads but took residency 16 → 3 subgroups/SIMD, so the bench lane re-budgeted to 1 page,
which keeps residency at 16 — and the emulator confirms the load cut does not depend on the
budget: deep-shape loop global loads 155,136 → 56,832 (**−63.37 %**, bit-identical to the
8-page variant's 40,448 b128 + 16,384 b64), wave-instructions +1.9 % (3,059,712 → 3,117,568),
L1 byte-identical at near and deep, launch ABI unchanged (command_parameters 3,093 /
launch_sites 9,057 both arms).

**Measured −0.27 %** (arm A 100.930 vs arm B 101.203 ms/tok medians, ratio 1.0027, n = 16,
0 suspects; `window-measured.json`, GATE.txt sha `28c9031c…`). Against the pre-committed
point (−3.1 % at 127K-class) and interval [−5.7 %, −1.1 %]: **F1 fired** (|Δ| = 0.27 % ≤ 1 %)
**and F3 fired** (−0.27 % outside the interval). The rank-1 prediction is **REFUTED at the
shape it pre-registered itself, with the number**. The axis moved on its own priced quantity —
63.4 % of the deep shape's loop loads, at unchanged residency — and the wall did not. The
interval that misses stays a miss; this row is not softenable. F2 (the per-kernel device-time
falsifier) was not collected by the driver — recorded, not filled in: whether `split_swa`'s
device time moved is still open, and so is the attribution of the null.

**Re-rank 2–5 — by the pre-committed F1 consequence, not by re-derivation.** F1 said: "lever
#1 has no measured support left, and it ranks below the fusion lever (#4, census-priced 5–11 %,
C2R pre-registered with L1 5/5)."

| former | lever | state after 2026-12-12 |
|---|---|---|
| #1 | LDS staging (split_swa + sconv1_swa_kv_prep) | **REFUTED** (−0.27 %, F1+F3); no measured support left; retired from the top |
| #2 | weight bytes per token (S53 decomposition) | open; the isolating p40 build is named and un-run; the bytes term moved against the winner (+1.021 ms/tok handicap) |
| #3 | residency (VGPR cut; C1 route) | still untested: v1 died at load (ABI drift, item 8); the repaired arm `e47eac5e` is staged and pre-registered (c1-fixtures-20261212, plan v3), not yet windowed; LCP's null remains its only measured point |
| #4 | launch fusion (C2/C2R; census-priced 5–11 %) | **the new #1** — the only kernel lever left with a census price, an L1 pass, a pre-registered window and no refuting measurement; v1 died at load, v2 `3e9165f7` passed the probe-only rehearsal (12 s, probe 391, full-size burst 0 errors); the 16-pair window is pre-registered and pending |
| #5 | do not fund (instruction axis; cache hints) | unchanged |

The new #1 is **launch fusion (former #4)**, and it holds that rank only because F1
pre-committed the inversion — it is a price, not a measurement. No kernel lever besides the
already-shipped S52 has a positive wall datum on this part. If the fusion window and the
repaired C1 window both come back below their bars, the honest conclusion is the null: this
programme's remaining headroom is in the serving / program tier — S53 is the evidence, its
×1.2797 going against its own weight-bytes term — not in the kernels.

### Score table (full version with citations: `tools/c2/model-20261211/SCORE.md`)

| # | claim | prediction | what happened | verdict |
|---|---|---|---|---|
| 1 | §6 C1 numeric | +0.4 % [−0.7, +1.6], ~9/16, P(PASS) ≈ 0.15, FAIL | arm B never served (DEPLOY-FAILED); zero B rounds | **UNTESTED** |
| 2 | §4 rank 5: instructions guard-only on gfx1151 | instruction levers null | GGM −18.07 % → −0.03 %; lds lane ±0.63 % INCONCLUSIVE; M16 ×0.74 → gu +0.26 %/−0.48 %; LCP −23.95 % → −0.43 %; SPL 0 → 0 | **HELD** (4/4) |
| 3 | §4 rank 1: bytes + tier predict; wins moved bytes | byte levers win | S52 −24.2 % shipped; S53 ×1.2797 SHIP | **HELD** |
| 4 | §4 rank 2: touched kernel's device time is the ceiling | touched kernel bounds wall | M16 gu +0.26 %/−0.48 % vs ×0.79 | **HELD** |
| 5 | §4 rank 3: occupancy capped in effect; C1 tests residency | doubling ≈ null; C1 is the live test | LCP cap holds; C1 route never measured | **HELD (cap) / UNTESTED (C1)** |
| 6 | §4 rank 4: dispatches priced 5–11 % | removal worth up to bound | LCP removed 1 of 3 dispatches, none appeared; bound never exceeded | **HELD as bound; price UNTESTED** |
| 7 | §4 rank 6: tick span refuted | ticks do not price wall | 1 tick for 2,672–5.4M instr; dead WG 3.28/25.0 vs live 2,049 ticks | **HELD** |
| 8 | §4 rank 7: L2 uninstrumented, one negative datum | cache path unpriced | `UNIMPLEMENTED 0x400`; NTH −5.78 % wrong direction | **HELD** |
| 9 | §1/§3 E45 condition | closed form closes | 541→621 GB/s; 0.359 ms computed = 0.36 ms measured | **HELD** |
| 10 | §2 title claim | axis moved opposite to wall | −18.07 % → −0.03 %; +29.68 % → −24.17 % | **HELD** |
| 11 | §3 NTH "~190× further" | 5.783/0.03 ≈ 190 | 192.8× | **HELD** |
| 12 | §6 falsifier armed | PASS ≥13/16 falsifies ordering | no PASS exists | **UNTESTED** |
| 13 | §8 "tonight's window settles residency" | window settles the route | window closed DEPLOY-FAILED; route unsettled | **REFUTED** (stale sentence, corrected above) |
| 14 | §5 lever #1 / Status "The new prediction": LDS staging of split_swa + sconv1_swa_kv_prep | point −3.1 % @127K-class, interval [−5.7 %, −1.1 %]; F1/F3 pre-committed | 2026-12-12 window at the pre-registered 127K-class shape: 16/16 pairs, **−0.27 %** (ratio 1.0027, bar 0.975), F1 FIRED, F3 FIRED; axis moved (deep loop loads −63.37 %, L1 byte-identical, residency 16) | **REFUTED** (with the number; not softenable) |
| 15 | implicit window premise (item 8 concedes): L1-EXACT + 0 compile errors ⇒ the arm loads | a clean program is deployable | two of the last three treatment arms died at load time: C1 v1 (200 ABI_DRIFT findings → OOB first completion, `DATA_LOSS(15)`, wedge) and C2 v1 (0 errors / 948 kernels, then registration code 12, rc 4 after 921.7 s). Instrument: the probe-only rehearsal, now standard (C2 v2: 12 s, probe 391; SWA1P arm B: ready) | **REFUTED** — loadability is unpriced; unknown item 9 |
| 16 | the C2 fusion window (PREREG-v2; arm B `3e9165f7`) | census price of a dispatch removal (~5–11 %); gate: no-regression (median ratio ≤ 1.0) | v1 died at load; v2 loaded and rehearsed; window pre-registered, not yet measured | **UNTESTED** — a census bound, not a measurement; now the rank-1 kernel lever (row 14) |

### The two executable invariants

* `lever_axis.py` — takes a lane's record, verifies every cited number against the committed
  record it names (fail-closed), reports whether the lever acts on bytes, dispatches, occupancy or
  instructions, and **refuses any claim that quotes an instruction delta as a wall prediction
  without an E45 statement**. Over the five closed lanes it flags all four that came back null
  (GGM, M16, LCP: instruction-axis lever, no E45 statement, prediction refused, observed null;
  SPL: axis moved 0 at the deployed shape) and NTH as the axis the model does not price (rank 7).
  As of 2026-12-12 it covers seven lanes: the five closed ones plus SWA1P (the measured rank-1
  prediction) and C2V2 (the load-gated fusion window). Two new flag classes: a lane whose
  observed delta lands outside its pre-committed interval is flagged **PREDICTION REFUTED**
  (SWA1P: −0.2705 % outside [−5.7 %, −1.1 %], F1 + F3 fired as pre-registered), and a lane
  carrying a load-failure record is flagged on **loadability**, the axis the model does not
  price (C2V2: v1 code-12 at registration, v2 probe-only rehearsal). All seven lanes verify
  against their records and seven flag.
  `--check-one LANE` exits 1 on a refused claim, so a future lane can be gated before it buys a
  card window.
* `unknowns_check.py` — asserts §7's unknowns list against tree anchors (recompute legs for the
  GGM byte pair, the M16 control drift, the SPL dead-workgroup ticks; text legs for SC §8, AP §3,
  the 640 GB/s peak, the S53 isolating experiment's un-run status, O50 row 96, the S52 pair
  correction). All items are accurate against the tree. As of 2026-12-12 the list carries nine
  items: item 8 (the C1 arm-B wedge; root cause since named — the launch-ABI drift of
  `apu-swastage-20261211` job 1, the repaired arm `e47eac5e` staged and pre-registered but not
  yet windowed) and item 9 (loadability, with its instrument and change classes). The
  completeness leg now has two legs: the C1 window outcome and the SWA1P window outcome
  (REFUTED at its pre-registered shape) — both absorbed below.

### Revised unknowns list

Items 1–7 of §7 stand, anchor-verified (run `unknowns_check.py`). One item is added:

8. **The C1 arm-B wedge.** An L1-EXACT (12/12 shapes), 0-compile-error program change wedged the
   iGPU on serve (`DATA_LOSS(15)` at `gpu.event_wait`, coredump, GPU reset). The wall model does
   not explain when a program change is deploy-safe, and the event destroyed predictor 3's second
   datum: C1 was to be the residency route's test (10 → 16 subgroups/SIMD), and LCP's 37 % → 75 %
   null remains its only measured point. Until an arm-B package serves at 192K, the residency
   route is untested on this part.

9. **Loadability.** The model prices a kernel's cost, not whether the program can be loaded at
   all. Two of the last three treatment arms died at load time, after L1 and compile passed:
   C1 v1 (`bbdd8e01`) inserted a `%slab` buffer into the launch ABI with all 80 call sites in
   the old order — every binding shifted one from index 9 (allocation-check: 200 ABI_DRIFT
   findings), the kernel read `%pm` as the KV arena, out-of-bounds on the first completion
   (`DATA_LOSS(15)`, the wedge of item 8) — and C2 v1 (`b3690433`) expressed the merged
   kernel's counter zero-init as `buffer.alloca.init<global>`, which compiles with 0 errors
   (948 kernels) and then fails at registration: code 12, "not representable in a portable
   command schedule", surfaced 921.7 s into serve polling. No model quantity predicted either
   death, and the L1 / compile / emulator chain — the model's whole evidence chain — is silent
   on it. *Instrument:* the **probe-only rehearsal**, now standard (swa1p §5, gate check
   `arm_b_rehearsal`; c2-counter Step 0; c1-fixtures handoff): serve the treatment deck with
   the window's own protocol, poll `/v1/status` until registration ready|failed (fail
   immediately on `failed`, capture the message verbatim), run the completion probe
   (17 × 23 → 391), restore and verify — before any measured round. C2 v1's death would have
   cost ~5 minutes instead of a 49-minute window. Offline, before the box:
   `allocation-check.py --compare` (launch-ABI drift, no GPU) and the G4 census. *The class of
   change that makes it likely:* (a) a **new allocation** entering the command schedule (a
   `buffer.alloca` with init semantics, a new `command.parameter`) — a plain workgroup buffer
   that leaves the command ABI byte-identical loads fine (SWA1P: +1 alloca, +3 views,
   `command_parameters` 3,093 and `launch_sites` 9,057 unchanged); (b) a **new IR op** with no
   op-table case in the portable command schedule (code 12's class); (c) a **new or reordered
   launch argument** (C1 v1: an ABI insertion not moved in lockstep at every call site).

### The new prediction — LDS staging of the remaining attention kernels (§5 lever #1)

The bench lane is building exactly this: stage `g_ink_attn_split_swa` and `g_ink_sconv1_swa_kv_prep_store`
into LDS, the un-staged siblings of the shipped `span_l1` kernel. From the model's own arithmetic
(record `lds-staging-prediction-20261211.json`, every input cited to a committed record):

* **Point: −3.1 % wall at 127K-class decode; −1.3 % at 192K-class decode** (the S52 window shape).
  Basis: split_swa's 4,314 µs/step (AP §2) × the V2-class LDS-staging kernel cut −48.6 % (AT §5,
  measured on the sibling global kernel) = 2,096.6 µs/step kernel delta, pass-through 1.0 (AT §5:
  13.576 ms kernel delta → 14.6 ms e2e delta), against wall bases 54.9–80.1 ms/step at 127K (AP
  §1's two arms) and 143.4–189.3 ms/tok at 192K (S52). split_swa is window-bounded: its absolute
  cost is unchanged at 192K, but the 192K step is larger, so the fraction shrinks.
* **Interval: −1.1 % to −5.7 %** across the two anchor shapes (lower = 192K slow arm, split_swa
  only; upper = 127K fast arm with `g_ink_sconv1_swa_kv_prep_store`'s whole 160.8–1,005 µs/step cut as well).
* **Bar consequence:** at the 2.5 % bar every shipped window uses, a 192K-shape window does not
  pass on this arithmetic (max −2.16 %); a 127K-shape window passes only with the fast wall arm
  and the full V2-class cut. Measure at 127K-class shapes or pre-register a lower bar, or the
  lever reads as a null at 192K by arithmetic alone.
* **Falsifiers:** F1 — |Δ| ≤ 1 % at either shape: the S52/V2 transfer does not extend to the
  window-bounded sibling, and lever #1 ranks below fusion (#4, census-priced 5–11 %, C2R
  pre-registered). F2 — split_swa's per-kernel device time moves < −20 % while the wall moves
  ≥2.5 %: the bytes-tier mechanism did not fire, and LDS staging needs the E45 deliverable-rate
  precondition too. F3 — paired median outside [−5.7 %, −1.1 %]: the arithmetic is wrong. F4 —
  staging below the bar while fusion lands at its census-priced bound: ranks 1 and 4 invert.

Stated before the bench window runs; an interval that misses stays a miss. Claim vocabulary:
`unsupported` until the window runs — this is a prediction from the model's own arithmetic, not a
measurement.

### Verdict on the new prediction (2026-12-12): REFUTED

The window ran the pre-registered 127K-class shape and measured **−0.27 %** (16/16 pairs, ratio
1.0027, bar 0.975) against the point −3.1 % / interval [−5.7 %, −1.1 %]. **F1 fired, F3 fired;
the rank-1 prediction is REFUTED at the shape it pre-registered itself.** The prediction text
above is unchanged — an interval that misses stays a miss — and the consequences are the
pre-committed ones: the re-rank in "SWA staging window" above, and score-table row 14. F2 was
not collected by the driver; the per-kernel attribution of the null stays open. The shape rule
the 192K bar-consequence implies is stated below.

### Shape rule for future measurement windows (2026-12-12)

The arithmetic that priced the SWA lever says |Δ(s)| = cut · kernel_time(s) · pass-through /
wall_base(s). `split_swa` is window-bounded — 4,314 µs/step at every context (40 launches/step,
AP §2) — so its absolute delta is context-invariant while the wall base grows (54.9–80.1 ms/step
at 127K-class, AP §1; 143.4–189.3 ms/tok at 192K-class, S52): the effect shrinks with context
(−3.1 % → −1.3 %), and at the deployed 192K-class shape the lever's best case — −2.16 %
including the sconv bound — is below the fixed 2.5 % bar. A 127K-class window therefore tests
the largest version of a window-bounded lever; this one read null there, which is the strongest
null the shape arithmetic allows.

**The rule.** Choose the measurement shape by the arithmetic **before** spending the window.
Compute the predicted fraction at each candidate shape. If the lever acts on a context-invariant
(window-bounded) fixed cost, measure at the **smallest context that still proxies the deployed
deck's regime** — same deck, pool ceiling, kernel mix, occupancy tier (on this deck: 4 rows,
127K-class, capacity 196,608) — and pre-register the shape with the prediction and the bar,
stating the deployed-shape consequence explicitly. If the predicted fraction at the deployed
shape is below the bar, a window at the deployed shape is **under-powered by construction**:
re-shape or re-bar it pre-registration. Do not run the deployed shape to "confirm" a null the
arithmetic already gives — that spends a card window on a design decision.

**Where 127K-class misleads.** (1) When the touched cost **scales with context** — an S52-class
KV-bytes lever cuts per-step bytes that grow with context, so numerator and denominator scale
together and the fraction is roughly context-invariant: a 127K null does not bound the
deployed-shape outcome, and a 127K win underprices it. (2) When the **regime changes with
context** — a grid/occupancy tier, a pool ceiling, or a code path differs between the shapes
(SPL's axis moved 0 at ctx 196,608 and −24.1 % at ctx 256: the same lever, live at one shape
and inert at the other): then only the deployed 192K-class shape answers the question, because
127K misprices both the benefit and the risk.

### Rates corrected by the first per-dispatch APU trace (2026-12-12, `apu-profile-20261212`)

Two published numbers in this document are now wrong, and both were corrected against a
measurement rather than an argument. Evidence:
`tools/c2/apu-profile-20261212/records/analysis.json` (sha256
`497a00a6674f6de51e6f585705ab4a668eeaf98c5f0fe322e082514c645f6294`, per-term table
`tools/c2/apu-profile-20261212/analysis/term_vs_measured.csv`, sha256
`e9a5491b1bec73180ccb77f8fd51e398e296fd95ff0a996de9c1e293310d5fbe`), regenerated by
`analysis/step_report.py` from the dispatch bundle `bundle/step4x192k.irpf` (sha256
`0cd4266cfb3a3961e070d3e63147686c28861deb57246de1efaff956926d6c93`): the decode window of a
4 x 192K workload served by the deployed program `c8ab834b…`, 31,332 dispatches, 98 distinct
kernels, representative step 12 = 138.050975 ms. **Measured** column = bytes the model charges
divided by device time read from the trace; **inferred** = the model's own byte count was the
input, so the rate is only as good as that count.

| term | charged bytes/step | rate | state |
|---|---|---|---|
| global KV | 12,582,240,256 | **132.695 GB/s** (kernel `g_ink_attn_split_span_q1` alone: 132.75) | measured — KV bytes are fixed by ctx x dtype, so the rate is real. **2026-12-13:** real, but not a ceiling: the kernel spends ~15-19 % of its instructions in software fp8 decode on gfx1151, which has no fp8 conversion instruction, so an issue-limited kernel would show exactly this rate. Use it to price the term, not to bound the memory system (`research/FP8-EMULATION-AUDIT-20261213.md`) |
| KV, SWA term | 671,088,640 | **97.668 GB/s** | measured |
| experts | 7,389,326,336 | 314.442 GB/s | **not a rate** — above any physical ceiling, so the byte count is wrong (`account.py:23` flags "no cross-session expert dedup (worst case)"); the byte charge that *is* consistent with 184 GB/s is 4.32 GB/step, i.e. the model charges 1.71x the traffic it can show |
| dense | 1,783,716,864 | 177.139 GB/s | measured |
| head | 259,754,976 | 111.814 GB/s | measured |
| recurrent | 46,006,272 | 160.848 GB/s | measured |
| activations | 38,645,952 | — | not measured (no kernels of their own) |

**Correction 1 — the price of global KV.** This document priced it at 256 GB/s (§7 row 2 quotes
"0.49x the 256 GB/s ceiling"; `RL` uses 228 GB/s; the achievable band was 205-230 GB/s). The
served program moves it at **132.695 GB/s**, so every `bytes / 256 GB/s` estimate for that term
understates device time by **1.93x** (49.149 ms charged, 94.821 ms measured on the
representative step). Use **184 GB/s as the hot ceiling** — the trace's own conclusion, with
four of six terms between 97 and 177 GB/s — and price global KV at its own measured 132.695
until a second trace says otherwise.

**Correction 2 — the experts term.** The 32 %-of-bytes expert charge (7,389,326,336 B/step) is
overstated: read at 184 GB/s it implies 40.159 ms of step time but the trace shows 23.500 ms
(17.023 % of the step), and 7.39 GB in 23.5 ms is 314 GB/s, which no tier on this part
delivers. The over-statement is the missing cross-session dedup the byte model itself marks as
worst-case, not a speed the experts found. Until dedup is accounted, experts must be priced at
23.5 ms/step (or 4.32 GB at 184 GB/s), not at 7.39 GB.

Both corrections change predictions this document makes from rates: any lever whose benefit is
quoted as a fraction of KV time at the deployed shape is now quoted against 94.821 ms of KV, not
49.149 ms, which raises the ceiling on KV-side levers and lowers it on expert-side ones.
