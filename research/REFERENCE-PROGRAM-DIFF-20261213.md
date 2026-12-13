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
