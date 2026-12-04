# apu-moe-20261204 — audit of `g_moe_ggu_nvfp4_fused_sc_k2304` (MoE gu, NVFP4, fused scatter)

Question: where does the MoE gu kernel's ~22 % (step capture) / 7.74 % (full capture) of dispatch
time go, and what to change. Static analysis on venus only: both programs compiled alone for
gfx1151 with SDK 0.3.0, disassembled, histogrammed; arithmetic on the given dispatch profile.
No card time, no service contact. Claim scope: every compile/ISA fact below is `tested` against
the hashed artifacts in `work/` (reproducible with the commands in §7); the bandwidth attribution
in §5-H1 is `unsupported` until a counter or a paired window says otherwise.

## 0. Four premise corrections (each changes what the audit means)

1. **Shared export names: 122, not 13.** Measured: `ours.llm` exports 161 names, `ref.llm` 245,
   intersection 122 (`comm` on sorted `export("…")` sets). The "13 shared" figure is
   apu-prefill-gemm-20261203's §1 bookkeeping of the 35 kernels *that audit compiled*, not the
   programs' export sets.
2. **The kernel does not exist in the reference under that name.** `g_moe_ggu_nvfp4_fused_sc_k2304`
   appears only in `ours.llm` (def :44366, rdna4 twin :44804). The reference's fused-sc gu kernels
   are `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` (ref.llm:4876) and `…_s64i` (ref.llm:5443):
   same family, **same expert layout** (identical `expert_bytes = 2985984`, `block_bytes = 36`,
   nibble mask `252645135`, `tile_info`/`rowmap` ABI, `w`+`w2` fused gu with +1,492,992 offset),
   different ABI (cnt_buf-driven grid, k pinned to 2304, f16 output + `scales_out`) and — the
   structural finding — **two tile sizes run concurrently** (M=128 bulk + M=64 remainder,
   `ref.llm:67963-67964`, split by `g_moe_bucket_split128i`, ref.llm:65571). `s64i` has our exact
   tile shape (64-row tile, 16×32 wave mapping, same 27,648 B LDS), so it is the like-for-like
   comparison; the comparison is made, with the shape/ABI differences stated, per §2.
3. **"Decode window: 8,272 dispatches" is wrong — all 8,272 are prefill-chunk dispatches.**
   DECODE.md §1: every prefill kernel's `last_end` is ≤ 1,209.1 s and the decode phase starts at
   1,209.14 s; gu's `last_end` = 1,208.55 s (`decode_kernels.csv`). The 7.74 % / 96.8 s row is the
   **whole-capture** table of DECODE.md §2, over the 1,256.657 s bundle. Arithmetic confirms:
   8,272 = 4 rows × 44 NVFP4-MoE visits × 47 chunks of 4,096 tokens exactly
   (4×44×47 = 8,272; the other 4 visits per layer-run 752 = 4×4×47 dispatches of
   `g_moe_ggu_q8_0_fused_k2304`, which the same table lists). **The decode phase (last 47.46 s,
   254 steps) never runs this kernel** — it runs `g_ink_moe_gu_nvfp4_w1_k2304_r4` (44/step,
   14.66 ms/step total; DECODE.md §4 step 127) + `g_moe_gu_q8_0_fused_q8_k2304_r4` (4/step,
   2.28 ms). If the orchestrator's target is decode tok/s, this kernel is the wrong target; it is
   the prefill/chunked-prefill MoE gu kernel.
4. **"Whole round: 1,017.4 s" is a unit misread — it is 1,017.444 ms.** `kernels.csv` columns are
   `total_ms`/`mean_ms`: 87 dispatches, total **1,017.444 ms**, mean **11.695 ms**, 22.33 % of the
   4,556.008 ms of *captured* dispatch time in a 5.229 s bundle that **kept 4,096 of 426,074
   dispatch events (1.0 %; 421,978 dropped, `CHUNK_FLAG_TRUNCATED`)** — TABLE.md §1 calls the
   retention "the single most important caveat". The composition number with real retention is the
   other bundle's **7.74 %** (94.37 % of events kept). Both bundles agree on the per-dispatch cost:
   mean 11.7 ms at grid `4608 × 640 × 1`.

## 1. Inventory

### ours — `tools/c2/apu-prefill-gemm-20261203/work/ours.llm` (sha256 `4632583b80b36cfe…`, pin verified)

