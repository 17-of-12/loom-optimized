---
status: reference
owner: engine
lane: W2-C (halogen) — apples-to-apples prefill attribution for OUR program + correct H1's per-token verdict
date: 2026-12-15
---

# W2-C — our program's capture, classified with the reference's own family map: prefill
30.555 s over 33 programs (MoE 36.9 % / attention 26.6 % / dense-matmul 16.2 %), a 4-row decode
step of 1,982 launches / 50 kernels / 21.432 ms (attention 36.6 % / MoE 30.2 %), and **H1's
"the reference is ~3.8× cheaper per decode token" is wrong — the reference is 5.3 % more
expensive per token** (5.639 vs our 5.358 ms/token)

Work dir: `tools/c2/refbase-20261215/w2c-our-attr/`. Nothing was deployed, restarted or committed
here; the lane reads one bundle and re-derives every published number of our own capture on the
reference's classifier. Related lanes: the reference bundle and its 10-family map —
`../h1-capture-attr/` (H1); the prior analysis of *this* bundle —
`tools/c2/casper-profwin-20261214/` (the "prior lane"); the window itself —
`tools/c2/casper-profwin-20261214/{REPORT.md,tmp/profwin-20261214/summary.json}`.

## 1. Provenance

| item | value |
|---|---|
| bundle | `step.irpf` (local copy in this dir), 8,905,917 B |
| sha256 | `d9471d3807bd730c311daab8146c17b05f0bf8dde736300235b710c6d03b2f6d` — recomputed from the copy in this dir and equal to the controller-supplied value and to `evidence/bundle.sha256` (`"sha_verified": true` in `evidence/analysis.json`) |
| provenance of the copy | `casper:/home/austinsr/profwin-20261214/step.irpf`, taken 2026-12-14 on our deployed program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, deck `draft_depth 2`, profiling on |
| workload of the window | 4 sessions × 33,390 prompt tokens, `--max-new 16`, temperature 0, seed 7, `prompts_sha 9beebe042a47…`; harness: TTFT 37.209/37.208/37.208/37.207 s, decode 0.301 s each, 199.0869 tok/s aggregate, `cached_tokens_all_zero: true` (`tools/c2/casper-profwin-20261214/summary.json`) |
| reader | ROCprofGUI MCP over streamable HTTP (`http://127.0.0.1:8765/mcp`, token `~/.rocprofgui/mcp/token`) — `mcp_http.py` + `pager.py`, the same path H1 used (`capture_open` needs `filePath`, `capture_query` needs `dataset=dispatches`); `evidence/open.json` is the verbatim open record |
| reader warnings | `IRPF dispatch-events chunk is TRUNCATED: the producer dropped 13478 record(s)`; timestamps are raw device ticks at 100 MHz ⇒ only relative timing is meaningful |
| paging | `dispatches.json` = **86,837** records = exactly the count the reader declares; 86,837 + 13,478 = **100,315** ≈ the ~100,315 the producer wrote, so the paging itself lost nothing |
| analysis | `analyze.py` → `evidence/analysis.json`; verbatim generated markdown in `out.md` (every number in this report is emitted by `analyze.py`, none hand-typed) |

## 2. Family map — 91 kernel names, all 91 mapped, `unclassified_kernels = []`

H1's ten families (`../h1-capture-attr/analyze.py:FAMILIES`) applied name-for-name to our kernel
names, so the two captures are bucketed identically. The `prior-parity bucket` column is the
bucket the prior lane's five-bucket classifier would give (`casper-profwin-20261214/analyze.py:7`);
`prior_parity.deviations` in `evidence/analysis.json` lists the **15** names where the two
disagree, with their milliseconds (§9). The full per-name table is in `out.md §1`.

