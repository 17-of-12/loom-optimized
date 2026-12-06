# The official Inkling-2-Mini benchmark on this exact hardware, and where we sit

Source: `loom-fun/loom-bench`, `inkling/2026-12-02-91ce55f0/`, status FINAL, pinned model
revision `91ce55f03d890a39896787e714807c0610d0d8fd`, SDK `hrx_loom 0.3.0` from PyPI (wheel
sha256 `6252bb0d...426f`), hardware **AMD Ryzen AI Max+ 395 / Radeon 8060S, 131 GB, 32 CPU** --
strix-play itself. Sampling temperature 1.0, top-p 1.0, top-k 0, min-p 0; headless tests use
default high thinking and adaptive speculation.

This supersedes the community package numbers (`apu-reference-diff-20261203`) as the leader,
because it is the same model, the same GPU and a published protocol rather than a Reddit post.

## Prefill (tok/s) and decode (tok/s) by input length

| input | prefill (prose / code) | decode prose | decode code | acceptance |
|---|---|---|---|---|
| 2,000 | 2,295.6 / 2,358.8 | 64.7 | 76.0 | 0.64 / 0.67 |
| 8,000 | 2,604.5 / 2,590.0 | 60.6 | 72.7 | 0.60 / 0.68 |
| 32,000 | 2,393.8 / 2,373.7 | 52.3 | 64.5 | 0.55 / 0.69 |
| 48,000 | 2,184.9 / 2,253.3 | 51.5 | 63.1 | 0.59 / 0.69 |

## Four-stream concurrency (aggregate tok/s)

| mode | trials | aggregate |
|---|---|---|
| undrafted | 3 | 105.7, 106.1, 108.5 |
| drafted | 3 | 118.5, 119.5, 122.2 |

## Where we sit

| row | ours (measured) | official | ratio |
|---|---|---|---|
| single-row decode, short context | 41.4 warm | 63-76 | **1.5-1.8x behind** |
| single-row decode, 32K | 17.4 (greedy) | 52.3 (T=1.0, prose) | **3.0x behind** |
| four-stream aggregate, 32K | ~32.4 | 105.7-108.5 undrafted | **3.3x behind** |
| single-row prefill, ~3K | ~1,622 | 2,295-2,359 | 1.4x behind |
| single-row prefill, 126K | ~907 | 2,185 at 48K (no 126K row) | >=2.4x behind |

Two things follow, and they change the lane's ordering.

1. **The roofline targets are understated at the low end of the chart.** Our computed
   `prefill_196608` TARGET is 2,048.1 tok/s, and the official run measures **2,604.5 at 8K** on
   the same silicon with the same SDK. `loom-kb/method/decisions.md` is explicit about this case:
   a leader above the computed ceiling means the ceiling model undercounts it, and must be
   recounted -- here `efficiency_assumed["prefill"] = 0.33`, whereas the official run achieves
   2,604/4,607 = **0.57 of the ceiling**. The prefill target must be re-derived with that
   measured efficiency, not the assumed one.
2. **The worst row is decode at depth and the 4-stream row, not prefill.** Decode degrades 3x
   against the reference at 32K while prefill is 1.4x behind at short context. Any further
   prefill work is now behind the decode-at-depth and 4-row rows in priority, unless a bucket
   profile says otherwise.

Caveat that must travel with these numbers: the official decode figures are **drafted**
(acceptance 0.55-0.71) while ours are drafting-off, and their sampling is T=1.0 while our
32K figure was greedy. The 4-stream comparison is the cleanest: their undrafted 105.7-108.5
against our ~32.4 needs no drafting correction, and is the single largest gap we have measured
on this box.

## Correction (2026-12-06, same day): two of the ratios above were not like-for-like

The upstream thread this benchmark comes from (`r/LocalLLaMA`, u/jfowers_amd, "I built speedy Strix
Halo kernels for the top-51 LLMs with AMD Loom") states what the numbers are: kernels written by
**loom-skills**, from Q4_K_M GGUFs, "consistently faster than llama.cpp Vulkan and ROCm on Strix
Halo", with **tool calling and speculative decoding working**, and "only ~70 % of roofline
performance, so more TPS should be possible". `loom-bench`'s REPORT says its four-stream figures
are **"aggregate steady-state throughput, not single-stream decode"**, with the undrafted arm
explicitly disabling speculation.

Against that, three corrections to the table above:

1. **The 32K single-row comparison was wrong.** Our 17.4 tok/s was a greedy-regime figure from a
   different workload; re-measured today on the production deck at `temperature 1.0` with the same
   shape (38,426-token prompt, 8-vs-256-token delta), we get **29.2 tok/s**, not 17.4. Against the
   official 52.3 that is **1.8x behind**, not 3.0x.
2. **The 4-stream ratio is withdrawn, not restated.** Our historical 32.4 was not steady-state
   aggregate either. A measurement attempt today returned 242 tok/s "aggregate", and that number is
   a harness artefact - a 100 s prefill per stream with a short decode delta, so the per-stream
   rates are computed over windows that were not all four streams decoding together. Neither 32.4
   nor 242 is comparable to the official steady-state 106. **No valid 4-stream comparison exists
   yet**, in either direction.
3. **The gap that remains is explained first by speculation, not by support.** The official arm
   runs drafted (acceptance 0.55-0.71); our deck runs `draft_depth 0`. At acceptance ~0.6 and depth
   2-4, speculation is worth roughly 1.5-2x, which is the size of the whole remaining single-stream
   gap. Our drafting was turned off for a reason (trap 45: depth 2 retained 21.4 GiB of pool and
   produced a terminal code 8) - but that was measured on the 28 GiB R9700 deck, not on the APU's
   64 GiB pool, and it has not been re-tested there.

What this does **not** change: our kernels are not a duplicate of the published work. In the same
thread the author states that Strix Halo programs **do not run on RDNA4** ("there are some
architecture specific things between RDNA3.5 and 4 that had to be accounted for"), so the gfx1201
deployment on casper - fp8 KV, far/near port, our ablation harness - has no published equivalent.

Next measurements that would settle it, both cheap: (a) a proper steady-state 4-stream run, four
streams decoding simultaneously inside a fixed window, tokens counted in-window; (b) the same 32K
single-row request with speculation enabled at the depth the 64 GiB pool can afford.

## Second correction (same day): speculation does not explain the gap

The correction above said the residual single-stream gap was "the size of speculation". Measured,
that is wrong. On the APU at 32K with the production program, and the model's own in-model drafter
(`dspark-Inkling-2-Mini-Q8_0.gguf`, the same file casper serves):

| deck | decode tok/s | acceptance |
|---|---|---|
| `draft_depth 0` | 29.45 | 0/0 |
| `draft_depth 2` (casper's live setting, cache 2) | 26.79 | 46.3 % (62/134) |

The head accepts at 46 % and still costs ~9 % of decode at this depth, so it is not the gap and
enabling it is not a win at 32K. It is consistent with the earlier APU measurement (+12 % at 2.9K,
-4 % at 4x192K): the head pays only at short context on this box.

Where the 1.8x single-row gap to the official run then lives is **unexplained** -- candidates are
the looped-layer schedule in the published port (48 visits with the middle 12 repeated, which a
hand-written program can mis-schedule), the MoE/GEMV per-token cost, or the official arm's
batching. Nothing in the evidence selects one yet, and the next measurement should be a bucket
profile of the published port's own deployment alongside ours, not more prefill work.
