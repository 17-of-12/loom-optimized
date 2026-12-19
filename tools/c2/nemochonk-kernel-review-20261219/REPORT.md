# NemoChonk hot-chain kernel-source review (2026-12-19)

Static review of the top 32K-prefill and short-decode kernels of `loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom`
@ `f4be381f` on gfx1151 (Radeon 8060S, 40 CU). Sources read read-only from strix-play 192.168.6.143 and copied to
`sources/`; **all 17 hashes equal strix's** (`work/local-sha.txt` vs `work/remote-sha.txt`, `diff` empty). No card
window, no service change, no strix write. Record `records/review.json`; inputs `records/compile-sweep.json`
(`work/compile_sweep.py`) and `records/derived-rates.json` (`work/derive_rates.py`). **[m]** measured profile ·
**[c]** compiler report · **[d]** derived from cited shapes + a recorded time.

## 1. Launch shape, occupancy, limiting resource [c]

Shares are of the 32K-prefill capture except the ¹ rows (short decode). 25 of 26 hot roots compile standalone
with `loom-compile --target=amdgpu:gfx1151 --root=@K` (0.34 s each, no sibling imports); the exception is
`nc_head_q4_scan_wmma_ep`, whose `config @qwen38.packet_capacity` the package materializes per stage
(`sources/nc_prepare.loom:193-213`) — no report, no claims for it.

| kernel | grid | WG | VGPR | LDS | occ | limiting | share [m] |
|---|---|---|---:|---:|---:|---|---:|
| `…gdp_qkvg_f16_panelA_k64` | `ceil(n/128)×72` | 256 | 240 | 36,864 | 37 % | vgpr+lds | 23.1 % |
| `nc_moe_pf_up_tm128` | `(16, max_tiles)` | 256 | 216 | 18,432 | 43 % | vgpr | 14.9 % |
| `nc_moe_pf_dn_tm128_f16ys` | `(6, max_tiles)` | 256 | 184 | 34,816 | 37 % | lds | 14.1 % |
| `…relu2_f16_pad128_to_panel_k64` | `ceil(n/128)×ceil(N/256)` | 256 | 239 | 36,864 | 37 % | vgpr | 6.5 % |
| `…shdn_latup_panelA_k64_f16out` | `ceil(n/128)×12` | 256 | 240 | 36,864 | 37 % | vgpr | 5.4 % |
| `nc_gdp_prefill_f16_panel_k64` | `(24, n_spans)` | 256 | 189 | **62,816** | **25 %** | lds | 5.2 % |
| `nc_dsa_prefill_sparse_wmma_panel_k64` | **`n_tokens`** | **128** | 213 | 13,568 | 43 % | vgpr | 4.2 % |
| `nc_hc_write_read_norm_f16_pad128_u16` | `n_tokens` | 256 | 73 | 32 | 100 % | max_waves | 3.5 % |
| `nc_dsa_topk_1wg_b128` | **`n_tokens`** | 256 | 21 | 24,704 | 62 % | lds | 2.2 % |
| `nc_dsa_idx_score_pf_v4` | `(q/32, stride/4096)` | 256 | 221 | **52,480** | **25 %** | lds | 2.1 % |
| `nc_moe_mxfp4_up_act` | `(256,10,n_tokens)` | **64** | 115 | 0 | 75 % | vgpr | 21.8 %¹ |
| `nc_moe_mxfp4_down_split{,_r2}` | `(384\|192,10,n_tokens)` | **64** | 106/115 | 0 | 75 % | vgpr | 22.4 %¹ |
| `nc_gdp_in_proj_q8_0_t4_g` | `(2316, has_t4)` | 256 | 96 | 10,240 | 100 % | max_waves | 13.6 %¹ |

## 2. Derived rates — profile time share vs the work in the source [d]

Shapes are cited, not guessed: each launch site in `sources/nc_epoch.loom` passes Q8_0/MXFP4 weight views whose
byte size fixes (K, N) — qkvg `view<10027008xi8>` = 3072×3264, `30081024` = 9216×3264, `15040512` =
4608×3264, `5013504` = 1536×3264 → N = 18,432, K = 3072 (`nc_epoch.loom:1229`); MoE `w_up` `855638016` =
512 experts × 4096 × 408 B (K = 768). Rate = work ÷ recorded per-launch time.

| group | work | time [m] | TFLOP/s | GB/s |
|---|---|---:|---:|---:|
| Q8_0 GEMM family (qkvg + relu2 + shdn_latup) | 268.7 TFLOP, 1,115 GB | 6.569 s | **40.9** | **169.8** |
| MXFP4 MoE prefill pair (up + dn) | 173.2 TFLOP, 575 GB | 5.447 s | **31.8** | **105.6** |
| `nc_hc_write_read_norm_f16_pad128_u16` | 86,144 B/token | 654 ms | — | **207.0** |
| decode `nc_moe_mxfp4_up_act` | 10×4096×408 B/token | 81.4 ms | — | 43–173² |