| family | launches | busy ms | prior-parity bucket | note |
|---|---:|---:|---|---|
| moe-experts | 7,392 | 11,333.771 | moe | nvfp4 + q8_0 gate_up/down (fused, k2304/k1152, r4 + rdna4 variants), combine, wscale |
| attention | 9,537 | 8,196.358 | attention | `g_ink_attention_flash2_*` (incl. `_swa`, `_partial`, `_ts2`), `g16_ink_attn_split/combine_listed*`, `g_ink_attn_split_span_l1`, `g_attention_fallback_list`, and `g_ink_qr_prep[_lv]` (= our `inkling_attn_prep`: it stages %q/%qclip/%r/%rclip for the block, so it is attention, as in the reference map — the prior's substring rules put it in norm/other) |
| dense-matmul | 25,990 | 4,984.419 | dense/mv | `g_gemm_q8_0_store_m256_rdna4`, `g_gemm_f32_store_rdna4`, the `g_mv_*_t4_*` family, `g_ink_bf16_proj` (= our `inkling_gemm_bf16`), `g_quant_q8` and the `g_row_scale_f16*` operand-quantisation kernels (the reference fuses activation quantisation into `inkling_gemv_q8_0`/`gemm_q8_0`, so quantisation belongs to the matmul family) |
| mix-conv | 13,224 | 2,425.321 | norm/other | `g_ink_mix2/3/4/5`, `g_ink_sconv_stat_*`, `g_ink_sconvt_stat_add_*`, `g_ink_sconv_dyn_c1024` |
| norm | 10,993 | 1,381.693 | norm/other | `g_ink_rms_norm_*`, `g_ink_concat_rms*`, `g_dsp_fuse_norm`, `g_ink_add` |
| moe-router | 3,564 | 1,240.149 | moe | `g_moe_route_tr_live`, `g_ink_moe_topk`, `g_moe_bucket` |
| loop-ctrl | 3,936 | 901.316 | norm/other | `g_ink_ctrl_apply`, `g_ink_ctrl_apply_pre` (our side of the reference's `inkling_ctrl_*`) |
| kv-commit | 11,031 | 143.961 | kv-store/commit | `g_dsp_kv_store_*`, `g_ink_kv_prep_store*`, `g_ink_sconv_commit*` (+`_cap`, +`_kv`), `g_ink_sconvt_*_kv_prep_store`, `g_ink_swa_commit` — four of these lack the `kv_` substring the prior rules keyed on but are the same commit step |
| prologue | 833 | 91.244 | norm/other | `g_prep_q8_0_q4_0` (one-time weight packing), `g_token_info`, `g_ink_swa_fork_copy_all`, the copy/slot glue, `g_dsp_save_frnn` (the drafter state save) |
| head-sample-embed | 304 | 33.456 | dense/mv | `g_head_mv_t4_q8_p40`, `g_head_select`, `g_spec_rows`, `g_spec_accept` (our `inkling_sample_*`), `g_embed`, `g_dfl_tap` (the draft hidden-state tap) |
| profiler-artifact | 33 | 0.140 | norm/other | `__command_launch_counts_0` — not a model kernel, the profiler's own per-program launch-count bookkeeping dispatch; bucketed separately so `unclassified == []` **and** the family ms still add to the capture total |

Two families the reference exports have no counterpart name here and two of ours have no
counterpart there (`g_spec_*`, `g_dfl_tap`, `g_dsp_*` vs `inkling_sample_*`, `inkling_prep_spans`)
— the mapping is by function, not by string, which is exactly what §9 quantifies against the prior
lane's substring rules.

## 3. Segmentation and the row count — the number H1 got wrong

`g_embed` runs exactly once per executed program, so a program is [its embed, the next embed) —
H1's rule — and the 4 records the profiler opened on before the first embed (the one-time
`g_prep_q8_0_q4_0` + that program's `g_token_info`/`g_ink_swa_fork_copy_all`/
`g_attention_fallback_list` head group) form their own `fragment` segment, exactly as the 14,392
orphans did in the reference capture. **45 program instances from 44 anchors**, and the launch
counts reproduce both prior lanes exactly (2,146 per prefill program, 1,982 per target program,
132 per drafter program, 2,114 for a drafted step, 1,746 for the truncated tail).

| program | rows (embed grid ÷ 256) | instances | intact | launch counts seen | median busy ms | window ms | launches lost | distinct kernels |
|---|---:|---:|---:|---|---:|---|---:|---:|
| prefill | 4,096 | 33 | 23 | 2146, 2145 | 915.317 | 34–30,196 | 1 | 56 |
| decode-target | 4 | 8 | 8 | 1982, 1746 | 21.336 | 30,913–31,237 | 236 | 50 |
| decode-draft | 4 | 3 | 0 | 132 | 1.170 | 30,959–31,167 | 0 | 26 |
| fragment | n/a | 1 | 0 | 4 | 3.053 | 0–0 | 0 | 4 |

**Row proxy — three independent readings** (`row_proxy` in `evidence/analysis.json`):

1. `rows = g_embed grid_x / 256` — the reference's own rule (256 workgroups per activation row):
   4,096 for every prefill program, 4 for every decode/draft program.
2. `g_token_info` carries the program's token count **directly** in its grid (no ÷256):
   file-wide its grids are `4,096 × 66` and `4 × 19` — 33 prefill programs contribute 4,096 (two
   launches each, one anomaly at 4) and the 11 decode/draft programs contribute 4
   (`head_kernel_grid_histogram`). `g_head_select` always runs a fixed 1,024-wide grid, so it is
   not row evidence — its evidence is its name.
3. the kernel names carry the tile shape: the decode body is `g_mv_q8_0_k2304_t4_q8_r1`,
   `g_ink_moe_gu_nvfp4_w1_k2304_r4`, `g_head_mv_t4_q8_p40` — **t4/r4 = 4 tokens per launch**, one
   per session of the 4-session workload.

33 programs × 4,096 = 135,168 prefill rows vs the 133,560 prompt tokens the window measured
(+1.2 %: 33 rounds of 1,024-token chunks × 4 sessions, each session's tail padded up to a full
chunk) — the prefill side is complete. On the decode side the 8 target programs + 3 drafter
programs occupy 0.347 s, matching the harness's 0.301 s of decode; with `draft_depth 2` a target
step yields more than one sampled token per row, so the capture holds the whole decode phase
rather than a subset of 64 single-token steps.

## 4. (a) Our prefill — 33 programs, 70,817 dispatches, 30.555 s busy

Family table (full version incl. the per-family `s / 1K prompt tokens` column and the top-20
kernels in `out.md §3`; the 33-program ramp table is in `out.md §3` too — busy rises 797.9 →
1,062.6 ms across the ramp as the KV/attention cost grows with context):

| family | busy ms | % | s / 1K prompt tok | reference ms (same workload) | reference % |
|---|---:|---:|---:|---:|---:|
| moe-experts | 11,280.890 | 36.92 | 0.084463 | 14,087.028 | 35.46 |
| attention | 8,132.671 | 26.62 | 0.060892 | 13,803.600 | 34.75 |
| dense-matmul | 4,951.137 | 16.20 | 0.037071 | 6,022.993 | 15.16 |
| mix-conv | 2,418.531 | 7.92 | 0.018108 | 2,381.720 | 6.00 |
| norm | 1,375.879 | 4.50 | 0.010302 | 335.640 | 0.84 |
| moe-router | 1,238.600 | 4.05 | 0.009274 | 1,039.003 | 2.62 |
| loop-ctrl | 898.575 | 2.94 | 0.006728 | 2,024.791 | 5.10 |
| kv-commit | 140.724 | 0.46 | 0.001054 | 0.121 | 0.00 |
| prologue | 88.039 | 0.29 | 0.000659 | 30.786 | 0.08 |
| head-sample-embed | 29.333 | 0.10 | 0.000220 | 1.924 | 0.00 |
| profiler-artifact | 0.140 | 0.00 | 0.000001 | 0 | 0.00 |

Prior-parity buckets, two ways (both in `out.md §3`): derived from this map —
moe 12,519.490 (40.97 %) / attention 8,132.671 (26.62 %) / dense-mv 4,980.470 (16.30 %) /
norm-other 4,781.164 (15.65 %) / kv-store-commit 140.724 (0.46 %); and a literal re-run of the
prior lane's own six lines of rules — moe 12,519.490 / attention 7,876.577 / norm-other
7,013.427 / dense-mv 2,986.256 / kv-store-commit 158.769. Re-running their rules on *their*
segment (`rows[:70,801]`) reproduces their published numbers to 4.7e-7 relative (§9), which is
what certifies this lane's port of their classifier.

## 5. (b) Our decode steps — seven 1,982-launch target programs, one 1,746, three 132

Per-program table, the step both prior lanes quote, the drafted step and the drafter program are
all in `out.md §4`. Headline rows:

| step | launches | rows | busy ms | span ms | busy % | ms / token |
|---|---:|---:|---:|---:|---:|---:|
| all 8 target programs together | 15,620 | 32 | 170.712 | — | — | 5.335 |
| the 1,982-launch step at record 80,995 (the one H1 and the prior lane quote, 21.432 ms — reproduced to the microsecond; a drafter program follows it, so it is a *drafted* step) | 1,982 | 4 | 21.432 | 23.220 | 92.3 | **5.358** |
| that target program + its 132-launch drafter program (the prior lane's 2,114-dispatch step; they cut at `g_head_select`, we cut at `g_embed`, +0.097 ms) | 2,114 | 4 | 22.660 | 69.787 | 32.5 | 5.665 |
| a drafter program on its own | 132 | 4 | 1.182 | — | — | 0.295 |

Families of the quoted step (`out.md §4`): attention 7.844 ms (36.6 %), moe-experts 6.477
(30.2 %), dense-matmul 4.052 (18.9 %), mix-conv 0.863 (4.0 %), norm 0.727 (3.4 %),
head-sample-embed 0.525 (2.5 %), kv-commit 0.388 (1.8 %), loop-ctrl 0.342 (1.6 %), moe-router
0.187 (0.9 %), prologue 0.026 (0.1 %); the 132-launch drafter that follows adds 1.228 ms
(§5 row 2). The 45 ms span gap that
precedes each drafter program is deck-side (host) bookkeeping between the target program and the
drafter program — it is a gap, not a duration, so it never enters a family total.

## 6. (c) Side by side with the reference, same card, same 4x33K workload

| | ours (`113c95b7`) | reference (`540ca170`) | ours ÷ reference |
|---|---:|---:|---:|
| prefill device busy | 30.5545 s (70,817 dispatches, 33 programs) | 39.7276 s (91,022 dispatches, 71 intact programs) | **1.300× faster** |
| prefill s / 1K prompt tokens | 0.22877 | 0.29745 | 0.769 |
| prefill tokens/s (device) | 4,371.2 | 3,361.9 | 1.300 |
| decode step, 4 rows | 21.432 ms / 1,982 launches / 50 kernels | 22.558 ms / 882 launches / 25 kernels | 1.0525 |
| decode ms / token | 5.358 | 5.6395 | **1.0525 (they are 5.3 % dearer)** |
| harness aggregate | 199.0869 tok/s | 238.72 tok/s | 1.199 |

H1's per-family tables and this lane's are compared family-by-family in `out.md §5`
(`side_by_side`). Where the shares differ materially: our prefill spends 4.5 % on `norm` vs their
0.84 %, and 0.46 % on kv-commit vs their 0.00 % — our program materialises/commits KV per chunk
(`g_ink_*_store`, `g_dsp_kv_store_*`) where the reference fuses the append into the attention
block; and their `loop-ctrl` is 5.10 % vs our 2.94 % (5 kernels vs our 2).

## 7. (d) TTFT decomposition (ours) and what the bundle cannot say

| stage | value | source |
|---|---|---|
| service start → instance ready | 22:29:14Z → 22:29:23Z (9 s of load/compile) | `tmp/profwin-20261214/driver.log` |
| instance ready → workload start | 0 s (same second) | `driver.log` |
| submit → first dispatch | 0.000 s by construction — capture t0 **is** the first dispatch; the log's 1 s resolution bounds the real value at < 1 s | `evidence/open.json`, `driver.log` |
| prefill window | wall 30.879 s, device busy 30.555 s (**98.95 %**), idle 0.324 s | `analyze.py §6` |
| prefill → decode gap | 1 µs | `analyze.py §6` |
| decode window | wall 0.347 s, device busy 0.174 s (8 target + 3 draft programs) | `analyze.py §6` |
| reported TTFT / full | 37.208 s / 37.5095 s (`summary.json` rows) | `summary.json` |
| capture | span 31.260 s, busy 30.732 s (98.31 %), idle 0.528 s | `evidence/analysis.json §bundle` |
| reference, same workload | TTFT 29.84 s ×3 / 40.10 s ×1; phase B wall 39.745 s, busy 39.374 s (99.07 %) | `../h1-capture-attr/evidence/analysis.json → ttft` |

So of the 37.208 s our harness called TTFT, the bundle accounts for 30.555 s of device-busy
prefill (+0.324 s of measured idle inside the prefill window). **Limits** (stated in full in
`out.md §6`): (i) the bundle's 31.260 s span is 6.25 s shorter than the harness's 37.5 s wall —
device ticks at a nominal 100 MHz are not the harness clock, and the response delivery after the
last dispatch is not in the bundle, so every number here is the device-side share; (ii) the
capture is truncated (13,478 records dropped ⇒ 236 lost launches in the decode tail), so
measured idle is a lower bound; (iii) no host-side timestamps exist in IRPF dispatch-event
bundles, so submit→first-dispatch cannot be measured, only bounded.

## 8. Correcting H1's per-token verdict

The correction was appended in place to `../h1-capture-attr/REPORT.md` as
**“Correction 2026-12-15T04:23Z — the per-token decode verdict (§6 “Row width”, the §6 Verdict
paragraph, the §7 closing sentence) and the “~4.7×” figure are retracted”** (lines 1–436, the
whole original report, left visible; the block declares itself the superseding source for those
claims). The text below is the
same correction, restated with this lane's derivations.

H1 (`../h1-capture-attr/REPORT.md`) states: *"the reference is ~3.8× cheaper per decode token
(5.64 vs 21.43 ms/token)"* and, on the throughput metric, ~4.7×.

* **The row count is the whole story.** Our decode program executes 4 rows per launch (t4/r4 tile
  shapes, `g_token_info` grid = 4, 33 prefill programs of 4,096 = 4 sessions × 1,024-token
  chunks) exactly like the reference's 4-row step. Dividing our step by 1 while dividing theirs
  by 4 is the error: `21.432 / 5.6395 = 3.80` reproduces their claim arithmetically.
* Correct comparison (both 4 rows/step): **ours 21.432 ms → 5.3581 ms/token; reference 22.558 ms
  → 5.6395 ms/token; ratio 1.0525** — the reference is 5.3 % **more** expensive per token, not
  3.8× cheaper. Including our drafter program (the 2,114-launch drafted step, 22.660 ms) the two
  are within 0.5 % (5.665 vs 5.6395).
* The aggregate-number version is the same class of error: 4.7× = 238.72 (the reference's
  **4-stream** aggregate) ÷ 49.76 (our **per-stream** rate). Like-for-like, 238.72 ÷ 199.0869 =
  **1.20×** in the reference's favour, and 3,361.9 vs 4,371.2 device tokens/s = 1.30× in **ours**
  for prefill.
* Also worth correcting in the same place: H1's "our 1,982 / 50 / 21.43 ms (35.8 % / 31.1 %)"
  family shares are the prior lane's substring-bucket numbers for a *different* program cut (span
  23.194 ms / 92.4 %, cut on `g_head_select`; the program itself measures 23.220 ms / 92.3 %); on
  the reference's classifier the same step is attention 36.6 % / MoE 30.2 % / dense-matmul 18.9 %
  (§5), and the `norm` share they attribute (12.4 %) is 3.4 % once `g_row_scale_*`,
  `g_ink_bf16_proj` and `g_dfl_tap` are moved to the families the reference uses.
* Their §7 also inherits the error ("our decode is ~4× slower per token" → 1.0525×) and its
  3,407 tok/s reference prefill rate divides 134,144 *rows* by 39.7276 s where its own
  prompt-token base is 133,560 (→ 3,361.9 tok/s; ours 4,371.2) — the 1.30× prefill advantage
  stands either way.
* **Their finding 5, answered:** our capture holds 8 target programs (7 × 1,982 + 1 × 1,746) and
  3 drafter programs (132 each) = 16,016 decode dispatches in a 0.347 s window, not the 7 steps
  the prior lane tabulated; 8 steps × 4 rows × (`draft_depth 2` ⇒ 2 sampled tokens per row)
  = 64 tokens = exactly the workload's 4 sessions × 16 tokens.

## 9. Cross-checks (all in `evidence/analysis.json → crosschecks`)

| check | result |
|---|---|
| sha256 of the local bundle equals the controller value | `true` |
| every one of the 91 kernel names is in the family map | `unclassified_kernels: []` |
| family launch counts equal the record count | 86,837 = 86,837 `true` |
| the program partition covers every record | 70,817 prefill + 4 fragment + 16,016 decode = 86,837 `true` |
| family ns sum equals the prefill segment ns | 30,554,519,473 = 30,554,519,473 `true` (exact, not rounded) |
| this lane's port of the prior classifier vs their published prefill numbers | bucket set identical; max relative difference **4.73e-7** (1.7 ms over 30.56 s) — the residue between their paged copy of the bundle and ours, not a classification difference |
| their 1,982-launch step at record 80,974 = 21.432 ms | reproduced exactly (their `span_ms` 23.194 vs our 23.220 because they cut on `g_head_select`, we cut on `g_embed`) |

## 10. Caveats

* Device ticks at 100 MHz; only relative timing inside the capture is meaningful (reader
  warning). No waves, no ISA, no hardware counters in IRPF dispatch-event bundles.
* The capture is truncated (13,478 records dropped). Every table here is a retained-record table;
  family *shares* are retained-set shares, and measured idle is a lower bound.
* The row-per-program reading (§3) is an inference from launch grids + kernel names + the window's
  own token counts. The launch-level tables (counts, durations, families) do not depend on it;
  only the per-token normalisation in §5/§8 does.
* One window, one program, one card. `dispatches.json` (20 MB) and `step.irpf` (8.9 MB) stay
  uncommitted per the prior lanes' policy; `evidence/open.json` + `evidence/bundle.sha256` +
  `analyze.py` + `out.md` + `evidence/analysis.json` are the committed record of this lane.

## Friction

**Unclear directions**

* "10-family-style map" has no bucket for a *non-kernel* record: `__command_launch_counts_0`
  (33 records, 0.140 ms) is the profiler's own bookkeeping dispatch. Putting it in `norm/other`
  (what the prior rules do) pollutes a model family with profiler time; the spec offers no
  alternative, so this lane added an 11th bucket (`profiler-artifact`) — that keeps
  `unclassified == []` and the accounting exact while not lying about `norm`.
* "the clean 1,982-launch step" is not unique: the file has seven 1,982-launch target programs,
  and the 21.432 ms figure the task quotes belongs to the one at record 80,995 — which is a
  *drafted* step (a drafter program follows it), not a clean one. The earlier report's "clean"
  label came from cutting on `g_head_select`. Both the single program and the 2,114-launch pair
  are now tabulated so no reader has to guess which step a number came from.
* The task says to reuse "the family map idea", but the reference's map and our prior lane's
  substring rules disagree on 15 of our 91 names (2,299.6 ms = 7.5 % of the capture's device-busy
  ms, including 566.7 ms of `g_ink_bf16_proj` and 838.0 ms of `g_row_scale_f16_live_lv`). Which of
  the two is authoritative was a judgement call: this lane follows *function* (the reference's
  semantics) and reports both, rather than silently picking one.

**Surprising defaults**

* The `mcp_http.py` shipped by the prior lane calls `capture_open(path)` while the server requires
  `filePath` (H1 already found this); this lane inherited H1's fixed copy, but the prior copy is
  still broken and the skill still documents the wrong signature.
* An 8.9 MB bundle pages out to 20 MB of JSON and there is no server-side aggregate, so every
  lane re-pages the whole bundle to rebuild tables.
* TRUNCATED is the default even with the recommended flush: 13,478 records (13.4 % of the stream)
  were dropped by the producer ring, and the reader does not say which ones, so a later lane
  cannot tell a missing launch from a short one without the launch census.

**Missing tooling**

* No shared family-classifier library: three lanes now hold three hand-written `analyze.py`
  classifiers over the same pair of bundles. A single library keyed by *the program's exported
  kernel list* (per program, per SDK) would end the re-derivation and make the "which bucket does
  `g_ink_bf16_proj` belong to" question answerable once.
* No tool prints a program's expected launch census (per-kernel launch counts) from program IR.
  With it, `intact`/`missing_n` would be a lookup instead of a gap heuristic + a modal guess, and
  the 236 lost launches of the truncated tail would be attributable to named kernels.
* The capture procedure records no host-side timestamp, so the bundle's clock can never be joined
  to the harness's (6.25 s unexplained here). `pager.py`/`mcp_http.py` and the summary should both
  record `capture_open`'s own absolute start time.

## Pre-existing findings (max 5)

1. **H1's per-token verdict is wrong** — "the reference is ~3.8× cheaper per decode token (5.64
   vs 21.43 ms/token)" divides our 4-row step time by 1 and the reference's by 4; correct is
   5.358 vs 5.6395 ms/token (reference 5.3 % dearer). The same class of error gives the "4.7×"
   throughput claim (4-stream ÷ per-stream = 1.20×). `../h1-capture-attr/REPORT.md` should be
   annotated/corrected from this lane's §8.
