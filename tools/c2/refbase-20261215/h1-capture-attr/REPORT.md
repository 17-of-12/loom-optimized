---
status: reference
owner: engine
---

# H1 — every dispatch of the reference R9700 capture accounted for: 1,499 program instances,
1,259,104 records, 61.48 s device busy of a 68.87 s span; prefill 39.73 s (MoE 35.5 % /
attention 34.7 %) and a 4x33K decode step of 882 launches / 25 kernels / 22.56 ms
(attention 42.8 % / MoE 42.2 %) — vs our 1,982 / 50 / 21.43 ms (35.8 % / 31.1 %) (2026-12-15)

Work dir: `tools/c2/refbase-20261215/h1-capture-attr/`. Companion lane: the reference window
itself is `tools/c2/refwin-20261214/REPORT.md`; the capture of **our** program on the same card
is `tools/c2/casper-profwin-20261214/` (program `113c95b7…`, `draft_depth 2`). This lane only
analyzes the reference bundle; nothing was deployed or restarted.

## 1. Provenance

| item | value |
|---|---|
| bundle | `ref-step.irpf` (local copy in this dir), 112,510,679 B |
| sha256 | `c8704c5e9db52e06a6da5ed2b8ea1168503833445cfbd30db10508bf2433596e` — re-verified with `sha256sum` after the scp from `austinsr@192.168.4.15:/home/austinsr/refwin-20261214/ref-step.irpf`; recorded in `evidence/bundle.sha256`. The binary and the derived `dispatches.json` (275 MB) are **not committed** (same policy as the prior lane). |
| producer | reference program `540ca170`, `--preset=chat-r9700`, casper GPU 1, window 2026-12-15T00:14:18Z |
| workload of the window | `c4_steady` (4 streams × 400 tokens, 229.8 tok/s, plus 3 warmup runs 229.4/228.4/227.7) then `4x33K` (4 sessions × 33,390 prompt tokens, `--max-new 16`, temp 0, seed 7; 238.72 tok/s aggregate, TTFT 29.84 s ×3 / 40.10 s ×1). The reference has **no draft path** (undrafted). |
| reader | ROCprofGUI MCP over streamable HTTP (`http://127.0.0.1:8765/mcp`, token `~/.rocprofgui/mcp/token`) — `mcp_http.py` (copied from the prior lane, adapter-namespace-safe form) + `pager.py`; `capture_open` → capture id **2**, `HRX native profile · IRPF 2.0`, declared 1,259,104 dispatches (`evidence/open.json`), then `capture_query dataset=dispatches` paged to `dispatches.json` in 1,260 pages / 31 s (`pager.log`) |
| reader warnings | `IRPF dispatch-events chunk is TRUNCATED: the producer dropped 271394 record(s)`; timestamps are raw device ticks at 100 MHz ⇒ only relative timing is meaningful; no waves/ISA/counters in these bundles |
| analysis | `analyze.py` → `evidence/analysis.json`; verbatim generated markdown in `out.md` |

Paged records = 1,259,104 = exactly the declared count, so the paging lost nothing; the 271,394
dropped records were dropped by the driver ring before the bundle was written (§7).

## 2. Family map (the reason the prior classifier could not be reused)

`tools/c2/casper-profwin-20261214/analyze.py` classifies on substrings of **our** kernel names
(`moe`, `g_mv_`, `g_gemm`, `g_head`, `kv_`, `swa_`, `attention`). The reference exports a
different namespace (`inkling_attn_*`, `inkling_experts_*`, `inkling_ctrl_*`, `inkling_mix_*`,
`inkling_conv_*`, `inkling_router_*`, `inkling_gemv/gemm/gemm_q8_0/head/embed/sample/…`), so a
literal re-run would put ~all reference time in `norm/other`. `analyze.py` therefore maps every
observed name explicitly, in ten detailed families plus the five prior-parity buckets. All 35
names present in the capture are mapped (`unclassified_kernels: []`); four names the program
exports but that never executed in this window (`inkling_experts_gate_up_w64`,
`inkling_experts_down_w64`, `inkling_gemv_split`, `inkling_mix_norm`) and three more
(`inkling_attn_conv_commit`, `inkling_attn_kv_append`, `inkling_attn_merge`) are listed in the
map with zero records.

| family | kernels | launches | busy ms | prior-parity bucket |
|---|---|---:|---:|---|
| moe-experts | `inkling_experts_combine, inkling_experts_down, inkling_experts_down_wmma, inkling_experts_gate_up, inkling_experts_gate_up_wmma, inkling_experts_routes` | 203,888 | 25,853.526 | moe |
| attention | `inkling_attn_post, inkling_attn_prep, inkling_attn_tile, inkling_gemv_attn_group` | 332,514 | 18,522.725 | attention |
| dense-matmul | `inkling_gemm_bf16, inkling_gemm_q8_0, inkling_gemv_q8_0` | 90,456 | 7,944.140 | dense/mv |
| mix-conv | `inkling_conv_res, inkling_conv_res_combine, inkling_mix_states` | 276,789 | 3,624.194 | norm/other |
| loop-ctrl | `inkling_ctrl_apply, inkling_ctrl_apply_z, inkling_ctrl_down, inkling_ctrl_down_msg, inkling_ctrl_z` | 135,836 | 3,112.300 | norm/other |
| moe-router | `inkling_router_decode, inkling_router_logits, inkling_router_select` | 134,426 | 1,849.664 | moe |
| norm | `inkling_rms_norm, inkling_rms_norm_cols` | 73,396 | 473.104 | norm/other |
| head-sample-embed | `inkling_embed_q8_0, inkling_head_norm, inkling_head_select, inkling_sample_draw, inkling_sample_rows, inkling_sample_stats` | 7,584 | 56.549 | dense/mv |
| prologue | `inkling_fork_state, inkling_prep_spans` | 2,998 | 38.212 | norm/other |
| kv-commit | `inkling_conv_commit` | 1,217 | 2.071 | kv-store/commit |