`kernel.def` + launch config, **ours.llm:44366-44372** (rdna3 def; body 44366-44803, rdna4 twin at 44804):

```
kernel.def target(@rdna3) export("g_moe_ggu_nvfp4_fused_sc_k2304") @g_moe_ggu_nvfp4_fused_sc_k2304(%rows: index, %n: index) {
  %c1 = index.constant 1 : index
  %c64 = index.constant 64 : index
  %c256 = index.constant 256 : index
  %row_tiles = index.div %rows, %c64 : index
  %out_tiles = index.div %n, %c64 : index
  kernel.launch.config workgroups(%out_tiles, %row_tiles, %c1) workgroup_size(%c256, %c1, %c1) : index
} launch(%rows_arg, %k_arg, %n_arg, %xrows_arg, %tile_info, %rowmap, %x, %scales, %w, %w2, %gus, %y) { …
```

88 `template.apply<@sel10_…>` sites (e.g. **:51391**, layer 0 of the step body), passing
`rows=%max_rows`, `k=%nH=2304` (:50953), `n=%nFE=1152` (:51100), `xrows=%t`,
`w = w2 = %m_gu_0` (`blk.N.ffn_gate_up_exps.weight`, `view<382205952xi8>` = 128 × 2,985,984 B),
`gus = blk.N.ffn_gate_up_exps.scale` (128 × f32), `y = %act_sorted` (f32).
`%max_tiles = floor(8t/64) + 128` (:51115-51116) → grid = (18, max_tiles) always; the +128 is the
per-expert partial-tile slack. Measured grid (both bundles): `4608 × 640 × 1` global work-items =
18 out-tiles × 256 threads, **640 row-tiles** → rows_arg = 40,960, live pairs = 32,768
(= 4,096 tokens × 8 slots, `prefill_capacity` 4096 per apu-prof-20261203/NOTES.md).
Bucketing: `g_moe_bucket` (**:42903**) — 128-way expert histogram, `tiles_e = ceil(count_e/64)`,
exclusive scan → **expert-major 64-row tiles**; `tile_info[y] = (expert, live_rows)`,
`rowmap[pair] = token*8 + slot` (÷8 → x row; top-8 ⇒ a token appears at most once per expert tile).

### ref — `…/work/ref.llm` (sha256 `a0c2d09a893c3bb5…`, pin verified)

**ref.llm:5443-5453** (`s64i`, like-for-like tile shape):

```
kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i") @g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i(%cnt_buf: buffer, %n: index) {
  …
  %cnt_word = view.load %counts_v[0] : view<1xi32> -> i32
  %cnt_bnd = scalar.assume %cnt_word [range(%cnt_word, 0, 128)] : i32
  %row_tiles = index.cast %cnt_bnd : i32 to index
  %out_tiles = index.div %n, %tn : index
  kernel.launch.config workgroups(%out_tiles, %row_tiles, %c1) workgroup_size(%cnt, %c1, %c1) : index
} launch(%rows_arg, %k_arg, %n_arg, %xrows_arg, %tile_info, %split_meta, %rowmap, %x, %scales, %w, %w2, %gus, %y, %scales_out) {
  %k = index.assume %k_arg [range(%k_arg, 2304, 2304), …]   ← k pinned, vs ours 64..65536
```

**ref.llm:4876** (`m128i`): same body with 128-row tiles (`%row_tile_count` from `cnt_buf`
0..512, x stage `128x72xf16` = 18,432 B), wave mapping 32 rows × 32 cols.
Launch sites (per layer, e.g. **:67963-67964**): `command.concurrent { m128i[%cnt128, %nFE](…) ;
s64i[%cnt64, %nFE](…) }` — both tile classes of `g_moe_bucket_split128i` (**:65571**) run at once;
m128i takes the bulk (full 128-row tiles), s64i the <128 remainders. Output is f16 (`%act16`) +
per-row scales (`%s_rows`), then a separate dequant/combine path — ours writes f32 `%act_sorted`
and quantizes in `g_row_scale_f16_tiles`.

Decode-phase kernel in ours (for the record, not audited): `g_ink_moe_gu_nvfp4_w1_k2304_r4` at
**ours.llm:22561** (shared export name with ref), `g_ink_moe_dn_nvfp4_w1_k1152_r4` at :23030.

