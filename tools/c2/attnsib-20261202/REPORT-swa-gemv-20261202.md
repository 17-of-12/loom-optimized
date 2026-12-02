# Inkling SWA kernel sibling analysis + GEMV r1 census — 20261202

Working dir: `/home/user/projects/loom-optimized/tools/c2/attnsib-20261202/`
Evidence program: `/home/user/projects/inkling/evidence/programs/llm.v0.1.2-deployed.loom`
sha256 `3210a441d1f2d2654c2295878998280a4654060f6b14c432b7c5373344723284` (verified in `stock.loom` copy).

---

## 1. SWA sibling: analysis, variant, check

### 1.1 Kernel

`g_ink_attn_split_swa` — the t==1 (decode) sibling of `g_ink_attn_split`,
launched **40.2/step** at every depth (census §4 — dc=10200 in all six arms,
D=254–256) and present at 1K context as well (1820 ms/254 = 7.17 ms/step
there vs 4.31 ms/step at 127K — the 1024-key window is context-independent,
so SWA is a *larger* share of short-context decode).
Launch: `workgroups(%tokens, 8, 32)`, 96 threads = 3 waves × 32 lanes.

Per workgroup `(tok, kh, sp)`:
- `hd = 3·kh + wave` (3 heads/wave, 24 heads total),
- reads `info[tok] = (slot, pos, live, span)`,
- `w_low = max(0, pos − 1023)`, `n_keys = pos − w_low + 1` (window is full,
  n_keys = 1024, for `pos ≥ 1023`), `s_eff = min(ceil(n_keys/32), 32)`;
- span `sp` covers keys `[sp·chunk, (sp+1)·chunk)` with
  `chunk = floor((n_keys + s_eff − 1)/s_eff)` (≤ 32) — equal split of the
  window; the **fast path is span length == 32**, else path is the partial
  tail span;
- `scf.for` over the span's keys: per-token serial streaming (32 lanes ×
  4 f16 per token for head `hd`), per-token subgroup reduce + 2 `exp` on the
  critical path;
- K/V come from the **fp16 ring arena** (2 planes × 1040 slots × 8 kh ×
  32 d × 4 × f16, 2,129,920 B per plane), addressed `rp = kp % 1040`
  (dynamic origin per token), NOT from per-1024-block linear banks.

Structurally identical to the global kernel (same per-token serial loop, same
in-loop reduce, same 2-exp chain, 0 LDS, no batching — verified line by line
against `g_ink_attn_split`). Difference: ring indexing + dynamic origin.

The prior round's V2 (LDS staging: K in one plane, V in a second, double-
buffered pages drained at one workgroup barrier) **transfers cleanly**: the
staged-load offset becomes `rp = kp % 1040` (dynamic origin applied *before*
the modulo, same expression as the inline helper) instead of a block-bank
select. No other kernel change is needed.

### 1.2 Variant

