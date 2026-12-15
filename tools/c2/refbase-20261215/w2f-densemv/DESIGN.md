# W2-F — the dense/mv fusion: what `gemv_attn_group` actually buys, and what it would buy us

Lane: W2-F (deepseek-flash), 2026-12-15. Writes confined to
`tools/c2/refbase-20261215/w2f-densemv/`. No card, no service, no casper write.
Both program trees cited by `file:line`; every number below is either recomputed from a capture by a
script in this directory (`[measured]`) or derived by arithmetic from a measured number (`[inferred]`).

## 0. Verdict first

The task framing was "the reference's 2.8 ms/step advantage". **That 2.8 ms does not exist as a dense
GEMV advantage, and the fusion is not where it would live if it did.** Three findings, in order of
importance:

1. **The 2.8 ms is a bucketing artifact.** `4.336 − 1.557 = 2.78 ms` compares *our* dense/mv family
   against a reference bucket that *excludes* the reference's attention-input GEMV: the H1 family map
   books `inkling_gemv_attn_group` (48 launches, **2.146 ms**) under **attention**, while our
   equivalent work (q/rel/gate/k/v, 240 launches, **2.1459 ms**) is booked under **dense/mv** by
   `casper-profwin-20261214/analyze.py:10`. Matching functions instead of bucket names (§4) puts the
   reference at 5.079 ms and us at 5.033 ms of GEMV work for the same step — a 1 % difference, not
   2.78 ms. `[measured]`
2. **The fusion itself is worth ≈0 on device time.** The reference's one launch and our five launches
   cost the same per visit: **44.71 µs** each (`inkling_gemv_attn_group` 48 × 44.71 µs vs our
   `g_mv_q8_0_k2304_t4_q8_r1` 240 calls totalling 2.1459 ms ⇒ 44.71 µs per 5-launch visit). Both run
   at ~470 GB/s of a 640–643 GB/s card, i.e. both are at the weight-bandwidth wall where a launch
   cannot be "fused" into being faster. `[measured]`
3. **What the fusion *is* worth on our side: −256 launches/step and ≈0.2 ms/step (~1 %).** The win is
   the four fewer inter-dispatch gaps per visit (≈0.13 ms/step at the measured 680 ns median gap) plus
   the near-free absorption of the three tiny bf16 projections, which we currently pay 3.52 µs each
   for (1 launch of 24 workgroups — 37 % of the card — reading 0.11 MB): 0.2255 ms/step measured,
   ≈0.02 ms inside the group grid, net ≈0.21 ms. `[measured cost, inferred net]`

Consequence for the base question (§5): **the fusion is not a reason to prefer the reference package
as base.** The reference already has it, and having it is worth ≈0.2 ms of our 21.43 ms step.

