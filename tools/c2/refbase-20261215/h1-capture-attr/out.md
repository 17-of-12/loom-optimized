# H1 — dispatch attribution of the reference R9700 capture (ref-step.irpf, sha256 c8704c5e9db52e06...)
reader: capture id 2, ref-step.irpf, HRX native profile · IRPF 2.0 format; 1259104 records paged, 271,394 records reported dropped (TRUNCATED); span 68.874 s, device busy 61.476 s (89.3%)

## Kernel -> family mapping (35 distinct kernel names; 7 exported names absent from this capture are still listed in the map)

| family | kernels | launches | busy ms | prior-parity bucket |
|---|---:|---:|---:|---:|
| moe-experts | inkling_experts_combine, inkling_experts_down, inkling_experts_down_wmma, inkling_experts_gate_up, inkling_experts_gate_up_wmma, inkling_experts_routes | 203888 | 25853.526 | moe |
| attention | inkling_attn_post, inkling_attn_prep, inkling_attn_tile, inkling_gemv_attn_group | 332514 | 18522.725 | attention |
| dense-matmul | inkling_gemm_bf16, inkling_gemm_q8_0, inkling_gemv_q8_0 | 90456 | 7944.14 | dense/mv |
| mix-conv | inkling_conv_res, inkling_conv_res_combine, inkling_mix_states | 276789 | 3624.194 | norm/other |
| loop-ctrl | inkling_ctrl_apply, inkling_ctrl_apply_z, inkling_ctrl_down, inkling_ctrl_down_msg, inkling_ctrl_z | 135836 | 3112.3 | norm/other |
| moe-router | inkling_router_decode, inkling_router_logits, inkling_router_select | 134426 | 1849.664 | moe |
| norm | inkling_rms_norm, inkling_rms_norm_cols | 73396 | 473.104 | norm/other |
| head-sample-embed | inkling_embed_q8_0, inkling_head_norm, inkling_head_select, inkling_sample_draw, inkling_sample_rows, inkling_sample_stats | 7584 | 56.549 | dense/mv |
| prologue | inkling_fork_state, inkling_prep_spans | 2998 | 38.212 | norm/other |
| kv-commit | inkling_conv_commit | 1217 | 2.071 | kv-store/commit |

## Segmentation — 1499 program instances (1499 embed anchors)

| program | embed/rms_norm grid | instances | intact | launch counts seen | median busy ms | window ms | launches lost | distinct kernels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| decode | 1024 × 1 × 1 | 1409 | 1119 | 882,568,168 | 16.61 | 215-58730 | 88806 | 25 |
| prefill | 524288 × 1 × 1 | 65 | 65 | 1282 | 603.707 | 28633-67655 | 0 | 28 |
| decode | 256 × 1 × 1 | 18 | 14 | 786,456,166 | 11.645 | 47-68862 | 1282 | 25 |
| prefill | 65536 × 1 × 1 | 3 | 3 | 1282 | 79.036 | 134-21498 | 0 | 28 |
| prefill | 8192 × 1 × 1 | 1 | 1 | 1282 | 45.431 | 0-0 | 0 | 28 |
| prefill | 16384 × 1 × 1 | 1 | 0 | 1282 | 67.099 | 14286-14286 | 0 | 28 |
| prefill | 32768 × 1 × 1 | 1 | 1 | 1282 | 73.447 | 14364-14364 | 0 | 28 |
| prefill | 262144 × 1 × 1 | 1 | 1 | 1282 | 301.834 | 68378-68378 | 0 | 28 |


### Activation-row proxy

embed grid == rms_norm grid in 1499/1499 program instances; rows = grid/256 → decode 5,654, prefill 135,136

## Phases

| phase | start | end | programs | shape mix | dispatches | device busy s | % of window |
|---|---:|---:|---:|---:|---:|---:|---:|
| A  startup + c4_steady (4 streams x 400 tokens) | 0.000 s | 28.633 s | 1407 | 7 prefill / 1400 decode | 1154376 | 22.148 | 77.3% |
| B  4x33K chunked prefill + its decode burst | 28.633 s | 68.378 s | 80 | 65 prefill / 15 decode | 96246 | 39.374 | 99.1% |
| C  tail (post-prefill single-row decodes) | 68.378 s | 68.874 s | 13 | 1 prefill / 12 decode | 9762 | 0.427 | 86.2% |

