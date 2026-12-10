# RESULT — N=128 + inlined dequant (−18.07% kernel instructions vs base): prefill wall verdict

**Verdict: INCONCLUSIVE on every metric, including pooled prefill (n=24, median −0.03%,
10+/13− at the 2.5% bar).** The call-boundary removal — an additional 13.086 percentage
points of m128i kernel instruction reduction on top of the tile2 N=128 tiling (cumulative
−18.074% vs base) — produced **no measurable change in prefill wall time** on the card.
No deployment. The live d3 deck was restored and verified (`results/records.jsonl`
final-verify, `ok=true`).

Question (task dispatch): does the N=128 prefill arm's instruction reduction reach wall
time, with the dequant inlined? The tile2 lane measured the N=128 OOL arm at −5.739%
dispatched kernel instructions and refuted its prefill wall win (median −1.06%, bar 2.5%;
tile2 card window, decision file not committed to the repo — cited from the task
dispatch); the lds lane refuted the same axis on decode (all four shapes INCONCLUSIVE
within ±0.63%) and pointed at this arm as the one untested combination: N=128 tiling with
the four `g_nvfp4_deq16_low` call sites inlined.

## Step 2 — the arm (inlining reached; verified numbers)

- Local 0.3.0 `gfx1151` compile of the patched program (patch `03065587…`, base
  `c8ab834b…`): **0** `s_swappc_b64`/`s_setpc_b64` in the kernel (OOL arm: 4 each =
  82,944 executions per counter launch), 48 in-kernel `v_perm_b32` (4 call copies × 12).
  Inlining reached — no fallback arm needed.
- Resources (driver-reported runtime values, `counter/*.counters.json`): **VGPR 232 /
  SGPR 106 / LDS 55,296 B — identical to the OOL arm** (register- and LDS-neutral;
  occupancy unchanged, under the 65,536 B ceiling as OOL). The N=128 tiling itself costs
  +80 VGPR vs base's 152 (under the 255 limit — tile2 RESULT). Static instruction count
  (compile report) 2,796 → 2,903 (+107).
- Dispatched instructions (emulator counter, `records/instr-mix.json`, `980115a0…`):

| arm | dispatched | /wave | vs base |
|---|---|---|---|
| base (N=64) | 14,459,072 | 12,551.3 | — |
| N=128 OOL | 13,629,280 | 23,661.9 | −5.739% |
| **N=128 inline** | **11,845,696** | 20,565.4 | **−18.074% (−13.086% vs OOL)** |

- Boundary removal per wave-iteration (20,736 iters; net **−86.014**, 15 mnemonics):
  staging/scheduling −68.375 (`v_mov_b32_e32` −39.778, `s_delay_alu` −23.750, `s_nop`
  −3.056, `s_mov_b32` −1.000, `v_mul_f32_e32` −0.583, `v_sub_f32_e32` −0.139, `s_waitcnt`
  −0.069); call machinery −20.000 (5 mnemonics × 4); re-pairing +2.361 (`v_swap_b32_e32`
  +2.000, dual-issue +0.361).
- L1 (byte-identity oracle, F1/S2 chain, this lane `records/chain-record.json`):
  m128i ACCEPT, F2 ACCEPT, 9/9 negative controls REFUSE, output files byte-identical to
  the OOL run's. L2: 96/96 requests ok, 0 cached tokens, final verify probe391 = "391".

## Step 1 — variance budget

