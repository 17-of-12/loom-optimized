# REPORT — apu-ggu-decode-interleave-20261209

## What I was asked

Product lane 1: one prefill optimization, applied to the deployed program, gated by the
assurance stack. Prefill is ~83% MoE/GEMM. Work in my own worktree; pick one technique
with a reason; measure before the card; run a pre-registered card window (ABBA blocks,
salted cold prompts, script-computed verdict) with trap-armed restore.

## What I did

1. **Technique + reason.** The gu GEMM family (`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`
   / `_s64i` — the brief's name `g_moe_ggu_nvfp4_fused_sc_k2304` does not exist in the
   deployed program `c8ab834b…`; the family does) decodes the next K block's NVFP4 weight
   payload to f16 in the inter-iteration serialization region (between the consume and
   store barriers), fully exposed. The global-load prefetch half already existed. Chosen
   technique: **move the decode half into the WMMA window**, carrying decoded f16 across
   the `scf.for` boundary. Reason: the ISA shows 166 instructions/iteration of exposed
   work between barriers; the wmma/ds_load structure (32 wmma + 48 ds_load per iteration,
   m128i) leaves ALU slots the decode can fill.
2. **Patcher** `work/patch_ggu_decode.py` — fail-closed anchor matching (hit exactly the
   expected sites in both kernels or it stops); variant program
   `83cbbdbe2ad7adedbd7bc04a4260ee4c19d8ca055c6e10fbed147533afab4fe2`, +56 lines
   (110,282 vs 110,226).
3. **Pre-card gates** (venus, SDK 0.3.0, gfx1151): compile reports, ISA phase analysis,
   MoE chain gate (device-vs-oracle, committed `apu-moe-chain-20261208` harness),
   emulator counters.
4. **Card window** on strix-play: `PREREGISTRATION.md` (v1-v3), `window.py`,
   `analyze.py`. Four ABBA blocks, 6 rounds × 4 shapes (pf12/pf78/dec32/dec132), salted
   cold prompts, 96 graded requests, script-computed verdict. Two defects found from the
   runs' own numbers forced two restarts (§Amendments); attempt 3 completed: **96/96
   requests, 0 aborts, 64.7 min**, final verify all-ok (units active, live deck sha
   `6db07d0a…`, live program sha `c8ab834b…`, probe391=391, dmesg 0 new faults).

## What I measured

**Pre-card (static, venus):**

| | base m128i | var m128i | base s64i | var s64i |
|---|---|---|---|---|
| VGPR / SGPR | 152 / 40 | 144 / 44 | 104 / 38 | 96 / 48 |
| occupancy / limiting | 37% / lds | 37% / lds | 50% / lds | 50% / lds |
| LDS B | 36,864 | 36,864 | 27,648 | 27,648 |
| static register moves | 115 | 236 | 63 | 129 |
| spills | 0 | 0 | 0 | 0 |

ISA phase analysis (m128i hot loop): exposed (pre-barrier) region 166→140 instr/iter
(−16%); WMMA window 166→251 (+51%); wmma/ds_load/ds_store counts identical; +126 v_mov
in-window = register-allocator evacuation/restore of the enlarged carry (three 40-mov
blocks/iter, v16-v23 ↔ v48-v63 round-trips).

Emulator counters (identical inputs): wave instructions **+39.9%** (m128i) / **+47.8%**
(s64i); matrix/lds/global families **identical**; vector +62%.

Chain gate (rocjitsu emulator, device-vs-oracle): F1+F2 **ACCEPT**, every delta equal to
the committed base run; all six gu output files **byte-identical** base vs variant.
Claim scope: `tested`, emulator, synthetic fixtures, kernel-isolated. Not `proved_symbolic`
(no Lean proof of the transformation); L2 content-level not attempted (reasoning text not
reproducible ≥8k on this service, by measurement).

**Card window (strix-play, live d3 deck, ABBA, 12 adjacent pairs/shape):**

| shape | A median | B median | median rel (B vs A) | signs | bar | verdict |
|---|---|---|---|---|---|---|
| pf12 (12K, wall) | 5.101 s | 5.207 s | **−0.0210** | 0/12 faster | 0.025 | INCONCLUSIVE |
| pf78 (78K, wall) | 42.791 s | 43.486 s | **−0.0159** | 0/12 faster | 0.025 | INCONCLUSIVE |
| pf-pooled | — | — | **−0.0181** | 0/24 faster | 0.025 | INCONCLUSIVE |
| dec32 (ms/tok) | 20.64 | 20.43 | −0.0020 | 6/12 | 0.0604 | INCONCLUSIVE |
| dec132 (ms/tok) | 30.67 | 31.09 | −0.0248 | 4/12 faster | 0.0554 | INCONCLUSIVE |

pf12 per-pair rel: −0.0236 −0.0199 −0.0227 −0.0199 −0.0194 −0.0215 −0.0214 −0.0220
−0.0178 −0.0206 −0.0226 −0.0184 (every pair negative). Pooled sign test: P(24/24 same
direction | null) = 2⁻²⁴ ≈ 6e-8. Bars: base 0.025 (trap-21 MDE); A1 mad_ratio 0.0013
(pf12) / 0.0006 (pf78) — prefill timing far tighter than trap 21's 2.5%; decode mad_ratio
0.0302/0.0277 triggered the raise-only rule (cap 0.10).

Pool: peaks 47.66 / 44.97 / 47.66 / 47.66 GiB of 64 (abort 60, v3); growth plateaued at
~45-48 GiB via slab reuse — the 60 GiB abort was never approached. All 96 rounds cold
(`cached_tokens` ≤ 15 on every scored round; guard 1024 never fired).