## 2. Compile comparison (gfx1151, SDK 0.3.0, alone; reports + listings in `work/`)

`work/extract.py` output on the two `--compile-report=details` JSONs:

| metric | ours `…fused_sc_k2304` | ref `…f16o…_s64i` | ref `…f16o…_m128i` |
|---|---|---|---|
| instructions (`emission.instruction_count`) | **1043** | **1035** | 1702 |
| code bytes | 5,604 | 5,684 | — |
| VALU (`vector_alu_count`) | 719 | 725 | 1,292 |
| SALU | 42 | 81 | — |
| MMA (`wmma_count`) | **16** `v_wmma_f32_16x16x16_f16` | **16** same | 32 |
| MFMA / dot | 0 / 0 | 0 / 0 | — |
| VGPR | 104 | 104 | 152 |
| SGPR | 34 | 38 | 40 |
| LDS bytes | **27,648** | **27,648** | 36,864 |
| occupancy % | **50** | **50** | 37 |
| limiting resource | amdgpu.lds | amdgpu.lds | amdgpu.lds |
| spills (`allocation.spill_count`) | 0 | 0 | 0 |
| `wait_plan.max_outstanding_before` | 8 | 8 | 8 |
| global loads (static) | 16 | 17 | 21 |
| global stores | 16 (b32) | 18 (b32) | — |
| conversions | 4 | 32 | — |
| subgroup size | 32 (wave32, 8 waves/WG) | 32 | 32 |
| resident subgroups/SIMD | 8 of 16 | 8 of 16 | — |

