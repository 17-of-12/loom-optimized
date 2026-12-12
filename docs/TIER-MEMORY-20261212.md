---
status: reference
owner: tier-memory-20261212
---

# TIER-MEMORY-20261212 — the serving tier is the suspect: 68.5 GB/s of a 256 GB/s ceiling

L3 scoping, ~4 h, **no card**. Every figure is read back from a committed record and cited `file:line`; where the brief and a
record disagree the record wins. The one number I produced myself is the deployed program's static kernel facts (§1c),
compiled read-only off `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom` (sha256 `c8ab834b…e8d6e3`, the live APU
program) with `loom-compile 0.3.0 --target=amdgpu:gfx1151`.

**The evidence being explained** (`tools/c2/bytes-scan-20261212/REPORT.md`, `docs/WALL-TIME-MODEL-20261211.md`): global KV
attention is **55.8 %** of the step's bytes (12.000 GiB of 21.45 GiB at 4 × 196,608; experts 32.0 %, dense 7.7 %). One 192K
row reads KV at **68.52 GB/s** of a 256 GB/s ceiling — 0.49× (SC §8, round E1M1). Adding rows does not raise the rate:
aggregate is flat in M (21.783 / 18.967 / 18.927 / 20.756 tok/s at M = 1/2/3/4) and **M=4 / M=1 = 0.9875×** (bytes-scan
REPORT:126). The same chip scales **4.2× on balthasar vs 0.95× here** (same silicon, two runtimes;
STRIX-HALO-BALTHASAR.md:130, bytes-scan REPORT:171). That is the crux: the hardware can do it and the service is not
extracting it.

## 1. Decomposition — five named candidate causes

**(a) Access pattern (stride / coalescing / page locality).** The KV addresser (`@g_kv_offset8`, attnv2 `llm.loom:37-61`)
reads the page map **once per 16-position page**, then positions walk `%ko_base + j*1024`. Each request is 32 lanes × 4 B =
**one aligned 128 B line, 4/4 sectors used, fully coalesced**, stride 1,024 B (readpath FINDINGS.md). *Implication:* no bytes
wasted (requested = unique), so (a) is **not a byte-count problem** — but each request is only 128 B because the 1,024 B row
is split across **8 `kh` sibling workgroups**; request granularity is 128 B, not 1,024 B. *Falsifier:* an ISA
sector-utilization count showing waste (done — none), or a widened-load arm whose device time moves < −20 % at unchanged
bytes.

**(b) L2 residency.** The APU's L2 is **16 MiB** (`apu-splitk-20261210/records/fill-census.json:102`; bytes-scan REPORT:74
"tens of MiB"). The **94 %-L2-served figure is an experts' figure, not a KV figure**: a gu dispatch at t=4 moves 95.5 MB of
expert weights in ~25 µs = 3.8 TB/s, ~94 % served from L2. Expert weights are re-read across a dispatch's tiles so the hot
part fits L2; the global KV term is 12.000 GiB **streamed once**, does not fit 16 MiB, and has no cross-visit reuse
(bytes-scan REPORT:74-75). *Implication:* the 94 % figure **does not transfer** — KV misses L2 by construction, so (b)
predicts 68.5 GB/s is a DRAM-rate figure, not a cache artifact. *Falsifier:* an L2 hit-rate measurement on the KV loads
showing a high hit rate. **Instrument unimplemented** (WALL-MODEL §4 rank 7: `profile.c:633 UNIMPLEMENTED; 0x400`) — (b)
cannot be priced directly, only bounded by the in-flight-bytes model.

**(c) Occupancy / in-flight bytes — the MLP pole (the crux).** AP §3 (`apu-profile-20261202/reports/REPORT-20261201.md`)
measures the attention split kernel at **44 GB/s** (fp8 B arm) / 94 GB/s (best) at 127K against a 150-200 GB/s sustainable
band — attention runs at 20-30 % of achievable BW. ~500 KV tokens per WG streamed **serially** through a per-token load →
`extf` → `dotf` → `subgroup.reduce` → softmax chain; no double-buffering, no LDS staging; 56 VGPR / 0 LDS → 10 waves/CU = max
occupancy. AP §3: **"Occupancy cannot help: in-flight bytes per CU ≈ 10 waves × ~2 cache lines ≈ 2.5 KB → BW ≈
in-flight/latency ≈ 30-90 GB/s. Matches the 44 GB/s measured."** SPAN_L1.md §10 (4-row `span_l1`): MLP cap = **1 per wave** (8
`vmcnt(0)` drains), ≤640 resident waves = **80 KiB in flight**, 65 GB/s at 80 KiB ⇒ ~1.2 µs per request; at 300-400 ns latency
the same code gives ~200+ GB/s. *Implication:* the gap is **latency × MLP, not bandwidth**; occupancy is already at max (10-16
sg/SIMD), the lever is in-flight bytes per wave, not more waves. *Falsifier:* a staged / prefetched / widened arm that raises
in-flight bytes and moves the kernel's device time ≥ −20 %. The lever is proven to fire twice: V2 LDS staging **−48.6 % kernel
at 127K** (AT §5), S52 LDS staging **−24.2 % wall at 192K** (WALL-MODEL §2); if a new arm does not fire, the E45
deliverable-rate precondition is not met.

