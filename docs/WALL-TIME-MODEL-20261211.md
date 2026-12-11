# WALL-TIME-MODEL-20261211 — what predicts wall time on gfx1151 (L6 synthesis)

Read-only synthesis of the five closed directions and the two wins. No new measurement, no card, no service:
every figure is read back from a committed record (§0). Where the dispatch brief's table and the record
disagree, the record wins and the difference is named. Two of the seven directions were measured on
gfx1201/casper; those rows are labelled, because part transferability is itself part of the answer (§5.3).

## 0. Records used (key → path → part)

- **GGM** `tools/c2/apu-ggu-window-20261209/` (`RESULT.md`, `records/instr-mix.json`, `results/decision.json`, `compile/base.m128i.report.json`) — gfx1151
- **M16** `inkling:kernel-autotune/RESULTS.md` §46 + `tools/c2/moe16-win-20261127/evidence/results.json` — gfx1201
- **LCP** `tools/c2/apu-night-20261210/records/jobB-card-window.json`; `tools/c2/loop-ctrl-par-20261210/records/{census,compile,ERRATUM-20261211}` — gfx1151
- **NTH** `tools/c2/nt-hint-20261210/records/RESULT.md` (+ `results/verdict.json`) — gfx1201 · **SPL** `tools/c2/apu-splitctx-20261210/` (`FINDINGS.md`, `records/{emulator-table,tick-span}.json`) — gfx1151 preset
- **S52** `tools/c2/apu-spanl1-lds-20261203/` (`REPORT.md`, `data/bar-decision.json`, `base.report.json`, `patched_a.report.json`) — gfx1151 · **S53** `tools/c2/apu-rebase-batch-20261206/` (`REPORT.md`, `analyze.py`, `onbox/results/20261207T012038Z/runs.jsonl`) — gfx1151
- **AT** `docs/APU-TIMING-20261202.md` (launch census, µs/launch microbench, §5 fusion arithmetic, §5 V2) — gfx1151 · **AP** `tools/c2/apu-profile-20261202/reports/REPORT-20261201.md` (§3 latency model, §5 register table) — gfx1151
- **SC** `tools/c2/apu-scaling-20261203/REPORT.md` (§8 M-curve, §9) — gfx1151 · **E45** `inkling:kernel-autotune/RESULTS.md` §45 (+ `docs/DECODE-ATTN-BOTTLENECK.md:58`, 640 GB/s peak) — gfx1201
- **BA** `tools/c2/byte-accounting/` (`account.py`, `verify_program.py`) · **RL** `bench/roofline-inkling-strix-halo.json` · **PS** `docs/PROFILE-STATIC.md` · **MT** `docs/MCP-TOOLING-AUDIT.md` · **HC** `docs/HANDOFF-CURRENT.md` (counter families) · **C2R** `tools/c2/c2-route-20261210/REPORT.md` · **O50** `lean-kernel:docs/50-OPEN-ITEMS.md` rows 96–97

## 1. Evidence table — the axis moved, and what the wall did

