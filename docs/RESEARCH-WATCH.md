# RESEARCH WATCH — screened 2026-12-01

Eight papers suggested by an external reader. **Every arXiv id was resolved against the arXiv API and every
title, date and quoted number below was read from the returned abstract** — a citation that does not resolve is
not a lead, so the check comes first. All eight resolved.

Each entry says: what it claims, what it would change for us, and **which project owns it**. Items are filed
here because this is where the Loom/Inkling work lives; the "owner" line says where a real task should be opened,
so nothing is stranded in the wrong backlog.

---

## 1. Looped Models are Fast Multi-Token Predictors — arXiv:2611.33896 (2026-11-25, verified)

**Claims.** *Floodgates*: self-speculative decoding for looped models. Append a block of mask tokens and learn
(via LoRA) to draft them in parallel from shallow loops; deep loops verify. Up to **7.5x**, lossless, 7 models /
5 benchmarks, greedy and sampled. Speedup attributed to all-depth training — the shallow drafter conditions on
full-depth computation.

**Why it matters here.** This is the one speculative-decoding result that matches our architecture rather than
importing someone else's drafter. Inkling is looped (12-12 x3 = 48 visits), and we already measured that
speculation is not free: `draft_depth = 0` because the inline drafter gave +5 % at depth 1, +3.6 % at 2,
regressed at 4, and depth 2 with continuation epochs crashed the server. But that was a *separate 0.65 GB
drafter with f16 KV pre-committed*; Floodgates drafts with the loops we already pay for.

**Experiment worth pre-registering** (owner: loom-optimized, `docs/15-KERNEL-QUEUE.md`):
- Arm A stock, arm B Floodgates-style LoRA mask-token drafting at the existing `draft_depth` knob.
- Measure on the **APU first**, not the card: at 127K the APU does 7.06 tok/s decode, so a per-step win is worth
  4x more there in wall-clock terms, and the APU is the machine we can iterate on without a production window.
- Pre-register: acceptance must beat +5 % (the recorded inline-drafter result) on ≥16 adjacent pairs, and the
  depth-2-plus-continuation crash must not reproduce. A loss is a result; it closes the lane.

---

## 2. Fast 4-bit KV-Cache Decoding on Hopper — arXiv:2611.30027 (2026-11-23, verified)

**Claims.** 4-bit KV reads half the bytes of FP8 yet vLLM's NVFP4 path reaches only **10-20 %** of memory
bandwidth and is up to 1.7x slower than FP8, because the values must be decoded in software (no FP4 hardware,
little issue capacity per byte). NVBit shows 2-6x the issue budget per byte, with load/decode/MMA serialized.
Their kernel reaches **67-75 %** of peak, 1.12-1.49x faster than XQA and FA-4 FP8, with an accuracy recipe of
**K mean removal and rotation, 4 BF16 sink tokens, BF16 layer 0**.

**Why it matters here.** This is the same failure mode we measured today from the opposite direction: on
gfx1151 the e4m3 read path substitutes bit manipulation for `v_cvt_pk_f32_fp8_e32`, and at 127K an f16-KV build
beat it 9.22 to 7.06 tok/s *while moving twice the bytes*. Their diagnosis — software decode bounded by
instruction issue, not bandwidth — is the general statement of our APU result, and their remedies are
actionable:
- **K mean removal + rotation**: our offline study already measured rotation buying 32 % (heavy tail) to 53 %
  (rogue channels) on int8, so this corroborates rather than adds.
- **BF16 layer 0 / BF16 sink tokens**: mixed precision by layer, which we had listed but never tested. Cheap
  and worth a row in the next KL gate.

**Owner**: loom-optimized KV lane. Quote it as independent corroboration in `docs/STRIX-HALO-DEPLOY.md`.

---

## 3. One Million Tokens in 20GB: 2-Bit SRFT KV for Inkling-2-Mini — arXiv:2611.29092 (2026-11-21, verified)

**Claims.** On a 32 GB M6 Mac mini, the **26.4B looped MoE Inkling-2-Mini (48 logical visits, 1M native
context)** exhausts memory by 64K tokens in stock oMLX. Three structural properties (bounded sliding windows, a
1,024-token banded relative bias with an identically-zero tail, unit-RMS value normalization) plus an orthonormal
SRFT enable **calibration-free, scale-free 2.000-bit V / 2.125-bit K Lloyd-Max** compression — 2.0625 effective
bits/coordinate, **7.76x smaller than bf16** — applied to the **8 global visits' far prefix [0, N-1024)**, merged
with an exact bf16 local window and learned sink via online log-sum-exp.

**Why it matters here.** It is a paper about *our model on unified memory*, and its structural arguments match
what we know: 1,024 sliding window on 40 of 48 visits, 8 global visits, the banded bias. Two things to take:
- **The capacity math.** 7.76x on bf16 means roughly 4.1 KiB/token-equivalent against our fp8 16 KiB — the
  path to ~4x more resident context than the card's 1.8M tokens.
- **The tension, stated plainly.** Our measured APU problem is *decode cost at depth*, and our own A/B showed
  fewer bits with software decode is slower, not faster. 2-bit would add more decode work per byte. So this
  helps capacity and hurts the very quantity we are currently bottlenecked on. Any trial must measure both, and
  the order is: fix the depth cost (int8 side-arena) first, then spend the capacity headroom.

