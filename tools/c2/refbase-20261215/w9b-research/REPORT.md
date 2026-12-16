# W9-B (deepseek-flash, read-only): research assessment summary

Full lane reply in the session transcript. Papers checked:
- arXiv:2612.13265 (expert routing predictability): next-token ceiling ~0.90, ~18% at 64 steps;
  modeled 12-14% saving is for slow-link expert caching at batch 1 and a 25 GB/s link, falls to
  2-5% at 200 GB/s and 1.6-2.3% at batch 8. Our R9700: 16.4 GiB weights in 29.9 GiB VRAM (no
  eviction), 640 GB/s link, batch 4 -> mechanism has no target. Our "25 GB/s MoE" framing was a
  denominator error: per step the gu term issues 44 x 95.55 MB = 4.2 GB in 3.74 ms = 1124 GB/s
  issued (1.76x DRAM peak -> cache-served or fewer distinct experts). Distinct expert count E is
  unmeasured (g_ink_moe_topk ids buffer not captured). APU: at the wall (81-99% of 228 GB/s).
- arXiv:2612.19731 (Calibrated Canary): KV-compression harm is input-dependent (6.7x within-model
  spread; ordering reverses across families). Methodology items to borrow: declared quality budget
  with derived threshold; input-class grid; per-input reporting; in-sample vs held-out; noise floor
  in sigma; behavioural metric not perplexity; instrument exactness gate before patch results.
  Our L2 draft had depth-only grid; W9-C folded the per-input rule into l2battery.py.
- arXiv:2612.18252 (DartMoQP): 0.5-3 bpw mixed-precision+pruning DP; their own measured throughput
  13.2-14.2 tok/s vs FP8 16.5 -> 80-86% (launch overhead scaled with experts x bitwidth levels).
  Our experts are 4.5 bpw; our launch-count economics say no. One deferred idea: our 44 nvfp4 + 4
  q8_0 visit split is a hand-set 2-level allocation the DP could derive (re-quantisation, not now).

## Actionable list from W9-B
- A1: measure E (distinct experts per visit) by capturing the g_ink_moe_topk ids buffer for one decode step.
- A2: L2 C1 -> recorded A-vs-A distribution (noise floor in sigma) instead of boolean 0.0.
- A3: L2 budget refusal above 512 tokens (4 of 6 cells unscorable) - re-derive or cut those cells.
- A4: add an input-class canary cell (>=3 corpora x 2 seeds) at the cheapest interpretable depth.
- A5: promote C3 variant-set fingerprint to a registered parallel measurement before >=8192 cells.
- A6: register an instrument exactness gate (patched vs unpatched package logits at depth 102).
- A7: correct the L1 summary: 1e-8 rel_l2 is (analytic model, emulator) per slot; the fp8-vs-f16
  result is byte equality by fixture construction (f16[i] == decode(fp8[i])).
- A8: skip expert prefetch/predictors (no eviction/hierarchy; batch 4; link 640 GB/s).
- A9: record DartMoQP visit-level DP as deferred.

## Friction

Retroactive addition (2026-12-16, per AGENTS.md section 4): the original run recorded no friction
lines in this report, so each list is written `none` explicitly instead of omitting the section.
Original text above untouched.

Unclear directions: none
Surprising defaults: none
Missing tooling: none