| direction | axis it moved (measured) | wall Δ (record statistic) | attribution in one line |
|---|---|---|---|
| **ggu prefill instr axis** (GGM) | dispatched instr **−18.074 %** (14,459,072 → 11,845,696); waves 1,152 → 576; `global_load_b128` 165,888 → 82,944; LDS 36,864 → 55,296 B, VGPR 152 → 232 | pooled prefill 24 pairs **−0.03 %** (bar 2.5 %, 10+/13−, INCONCLUSIVE); pf12 −0.01 %, pf78 −0.06 %, dec32 −0.10 %, dec132 −2.26 % | work removed was off the binding pole; the record retires instruction models of this kernel outright |
| **MoE M=16 tile** (M16) | chain wave work ×0.74 (−26 %); per kernel gu ×0.79, dn ×0.65 | chain −2.010 % mean paired, 6/6 slots negative but controls gate FAILS (NEUTRAL vs the −5 % WIN bar); **the touched gu kernel moved +0.26 % (t64) / −0.48 % (t256)** | the cleanest null in the programme: the changed kernel's own device time, not a wall that hides it |
| **`loop_ctrl` parallel fusion** (LCP) | wave-instr ratio par/base **0.7605 at t≥4** (−24 % at the shipped shape; the 0.592 headline was the t=1 branch — `ERRATUM-20261211` §1); bytes/token/plane 1,263,104 → 1,226,240 (−2.9 %); launches 3 → 2; per-WG span 18,433 → 4,097; occupancy **37 % → 75 %** | **−0.43 %** paired median, 6/16 favour variant, p = 0.4545, INCONCLUSIVE; record states a 1:1 reading of 0.761 predicted ≈ +31 % | neither the instruction cut nor the occupancy raise nor the removed dispatch reached the wall |
| **NT cache hints** (NTH) | `th:TH_LOAD_NT` on the dn kernel, **identical opcode histogram → zero instruction change**; L2-eviction thesis | **−5.783 %** paired median, 2/16 favour NT, one-sided p = 0.99974, ROLLBACK (2.3× the 2.5 % floor, wrong direction) | a pure cache-path change moved the wall 190× more than the −18 % instruction cut did |
| **`prefix_splits`** (SPL) | at the deployed ctx 196,608: identical 8,192 workgroups, identical 3,254,564,352 wave-instructions, identical 1,176,641,536 ticks — **axis moved 0** | 0 (no card window run; the record states the lever buys nothing at the production shape) | the only direction where the offline prediction and the outcome agree trivially |
| **`span_l1` LDS staging** (S52) — WINNER | instructions **+25.2 %** (1,406 → 1,761), LDS 0 → 4,096 B, residency tier unchanged (16 subgroups/SIMD both arms); 3 duplicate KV fetches → 1 | decode 4×192K **189.294 → 143.398 ms/tok per row, −24.2 %**, 16/16 paired, p = 1.5e-5, shipped | more instructions, less time: falsifies "fewer instructions ⇒ faster" on its own |
| **rebase-fp8 composite** (S53) — WINNER | weight family: `output.weight` 492,106,752 → 259,275,168 B; program 5,909,119 → 8,017,381 B | composite **×1.2797** (prefill 12K ×1.4492 / 78K ×1.3391; decode 32K ×1.2096 / 132K ×1.1424; MDE composite 0.035), SHIP | bytes-per-token axis; the record warns program and weight family changed together, so the two effects are not separated |

The two rows that decide the question are **GGM vs S52**: −18 % instructions bought −0.03 %, **+25 %** instructions bought −24.2 %. Wall time on this part is not priced in instructions.

## 2. Testing the four explanations, per direction

(a) memory-bound, instructions free · (b) dispatch/launch path dominates · (c) occupancy already sufficient, removed work latency-hidden · (d) the emulator's axis is not the card's.

**GGM** — (a) **supported**, in the record's sharper form: "prefill on this kernel is hypersensitive to LDS
residency/contention and nearly insensitive to dispatched instruction count". (c) **supported**: the arm left
the LDS pool worse (36,864 → 55,296 B; `compile/base.m128i.report.json` names `amdgpu.lds` `limiting: True`)
and the wall did not move, so the removed work was latency-hidden, not competing for an issue slot.
(b) **refuted for prefill**: a pf78 block wall is 42.66–42.83 s while the total removable per-launch cost on
this part is ≈6.8 ms/step at 1K, ≈1.7 ms at 10K (`AT` §5), and the record isolates a 0.1–0.2 % arm-independent
block-position effect larger than the arm effect. (d) **strongly supported**: the only instruction→wall factor
ever fitted here (0.185×, tile2) predicted −3.3 % and −2.4 % at two later points against −0.03 % measured, and
the fit is retired; the −1.06 % figure it was keyed to has no committed record (`O50` row 96, `GGM` Friction).

**M16** — (a) **supported**, verbatim: "the card's gu/dn are not wave-issue-bound — the dead-row MMA and
w-staging wave savings are absorbed by memory/latency limits, and the per-tile fixed cost … dominates". The
decisive evidence is per-kernel: gu is 63.1–63.2 % of chain time and moved +0.26 %/−0.48 % against a predicted
−21 %; dn −4.32 %/−4.57 % against ×0.65. (c) **supported** for gu. (d) **supported in the form that matters**:
the t=512 diagnostic confirmed the emulator's *tile count* on the card to within 1 % (1.316 vs 1.331 predicted)
while its time prediction missed by ~21 points — it counts correctly and prices wrongly. (b) **refuted**: the
chain is bucket+gu+rs+dn, all four measured (−1,840/−820/−2,600/−17,667 ns), none of them a launch path.

