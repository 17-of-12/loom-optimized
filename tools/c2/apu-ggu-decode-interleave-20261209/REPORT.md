# REPORT — apu-ggu-decode-interleave-20261209

## What I was asked

Product lane 1: one prefill optimization, applied to the deployed program, gated by the
assurance stack (prefill ≈ 83% MoE/GEMM). Own worktree; one technique with a reason;
measure before the card; pre-registered card window (ABBA, salted cold prompts,
script-computed verdict) with trap-armed restore.

## What I did

1. **Technique + reason.** The gu GEMM family (`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`
   / `_s64i` — the brief's name `g_moe_ggu_nvfp4_fused_sc_k2304` does not exist in the
   deployed program `c8ab834b…`; the family does) decodes the next K block's NVFP4 weight
   payload to f16 between the consume and store barriers — fully exposed; the global-load
   prefetch half already existed. Chosen: **move the decode half into the WMMA window**,
   carrying decoded f16 across the `scf.for`. Reason: ISA shows 166 instr/iter of exposed
   inter-barrier work; the wmma/ds_load structure (32 wmma + 48 ds_load/iter, m128i)
   leaves ALU slots the decode can fill.
2. **Patcher** `work/patch_ggu_decode.py` — fail-closed anchor matching; variant program
   `83cbbdbe2ad7adedbd7bc04a4260ee4c19d8ca055c6e10fbed147533afab4fe2`, +56 lines
   (110,282 vs 110,226).
3. **Pre-card gates** (venus, SDK 0.3.0, gfx1151): compile reports, ISA phase analysis,
   MoE chain gate (device-vs-oracle), emulator counters.
4. **Card window** (strix-play): `PREREGISTRATION.md` v1-v3, `window.py`, `analyze.py`;
   4 ABBA blocks × 6 rounds × 4 shapes (pf12/pf78/dec32/dec132), 96 graded requests.
   Two defects found from the runs' own numbers forced restarts (Amendments); attempt 3:
   **96/96 requests, 0 aborts, 64.7 min**; final verify all-ok (units active, live deck
   `6db07d0a…`, live program `c8ab834b…`, probe391=391, dmesg 0 new faults).

## What I measured

**Pre-card (static):** m128i VGPR 152→144, s64i 104→96; SGPR 40→44 / 38→48; occupancy
and LDS unchanged (37%/50%, LDS-bound, 36,864/27,648 B); static register moves 115→236 /
63→129; spills 0. ISA (m128i loop): exposed region 166→140 instr/iter (−16%), WMMA window
166→251 (+51%), wmma/ds_load/ds_store identical, +126 in-window v_mov = RA
evacuation/restore of the enlarged carry (three 40-mov blocks/iter). Emulator counters:
wave instructions **+39.9%** (m128i) / **+47.8%** (s64i); matrix/lds/global identical.
Chain gate: F1+F2 **ACCEPT**, deltas equal to the committed base run; all six gu outputs
**byte-identical** base vs variant. Scope: `tested`, emulator, synthetic fixtures,
kernel-isolated — not `proved_symbolic`; L2 not attempted (text not reproducible ≥8k on
this service, by prior measurement).

**Card window (12 adjacent pairs/shape; rel = (A−B)/A, positive = variant faster):**

| shape | A median | B median | median rel | signs | bar | verdict |
|---|---|---|---|---|---|---|
| pf12 (wall) | 5.101 s | 5.207 s | **−0.0210** | 0/12 faster | 0.025 | INCONCLUSIVE |
| pf78 (wall) | 42.791 s | 43.486 s | **−0.0159** | 0/12 faster | 0.025 | INCONCLUSIVE |
| pf-pooled | — | — | **−0.0181** | 0/24 faster | 0.025 | INCONCLUSIVE |
| dec32 (ms/tok) | 20.64 | 20.43 | −0.0020 | 6/12 | 0.0604 | INCONCLUSIVE |
| dec132 (ms/tok) | 30.67 | 31.09 | −0.0248 | 4/12 faster | 0.0554 | INCONCLUSIVE |

pf12 per-pair rel all negative (−0.0178 … −0.0236). Pooled sign test: P(24/24 | null) =
2⁻²⁴ ≈ 6e-8. Bars: base 0.025 (trap-21 MDE); A1 mad_ratio 0.0013/0.0006 (prefill much
tighter than 2.5%); decode mad_ratio 0.0302/0.0277 triggered the raise-only rule.
Pool peaks 44.97-47.66 GiB of 64 (abort 60, v3 — plateaued via slab reuse, never
approached). All 96 rounds cold (`cached_tokens` ≤ 15; guard 1024 never fired).
Cross-check: decode completion-text sha differs across arms in **24/24 pairs** —
unattributed (§Could not determine).

**Amendments (before any verdict-bearing data; attempts preserved on the box):**
- v2 cache defect: attempt 1's tail salt let the session-shared prefix cache reuse the
  FOX body across rounds and shapes (pf78 r2: `cached_tokens=77824`, 0.402 s vs r1
  38.757 s). Fix: salt leads the content; fail-closed guard aborts on `cached_tokens`
  > 1024.