**(d) Dispatch path (per-launch overhead).** **1,338.8 launches/step** decode, identical at 1K/10K/127K (AT §1). Per-launch
**host** cost is structurally zero: one Loom command, one reusable HAL command buffer, one non-blocking
`iree_hal_queue_execute`, one host wait per step (AT §0; `docs/APU-SUBMISSION-20261202.md`); all ~1,339 dispatches ride as
blocks in one AQL submission packet (AT §0). Removable launch cost (fusion) is **≈6.8 ms/step at 1K (11 %), ≈1.7 ms at 10K (5
%)** (AT §5) — ~1 % of the ~190 ms 192K step. Device-side Δ = CU-sum − wall is span overlap, not a per-launch penalty (AT §0
correction). *Implication:* **(d) is refuted** — 1,339 × ~2.5 µs dense-burst ≈ 3.3 ms on a ~190 ms step ≈ 1.7 %. *Falsifier:*
the fused arm landing below the census-priced bound (AT §5); already priced, no window.

**(e) Pool backing (elastic pages / page-table walk / TLB).** The pool is 64 GiB (4,194,304 positions × 16,384 B), an
`index.assume` bound (`range(%pool_arg, 16, 4194304)`, five sites), GTT-backed on a 124.5 GiB GTT (APU-POOL-CEILING-REVISIT).
D = 20,480 B per pool index (16,384 KV + 4,096 draft; bytes-scan REPORT:97); the 1 MiB page map is read once per 16 positions
— amortized. *Implication:* the page-table walk is amortized once per 16 positions, not per access; but the **TLB / page-walk
cost per 128 B access is unmeasured**. If the GTT-backed pool walks a page table (or misses TLB) per line, that adds latency
to every KV load and compounds the MLP pole. *Falsifier:* a strided 128 B load microbench over the GTT-backed pool vs a pinned
buffer, or a TLB-miss counter on the KV loads; no instrument exists for this on the part.

## 2. Ranking — (predicted gain) × (evidence in hand) / (cost of measurement)

| rank | candidate | predicted gain | evidence in hand | cost | verdict |
|---|---|---|---|---|---|
| 1 | **(c)** in-flight bytes / MLP | 2-3× on the attention kernel; ~50 ms/step on the 192K step | **high** — AP §3 model + SPAN_L1 §10 + V2/S52 prove the lever fires | the per-dispatch trace (sibling lane tonight) prices the touched kernel with **no window**; a staged arm needs one | **top** |
| 2 | **(a)** request width / access pattern | 1.96× issue efficiency (arm C), coupled to (c)'s occupancy trade | **high** — arm C built + L1-proved, not windowed | one window | second |
| 3 | **(e)** pool backing / TLB | unclear; compounds (c) if a walk per access | **low** — no instrument | a microbench or TLB counter | unmeasured |
| 4 | **(d)** dispatch path | ~1-2 % of the step | **high** — AT §1/§5 priced | none (priced) | **refuted** |
| 5 | **(b)** L2 residency | ~0 for KV (no reuse) | **high** — bytes-scan:74-75 + splitk record | an L2 hit-rate instrument (missing) | **dead end** |

(a) and (c) are one family — the global-KV read path — and (a) "pays only once H1/H2 fixed the in-flight budget" (readpath
FINDINGS H3); ranked separately because (c) is decided by the trace and (a) needs its own window.

## 3. Experiment plans — the top two

**Plan 1 — is the span kernel latency-bound? (per-dispatch trace, sibling lane tonight).** *Window:* the sibling lane's HAL
dispatch-events trace on the **deployed** program (`c8ab834b…`), 4 × 196,608 decode, no new build. *Arms:* none — observation,
not A/B. *Instrument:* the per-dispatch table (AT §1 shape). *Fields that decide it:* (i) the **per-dispatch device time
`dt`** of the global-attention span kernels (`g_ink_attn_split_span_q1/_q2/_q4`, the launched family at t=4 —
`llm.loom:69547-69553`; `span_l1` renamed to `q1`, deployed `q1` carries **0 LDS** — my compile + the attr lane confirm); (ii)
the **KV bytes per dispatch** (rows × ctx × 16,384 B ÷ 8 full-attention slots); (iii) the **rate = bytes/dt held across row
counts** (1 vs 4). *Decision rule:* if the rate is **constant across rows** (~65-91 GB/s) the kernel is latency-bound per wave
— (c) confirmed, go to Plan 2; if the rate **rises with rows** the kernel is bandwidth-bound and the flat M-curve is a service
execution-pipeline property, not a kernel one. The trace cannot say *which* MLP fix to apply (wait counters are static, not
trace fields).