Mapping decisions that are judgement calls, stated explicitly:
`inkling_gemv_attn_group` → **attention** (it is the grouped K/V-read gemv of the attention
block — 48 calls per decode step, one per layer, paired 1:1 with `attn_prep`/`attn_post`; the
prior rules would have read `g_mv_…` as dense/mv); `experts_*_wmma` → **moe-experts** (the
WMMA-shaped variants of gate_up/down, chosen by the program per shape); the loop-controller and
conv/state-mixing families → **norm/other** (as the prior rules do for `g_ink_ctrl_apply` and
`g_ink_mix*`/`g_ink_sconv_*`); `head/select/sample/embed` → **dense/mv** (the prior rules put
`g_head_mv_t4_q8_p40` in dense/mv and the embed/sample glue in norm/other — the reference fuses
them into 6 launches per step, 0.08 % of the step, so the split does not matter);
`conv_commit` → **kv-store/commit** (the analogue of `g_ink_kv_*_store_swa_ring`).

## 3. Segmentation — there is no single "the decode step" in this capture

The reference dispatches **a different program per activation-row count**, so the stream splits
into 1,499 program instances (one `inkling_embed_q8_0` — and one `inkling_prep_spans` — per
executed program; used as the anchor, which is what the prior lane did with `g_head_mv_t4_q8_p40`):

| program | embed/rms_norm grid | instances | intact | launch counts seen | median busy ms | window ms | launches lost | distinct kernels |
|---|---:|---:|---:|---|---:|---|---:|---:|
| decode | 1024 × 1 × 1 | 1,409 | 1,119 | 882, 568, 168 | 16.610 | 215–58,730 | 88,806 | 25 |
| prefill | 524288 × 1 × 1 | 65 | 65 | 1,282 | 603.707 | 28,633–67,655 | 0 | 28 |
| decode | 256 × 1 × 1 | 18 | 14 | 786, 456, 166, 784 | 11.645 | 47–68,862 | 1,282 | 25 |
| prefill | 65536 × 1 × 1 | 3 | 3 | 1,282 | 79.036 | 134–21,498 | 0 | 28 |
| prefill | 8192 × 1 × 1 | 1 | 1 | 1,282 | 45.431 | 0 | 0 | 28 |
| prefill | 16384 × 1 × 1 | 1 | 0 | 1,282 | 67.099 | 14,286 | 0 | 28 |
| prefill | 32768 × 1 × 1 | 1 | 1 | 1,282 | 73.447 | 14,364 | 0 | 28 |
| prefill | 262144 × 1 × 1 | 1 | 1 | 1,282 | 301.834 | 68,378 | 0 | 28 |

Two program shapes only — a **gemm program** (`inkling_gemm_q8_0` + `gemm_bf16` +
`experts_*_wmma`, 1,282 launches, multi-token) and a **gemv program** (`inkling_gemv_q8_0` +
`gemv_attn_group` + `experts_*`, 882 or 786 launches). Every other launch count
(568 / 456 / 168 / 166 / 784) is a *truncated copy*: those instances are 100 % holey (their
kernel sequence is the same program prefix with a hole in it), never a distinct shape. The
capture contains **no** `inkling_gemv_split` and no `draft`/`verify`-shaped program, confirming
the reference is single-token-per-row and undrafted.

**Activation-row proxy.** `inkling_embed_q8_0`'s grid equals `inkling_rms_norm`'s grid in
1,499/1,499 instances, and rms-norm launches one workgroup per activation row, so the grid is
the program's row count. Reading 256 workgroups per row: the 72 prefill programs cover
**135,136 rows** against the **133,560** prompt tokens the window measured (4 sessions ×
33,390 + the c4_steady prompts) — **+1.2 %**, and the 1,427 decode programs cover **5,654
rows** against the **6,464** tokens measured (6,400 c4_steady + 64 4x33K) — **87 %**,
close to the reader's own record-retention rate (1,259,104 / 1,530,498 = 82 %). The
alternative reading (1,024 workgroups per row) would put 1,413 decode tokens in a window that
measured 6,464 (22 %), contradicting the capture's own completeness — so the 882-launch decode
program is a **4-row** step (one token per stream) and the 786-launch one a **1-row** step. The
4-row reading also reproduces the timings: 1,130 intact 4-row steps × 16.887 ms ≈ 19.1 s plus
the prefill of the same window ≈ the reported 4 × 6.91 s = 27.64 s of c4_steady at 79 %
retention, and the 4x33K decode burst measured in §6 (330 ms of device time across its 16
programs) is consistent with the reported 64-token decode of 0.268 s.

## 4. Phases

