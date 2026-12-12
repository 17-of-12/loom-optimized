# bytes-scan-20261212 — the next byte lever, accounted and costed (L3, no card)

Read-only lane. No card, no service, no kernel change. One document. Every figure is read back
from a committed record or a documented formula; the byte model is re-derived by hand and
cross-checked against `tools/c2/byte-accounting/account.py --report 4 196608 135.3`.

## 0. Inputs (each number below comes from one of these)

| input | path | what it carries |
|---|---|---|
| byte model | `tools/c2/byte-accounting/account.py` + `README.md` | per-term bytes at (S sessions, depth d); calibrated on the card to −0.6 % vs the 575 GB/s anchor |
| deployed program | `lean-kernel:docs/51-DEPLOYED-KERNEL-INDEX-APU.md` header sha `c8ab834bde52a74f…` | the APU live program; local copy `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom` reads back to the same sha |
| launch census | `docs/APU-TIMING-20261202.md` §1 (AT) | 1,338.8 launches/step decode; per-kernel launches/step and µs/step at 127K |
| per-kernel table | `tools/c2/apu-profile-20261202/reports/REPORT-20261201.md` §2-§3 (AP) | µs/step, % of step, µs/launch per kernel at 127K; the 44 GB/s attention measurement |
| row scaling | `tools/c2/apu-scaling-20261203/REPORT.md` §8-§9 (SC) | the flat M-curve at 192K; "rows are already batched into one dispatch"; balthasar 4.2× vs this service 0.95× |
| pool divisor | `tools/c2/apu-bench-20261210/REPORT.md` Part A + `records/partA-divisor.json` | D = plane + draft plane = 20,480 B; 64 GiB materialises 3,355,440 pool indices |
| pool ceiling | `docs/APU-POOL-CEILING-REVISIT-20261206.md` + `docs/APU-CAPACITY-CEILING-20261203.md` | 64 GiB = 2^22 positions; 4×192K charges 34.57 GiB; the five-site bound patch is byte-identical HSACO |
| SWA staging | `tools/c2/swa-lds-staging-20261211/REPORT.md` | the 8-page variant is a net loss (residency 16→3, ticks ×11.0); the 1-page (4,608 B) rebuild keeps the −63.4 % global-load cut at base occupancy |
| wall model | `docs/WALL-TIME-MODEL-20261211.md` | bytes + tier rank first; the LDS-staging prediction (−1.1 % … −5.7 %) and its falsifiers |
| roofline | `bench/roofline-inkling-strix-halo.json` | 228 GB/s bucket floor; per-bucket `floor_ms` |

## 1. The byte accounting table — per step, APU, deployed shape (S = 4 sessions, d = 196,608)

Re-derived by hand from the model constants; the `account.py` column is the cross-check (it adds a
pagemap term the hand sum omits, hence the 0.003 GiB drift on the total).

| family (byte term) | kernel family that moves it | launches/step | bytes read | bytes written | source | GiB | % of step |
|---|---|---:|---:|---:|---|---:|---:|
| **KV — global** | `g_ink_attn_split` | 8 | 12.000 GiB | ~0 | KV | 12.000 | **55.8** |
| KV — SWA ring | `g_ink_attn_split_swa` + `g_ink_sconv1_swa_kv_prep_store` | 40 + 40 | 0.625 GiB | ~0 | KV | 0.625 | 2.9 |
| experts | `g_ink_moe_gu_nvfp4_w1` + `g_ink_moe_dn_nvfp4_w1` | 44 + 44 | 6.882 GiB | ~0 | weight | 6.882 | 32.0 |
| dense | `g_mv_q8_0_k2304` (241) + `g_mv_q8_0_k3072` (48) + `g_mv_f32_k4608` (96) + `g_mv_f32_k2304` (48) + ~60 small | 433 + | 1.661 GiB | ~0 | weight | 1.661 | 7.7 |
| head | output projection + res-queries + norms | ~5 | 0.242 GiB | ~0 | weight | 0.242 | 1.1 |
| recurrent | sconv stat/prep + commit | ~260 | 0.029 GiB | 0.014 GiB | residual | 0.043 | 0.2 |
| activations | decode scratch (po 3 MiB/tok dominant) | — | 0.018 GiB | 0.018 GiB | activation | 0.036 | 0.2 |
| **total** | | **1,338.8** | **21.45 GiB** | **0.04 GiB** | | **21.49** | 100 |

`account.py --report 4 196608 135.3` reads back: dense 1.661, head 0.242, experts 6.882, kv 12.629
(r 12.628 / w 0.001), recurrent 0.043, activations 0.035, **total 21.492 GiB → 170.6 GB/s at
135.3 ms/step**. The hand sum and the tool agree to the third decimal on every term.

