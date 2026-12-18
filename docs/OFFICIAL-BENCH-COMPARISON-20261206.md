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
   gap. Our drafting was turned off then (a depth-2 4×60K burst hit terminal code 8 on the 28 GiB
   R9700 deck). The "21.4 GiB of draft state" explanation was later retracted: those bytes were
   deactivated primary weights left cached after the failed burst, not the in-model MTP head (~0.36 GiB
   weights + ~0.7-1.7 GiB region/state; `docs/POSTMORTEM-DSPARK-POOL-20261202.md` corrections). On the
   rebased APU program d3 was later measured at +19.8 % D32 / +35.4 % D132 and adopted at ledger row 18
   (`docs/DRAFTING-RECORD-20261206.md`).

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

**2026-12-18 correction:** that -9 % row is the old pre-rebase BF program `854354a3…`; do not quote
it against the rebased program `c8ab834b…`, where d3 measured **+19.8 % at 32K and +35.4 % at 132K**
over d0 (`docs/DRAFTING-RECORD-20261206.md`, `tools/c2/apu-deployed-d3-decode-20261207/REPORT.md`).

Where the 1.8x single-row gap to the official run then lives is **unexplained** -- candidates are
the looped-layer schedule in the published port (48 visits with the middle 12 repeated, which a
hand-written program can mis-schedule), the MoE/GEMV per-token cost, or the official arm's
batching. Nothing in the evidence selects one yet, and the next measurement should be a bucket
profile of the published port's own deployment alongside ours, not more prefill work.

## Addendum (2026-12-06): the arm-matched picture, measured, at four depths

The export carries eleven input lengths and two arms; the earlier sections used two rows and one
arm. Measured today on the production deck at `temperature 1.0` (the export's protocol), with a
distinct prefix per trial so `cached_tokens` is 0, and the 8-vs-256 daemon for decode:
`tools/c2/apu-official-bench-20261206/records/apu-matched-20261206.json`.

| metric | ours | official, undrafted | ratio |
|---|---|---|---|
| prefill, 12K (12,023 tok) | 1,307 tok/s | 2,693 at 8K | **2.06x behind** |
| prefill, 78-84K (3 trials) | 1,347 tok/s | ~2,050 interpolated | **1.52x behind** |
| decode at 32K (38,426 tok) | 29.45 tok/s | 39.1 | **1.34x behind** |
| decode at 132K (132,026 tok) | 22.76 tok/s | 24.9 at 128K | **1.09x behind** |

Three findings, and the third is the one that matters.

1. **Our decode is near parity at depth and worst at short context.** 1.09x behind at 132K against
   1.34x at 32K. Decode at depth is KV-bandwidth-bound and we read 16 KiB/token where the official
   package reads about 30.9 KiB, so the depth end is where our fp8 KV should hold up -- and it does,
   within 10 %. The short-context end has no such advantage to spend.
2. **Prefill is the real and consistent gap, and it is worst at short context.** Their prefill falls
   with depth (2,693 at 8K to 1,740 at 128K, 1,305 at 198,976); ours is flat around 1,300-1,360 from
   12K to 84K. So the ratio is 2.06x at 12K and 1.52x at 78K: we lose most where they are strongest.
3. **Drafting is a trade, not a win, and the export shows both sides.** At 8K the drafted arm decodes
   at 60.6 against 45.6 undrafted (+33 %) but prefills at 2,605 against 2,693 (-3.3 %). Acceptance
   runs 0.48-0.64 across the sweep. For a prefill-heavy or long-context workload that trade is close
   to neutral-to-negative, which is consistent with what we measured on the APU (46.3 % acceptance,
   9 % slower at 32K).

Consequence for the lane: the earlier ordering (chase prefill at depth) was half right. Prefill is
the gap at every depth, but decode at 32K is the second-largest and has nothing to do with KV bytes,
so it is the row to profile next after prefill -- and the 4-stream row remains unmeasured on our
side in any comparable form.

## The reference profiled on our box (2026-12-06): the gap is three named components

The section above said "we have never profiled their program at the same shape". Now we have:
`tools/c2/apu-refprofile-20261206/` served `Inkling-2-Mini-Swift` (`a0c2d09a`) and our production
program (`854354a3`) back to back on strix-play, identical request sequence, identical flags,
`dropped_records = 0` on both arms, 243,747 tokens each.

| | us | reference | ratio |
|---|---|---|---|
| device busy, same work | 98,844.7 ms | 74,583.7 ms | **1.33x** |
| prefill 12K wall | 1,624 tok/s | 2,312 tok/s | 1.42x |
| prefill 78K wall | 1,357 tok/s | 1,838 tok/s | 1.35x |
| decode at 38K | 28.97 tok/s | 33.14 tok/s | 1.14x |

The 24.3 s difference, by function:

| group | ours | theirs | difference | share |
|---|---|---|---|---|
| MoE experts + routing | 35,263 ms | 28,257 ms | **+7,006** | 29 % |
| producer/norm/quant/mix/sconv | 17,715 ms | 11,202 ms | **+6,513** | 27 % |
| attention (far+swa+ts2) | 26,177 ms | 21,670 ms | **+4,507** | 19 % |
| GEMM + matvec | 11,618 ms | 12,318 ms | **−700** | at parity |

Three findings that matter more than the ratio:

1. **The far kernel is not the gap.** 1.08x per dispatch. The port we spent two days on is at parity
   with theirs, which is the best news in the table.
2. **MoE is a kernel-body problem, not a dispatch problem.** Identical dispatch counts (1,584 each):
   `g_moe_ggu_nvfp4_fused_sc_k2304` 10,423 vs 8,276 us/dispatch (1.26x), and
   `g_moe_gdn_nvfp4_k1152` 6,303 vs 4,014 us/dispatch (**1.57x**). The `dn` kernel is the worst single
   body in the program.
3. **The producer chain is a fusion problem.** `g_ink_bf16_proj`: ours 3,008 ms across 11,456
   dispatches (262 us each) against theirs 30.8 ms across 12,160 (**2.5 us each**); `g_ink_mix2`: ours
   11,098 dispatches against 678. These are not slower kernels, they are dispatches that should not
   exist -- their program folded the work into neighbours. This is exactly the "fused should be the
   default state" principle the model's own operating notes state.
4. **SWA attention is a body problem too**: 5,743 vs 3,541 us per dispatch at identical counts
   (1.62x, +3.2 s).

Ranked work, from this table alone: fuse the producer chain (biggest, cheapest, no numerics), then the
`dn` MoE body (1.57x, 3.6 s), then the SWA body (1.62x, 3.2 s). The `ggu` MoE body and the far kernel
are lower priority than they looked before this window.
