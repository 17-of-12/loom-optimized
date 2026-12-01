# Byte Accounting for a Decode Step (C2 / v0.1.2)

Every byte a decode step moves — weights, embeddings, KV (global + SWA),
recurrent sconv histories, and scratch activations — with per-term
read/write totals, calibrated against the measured step time at
4 sessions × 124,434 tokens on the 7840 XT.

## Files

- `account.py` — the byte model. `--report S depth [ms] [--bw GB/s]`
  prints the per-term table; `--calibrate` compares model bytes to all
  five measured operating points; `--selftest` checks internal
  consistency (term sum, scaling laws, program-derived constants).
- `verify_program.py` — re-derives every model constant from
  `evidence/programs/llm.v0.1.2-deployed.loom` (weight shapes from the
  view declarations, expert counts from the param banks, visit map from
  the MoE banks, scratch sizes from the symbolic alloca expressions,
  sconv kernel sequence from the branch structure) and asserts equality.
  **This is the single source of truth check: if the model drifts from
  the program, this fails.**

## Model (per decode step, `S` sessions, context depth `d`)

| term | bytes | basis |
|---|---|---|
| dense | 1,783,716,864 B | per-visit dense weights for all 48 visits: 24 unique blocks (67,301,296 B each, incl. the blk.6/12/18/24 control weights) + 24 re-reads of the 12 looped blocks (visits 18–41 re-execute blk.6–17). Session-shared. |
| head | 259,745,184 + S·2,448 | lm_head 2,448×65,536 q4_K (258,920,448) + 8 res-queries (2,448×7) + 3 f32 norms (5,888) + S embedding rows (2,448 f16 each). Session-shared except rows. |
| experts | S × 1,847,331,584 | per session: 44 nvfp4 expert visits × top-8 × 4,478,984 B + 4 q8 expert visits × top-8 × 8,460,288 B. No cross-session dedup (each session reads its own 8 experts per visit). |
| kv | S × (8·2·1,024·d + 40·2·2,048·min(d,1024)) + pagemap | global attention: 8 full visits × K+V planes × 1,024 B/pos (fp8) × full depth; SWA: 40 visits × K+V planes × 2,048 B/pos (f16) × min(d, window); pagemap reads 8·2·ceil(d/16)·4 B + 4,096 B/pos writes (ring + global). |
| recurrent | 48 × S × (79,872 · t==1 ? 2 : 3) | four sconv histories per slot (K, V c1024 + attn-post, ffn-post c2304, all 3-tap f32 = 79,872 B/visit): t==1 reads+writes each once (fused `sconv1_*` kernels); t>1 reads each twice and writes once (stat/prep + commit). |
| activations | S × 2 × 4,830,744 | decode scratch (57 buffers, 3,755,520 B/token: po 3 MiB dominant) + qk-norm (812,760) + router (8·16,136) + fallback (133,376), ×2 (read+write). |

**Per-token committed-memory slope:** only global KV grows with depth —
8 visits × 2 planes × 1,024 B + pagemap/16 = **16.00 KiB/token**
(measured: 15.78 KiB/token from `/proc/self/status` at 10K→127K, +1.4%).
SWA ring and sconv states are fixed-size.

## Calibration (measured points)

| point | S × depth | ms/step | model | implied BW | verdict |
|---|---|---|---|---|---|
| **card (7840 XT)** | 4 × 124,434 | 32.1 | 18.35 GB | **571.5 GB/s** | **−0.6% vs 575 GB/s measured** — the model reproduces the anchor |
| apu (strix-play) | 1 × 10,000 | 38.8 | 4.24 GB | 109 GB/s | below 165–197 GB/s anchor → compute share (e4m3 conversion) |
| apu | 1 × 127,000 | 141.6 | 6.15 GB | 44 GB/s | strongly compute-bound (matches documented 76 GB/s effective) |
| apu | 4 × 127,000 | 135.3 | 18.51 GB | 137 GB/s | −31% vs anchor |
| apu | 8 × 1,000 | 79.8 | 18.43 GB | 231 GB/s | in the shallow-depth weight-streaming regime (~250 GB/s) |

Card 4×124K term split: kv 48%, experts 40%, dense 10%, head 1%,
scratch 0.2%, recurrent 0.2%. The step runs at 571/575 GB/s — within
4% of the 575 GB/s measured effective bandwidth and 11% below the 643
GB/s HBM peak.

## Key structural facts (verified against the program)

- 24 transformer blocks, 48 decode visits: visits 0–17 = blk.0–17,
  visits 18–29 = blk.6–17, visits 30–41 = blk.6–17, visits 42–47 =
  blk.18–23. **12 blocks run 3× per step, 12 blocks 1×.**
- 8 of the 48 visits are full-attention (global KV, fp8, full depth):
  visits 5, 11, 17, 23, 29, 35, 41, 47. The other 40 are sliding-window
  (1,024-position f16 ring, 4,096 B/position).
- MoE: 128 experts per block, top-8, expert sizes 4,478,984 B (nvfp4)
  or 8,460,288 B (q8) per expert. Per-session unique expert footprint
  = 14.71 GiB; the full fleet = 16.1910 GiB (17,384,949,152 B).
- `%gemm = t >= 64`: decode (t ≤ 8) never takes the GEMM sconv path.
- The `markov_w1`/`markov_w2` MTP weights (52.3 MB) are **not** read on
  the decode step (MTP is inactive); the ctrl weights
  (ctrl_query/embed/hidden/hidden1, 163,378,304 B total) live inside the
  blk.6/12/18/24 dense banks and **are** read per visit.

## Operating-point notes

- **4×124K is the saturation anchor**: kv+experts dominate, the step is
  memory-bandwidth-bound, and the model's implied bandwidth matches the
  measured 575 GB/s to 0.6%.
- **Shallow depth (8×1K)**: weights dominate (16.4 GB of 18.4 GB);
  streaming 16.2 GB of unique weights once is the whole game — there is
  no KV to grow into, so per-session cost is flat in depth until
  d ≈ 1,000.
- **APU**: the same byte model under-predicts time by 44–353% because
  gfx1151 lacks a native NVFP4 path (software e4m3 conversion is
  compute). The byte model is device-agnostic; the bandwidth/ceiling
  layer is where the card/APU split lives (see
  `docs/STRIX-HALO-BALTHASAR.md`).