2. **The prior lane's prefill segment is not a program set** —
   `tools/c2/casper-profwin-20261214/evidence/analysis.json` uses `rows[:70,801]`, which cuts the
   last prefill program at its `g_head_select` (20 records of that program's tail are counted as
   prefill, and their `decode_steps` list then contains 7 steps while the file contains 11
   decode/draft programs). Their totals are reproducible (§9) but the segmentation should be
   per-program, as in `analyze.py:programs_of`.
3. **The reference lane's exported-kernel list is still wrong** (their own finding 2) and this
   lane adds to it: the `g_*` name set on our side exists in three places (program IR, prior lane's
   classifier, this map) with no generator; 3 of our names exist only in one lane's rules.
4. **`__command_launch_counts_0` is emitted into the kernel dispatch stream** by the profiler and
   therefore lands in model-family buckets whenever a substring classifier is used. It should be
   tagged or filtered at the producer.
5. **6.25 s of the profiled window are outside the bundle** (span 31.260 s vs harness 37.5 s) with
   no mechanism on record: the driver log has 1 s resolution and the bundle carries only relative
   ticks. Either the tick frequency is not 100 MHz for this bundle or 6.25 s of work produced no
   dispatches. Worth an investigation on the capture procedure before further paired-window lanes
   compare device-busy seconds to harness seconds.