**LCP** — the direct experiment on (c), and it **refutes occupancy as a lever here**: the parallel design is
what removed the term that killed the bit-identical fusion (per-WG span 18,433 → 4,097, occupancy 37 % → 75 %)
and the kernel still did not move (`ERRATUM-20261211` §2). (a) and (d) **supported**: the record prices a 1:1
reading of 0.7605 at ≈ +31 % against −0.43 % measured, and §3 of the erratum kills the tick instrument
arithmetically (base reports 1 tick for 2,672 → 5.4M instructions, par holds 4,097 while instructions grow 64×
across t, both under the model's own ≥16-ticks/op floor). (b) **partly supported and still negative** — the arm
also removed one dispatch of three, worth up to the ~5 % at 10K that `AT` §5 prices, and none of it appeared.

**NTH** — (a) **refuted in its strong form**: a change with an *identical opcode histogram* moved the wall
−5.78 %, while −18 % of instructions moved −0.03 %; so "instructions are free" and "memory is the pole" cannot
be one explanation — the priced quantity is the cache path. (d) n/a (no emulator claim in the record); the
L2-eviction *theory* was falsified by the wall alone because nothing measures L2 hit rate for Loom here (`HC`:
`profile.c:633 UNIMPLEMENTED, unsupported GPU profiling data families 0x400` → `--profile-data=counter-ranges`;
`MT` lines 16/19/29 for the never-installed `memory.l2_hit_rate`). Caveat the record discloses: base blocks
agree to 0.2 %, the two NT blocks differ 4.4 %, and the window ran as two harness invocations after a
deploy-lock defect.

**SPL** — all four hypotheses are vacuous (the axis moved 0), but the record supplies the mechanism behind (d):
dead workgroups cost **3.28 ticks/WG at ctx 256 and 25.0 at ctx 1,024 vs 2,049 for a live one**, so
"over-splitting is nearly free in the tick model" — the emulator prices launch slots as free, the same axis
GGM/M16/LCP failed to price.

**S52 / S53** — (a) is the only explanation that survives on the winners: S52 moved the bytes the step fetches
(3 duplicate KV fetches → 1 staged copy) at an unchanged residency tier, and `AT` §5 shows the kernel delta passing
through to wall in full (−48.6 % kernel, e2e = 8 × 1.697 ms); S53 moved the weight family's bytes (`S53`
REPORT:95-103 — `output.weight` 492,106,752 → 259,275,168 B; `RL` prices that bucket's floor at 228 GB/s =
2.158 → 1.137 ms/token) and its own record forbids using it to price either factor alone.

## 3. Ranked predictors and the instrument that measures each without a card window

1. **Bytes the step must fetch, and which tier serves them** (LDS vs L1/L2 vs LPDDR5X), capped by in-flight
   bytes per CU ÷ latency. Ranked first because it moved in both winners *and* in the one regression (NTH), and
   it is the only quantity in the programme with closed-form agreement — `E45`: 1.508 GB × (1/541 − 1/621)
   GB⁻¹ = 0.36 ms equals the measured 0.36 ms delta, "all of the identity gain is captured as additional DRAM
   throughput". *Instruments:* `BA` (`account.py` + `verify_program.py`; card row −0.6 % off the measured
   anchor, 571.5 modelled vs 575 GB/s), `RL` (per-bucket `floor_ms`), and for the in-flight side the compile
   report (`PS`, `AP` §5 — `AP` §3 converts it: 10 waves × ~2 lines ≈ 2.5 KB → 30–90 GB/s vs 44 measured).
