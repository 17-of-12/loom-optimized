# The reference program, read: 326 kernels against our 248, and 106 shared bodies that differ

Written 2026-12-13 after the steady-state four-stream measurement (70.0 tok/s against the reference's
106.4, ratio 0.657). Until now the reference had only been compared by *behaviour* and by *op lists*
(`research/KERNEL-GAP-20261210.md`); nobody had read its program.

## Provenance

| | |
|---|---|
| reference program | `https://huggingface.co/loom-fun/unsloth-Inkling-2-Mini-loom/resolve/main/program/llm.loom` |
| sha256 | `6b96631f3fbb91ed…`, 11,256,595 B, fetched 2026-12-13 |
| our program | `inkling/tmp/reproduce/apu/llm.loom`, `c8ab834b…`, 8,017,381 B (the deploy of `bad80905` adds 1,120 B) |
| tool | `lean-kernel:scripts/loom-kernel-diff.py` (brace-matches all five def kinds) |

## What the diff says

| | reference | ours |
|---|---|---|
| lines | 156,571 | 110,226 |
| defs | 357 (326 kernels) | 279 (248 kernels) |
| shared names | 272 | 272 |
| shared, body byte-identical | 166 | 166 |
| shared, body differs | **106** | **106** |
| kernels only theirs | **85** | — |
| kernels only ours | — | 7 |

**The 85 are a whole family we do not have**, and the names say what it is: `g_dfl_attention`,
`g_dfl_attn_lds_split`, `g_dfl_attn_lds_combine`, `g_dfl_kv_store`, `g_dfl_kv_store_tail`,
`g_dfl_block_kv`, `g_dfl_kv_offset`, `g_dfl_conv`, `g_dfl_embed`, `g_dfl_add_norm`, `g_dfl_chain`.
`dfl` matches the reference repo's `dfl_head_weights.loom` and `draft_weights.loom`, i.e. it is the
**draft path**, and it stages attention through LDS (`lds_split` / `lds_combine`) in the same spirit
as the staging we just deployed on the target's global attention.

Our seven alone are not a family: three are `_lv` (live-value) variants, one is `g_kv_offset8`, and
two are the nvfp4 `gu` heads we retuned.

## One hypothesis checked and killed

The obvious guess was tensor cores. **Both programs contain zero `wmma`, zero `mfma`, zero
`matrix.` operations** — the SDK has no matrix dialect in either build. A 2× prefill gap is therefore
not a tensor-core difference, and the fix is not "use the matrix units".

## What this changes

The gap is not mysterious and not a hardware property: the reference is a **denser build of the same
design** — 78 more kernels, and 106 of the kernels both programs share have different bodies. That is
readable, and it is the first time we have had the artefact to read.

The next lane should rank the 106 differing bodies by throughput relevance (prefill GEMMs and MoE
first, since those are the rows we lose most), and read the 85 draft kernels against our drafting,
where acceptance is 0.46 on our side against the reference's published 0.55–0.69.

## The full inventory (2026-12-13, second pass)

The first pass compared shared names. This is the whole programme, enumerated from the def lines
(`kernel.def` / `template.def` / `func.def` / `config.def`, all five def kinds, exported or not):

| family | shared | only theirs | only ours |
|---|---:|---:|---:|
| `dfl_` (draft path) | 0 | 19 | 0 |
| moe | 17 | 17 | 2 |
| `mv_` matvec | 14 | 14 | 0 |
| gemm | 26 | 5 | 0 |
| flash2 (prefill attention) | 4 | 3 | 0 |
| norm / kv / mix / attn / qr / sconv / dsp / head / other | — | 19 | 4 |
| **total** | **225** | **84** | **6** |

The six only-ours name our build: the two retuned nvfp4 `gu` heads
(`g_ink_moe_gu_nvfp4_w1_{k2304,q8o_k2304}_r4`) and four `_lv` live-value kernels
(`g_ink_ctrl_apply_norm_f16_pre`, `g_ink_mix2_q4_lv`, `g_ink_qr_prep_lv`, `g_row_scale_f16_live_lv`).

## The root difference, and why "adopt their kernels" cannot mean the whole set

**The reference program contains zero `f8E4M3`. Ours contains 326, across 13 kernels.** They ship
**f16 KV**; we ship **fp8 KV**. Their flash2 tiles are 64 keys wide against our 32, their per-position
KV is 2,048 B against our 1,024, and they read ~30.9 KiB/token where we read 16. That is the same
trade seen from both ends:

| | reference (f16 KV) | ours (fp8 KV) |
|---|---|---|
| KV bytes per token | ~30.9 KiB | **16 KiB** |
| prefill 12K | **2,693 tok/s** | 1,307 |
| decode 132K | 24.9 | 22.76 (~23.6 after the staging deploy) |

Neither dominates. f16 has no dequant in the inner loop and can afford wide tiles, which pays 2x in
compute-bound prefill; fp8 halves the bytes, which pays at depth where bandwidth governs.

**Adoption of the f16-coupled kernels is forbidden by our own record, not by preference.** AGENTS trap
46: an f16-KV arena variant on gfx1151 faulted on 2 of 2 serves at the first kernel — `DATA_LOSS(15)`,
then a GPU reset whose MES teardown failed — killing `loom-serve`, `halogen.service` and
`strix-console`, with **a human reboot as the only recovery**. The rule before any repeat is: prove the
arena geometry agrees and pass the reduced-shape L1 chain (which now exists). And even then the
representation is chosen at registration, so an f16 prefilling stage would also be the f16 decoding
stage — it would hand back the depth advantage.

**Therefore:** read all 84, adopt only what is ABI-clean and representation-independent (21 identified
in `tools/c2/ref-body-diff-20261213/`), and close the prefill gap **inside fp8** by widening our tile
toward their 64 keys. That is the next test and it needs no card.