`llvm-objdump -d --mcpu=gfx1151` histograms (LLVM 22.0.0git; region split of the disassembly,
1,088 encodings vs the report's `instruction_count` 1,043 for ours — the 45-encoding difference
equals exactly the 45 undecodable `.long` words (observation; ref's report count differs from its
encoding count by a different margin, so the report's counter is not a plain encoding count):

| opcode class | ours | ref s64i |
|---|---|---|
| global_load_b128 / b64 / b32 / **u8** | 4 / 4 / 4 / **4** | 4 / 4 / 5 / **4** |
| ds_load_b128 / ds_store_b128 / ds_load_b32 | 40 / 10 / 8 | 40 / 10 / 8 |
| v_wmma_f32_16x16x16_f16 | 16 | 16 |
| total disassembled encodings | 1,088 | 1,081 (62 `.long`) | — |

Region split of ours (back edge `s_branch 65022` @ `0x1ACC` → `0x12C4`; k-loop = 36 iterations):

| region | instrs | content |
|---|---|---|
| prologue `0x1000-0x12C4` | 143 | address setup, step-0 prefetch (2×b128 x, 2×b64 payload, 2×u8 scale) |
| **k-loop body `0x12C4-0x1AD0`** | **328 / wave / k-step** | 183 VALU + 46 SALU + 52 mem (6 global: 2×b128 + 2×b64 + 2×u8; 6 ds_store_b128; 40 ds_load_b128) + 16 WMMA + 31 undecoded VOP3-family `.long` (0xD4/0xD7 words; objdump and llvm-mc both refuse) + 18 s_waitcnt + 2 s_barrier + 11 s_delay_alu |
| epilogue `0x1AD0-end` | 617 | runs **once** per wave: 239 `v_mul_f32` + 48 `v_exp_f32` + 48 `v_rcp_f32` + 48 `v_add_f32` + 25 `v_dual_mul_f32` (fused activation, 4 chains × 32 f32/thread), 16 `global_store_b32`, rowmap/inverse re-reads |

Dynamic per wave: 143 + 328×36 + 617 ≈ 12,568 instrs → the epilogue is 59 % of the *static* code
but ~5 % of the *dynamic* code. **ours ≈ ref s64i within 1 %** — the attention-kernel story
(6,462 vs 3,195 instrs) does **not** repeat here; there is no code-bloat gap to close.

Loop-body load/store excerpt (ours, `0x1820-0x1858` — the step+1 prefetch inside the pipelined loop):

```
	s_barrier                                                  // 000000001824: BFBD0000
	global_load_u8 v18, v8, s[26:27] offset:4095               // 000000001828: DC420FFF 121A0008   ← w scale byte
	global_load_b64 v[20:21], v16, s[28:29] offset:4095        // 000000001830: DC560FFF 141C0010   ← w2 payload 8 B
	global_load_u8 v8, v8, s[16:17]                            // 000000001838: DC420000 08100008   ← w scale byte
	global_load_b128 v[24:27], v[28:29], off                   // 000000001840: DC5E0000 187C001C   ← x 16 B
	global_load_b128 v[28:31], v[30:31], off offset:16         // 000000001848: DC5E0010 1C7C001E   ← x 16 B
	global_load_b64 v[22:23], v16, s[16:17] offset:4           // 000000001850: DC560004 16100010   ← w payload 8 B
	s_cbranch_scc0 145                                         // 000000001858: … (wave_live guard)
```

MMA excerpt + back edge (ours):

```
	v_wmma_f32_16x16x16_f16 v[40:47], v[88:95], v[72:79], v[40:47] // 0000000018CC: CC404028 1CA29158
	v_wmma_f32_16x16x16_f16 v[56:63], v[88:95], v[80:87], v[56:63] // 0000000018D4: CC404038 1CE2A158
	… (16 total per wave per k-step) …
	v_wmma_f32_16x16x16_f16 v[64:71], v[80:87], v[88:95], v[64:71] // 000000001A94: CC404040 1D02B150
	s_barrier                                                  // 000000001AA0: BFBD0000
	… s_branch 65022 @ 0x1ACC → 0x12C4 (k-loop back edge) …
```

## 3. The memory story

**Per (token, expert-slot) pair, per gu layer visit:**

- **Weight bytes: 46,656 B** — but only as an amortization: the pair's 64-row tile streams its
  expert's **entire** gu block, 2,985,984 B, across 18 out-tile workgroups
  (18 × 165,888 B; 165,888 = 64 weight rows × 36 k-blocks × 36 B × 2 halves), and the block is
  re-read once per tile assigned to that expert: `tiles_e = ceil(pairs_e/64)` ≈ **4×** at the
  measured 4,096-token chunks (32,768 pairs / 128 experts = 256/expert), more under skew.
- **Widths and strides:** payload `global_load_b64` (8 B = 16 nibbles), scale `global_load_u8`
  (1 B per 16-value sub-block); weight-row stride 1,296 B (36 blocks × 36 B); expert stride
  2,985,984 B; x row stride 4,608 B (2,304 × f16). A 36 B block = 4 B ue4m3 scales + 32 B payload,
  so the u8 scale loads land in the same sectors as the b64 payload loads — DRAM-free, but 2 extra
  load instructions + waitcnt pressure per thread per k-step (512/WG/k-step).
- **NVFP4 expansion is per vector, not per byte:** per 8 B payload (16 values) + 1 B scale →
  nibble split (and/shr/and) → 16-entry i8 LUT per nibble half via
  `vector.table.lookup`, lowered by plan `amdgpu.table_lookup.strategy.packed_byte_permute_tree`
  to **21 target ops each — 4 lookups → 84 emitted ops per thread per k-step** (report
  `source_low.selection_summaries` row 27; the loop also carries 40 `v_perm_b32` + 31 undecoded
  VOP3 words) → f16 bitcast → `v_pk_mul_f16` by the scale → **stored to LDS as f16 (16 bits/value,
  3.6× the global width)**. MMA consumes f16 (`v_wmma_f32_16x16x16_f16`); **neither kernel has a
  native nvfp4 MMA path** — the 4-bit weights are expanded in registers, through LDS, into f16.
- **A token's 8 experts are scattered, not contiguous:** `rowmap` is expert-major (bucket kernel
  :42903), so the 8 pairs of a token land in 8 different tiles / 8 different expert regions of the
  382 MB buffer. Each expert region is itself read as contiguous 64-row slices (128 B-contiguous
  payload runs per row per k-step, rows at 1,296 B stride). Within a tile the 64 pairs are 64
  *distinct* tokens (top-8 ⇒ no token repeats within one expert) sharing the expert block; their x
  rows are scattered 128 B segments.
- **x re-read amplification: 144×.** Each pair's x row (4,608 B) is read by all 18 out-tile WGs of
  its tile and the token appears in 8 slot tiles: 2.72 GB of x loads per dispatch vs 18.9 MB
  unique. The 18 WGs of a row-tile are consecutive grid-x and run concurrently, so most of the 18×
  is cache-absorbed; the residual is unmeasured offline (§5-H3).
- **Arithmetic intensity per LDS round-trip:** per WG per k-step: 24,576 B staged (6 × ds_store_b128
  × 256 threads… 3 stages × 8,192 B useful), 163,840 B read back (40 ds_load_b128 × 32 lanes ×
  16 B × 8 waves), 1,048,576 FLOP (128 WMMA × 16×16×16×2). → **42.7 FLOP per staged byte, 6.4
  FLOP per LDS read byte**. w/w2 elements are read from LDS exactly once; x elements twice (the two
  col-group waves). The 72-column stage padding (64→72) adds 12.5 % LDS for bank-conflict avoidance.

**Implied bytes per token per layer visit** (measured chunk geometry, uniform routing):

```
weights   8 pairs × 46,656 B            = 373,248 B
          (= 8 pairs × [4 tiles/expert × 2,985,984 B ÷ 256 pairs/expert])
x unique  1 × 4,608 B                   =   4,608 B
y write   8 × 1,152 × 4 B (f32 act)     =  36,864 B
                                total ≈ 414.7 KB / token / gu visit
per dispatch (4,096 tokens): weights 512-576 tiles × 2,985,984 B = 1.53-1.72 GB
                            → 1.53 GB / 11.7 ms = 131 GB/s  (1.72 GB → 147 GB/s)
```

**Check against the model's expert size:** expert gu = gate+up = 2 × 1,152 × 2,304 = 5,308,416
params (MODEL-GEOMETRY.md:15 hidden 2,304, :20 intermediate 1,152) at 4.5 bits/value
(36 B per 64 values: 32 B payload + 4 B scale) = **2,985,984 B = the `expert_bytes` constant**,
and `view<382205952xi8>` = 128 × 2,985,984 exactly. The per-pair 46,656 B = 2,985,984/64 is the
block amortized over one tile; the ×4 is the tile duplication. The 131-147 GB/s weight-stream rate
lands on the project's device frame of **130 GB/s** (apu-prefill-gemm-20261203/FINDINGS.md:24) —
i.e. the kernel's weight stream alone accounts for essentially the whole 11.7 ms if that frame is
the device's effective bandwidth.

## 4. Second copy pass?

**No operand is re-read inside the kernel.** Per WG per k-step each weight byte is loaded exactly
once (payload b64 + scale u8 per matrix, no reload); x is staged once per k-step; the pipeline is
prologue/loop/epilogue with a single pass over k. The epilogue re-reads `rowmap` and the inverse
scales (3 × global_load_b32, rowmap re-read at :44733-44734) — O(1) per WG. The re-reads that exist are
**cross-workgroup, structural**: expert block × `tiles_e` — **≈4× avoidable per dispatch**
(1.53-1.72 GB read vs 0.382 GB unique); the remaining multipliers are design-intrinsic: 47 chunks
× 4 rows each re-stream the expert set for their own tokens (8,272 dispatches × 1.53 GB =
12.65 TB over the whole capture vs 382 MB unique — but only the 4×/dispatch factor is removable
without changing the tiling). Plus x row × 18 out-tiles × 8 slots (144×, mostly cache-absorbed).
There is no instruction-level copy bug of the kind the attention audit found.

## 5. Three ranked hypotheses

### H1 (rank 1) — expert-weight duplication: every 64-row tile re-streams its expert's full block

- **Where:** `ours.llm:44408-44409` (`expert_bytes = 2985984`, `expert_off = expert × expert_bytes`)
  and `:44464` (`w_row_origin = out_row × 1296 + expert_off` — no cross-tile reuse), grid from
  `:44371`, bucketing `:42903` (`tiles_e = ceil(count_e/64)`).
- **Mechanism:** the grid is over (token,slot) tiles; a tile's 18 WGs read the expert block exactly
  once, but a second tile of the same expert reads the same 2,985,984 B again from DRAM. At the
  measured chunk scale that is ≈4× per dispatch (1.53-1.72 GB vs 0.382 GB unique); the 47-chunk /
  4-row re-streaming on top of it is intrinsic to the chunked design, not this kernel's fault.
- **Expected gain:** weight traffic 1.53-1.72 GB → 0.382 GB per dispatch. At the measured
  131-147 GB/s weight-stream rate and if the kernel is bandwidth-bound at that margin: 11.7 ms →
  ~3-4 ms (up to ~2.5-3× on this dispatch); a M=128 tile halves it (→ ~2× less) at 37 % occupancy.
  The bound is the non-bandwidth remainder, which is unmeasured offline.
- **The reference already ships this fix:** `g_moe_bucket_split128i` (ref.llm:65571) + concurrent
  `m128i` bulk / `s64i` remainder launches (ref.llm:67963-67964). m128i costs: occupancy 37 % vs
  50 %, 152 VGPR, 36,864 B LDS (compiled here: `work/ref…m128i.report.json.gz`).
- **Deciding fact:** DRAM bytes per dispatch. The IRPF bundles carry **no counters** for this
  device (apu-prof-20261203/NOTES.md: 8060S has no executable-traces profile; both bundles' counter
  collections are empty), so it cannot be decided on venus. Decisive measurement = paired card
  window (ours vs ref split-128i design, identical routing) or a counter run on a scratch device.
  Offline proxy already computed: weight-stream rate 131-147 GB/s == the 130 GB/s device frame.

### H2 (rank 2) — software nvfp4 dequant: permute-tree LUT, 84+ ops per 64 weights, shared by both kernels

- **Where:** IR `ours.llm:44536-44610` (deq0/deq1: `func.call @g_ue4m3_to_f16` :44536/:44586,
  `vector.table.lookup %deq0_cb[%deq0_lower]` :44559-44560/:44609-44610); ISA loop `0x12D8-0x1820` (40 `v_perm_b32`, 31 undecoded VOP3
  words, 32 `v_and`, 14 `v_lshrrev`, 26 `v_cndmask` per wave per k-step); report
  `selection_summaries` row 27 (4 lookups → 84 emitted, plan `packed_byte_permute_tree`).
- **Mechanism:** 16-entry i8 LUT per nibble half through a byte-permute tree + scalar-ish ue4m3
  scale conversion, then f16 mul — dequant-family ops (40 `v_perm_b32` + 32 `v_and` + 14
  `v_lshrrev` + 8 `v_or` + 26 `v_cndmask` + the 31 `.long`) ≈ 151 of the ≈214 VALU-pipe
  instructions per wave per k-step, against 16 WMMA (≈13:1). Both kernels inherit it (same
  lineage); no native nvfp4→f16 path exists in either code object.
- **Expected gain:** a mantissa-OR int4→f16 trick (2-3 ops per 2 values) plus vectorized scale
  broadcast could cut loop VALU ~40-50 %; if the dequant chain is the latency/issue driver
  (18 s_waitcnt per iteration, 50 % occupancy suggests stalls), 15-25 % kernel time — **orthogonal
  to H1, stacks on top**.
- **Deciding fact:** compile a patched dequant offline (free; instruction-count delta decides the
  mechanism), then a card A/B decides the gain.

### H3 (rank 3) — LDS-pinned residency: 2,048 B over the next tier, plus x re-read residual

- **Where:** stage allocas `ours.llm:44439-44443` (3 × 9,216 B = 3 × 64×72 f16 = 27,648 B);
  report `target_resources.residency.unique_limiting_resource` = `amdgpu.lds`, units 27,648,
  **`reduction_units_to_next_better_tier: 2048`**, current_tier 8 of best_tier 16;
  u8 loads at ISA `0x1828`/`0x1838`; 18 `s_waitcnt`/iteration.
- **Mechanism:** the compiler itself names a concrete lever: 27,648 − 2,048 = 25,600 B crosses to
  the next residency tier. Unpadded stages would be 3 × 64×64 f16 = 24,576 B; even a modest
  66-col padding (3 × 64×66×2 = 25,344 B) fits under the threshold, while the shipped 72-col
  padding (27,648 B) does not. The 72-col padding presumably buys conflict-free WMMA operand reads
  (or stage-overlap headroom) — shrinking it trades bank behavior for occupancy.
- **Expected gain:** tier 8 → 10 subgroups/SIMD is +25 % latency hiding if occupancy scales
  linearly (50 % → 62.5 %); the traffic side is untouched, so this is a stall-hiding lever only.
  The x re-read residual (144× amplification, mostly cache-absorbed) rides along unmeasured.
  Caveat: whether 10 concurrent subgroups at 104 VGPR fits the VGPR file is not verifiable from
  the report alone — the residency block lists LDS as the only limiting resource, and the compile
  experiment settles it.
- **Deciding fact:** offline and free — patch stage width 72→66 in a local copy of `ours.llm`,
  recompile, check `current_tier` becomes 10 and the instruction mix holds; then a card A/B for
  the actual gain (conflict behavior is the risk). On-card alternative: L2/DRAM counters for the
  x stream. This is the cheapest experiment in the audit — run it before any card window.

## 6. What to change first

1. **Port the reference's split design (H1)** into our program: `bucket_split128i`-style bucketing
   + an M=128 bulk gu variant + M=64 remainder, concurrent. The reference package proves the design
   on this exact box and model; our single 64-row kernel is the only structural gap found. Same
   argument applies to the dn sibling `g_moe_gdn_nvfp4_k1152` (13.40 % of the step capture,
   4.66 % of the full capture; dn expert block = 1,492,992 B) — audit it the same way before
   patching both.
2. **Then evaluate H2** (cheaper dequant) on whichever tile size survives; it is orthogonal.
3. **Run H3's offline half first** (patch 72→66-col stage padding in a local copy, recompile,
   check the residency tier) — it is free, and it is the only hypothesis whose deciding fact is
   fully computable on venus. Do not spend card time on it until the tier actually moves.