**Plan 2 — does raising in-flight bytes fire the bytes tier? (one card window).** *Window:* `apu-tiermem-inflight-20261212`,
pre-registered before the first request (trap 20). *Arms:* A = deployed `q1` (control, 0 LDS); B = S52-style LDS staging
grafted onto `q1` (4,096 B, wave-0 stages the page, the other two waves read through LDS — the shape that won −24.2 % on
`span_l1`); C = arm C's widened f32-in-LDS form (16,384 B, 6 sg/SIMD — already built, sha256 `324f90c7…`, L1-bitwise vs B).
*Instrument:* HAL dispatch-events per-dispatch `dt` for the touched kernel, plus the paired wall. *Decision rule:* the
bytes-tier mechanism fired iff B's (or C's) **per-kernel device time moves ≥ −20 %** while the wall moves ≥ 2.5 %; if the
kernel moves ≥ −20 % but the wall < 2.5 %, the E45 deliverable-rate precondition fails and the win does not pass through
(WALL-MODEL §6 F2). Kill rule:
|Δ| ≤ 2.3 % on every instruction-axis arm seen at this shape (GGM/M16/LCP) means the axis is dead.
*Equivalence:* L1 emulator pair per arm (the S52/V2 arms were L1-bitwise); state what is proved (IR semantics) and what is not
(gfx1151 codegen — the bridge runs gfx1201).

## 4. Kernel problem or serving-tier problem — plainly

**It is a kernel read-path problem that the serving tier exposes but does not cause.** The global-attention KV stream is
memory-**latency**-bound at ~2.5 KB in-flight per CU (AP §3), capping the rate at 65-91 GB/s regardless of rows. The serving
tier's **dispatch path is exonerated** — per-launch host cost is structurally zero and removable launch cost is ~1-2 % of the
step (AT §0/§5); it is implicated only in the **flat M-curve** (rows do not overlap to saturation), which balthasar's 4.2× on
the same silicon shows is a service execution-pipeline property, not a hardware limit. The **hardware is exonerated** by
balthasar. The deployed program also **dropped the one lever that fixes the read path**: the S52/V2 LDS-staging arm is not in
the deployed `q1` (0 LDS), so the −24.2 % / −48.6 % win is not live on strix-play.

## 5. What the evidence cannot yet say

1. **The exact M=4 / M=1 rate ratio.** The brief and bytes-scan REPORT:126 give 0.9875×, but the tok/s
they quote (21.783 → 20.756) give 0.953 (= SC's η(4)); both say "flat in M", the precise ratio is unreconciled in the records.
2. **Whether the deployed `q1/q2/q4` overlap the rows' KV reads.** The grid (spans, 8, 64) has no token
dimension; `%tok_0` is taken inside the body (`llm.loom:45369-45372`) and all three variants launch concurrently at t=4.
Whether that overlaps or serializes is what Plan 1 decides — no record states it.
3. **Three unmeasured quantities, no instrument on the part:** the TLB / page-walk cost per KV access
(candidate e); the L2 hit rate of the KV loads (candidate b, `profile.c:633 UNIMPLEMENTED; 0x400`); and whether arm C's 1.96×
issue win survives its occupancy drop (100 % → 37 %).
4. **The balthasar-vs-card comparison is not same-conditions.** Balthasar is at ~127K with a 7.06 tok/s
single session; the card's 19-22 tok/s is at 192K. The 4.2× vs 0.95× crux localises the gap to the runtime but does not price
it.

## Friction

- **Unclear directions:** the brief's "94 %-L2-served figure measured for experts" exists
(`apu-splitk-20261210`) but is an experts'-weights figure over a 16 MiB L2, not a KV figure; the phrasing invites reading it
as a KV datum. Named in §1b.
- **Surprising defaults:** the deployed attention family is `q1/q2/q4`, **not** `span_l1` (`l1` renamed
to `q1`); a task naming `span_l1` and pointing at `c8ab834b…` resolves to a kernel not in that program. The deployed `q1` also
carries **0 LDS** — the S52 staging arm is not in the deployed program.
- **Missing tooling:** no L2-hit-rate instrument (`profile.c:633 UNIMPLEMENTED`); no TLB / page-walk
counter; no per-kernel hash tool for the deployed combined object (`roc-obj-extract` rejects it).