From the 24 A/B/A/A pairs on the identical four shapes (lds window, both arms = base
program, so the pairs measure the unit's own repeatability):

| shape | MAD % | MDE (12 pairs) | MDE (24 pairs) |
|---|---|---|---|
| pf12 | 0.0146 | 0.124 | 0.093 |
| pf78 | 0.0260 | 0.224 | 0.168 |
| dec32 | 0.0315 | 0.272 | 0.204 |
| dec132 | 0.0524 | 0.455 | 0.341 |
| pooled prefill | 0.0412 | 0.263 | 0.262 |

MDE = 2.29 × MAD/√n. The pre-registered hypothesis (0.185× instruction→wall conversion
point from tile2) predicted ≈−3.3% prefill — ~13× the pooled MDE, resolvable either way.

## The window

strix-play, ABBA (A1 base, B1 variant, B2 variant, A2 base), 6 rounds × 4 shapes
(pf12/pf78/dec32/dec132) per block, salt-leading prompts, `analyze.py` from the lds
lane byte-identical (`01a74e69…`). 2026-12-10 00:21→01:26Z, **64.5 min, 96/96 rounds,
0 aborts**, pool peak 47.66 GiB (60 GiB abort guard never approached), 0 new dmesg
faults. Block ready times 12.1–14.1 s. Arm identity in `rounds.jsonl`: A blocks
`c8ab834b…` ×48, B blocks `03065587…` ×48. Final verify ok=true: units active, live
deck `6db07d0a…`, live program `c8ab834b…`, probe391 "391".

Receipts: `results/` (decision.json, bar-decision.json, rounds.jsonl, records.jsonl,
block-*.json, status-*.json, pins.json), `window.log`, `logs/serve-*.log`.
`pins.json` holds the pre-launch PREREG sha `4379e9f3…` (see Friction); the corrected
PREREG is `b846e4f8…`.

## Measured (rel = (base−variant)/base, + = variant faster; `results/decision.json`)

| shape | n | median rel | signs +/− | bar | verdict |
|---|---|---|---|---|---|
| pf12 (wall) | 12 | −0.0001 | 5/6 | 0.025 | **INCONCLUSIVE** |
| pf78 (wall) | 12 | −0.0006 | 5/7 | 0.025 | **INCONCLUSIVE** |
| dec32 (ms/tok) | 12 | −0.0010 | 6/6 | 0.0716 (raised) | **INCONCLUSIVE** |
| dec132 (ms/tok) | 12 | −0.02255 | 4/8 | 0.0352 (raised) | **INCONCLUSIVE** |
| **prefill pooled** | **24** | **−0.0003** | **10/13** | **0.025** | **INCONCLUSIVE** |

Bars: prefill base 0.025 (A1 mad_ratio 0.0015/0.0005); decode raised by the raise-only
rule (A1 mad_ratio 0.0358/0.0176 → 0.0716/0.0352).

Per-pair-type split (my analysis of `rounds.jsonl`; (later−earlier)/earlier, + = later
slower):

| shape | A1→B1 median | B2→A2 median |
|---|---|---|
| pf12 | +0.226% | +0.039% |
| pf78 | +0.192% | +0.113% |
| dec32 | +4.671% (±10%) | −1.449% (±14%) |
| dec132 | +1.711% (±5%) | −0.144% (±2.5%) |

In both block pairs the **second-served block is ~0.1–0.2% slower on prefill
regardless of arm** (block means, pf78: A1 42.66 / B1 42.82 / B2 42.79 / A2 42.83 s) —
a block-position effect that the two pair types cancel in the pool. The within-pair-type
prefill spread is therefore mostly position, not arm; the net arm effect on prefill is
the pooled −0.03%, i.e. zero for practical purposes. Decode is dominated by within-block
noise (dec32 A1 mad_ratio 3.58%) with no stable arm signal.

Cross-check (recorded, not gating): decode text sha mismatch 12/12 pairs on both
dec shapes. The lds window's base/base pairs showed the identical baseline (12/12 and
11/11) with byte-identical kernels, so this reads as the established service/sampling
chaos at T=1.0, not a kernel difference — the L1 gate already proved byte-identity.

## Reading

- **The question is answered: the reduction does not reach wall time — not as a win and
  not as a loss.** The entire N=128+inline instruction lever (−18.074% of the m128i
  kernel's dispatched instructions, ~15 points of prefill dispatch instructions given the
  kernel's 83% share) moves pooled prefill wall by −0.03% ± the 2.5% bar.
- **Cumulative instruction axis, three measured points:** tile2 N=64→128 OOL: −5.739%
  kernel instr → prefill wall −1.06% (task dispatch figure); this window, the boundary
  removal: additional −13.086 points → prefill wall ~0.0% (INCONCLUSIVE); lds (LDS-tier
  axis, different mechanism): +44–57% prefill loss (REFUTED) — prefill on this kernel is
  hypersensitive to LDS residency/contention and nearly insensitive to dispatched
  instruction count. The axis is now closed at its ceiling: inlining exhausted all four
  call sites and N=128 is the LDS ceiling (tile2), so no further instruction reduction is
  available on m128i, and the last 13 points of it were worth nothing measurable.
- **The 0.185× conversion point (tile2) does not extrapolate.** At the second point it
  predicts −2.4% where ~0.0% was measured; both predecessor closures had already refuted
  1:1 pricing. Instruction-count models of this kernel's wall time are retired; LDS
  residency is the only lever this family has shown real wall sensitivity to, and it is
  exhausted in the other direction (lds: do not re-attempt).
- **No deployment.** Next candidate levers are outside the instruction axis (the down
  GEMM is still N=64 — a tiling, not an instruction, change; or the docs/45 per-kernel
  instrumented window that both predecessor lanes flagged as the missing attribution
  tool).

## Friction

- **My own PREREG needed two post-launch corrections** (the staged-on-APU copy at launch
  carried the errors; pinned in `pins.json` as `4379e9f3…`, corrected file
  `b846e4f8…`): (1) the base-program hash was truncated by 4 hex chars — the preflight
  caught it; (2) the static resource table was mis-transcribed from the OOL compile
  report: it claimed VGPR 132→132, LDS 8192→8192, base = 4+1 OOL calls; the verified
  values are VGPR 152/232/232, SGPR 106 across the board, LDS 36,864→55,296 B, and the
  base kernel's two dequant sites are already compiler-inlined (the OOL boundary is a
  cost the N=128 tiling *introduced*). Neither error touches the protocol (shapes,
  blocks, bars, guards — identical to the lds window); only the descriptive numbers,
  which this RESULT and `records/instr-mix.json` re-derive.
- **The tile2 card window's decision file is not committed to the repo** — the "−1.06%
  prefill wall" figure this lane's hypothesis was keyed to is cited from the task
  dispatch; AGENTS.md §3 (records committed before the document that cites them) cannot
  be satisfied for that prior result. Pre-existing, not introduced by this lane.
- **No within-arm decode-text control in the design**: the 24/24 cross-check mismatches
  can only be read as "consistent with the established base/base noise" (lds 23/24), not
  attributed. Same open item as the lds and decode-interleave windows.
- **Block-position effect ~0.1–0.2% on prefill** (second block of each pair slower,
  arm-independent): cancels in the ABBA pool, so the pooled verdict stands; but any
  future window chasing a sub-0.5% prefill effect should know that a single block-type's
  12-pair median overstates the arm difference by that amount.