4. **Provenance note for any window:** per Trap 32, instrument-compiled code folds buffer bases
   differently from the service; the hsaco hashes here are venus 0.3.0 gfx1151 artifacts, not
   production code objects.

## 7. Artifacts and commands (reproduce)

| artifact | sha256 |
|---|---|
| `work/ours.g_moe_ggu_nvfp4_fused_sc_k2304.hsaco` | `a505c89f7eb539e152b54b001da6ced960770d5adb64647bb5c3bc6081d3aa4c` |
| `work/ours…report.json.gz` (gunzip → `instruction_count` 1043 etc.) | `32753e4e3e2d39b619809fab8bf1968e95f9016632b0cf8ad1d23ff507729267` (json) |
| `work/ours….isa.lst` | `da6ed8ad48d9fea61fd39f8a5604249983c7ae05de4b5edc4b21070cf514e51e` |
| `work/ref.g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i.hsaco` | `566d6a4a9ac57e599e227a1833cdb6f5a321ad435841d0bb0a84357b9d208fec` |
| `work/ref…s64i.report.json.gz` | `738a09d4b4c14b78b75c7fe9b5eae7cf3b23a8c4cf2cef85683fecf002f973fe` (json) |
| `work/ref…s64i.isa.lst` | `ec1b9266972f0aa8eb2344b5cfc5f39b513e3d90115b6a5989dfc949dc3ad765` |
| `work/ref…m128i.hsaco` | `0453f54053981038dbc725bd4f0007daa4c5919e297facc031655a88dc282bfe` |
| inputs: `ours.llm` / `ref.llm` | `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` / `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` (pins verified; `work/` holds symlinks to the apu-prefill-gemm copies) |

