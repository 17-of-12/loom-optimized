# W4-E (deepseek-flash, read-only lane): launch-count reduction analysis — summary

Deliverable was reply text; this file records the controller-verified key numbers (full lane
reply in the session transcript).

## Measured (from the paged captures, both 4-row decode steps)

| | ours | reference |
|---|---:|---:|
| launches / step | 1,982 | 882 |
| kernels | 50 | 25 |
| busy ms | 21.432 | 22.558 |
| span ms | 23.220 | 23.672 |
| gap ms | 1.787 | 1.114 |
| median inter-dispatch gap | 680 ns | 680 ns |
| sub-us gap mean (marginal launch cost) | 691 ns | 692 ns |
| kernel duration floor | g_ink_add 0.882 us | — |
| launches <3 us | 955 (48.2%) = 1.887 ms (8.8%) | — |

## Matched-function launch ledger (ours vs reference)

| block | ours n | ref n | dN |
|---|---:|---:|---:|
| attention core (qr_prep, split_span_l1, split_swa_span, combine_l1, combine_l1_merge) | 192 | 192 | 0 |
| attention-input GEMV + bf16 sink/conv vs gemv_attn_group | 310 | 48 | +262 |
| attn_output + head | 49 | 49 | 0 |
| MoE experts | 144 | 144 | 0 |
| router | 96 | 96 | 0 |
| loop-ctrl | 192 | 96 | +96 |
| norm | 252 | 53 | +199 |
| activation quant | 52 | 0 | +52 |
| mix/conv/commit | 667 | 196 | +471 |
| glue + head/sample | 28 | 8 | +20 |
| **total** | **1,982** | **882** | **+1,100** |

## Ranked opportunities

- O1 mix/conv/commit: 667 -> 196 (-471 launches, gap ~0.325 ms + up to 0.379 ms busy difference). Cost: high; new.
- O2 attention-input GEMV group: 310 -> 48 (-262; ~0.18 ms gap + ~0.20 ms bf16 absorption). W4-B built it.
- O3 norm: 252 -> 53 (-199; ~0.137 ms gap; busy excess includes our q8 activation packing).
- O4 loop-ctrl: 192 -> 96 (-96; ~0.066 ms).
- O5 activation quant: 52 -> 0 (-52; ~0.036 ms gap + 0.293 ms busy; highest per-launch risk).
- O6 glue: -20 (~0.014 ms).

## Ceiling

Remove 1,100 launches at 691 ns each: gap 1.787 -> 1.027 ms, span 23.22 -> 22.46 ms (-0.76 ms, -3.3%).
Reference's structure minus its doubled attn_tile launches: ~834 launches -> span 22.43 ms (-3.4%).
Not included: busy-time reduction from fusion (W2-F measured the gemv group at 44.71 us/visit
before and after), 453 us host-stall gaps, any end-to-end claim.

## Key facts corrected from source

- g_moe_route_tr_live / g_moe_bucket do not launch in decode (prefill only); decode router is
  g_ink_moe_topk 48 + g_mv_f32_k2304_t4_r1 48 = the reference's 96 launches and 0.179 ms cheaper.
- inkling_router_decode fuses select+routes, not logits+select.
- The reference launches inkling_attn_tile twice per visit (96 = 2/48) while we launch 48.
- g_ink_attn_split_span_l1: 8 launches, 5.215 ms (24.3% of step busy, 651.9 us/call).

## Friction

Retroactive addition (2026-12-16, per AGENTS.md section 4): the original run recorded no friction
lines in this report, so each list is written `none` explicitly instead of omitting the section.
Original text above untouched.

Unclear directions: none
Surprising defaults: none
Missing tooling: none