Cross-check: decode completion-text sha256 differs across arms in **24/24 pairs** (both
decode shapes). Unattributed — see §Could not determine.

**Amendments (both before any verdict-bearing data; attempts preserved on the box):**
- v2 cache defect: attempt 1's salt sat at the prompt tail; the session-shared prefix
  cache reused the FOX body across rounds and shapes (pf78 r2: `cached_tokens=77824`,
  wall 0.402 s vs r1 38.757 s; dec132 r1 cross-shape hit 77,824). Rounds 2-6 would have
  measured the cache path. Fix: salt leads the content (any two prompts now share only
  the ~15-token template); fail-closed guard aborts a block on `cached_tokens > 1024`.
- v3 pool threshold: attempt 2 measured the cold-round growth (23-26 KB/token, 2-4×
  docs/50's 6-12 KB/token basis): every block would have pool-aborted inside round 4 →
  guaranteed INCONCLUSIVE_SHORT. Abort 44 → 60 GiB committed. Attempt 3 then plateaued
  at ~48 GiB, so the raise was conservative headroom, not a lived risk.

## What I conclude

- **The technique does not improve prefill.** `tested`, strix-play APU, live d3 deck,
  program `83cbbdbe…` vs `c8ab834b…`, 12 adjacent pairs/shape: variant is slower on both
  prefill shapes in **24/24 pairs**, median −1.8%. Per the pre-registered decision rule
  the verdict is INCONCLUSIVE (−1.8% < the 2.5% bar), but the direction is unanimous and
  the sign test (p ≈ 6e-8) rejects "no difference" — the honest reading is a **small
  consistent regression, not a win and not noise**. Decode rates: no effect (both shapes
  INCONCLUSIVE, medians −0.2%/−2.5% against raised bars).
- **Why:** the gu family is LDS-bound at 37% occupancy (tier 6); the base kernel's
  exposed decode was already cheap (the prefetch half hid the load latency), while the
  carry cost +121 static register moves/iteration (115→236). Moving ALU work into a
  window that could not absorb it added issue pressure instead of removing stalls.
- **No deployment.** No shape PASSed; the deployment rules (AGENTS §1: SHIP verdict +
  L1/L2 + backup + auto-restore script) are not met and the performance evidence points
  the other way. The staged variant package (`Inkling-attnv2-pool64-gguil`, 18 GB) and
  deck remain on strix-play, inert — deletion is an orchestrator decision.
- **Direction the compile report points to instead:** occupancy. m128i is LDS-limited at
  36,864 B and the report states −4,096 B reaches tier 8; the +8-f16-per-row (72-wide)
  padding consumes exactly that 4,096 B. An LDS-layout change is the next candidate,
  not decode interleaving.

## What I could not determine

- **Cause of the 24/24 decode-text divergence.** The variant is byte-identical to base on
  the emulator fixtures; on the card, completions differ across arms in every pair. The
  window design (salt per block for cold prompts) leaves no within-arm text control, so
  I cannot attribute the divergence to (a) a real logit perturbation from the variant on
  real data the synthetic fixtures missed, (b) session-level nondeterminism of the
  service at T=1.0, or (c) sampling chaos amplifying a 1-ulp difference. A same-prompt
  A/B with a within-arm reproducibility control would settle it; this window cannot.
- **Kernel-level attribution of the −1.8%.** The window measures end-to-end request
  walls; no per-kernel card timing was taken (docs/45 profiling stack would need a
  separate instrumented window). The mov-pressure explanation is ISA-supported but not
  card-proved at kernel granularity.
- **L2 content-level equivalence** — not attempted (and not reproducible at ≥8k on this
  service, by prior measurement).

## Friction

Unclear directions: the brief's kernel name `g_moe_ggu_nvfp4_fused_sc_k2304` does not
exist in the deployed program — resolved by reading `c8ab834b…` (the family is
`…_f16o_k2304_{m128i,s64i}`); every other pin in the brief checked out.
Surprising defaults: `prefix_cache_capacity: 16` reuses prefixes **across shapes** within
a session (dec132 r1 hit pf78's 77,824-token prefix) — cold-prompt designs must put
unique content at the prompt head; docs/50's pool-growth figure (6-12 KB/token) measured
2-4× low against cold rounds (23-26 KB/token).
Missing tooling: no within-arm text-reproducibility control in the window machinery —
the correctness cross-check ended unattributable (cost: one undetermined finding); no
per-kernel card timing without a separate instrumented window.

## Pre-existing findings

1. Prefix cache reuses prompts across shapes within a session (dec132 r1: 77,824 cached
   from pf78) — strix-play deck `inkling-apu-pool64-d3-rebased.json`,
   `prefix_cache_capacity: 16` — observed, documented only here.
2. docs/50 pool-growth figure (+1.5-3 GiB/240K) understates cold-round growth (measured
   23-26 KB/token); elastic pool plateaus ~45-48 GiB via slab reuse — this window's
   `results/rounds.jsonl` — measured, docs not updated.
3. gu kernels LDS-bound: m128i 36,864 B / 37% / tier 6; report states −4,096 B → tier 8;
   the 72-wide (+8 f16/row) padding consumes exactly 4,096 B —
   `compile/*.report.json` residency rows — recorded, unexploited.
4. `window.py` on_exit trap does not stop a running direct-serve child (restore races
   its kfd hold); both stops needed manual child kill — this campaign's window.py —
   known limitation, worked around.
5. strix-play retains attempt artifacts: `results-attempt1-stopped-cache/`,
   `results-attempt2-stopped-pool/`, staged `Inkling-attnv2-pool64-gguil` (18 GB) +
   variant deck — inert, preserved as diagnostic evidence, deletion pending.