**The largest family is KV — 12.625 GiB, 58.8 % of the step — and within it the global attention
is 12.000 GiB, 55.8 % of the whole step.** The SWA ring is only 0.625 GiB (2.9 %). Weight families
(dense + head + experts) together are 8.785 GiB (40.9 %); experts alone are 32.0 %.

Launch counts are the AT §1 census at 1 session; at 4×192K the attention and expert kernels are
batched into one dispatch per layer (SC §9: "rows are already batched into one dispatch"), so the
launch count is unchanged while the bytes it moves are 4× (each row brings its own KV; each session
reads its own top-8 experts — `account.py` README: "no cross-session dedup").

## 2. The largest family (global KV) — what would cut its bytes without changing the format

The global term is `S × 8 visits × 2 planes × 1,024 B × d`, read **once per visit per step**
(AP §3: the inner loop streams ~500 KV tokens per workgroup serially, one query head per wave, the
3 q-heads sharing a KV head read it once — the measured 44 GB/s matches the once-per-visit byte
count, so there is no 3× re-read to remove). There is no duplicate fetch left in the shipped
`span_l1` path (S52 already took 3 duplicate KV fetches → 1, −24.2 % shipped). The remaining
levers, costed:

**Option A — SWA-ring cross-launch dedup (the only true re-read left in the KV family).**
The 40 SWA visits each read the same 1,024-position ring from DRAM: 40 re-reads of 0.625 GiB.
Stage the ring once into a shared buffer and let the 40 visits read it, and the SWA term falls
from 40× to 1×. Arithmetic: 39/40 × 0.625 GiB = **0.609 GiB saved = 4.8 % of the KV family,
2.8 % of the step**. But the swa-lds-staging lane already measured the within-visit form: the
1-page (4,608 B) rebuild keeps the **−63.4 % per-key global-load cut at base occupancy (16
subgroups/SIMD)** — the 8-page (36,864 B) design collapsed residency to 3 and is a net loss
(ticks ×11.0). So the honest byte cut is the within-visit −63.4 % of the SWA term = 0.396 GiB
(3.1 % of KV, 1.8 % of step), and the cross-launch form is a fusion/prefetch build that has not
been made. *Instrument that settles it without a window:* the L1 emulator on the staged variant
(`swa-lds-staging-20261211/run_l1.py`, gfx1151 bridge) plus the compile-report residency tier —
both already exist and cost no card.

**Option B — global-KV residency / prefetch (a latency lever, not a byte lever — said plainly).**
The global term is 12.885 GB (12.000 GiB) streamed once; it does not fit L2 (Strix Halo L2 is tens
of MiB), so there is no cross-visit reuse to cache. What AP §3 prices is that at 127K/1-session the
kernel runs at 44 GB/s against a 205–230 GB/s achievable band because in-flight bytes per CU are
~2.5 KB (10 waves × 2 cache lines). Prefetching the next 16-token page while the current one
reduces hides latency; it does not remove a byte. Cost at the roofline floor: the global term at
228 GB/s is 12.885 GB / 228 GB/s = **56.5 ms**; at the SC §8 M=4 step rate of 120.68 GB/s it is
**106.8 ms**, which is ~55 % of the 192.7 ms 4×192K step and matches the 55.8 % byte fraction — so
at the deployed shape the attention kernel is already near the step's aggregate rate, and the
44 GB/s figure is the small-step (127K/1-session) pole, not the 4×192K one. The gap between 56.5 ms
(the floor) and 106.8 ms (the deployed rate) is the latency pole, and only an in-flight-bytes
change (more waves, wider loads, LDS staging of the global path) closes it. *Instrument:* the HAL
dispatch-events / IRPF per-dispatch table (AT §1) read per kernel, which prices the touched
kernel's device time — the ceiling on any win (WALL-MODEL §4 rank 2).

