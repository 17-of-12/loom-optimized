# Qwen4-35B-A3B: what is verified, and what it would take

Written 2026-12-08 from a research thread about 4-bit KV caches. **Nothing here is adopted, and
nothing here touches Inkling.** It exists so that the next person who turns to Qwen4 starts from
checked facts instead of a link dump, and so the correction in §2 is not rediscovered the hard way.

Provenance, read on 2026-12-08:

- `https://vllm.ai/blog/2026-12-04-qwen4-35b-a3b` — vLLM day-0 support post
- `https://docs.vllm.ai/en/latest/design/rocm_octave/` — `ROCM_OCTAVE` design doc, dated 2026-12-06
- `https://github.com/vllm-project/vllm/issues/72498` — RFC, open, opened 2026-12-07
- `https://www.reddit.com/r/LocalLLaMA/comments/1yf9yel/` — the thread that started it

## 1. The model, verified

40 layers in 10 blocks of **3 Gated DeltaNet + 1 QSA**: 30 GDN layers hold a fixed-size recurrent
state, and only the 10 QSA layers keep a KV cache. QSA: an indexer (4 query heads, 1 key head)
scores blocks of 4 tokens, and each query attends the top 512 blocks — 2,048 tokens — plus the
current partial block, with 16 query and 2 KV heads of dimension 256. MoE 256 routed experts
top-8 + 1 shared. 35B total / 3B active, 20B N-gram table, 2B MTP, native 1M context.

**The model is trained for an NVFP4 KV cache.** vLLM: "in NVFP4, which the model is trained for";
"8 GiB of NVFP4 cache per 1M-token context", against 80 GiB for BF16 full attention in all 40
layers. That is the fact the Reddit thread is about, and it is real.

Arithmetic we can check from the shape: `10 layers x 2 KV heads x 256 dim x 2 (K,V) = 10,240`
values per token. At NVFP4 (0.5 B payload + an e4m3 scale per 16 = 0.531 B/value) that is
5,440 B/token, or **5.07 GiB per 1M tokens** — consistent with vLLM's ~8 GiB once the indexer
cache, MTP and allocator padding are counted. The indexer keeps its **own** cache at fp8.

Per-token cost against what we serve today: Inkling 2 Mini is 16 KiB/token at fp8 e4m3 across 16
planes and 40 sliding-window visits; Qwen4 is 10 KiB/token at fp8 and 5.3 KiB/token at NVFP4,
because 30 of its 40 layers have no growing cache at all.

## 2. The correction: Octave is not NVFP4, and they are not interchangeable

The thread's follow-up describes `ROCM_OCTAVE` as "packed 3-bit and 4-bit KV storage … NVFP4".
Those are two different formats, and picking the wrong one matters because the model was trained
for the other:

| | NVFP4 (what Qwen4 trained against) | Octave (what is implemented on RDNA4 today) |
|---|---|---|
| payload | packed E2M1, 2 values/byte | 3-bit codes into an 8-level Lloyd-Max codebook of N(0,1) |
| scales | e4m3 per 16 values | fp16, one per block (K has four 64-dim blocks, V one) |
| transform | none | random-sign + Walsh-Hadamard rotation; attention runs in rotated space |
| decode | — | int8 LUT via `v_perm_b32` (two for 4-bit), int8/native dot4 |
| slot | ~0.53 B/value | 196 B (k3v3_compact, 3.06 bits), 216 B (k3v3), 248 B (k3v4) |

Octave is a QuIP/TurboQuant-style rotation-and-codebook scheme, not a block-scaled float format.
It is also **shape-locked**: head size 256 with 64 rotary dims (`partial_rotary_factor 0.25`) —
the Qwen3-Next/3.5/3.6/3.8 family. Full-RoPE models and other head sizes are rejected with an
explicit error, and sliding window, ALiBi, sinks, soft-capping and encoder attention are not
supported at all.

Two consequences, both of which change the plan: **serving Qwen4 through Octave is not the same
numerical regime the model was trained for**, and **Inkling can never use Octave** — it is a
sliding-window model with a different attention shape.

## 3. What is available on our hardware, and what is still unmeasured