`patch_swa.py` — anchor-exact single-region patch (same style/robustness as
last round's `patch_v2.py`; selftest fails loudly on missing anchors).
CLI: `patch_swa.py <stock.loom> <out.loom> [--page=8|16] [--corrupt=SWABAD]`
(page = tokens per LDS page; corrupt = control that stages V into the K
plane). All shipped `.loom` files regenerate byte-identically from the
patcher (verified by cmp).

Design decisions (from last round, kept):
- **Page size p = 8 tokens → 4 KB total LDS** (2 planes × 8 × 32 × 4 × f16
  = 2 × 2048 B); p = 16 tokens → 8 KB. `page = (i//p) % 2`, in-page stride =
  p tokens. p8 keeps 100% occupancy; p16 is the deeper-burst variant (see
  §1.4).
- **V in a second LDS plane**: V must stay resident across the whole span
  (output accumulates over all keys of the span), so a V page cannot be
  retired; K-only double buffering leaves V single-buffered.
- **Two `scf.if` regions**: span length == 32 (fast path, staged) else
  (original inline loads). Both regions write to *distinct* loop-carried
  names and both carry an explicit `scf.yield` — the stock body's else-
  branch loop binds the same SSA names as the outer scope, so implicit yield
  is not possible and name shadowing breaks lowering.

### 1.3 Check (rocjitsu bridge, gfx1201 R9700 emulator)

`gen_swa_check.py` + `swa_check_check.py` + `run_check.sh`. 15 bridge runs
(3 cases × 5 arms), each `timeout 300`.

Inputs: deterministic polynomial fp16 ring (1040 slots × 2 planes, values in
[−0.125, 0.125)), Gaussian fp32 q/r (fixed-seed rng), `rel_bias` 1024×16;
`pm/pl/po` zero-filled (layouts are `[1]x24x256[.32.4]` — the span stride is
256 even though only 32 z-WGs launch; size from the view, otherwise the
kernel faults OOB — this cost one full-matrix re-run).
`origins[0] = 0` → origin 0, no fork. Metadata follows `g_gdn_span`
(16 B header `[count=8192, 0, 0, 0]` + 8192 uniform 9×i32 packets
`[1, 1, 0, row=0, first=0, 0, 0, 0, 0]`; the kernel windows from `pos`/
`n_keys`, the packets only assert activity and row).

Oracle: independent f32 reference of the kernel's exact ops
(per-wave 3-head softmax with `scale = 1/8`, `rel_bias[pos % 1024]`, ring
indexing; f16 round-trip on ring loads; **safe-mul** `max(0,−1e5)` on
`p·v` exactly as in-kernel).

Pre-registered gate (recorded before any run):
- stock + v2p8 + v2p16: `max|pm−ref| ≤ 1e-5`, `max|po−ref|/max|ref| ≤ 5e-3`,
  arena bytes unchanged, launched spans match oracle, unlaunched `sp ≥ s_eff`
  slots stay zero;
- `cross(stock, v2*)` `po`/`pm`/`pl` bit-identity (LDS staging must be a pure
  data-movement change);
- controls `v2bad*`: must FAIL `po` (proves the staged path actually executes)
  while staying PASS in the else-path-only case.

**Result: `VERDICT: PASS`** (full clean re-run, `run_check_full.log`,
`check_result.json`):

| case | setup | stock / v2p8 / v2p16 vs oracle | cross stock↔v2 | controls |
|---|---|---|---|---|
| A | pos=4095, n_keys=1024, 32 fast spans, ring wrap | PASS, worst pm 2.9e-6 / pl 1.5e-6 / po 3.1e-6 | **bit-identical (worst 0.0)** | FAIL as required (po_safe ≈ 1.7e3) |
| B | pos=999, n_keys=1000, 31 fast + 1 else span | PASS, worst pm 2.9e-6 / pl 1.3e-6 / po 3.2e-6 | **bit-identical** | FAIL as required (po_safe ≈ 2.0e3) |
| C | pos=32, n_keys=33, 2 else spans, 30 inactive | PASS (all 5 arms incl. controls) | bit-identical | pass (else-path only, expected) |

Conclusion: the SWA V2 is **correct and bit-identical to stock on the bridge**
for the fast path, the else path, mixed, and small-window launches.

### 1.4 Compile table (both targets)

`run_compile.sh`, 10 compiles, all green, zero spills. Numbers from the
`*_swa_*` compile reports (`residency_constraints` + entry target resources);
`subgroups/WG` = 3 for all arms (96 threads / 32). Occupancy flag: **only
the p16 variants drop below the stock cap; p8 keeps 100%.**

| target | arm | body instr | VGPR | SGPR | LDS B | max sub/SIMD | occ vs stock | limiting |
|---|---|---|---|---|---|---|---|---|
| gfx1201 | stock | 275 | 56 | 34 | 0 | 16 | 100% | max_waves |
| gfx1201 | swa_v2p8 | 594 | 64 | 58 | 4096 | 16 | **100%** | max_waves |
| gfx1201 | swa_v2badp8 | 594 | 64 | 58 | 4096 | 16 | 100% | max_waves |
| gfx1201 | swa_v2p16 | 770 | 96 | 58 | 8192 | **12** | 75% ⚠ | amdgpu.lds |
| gfx1201 | swa_v2badp16 | 770 | 96 | 58 | 8192 | **12** | 75% ⚠ | amdgpu.lds |
| gfx1151 | stock | 263 | 56 | 35 | 0 | 16 | 100% | max_waves |
| gfx1151 | swa_v2p8 | 538 | 64 | 60 | 4096 | 16 | **100%** | max_waves |
| gfx1151 | swa_v2badp8 | 538 | 64 | 60 | 4096 | 16 | 100% | max_waves |
| gfx1151 | swa_v2p16 | 673 | 96 | 60 | 8192 | **12** | 75% ⚠ | amdgpu.lds |
| gfx1151 | swa_v2badp16 | 673 | 96 | 60 | 8192 | **12** | 75% ⚠ | amdgpu.lds |

Occupancy accounting: stock is wave-capped at 100% (56 VGPR, 0 LDS);
the p8 variant (4 KB LDS, 64 VGPR) is still wave-capped at 100% — **no
occupancy loss**; the p16 variant (8 KB LDS, 96 VGPR) is LDS-capped at
64 KB / 8 KB / 3 waves = 12 subgroups/SIMD (75%). VGPR never binds (≤96;
cap for 16 waves is 256). Same story as last round's global kernel: **p8
is the occupancy-neutral variant, p16 flagged.**

---

## 2. `g_mv_q8_0_*_r1` GEMV census (decode t==1)

Launch sites in the evidence program (source-derived):

| kernel | sites | per step (f127k, D=254) | per-launch weight view | rows |
|---|---|---|---|---|
| `g_mv_q8_0_k2304_q8_r1` | 480 = 2 passes × 48 layers × 5 (q, gate, k, v, r) | dc=61200 → **240.9 ≈ 241** | q/gate 7,520,256 B; k/v 2,506,752 B; r 940,032 B | 3072 / 3072 / 1024 / 1024 / 384 |
| `g_mv_q8_0_k3072_q8_r1` | 99 = 2×48 + 3 (wo) | dc=12240 → **48.2 ≈ 48** | 7,520,256 B | 2304 (3264 B/row) |

Per-step decode traffic (48 attention layers):
- k2304: 48 × 20,994,048 B (q8_0 row = 34 B block × 72) = **1007.7 MB** (+ ~1
  pass-2 launch ≈ 2.5–7.5 MB) → **8203 µs/step** (2083.589 ms/254)
  → **≈ 123 GB/s**
- k3072: 48 × 7,520,256 B = **361.0 MB** → **2891 µs/step** (734.300 ms/254)
  → **≈ 125 GB/s**

Both kernels stream at **~123–125 GB/s = 62–83% of the part's sustainable
~150–200 GB/s** (mclk 937 MHz ≈ 94% of 8000 MT/s, per the 20261201 profile
report). They are bandwidth-bound, not latency-starved — ~2.8× the 44 GB/s of
`g_ink_attn_split`.

### 2.1 Structure (why V2 doesn't apply)

Kernel source (`g_mv_q8_0_k2304_q8_r1`, 197 lines):
- launch `workgroups(%tokens, %n, 1)`, 96 threads, `rows_per = 1` → **one
  workgroup per output row**, n WGs per launch;
- `%row_bytes = 2448`, `%block_bytes = 34`: the row is streamed **single-shot**
  across the lanes (72 × 34 B q8 blocks over 96 lanes → ≤1 block/lane, no
  streaming loop);
- per-CU in-flight ≈ (concurrent WGs) × 2448 B ≈ **24–39 KB**, with n = 3072
  WGs vs a few hundred concurrent wave slots fleet-wide → 6–10× refill depth.

Contrast with `g_ink_attn_split`: 10 waves × ~2 cache lines ≈ **2.5 KB/CU**
in-flight (the 44 GB/s ceiling is in-flight/latency), serial per-token
streaming with 16 B/token in flight.

V2 (LDS staging) buys nothing here:
- **no intra-WG reuse** — each weight byte is read exactly once per token, no
  multi-wave K sharing, no multi-token sharing (t=1);
- staging would add a global→LDS→register hop (~2× the DRAM bytes) for
  **zero DRAM-byte savings**;
- weights are already q8_0; the t16 batched siblings (`_t16_q8`) are the
  prefill/batched path and don't apply at t=1.

**Verdict: GEMV family is out of scope for the staging technique.** It already
runs at 62–83% of sustainable BW with 10× the per-CU in-flight of attention.
Any remaining decode levers are byte-reduction (further quantization /
sparsity — architectural, out of scope) or clock/thermal (noted in the 20261201
report), not latency staging.

---

## 3. Recommendation

**SWA V2 (p8, 4 KB LDS) is the next APU candidate.** The same V2
technique was measured on the APU last night on the global sibling
(`/home/user/projects/inkling/docs/APU-ATTN-V2-20261202.md`, interleaved
A/B, contended box — clean-box verdict INCONCLUSIVE, :8402 restored to
stock):

- `g_ink_attn_split`: **3495 → 1798 µs/launch (−48.6%)**, e2e
  **17.98 → 24.40 tok/s (+35.7 %)** at 127 K (3 pairs, kernel ratio
  0.513–0.517); at 10 K: 277.8 → 192.5 µs (−30.7 %), +2…+4.6 % e2e;
- quality gates passed on the V2 package (needle + arithmetic + smoke);
- sibling kernels untouched (`g_ink_attn_split_swa` 34.5 vs 34.6 µs) —
  clean single-kernel attribution.

SWA V2 brings that same measured win to the SWA path:
- 40.2 launches/step × 4313.6 µs/step = **1095.661 ms / 254 steps at 127K
  (≈ 4.31 ms/step, 4.1% of the 105.8 ms/step device total)**; APU
  measurement of the SWA variant is the next step (explicitly out of scope
  here);
- the ring's dynamic origin is the only structural addition and it is handled
  before the modulo, exactly as the inline helper does;
- cost: **4 KB LDS, 100% occupancy (no loss)** for p8 — 64 VGPR, wave-
  capped like stock; the p16 variant (8 KB LDS, 75%) is flagged and not
  recommended.

Ordering note: SWA is the #3 decode kernel (global attn 47.0 ms/step, GEMV
11.1 ms/step, SWA 4.31 ms/step at 127K). The global kernel's V2 is
bridge-checked **and APU-measured** (−48.6 % kernel time, contended); SWA is
now bridge-checked and compiled. APU measurement of the SWA variant is the
remaining step, out of scope for this task.