## Correction 2026-12-17T13:26Z — §6's ratio column header is inverted for the busy row, and the 1.300× / 3,361.9-tok/s reference prefill figure used the total-phase denominator; the same-workload figures are 1.288× / 3,394.0 tok/s

Filed by lane W34-A. The whole original report above is preserved verbatim; this block
supersedes §6's "ours ÷ reference" column reading for the prefill rows and the 1.30× figure
quoted in §8 ("1.30× in ours for prefill", "the 1.30× prefill advantage stands either way").

1. **Header (§6 table).** The ratio column is headed "ours ÷ reference", but the busy row's
   cell ("1.300× faster") is reference ÷ ours: 39.7276 / 30.5545 = 1.300. Ours ÷ reference on
   that row is 0.769. (The tokens/s row's 1.300 — 4,371.2 / 3,361.9 — is ours ÷ reference and
   equals the busy row's reciprocal because tokens = const/busy; the header describes one row
   and not the other. The underlying fact both rows carry — our prefill device time is ~1.30×
   the reference's — is correct as measured.)
2. **Denominator (§6 table, §8 quotes).** The 39.7276 s reference prefill busy is the *total*
   of the h1 capture's prefill phases: 39.352327 s of 4×33K (`prefill.by_phase.B_4x33K.busy_s`,
   66 programs / 84,612 dispatches) **plus** 0.37528 s of c4_steady startup
   (`A_startup_c4_steady`, 5 programs / 6,410 dispatches). Dividing the 133,560-token 4×33K
   base by the total attributes 0.95% of a different workload's time to this one: the
   reference's same-workload rate is **3,394.0 tok/s** (133,560 / 39.3523), not 3,361.9, and
   the ratio is **1.288**, not 1.300 (device busy: 39.3523 / 30.5545 = 1.288; tokens/s:
   4,371.2 / 3,394.0 = 1.288). §8's "stands either way" survives as direction; the number is
   1.288.

The FINAL report §4/§7 now carries the same-workload figures (39.3523 s subset, 3,394.0
tok/s, 1.288) and states all three reference prefill numbers (subset 39.3523, full phase B
39.374, total 39.7276); the 0.776 device-busy ratio (full phase B) is unchanged. Bound as
figure `prefill_tput_ref_same_workload` in `records/final-report-figures-20261217.json`.
