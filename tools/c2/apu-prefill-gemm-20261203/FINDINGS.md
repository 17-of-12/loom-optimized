# apu-prefill-gemm-20261203 — FINDINGS

Question: why is the published `Inkling-2-Mini-Swift-loom` program 1.55x faster at deep prefill
than our `Inkling-attnv2-pool64` program, on the same box (`strix-play`, gfx1151), same prompts.
GPU was reserved all day for the draft-recheck campaign, so this is compile-time + IR + ISA analysis
only — no timings were taken here; the timings quoted are the ones given in the task.

## Provenance (everything below is reproducible from files in this directory)

| artifact | value |
|---|---|
| `work/ours.llm` | sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`, 5,855,509 B = `Inkling-attnv2-pool64/llm.loom` (matches the given hash) |
| `work/ref.llm` | sha256 `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5`, 8,009,177 B = `Inkling-2-Mini-Swift-loom/llm.loom` (matches the given hash) |
| `work/compile.sh` | compiled **all 35 export names** of both programs with `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile --target gfx1151` -> `work/{ours,ref}.<kernel>.hsaco` + `.report.json` (gzipped here, 35/35 succeeded) |
| `work/<side>.<kernel>.hsaco` | 35 objects total — 16 from ours, 19 from the reference (13 shared export names, 3 ours-only, 6 ref-only; full list in §1) |
| `work/*.report.json.gz` | the compiler's own per-kernel reports (instruction counts, VGPR/SGPR, LDS, occupancy, wait plan) |
| `listing/EXTRACT-ours.txt`, `listing/EXTRACT-ref.txt` | the flattened comparison tables produced from those reports (`work/extract.py`) |
| `listing/*.hsaco.lst.gz` | `llvm-objdump -d --mcpu=gfx1151` disassembly of all 35 objects (`/home/austinsr/rocjitsu-venus/.../llvm-objdump`) |
| `listing/ISA.txt` | opcode histogram per object (`work/isa.py`) — MMA/VALU/SALU/global/LDS counts + named MMA instrs |

Given arithmetic kept as the frame (not re-derived): 2.9k/11.5k cold 2,354/2,360 (ref) vs 1,622/1,591
(ours); 126,846-token prompt 1,599 tok/s + 79.3 s TTFT (ref) vs 907 tok/s + 139.8 s (ours); ours at
261k = 539 s single-row. 25 TFLOP/s (ours) vs 39 TFLOP/s (ref) = the 1.55x, and KV re-reads are
~126 GiB for a whole 261k prefill (~1 s at 130 GB/s), so this is not a bandwidth question.

## 1. Inventory — the kernels that exist, and their declaration form

`kernel.def` lines were parsed out of both programs and cross-checked against the compiled set.
This table is the single most useful thing in the directory:

| export name | ours `kernel.def` | ref `kernel.def` | ours hsaco B | ref hsaco B |
|---|---|---|---|---|
| `g_ink_attention_flash2_ts2` | **`target(@rdna3)`** | generic | 46,064 | 25,584 |
| `g_ink_attention_flash2_swa` | **`target(@rdna3)`** | generic | 50,160 | 25,584 |
| `g_ink_attention_flash2_partial` | **`target(@rdna3)`** | generic | 66,552 | 46,072 |
| `g_ink_attention_flash2_partial_swa` | **`target(@rdna3)`** | generic | 50,176 | 46,080 |
| `g_ink_attention_flash2_far` | — (does not exist) | generic | — | 17,392 |
| `g_ink_far_zero` | — | generic | — | — |
| `g_attention_fallback_list` | generic | generic | 9,200 | 9,200 (**sha256 identical** `4f28db1090d5ede1…`) |
| `g16_ink_attn_split_listed` | generic | generic | 9,200 | 9,200 |
| `g16_ink_attn_split_listed_swa` | generic | generic | 9,208 | 9,208 |
| `g16_ink_attn_combine_listed` | generic | generic | 9,208 | 9,208 |
| `g_ink_attn_split` | generic | generic | 17,376 | 9,184 |
| `g_ink_attn_split_swa` | generic | generic | 9,192 | 9,192 |
| `g_ink_attn_split_span` | generic | generic | 17,384 | 13,288 |
| `g_ink_attn_split_swa_span` | generic | generic | 13,296 | 13,296 |
| `g_ink_attn_split_span_l1` | generic | — | 17,392 | — |
| `g_ink_attn_combine` / `_l1` / `_l1_merge` | generic | `_l1`/`_l1_merge`: — | 9,184 / 9,176 / 9,180 | 9,184 / — / — |
| `g_ink_attn_direct` | — | generic | — | — |
| `g_ink_attn_split_span_q1` / `_q2` / `_q4` | — | generic | — | 17,392 / 25,584 / 37,888 |

Three facts fall out of this table:

1. **Toolchain is not the variable.** `g_attention_fallback_list` compiles **byte-identical** from both
   programs (same sha256, both `generic`). So loom-compile 0.3.0 + gfx1151 produce the same machine
   code from the same source; every other difference below is a *source* difference.
2. **Every one of our four `flash2_*` kernels is a `target(@rdna3)` specialization; every one of the
   reference's five is a plain `kernel.def`.** Our fast path is arch-pinned to a target family, the
   published fast path is not. (Both programs also carry 9-15 `@rdna4` definitions for other families,
   so this is a deliberate authoring choice, not a version skew in the compiler.)
3. **The reference ships a fifth flash2 kernel we simply do not have** (`g_ink_attention_flash2_far`,
   768-lane workgroups) plus `g_ink_far_zero`, and its `ts2` takes three extra buffer arguments that
   ours does not have at all. See §5/(e).

Launch configs (all quoted from the programs; `kernel.launch.config` is symbolic, the constants are literal):

| kernel | ours workgroups / workgroup_size | ref workgroups / workgroup_size |
|---|---|---|
| `flash2_ts2` | `(tokens/16, 8, 1)` / 192 | `(tokens/16, 8, 1)` / 192 — identical |
| `flash2_swa` | `(tokens/16, 8, 1)` / **96** | `(tokens/16, 8, 1)` / **192** |
| `flash2_partial` | `(tokens/16 * 4, 8, 1)` / 96 | `(tokens/16 * 4, 8, 1)` / 96 — identical |
| `flash2_partial_swa` | `(tokens/16 * 4, 8, 1)` / 96 | `(tokens/16 * 4, 8, 1)` / 96 |
| `flash2_far` | — | `(tokens/16, 8, 1)` / **768** |
| `g_ink_attn_split` | `(tokens, KH, S)` / 96 | `(tokens, KH, S)` / 96 |
| `g16_ink_attn_split_listed` | `(count, kvh, S)` / 96 | `(count, kvh, S)` / 96 |

## 2. Compile comparison (from the compiler's own reports + objdump)

Report-derived (full rows in `listing/EXTRACT-{ours,ref}.txt`):

| kernel | instr ours/ref | VALU ours/ref | MMA ours/ref | VGPR ours/ref | LDS B ours/ref | occ% ours/ref | max-outstanding ours/ref |
|---|---|---|---|---|---|---|---|
| `g_ink_attention_flash2_ts2` | **6,462 / 3,195** | **3,697 / 1,691** | 48 / 35 | 249 / 255 | **19,456 / 41,984** | 31 / 31 | 32 / 66 |
| `g_ink_attention_flash2_swa` | **7,815 / 2,969** | **4,880 / 1,815** | 80 / 35 | 246 / 256 | **19,456 / 41,984** | 31 / 31 | 36 / 42 |
| `g_ink_attention_flash2_partial` | 9,806 / 6,252 | 6,153 / 3,470 | 80 / 86 | 239 / 243 | 19,456 / 31,744 | 31 / 18 | 40 / 40 |
| `g_ink_attention_flash2_partial_swa` | 7,825 / 6,717 | 4,072 / 3,610 | 80 / 86 | 252 / 251 | 19,456 / 31,744 | 31 / 18 | 45 / 45 |
| `g_ink_attn_split` | 1,824 / 451 | 996 / 182 | 0 / 0 | 88 / 56 | 4,096 / 0 | 100 / 100 | 32 / 5 |
| `g_ink_attn_split_span` | 1,552 / 1,325 | 608 / 464 | 0 / 0 | 148 / 148 | 0 / 0 | 56 / 56 | 5 / 5 |
| `g_ink_attn_split_swa` | 263 / 264 | 82 / 82 | 0 / 0 | 56 / 56 | 0 / 0 | 100 / 100 | 5 / 5 |
| `g16_ink_attn_split_listed` | 422 / 309 | 180 / 108 | 0 / 0 | 56 / 56 | 0 / 0 | 100 / 100 | 5 / 5 |
| `g16_ink_attn_combine_listed` | 186 / 186 | 63 / 63 | 0 / 0 | 16 / 16 | 0 / 0 | 100 / 100 | 4 / 4 |
| `g_ink_attn_combine` | 372 / 379 | 198 / 188 | 0 / 0 | 23 / 23 | 0 / 0 | 100 / 100 | 4 / 4 |
| `g_ink_attention_flash2_far` | — / 1,864 | — / 978 | — / 32 | — / 200 | — / 19,456 | — / 43 | — / 32 |
| `g_ink_attn_split_span_q1` | — / 1,924 | — / 1,112 | — / 0 | — / 112 | — / 0 | — / 75 | — / 12 |
| `g_ink_attn_split_span_q2` | — / 2,917 | — / 1,739 | — / 0 | — / 136 | — / 0 | — / 62 | — / 12 |
| `g_ink_attn_split_span_q4` | — / 5,383 | — / 3,055 | — / 0 | — / 192 | — / 0 | — / 50 | — / 24 |
| `g_ink_attn_combine_l1` / `_l1_merge` | 194 / — ; 339 / — | 56 / — ; 206 / — | 0 / — ; 0 / — | 22 / — ; 24 / — | 0 / — ; 0 / — | 100 / — ; 100 / — | 5 / — ; 4 / — |
| `g_ink_attn_direct` | — / 320 | — / 160 | — / 0 | — / 60 | — / 0 | — / 100 | — / 8 |

Objdump opcode evidence (`listing/ISA.txt`), the two `ts2` objects side by side:

```
ours  total 6,302  v_mov_b32_e32 827  v_cndmask_b32_e32 629  v_cndmask_b32_e64 532  v_bfi_b32 256
      v_fmac_f32_e32 256  v_cvt_f16_f32 224  v_bfe_u32 224  v_exp_f32 81  v_dual_mul_f32 83
      v_wmma_f32_16x16x16_f16 48  ds_load 96  global_load 183  s_waitcnt 317
ref   total 3,195  v_mov_b32_e32 249  v_cndmask_b32_e64 122  v_cndmask_b32_e32  80  v_bfi_b32   0
      v_fmac_f32_e32   0  v_cvt_f16_f32 192  v_bfe_u32 192  v_exp_f32 83  v_dual_mul_f32 68
      v_wmma_f32_16x16x16_f16 35  ds_load 86  global_load 194  s_waitcnt 265
```

Cross-check with the repo's own ISA analyser (`tools/c2/apu-spanl1-wide-20261203/scripts/isa.py`, which
counts `.long` encodings the objdump build cannot name and finds every loop body from backward
branches — full output for all 35 objects in `listing/ISA-per-kernel-full.txt`):

| kernel | instr ours/ref | `.long` ours/ref | load | store | move | math | addr | ctrl | expand | loop bodies ours/ref |
|---|---|---|---|---|---|---|---|---|---|---|
| `flash2_ts2` | 7,253 / 3,279 | 951 / 84 | **197 / 209** | **64 / 64** | **959 / 304** | **1,980 / 848** | 1,160 / 691 | 954 / 505 | 384 / 0 | **73 / 12** |
| `flash2_swa` | 8,537 / 3,056 | 722 / 87 | 291 / 150 | 64 / 64 | 1,215 / 346 | 2,746 / 804 | 1,207 / 646 | 1,414 / 442 | 128 / 0 | **131 / 12** |
| `flash2_partial` | 11,010 / 6,952 | 1,684 / 700 | 269 / 161 | 64 / 64 | 1,082 / 891 | 2,582 / 2,047 | 1,949 / 1,276 | 1,500 / 781 | 896 / 128 | **132 / 42** |
| `flash2_far` | n/a / 1,918 | n/a / 54 | 64 | 67 | 141 | 359 | 519 | 298 | 8 | n/a / 4 |

(Their totals differ from the report's 6,462/3,195 only because they also count `.long` lines —
encodings this objdump build does not name: 951 in ours' `ts2` vs 84 in the reference's, 722 vs 87 in
`swa`, 1,684 vs 700 in `partial`, 54 in `far`. Ratio unchanged, and ours carries ~10x the
unrecognized encodings on the `@rdna3`-pinned kernels; reported as a fact, not interpreted.)

Reading of that block:
- **`move` (register moves + selects) = 959 vs 304, `v_mov_b32`+`v_cndmask` = 1,988 vs 451** — 1,537 of
  the 3,107-instruction gap is pure register shuffling / register selects.
- `v_exp_f32` is 81 vs 83 — the softmax cost is *identical*, so exp2 is not the lever.
- `global_load` 183 vs 194 — ours does **not** save memory ops despite shipping fp8 KV.
- `s_waitcnt` 317 vs 265 with max **32** loads in flight vs **66** — the reference's schedule keeps
  twice the memory latency covered with fewer waits.
- 48 MMAs vs 35 (see §3 for where the extra 13 come from). Both are `v_wmma_f32_16x16x16_f16`;
  neither program uses `v_mfma_*` and neither uses accvgprs (`v_accvgpr_*` = 0 in both).
- `v_bfi_b32` 256 in ours, 0 in ref, `v_fmac_f32` 256 vs 0: two extra code paths in ours
  (f16 repacking via bit-field insert, and the dotf chains — see §3).

## 3. Tile shape — quoted IR, both arms

Identical in both (quoted):

```
ours.llm:25209  kernel.def target(@rdna3) export("g_ink_attention_flash2_ts2") @g_ink_attention_flash2_ts2(%tokens: index) {
ref.llm:1591    kernel.def export("g_ink_attention_flash2_ts2") @g_ink_attention_flash2_ts2(%tokens: index) {
ours.llm:25211    %ckv = index.constant 8 : index          ref.llm:1593   %ckv = index.constant 8
ours.llm:25212    %c16 = index.constant 16 : index          ref.llm:1594   %c16 = index.constant 16
ours.llm:25213    %clanes = index.constant 192 : index      ref.llm:1595   %clanes = index.constant 192
ours.llm:25215    kernel.launch.config workgroups(%tiles_count, %ckv, %c1) workgroup_size(%clanes, %c1, %c1)
ref.llm:1597      kernel.launch.config workgroups(%tiles_count, %ckv, %c1) workgroup_size(%clanes, %c1, %c1)
ours.llm:25346    %ckt = index.constant 32 : index          ref.llm:1733   %ckt = index.constant 32
ours.llm:25349    %cG = index.constant 3 : index            ref.llm:1736   %cG = index.constant 3
ours.llm:25350    %head_value = index.madd %kv, %cG, %wave : index         identical in ref
ours.llm:25308    %cG_w = index.constant 3 : index                         ref.llm:1691  %cG_w = index.constant 3
ours.llm:25354    %k_bytes  = index.constant 8704                            ref.llm:1741  %k_bytes = 8704
ours.llm:25356    %k_view = buffer.view %k_tile -> view<32x136xf16>         ref.llm:1743  -> view<32x136xf16>
ours.llm:25357    %vt_bytes = index.constant 10240                           ref.llm:1744  %vt_bytes = 10240
ours.llm:25359    %vt_view = buffer.view %vt_tile -> view<128x40xf16>        ref.llm:1746  -> view<128x40xf16>
```

So **16 query rows x 32 keys per key-tile, 3 query heads per workgroup, 8 kv heads, 192 lanes,
the same 8,704 B K tile and the same 10,240 B V^T tile** — the tile shape itself is not the answer.
The candidate list asked specifically about key-tile size / heads per workgroup / f16-vs-fp8: all
three are now settled from quoted lines (32 keys; 3 heads; and fp8 vs f16 costs 32 extra
`v_cvt`/`v_bfe`, ~1% of the object).

Different, and this is the content:

```
ours.llm:25398   %rb_view = buffer.view %rel_bias[%origin] : buffer -> view<1024x16xf32>
ours.llm:25399   %r16 = vector.load %r_view[%q_token, %head, %c0] : view<[%tokens]x24x16xf32> -> vector<16xf32>
ours.llm:25455   %m_final,... = scf.for %kt = [%c0 to %key_tiles step %c1](...)          <- inner loop
ours.llm:25540   %rd0_0 = vector.dotf<reassoc|contract> %r16, %bv0_0, %zero_f : vector<16xf32>, vector<16xf32>, f32
                 ... 16 of these dotf inside the kt loop (2 key sub-blocks x 8)
ours.llm:25508   %s0_0 = vector.mma %kl0_0, %qf0, %init : vector<16xf16>, vector<16xf16>, vector<8xf32>   (x8, QK)
ours.llm:25839   %on0_0..%on7_0 = scf.if %need0 -> (8 x vector<8xf32>)
ours.llm:25840     %ac0_0 = scf.for %mc_0_0 = [%c0 to %c16 step %c1](%acc0_0 = %os0 : vector<8xf32>) -> (vector<8xf32>) {
ours.llm:25845       %mhi0_0 = vector.cmpi sle, %iota16, %thr_v0_0 : vector<16xi32> -> vector<16xi1>
ours.llm:25849       %mlo0_0 = vector.cmpi sge, %iota16, %lo_v0_0 : vector<16xi1>
ours.llm:25853       %vs0_0 = vector.select %m0_0, %vl0_0, %zero16h : vector<16xf16>
ours.llm:25855       %rm0_0 = vector.mma %vm0_0, %pt0, %os0 : vector<16xf16>, vector<16xf16>, vector<8xf32>
ours.llm:25856       %acn0_0 = scf.select %isc0_0, %rm0_0, %acc0_0 : vector<8xf32>     <- x16, then x8 blocks
```
vs
```
ref.llm:1714   %pos_bytes = index.constant 2048 : offset        (f16 KV; ours 1024 -> fp8 KV)
ref.llm:1747   // Toeplitz-WMMA relative bias LDS: shared RB[64x24xf16] (3072B) + wave-private B[6x48x17xf32] (19584B).
ref.llm:1748   %rb_lds_bytes = index.constant 3072 : offset
ref.llm:1749   %rb_lds = buffer.alloca<workgroup> align(16) %rb_lds_bytes : buffer -> view<64x24xf16>
ref.llm:1751   %b_lds_bytes  = index.constant 19584 : offset  %b_lds   (f32)
ref.llm:1909   %m_final, %l_final, %o0..%o7 = scf.for %kt = [%c0 to %key_tiles step %c1](...)   <- same loop header shape as ours
ref.llm:1978   kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)
ref.llm:1980   scf.if %wg_has_rb {                                 <- once per workgroup, not per key tile
ref.llm:1987     %rb_m0 = vector.mma %rb_f0, %rf, %init            (3 MMAs total: rb_m0/rb_m1/rb_m2)
ref.llm:2132   %sc0 = scf.if %wg_has_rb -> (vector<8xf32>)          <- read B_lds, no per-element compare/select
ref.llm:2113   %s0_0 = vector.mma %kl0_0, %qf0, %init               (x8, QK — byte-for-byte the same idiom as ours)
ref.llm:2318   %on0_0 = vector.mma %vl0_0, %pt0, %os0               (x8, straight line)
ref.llm:2319   %vl1_0 = vector.fragment.load<lhs> %vt_view[%d16r, %kb0_row] ...
ref.llm:2332   %on7_0 = vector.mma %vl7_0, %pt0, %os0               (no scf.if, no 16x unrolled select loop)
ref.llm:238    %m_init, %l_init_tot, %ai0..%ai7 = scf.if %has_far_init -> (...)   <- the far-stats merge ours has no slot for
```
and in the signature:
```
ours.llm:25216  } launch(%tokens_arg, %layer_arg, %sliding, %context_arg, %pool_arg, %q, %r, %rel_bias,
                          %sinks, %gate, %info, %tiles, %origins, %arena, %out) {
ref.llm:1598    } launch(... same 15 ..., %out, %far_m, %far_l, %far_end) {      <- 3 extra buffers
```

MMA accounting, both objects fully explained:
* ours 48 = 8 (QK) + **16 masked PV** (`rm*`, from the unrolled `%mc_0_0` loop) + 8 masked PV (`rm1`)
  + 16 unmasked PV (`pl*`) + ... i.e. **two PV paths, one per masking case**, plus 16 `vector.dotf`
  for the relative bias.
* ref 35 = 8 (QK) + 8 (`on*` d0) + 8 (`on*` d1) + **3 (Toeplitz bias)** = the minimum, and the causal
  mask is *folded into the bias table in LDS* instead of being recomputed per element.

## 4. Mechanism ranking

Ranked by how much of the 1.55x each explains, with the deciding number for each.

**(1) a — inline relative-bias + elementwise causal masking in vector registers (2x our whole object).**
Deciding numbers: ours 6,462 instructions (report; 6,302 named in the objdump listing) / 3,697 VALU
vs ref 3,195 / 1,691 **for the same
launch config, same tile shape, same occupancy (31%), same global-load count (183 vs 194) and same
`v_exp_f32` count (81 vs 83)**. `v_mov`+`v_cndmask` = 1,988 vs 451. Ours computes the rel-bias
inside the `kt` loop with 16 `vector.dotf` from a global `view<1024x16xf32>` (ours.llm:25398,25540+)
and masks PV with an 8x16 unrolled compare/select chain (ours.llm:25839-25856); the reference
computes it **once per workgroup with 3 WMMAs into LDS** (`rb_lds` 3,072 B + `b_lds` 19,584 B,
ref.llm:1747-1752,1980-1989) and reads it with 86 `ds_load` instead of 1,988 register ops.
**Expected gain: +1.48x on the whole step.** Arithmetic in full below.
**The single measurement that settles it: compile one patched `ts2`** (rel-bias via `rb_lds`/`b_lds`
WMA table, single PV path) **and diff its report against 6,462/3,697** — the prediction is ~3,200/1,700.
Then time it; the timing claim needs ~4 deploys on one 4,096-token prompt. The cheapest precursor to
that, already run here, is the per-loop-body attribution in §2: **73 loop bodies in ours' `ts2` vs 12 in
the reference's** (ours' innermost bodies are 6 instructions — the compiler split the unrolled
select chains into micro-loops; the reference's smallest are 14/30/30/46/47). Everything else in the
ranking is smaller than this or is contained inside it.

**(2) a/c — the `@rdna3` target pin on our flash2 kernels vs the reference's generic definitions.**
Deciding facts: all four of ours are `kernel.def target(@rdna3)`; all five of the reference's are
plain `kernel.def`; `g_attention_fallback_list`, which both declare generically, compiles
**byte-identical** (sha256 `4f28db10…`) — so the compiler is not the variable, the source is. Corroborating
codegen asymmetries that a target-profile mismatch would produce: `v_bfi_b32` 256 vs 0, `v_fmac_f32`
256 vs 0 (ours expands the f16<->f32 and dotf work as scalar-ish ops where ref uses
`v_dual_mul_f32` 68), `s_waitcnt` 317 with max 32 loads in flight vs 265 with 66 in flight.
This is the *reason* (1) is available to us at all: our fast path was written and frozen against a
different target profile, while the published fast path targets the generic/gfx1151 lowering. Fixing
(1) and (2) is one change if we take the reference's kernel bodies (see §5).

**(3) e — missing far-partial merge path (`g_ink_attention_flash2_far` + `%far_m/%far_l/%far_end`).**
Deciding fact: ours.llm:25216 vs ref.llm:1598 — ours `ts2` has no far-stat operands, so it re-derives
`m`/`l` by walking every origin tile in `%tiles`/`%origins`; the reference folds the whole far region
into three buffers (written by the 768-lane `flash2_far`, zeroed by `g_ink_far_zero`) and merges in
constant time. Shape of the evidence agrees: ours falls off at 11.5k (1,591 -> 907 at 126k) where the
reference still holds 2,360 at 11.5k and only falls at 126k (1,599). This is the depth-specific half
of the gap; at 2.9k (where far is empty) the gap is 1.45x, which is what (1) alone explains.

**(4) a — duplicated masked/unmasked PV path (16 extra MMAs + ~1.1k cndmask per tile).**
Deciding fact: ours.llm:25839 `scf.if %need0` (16-MMMA unrolled masked body) + the `else` 8-MMA body
vs ref.llm:2318-2332 (single 8-MMA body). Subsumed by (1) — it is the second-largest block in the same
object. Standalone value after (1): removes the second-largest cost block; do it in the same patch.

**(5) c — workgroup width for the sliding-window kernels.** Deciding fact: ours `flash2_swa`
workgroup_size 96 (3 wavefronts = 3 query heads) vs ref 192 (6 wavefronts = 2 query tiles x 3 heads),
7,815 vs 2,969 instructions. Cost: ours stages the same 8,704 B K tile twice per (kv head, 32 rows).
Bounded: `flash2_swa` is 3.74% of measured dispatch time (DECODE table), so ~3.5% overall. Fix by
widening our swa workgroup to 192 the way the reference does.

**(6) d — fp8 KV vs f16 KV.** Deciding fact: ours `pos_bytes = 1024` (`view<8x128xf8E4M3>`) vs ref
`pos_bytes = 2048`; ours issues **183** `global_load` vs the reference's 194 and needs **224**
`v_cvt_f16_f32` + 224 `v_bfe_u32` vs 192/192. fp8 buys us ~nothing (KV re-reads are ~1 s of a 261k
prefill per the given arithmetic) and costs decode instructions, so it is currently pure downside —
but it is not the lever and should not be the first change.

Explicitly rejected with numbers: **memory bandwidth** (given: 126 GiB for a whole 261k prefill);
**occupancy** (31% vs 31%, 5 subgroups vs 5, 249 vs 255 VGPR — identical, so it cannot be the gap);
**softmax exp2** (81 vs 83 `v_exp_f32`); **register spills** (`wspill = 0` in every report row).

### Expected-gain arithmetic for the top pick

From the given profile, `g_ink_attention_flash2_ts2` is **57.65%** of measured dispatch time
(721,236 ms of 1,250,971 ms in the 4x192k round, mean 479.5 ms x 1,504 dispatches).
Kernel-level ratio if ours matches the reference: 6,462/3,195 = **2.02x** by instruction count,
3,697/1,691 = **2.19x** by VALU count. Using the VALU ratio:
`T_new/T_old = 0.4235 + 0.5765/2.19 = 0.686` -> **1.46x on the whole step**;
using the instruction ratio: `0.4235 + 0.5765/2.02 = 0.709` -> **1.41x**.
Measured gap is 1.55x (25 -> 39 TFLOP/s). So fixing `ts2` alone accounts for ~94% of the gap, and
the remaining ~6% is exactly the swa/partial/partial_swa objects (§2), which are also 1.2-2.6x
oversized. That consistency is why (1) is the top pick rather than a coin flip between (a) and (e).

## 5. What to change first

One change, in this order: **replace our four `target(@rdna3)` flash2 kernel bodies with the
reference's generic flash2 bodies (`ts2`, `swa`, `partial`, `partial_swa`, `far` + `g_ink_far_zero`)
in our program, compile, and diff the reports before any timing.**

1. Copy the reference's `g_ink_attention_flash2_ts2` (ref.llm:1591-2673) into a variant of our
   program in place of ours.llm:25209-26251, keeping our `launch(...)` arg set where the semantics
   match and adding `%far_m/%far_l/%far_end`. This single move imports, as a unit, the LDS
   Toeplitz bias table, the single PV path, the generic (non-`@rdna3`) lowering, and the far-merge
   operands — i.e. candidates (1)+(2)+(4)+(3) at once.
2. Compile with `work/compile.sh` on that variant and diff the report against the two rows already in
   `listing/EXTRACT-*.txt`. Pass criteria: instr count within ~10% of the reference's 3,195 and
   `v_mov+v_cndmask` within ~10% of 451. This is a free check and it is the gate before spending GPU time.
3. Numerics gate: reuse the existing equivalence harness (`tools/c2/apu-spanl1-lds-20261203/
   compile_all_compare.sh` + its `gate_spanl1.py`) so the imported kernel is proven equivalent to our
   current output for the fp8-KV weights package we actually serve — our KV format differs (fp8 vs
   f16), which is the one thing the import cannot be blind about.
4. Only then: 4-deploy timing on the 4,096-token prompt (deck in `tools/c2/apu-reference-diff-20261203/`),
   then the 261k prompt.
5. Second increment: widen `flash2_swa` to 192 lanes / 2 query tiles (candidate 5) and drop the fp8
   KV view back to f16 for the global layers (candidate 6) — both are independent, both are ~1-3%.

Risk register: the reference's `ts2` expects `%far_m/%far_l/%far_end` tensors and `g_ink_far_zero`
initialization, i.e. a runtime-side allocation our program does not have — if the harness cannot
supply them, the fallback is to import the *body* idioms (LDS bias table + single PV path + generic
`kernel.def`) without the far operands, which still captures candidates (1)+(2) and the 1.41-1.46x
estimate, and leaves (3) for a second step.

## 6. Friction

* **The task said "the two programs" but the real unit of comparison is `kernel.def` declarations**, and
  half the answer (the `@rdna3` vs generic pin) is invisible unless you parse the declarations. Nothing
  in the given facts hinted at target qualification; the `target(...)` attribute is not part of the
  "known kernel names" inventory we were handed. Suggestion: include the `kernel.def` header (with its
  attributes) in the fact set for future A/B-vs-reference tasks — it costs one line per kernel.
* **Program sources had to be located by hand.** Two programs live at `/home/austinsr/models/...` on
  this box; the tool dirs under `tools/c2/` each keep their own private copies (`base.llm`, `ours.llm`,
  `applied.llm`) and none of the older dirs index which sha256 they hold, so verifying "is this the same
  program" meant hashing files. A one-line `MANIFEST` (path + sha256) per tool dir would remove that.
* **Report JSONs are 3-11 MB each** (35 of them = 123 MB). They contain per-instruction records that
  `extract.py` flattens to 21 rows; I gzipped them (123 MB -> ~3 MB). Shipping a pre-flattened small
  table from `loom-compile` (or a smaller default report) would make these dirs usable without a
  disk decision every time.
* `llvm-objdump` gives **no local basic-block labels** for these HSACO objects, so the compiler's report
  and the listing cannot be joined at loop granularity — you have to reconstruct loops from backward
  branches (the repo tool does this; a `--print-bb-labels`/source-annotated asm mode from
  `loom-compile` would remove the reconstruction step entirely).
* **There was no index of existing tooling, so I duplicated one.** I wrote `work/isa.py` (opcode
  histogram) before finding `tools/c2/apu-spanl1-wide-20261203/scripts/isa.py`, whose version is
  strictly better (it parses `.long` encodings and enumerates loop bodies via backward branches, and
  supports `--region START END`). Their tool immediately produced the loop-body counts in §2 that my
  version could not. `tools/c2/` has ~30 dated dirs with per-dir script folders and no top-level index
  of what tool does what; a `tools/c2/README.md` with one line per script would have saved the detour.

## Correction 2026-12-05 (from the master-architect review, and measured)

Two claims in this report are wrong and are withdrawn:

1. **"far is empty at 2.9k".** False. `cFAR_MIN = 1056` (`ref.llm:1069`) fires the far kernel for any anchor
   >= 1056, so a 2.9k prompt takes the far path for everything below ~1056 tokens.
2. **The 1.46x instruction-ratio gain model.** Refuted by measurement: the port it predicted
   (6,462 -> 3,597 instructions) moved 4,096-token prefill time by 0.8 %, 10/16 sign test against a 5 % bar
   (`apu-bd-deploy-20261204/RESULTS.md` W3). The kernel is latency-bound on the staging chain at 31 %
   occupancy, not issue-bound, so instruction count is not the lever. See `docs/PREFILL-PLAN-20261205.md`.