| piece | status |
|---|---|
| Octave on gfx1201 | implemented, capacity measured (see below) |
| Octave on gfx1151 | "runs the gfx1100 WMMA kernels unchanged" — same register file, compiles alike; other RDNA3.5 chips (1150/1152/1153) are **not** enabled (1024 VGPRs/SIMD, block-K spills) |
| Octave **speed** | **TBD** in the design doc — no TTFT/TPOT numbers exist |
| Octave **quality** | **TBD** — GSM8K and 380k-token NLL are listed as not yet run |
| QSA sparse attention on RDNA4 | present: "RDNA4 also provides packed sparse attention for QSA" |
| NVFP4 KV on AMD | **not** demonstrated: the day-0 command uses `--kv-cache-dtype nvfp4` on NVIDIA only; the AMD command quantizes *weights* to MXFP4 and says nothing about the KV cache |

Octave capacity, 2x R9700 TP=2, Qwen3.8-27B-FP8, fixed 8,393,906,176 B KV budget per GPU — engine
startup estimates, not measured concurrent throughput:

| KV cache | tokens | vs FP8 |
|---|---:|---:|
| BF16 | 228,631 | 0.55x |
| FP8 | 419,430 | 1.00x |
| `octave_k3v4` | 707,788 | 1.69x |
| `octave_k3v3` | 793,713 | 1.89x |
| `octave_k3v3_compact` | 854,589 | 2.04x |

And the one number that matters most for our hardware class, from RFC #72498: on **2x R9700,
TP=2, MTP 3**, vLLM main serves Qwen4-35B-A3B-FP8 at **34-40 tok/s** single request, while that
author's research build reaches **204 tok/s (MXFP4) / 185 tok/s (FP8)**. The MXFP4 checkpoint
**does not start** on 64 GB. That is casper's hardware class exactly.

## 4. Why this is not an Inkling question

Inkling's KV is a dense, paged, 16-plane arena read by sliding-window and global attention kernels
we control, at 16 KiB/token, and our measured position at depth is already ~parity with the
reference (1.09x at 132K). Qwen4's capacity comes from a different source — 30 of 40 layers having
no growing cache — so the comparison is not "whose KV quantizer is better". Two model families,
two entirely different capacity mechanisms.

The one genuine overlap is the *format*: Loom already carries `encoding.f4e2m1` with e8m0 block
scales, and we have proved the e2m1 to e4m3fn widening exact over all 16 codes and the deployed
descriptor path equal to it (`tmp/lark/lean/Lark/NumericFormats.lean`). That is the NVFP4 unpack
step, already certified — it would carry over to a Qwen4 NVFP4 KV experiment unchanged.

## 5. What to check first, in order, before any work

1. Does any AMD path actually read an NVFP4 KV cache? The day-0 AMD command does not. Until one
   does, "Qwen4 on our cards" means either BF16/fp8 KV (losing the trained format) or Octave
   (a different regime with TBD quality).
2. Has Octave's quality been measured anywhere? Its own doc says TBD. Capacity without quality is
   a capacity estimate, and the whole thread's premise is that quantized KV is safe *because the
   model was trained for it* — which is true for NVFP4 and unproven for Octave.
3. Does QSA's indexer survive 3-bit K? The indexer is a separate fp8 cache and its own scoring
   path; QSA selects 2,048-token blocks, so a mis-scored block is a silently dropped context.
   That is the failure mode to test for, not perplexity.
4. Is the 204 tok/s build reachable? It is a research branch with pieces not being upstreamed
   (runtime-compiled MoE router, reduced draft vocabulary, HIP graph chaining needing a ROCm
   change). Main is 34-40 tok/s and the gap is the work.

## 6. What would be ours, if we do pick it up

Not another quantizer. Two things we already have the machinery for:

- **The format certificate** (§4) — done, and it is the exact operation NVFP4 decode performs.
- **The nibble/scale/gather address arithmetic** as a proof rather than a check, in the same shape
  as `Lark.KvReadAgree`: a page-gather that indexes a block-scaled payload has the same two-function
  agreement question our KV arena has, and the same failure mode — a reader and a writer disagreeing
  about bytes per slot, silently.

Anything beyond that is a new implementation project, and the first line of it is §5's first
question, not a kernel.