| phase | start | end | programs | shape mix | dispatches | device busy s | % of window |
|---|---:|---:|---:|---|---:|---:|---:|
| A — startup + c4_steady (4 streams × 400 tokens, 4 runs incl. warmups) | 0.000 s | 28.633 s | 1,407 | 7 prefill / 1,400 decode | 1,154,376 | 22.148 | 77.3 % |
| B — 4x33K chunked prefill + its decode burst | 28.633 s | 68.378 s | 80 | 65 prefill / 15 decode | 96,246 | 39.374 | 99.1 % |
| C — tail (the 4th session's solo decodes) | 68.378 s | 68.874 s | 13 | 1 prefill / 12 decode | 9,762 | 0.427 | 86.2 % |

Phase boundaries are structural, not assumed: phase A ends at the first 524288-row prefill
program (t = 28,633 ms), i.e. when the 4x33K requests were submitted — 28.63 s into a process
whose measured c4_steady cost is 4 runs × 6.91 s = 27.64 s; phase B ends at the last 4x33K
prefill program (68,378 ms) ≈ the reported 40.10 s TTFT of the fourth session; phase C is the
1-row (786-launch) decodes of that fourth session at 91.45 tok/s (11.6 ms/step ≈ the 10.9 ms
the reported rate implies).

## 5. (a) Prefill — 71 intact prefill programs, 91,022 dispatches, 39.728 s device busy

Detailed families (retained-record shares; §8 accounts for the records the ring dropped):

| family | busy ms | % | launches |
|---|---:|---:|---:|
| moe-experts | 14,087.028 | 35.46 | 13,632 |
| attention | 13,803.600 | 34.75 | 13,632 |
| dense-matmul | 6,022.993 | 15.16 | 25,063 |
| mix-conv | 2,381.720 | 6.00 | 17,253 |
| loop-ctrl | 2,024.791 | 5.10 | 10,224 |
| moe-router | 1,039.003 | 2.62 | 6,816 |
| norm | 335.640 | 0.84 | 3,763 |
| prologue | 30.786 | 0.08 | 142 |
| head-sample-embed | 1.924 | 0.00 | 426 |
| kv-commit | 0.121 | 0.00 | 71 |

Prior-parity buckets:

| prior-parity bucket | busy ms | % | launches |
|---|---:|---:|---:|
| moe | 15,126.031 | 38.07 | 20,448 |
| attention | 13,803.600 | 34.75 | 13,632 |
| dense/mv | 6,024.918 | 15.17 | 25,489 |
| norm/other | 4,772.937 | 12.01 | 31,382 |
| kv-store/commit | 0.121 | 0.00 | 71 |

Top 15 prefill kernels:

| kernel | launches | busy ms | µs/call | family |
|---|---:|---:|---:|---|
| `inkling_attn_tile` | 6,816 | 13,001.451 | 1,907.49 | attention |
| `inkling_experts_gate_up_wmma` | 3,360 | 8,342.120 | 2,482.77 | moe-experts |
| `inkling_gemm_q8_0` | 20,448 | 5,752.783 | 281.34 | dense-matmul |
| `inkling_experts_down_wmma` | 3,360 | 4,679.720 | 1,392.77 | moe-experts |
| `inkling_mix_states` | 10,437 | 1,503.824 | 144.09 | mix-conv |
| `inkling_ctrl_down` | 3,408 | 1,011.012 | 296.66 | loop-ctrl |
| `inkling_router_logits` | 3,408 | 938.696 | 275.44 | moe-router |
| `inkling_conv_res` | 6,816 | 877.897 | 128.80 | mix-conv |
| `inkling_experts_combine` | 3,408 | 853.682 | 250.49 | moe-experts |
| `inkling_ctrl_apply` | 3,408 | 799.513 | 234.60 | loop-ctrl |
| `inkling_attn_prep` | 3,408 | 758.280 | 222.50 | attention |
| `inkling_rms_norm_cols` | 1,988 | 289.497 | 145.62 | norm |
| `inkling_ctrl_z` | 3,408 | 214.266 | 62.87 | loop-ctrl |
| `inkling_experts_routes` | 3,408 | 181.421 | 53.23 | moe-experts |
| `inkling_gemm_bf16` | 4,544 | 172.284 | 37.91 | dense-matmul |

Split by phase (both tables in `evidence/analysis.json`):

| prefill subset | programs | dispatches | busy s | top families (%) |
|---|---:|---:|---:|---|
| A — the c4_steady prompts (32…256-row programs) | 5 | 6,410 | 0.375 | moe-experts 68.0, dense-matmul 18.5, mix-conv 4.0, loop-ctrl 3.1, attention 3.2 |
| B — the 4x33K chunked prefill (65 × 2,048-row chunks + the 1,024-row remainder) | 66 | 84,612 | 39.352 | moe-experts 35.5, attention 34.8, dense-matmul 15.1, mix-conv 6.0, loop-ctrl 5.1, moe-router 2.6 |

## 6. (b) Decode steps — seven launch counts, two real shapes

| launches | embed/rms grid | instances | intact | min busy ms | median busy ms | max busy ms | median span ms | distinct kernels |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 882 | 1024 × 1 × 1 (4 rows) | 1,130 | 1,119 | 11.838 | 16.887 | 23.575 | 17.936 | 25 |
| 568 | 1024 × 1 × 1 (4 rows) | 276 | 0 | 7.029 | 10.066 | 13.492 | 34.462 | 19 |
| 786 | 256 × 1 × 1 (1 row) | 14 | 13 | 8.889 | 11.647 | 11.948 | 12.612 | 25 |
| 168 | 1024 × 1 × 1 | 3 | 0 | 2.255 | 2.300 | 2.331 | 40.123 | 17 |
| 456 | 256 × 1 × 1 | 2 | 0 | 4.715 | 5.445 | 6.174 | 22.799 | 19 |
| 166 | 256 × 1 × 1 | 1 | 0 | 2.537 | 2.537 | 2.537 | 37.801 | 17 |
| 784 | 256 × 1 × 1 | 1 | 1 | 11.647 | 11.647 | 11.647 | 12.187 | 23 |

The 882-launch program dominates (1,130 intact instances, median 16.887 ms busy) because it is
the batched 4-row decode that serves all four streams at once. Its busy time is bimodal by
context — 16.887 ms median in the c4_steady phase (short contexts) and 20.6–23.6 ms in the
4x33K phase (58,403–58,755 ms, 16 programs: 13 intact + 3 truncated) — which is the expected
context-length effect on the KV reads. The two shapes differ in exactly the way the row reading
predicts: the 4-row program launches 96 `attn_tile` and 96 `conv_res` (2 per layer) plus
`experts_combine`, while the 1-row program launches 48 `attn_tile`, 48 `conv_res` and
`conv_res_combine` (1 per layer each); every row-independent count is identical in both
(`mix_states` 99, `gemv_q8_0` 49, `gemv_attn_group`/`attn_prep`/`attn_post`/`router_logits`/
`router_decode`/`experts_gate_up`/`experts_down`/`ctrl_down_msg`/`ctrl_apply_z` 48 each,
`rms_norm_cols` 28, `rms_norm` 25) — the 96-vs-48 tile counts are the row width showing up in
the launch grid.

**Representative step** (the shape that answers "what does the reference spend on a 33,390-token
context"): the 882-launch step at t = 58,561.746 ms, median of the 13-intact-instance 4x33K
decode burst — 882 launches · **25 distinct kernels** · **22.558 ms device busy** · span 23.672 ms
(**95.3 %** busy) · median inter-dispatch gap **680 ns** · max gap 425,610 ns.

| family | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 9.651 | 42.78 | 240 |
| moe-experts | 8.909 | 39.49 | 144 |
| dense-matmul | 1.539 | 6.82 | 49 |
| mix-conv | 0.948 | 4.20 | 195 |
| loop-ctrl | 0.786 | 3.48 | 96 |
| moe-router | 0.608 | 2.69 | 96 |
| norm | 0.094 | 0.42 | 53 |
| head-sample-embed | 0.018 | 0.08 | 6 |
| prologue | 0.005 | 0.02 | 2 |
| kv-commit | 0.002 | 0.01 | 1 |

| prior-parity bucket | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 9.651 | 42.78 | 240 |
| moe | 9.516 | 42.18 | 240 |
| norm/other | 1.833 | 8.12 | 346 |
| dense/mv | 1.557 | 6.90 | 55 |
| kv-store/commit | 0.002 | 0.01 | 1 |

| kernel | launches | busy ms | µs/call | family |
|---|---:|---:|---:|---|
| `inkling_attn_tile` | 96 | 6.852 | 71.38 | attention |
| `inkling_experts_gate_up` | 48 | 5.780 | 120.43 | moe-experts |
| `inkling_experts_down` | 48 | 3.074 | 64.04 | moe-experts |
| `inkling_gemv_attn_group` | 48 | 2.146 | 44.71 | attention |
| `inkling_gemv_q8_0` | 49 | 1.539 | 31.40 | dense-matmul |
| `inkling_mix_states` | 99 | 0.760 | 7.68 | mix-conv |
| `inkling_attn_post` | 48 | 0.524 | 10.92 | attention |
| `inkling_ctrl_down_msg` | 48 | 0.491 | 10.22 | loop-ctrl |
| `inkling_router_logits` | 48 | 0.339 | 7.05 | moe-router |
| `inkling_ctrl_apply_z` | 48 | 0.295 | 6.15 | loop-ctrl |
| `inkling_router_decode` | 48 | 0.269 | 5.61 | moe-router |
| `inkling_conv_res` | 96 | 0.188 | 1.96 | mix-conv |
| `inkling_attn_prep` | 48 | 0.128 | 2.67 | attention |
| `inkling_experts_combine` | 48 | 0.054 | 1.13 | moe-experts |
| `inkling_rms_norm_cols` | 28 | 0.052 | 1.86 | norm |

The second real shape (1-row decode, 786 launches; sample idx 1,284:2,070 at 47.325 ms, 9.040 ms
busy, 25 kernels — group median 11.647 ms) is in `evidence/analysis.json` →
`other_decode_shapes`: `experts_gate_up` 48 calls / 2.279 ms and `attn_tile` 48 calls / 0.299 ms,
so at short context the attention kernels cost 0.3 ms where the 33,390-token step costs 6.85 ms,
and the expert cost is unchanged. Attention cost scales with context, the expert cost does not.

### Side by side with our program on the same card (`casper-profwin-20261214`, `113c95b7…`)

| metric (single-token decode step, 33,390-token context) | reference `540ca170` | ours `113c95b7` |
|---|---:|---:|
| launches in the step | 882 | 1,982 |
| distinct kernels | 25 | 50 |
| device busy | 22.558 ms | 21.432 ms |
| span (start→end) | 23.672 ms | 23.194 ms |
| busy / span | 95.3 % | 92.4 % |
| median inter-dispatch gap | 680 ns | 680 ns |
| max gap | 425.6 µs | 255 µs |
| attention | 42.78 % (9.651 ms) | 35.83 % (7.679 ms) |
| moe (experts+router) | 42.18 % (9.516 ms) | 31.10 % (6.665 ms) |
| dense/mv | 6.90 % (1.557 ms) | 20.23 % (4.336 ms) |
| norm/other | 8.12 % (1.833 ms) | 12.36 % (2.649 ms) |
| kv-store/commit | 0.01 % (0.002 ms) | 0.48 % (0.103 ms) |

Reading of the comparison (three facts, not a ranking):

1. **Launch structure.** The reference spends 18.4 launches per layer (882 / 48 layers) against
   our 41.3 (1,982 / 48) — and its step serves 4 rows to our 1. The full per-kernel census of the
   reference step (25 kernels): `mix_states` 99, `attn_tile` 96, `conv_res` 96, `gemv_q8_0` 49,
   then 48 each of `gemv_attn_group`, `attn_prep`, `attn_post`, `router_logits`, `router_decode`,
   `experts_gate_up`, `experts_down`, `experts_combine`, `ctrl_down_msg`, `ctrl_apply_z`, plus
   `rms_norm_cols` 28, `rms_norm` 25 and 7 singleton launches (`embed_q8_0`, `prep_spans`,
   `fork_state`, `head_norm`, `head_select`, `sample_stats/rows/draw`, `conv_commit`).
   Ours buys the same 48 layers with 50 kernels, and the extra launches are concentrated in
   dense matmul: 495 `dense/mv` launches (`g_mv_q8_0_k2304` 240, `g_mv_f32_k4608` 96,
   `g_mv_q8_0_k3072` 48, `g_mv_f32_k2304` 48, `g_quant_q8` 52, `g_ink_bf16_proj` 64, …) against
   the reference's 49 `inkling_gemv_q8_0`.
2. **Where the time goes.** The reference concentrates 85 % of the step in two families
   (attention 42.8 + MoE 42.2) and leaves 6.9 % for dense matmul; we spend 20.2 % on dense/mv.
   Our `dense/mv` excess (4.336 ms vs 1.539 ms) is the direct cost of those 495 small gemv
   launches — 8.7 µs each on average against the reference's 31.4 µs for a gemv that covers all
   four rows at once.
3. **Row width.** The reference step serves 4 rows (one token per session) in 22.558 ms ⇒
   5.64 ms/token; our step serves 1 row in 21.432 ms ⇒ 21.43 ms/token (and with
   `draft_depth 2` the alternating 2,114-launch shape emits more than one token per step).

**Verdict — where the reference is faster and where it is slower.** The reference is faster per
output token on decode by ~3.8× in device time (5.64 vs 21.43 ms/token at 33,390-token context),
and ~4.7× per token on the aggregate metric its harness reports (238.72 vs 199.09 tok/s) — but
the mechanism is batching, not faster kernels: the reference's step covers 4 rows in 22.558 ms
where ours covers 1 row in 21.432 ms — 4× the work for 5 % more device time — and it spreads
that work over 2.25× fewer launches, which is why our `dense/mv` share (4.336 ms / 20.2 %,
495 launches) is three times the reference's (1.539 ms / 6.9 %, 49 launches) while our attention
and MoE shares are *lower* (35.8/31.1 vs 42.8/42.2). Ours is faster on prefill: 4,365 tok/s vs
3,407 tok/s (§7).

## 7. (c) TTFT / prefill wall vs device busy

| metric | value | source |
|---|---|---|
| capture span | 68.874 s | `evidence/open.json` end, `analyze.py` |
| device busy (sum of dispatch durations) | 61.476 s (89.26 % of span) | `analyze.py` |
| inter-dispatch idle | 7.397 s | span − busy |
| 4x33K prefill window (phase B) | wall 39.745 s, **busy 39.374 s (99.07 %)** | `analyze.py` |
| c4_steady window (phase A) | wall 28.633 s, busy 22.148 s (77.3 %) | `analyze.py` |
| reported TTFT (same window) | 29.84 s ×3 sessions, 40.10 s (4th, 91.45 tok/s) | `refwin-20261214/REPORT.md` |
| reported 4x33K aggregate decode | 238.72 tok/s (64 tokens in 0.268 s) | `refwin-20261214/REPORT.md` |
| our program's same-workload TTFT | 37.2 s (capture span 31.26 s, busy 30.73 s) | `casper-profwin-20261214/REPORT.md` |

Phase B is 99.07 % device-busy: the reference's chunked prefill has effectively no launch gaps,
so its TTFT is device-bound — 39.374 s of prefill device time for 134,144 rows, and the first
tokens appear at 58.40 s (29.77 s after submission ⇒ the reported 29.84 s for three sessions)
and 68.68 s (40.05 s ⇒ the reported 40.10 s for the fourth). Our program's same-workload TTFT
was 37.2 s with 30.73 s of device busy in a 31.26 s capture. The reference's prefill rate is
134,144 rows / 39.374 s = **3,407 tok/s** of prefill; ours was 33,390 × 4 / 30.6 s =
**4,365 tok/s** — i.e. our prefill is faster per token while our decode is
~4× slower per token, which is exactly the shape of the two programs (single-token-per-stream
decode vs batched decode).

## 8. Where the 271,394 dropped records went

| loss class | records | % of reported | basis |
|---|---:|---:|---|
| (1) holes inside partially-retained programs | 90,088 | 33.2 % | measured per program: canonical launch count of the variant minus launches retained (`analyze.py` → `truncation.per_variant`) |
| (2) programs lost whole, between flushes | 186,102 | 68.6 % | 211 decode + 0 prefill programs × their canonical launch count (882 / 1,282) |
| **accounted** | **276,190** | **101.8 %** | |

(1) is directly measurable: 276 instances of the 882-launch program kept only 568 launches
(86,664 records), 3 kept 168, and the 256-row decode variants lost 1,282 more. (2) is a count
argument: the workloads dispatched 1,638 decode programs (c4_steady 4 runs × 400 batched steps
+ 16 batched 4x33K steps + 6 + 16 single-row programs) and 72 prefill programs (66 batched
4x33K rounds + 6 c4_steady prompt programs) = 1,710, of which 1,499 survive; the 211 missing
decode programs × 882 explains the rest, and the account closes at 101.8 % of the reader's
figure — the small overshoot is the estimate's coarseness (single-row programs and
partially-lost programs are charged at the canonical 882/1,282 counts). The prefill side lost
nothing whole (72 of 72 present), which matches the prior lane's observation that the drop
concentrates where the ring overflowed: in the reference's case that is the c4_steady decode
stream (77.3 % busy in phase A vs 99.1 % in phase B), not the prefill.

## 9. Caveats

- Timestamps are device ticks at 100 MHz; only relative timing inside the capture is meaningful
  (reader warning). No waves, no ISA, no hardware counters in IRPF dispatch-events bundles.
- The capture is TRUNCATED. Every table here is a retained-record table; §8 bounds the loss.
  Family *shares* for the prefill are retained-set shares.
- The row-per-program reading (§3) is an inference from the launch grids plus the window's own
  token counts; the launch-level tables (counts, durations, families) do not depend on it, only
  the per-token normalisation in §6 does.
- One window, one program, one card: the reference numbers come from a single profiled run of
  68.874 s, so the phase-A/phase-B bimodality of the decode step (16.9 vs 22.6 ms) is taken as
  a context-length effect, not measured as a function of context.
- `pager.py`/`mcp_http.py` are the prior lane's reader scripts adapted to the adapter namespace;
  the local `ref-step.irpf` copy and `dispatches.json` are not committed (112 MB / 275 MB).

## Friction

**Unclear directions**

- "representative decode step" is singular, but the reference dispatches **eight** program shapes
  (two decode: 786/882 launches; six prefill: 1,282 launches at grids 8192…524288). Which one
  represents "the decode step" for the side-by-side was a judgement call — the 4x33K-context
  882-launch step was chosen (context-matched to the prior lane), with the 786-launch shape and
  all seven variants tabulated alongside it.
- The task gives the workload as `4x33K (4 sessions x 33,390 prompt tokens …)` but the bundle
  carries no request/session metadata, so attributing records to `c4_steady` vs `4x33K` needed
  the launch-grid proxy (§3) plus the sibling report. Whether the capture also covers the
  c4_steady runs was not stated; it does (phase A), and only the timing agreement proves it.
- Which kernel list is authoritative for the reference? The task lists 25 names (26 enumerated)
  while the capture contains 35; see Pre-existing findings 2.

**Surprising defaults**

- `capture_open` requires **`filePath`**; `path`/`bundlePath`/`file` are rejected. The prior
  lane's `mcp_http.py` signature is `capture_open(path)` — it silently sends the wrong key, so
  copying that file verbatim fails on the first call (costs one round-trip + a `describe`).
- `capture_query` requires **`dataset`** (`available: ['dispatches']`), also absent from the prior
  `mcp_http.py` signature.
- A 112 MB bundle pages out as **275 MB of JSON** (1,260 pages, 31 s), and there is no
  server-side aggregate, so every lane re-pages the whole bundle to rebuild tables.
- TRUNCATED is the default even with the recommended 100 ms flush: the ring still dropped
  271,394 records (17.7 % of the stream). The warning's remedy ("a narrower filter") is not
  described anywhere in the reader output.
- Timestamps are raw device ticks (`start: 0`, 100 MHz), so the capture cannot be joined to the
  service log without assuming first-dispatch = process start.

**Missing tooling**

- No reusable "page a whole IRPF bundle out of the ROCprofGUI MCP into JSON" script — `pager.py`
  was written here (31 s / 1,260 pages, progress + per-page timing in `pager.log`); it should be
  promoted into the loom skill so the next capture lane does not re-derive it.
- No shared **family classifier**: every lane re-writes `analyze.py` because `capture_analyze`
  has no concept of kernel families and the classifier for one program cannot be reused for
  another (this lane had to write an explicit 42-name map). A library keyed by *exported kernel
  list per program* would end the per-lane re-derivation.
- No tool that prints a program's **expected launch census** (per-kernel launch counts) from the
  reference program IR. With it, the row-per-program reading in §3 would be a lookup instead of
  an inference.
- No convention for committing a **compact derived export** (per-kernel census / gzipped
  dispatches): both the 112 MB bundle and the 275 MB `dispatches.json` stay uncommitted, so the
  tables in this report cannot be re-computed by a later lane without re-scping the bundle.

## Pre-existing findings (max 5)

1. **`tools/c2/casper-profwin-20261214/mcp_http.py` is broken for the current rocprofgui
   build** — it calls `rocprofgui_capture_open` with `path`, the server requires `filePath`.
   Fixed in this lane's copy only (write boundary); the prior copy and the skill should take the
   same fix.
2. **The "Reference exported kernels (25)" list is wrong**: 26 names are enumerated, yet 14 of
   the capture's 35 names are absent from it (`inkling_rms_norm`, `inkling_rms_norm_cols`,
   `gemv_q8_0`, `gemm_q8_0`, `gemm_bf16`, `embed_q8_0`, `head_norm`, `head_select`,
   `sample_stats`, `sample_rows`, `sample_draw`, `prep_spans`, `fork_state`,
   `gemv_attn_group`) and 6 names on it have zero records in the capture
   (`attn_conv_commit`, `attn_kv_append`, `attn_merge`, `experts_down_w64`,
   `experts_gate_up_w64`, `mix_norm`). The rms_norm pair alone is 73,396 launches / 473.1 ms.
   The exported set should be regenerated from the bundle rather than curated.