² bracket, not a value: the bundle records no launch arguments, so bytes/launch scale with an unknown
`n_tokens`; decode stages are `T==1` and `2≤T≤4` only (`nc_prepare.loom:671-687`). Anchors: 256 GB/s theoretical,
**~240 peak / 165-197 effective** (`docs/STRIX-HALO-DEPLOY.md:84-88`).

## 3. Hardware-bound — do not spend a window here

1. **The Q8_0 GEMM chain.** Three shapes (N=18,432 K=3072; N=4096/12,288 K=3072; a fused 768→3072 + 3072→4096)
   land at 40.4–41.0 TFLOP/s **and** 167.8–170.3 GB/s, the top of the measured effective-bandwidth band. A
   shape-independent rate is a machine rate, not a tiling defect.
2. **The wide-residual norm at 207.0 GB/s** sits on the peak anchor: only fewer bytes help (C1).
3. **Prefill host overhead** — command records 0.01–0.37 % (analysis record); the empty-guard launches
   (`nc_gdp_in_proj_q8_0_t8` 188 × 0.8 µs, `nc_dsa_in_proj_q8_0_t8` 47 × 0.7 µs, `nc_dsa_idx_topk2048` 1,606 ×
   ~1 µs) total ~1.8 ms per short capture.
4. **A 256-row GEMM panel is not buildable here.** The accumulator is `vector<16x8xf32>` = 128 f32/lane
   (`nc_linear_wmma.loom:13705-13710`, `cNTOT=16`) at 240 VGPR / 6 subgroups per SIMD; 512 threads = 16 subgroups
   would need 240 VGPR *per workgroup*, which the residency model rejects — so the 128-row panel and its 1.93 GB
   of weight re-reads per launch are structural.
5. **The `43.8 TFLOP/s i8-WMMA peak` behind the earlier "94 % of peak" reading is unsupported.** Every
   `vector.mma` in the 17 sources is `vector<16xf16>` (1,322/1,322; zero integer mma) and
   `v_wmma_i32_16x16x16_iu8` does not assemble on gfx1151 in the f16 operand form (`isa-probe.py` →
   INDETERMINATE; matrix-op syntax is per-target, so that is *not* evidence of absence, while `v_dot4_i32_i8`
   does assemble). Restate the Q8_0 rate against the model's own best kernel.

## 4. Candidates, ranked by upside ÷ (risk × effort)
**C1 — wide-residual streams as f16 (byte-bound, quantified, highest value).** `nc_hc_fused.loom:2893`
(store 2927) reads and writes `view<[n]x3x3072xf32>` while the update (2896) and mix output (2950, f16,
3136-padded) are already narrow; the pad128 variant moves 86,144 B/token at 207.0 GB/s, and f16 streams cut
that to 49,280 B/token (−42.8 %). Ceiling [d]: 0.428 × (654+450+227+222) ms ≈ 0.66 s of 18.49 s prefill (3.6 %)
before any efficiency factor. Experiment: compile gate → (**no L1 fixture exists**) → card window with golden +
KL gate at 2k and 32k per `docs/23` **before** timing — the streams persist across 72 sublayers at retention
0.999, so this is a model-behaviour change, not a kernel detail.

**C2 — price the MXFP4 decode in the MoE prefill pair (29 % of prefill, 22 % below the Q8_0 rate).** The
decode is hand-written asm (`nc_moe_mxfp4_pf.loom:301-397`): 32 instructions per 16 values (4 `v_and`, 4
`v_perm`, 4 `v_lshl`, 4 `v_bfi`, 8 `v_perm`, 8 `v_pk_mul_f16`); the compiled up body is 2,491 vector-ALU vs 128
WMMA sites (19.5:1; dn 740 vs 128). Row padding is *not* the problem — the 16-row `scf.if %blive_N` guards
(`:2520-2534`) leave ~10 % of rows dead, not the 37.5 % a whole-tile model would give. Experiment: compile a
probe with the decode replaced by a constant (same mma shape) and read its static mix; if the ceiling is >15 %,
try one decoder variant and card-A/B it — the probe must never ship.

**C3 — DSA sparse prefill attention: one 128-thread workgroup per token, and a split pair already on disk.**
`nc_dsa_attn.loom:3414-3426` launches `workgroups(n_tokens)` with `workgroup_size(128)`, `:3525` strides key
tiles across the 4 waves, and the launch site passes the runtime `n_sparse` (`nc_epoch.loom:1719`, from
`sp_meta[0]`, `:977-982`). Two facts are solid: the grid is one workgroup per token, and the split form already
exists in the same file — `nc_dsa_mqa_split` (`:53`, writes `[T,16,32,256]` partials) + `nc_dsa_mqa_reduce`
(`:523`) — but the *prefill* path calls the single-WG kernel (the pair is wired for decode only,
`nc_epoch.loom:1706-1708`). Its byte model does **not** close (§6), so **no upside figure is claimed**.
Experiment: call the split+reduce pair for the sparse prefill shape, compile-gate both roots, A/B on the card at
32K and 128K, gated on attention-output identity at current tolerance and on the top-2048 id set.