```sh
# compile (each < 60 s; compile.sh copies apu-prefill-gemm's, timeout 900/kernel)
bash work/compile.sh <abs>/work/ours.llm <abs>/work/ours g_moe_ggu_nvfp4_fused_sc_k2304
bash work/compile.sh <abs>/work/ref.llm  <abs>/work/ref  g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i
bash work/compile.sh <abs>/work/ref.llm  <abs>/work/ref  g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i
# disassemble + histogram
/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump -d --mcpu=gfx1151 \
    work/ours.g_moe_ggu_nvfp4_fused_sc_k2304.hsaco > work/ours….isa.lst   (same for ref)
python3 work/isa.py work/*.isa.lst
python3 work/extract.py work/ours.g_moe_ggu_nvfp4_fused_sc_k2304.report.json \
    work/ref.g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i.report.json
```

Not done (boundaries): no strix-play contact at all this run (the local copies' hashes match the
given pins, so no remote read was needed); no card measurement; the dn sibling kernel not audited;
the 31 undecoded VOP3 words per loop iteration remain unidentified (LLVM 22 objdump/llvm-mc both
refuse `0xD4/0xD7xxxx` under `--mcpu=gfx1151`) — they sit in the dequant region and are counted
as VALU-class by the compiler's own mix, but their mnemonics are `unsupported` here.