3. **The reference is a family of programs, not one program.** Six prefill variants (identical
   1,282-launch body, six row counts) and two decode variants (786/882). The refwin record
   describes `540ca170` as a single program; any per-step comparison inherits this, so the
   record should state the program-variant structure.
4. **Phase A is 77.3 % device-busy while phase B is 99.1 %** — 6.5 s of idle inside the 28.6 s
   c4_steady region, of which the four 6.91 s c4_steady windows account for ~1 s. That is the
   one number in the capture not explained by the ring-drop accounting in §8; it points at real
   scheduler idle between batched decode steps in the reference (or a flush pattern that
   under-records short steps). Candidate for an investigation on the reference side.
5. **The prior lane's step inventory and its own anchor count disagree**:
   `casper-profwin-20261214/evidence/analysis.json` reports 41 `head_select` anchors but
   tabulates 7 decode steps (324.1 ms of span), which matches the report's "0.36 s decode" but
   not 4 sessions × 16 tokens = 64 tokens. Since the reference now demonstrably emits one step
   per batch of rows, the same question applies to our program's step accounting before the
   199.09 vs 238.72 tok/s comparison is treated as per-step comparable.

---

## Correction 2026-12-15T04:23Z — the per-token decode verdict (§6 "Row width", the §6 Verdict
paragraph, the §7 closing sentence) and the "~4.7×" figure are retracted