## (a) Prefill family table — 71 intact prefill programs (of 72), 91022 dispatches, 39.728 s busy

| family | busy ms | % | launches |
|---|---:|---:|---:|
| moe-experts | 14087.028 | 35.46 | 13632 |
| attention | 13803.6 | 34.75 | 13632 |
| dense-matmul | 6022.993 | 15.16 | 25063 |
| mix-conv | 2381.72 | 6.0 | 17253 |
| loop-ctrl | 2024.791 | 5.1 | 10224 |
| moe-router | 1039.003 | 2.62 | 6816 |
| norm | 335.64 | 0.84 | 3763 |
| prologue | 30.786 | 0.08 | 142 |
| head-sample-embed | 1.924 | 0.0 | 426 |
| kv-commit | 0.121 | 0.0 | 71 |

| prior-parity bucket | busy ms | % | launches |
|---|---:|---:|---:|
| moe | 15126.031 | 38.07 | 20448 |
| attention | 13803.6 | 34.75 | 13632 |
| dense/mv | 6024.918 | 15.17 | 25489 |
| norm/other | 4772.937 | 12.01 | 31382 |
| kv-store/commit | 0.121 | 0.0 | 71 |

### Top 15 prefill kernels

| kernel | launches | busy ms | us/call | family |
|---|---:|---:|---:|---:|
| inkling_attn_tile | 6816 | 13001.4508 | 1907.49 | attention |
| inkling_experts_gate_up_wmma | 3360 | 8342.1201 | 2482.774 | moe-experts |
| inkling_gemm_q8_0 | 20448 | 5752.7832 | 281.337 | dense-matmul |
| inkling_experts_down_wmma | 3360 | 4679.7202 | 1392.774 | moe-experts |
| inkling_mix_states | 10437 | 1503.824 | 144.086 | mix-conv |
| inkling_ctrl_down | 3408 | 1011.012 | 296.658 | loop-ctrl |
| inkling_router_logits | 3408 | 938.696 | 275.439 | moe-router |
| inkling_conv_res | 6816 | 877.8965 | 128.799 | mix-conv |
| inkling_experts_combine | 3408 | 853.6822 | 250.494 | moe-experts |
| inkling_ctrl_apply | 3408 | 799.5126 | 234.599 | loop-ctrl |
| inkling_attn_prep | 3408 | 758.2796 | 222.5 | attention |
| inkling_rms_norm_cols | 1988 | 289.4966 | 145.622 | norm |
| inkling_ctrl_z | 3408 | 214.2662 | 62.872 | loop-ctrl |
| inkling_experts_routes | 3408 | 181.4209 | 53.234 | moe-experts |
| inkling_gemm_bf16 | 4544 | 172.2842 | 37.915 | dense-matmul |

## (b) Decode steps

| launches | embed/rms grid | instances | intact | min busy ms | median busy ms | max busy ms | median span ms | distinct kernels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 882 | 1024 × 1 × 1 | 1130 | 1119 | 11.838 | 16.887 | 23.575 | 17.936 | 25 |
| 568 | 1024 × 1 × 1 | 276 | 0 | 7.029 | 10.066 | 13.492 | 34.462 | 19 |
| 786 | 256 × 1 × 1 | 14 | 13 | 8.889 | 11.647 | 11.948 | 12.612 | 25 |
| 168 | 1024 × 1 × 1 | 3 | 0 | 2.255 | 2.3 | 2.331 | 40.123 | 17 |
| 456 | 256 × 1 × 1 | 2 | 0 | 4.715 | 5.445 | 6.174 | 22.799 | 19 |
| 166 | 256 × 1 × 1 | 1 | 0 | 2.537 | 2.537 | 2.537 | 37.801 | 17 |
| 784 | 256 × 1 × 1 | 1 | 1 | 11.647 | 11.647 | 11.647 | 12.187 | 23 |

### Representative decode step — 882 launches, start 58561.746 ms (the 4x33K decode burst), median of its 13-instance group

launches 882 · distinct kernels 25 · device busy 22.558 ms · span 23.672 ms (95.3% busy) · median gap 680 ns · max gap 425,610 ns

