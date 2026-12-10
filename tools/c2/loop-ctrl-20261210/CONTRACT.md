# L3 `loop_ctrl` fusion — design contract (2026-12-10)

Product of this lane: **a measurement** (per-shape emulator census + a batch-size rule), plus a
byte-identical fused kernel and a rewired variant program. No card.

## 1. What upstream fuses (llama.cpp @ 39e0748, read 2026-12-10)

`ggml_cuda_op_loop_ctrl` (ggml/src/ggml-cuda/inkling2.cu:1545) implements, for the 2304-channel
case, as **two kernels**:

| kernel | block | one block computes |
|---|---|---|
| `ggml_cuda_kernel_loop_ctrl_down_f32` | 256 thr | per (token, 2304/256-channel group): thread-owned 9 cur + 9 msg channels; running `ss_c, ss_m, dd_c, dd_m` (dd = dot with W_down rows 2i,2i+1 while streaming); `__syncthreads` x2 + block reduce of 4 f32 partials; writes `z[t, r]` (64 rank rows total, 2 per thread) = `rsqrt(ss_c/H+eps)*dd_c + rsqrt(ss_m/H+eps)*dd_m` |
| `ggml_cuda_kernel_loop_ctrl_up_f32` | 160 thr | per (token, 2304/160-group): threads 0..63 do one warp-per-row 32-wide dot with W_gain / W_forget, `tanh`, `y = g*m + (1-f)*c`; threads 64..159 do the second 96-row slice |

Fallback `t > 8`: 9 separate unfused ops (concat, rms_norm, mul, mul_mv down, mul_mv up, tanh,
tanh, add, sub, mul, add). Model side (src/models/inkling2.cpp:78-104): per plane
`down = [sit; msg]`, `gate = down @ W_down [64]`, `up = gate @ W_gain`, `forget = tanh(gate @ W_forget)`,
`y = up*msg + (1-forget)*sit` — the same op our `concat_rms -> mv -> apply` chain implements.
The depth mix (ffn message first half) is a separate upstream op (`ggml_cuda_op_depth_mix`).

## 2. What we fuse (scoped)

**One kernel `g_ink_ctrl_fused` replacing the 3-dispatch q/k/v chain per loop layer, in the
non-gemm branch only (t < 64).**

| base dispatch (t<64) | grid x block | per-token work |
|---|---|---|
| `g_ink_concat_rms` (llm.loom:37728) | (T,1,1) x 256 | rms(cur), rms(msg); cat = [norm(cur); norm(msg)] f32 [T,4608] -> global |
| `g_mv_bf16_k4608_r1` (t==1) / `g_mv_bf16_k4608_t4_r1` (1<t<64) (:30837/:30946) | (T,64,1) x 160 | z[t,r] = W_down[r,:] . cat[t,:] f32; per token: 144 x 32-wide chunks, 5-wave tree, sequential 5-partial combine |
| `g_ink_ctrl_apply` (:37784) | (T,36,1) x 64 | per channel: gain/forget = tanh(64-dot with gate); out = gain*msg + (1-forget)*cur |

The fused kernel is **bit-identical to the base chain by construction** (per phase below). The
ffn plane (`g_ink_mix3_concat_rms` + mv + apply) is NOT touched: its z-operand first half is the
depth mix, which upstream also keeps as a separate op. The gemm branch (t >= 64) is not touched.

## 3. Fused kernel: `g_ink_ctrl_fused`

`launch(tokens, c_planes, c_idx, m_planes, m_idx, cur, msg, w_down, w_gain, w_forget, out)`
— same plane addressing as the base pair (cur: [cp][T][576][4] f32, msg: [mp][T][576][4] f32,
out: [T][2304] f32). Grid (T,1,1), block **256 workitems (8 waves)** — one workgroup per token.

- **Phase A — rms (verbatim `g_ink_concat_rms`).** Same loop `i = tid; i < 576; i += 256`,
  same `vector.dotf<4, reassoc|contract>` accumulators, same 256-workitem
  `kernel.workgroup.reduce<addf>` (same tree topology because same workgroup size), same
  `mulf(tot, inv_H) / addf(eps) / rsqrtf`. Second pass stores the exact
  `mulf(xc, splat(irc))` / `mulf(xm, splat(irm))` values to **LDS** instead of global:
  `cat[1152x4]` (18,432 B), plus raw `cur4[576x4]`, `msg4[576x4]` (9,216 B each) for Phase C.
- **Phase B — down GEMV (verbatim `g_mv_bf16_k4608_r1` per-token math).** For r in 0..63:
  waves 0..4 exactly as the base (chunk g = 32w+L per lane; wave 4: only lanes 0..15 live —
  144 chunks of 32; `g_bf16_values` load of W_down[r, 32g:32g+31]; `vector.dotf<32,
  reassoc|contract>`; `kernel.subgroup.reduce<addf>`; lane 0 -> LDS `pv[5][64]`). Waves 5..7
  are idle (the base has no such waves; the combine reads only the 5 real partials, so no
  arithmetic difference). Combine: workitem r adds `pv[0..4, r]` sequentially from a zero
  start — the base's exact per-row order — and stores `gate[r]` to LDS (256 B).