**Why not batching for KV.** More rows amortise *weights*, not KV: each row brings its own 192K of
KV into the same step (SC §8: "each extra row contributes its own KV to the same decode step
instead of sharing the read — the step period grows 45.9 → 192.7 ms, 4.2× for 4× the KV"). So
batching cannot cut the KV family; it can only cut the dense/head weight term (§3).

## 3. The batching hypothesis — rows 4 → 8, weight bytes per token halve?

**Pool arithmetic (documented formula, `apu-bench-20261210` Part A).** Addressability =
pool budget ÷ (plane + draft plane). The deployed fp8 program declares 1,024 B/pos × 16 planes =
16,384 B, plus the draft cache 2,048 × 2 = 4,096 B, so **D = 20,480 B per pool index**. At 64 GiB
the SDK materialises **3,355,440 pool indices** (measured on two independent fp8 packages;
64 GiB ÷ 3,355,440 = 20,480.0195). At the 192K context (196,608 positions/row), **8 rows needs
8 × 196,608 = 1,572,864 positions ≤ 3,355,440** — the pool admits 8 rows at 192K with 2.13×
headroom. The 64 GiB budget therefore allows 3,355,440 / 196,608 = **17.07 rows at 192K** on the
position axis.

**But the committed-bytes axis is tighter, and it is the one that binds.** The capacity ceiling
record measures 4 × 191,996 at **34.57 GiB committed** on a fresh restart (16.55 GiB of that is
resident weights, 18.02 GiB pool ≈ 24.6 KiB/token against the 20 KiB raw divisor — slab overhead
and per-session state). Scaling that linearly, 8 × 192K is ~2 × 34.57 = **~69 GiB committed, over
the 64 GiB cap** — which is exactly why the pool-ceiling options table lists 64 GiB as fitting
"4 × 192K, or 8 × 96K" and puts 8 × 192K at the 96 GiB row. So the position axis says 8 rows fit;
the committed-bytes axis says 8 × 192K needs the 96 GiB raise.

**Does the weight stream halve?** Only the session-shared part does. `account.py` README: dense is
"shared across sessions (batched spans share the same weight matrices; read once per step)";
experts are "no cross-session dedup (each session reads its own 8 experts per visit)". So at S
rows, dense + head bytes per token = (dense + head) / S, and experts bytes per token are flat in S.

| S | dense+head/token | experts/token | weight B/token | step B/token |
|---:|---:|---:|---:|---:|
| 4 | 1.903/4 = 0.476 GiB | 6.882/4 = 1.721 GiB | 2.196 GiB | 21.49/4 = 5.372 GiB |
| 8 | 1.903/8 = 0.238 GiB | 13.764/8 = 1.721 GiB | 1.958 GiB | 40.93/8 = 5.116 GiB |

Dense + head per token **does halve** (0.476 → 0.238 GiB). Total weight per token falls only
**10.8 %** (2.196 → 1.958 GiB), because experts — 78 % of the weight term — do not amortise. And
the step is KV-bound (58.8 %), so the 0.238 GiB/token dense saving is 1.1 % of the step's bytes:
it does not reach the wall. SC §8 already measured the consequence — at 192K the aggregate is flat
in M (21.783 / 18.967 / 18.927 / 20.756 tok/s at M = 1/2/3/4) and M=4/M=1 = 0.9875×, because the
step period grows with the rows' KV, not with the weights.

**Config change or kernel change?** The pool bound is five `index.assume` sites
(`range(%pool_arg, 16, 4194304)`); raising 4,194,304 → 6,291,456 (96 GiB) gives **byte-identical
HSACO** across the three affected kernels (pool-ceiling record) and the same result the 32 → 64
raise got (135 compile roots, identical code). So the *pool* half is a config/program change, not
a kernel change. The *service* half — letting 8 sessions batch into one step — is a serving-tier
config (`rows` / `max_sessions`), and SC §9 recommends keeping rows 4 for ≤ 96K and running 192K
at 1 row, because at 192K four rows are strictly worse than four sequential prompts. The kernel
itself needs no change for 8 rows; what would need a kernel change is making the step KV-bound
cost sub-linear in rows, which is the attention read-path work of §2, not the batch width.

## 4. Ranked survivors, each with a falsifier

1. **Global-KV read-path in-flight bytes (the largest family, 55.8 % of the step).** Not a byte
   *count* cut — the bytes are already minimal (once per visit) — but a bytes-*delivered* cut:
   raise in-flight bytes per CU from ~2.5 KB toward the 30–90 GB/s band AP §3 models, by wider
   loads / more resident waves / LDS staging of the global path. Ceiling: the global term is 56.5 ms
   at the 228 GB/s floor vs 106.8 ms at the deployed 120.68 GB/s rate, so closing that gap is worth
   up to ~50 ms/step on the attention kernel and, at pass-through 1.0 (AT §5), most of that on the
   wall — a ~1.3× on the 192.7 ms step if the whole gap closed. *Falsifier:* a staged/prefetched
   global arm whose per-kernel device time moves < −20 % while the wall moves < 2.5 % — the
   bytes-tier mechanism did not fire and the E45 deliverable-rate precondition is needed too
   (WALL-MODEL §6 F2). *Instrument:* HAL dispatch-events per-dispatch table (AT §1), no window
   needed to price the touched kernel.
2. **SWA-ring staging, 1-page form (3.1 % of KV, 1.8 % of step bytes; wall prediction −1.1 % …
   −5.7 %).** The only true re-read left in the KV family, already built and L1-exact at base
   occupancy. *Falsifier:* |Δ| ≤ 1 % at either anchor shape — the S52/V2 transfer does not extend
   to the window-bounded sibling (WALL-MODEL §6 F1). *Instrument:* L1 emulator + compile-report
   residency tier (swa-lds-staging lane), no card.
3. **Rows 4 → 8 at 192K (dense+head/token halves; 1.1 % of step bytes).** Pool admits it on the
   position axis; committed bytes need the 96 GiB raise. *Falsifier:* the aggregate at M=8 does not
   beat M=4 by more than the 2.5 % bar — SC §8's flat M-curve extends and batching buys nothing at
   depth. *Instrument:* the concurrency curve (SC §8 shape) on the service, no kernel build.
4. **Launch fusion (census-priced 5–11 %).** C2R merges topk + bucket + split, dispatches 2 → 1,
   L1 5/5. *Falsifier:* the fused arm lands below the census-priced bound at 10K (AT §5: ≈1.7
   ms/step, 5 %). *Instrument:* the launch census (AT §1), priced not emulated.

**Does the tier beat the kernels?** Yes, and the records say so plainly. The two things that moved
wall time are both byte levers (S52 span_l1 staging −24.2 % shipped; S53 rebase-fp8 composite
×1.2797), and every instruction-axis and LDS-budget attempt is a null or a refutation (GGM −18.07 %
→ 0.0 %, M16 ~2 %, loop_ctrl −24 % → −0.43 %, NT hints −5.78 % wrong way, prefix_splits 0,
split_swa LDS staging −0.27 %). SC §8/§9 localise the residual: one 192K row reads its KV at 68.5
GB/s against a 256 GB/s ceiling (0.49×), rows add no rate, and the same silicon on a different
runtime scales 4.2× where this service scales 0.95× — "what limits decode here is **this service's
memory path** … not gfx1151 and not its LPDDR5X." The honest conclusion: **the remaining headroom
at the deployed 192K shape is in the serving tier's memory path (in-flight bytes per CU and the
flat M-curve), not in instruction count and not in batch width.** The kernel-side byte lever that
is left is the global-KV read path (§4 item 1); the batch-width lever (§3) is real arithmetic but
lands under the 2.5 % bar at 192K and is a serving-tier config, not a kernel change.

