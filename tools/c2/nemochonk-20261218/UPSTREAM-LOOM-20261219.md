# NemoChonk Loom packages published upstream — verification and plan change (2026-12-19)

Verified from Hugging Face API/raw files on venus (`curl`, no GPU/card). The greenfield port in
`docs/FEASIBILITY-PLAN.md` is superseded: two public Loom packages already exist.

## Packages verified

| package | repo @ revision | card status |
|---|---|---|
| GGUF / MXFP4, preferred | `loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom` @ `f4be381fb550afffb8acae3f51fd7815fb42c318` (lastModified 2026-12-19T00:08:30Z), 84 files, card `loom-card/3`, hrx-loom 0.3.0 (hrx-system `e2c41a7`) | gates: kernel_tests 16/16 GPU + 25/25 num3, golden pass, compare pass, vision pass, consistency pass, spec pass 26/26 exact, agent pass, sampling pass, context_admit 1M (1,048,495) admitted; kl no evidence |
| Safetensors / Native | `loom-fun/NemoChonk-Nano-95B-A7B-Preview-safetensors-loom` @ `d52c790715323ea0d2ab40e957ef678dec3e9fd6` (2026-12-18T12:05:09Z), 22 files | gates: kernel_tests 64/64, consistency, spec 16/16 identical (78% acc), agent, sampling; golden/compare/kl/vision no evidence |

The GGUF package is the first choice: it is faster on Strix Halo and has the stronger correctness
evidence. Its checkpoint origin is `unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF` @
`25d0e9572ce7fec24a70273d1b1e745f5f052290`; files in `model.json.lock`: UD-Q4_K_XL shards
49,524,185,280 + 3,858,659,584 B, MTP drafter 3,530,492,736 B, mmproj BF16 3,375,479,264 B,
tokenizer 16,026,886 B. Declared `memory_bytes` 68,340,748,288 B (63.64 GiB).

## Current published numbers (README/info.json, updated card)

GGUF package on GMKtec EVO-X2 / Strix Halo (gfx1151) @ 123 W, Loom 0.3.0:

- decode short greedy 56.9 tok/s, 2k 61.0, 32k 54.8; recommended sampling short 50.8, 2k 58.7
- prefill 1k 2075.1, 2k 2393.5, 8k 2546.8, 16k 2582.6, 32k 2556.7 tok/s
- four-stream aggregate 108.2 tok/s (three runs 105.4/108.2/109.7; c4_steady runs without drafting)
- MTP depth default 7; drafted tokens accepted 66% overall (54% short / 65% 2k / 53% 32k)
- default preset `chat-1m`: context 1,048,576, rows 4, prefill_capacity 4096, draft_depth 7;
  memory ~52.9 GiB under elastic pool (`memory_bytes` declaration is 63.64 GiB)
- max output tokens 65,536; vision Pixtral BF16; tool calling and reasoning supported; sampling
  default temperature 1.0, top_p 1.0, top_k 0, min_p 0.005

The numbers in the 2026-12-18 external summary (54.6/54.8/57.1/55.2/105.7, draft_depth 3) are
older than the current HF card; the card now reports 56.9/61.0/54.8/108.2 and draft_depth 7.
Four simultaneous 160K sessions remain unverified upstream; only the single-request 1M admit gate
(`context_admit` 1,048,495) and 4-stream c4_steady (4x8K) are recorded.

Safetensors package (85 W DevLab): short 27.8, 2k 29.4, 32k 27.5, prefill 2k 1166.5 / 8k 1307.3 /
32k 1319.6, four-stream 53.7 tok/s, draft_depth 1, MTP acceptance 78%. Its card has no golden/KL/
vision reference evidence, so it is not the first choice.

## Casper/R9700 feasibility: NO for the full package

- R9700 VRAM is 31.86 GiB per card. GGUF weights alone are 56.15 GiB (60,288,816,864 B); the card's
  declared memory is 63.64 GiB (68,340,748,288 B).
- Casper's two R9700s are not pooled (`tp=1` per card in every service) and GPU 0 is not ours. Even
  if both cards were available, total 63.72 GiB is below the declared 63.64 GiB plus KV/activation
  headroom and there is no multi-GPU/sharding support in the package or our Loom serving setup.
- Program sources are explicitly authored for gfx1151/RDNA3.5 wave32 WMMA and have not been
  compiled or validated for gfx1201; porting is a separate project, and memory still blocks it.
- Therefore "reproduce the GGUF results on Casper" is not a runnable next step. Strix Halo
  (`strix-play`, 124.5 GiB GTT) is the local machine that can host it. A smaller quant would be
  required before any R9700 work.

## Action taken

- Downloaded the GGUF package program + metadata snapshot (no weights) for read-only inspection
  under `tools/c2/nemochonk-20261218/upstream/gguf-loom/` and the safetensors equivalent under
  `upstream/safetensors-loom/`.
- Started the full GGUF `chat-1m` package fetch on strix-play in the background with the pinned
  loom-fetch 0.3.0 (`/home/austinsr/nemochonk-fetch-20261219.log`, PID file
  `/home/austinsr/nemochonk-fetch.pid`, target
  `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom`). Inkling production was left
  running; no GPU serving change was made.
- Paused the greenfield NemoChonk port; Inkling 6-bit KV stage 1 (compile + pairing gate) is
  preserved in `tools/c2/kv6-apu-port-20261218/` but is not a NemoChonk dependency.

## Next steps

1. Let the strix-play fetch finish and verify the five `model.json.lock` hashes; confirm serving
   only in a scheduled card window with Inkling stopped (do not co-serve and distort either).
2. Reproduce the GGUF `chat-1m` short/2k/32k decode and 1M-admit in the card window; separately
   test 4x160K concurrency, which is not yet evidenced upstream.
3. For R9700: first find/quantize a <=30 GiB checkpoint; then compile the GGUF program sources for
   gfx1201 in a separate port lane, re-deriving gfx1151-specific WMMA/FP4 LUT paths.