| family | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 9.651 | 42.78 | 240 |
| moe-experts | 8.909 | 39.49 | 144 |
| dense-matmul | 1.539 | 6.82 | 49 |
| mix-conv | 0.948 | 4.2 | 195 |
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
| dense/mv | 1.557 | 6.9 | 55 |
| kv-store/commit | 0.002 | 0.01 | 1 |

### Top 15 kernels of the representative decode step

| kernel | launches | busy ms | us/call | family |
|---|---:|---:|---:|---:|
| inkling_attn_tile | 96 | 6.8524 | 71.379 | attention |
| inkling_experts_gate_up | 48 | 5.7804 | 120.426 | moe-experts |
| inkling_experts_down | 48 | 3.074 | 64.041 | moe-experts |
| inkling_gemv_attn_group | 48 | 2.1461 | 44.71 | attention |
| inkling_gemv_q8_0 | 49 | 1.5387 | 31.402 | dense-matmul |
| inkling_mix_states | 99 | 0.7602 | 7.678 | mix-conv |
| inkling_attn_post | 48 | 0.5242 | 10.922 | attention |
| inkling_ctrl_down_msg | 48 | 0.4905 | 10.218 | loop-ctrl |
| inkling_router_logits | 48 | 0.3385 | 7.052 | moe-router |
| inkling_ctrl_apply_z | 48 | 0.295 | 6.147 | loop-ctrl |
| inkling_router_decode | 48 | 0.269 | 5.605 | moe-router |
| inkling_conv_res | 96 | 0.1876 | 1.955 | mix-conv |
| inkling_attn_prep | 48 | 0.1281 | 2.668 | attention |
| inkling_experts_combine | 48 | 0.0542 | 1.128 | moe-experts |
| inkling_rms_norm_cols | 28 | 0.052 | 1.859 | norm |

### Second decode shape — 568 launches / grid 1024 × 1 × 1 (276 instances, 0 intact), sample idx 13294:13862 at 348.751 ms, busy 7.033 ms

| kernel | launches | busy ms | us/call | family |
|---|---:|---:|---:|---:|
| inkling_experts_gate_up | 31 | 2.0052 | 64.684 | moe-experts |
| inkling_gemv_attn_group | 32 | 1.3906 | 43.456 | attention |
| inkling_experts_down | 31 | 1.1931 | 38.486 | moe-experts |
| inkling_gemv_q8_0 | 32 | 0.4922 | 15.383 | dense-matmul |
| inkling_mix_states | 66 | 0.4168 | 6.316 | mix-conv |
| inkling_attn_tile | 64 | 0.3957 | 6.183 | attention |
| inkling_ctrl_down_msg | 28 | 0.2895 | 10.339 | loop-ctrl |
| inkling_router_logits | 32 | 0.1882 | 5.88 | moe-router |
| inkling_ctrl_apply_z | 28 | 0.1713 | 6.119 | loop-ctrl |
| inkling_router_decode | 31 | 0.1278 | 4.124 | moe-router |
| inkling_conv_res | 63 | 0.1178 | 1.87 | mix-conv |
| inkling_attn_prep | 32 | 0.0814 | 2.544 | attention |
| inkling_attn_post | 32 | 0.0631 | 1.972 | attention |
| inkling_rms_norm_cols | 17 | 0.0332 | 1.951 | norm |
| inkling_experts_combine | 31 | 0.0313 | 1.01 | moe-experts |

## (c) TTFT / prefill wall vs device busy

capture span 68.874 s · device busy 61.476 s (89.3%) · idle 7.397 s; phase B (the 4x33K prefill) wall 39.745 s, busy 39.374 s (99.1%); reported TTFT for the same window: 29.84 s (3 sessions) and 40.10 s (4th) — refwin-20261214/REPORT.md

## Truncation — where the 271,394 dropped records went

| loss class | records | % of reported | basis |
|---|---:|---:|---:|
| (1) holes inside partially-retained programs | 90,088 | 33.2% | measured per program, table above |
| (2) programs lost whole (between flushes) | 186,102 | 68.6% | 211 decode + 0 prefill programs x their canonical launch count |
| accounted | 276,190 | 101.8% |  |

wrote /home/user/projects/loom-optimized/tools/c2/refbase-20261215/h1-capture-attr/evidence/analysis.json