## 4. Census (all arms, attention + GEMV, per decode step)

From `attn-census.json` (attention, all arms) and `diff-*.json` (GEMV,
where present). D: a1k/f10k2/i127k/f127k = 254, a10k/f10k = 256.

| kernel | a1k | a10k | f10k | f10k2 | f127k | i127k | role |
|---|---|---|---|---|---|---|---|
| g_ink_attn_split | 8.03 | 7.97 | 7.97 | 8.03 | 8.03 | 8.03 | decode+prefill |
| g_ink_attn_split_swa | 40.16 | 39.84 | 39.84 | 40.16 | 40.16 | 40.16 | **decode (40/step steady state, all depths)** |
| g_ink_attn_split_swa_span | 0 | 0 | 0 | 0 | 0 | 0 | prefill-only (dc=0) |
| g_ink_attn_combine_l1 | 48.19 | 47.81 | 47.81 | 48.19 | 48.19 | 48.19 | decode+prefill |
| g_mv_q8_0_k2304_q8_r1 | — | — | 239.06 | 240.95 | 240.95 | 240.95 | decode+prefill (GEMV diff jsons only) |
| g_mv_q8_0_k3072_q8_r1 | — | — | 47.81 | 48.19 | 48.19 | 48.19 | decode+prefill |
| g16_moe_gu_nvfp4_w1_k2304_r1_listed | — | — | — | — | — | — | request-boundary (dc=0 where tracked) |