2. **The device time of the kernel you touch** — the ceiling on any win. *Instrument:* the HAL dispatch-events
   dump / IRPF per-dispatch timings (`AT` §1: 1,338.8 launches/step with µs/step per kernel; `HC`: host wall
   agrees within 3–5 %). Every null in §1 is invisible at whole-step granularity and obvious per kernel (M16's gu row).
3. **Occupancy and its limiting resource** (modelled, never measured here — `HC`). Predicts the winners'
   mechanism; capped by LCP (37 % → 75 % bought −0.43 %), by `PS` (LDS-bound on 30 of 34 roots) and by `AP` §5
   ("All decode hot kernels are at or near max occupancy — the problem is in-flight bytes + per-token critical
   path, not occupancy", `AP` §5 line 69).
4. **Dispatches per step.** *Instrument:* launch census (`AT` §1; `C2R` `work/def-launch-census.json`). Priced
   and bounded: ≈6.8 ms/step at 1K (11 %), ≈1.7 ms at 10K (5 %); `AT` §0 shows per-launch *host* cost is
   structurally zero (one command buffer, one `iree_hal_queue_execute`, one host wait per step).
5. **Dispatched / wave instructions (emulator).** Measured in four closures, found not to price the wall; the
   one fitted conversion factor failed to reproduce (GGM). Keep as a *guard*, never a target — `C2R`'s merged
   route kernel raises wave_instructions ~2.1× while removing a dispatch, so an instruction-only screen rejects
   a candidate on the wrong axis.
6. **Emulator tick span.** Refuted as a cost measure by `LCP ERRATUM-20261211` §3 (1 tick for up to 5.4M
   instructions, under the model's own ≥16-ticks/op floor).
7. **L2 hit rate.** No instrument for Loom on this part (`HC`; `MT`); one datum (NTH), and it is negative.

## 4. Levers to fund, from the winning quantity

1. **Finish the read-path program: stage the remaining attention kernels into LDS.** `g_ink_attn_split_swa`
   and `sconv1_swa_kv_prep` (`AP`:34 — 4,314 µs/step and 107.4 µs/launch, 4.1 % of the 127K step; `AT` §1: 40.2
   launches/step each) are the un-staged siblings of the shipped `span_l1` kernel. Transfer evidence: S52
   (−24.2 % decode, 16/16, shipped) and `AT` §5 (−48.6 % kernel, e2e delta = 8 × 1.697 ms) — the same class of
   change, on the sibling.
2. **Weight bytes per token.** S53 is the second winner and it is a bytes lever; the isolating experiment is
   named and un-run (`S53`): `llm.rebase-fp8.loom` vs `llm.rebase-fp8.honest.loom` in one package, one weight
   policy. Until it runs, ×1.2797 cannot be spent as a patch claim.
3. **Launch fusion, capped and priced** (5–11 %): `C2R` exists with L1 5/5 and a pre-registered window; its
   price comes from the census (`AT` §5), not from the emulator.
4. **Do not fund:** further instruction-axis work on m128i ("the axis is now closed at its ceiling" — GGM) or
   NT hints (refuted). The 0/3 record on instruction-only candidates plus the LCP occupancy null is the prior.

## 5. What this model does not explain

1. **GGM moved bytes too and still did nothing**: `global_load_b128` halved (165,888 → 82,944) with the −18 %
   instructions and the wall held. A byte model cannot rank candidates by total bytes; it only prices a kernel
   that is at its achievable rate, so it has to be read per kernel.
2. **Most of gfx1151 decode is not explained by any bandwidth model.** `SC` §8 line 256: one 191,996-token row
   moves 68.52 GB/s of KV and 126.66 GB/s of step — 0.49× the 256 GB/s ceiling, inside the 205–230 GB/s
   achievable band — and rows add no rate (21.783 / 18.967 / 18.927 / 20.756 tok/s for M = 1/2/3/4); `AP` §3
   attributes 78 % of the step to non-bandwidth causes. The model gives the ceiling, not a kernel's distance
   from it — and that gap is the bulk of the step.
3. **Part transferability.** E45's arithmetic and M16/NTH are gfx1201/casper; coefficients do not move to
   gfx1151. GGM's retired 0.185× factor proves a fitted instruction-to-wall constant is part-specific, and by
   extension so is any bytes-to-wall constant.
4. **S53's confound**: program and weight family changed together, so ×1.2797 prices neither separately.
5. **Absolute wall is known only to ~±2×**: `AP` records a 2.1× per-arm swing for the *same* fp8 package at
   127K (18.23 vs 12.48 tok/s) with uncollected sclk/mclk, and `AT` never got a quiet window. Only
   within-session ABBA pairs are usable — hence every §1 number is a paired statistic.
6. **Sampling chaos at T = 1.0**: 24/24 decode text-hash mismatches in GGM's pairs (23/24 in the lds window with
   byte-identical kernels) — decode arms cannot be checked for equivalence from output text; `M16` adds a real,
   unexplained, excluded 12.68–12.77 % arm-B-faster control drift at t64.
7. **Unbacked numbers still in circulation**: the tile2 −1.06 % prefill figure (`O50` row 96, open) and, per
   `O50` row 97, a shape brief whose whole axis was retired before it was measured.

## 6. The answer in one line

Wall time on this part is predicted by the bytes the step must fetch and the tier they are served from —
measured per kernel with the compile report + `account.py` + the HAL dispatch table — and not by dispatched
instructions, which the programme has falsified three times and once inverted. Fund read-path bytes (LDS
staging, weight bytes); stop buying card windows for instruction-count candidates.