One input had to be corrected before any of this could be computed: **our captured step serves 4
rows, not 1** (§2.0). `h1-capture-attr/REPORT.md:288-296` read our step as one row ("21.43 ms/token,
~4× slower per token"); the capture's own grids say tokens = 4 and spans = 4, so our step is
21.432 ms / 4 = **5.36 ms/token** against the reference's 22.558 / 4 = **5.64 ms/token**. The dense
comparison in §4 is row-for-row equal, and the per-token claim in that report is retracted below.

---

## 1. `gemv_attn_group` mechanics: one launch, eight projections

### 1.1 Where it is launched and under what guard

`tmp/ref-r9700/program/dispatch/hooks_dense.loom:206-210` — the group path is taken only when the
step is small **and** the dense weights are q8_0:

```
206:  %grp_small = index.cmp ule, %cap, %i8 : index        // cap = tokens
209:  %grp_q8 = index.cmp eq, %dense, %i0 : index           // dense_type == 0 == q8_0
210:  %use_group = scalar.andi %grp_small, %grp_q8 : i1
224:  %per_unit = template.apply<@inkling.dense.group.wg_per_unit>() : () -> (index)
232:  scf.if %use_group {
250:    kernel.launch @inkling_gemv_attn_group[%i1, %per_unit](%i1, …)   // global layers: conv_on = 1
256:    kernel.launch @inkling_gemv_attn_group[%i0, %per_unit](%i0, …)   // SWA/loop layers: conv_on = 0
```

Two calls, one per layer class (`hooks_dense.loom:250` for `layer_is_global`, `:256` otherwise), and
they differ only in `conv_on` and in which buffers are passed twice. Everything else about a visit —
8 weight tensors, 8 output tensors, 3 activation origins — is in the argument list
(`hooks_dense.loom:250`): `(%conv_on, %control, %count_origin, %x_stride, %xo_a, %xo_k, %xo_v,
%w_q, %w_rel, %w_gate, %w_k, %w_v, %w_sink, %w_kc, %w_vc, %input, %o_q, %o_rel, %o_gate, %o_k, %o_v,
%o_sink, %o_kc, %o_vc)`.

The 3 activation origins are the `:211-223` trick (`kv_col` at `:214`): `%xo_k`/`%xo_v` are `col1`/`col2` = `cap × 9216`
bytes when this visit needs its own k/v normalisation (`kv_col`), else 0 — i.e. the input is a 3-column
buffer of f32 activation rows (9216 B = 2304 f32) and a visit reads column 0 for q/rel/gate, column 1
for k, column 2 for v. Same buffer three times when the layer shares one normalised activation.

### 1.2 The grid: 434 workgroups (438 with the conv pair), 256 threads

`gemv.loom:203-234` (`@inkling_dense_group_plan`) turns the eight row counts into **one** workgroup
partition. It calls `@inkling_dense_mv_xs_plan` on a single total of **8576** (= 3072 q + 384 rel +
3072 gate + 1024 k + 1024 v, `gemv.loom:207`), gets `(n_sb, rows_par, n_pass, n_wg)`, and then gives
each tensor `ceil(rows_t / (n_pass·rows_par))` workgroups:

```
221-232:  %seg = n_pass * rows_par;  %w<t> = (rows_t + seg-1) / seg
233-234:  %b1..%b7 = running base of q | rel | gate | k | v | sink | kc | vc
```

and the kernel's launch config is `workgroups(%b7, 1, 1) workgroup_size(256, 1, 1)`
(`gemv.loom:236-240`). With gfx12's `group.wg_per_unit = 7`
(`lib/inkling/dense_vec.loom:72-78`), 64 CUs (R9700 = gfx1201, `docs/HANDOFF-CURRENT.md:16`),
`k=2304 ⇒ n_sb = 9`, `rows_par = 16/9 = 1`, `n_wg_target = 448`, `n_pass = ceil(8576/448) = 20`,
`seg = 20`:

| tensor | rows | workgroups = ceil(rows/20) | base |
|---|---:|---:|---:|
| q | 3072 | 154 | b0=0 |
| rel | 384 | 20 | b1=154 |
| gate | 3072 | 154 | b2=174 |
| k | 1024 | 52 | b3=328 |
| v | 1024 | 52 | b4=380 |
| sink (bf16) | 24 | 2 | b5=432 |
| k_conv (bf16) | 32 | 2·conv_on | b6=434 (0) / 436 (1) |
| v_conv (bf16) | 32 | 2·conv_on | b7=434 (0) / 438 (1) |
| **grid = b7** | | **434 SWA / 438 global** | |

**Confirmed against the capture, not inferred**: `census_ref_group.py` over the 287 MB
`h1-capture-attr/dispatches.json` finds exactly two shapes for this kernel —
`grid_x=111104/wg_x=256 = 434 workgroups` on **53,343** launches and `112128/256 = 438` on **10,555**
launches (`evidence/ref_group_grids.json`). 53,343 : 10,555 = 5.05 : 1, the 40 SWA : 8 global visit
ratio of a 48-visit step. `[measured]`

### 1.3 Inside one workgroup: 16 slots × 16 parts, 20 passes

`@inkling_dense_gemv_xs_at` (`gemv.loom:36-187`) is the body, unchanged from the single-tensor GEMV —
that is the whole point of the design: the group launch does not have a different inner kernel.

- `%t = workitem.id<x> ∈ [0,256)`, `%slot = t/16`, `%part = t%16` (`gemv.loom:57-60`): 16 slots ×
  16 parts.
- A **part** is 16 K-elements: `part16` returns 4×`vector<4xf32>` of dequantised weight plus the four
  activation offsets (`dense_q8_0.loom:192-232`), so `part` ∈ [0,16) × 16 elements = one 256-element
  superblock.
- A **slot** is one `(row, superblock)` pair: `%row_off = slot/n_sb`, `%sb = slot%n_sb`
  (`gemv.loom:68-69`), i.e. 16 slots cover `rows_par = 16/n_sb` rows × all `n_sb` superblocks. With
  `n_sb = 9` a slot is one row's superblock, and the leftover slots cover the next row.
- Each workgroup walks `%n_pass = 20` rows (`scf.for %p … pipeline(%depth)`, `gemv.loom:119-152`),
  so `wg_rows = n_pass·rows_par = 20` rows per workgroup — the source of the 434 figure.
- Token parallelism is a **runtime column count**, not a grid dimension: the live row count is read
  from the control buffer (`@inkling_dense_live_rows`, `dense_abi.loom:4-9`), clamped to the
  `gemv.cols` config (1..8, `gemv.loom:31`), and each thread keeps 8 column partials
  (`gemv.loom:81-88` builds 8 activation offsets, `use0..use7` at `:93-100`). **One launch serves all
  4 sessions.**

### 1.4 How the eight tensors are separated inside the launch

`gemv.loom:257` splits the grid once, on the same `%b4` boundary the plan produced:

```
257:  %is_q8 = index.cmp ult, %wg, %b4 : index
258:  scf.if %is_q8 {                                    // q, rel, gate, k, v  (wtype = 4 = Q8_0)
         lt1..lt4 = wg < b1 | b2 | b3 | b4
         base   = select chain over those          (258-266)
         weight = select chain, w_q→w_rel→w_gate→w_k→w_v   (268-271)
         dst    = select chain, same order                 (272-275)
         xo     = select chain, xo_a→xo_k→xo_v             (276-278)
         n_rows = select chain, 3072→384→3072→1024→1024    (279-281)
         call @inkling_dense_gemv_xs_at(%q8, n_rows, …)
283:  } else {                                            // sink, kc, vc        (wtype = 3 = BF16)
         lt5..lt6 = wg < b5 | b6, base, weight/dst/xo selects, n_rows = 24 | 32
         call @inkling_dense_gemv_xs_at(%bf, n_rows, …)
```

So the 8 projections are separated by **one uniform branch on the workgroup index plus select
chains**, not by anything dynamic. Note `%wtype` is a *constant* inside each branch (4 / 3), which is
what lets the type-parameterised templates specialise.

### 1.5 Buffer bindings and the view types for q8_0 / bf16

The views come from `command.parameter` in the dispatch (`hooks_dense.loom:233-249`) and are the
interesting part of the port design, because they are **3-D block views**:

| tensor | reference view | bytes | our view (`feat/casper-deployed.loom`) |
|---|---|---:|---|
| `blk.N.attn_q.weight` | `view<3072x72x34xi8>` | 7,520,256 | `view<7520256xi8>` flat |
| `blk.N.attn_rel.weight` | `view<384x72x34xi8>` | 940,032 | `view<940032xi8>` flat |
| `blk.N.attn_gate.weight` | `view<3072x72x34xi8>` | 7,520,256 | `view<7520256xi8>` flat |
| `blk.N.attn_k.weight` | `view<1024x72x34xi8>` | 2,506,752 | `view<2506752xi8>` flat |
| `blk.N.attn_v.weight` | `view<1024x72x34xi8>` | 2,506,752 | `view<2506752xi8>` flat |
| `blk.N.attn_sink_proj.weight` | `view<24x2304xbf16>` | 110,592 | `view<110592xi8>` flat |
| `blk.N.attn_k_conv_proj.weight` | `view<32x2304xbf16>` | 147,456 | `view<147456xi8>` flat |
| `blk.N.attn_v_conv_proj.weight` | `view<32x2304xbf16>` | 147,456 | `view<147456xi8>` flat |

- **q8_0** = 72 blocks of 34 B per row (2304/32 = 72; 34 = 2 B f16 scale + 32 int8 codes). The
  reference reads it through `buffer.view %weight[%sb_byte] : buffer -> view<4xi32>` (i.e. 16 codes at
  a time, `dense_q8_0.loom:212-220`) plus a `view<1xf16>` for the scale — the block structure is
  materialised in the *type*, which is what makes `3072x72x34` readable.
- **bf16** is read as `view<256xi16>` and widened by shift-left-16 + bitcast to f32
  (`dense_float.loom:67-90`), i.e. exactly the bf16→f32 trick, no conversion instruction.
- **The two types coexist in one launch** because the branch at `gemv.loom:257` is uniform and the
  template argument `%wtype` is a compile-time constant inside each arm. It is *not* a runtime
  polymorphic kernel.

### 1.6 How the output is written

Per tensor, into its **own** destination buffer, column-major over live tokens with the tensor's own
row count as stride: `@inkling_dense_col_origin` (`dense_abi.loom:20-25`) gives
`d_origin + min(col, last_live)·d_stride·4` with `d_stride = n_rows` (the clamp lives in that helper,
`dense_abi.loom:22`), and `@inkling_dense_store`
(`dense_abi.loom:42-52`) writes `dst[col·n_rows_t + row]` behind a row guard, after the epilogue
(`act = 0` = identity, `cap = 30.0` unused on this path — `gemv.loom:216-218`).

So one launch writes 8 different buffers at 8 different strides. That is the piece of the design with
the most port risk on our side (§3.4), because our store helper takes `n` as the stride and our five
outputs have three different row counts.

---

## 2. Our dense/mv launches, and which of them fold in

Recomputed from the capture by `census_ours.py` (same window `80974:82956`, same family map as
`casper-profwin-20261214/analyze.py`, so the totals reproduce that lane's
`evidence/analysis.json` exactly: `busy_ms 21.4321`, `dense/mv 4.336 / 495`).
Full machine-readable output: `evidence/our_census.json`.

### 2.0 Shape of the captured step: 4 tokens, 4 spans

`step_shape.py` reads the shape back out of the grids of the three kernels that take their grid
directly from the runtime config (`g_embed` `:17522` `workgroups(%tokens)`; `g_ink_rms_norm_q8`
`:19218` `workgroups(%t)`; `g_ink_attn_split_span_l1` `:24441` `workgroups(%spans, 8, 256)` with 96
lanes; `%tokens`/`%spans` are `config.get @llm.tokens/@llm.spans` at `:50839-50840`):

```
clean:   g_embed 4   g_ink_attn_split_span_l1 4   g_ink_rms_norm_q8 4   => tokens = 4  spans = 4
drafted: g_embed 4   g_ink_attn_split_span_l1 4   g_ink_rms_norm_q8 4   => tokens = 4  spans = 4
```

So the deployment (`inkling-4x192k-agent`, 4 sessions — `casper-profwin-20261214/REPORT.md:13`)
processes **one token per session, 4 rows per step**, which is also what `casper-profwin-20261214/REPORT.md:34` reports from the harness
side: "4 sessions, prompt 33,390 tokens, TTFT 37.2 s, decode 0.301 s → 16 tokens, 49.76 tok/s per
stream" (49.76 tok/s ⇒ 20.1 ms/token/stream ⇒ 4 tokens per ~23 ms step). Both sides therefore serve
4 rows per launch and the comparison in §4 is like-for-like in rows as well as in function.
`[measured]`

### 2.1 The dense/mv census of one clean decode step (1,982 launches, 21.432 ms)

| kernel | n | ms | µs/call | grid (workgroups) | folds into the group? |
|---|---:|---:|---:|---|---|
| `g_mv_q8_0_k2304_t4_q8_r1` | 240 | 2.1459 | 8.94 | 96×3072 (96), 96×1024 (96), 96×384 (48) | **yes** — all five attention-input GEMVs |
| `g_mv_q8_0_k3072_t4_q8_r1` | 48 | 0.6845 | 14.26 | 96×2304 | no — that is `attn_output` (K=3072), the reference keeps it separate too (`gemv_q8_0`) |
| `g_head_mv_t4_q8_p40` | 1 | 0.5006 | 500.60 | 96×1563 | no — final head |
| `g_mv_f32_k4608_t4_r1` | 96 | 0.4138 | 4.31 | 160×64 | no — loop-control down projections |
| `g_quant_q8` | 52 | 0.2929 | 5.63 | 64×32 (48), 96×4 (4) | no — but see §4: the reference has no quant pass at all |
| `g_mv_f32_k2304_t4_r1` | 48 | 0.2412 | 5.02 | 96×128 | no — MoE router logits |
| `g_mv_q8_0_k2304_t4_q8` | 6 | 0.0475 | 7.91 | 96×64 | no |
| `g_embed`, `g_head_select`, `g_token_info` | 4 | 0.0100 | — | 1024×1 (2), 4×1 (2) | no |
| **dense/mv total** | **495** | **4.3365** | | | **304 of them fusible** |

The three attention-input grids are the per-tensor fingerprint: **2×48 launches of 96×3072** (q, gate),
**2×48 of 96×1024** (k, v), **1×48 of 96×384** (rel) — 5 launches × 48 visits = 240, exactly the
census count. `[measured]`

Not in this family but part of the same fusion target: `g_ink_bf16_proj` (**64 launches, 0.2255 ms,
3.52 µs/call**, `96×24` on 48 launches = the sink, `96×32` on 16 = k_conv/v_conv). It is classified
`norm/other` by `analyze.py:10` only because it starts with `g_ink_`. `[measured]`

### 2.2 Per-visit and per-step launch arithmetic

A step in our program is 48 unrolled visit blocks (`feat/casper-deployed.loom:51065` "step 0" …
`:66267` "step 47", 8 of them `FULL`/global, 40 `SWA` — matching the capture's 8
`g_ink_attn_split_span_l1` + 40 `g_ink_attn_split_swa_span`). At `tokens = 4` the dispatch takes the
`%single = false` / `t ≤ 4` arm (`%single = t == 1` at `:50869`, `%gemm = t ≥ 64`, `%big =
t ≥ 128`, `%huge = t ≥ 256`), i.e. the `_t4_*` kernels — which is exactly what the capture shows
(none of the `_q8_r1` single-token variants appear). Per visit, in program order:

| # | launch | file:line (step 0 block) | grid | fused? |
|---|---|---|---:|---|
| 1 | `g_mv_q8_0_k2304_t4_q8_r1` q | `:51115` (the `_q8_r1` single-token variant sits at `:51112`) | 96×3072 | yes |
| 2 | `g_mv_q8_0_k2304_t4_q8_r1` gate | `:51116` | 96×3072 | yes |
| 3 | `g_mv_q8_0_k2304_t4_q8_r1` k | `:51155` (x = `%h16q`; `%hk16q` on later steps, `:52428`) | 96×1024 | yes |
| 4 | `g_mv_q8_0_k2304_t4_q8_r1` v | `:51156` (`%hv16q` on later steps, `:52457`) | 96×1024 | yes |
| 5 | `g_mv_q8_0_k2304_t4_q8_r1` rel | `:51187` | 96×384 | yes |
| 6 | `g_ink_bf16_proj` sink (24 rows) | `:51197` | 96×24 | yes |
| 7 | `g_ink_bf16_proj` k_conv (32 rows) | `:52505` (global visits only) | 96×32 | yes |
| 8 | `g_ink_bf16_proj` v_conv (32 rows) | `:52506` (global visits only) | 96×32 | yes |

Launches 1–8 are contiguous in the dispatch (nothing between them), so the fusion needs **no
reordering**. Our program *does* already have partial fusions of this shape — `pair_t8` / `pair_t16`
(q+gate in one launch at `:51122`/`:51124`, k+v at `:51162`/`:51164`) — but they stop at the 5–8 and
9–16 token bands, so the 4-row decode path pays eight separate launches where the program's own
design says two would do. That is the gap this lane is about, and it is a gap the reference closed
with one kernel.

Per-step arithmetic:

```
fusible launches   = 5 × 48 visits           (q, rel, gate, k, v)      = 240
                   + 1 × 48 visits           (sink)                    =  48
                   + 2 ×  8 global visits    (k_conv, v_conv)          =  16
                                                                          ----
                                                                          304
fused launches     = 1 × 48 visits                                       =  48
launch delta       = 304 − 48 = −256 per step (−12.9 % of 1,982)
```
Checked against the capture: 240 + 48 + 16 = 304 exist and are attributable; 1,982 − 256 = 1,726 is
the post-fusion launch count. `[measured inputs, inferred sum]`

### 2.3 Work per visit: ours vs the reference

| | reference (one launch) | ours (eight launches) |
|---|---|---|
| rows served | 4 (runtime live-column count, ≤ 8) | 4 (t4 kernel, compile-time) |
| workgroups × threads | 434 × 256 = 111,104 threads | 8,576 × 96 = 823,296 threads |
| rows per workgroup | 20 (`n_pass`) | 1 |
| K-split per thread | 16 elements (one `part`) | 32 elements (one q8_0 block) |
| weight bytes / visit | 21.4 MB | 21.4 MB (21.0 q8 + 0.11 sink + 0.29 conv) |
| **device time / visit** | **44.71 µs** (2.1461 / 48) | **44.71 µs** (2.1459 / 48) + 3.52 µs × (1 or 3) |
| effective weight bandwidth | 21.4 MB / 44.71 µs = **479 GB/s** | 21.0 MB / 44.71 µs = **470 GB/s** |

Both are at ~73 % of the card's 640–643 GB/s. Two completely different workgroup decompositions
(434×256×20-row vs 8,576×96×1-row) land on the same 44.71 µs because the kernel is bound by weight
bytes, not by launches or by thread count. `[measured]`

---

## 3. Port design to our side

### 3.1 What to build

One new exported kernel in the deployed program — `g_mv_q8_0_attngrp_t4_q8_r1` (name free) — that
keeps **our** body (96 lanes, 72 blocks of 32, 4 token columns, xor-shuffle + LDS reduce) and
replaces the launch with a grid over the union of the tensors:

```
kernel.launch.config workgroups(%token_groups, %rows_total, %c1) workgroup_size(96, 1, 1)
   %rows_total = 3072 + 384 + 3072 + 1024 + 1024          = 8576   (8664 with sink + 2 conv)
```

- Entry-time selector, exactly the reference's shape (`gemv.loom:258-281`) but with **compile-time**
  boundaries, because our dispatch is unrolled per step:
  `lt1..lt4 = wg < 3072 | 3456 | 6528 | 7552` → `base`, `weight`, `dst`, `n_rows`, `row_base =
  wg − base`. `scf.select` on a `buffer` compiles in this SDK (the reference does exactly that at
  `gemv.loom:268-271`), and our kernels already take `buffer` parameters that the dispatch fills with
  typed views (`:51115` passes `view<7520256xi8>` into the `%w: buffer` slot), so no signature change
  is needed beyond adding the extra pairs.
- Three activation buffers (or one + offsets) mirroring `%xo_a / %xo_k / %xo_v`: our k/v read
  `%h16q` on some steps (`:51155`, `:51156`) and `%hk16q`/`%hv16q` on others (`:52428`, `:52457`).
  Our generator resolves that choice per step at generation time (there is no `scf.if` around it), so
  the fused launch simply receives whichever buffers that step's block already names.
  Pass the same buffer three times where they coincide, as the reference does.
- A second, uniform-branch arm for the **bf16** tensors (sink 24 rows, k_conv/v_conv 32 rows) reusing
  the body of `g_ink_bf16_proj` (`:19360-19425`: `view<[n]x72x32xbf16>` weights, `view<[tokens]x72x32xf32>`
  activation, 72 of 96 workitems active, `kernel.workgroup.reduce<addf>`). Because that kernel splits
  K the same way (72 groups of 32) and also uses 96 lanes with 72 active, the two arms share the
  thread geometry; only the weight load, the activation load, the dot and the reduction differ.
- Fuse in the `t ≤ 4` arm only (`%le4` on the token count). At 5–16 tokens the program already routes
  to `pair_t8` / `pair_t16`, and at `t ≥ 64` the `%gemm` branch takes over; leaving those branches
  alone makes the change zero-risk for every non-decode shape. The `%single` (`t == 1`) sub-arm can be
  left untouched too: at that shape only one token column is live, so the fused kernel would still be
  correct (`token_groups = 1`) but there is nothing to measure on it in this deployment.

### 3.2 Does it compile, and what does it cost?

Prototyped and compiled here. `mkproto.py` extracts the helpers (`g_store_row` `:305`,
`g_q8_0_icodes` `:543`) and the whole `g_mv_q8_0_k2304_t4_q8_r1` body (`:965-1276`) **verbatim** from
the pinned monolith (sha256 `113c95b7…`) and adds only the signature and the selector; `proto_group.loom`
is the result (383 lines). Compiled with the package's own toolchain
(`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`, `--target=amdgpu:gfx1201`, as
`refbase-20261215/q1-build/REPORT.md:3` and `i2-ourcompile/TABLE.md:1` specify):

| | `g_mv_q8_0_k2304_t4_q8_r1` (today) | `g_mv_q8_0_attngrp5_t4_q8_r1` (prototype) |
|---|---|---|
| status | OK | **OK** |
| hsaco bytes | 9,200 | 9,208 |
| VGPR (`amdgpu.vgpr` units / rounded) | 56 / 72 | **56 / 72** (unchanged) |
| SGPR (`amdgpu.sgpr`) | 30 | 36 |
| LDS bytes | 48 | 48 (unchanged) |
| occupancy % / limiting resource | 100 / max_waves | **100 / max_waves** |
| instructions (llvm-objdump) | 561 | 602 (+7.3 %) |
| `v_dot4_i32_iu8` | 32 | **32** (row loop unchanged) |
| `s_cselect_b32` | 8 | 34 |

The selector lands in scalar registers (`s_cmp_lt_u32` + `s_cselect_b32`), which is what makes it
free: **zero VGPR growth, no occupancy change, no change to the 32 dot instructions of the row loop.**
Reports: `build/*.report.json`; hsacos: `build/*.hsaco`. `[measured]`

This prototype covers the 5-tensor q8 arm only. The bf16 arm (sink + 2 conv) is designed above but
**not built** — that is the honest state of the port, and it is where the remaining risk sits (§3.4).

### 3.3 Expected delta

| quantity | today | after | basis |
|---|---:|---:|---|
| launches / step | 1,982 | 1,726 (−256) | arithmetic in §2.2 `[inferred]` |
| dense/mv launches | 495 | 239 | `[inferred]` |
| attention-input GEMV device time | 2.1459 ms | 2.146 ms | **≈0**: 44.71 µs/visit measured under two unrelated decompositions `[measured]` |
| + inter-dispatch gaps saved | — | 0.13 ms | 4 fewer launches/visit × 680 ns median gap `[inferred from measured 680 ns]` |
| bf16 sink/conv launches | 0.2255 ms (64 × 3.52 µs) | ≈0.02 ms | measured 3.52 µs/call; inside the group the 0.11 MB sink row is 0.11/21 of a 44.7 µs grid ≈ 0.24 µs `[measured cost, inferred net]` |
| **net step delta** | **21.432 ms** | **≈21.23 ms** | ≈ −0.9 % … −1.6 % `[inferred]` |

**Not 2.8 ms.** Anyone quoting the fusion as the 2.8 ms fix is quoting the bucket artifact in §4.

### 3.4 Risks

1. **Registers / occupancy (measured for the q8 arm, open for the bf16 arm).** The q8 fusion is free
   (table in §3.2). Merging the bf16 arm puts two weight-load paths and two reduction paths in one
   kernel; VGPRs already sit at 56 units of a 1,536-unit pool (rounded to 72 at granularity 24) and
   occupancy is already `max_waves`-limited, so a further ~8 VGPRs would cost occupancy. Mitigation: the branch on `%is_q8` is uniform per workgroup,
   so the paths' live ranges do not overlap — but this must be *measured*, not assumed, by re-running
   the compile and diffing `target_resources` (the exact command is in §3.2).
2. **Correctness of the q8 arm.** The per-row math is untouched, so the fused kernel *should* be
   bit-identical to the five separate launches (same lane→block map, same xor-shuffle order, same LDS
   staging, same 3-wave sum). "Should" is not "is": an equivalence gate over real activations is
   mandatory (§3.6). The prototype is compiled, never executed.
3. **Output stride.** Each of the five outputs has its own row count (3072/384/3072/1024/1024) and the
   store helper takes `n` as the stride (`g_store_row` `:305-321`, `view<[tokens]x[n]xf32>`). The
   selector must pass the *selected* tensor's `n`, never a shared total. The prototype does this
   (`%n = index.assume %n_sel …` before `g_store_row`); a "simplification" to one buffer with
   `8576` stride would silently permute every output. Gate on a byte-compare of all five buffers.
4. **Grid-y ceiling.** 8,576 (or 8,664) workgroups in `y` against a 65,535 limit. Our deepest `y`
   today is 3,072 (the mv kernels; in `x` the MoE gate/up already runs 3,024 x-rows), so this is new
   depth rather than a new extreme — still worth confirming on the first real launch.
5. **The `row_base ≥ 0` proof.** The verifier rejects `wg − base` (`error [SUBRANGE/023]` on the
   first attempt); the prototype adds
   `%row_base = index.assume %row_base0 [range(…0, 262143)]`. That assume is sound only because the
   selector guarantees `wg ≥ base` for the branch taken; it must not be copied to a variant where the
   boundaries and the grid disagree.
6. **Token arms.** Fusion in the `t ≤ 4` arm only. If someone extends it to `t8`/`t16` without adding
   a token-tile dimension to the grid, the t4 kernel's 4-column body will silently drop tokens 5–16.
7. **Where the win does *not* come from.** No weight reuse appears: the 21 MB of weights are read once
   either way, so L2 holds nothing extra. A fusion that also reordered rows to share weight rows
   would be a different (non-existent) optimisation — the eight tensors share only the activation.

### 3.5 Cost and recommendation

Effort: the q8 arm is mechanical (the prototype in this lane took one extraction script and compiles
clean); the bf16 arm is a few hundred lines and needs the same-input oracle. **Recommendation: do it,
as a launch-count item bundled with the other −1,300 launches, not as a dense/mv time item.** If the
lane has to choose one dense/mv lever, the measured one is the one in §4.5 (the 52-launch, 0.293 ms
activation-quant pass that the reference does not have at all), not this.

### 3.6 Verification a follow-on lane must run (I cannot: no card, no service)

1. **Equivalence**: real weights + 3 real activation blocks (0-, 1- and 2-column cases), old 5-lane
   trip vs fused; byte-compare the 5 outputs (expect exact equality; log-prob tolerance is not needed
   because no arithmetic changed).
2. **Token-arm equivalence**: same at tokens = 4 (the boundary of the fused arm) and at 5 (must still
   take `pair_t8`, unchanged).
3. **Capture gate**: one decode step at 33,390-token context on casper, per-kernel attribution,
   compare launch count (expect 1,726 ± the draft-path delta) and dense/mv ms against
   `evidence/our_census.json` here.
4. **Behavioural gate**: the golden token-by-token comparison of `loom-benchmark` at the same prompt.

---

## 4. What actually explains the 2.8 ms, and why it is an artifact

### 4.1 The two captures do not use the same family map

| kernel family member | reference family (`h1-capture-attr/REPORT.md:48-49`) | our family (`casper-profwin-20261214/analyze.py:10`) |
|---|---|---|
| attention-input GEMV (q/rel/gate/k/v [+sink/conv]) | `inkling_gemv_attn_group` → **attention** | `g_mv_q8_0_k2304_t4_q8_r1` → **dense/mv** |
| MoE router matvec | `inkling_router_*` → moe-router | `g_mv_f32_k2304_t4_r1` → **dense/mv** |
| loop-control down matvec | `inkling_ctrl_down*` → loop-ctrl | `g_mv_f32_k4608_t4_r1` → **dense/mv** |
| sink / conv bf16 proj | inside the attn_group launch → attention | `g_ink_bf16_proj` → **norm/other** |

The H1 report states the first mapping deliberately (`REPORT.md:59`: "`inkling_gemv_attn_group` →
**attention** (it is the grouped K/V-read gemv of the attention…"), and its own prior-parity bucket
table keeps it there (`evidence/analysis.json` → `rep_decode_step.prior_bucket_launches` =
`{"dense/mv": 55, "attention": 240, …}` = 49 `gemv_q8_0` + 6 head/embed). Our side's
`fam()` puts the functionally identical work in dense/mv. **The side-by-side table in
`h1-capture-attr/REPORT.md` (dense/mv 6.90 % / 1.557 ms vs 20.23 % / 4.336 ms) therefore compares a
bucket that excludes the attention-input GEMVs against one that includes them.**

### 4.2 Matched by function instead of by bucket name

One 33,390-token decode step on the same card, both sides 40 SWA + 8 global visits
`[measured, recalculated from the two captures]`:

| functional block | reference | ours | Δ (ours − ref) |
|---|---:|---:|---:|
| attention-input GEMVs + sink + k/v conv (8 tensors, K=2304) | 2.1461 ms (48 launches) | 2.3714 ms (304 launches) | **+0.225 ms** |
| `attn_output` (K=3072) + final head | 1.5387 ms (49 launches) | 1.1851 ms (49 launches) | **−0.354 ms** |
| MoE router (logits + select/top-k) | 0.608 ms (96) | 0.4282 ms (96) | −0.180 ms |
| loop-control down + apply | 0.786 ms (96) | 0.7563 ms (192) | −0.030 ms |
| activation quantise to q8_0 | — (none) | 0.2929 ms (52) | **+0.293 ms** |
| **sum** | **5.0788 ms / 289 launches** | **5.0339 ms / 693 launches** | **−0.045 ms (−0.9 %)** |

The reference's per-tensor split inside `gemv_q8_0` (o_proj vs head) is not separable from the
capture, so that row is compared only as a sum. The block "attention-input GEMVs" is the one the
2.146 ms in the 2.8 ms came from, and on matched work it is **0.225 ms**, in the reference's favour,
not 2.78 ms — while overall we are 0.045 ms ahead. `[measured]`

### 4.3 Per token, with the row count corrected

`h1-capture-attr/REPORT.md:288-296` compares "the reference step serves 4 rows … 5.64 ms/token"
against "our step serves 1 row in 21.432 ms ⇒ 21.43 ms/token … ~3.8× slower in device time", and then
"~4.7× per token on the aggregate metric (238.72 vs 199.09 tok/s)". **Both claims are wrong and the
second is an arithmetic slip**:

| per-token, same workload, same card | reference | ours | ratio |
|---|---:|---:|---:|
| rows per step (measured from grids, §2.0) | 4 | **4** | 1.00 |
| device busy per token | 22.558 / 4 = **5.64 ms** | 21.432 / 4 = **5.36 ms** | ours 1.05× faster |
| span per token | 23.672 / 4 = 5.92 ms | 23.194 / 4 = 5.80 ms | ours 1.02× faster |
| reported aggregate tok/s | 238.72 | 199.09 | 238.72 / 199.09 = **1.20×**, not 4.7× |

The 4.7× figure divided the reference's *aggregate* rate by our *per-stream* rate (49.76 tok/s per
stream, `casper-profwin-20261214/REPORT.md:34`), i.e. it charged the same 4× factor twice. Between
the two captured steps there is no per-token device-time gap at all: the two programs are within 5 %,
with **ours marginally ahead**, on 4-row steps of 22.6 vs 21.4 ms. The reference's remaining advantage
sits in the aggregate throughput number, which comes from a different window (`refwin-20261214`
short-context `c4_steady` vs our 33K-context capture) — that is a measurement-regime question for the
lane that owns `refwin`, not a kernel question, and it is outside this lane's scope.
`[measured, from the two captures' own grids and per-kernel durations]`

Consequences for this lane: the "batching" explanation for the reference's per-token win cannot be
the answer, because **our step already batches 4 rows** (t4 kernels, one workgroup per output row
handling all 4 token columns, `:965-1275`). Weight bytes per visit are 21.4 MB on both sides and the
per-visit time is 44.71 µs on both sides (§2.3). Nothing in the dense/mv surface carries a 2.8 ms or
4× story; the only remaining per-token lever in this capture is total device time (21.432 vs
22.558 ms), where we are ahead.

### 4.4 Where we are genuinely slower per launch (the launch count, not the time)

| | reference | ours |
|---|---:|---:|
| launches / step | 882 | 1,982 |
| launches / layer | 18.4 | 41.3 |
| launches in the matched blocks of §4.2 | 289 | 693 |
| busy / span | 95.3 % | 92.4 % |

1,982 − 882 = 1,100 extra launches × 680 ns median gap ≈ **0.75 ms/step** of the reported 95.3 % vs
92.4 % span gap (0.67 ms) — i.e. the launch-count story is real but it is worth ~0.7 ms, and the
fusion covers only ~0.13 ms of it. `[inferred from two measured gaps]`

### 4.5 One thing in the reference we should actually copy

Our dense GEMV path consumes **pre-quantised activations**: `g_ink_rms_norm_q8` (`:19218`, 152
launches, 0.4434 ms, booked `norm/other`) writes a packed q8_0 activation (`view<[tokens]x72x8xi32>`
codes + `view<[tokens]x72x2xf32>` scales, `:999-1002`) which the mv kernels dot with `vector.dot4i`.
The reference reads **f32 activations** and dequantises the *weight* in-register
(`dense_q8_0.loom:192-232`, `dense_float.loom:43-90`) — its step has no quant kernel at all, only the
GEMV. The pure-quant kernel we also run, `g_quant_q8` (`:708`, 52 launches, 0.2929 ms), feeds the
FFN/MoE activation rather than this path, so the attributable dense-path overhead of our choice is
inside `g_ink_rms_norm_q8`, not in the 0.29 ms. Whether that trade is worth reversing (our packed
q8_0 activation is 2,880 B per token — 2,304 B codes + 576 B scales — against 9,216 B of f32, i.e. 3.2x
fewer bytes on an activation read that is 0.4 % of the 21 MB of weights a visit reads) is a separate
lane; it is flagged here only because it is the one dense/mv lever in this capture of the same order
as the whole fusion, and because a base migration would silently impose one choice or the other.

---

## 5. Base-choice implication (does the advantage survive if we adopt the reference as base?)

**The fusion survives; the advantage does not, because the advantage was never in the fusion.**

1. If we adopt the reference package as base we *get* `gemv_attn_group` for free — and it removes 256
   launches/step while leaving the attention-input GEMV leg at 2.146 ms, i.e. **it is worth the same
   ≈0.2 ms it is worth on our side**. On a 22.558 ms reference step that is 0.9 %.
2. The 2.8 ms that motivated this lane is a cross-capture bucketing artifact (§4.1–4.2). Under a
   matched map the reference's dense GEMV work is 5.079 ms against our 5.034 ms **for the same 48
   visits**, and the only leg where the reference is genuinely ahead (attention-input GEMVs, +0.225 ms)
   is exactly the leg that the fusion does not make faster.
3. Adopting the reference base would cost us the two legs where **we** are ahead — `attn_output`+head
   (−0.354 ms) and the router (−0.180 ms) — plus a base migration of the whole kernel surface. Nothing
   in this lane's evidence makes that trade.
4. The per-token comparison that motivated "we are 3.8× slower per token" does not survive its own
   capture (§4.3): both programs serve 4 rows per step, and per token we are 5.36 ms against the
   reference's 5.64 ms. There is no batching gap left to close either.

**So: not a reason to prefer the reference base.** The defensible reason to touch the reference base
would have to come from a lane that measures something the reference does *faster per unit work*, and
on the dense/mv surface this lane's answer is: only the launch count, only by ~0.2 ms.

---

## 6. Evidence index (everything in this directory is reproducible)

| file | what it is |
|---|---|
| `census_ours.py` → `evidence/our_census.json` | per-kernel + per-grid census of our clean step from `w2c-our-attr/dispatches.json`; reproduces `casper-profwin-20261214/evidence/analysis.json` (4.336 ms / 495) |
| `census_ref_group.py` → `evidence/ref_group_grids.json` | launch/grid census of `inkling_gemv_attn_group` (434 / 438 workgroups) and `inkling_gemv_q8_0` (128 workgroups in decode) from the 287 MB `h1-capture-attr/dispatches.json` |
| `mkproto.py` → `proto_group.loom` | deterministic extraction + selector for the fused 5-tensor prototype; asserts the source sha256 (`113c95b7…`) |
| `step_shape.py` → `evidence/step_shape.txt` | reads our step's row count back out of three grids: tokens = 4, spans = 4 (the §4.3 correction) |
| `build/base_*.hsaco`, `build/base_*.report.json` | today's single-tensor kernel, compiled: 56 VGPR / 100 % occ / 561 instructions |
| `build/proto_group.hsaco`, `build/proto_group.report.json` | the prototype: 56 VGPR / 100 % occ / 602 instructions, 32 dots in both |

Commands (all run in this lane, output pasted in the report):

```
python3 census_ours.py            # 1982 dispatches, dense/mv 4.336 ms, 495 launches
python3 census_ref_group.py       # attn_group 434 WG x 53,343 launches; 438 WG x 10,555
python3 step_shape.py             # tokens = 4, spans = 4 in both step shapes
python3 mkproto.py && loom-compile proto_group.loom --target=amdgpu:gfx1201 \
    --format=amdgpu-hsaco --root=@g_mv_q8_0_attngrp5_t4_q8_r1 \
    --output=build/proto_group.hsaco --compile-report=details \
    --compile-report-output=build/proto_group.report.json
```

Pins: `feat/casper-deployed.loom` sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`
(unmodified); `w2c-our-attr/step.irpf` sha256 `d9471d38…`; reference package
`loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700` @ `7158e348…` (per `refbase-20261215/q1-build/REPORT.md:3`).

---

## 7. Retractions and pre-existing findings (for the controller)

1. **Retracted: "our step serves 1 row / 21.43 ms per token / ~3.8× slower per token in device time"
   (`h1-capture-attr/REPORT.md:273`, `:288-296`, `:321-323`).** Our captured step serves 4 tokens and
   4 spans (`step_shape.py`: `g_embed` 4 workgroups, `g_ink_attn_split_span_l1` 4 spans,
   `g_ink_rms_norm_q8` 4 rows; `config.get @llm.tokens/@llm.spans` at `:50839-50840`; corroborated by
   `casper-profwin-20261214/REPORT.md:34`, 49.76 tok/s per stream). Corrected: 5.36 ms/token busy
   (ours) vs 5.64 ms/token (reference) — we are 5 % faster per token, not 3.8× slower.
2. **Retracted: "~4.7× per token on the aggregate metric (238.72 vs 199.09 tok/s)".** 238.72 / 199.09
   = 1.20. The 4.7× is the reference's *aggregate* rate divided by our *per-stream* rate (49.76), i.e.
   the 4-row factor counted twice.
3. **Not comparable as published: the dense/mv bucket.** `h1-capture-attr/REPORT.md` books
   `inkling_gemv_attn_group` (2.146 ms) under **attention** while our functionally identical q/rel/gate/
   k/v GEMVs (2.1459 ms) sit in **dense/mv** (`casper-profwin-20261214/analyze.py:10`). The
   side-by-side "dense/mv 6.90 % vs 20.23 %" row is therefore cross-mapped; the matched-function
   comparison is in §4.2 (5.079 vs 5.034 ms).
4. **Minor, our own lane pair:** `casper-profwin-20261214/REPORT.md:73-79` lists `g_ink_bf16_proj` (64
   launches) among the "extra launches concentrated in dense matmul", but that lane's own
   `analyze.py:10` classifies it `norm/other` (the published family table uses the analyzer's number,
   so the table and the prose disagree by 64 launches / 0.226 ms).
5. **Evidence limit that cost this lane time:** `casper-profwin-20261214/evidence/analysis.json`
   retains only the top-30 kernels per step, so 10 dense/mv launches / 0.0575 ms were unattributable
   from the published evidence; the full census needed the raw 86,837-record `dispatches.json` that
   happened to be kept in `refbase-20261215/w2c-our-attr/`. A record that cannot be regenerated from
   its own evidence directory is one directory move from gone (AGENTS.md §3).