**C4 — DSA top-k pass 1 does one LDS atomic per candidate score.** `nc_dsa_topk_1wg_b128.loom:43-47` launches one
256-thread workgroup per token (24,704 B LDS → 2 WGs/CU → 62 %, i.e. a single occupancy round); `:172-189` is the
11-bit MSB histogram with `view.atomic.rmw<addi>` per candidate. 1,536 launches × 271.5 µs = 2.2 % at 32K, and the
analysis measured the term growing ~linearly with live context — highest source-level leverage, highest
correctness risk. Experiment: a register-local histogram variant, gated on **set equality of the emitted `topk`
ids**, not on timing.

**C5 — decode MoE work granularity.** 2,560 workgroups of **64 threads** per token per layer for up
(`nc_moe_mxfp4_dec.loom:246-252`), each covering 16 output channels × K=768 (12,288 MAC, ~8 KiB of weights) —
2,048× less per workgroup than a prefill tile; the 168.8 µs mean launch brackets 43–173 GB/s, and **no claim
beyond the bracket** holds until measured. Experiment: a 128-thread/32-channel variant — the one candidate worth
paying for an L1 fixture (1 expert, K=768, 32 rows).

**C6 — LDS-bound occupancy.** `nc_gdp_prefill_f16_panel_k64` (62,816 B → 2 WGs/CU, 25 %; sizes `:2540-2549`, nine
allocas `:2552-2560`, `kdt` 14,336 the best shave) and `nc_dsa_idx_score_pf_v4` (52,480 B → 25 %) are the only two
kernels where an occupancy fix exists; raw ceilings 1.7 % and 2.1 % of prefill — compile-only first, and close
without a card if a variant does not reach 3+ WGs/CU.

**C7 — Q8_0 GEMM registers (240 VGPR, 37 %): not recommended** (§3.4), recorded so it is not re-derived.
Measured away: `nc_moe_mxfp4_down_split`'s 1,020.7 µs short-capture mean is **cold** — the 2k capture has the
same kernel at 59.4 µs, faster than `r2`'s 73.3 µs — so it is not a `T==1` inefficiency.

## 5. Do not touch without the named gate
- **Q4_K_XL trunk exactness** (Q8_0/MXFP4 data path): golden token-by-token + KL (`docs/23` L1/L2) before any
  numerics or layout change, including C1 and C2. **MTP acceptance** (`draft_depth 7`, stages 101/104/108): no
  candidate touches the drafter, but a change that moves a decode step's token count moves draft accounting.
- **Top-2048 membership and tie order** (`nc_tk1w_order_key`) and **sparse-attention output identity** (C3):
  gate on the emitted id set and on attention output at the current tolerance, at 128K as well as 32K.
- **The 16-row MoE sub-block guards**: removing them reintroduces ~37 % dead MMA work on a 128-row tile.

## 6. Not determined here

Launch arguments (k, n, n_tokens, max_tiles) are absent from a dispatch-events bundle, so several rates are
brackets; with no counters, "at the bandwidth band" compares against a named anchor, never measured utilisation.
`panelA_f16out`'s 44 call sites exceed the profiled 40/chunk, so no rate is claimed for it; recorded sums are
lower bounds (7.3 % / 15.6 % of records dropped by the ring). **Open contradiction (C3):** the sparse attention's time and byte model disagree by ~4× at the 240 GB/s anchor —
2,048 keys × 1 KB per token at 8,225 µs/launch admits at most ~985 tokens per launch — and it is launched **8
times per chunk** (96 = 8×12; 8 launch sites from `nc_epoch.loom:1719`), not the "8 layers × 16 sub-batches =
128/chunk" the analysis record states. Settling it needs the launch arguments.

## Friction
Unclear directions: "top 32K prefill and short decode kernel definitions" — the short capture's decode is cold-
contaminated (analysis Anomaly 1), so I used it for work shape and refused its per-launch times as steady state.
Surprising defaults: `loom-compile --root=@K` compiles these kernels **standalone** (0.34 s; the brief allowed for
the opposite), and only `nc_head_q4_scan_wmma_ep` genuinely needs package context.
Missing tooling: no L1 fixture harness exists for any `nc_*` kernel (`tools/c2/nemochonk-*` has no
`check.file.read.npy`), so every candidate's step 2 is skipped or must first pay for a fixture.

## Pre-existing findings
- `nemochonk-profile-analysis-20261219` divides the qkvg rate into a 43.8 TFLOP/s "i8-WMMA peak" the shipped
  kernel does not use (all mma sites are f16) — its "94 % of peak" line needs restating.
- `nc_epoch.loom` carries 44 `panelA_f16out` launch sites (32/8/4) but the profile records 40 launches per chunk;
  one of the two is wrong and the per-shape mix is therefore unverified.
- `nc_dsa_attn.loom` ships a 32-way split+reduce pair (`:53`, `:523`) the sparse **prefill** path does not use.