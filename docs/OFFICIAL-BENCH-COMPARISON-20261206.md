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