- **Phase C — up + combine (verbatim `g_ink_ctrl_apply` per-channel math).** Workitem j owns
  channels {j, j+256, ..., j+2048} (9). Per channel, the base's exact sequence: z = gate from
  LDS (two 32-f32 loads), W_gain/W_forget rows (two 32-bf16 loads each, `extf`),
  `dotf<32>(w, z[0:32], 0)` then `dotf<32>(w, z[32:64], acc)` per weight, `tanhf<afn>` x2,
  `keep = 1 - forget`, `out = fmaf(gain, msg, mulf(keep, cur))` with cur/msg scalars from
  LDS. The per-channel math has **no cross-workitem combine**, so the 256-item assignment
  cannot change any result.

### What disappears / what is saved (per plane, per token, non-gemm t)

| | base chain | fused |
|---|---|---|
| dispatches | 3 | 1 |
| cat traffic | 18,432 B store + 18,432 B load (global) | LDS only |
| z traffic | 256 B store + 256 B load | LDS only |
| cur/msg re-read | 18,432 B (apply reloads both) | LDS |
| W_down, W_gain, W_forget | 589,824 + 589,824 B | identical (same byte stream, same order) |
| **global bytes saved** | — | **55,648 B** (2 cat + 2 z + cur/msg re-read; = 54.3 KiB) |
| LDS per WG | 20/80 B | 39,184 B (cat 18,432 + cur4 9,216 + msg4 9,216 + pv 1,280 + gate 256 + align) |

### Where we differ from upstream, and why

1. **One kernel, not two.** Upstream splits down/up because its down block (256 thr) and up
   block (160 thr) have different shapes and CUDA grid is per-launch. Our emulator/scheduler is
   per-dispatch; the lane's hypothesis is that 1 dispatch beats 2 at small t. The up part needs
   the same token's rms state, which in our single WG is already in registers/LDS.
2. **Bit-identity, not tolerance.** Upstream's fused kernels are new algorithms (different
   accumulation; their rel_bias comment even says results are not bit-identical). Ours replicate
   the base kernels' per-element arithmetic verbatim, so the L1 gate is **byte-exact** on
   `out` — no KL gate needed (normquant precedent, RESULTS row 47).
3. **We keep the t == 1 vs t 2..63 distinction gone**: base `mv_r1` and `mv_t4_r1` are
   per-token bit-equal (verified: t4_r1 = 4 tokens/WG, same 5-wave per-token accumulation), so
   one fused kernel serves all of t < 64.
4. **Waves 5..7 idle in Phase B** (base has 5 waves). Cost: 3/8 of a 256-WG doing nothing for
   one of 64 row iterations. Accepted for bit-identity; the emulator census measures the cost.
5. **ffn plane out of scope** (depth mix is a separate fusion class upstream too).

## 4. Acceptance / gates

1. **Compile** (Task 3): base kernels + fused kernel for gfx1151 (APU) and gfx1201 (card);
   register/LDS/occupancy table for both.
2. **L1** (Task 4): byte-identical `out` vs the staged base chain (S1 concat_rms -> S2 mv -> S3
   apply) on the emulator, t = 1 and t = 59 (both mv variants exercised). Oracle: **byte
   equality** (not tolerance) because the arithmetic is verbatim-identical by construction; a
   tolerance oracle would hide a construction bug. Negative controls: (a) flip one W_down bit
   -> must differ; (b) drop the sequential combine order (parallel-reduce the 5 partials) ->
   must differ or be flagged; (c) zero a cur group -> output must change only in the expected
   channels (guard path).
3. **Per-shape census** (Task 5): emulator counters (wave_instructions, tick span, global
   bytes) per dispatch, fused vs base chain, at t = 1 (small) and t = 59 (large, max of branch);
   plus a sweep t in {1,2,3,4,8,16,32,48,59} to locate the crossover: the batch-size rule is
   the smallest t at which fused per-token cost (wave-instr and tick span, per dispatch chain)
   <= base-chain per-token cost — with the t = 1 dispatch-count saving (2 fewer launches/plane)
   stated as the decode-path argument. If fused is never cheaper in either metric: report that,
   with the table (a failed fusion is a measurement too; cf. normquant wall-time stop).
4. **Variant program**: `make_ctrl_fused.py` (fail-closed generator, normquant pattern) rewires
   the 48 non-gemm q/k/v branches (144 concat + 144 mv-r1 + 144 mv-t4 + 144 mv-t4_r1 + 144 apply
   + 96 apply_lv launch sites removed on that branch; 144 fused added). Full-program compile for
   both targets.

## 5. Cost model honesty (AGENTS)

The compile-report occupancy model has no bank-conflict or address-permutation term
(docs/50 rows 63, 65) and the emulator's counters are per-dispatch (row 92) — so the census
compares **dispatch chains** (sum over the 3 base dispatches vs the 1 fused), and occupancy
claims are quoted from the compile report with that caveat attached.