**Owner**: loom-optimized (capacity lane). Accuracy evidence is thin — the abstract reports memory and GB/s, not
KL; any adoption needs the L1/L2 ladder, not the paper's numbers.

---

## 4. Architectures and KV Replay for Depth-Recurrent Models — arXiv:2611.19446 (2026-11-14, verified)

**Claims.** Sharing attention parameters across loops does **not** share KV states, so memory grows with
recurrence depth. They train a looped Transformer with *recurrent KV replay* — only selected iterations write KV,
later iterations reuse — and find performance approaching separate-cache models. **The sharing is trained in**;
patching an inference engine to share caches would not preserve intelligence.

**Why it matters here.** This is the precise question our own arithmetic could not settle: does Inkling pay
KV per *visit* (8 x 2 KiB = 16 KiB/token at fp8) or per *layer* (4 x 2 KiB = 8 KiB)? See the correction in
`FINDINGS.md` — this paper's framing resolves it: what we measured as ~8.8 KiB/token of *retained* memory may be
the pool accounting excluding part of the planes, while the architectural charge is the visit count. Either way,
this paper names the axis (how many iterations write KV) and says it is a training property, which is exactly
the caveat any of our "share the cache" ideas needs.
**Owner**: Inkwell / architectural research, not a kernel change.

---

## 5. SentryWard: Formal Verification of Warp-Specialized GPU Kernels — arXiv:2611.33817 (2026-11-25, verified; repo `gpu-verifier/sentryward` resolves)

**Claims.** Warp-specialized kernels overlap async copies, general-core work and specialized-core work, and the
defects that survive testing are ordering defects: races, premature resource reuse, missing synchronisation,
memory safety, functional equivalence. It builds a **schedule-independent happens-before graph** over possible
execution schedules.

**Why it matters here.** LARK verifies our kernels against bounds and index statements in Loom IR; it has no
story for *ordering*. Our failure classes are not only bounds — `kernel.subgroup.shuffle` appears 471 times in the
deployed program, and the swa kernels' bounds bug produced a hang rather than a wrong answer. A happens-before
obligation class would cover a gap we currently test for rather than prove.
**Filed** as `lean-kernel/docs/03-BACKLOG.md` **V-1**. **Scoped question** (owner: lean-kernel): can a happens-before graph be expressed over
gfx1201 wavefronts and the Loom subgroup primitives we actually use, and is the resulting obligation checkable
in the L1/L2 rung? This is also candidate related work for REPORT-001's verification section.

---

## 6. Don't Just Trust Your Memory: evidence-linked memory — arXiv:2611.14320 (2026-11-10, verified)

**Claims.** Distilled agent "lessons" cause *memory-induced degradation*: an agent fails on tasks it previously
succeeded at because a lesson transfers wrongly. WikiTrace links each lesson to the evidence that produced it and
retrieves the original trajectory only when needed, reducing degradation across five benchmarks.

**Why it matters here.** Two of our own artifacts are this idea, arrived at independently: the `FINDINGS.md`
rule that a finding needs provenance before it is a finding, and the friction protocol's requirement that a
friction item be traceable to the dispatch that produced it. It also names a risk we have not instrumented —
a finding carried into the wrong project (which has happened: security framing in loom-optimized, a stale
Nemotron note).
**Owner**: pi agent infrastructure (this repo only borrows the provenance convention). Not filed in a repo we
own — the harness lives outside these trees, so this stays a note here deliberately.

---

## 7. TIMA: Test-Time Internalization for Agentic Memory — arXiv:2611.35707 (2026-11-26, verified)

**Claims.** An online-updated memory module learns from execution trajectories into compact latents; up to
50.8 % over A-Mem and 4.47-15.96 % over latent-memory baselines (Titans, MemGen).

**Why it matters here.** An alternative shape for Mnemosyne: persistent learning without a writable Engram
table, and without context growth. Not a substitute for the donor-graft programme — it is trained, and our open
question there is whether a *transplanted* table carries knowledge.
**Filed** as `engram-transplant/docs/DECISIONS.md` **D-028**, as prior art for the latent-memory control arm.

---

## 8. Securing and Auditing Long-Horizon LLM Agents — arXiv:2611.23346 (2026-11-17, verified)

**Claims.** State-transfer auditing for agent harnesses: hash-chained records, context-compaction monitoring,
persistent-memory provenance, least-privilege capabilities, transactional recovery; 240 fault-injection
trajectories, deterministic monitoring overhead in microseconds.

**Why it matters here.** REPORT-001's method section has no instrumentation story for "was the record tampered
with or merely compacted away", and our sessions run for days across hundreds of subagents. The hash-chained
record is the cheap half and would fit the friction ledger.
**Filed** in `report-001/docs/BACKLOG.md` (added 2026-12-02) as the record-intactness question. Security-adjacent
items stay out of this repo by policy.

---

## Not screened here

The mathematical claims (matrix-multiplication exponent 9/4, subexponential factoring, ETH disproof, strongly
polynomial LP) came with a repository link and no arXiv ids; the factoring claim in particular does not imply
practical RSA-breaking. Nothing in them changes a decision we are making this quarter, so they are noted and not
filed. If one of them lands as a verifiable artifact, the relevant question for us is LP/scheduling, not
cryptography.