Filed by lane W2-C (`tools/c2/refbase-20261215/w2c-our-attr/`, bundle `step.irpf`, sha256
`d9471d3807bd730c311daab8146c17b05f0bf8dde736300235b710c6d03b2f6d` re-verified). The whole
original report (lines 1–436) above is preserved verbatim; **this block supersedes the claims
named in its heading** — the
"ours 1,982 / 50 / 21.43 ms (35.8 % / 31.1 %)" cell of §6, the "our step serves 1 row" claim,
the "~3.8×" and "~4.7×" verdict numbers, and the "~4× slower per token" clause of §7.

**Retracted, as written (§6 item 3):** "our step serves 1 row in 21.432 ms ⇒ 21.43 ms/token" and
(Verdict) "The reference is faster per output token on decode by ~3.8× in device time (5.64 vs
21.43 ms/token …), and ~4.7× per token on the aggregate metric its harness reports (238.72 vs
199.09 tok/s)".

**Why it is wrong.** Our decode program executes **4 rows** per launch — proven three independent
ways in `w2c-our-attr/evidence/analysis.json → row_proxy`: (i) the `g_embed` grid ÷ 256 = 4 for
each of the 8 target programs (H1's own row rule, applied to our bundle); (ii) `g_token_info`
carries the token count directly — its grid is 4 for all 11 decode/draft programs (and 4,096 for
the 33 prefill programs, matching the 4-session × 1,024-token chunking); (iii) the decode body's
kernel names carry the tile shape (`g_mv_q8_0_k2304_t4_q8_r1`, `g_ink_moe_gu_nvfp4_w1_k2304_r4`,
`g_head_mv_t4_q8_p40` = t4/r4 = 4 tokens per launch). H1's own §6 row-width rule was applied to
the reference but not to ours, and 21.432 ÷ 5.6395 = 3.80 — the entire "3.8×" is that divisor
mismatch, not a device-time gap.

**Corrected numbers table (supersedes the figures named above).** Both programs serve 4 rows per
step, same card (casper GPU 1), same 4x33K workload (4 sessions × 33,390 prompt tokens,
`--max-new 16`, temp 0, seed 7):

| metric | ours `113c95b7` | reference `540ca170` | corrected ratio |
|---|---:|---:|---|
| decode step, target program | 21.432 ms busy / 1,982 launches / 50 kernels / span 23.220 ms / 92.3 % | 22.558 ms busy / 882 launches / 25 kernels / span 23.672 ms / 95.3 % | reference 1.0525× |
| **decode ms per token (4 rows/step)** | **5.3581** | **5.6395** | **reference is 5.3 % more expensive, not 3.8× cheaper** |
| our step including its drafter program (2,114 launches, 22.660 ms, span 69.787 ms) | 5.6651 ms/token | 5.6395 ms/token | within 0.5 % |
| aggregate throughput (both 4-stream) | 199.0869 tok/s | 238.72 tok/s | **1.199×**, not 4.7× |
| the "4.7×" arithmetic | — | — | 4.7 = 238.72 ÷ **49.76**, i.e. the reference's 4-stream aggregate divided by our **per-stream** rate (199.0869 ÷ 4 = 49.77); like-for-like it is 1.20× |
| prefill device busy | 30.5545 s / 70,817 dispatches / 33 programs | 39.7276 s / 91,022 dispatches / 71 intact programs | ours 1.300× faster (0.22877 vs 0.29745 s per 1K prompt tokens) |

**Also invalidated by the same check.** (a) The §6 "ours" column (1,982 / 50 / 21.432 ms, span
23.194 ms, 92.4 %, attention 35.83 % / moe 31.10 % / dense-mv 20.23 % / norm-other 12.36 % /
kv 0.48 %) is the prior lane's substring-bucket output for a step cut on `g_head_select`; on our
bundle `113c95b7` the same program measures span 23.220 ms / 92.3 % and, re-bucketed with **this
report's own family map** applied to our exported names, is attention 36.6 % / moe-experts
30.2 % / dense-matmul 18.9 % / mix-conv 4.0 % / norm 3.4 % / head-sample-embed 2.5 % /
kv-commit 1.8 % / loop-ctrl 1.6 % / moe-router 0.9 % / prologue 0.1 % (source:
`w2c-our-attr/out.md §4`). Their 12.36 % "norm" for our step is 3.4 % once `g_row_scale_f16*`
(1,420.7 ms across the capture), `g_ink_bf16_proj` (566.7 ms) and `g_dfl_tap` (10.9 ms) go to the
families the reference uses for the equivalent `inkling_gemv_q8_0`/`gemm_q8_0` and
`inkling_sample_*` work. (b) §7's "our decode is ~4× slower per token" inherits the same error —
see the table. (c) §7's "3,407 tok/s" for the reference uses 134,144 rows while its own §5
prompt-token base is 133,560 (→ 3,361.9 tok/s); ours is 4,371.2 tok/s on 133,560 prompt tokens
(4,424 on rows), so the 1.30× prefill ratio stands either way.

**H1 finding 5, answered from our bundle.** Our capture contains **8** target programs
(7 × 1,982 launches + 1 × 1,746) and **3** drafter programs (132 each) — 16,016 decode dispatches
in a 0.347 s window (0.174 s busy) — not the 7 steps the prior lane tabulated. 8 steps × 4 rows
= 32 rows; with `draft_depth 2` each target step yields 2 sampled tokens per row ⇒ 64 tokens,
which is exactly the workload's 4 sessions × 16 tokens. The prior lane's 324.1 ms of decode span
matches our measured 347 ms window; neither contradicts 64 tokens once the row width is counted.

Full derivation: `tools/c2/refbase-20261215/w2c-our-attr/{REPORT.md,out.md,analyze.py,
evidence/analysis.json}` — every number above is emitted by that `analyze.py` from the verified
bundle; none is hand-copied.


---

## Correction, 2026-12-17 (added by W20-B; the text above is unchanged)

W19-C (`tools/c2/refbase-20261215/w19c-prefill-gap/REPORT.md`) re-derived the TTFT comparison from
both windows' own records and §7's row is **not apples-to-apples**. The cell this block supersedes,
verbatim from the §7 table:

> | our program's same-workload TTFT | 37.2 s (capture span 31.26 s, busy 30.73 s) | `casper-profwin-20261214/REPORT.md` |

and the §7 closing sentence that reads off it ("Our program's same-workload TTFT was 37.2 s with
30.73 s of device busy in a 31.26 s capture.").

**Three regime differences sit inside that one comparison.**

1. **Ours is a cold-process number, all four sessions.** 37.209 s is the profwin window's TTFT with
   `--max-new 16` on a process that had never served a completion
   (`tools/c2/casper-profwin-20261214/evidence/summary.json`, rows 37.209/37.208/37.208/37.207).
   **5.95 s of it happens before the capture's first dispatch** (37.209 − 31.2599 s span): one-time
   parameter activation, first touch of the 17.385 GB weight set. It is not prefill and it is not
   host overhead inside the measured span.
2. **The reference's 29.84 s is three of its four sessions.** The committed reference record
   `tools/c2/refwin-20261214/summary-mainline-20261215.json` gives per-session TTFT
   **29.843 / 29.841 / 40.103 / 29.839 s** (`wall_s` 40.3). The 40.103 s session is the *third*
   (index 2) — `refwin-20261214/REPORT.md`'s "the fourth 40.10 s" mislabels its position, though not
   its presence. Any all-four reading of the reference is ≥ 40.103 s, not 29.84 s.
3. **Warm, our prefill is device-bound, and the number is 30.8–31.2 s, not 37.2 s.** Every window of
   ours that probes a completion before measuring reports TTFT 30.77–31.24 s (e.g.
   `tools/c2/refbase-20261215/w12a-expert-window/.../pregen/summary.json`: 30.844–30.848 s, same
   prompts, same 4 × 33,390):
   against **30.5545 s** of prefill device busy (`casper-profwin-20261214/evidence/analysis.json`
   `startup_prefill.busy_s`), i.e. 98–99 % device-bound with ~0.05 s of profiled-vs-plain
   difference. The 6.0–6.4 s gap to the cold 37.209 s is the activation component of item 1.

**The like-for-like ratios** (recomputed 2026-12-17 from the committed records; both quotients are
the same measurement class on each side):

| comparison | ours | reference | ratio |
|---|---:|---:|---:|
| prefill device busy | 30.5545 s | 39.374 s (§7 phase B, 134,144 rows) | **0.776** |
| prefill device busy | 30.5545 s | 39.7276 s (whole-capture prefill, §6 corrected table) | 0.769 |
| warm TTFT vs the reference's pool-serialized TTFT | 30.884 s (W19-C's warm probe) | 40.103 s (the serialized session) | **0.770** |

The 0.776 W19-C quotes is the phase-B denominator; 0.769 is the whole-capture one. They agree to
0.9 % and the choice of denominator does not change the verdict. **Not used:** W19-C also reports
45.99 s as the reference's "fair pool all four" TTFT; no record committed in this tree derives that
figure — the committed record gives 40.103 s for the pooled first token and 40.3 s of session wall —
so it is recorded as unreproduced here and no claim in this block rests on it.

**What stands.** The reference's prefill is device-bound (99.07 % of its phase B); its prefill
device time is 1.30× ours per prompt token (0.29745 vs 0.22877 s per 1K prompt tokens, §6 corrected
table); its decode is 5.3 % more expensive per token, not 3.8× cheaper (the 2026-12-15T04:23Z block
below). Those three survive untouched.

**What changes.** The row's implied "reference TTFT 29.84 s vs ours 37.2 s ⇒ a 7.4 s host gap" is a
regime difference: ours pays ~6 s of cold activation in that window, the reference figure excludes
its own worst session, and on equal footing (warm probe both sides) the ratio is 0.770–0.776 in our
favour. Row 283 of `lean-kernel:docs/50-OPEN-ITEMS.md` files this; row 282 files the profwin span
arithmetic that fed it.

---

## Correction, 2026-12-16 (appended after the W20-B block above; that block's text is unchanged)

The "Not used" sentence of the W20-B block is wrong on one point. It says:

> no record committed in this tree derives that figure — … — so it is recorded as unreproduced here

The figure **is derived by a committed record**: `tools/c2/refbase-20261215/w3a-ref-fairpool/` (lane
W3-A, reference R9700 at 4 × 33,390 with a fair pool holding all four sessions; 17 rounds, 16
measured, all concurrent). Its round table (`evidence/TABLES.txt`) gives per-session TTFT
**45.991/45.990/45.989/46.011 s** for measured round 3 — the 45.99 s "fair pool all four" TTFT that
W19-C quotes — with 45.59–46.08 s across all 17 rounds (46.03 s median per the window's comparison
table). The w3a window was committed as `650b68c` (2026-12-15), before this block was written
(`6d45d9c`, 2026-12-16), so the statement was wrong when it was made, not merely stale. The
record-binding lives in `tools/c2/refbase-20261215/w19c-prefill-gap/records/w19c-headline-figures.json`
(`ref_fair_pool_ttft_s`), which `bind_records.py` re-derives from the w3a artifacts and fails on
drift.

What is unchanged:

- **The regime caveat stands, and it was the right reason to keep the figure out of the block's
  ratios.** w3a's workload is **max_new 256** (`w3a-ref-fairpool/summary.json`, workload shape),
  not the max_new 16 regime of the profwin/refwin comparison, so 45.99 s may not be pooled with
  the max_new 16 numbers. The block's "no claim in this block rests on it" conclusion is untouched.
- **The refwin sentence stays accurate for its own record.** The 40.103 s pooled first token and
  40.3 s session wall come from `tools/c2/refwin-20261214/summary-mainline-20261215.json` (fixed
  pool, fourth session serialized); w3a is the fair-pool re-measurement of the same reference, which
  is why its all-four TTFT (≈ 45.99 s) is higher, not contradictory.

Only the "unreproduced" label is corrected: the figure is record-bound to w3a-ref-fairpool, and the
W20-B ratios above are unaffected.