SWA device time per step (dt/D): a1k 7.17 ms, a10k 6.80 ms, f10k 7.95 ms,
f10k2 1.42 ms, f127k 4.31 ms, i127k 3.52 ms. `_span` and `_listed` variants
are not decode per-step candidates.

## Files

Pipeline: `patch_swa.py` (stock.loom → variants) → `run_compile.sh` (10
HSACOs + compile reports) → `run_check.sh` (specs + 15 bridge runs +
checker). All steps `timeout 300`, all re-runnable.

- `patch_swa.py` — SWA V2 patcher (selftest, `--page=8|16`, `--corrupt=SWABAD`
  control)
- `gen_swa_check.py` — deterministic inputs + specs (3 cases × 5 arms)
- `swa_check_check.py` — f32 oracle + pre-registered gate
- `run_compile.sh` — 10-compile matrix (5 arms × gfx1201/gfx1151)
- `run_check.sh` — 15-run bridge matrix + checker (all `timeout 300`)
- `run_check_full.log`, `check_result.json` — final PASS record
- `swa_v2p8.loom` / `swa_v2p16.loom` / `swa_v2badp8.loom` / `swa_v2badp16.loom`
  (+ compiled `*_swa_{gfx1151,gfx1201}.report.json` × 10)
- `work-check/<case>-<arm>/` — inputs, specs, bridge logs, outputs
- `stock.loom` — copy of the evidence program (sha256 verified, evidence untouched)