- v3 pool threshold: attempt 2 measured cold growth 23-26 KB/token (2-4× docs/50's
  basis) — every block would have aborted inside round 4 (guaranteed
  INCONCLUSIVE_SHORT). Abort 44 → 60 GiB; attempt 3 plateaued ~48 GiB.

## What I conclude

- **The technique does not improve prefill.** `tested`, strix-play, live d3 deck,
  `83cbbdbe…` vs `c8ab834b…`: variant slower on both prefill shapes in **24/24 pairs**,
  median −1.8%. Per the pre-registered rule the verdict is INCONCLUSIVE (−1.8% < the 2.5%
  bar), but the direction is unanimous and p ≈ 6e-8 rejects "no difference": a **small
  consistent regression, not a win and not noise**. Decode rates: no effect.
- **Why:** the gu family is LDS-bound at 37% occupancy (tier 6); the base's exposed
  decode was already cheap (prefetch hid the load latency) while the carry cost +121
  static moves/iter — ALU moved into a window that could not absorb it.
- **No deployment.** No shape PASSed; AGENTS §1 deployment conditions unmet and the
  evidence points the other way. Staged variant package (`Inkling-attnv2-pool64-gguil`,
  18 GB) + deck remain on strix-play, inert; deletion is an orchestrator decision.
- **The compile report points elsewhere:** occupancy. m128i is LDS-limited at 36,864 B
  and the report states −4,096 B reaches tier 8; the +8-f16/row (72-wide) padding
  consumes exactly 4,096 B. LDS layout, not decode interleaving, is the next candidate.

## What I could not determine

- **Cause of the 24/24 decode-text divergence.** Variant is byte-identical on emulator
  fixtures; on the card, completions differ in every pair. The salt design leaves no
  within-arm text control: cannot attribute to (a) a real logit perturbation the fixtures
  missed, (b) service nondeterminism at T=1.0, or (c) sampling chaos amplifying a 1-ulp
  difference. A same-prompt A/B with a within-arm control would settle it.
- **Kernel-level attribution of the −1.8%** — end-to-end walls only; no per-kernel card
  timing (docs/45 stack needs a separate instrumented window). Mov-pressure story is
  ISA-supported, not card-proved at kernel granularity.
- **L2 content-level equivalence** — not attempted (not reproducible ≥8k here, by prior
  measurement).

## Friction

Unclear directions: the brief's kernel name does not exist in the deployed program —
resolved by reading `c8ab834b…` (family `…_f16o_k2304_{m128i,s64i}`); every other pin
checked out.
Surprising defaults: `prefix_cache_capacity: 16` reuses prefixes **across shapes** within
a session (dec132 r1 hit pf78's 77,824-token prefix) — cold-prompt designs must put
unique content at the prompt head; docs/50's pool-growth figure measured 2-4× low against
cold rounds.
Missing tooling: no within-arm text-reproducibility control in the window machinery —
the correctness cross-check ended unattributable; no per-kernel card timing without a
separate instrumented window.

## Pre-existing findings

1. Prefix cache reuses prompts across shapes within a session (dec132 r1: 77,824 cached
   from pf78) — strix-play deck, `prefix_cache_capacity: 16` — observed, here only.
2. docs/50 pool-growth figure (+1.5-3 GiB/240K) understates cold-round growth (measured
   23-26 KB/token); elastic pool plateaus ~45-48 GiB via slab reuse —
   `results/rounds.jsonl` — measured, docs not updated.
3. gu kernels LDS-bound: m128i 36,864 B / 37% / tier 6; report states −4,096 B → tier 8;
   the 72-wide (+8 f16/row) padding consumes exactly 4,096 B — `compile/*.report.json` —
   recorded, unexploited.
4. `window.py` on_exit trap does not stop a running direct-serve child (restore races its
   kfd hold); both stops needed manual child kill — known limitation, worked around.
5. strix-play retains attempt artifacts: `results-attempt1-stopped-cache/`,
   `results-attempt2-stopped-pool/`, staged `Inkling-attnv2-pool64-gguil` (18 GB) +
   variant deck — inert, preserved, deletion pending.

## Rejection record (2026-12-09, for whoever picks up the MoE prefill work)

The ggu decode-interleave variant is **rejected**: 24/24 adjacent pairs slower on both prefill
shapes (median -1.8 %, sign test p ~ 6e-8), no decode effect, chain-gate outputs byte-identical.
Do not re-attempt it without new evidence.

The mechanism points elsewhere, and that is the reusable part. The gu family is **LDS-bound at 37 %
occupancy** (`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`, 36,864 B LDS, limiting resource LDS,
tier 6), and the compile report says **-4,096 B of LDS reaches tier 8**. The kernel's 72-wide
(+8 f16/row) LDS padding consumes exactly 4,096 B. So the next candidate is the padding/occupancy
trade, not decode scheduling: remove or reshape the padding, gain a tier, and measure the
bank-conflict cost the padding was there to avoid.