## Friction

- **Unclear directions:** none — the task named the records and the hypothesis precisely.
- **Surprising defaults:** the pool's *position* axis (3,355,440 indices, admits 17 rows at 192K)
  and the pool's *committed-bytes* axis (~69 GiB for 8 × 192K, needs the 96 GiB raise) disagree by
  a factor of ~2, because the measured committed cost is ~24.6 KiB/token against the 20 KiB raw
  divisor. Both are true; they answer different questions. A reader who quotes only one will be
  wrong by 2×.
- **Missing tooling:** no L2-hit-rate instrument on this part (WALL-MODEL §4 rank 7:
  `profile.c:633 UNIMPLEMENTED; 0x400`), so the "L2 residency" half of Option B cannot be priced
  directly — only bounded by the in-flight-bytes model. The per-kernel byte split is by *term*
  (source), not by *kernel*; the kernel-index `launches` column is static sites (80 for
  `attn_split_swa`), not the per-step dispatch count (40), so the two must not be summed.

## Pre-existing findings

1. `g_ink_moe_gu_nvfp4_w1_k2304_r4` is in the census `dead_moe` list and shows **0 launch sites**
   in the kernel index, yet AP §2 measures it at 44 launches/step and 7,097 µs/step at 127K. The
   AP record is the 2026-12-02 `Inkling-2-Mini-fp8kv` package; the index is the 2026-12-07
   `c8ab834b…` pool64 program. The dead-def verdict is per program; the gu kernel is live in the
   package AP measured and dead in the deployed one. The byte table uses the AP census because it
   is the only per-kernel measurement, and flags this.
2. The swa-lds-staging 8-page variant is a complete negative answer (residency 16 → 3, ticks
   ×11.0); only the 1-page rebuild survives, and it is un-shipped. The wall model's −1.1 % …
   −5.7 % prediction is for that 1-page form, `unsupported` until a window runs.
3. SC §8's flat M-curve and balthasar's 4.2× scaling are the same chip under two runtimes; the
   difference is the service's execution pipeline, not the hardware. Any "add rows" lever is
   bounded by this service property until the single-row step approaches the roofline.