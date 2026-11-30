# SPEC — int8 + per-32-element block-scale KV store for the 4 global-attention layers

Program: `evidence/programs/llm.v0.1.2-deployed.loom` (5,849,037 B, sha256
`113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`).
Kernel line numbers per `/home/user/projects/lean-kernel/docs/20-DEPLOYED-KERNEL-INDEX.md`.
Status: **store patch specified, built, and verified under the gfx1201 emulator without the card**
(§5). Nothing is deployed.

## 1. What changes (and what does not)

Exactly one code path changes: the K store in `g_ink_kv_prep_store` (lines 23381–23558) and its
identical twin `g_ink_kv_prep_store_lv` (lines 83361–83538). Everything else is untouched by
construction — the patcher (`patch_store.py`) is scoped to those two kernel bodies and adds,
never modifies, the offset function:

| What | Before | After |
|---|---|---|
| K element format | e4m3 (`vector.fptrunc` of `k·kf`) | **int8** (`vector.fptosi` of `round(k/d16f)`) |
| K scale | `kf = min(qk_thr/‖k‖,1)` per 128-elem head, **not stored** | **f16 `d = amax/127` per 32-elem block, stored** |
| V element format | e4m3, `rsqrt(mean(V²)+eps)` | **unchanged** (verified byte-identical, §5) |
| K bytes/token/position | 1024 | **1088** (= 1024 int8 + 64 f16 scales) |
| V bytes/token/position | 1024 | 1024 + **64 B pad** (same 1088 stride) |
| `g_kv_offset8` (1024 B/position, paged) | used by both stores + all 20 SWA readers | **unchanged**; new `g_kv_offset8i` (1088) added; SWA keeps `g_kv_offset8` |
| K read sites (11 attention kernels, §4) | `f8E4M3` load, `extf` | int8 load + scale load + `q·d16` |

Read-path equivalence (a card-window risk) is reduced to a *single* change per attention kernel:
dequant `q·d16` instead of `extf(e4m3)`, with the per-position stride constant 1024 → 1088. The
scores math (QK^T/√d, softmax, PV) is otherwise bit-identical input-for-input once K is dequantized.

## 2. The patch (7 named sites, fail-closed)

Implemented by `patch_store.py` (selftest: 7/7 fixture sites + 3/3 negative rejections).
Byte-identical 13-line search blocks; a drift in any byte refuses the patch.

**Site 1 — new offset function** (inserted at line 63, before the Q4_K comment anchor; a copy of
`g_kv_offset8` lines 37–62 with `%position_bytes = index.constant 1088`):

```
func.def inline @g_kv_offset8i(%origins: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) -> (offset) {
  %c1 = index.constant 1 : index
  %c16 = index.constant 16 : index
  %record_stride = index.constant 40 : offset
  %position_bytes = index.constant 1088 : offset          // was 1024 in g_kv_offset8
  ... (identical 16-position-page / per-row map walk; 24 lines) ...
}
```

**Sites 2–4 / 5–7** — in `g_ink_kv_prep_store` and `g_ink_kv_prep_store_lv` respectively:
`%pos_bytes` 1024→1088 (lines 23386 / 83366), the offset call retargeted to `@g_kv_offset8i`
(lines 23388 / 83368), and the K block replaced:

```
// OLD (e4m3, norm-clamp scale, not stored) — 13 lines
    %kv  = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0  = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %ksq = vector.dotf<reassoc|contract> %k0, %k0, %zero_f : vector<4xf32>, vector<4xf32>, f32
    %ktot= kernel.subgroup.reduce<addf> %ksq : f32
    %kn0 = scalar.sqrtf %ktot : f32
    %kn  = scalar.addf %kn0, %eps : f32
    %kf0 = scalar.divf %qk_thr, %kn : f32
    %kf  = scalar.minnumf %kf0, %one_f : f32
    %kfv = vector.splat %kf : vector<4xf32>
    %kout= vector.mulf %k0, %kfv : vector<4xf32>
    %k8  = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %kc  = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>

// NEW (int8, per-32-element f16 block scale) — 27 lines
    %kv  = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0  = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %c8x = index.constant 8 : index
    %kblk_d = index.div %lane, %c8x : index
    %kblk = index.assume %kblk_d [range(%kblk_d, 0, 3)] : index
    %kvb = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x4x32xf32>
    %k32 = vector.load %kvb[%tok, %kh, %kblk, %c0] : view<[%tokens]x8x4x32xf32> -> vector<32xf32>
    %kabs = vector.absf %k32 : vector<32xf32>
    %kamax = vector.reduce<maxnumf> %kabs, %zero_f : vector<32xf32>, f32
    %c127f = scalar.constant 127.0 : f32
    %kd  = scalar.divf %kamax, %c127f : f32
    %kd16 = scalar.fptrunc %kd : f32 to f16
    %kdf = scalar.extf %kd16 : f16 to f32
    %knz = scalar.cmpf one, %kamax, %zero_f : f32
    %kdfv = vector.splat %kdf : vector<4xf32>
    %ksc = vector.divf %k0, %kdfv : vector<4xf32>
    %krd = vector.roundf %ksc : vector<4xf32>
    %knzv = vector.splat %knz : vector<4xi1>
    %kzero4 = vector.splatf 0.0 : vector<4xf32>
    %krs = vector.select %knzv, %krd, %kzero4 : vector<4xf32>
    %kq = vector.fptosi %krs : vector<4xf32> to vector<4xi8>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
    vector.store %kq, %kc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
    %c1024o = index.constant 1024 : offset
    %kso = index.add %ko, %c1024o : offset
    %ksv = buffer.view %arena[%kso] : buffer -> view<8x4xf16>
    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>
```

Why these forms (every one has a deployed-program precedent, so no new language construct is
introduced):
- `view<8x32x4xi8>` + `vector.store vector<4xi8>` — precedent `g_tail_gqa_q4k_g16`
  (`vector.store %packed, %q_view[0] : vector<16xi8>, view<16xi8>`, line 42215).
- `view<8x4xf16>` + scalar `view.store %kd16` — precedent `view.load %d_view[0] : view<1xf16>`
  (Q4_K scale load, line 201); 2-D static views are established (`view<8x128xf8E4M3>`).
- `vector.reduce<maxnumf>`, `vector.roundf`, `vector.select`, `vector.fptosi`,
  `scalar.fptrunc` — all from the deployed `g_quant_q8` (lines 708–740).
- **Cost: +1 f32 load (32-elem block, already in L2 from the 4-elem load) + 1 f16 store per
  32 elements. No LDS, no barriers.** All 8 lanes of a block compute the same 32-elem amax
  redundantly (8×32 = 256 maxnumf per subgroup, vs the old 1 subgroup-reduce) — the store kernel
  is bandwidth-bound (one 256-thread WG per token writing 2 KiB), so this is negligible.
- The 32-elem block load uses the *same* `k_in` memory with a transposed view
  (`[tokens]x8x4x32` vs `[tokens]x8x32x4`): lane l holds elements 4l..4l+3, so lane l belongs to
  block l/8; each block's 32 elements are contiguous in `k_in`, so the 32-elem load is coalesced.

## 3. The arithmetic (and why it is exact)

Per 32-element block b of head h of token t at position p:

```
amax_b  = max(|k[e]|)                         e in block b          (f32, exact max)
d_b     = f32(amax_b / 127.0)                                 (one f32 divide, RNE)
d16_b   = f16(d_b)                                       (the STORED scale)
q[e]    = round_hw(k[e] / f32(d16_b))                      (f32 divide RNE, round half-away, i8)
store   : q at  k_off + h*128 + 32*b + (0..31)
          d16_b at k_off + 1024 + h*8 + b*2   (f16, little-endian)
```

Exactness chain (all verified on the emulator, §5):
1. **`amax` is exact** — max of f32 magnitudes, no rounding at all.
2. **The stored scale is bit-exact**: `f16(amax/127)` is two IEEE ops (f32 RNE divide, RNE
   f32→f16 truncate); the device matches the numpy model **256/256 scales bit-for-bit**,
   including the crafted zero group (`d16 = +0.0`) and the 4096 group (`d16 = 32.25`).
3. **Codes use the stored scale, not the full-precision one**: `q = round(k / f32(d16))`, so the
   read path `q·d16` dequantizes on exactly the grid the codes were quantized to. This is
   deliberately *more consistent* than the existing `g_quant_q8` (which quantizes on full-
   precision `d` but stores `f16(d)`): for a stored f16 scale, `round(v/d16)·d16` is the nearest
   point on the dequant grid, minimizing |recon − v|.
4. **Rounding mode, measured**: `vector.roundf` (default mode) in this toolchain rounds
   **half-away-from-zero** on the gfx1201 emulator — the crafted tie block (amax = 127 → d16 = 1.0)
   gave `0.5→1, 1.5→2, 2.5→3, -0.5→-1, -2.5→-3, 63.5→64`. A numpy RNE reference (`np.rint`)
   mismatches exactly those ties (99.9023% exact, 100% within ±1 LSB); a half-away reference
   matches **100.0000% (8192/8192)**. Any card-window reference must use the measured mode.
5. **Zero-amax group**: `select(nz, round, 0)` forces codes to 0 and stores `d16 = +0.0`
   (verified: 32/32 codes 0, scale bits `0x0000`), mirroring `g_quant_q8`'s zero guard.
6. **Underflow corner** (0 < amax < 127·2^-24 ≈ 7.6e-6, so `d16` underflows to 0): the kernel
   computes `k/0 = ±inf`, `vector.fptosi` **saturates** (`+inf → 0xFF = −1`, `−inf → 0x00`,
   `0/0 → NaN → 0`), and the read path returns `q·0 = 0` — degenerate but safe, no trap.
   Verified on the emulator with a crafted `1e-6` block: all 32 codes `−1`, scale `+0.0`.
   Unreachable for real KV (|k| < 7.6e-6 in an entire 32-block).
7. **The norm clamp `min(qk_thr/‖k‖, 1)` is gone from the new path** (scale is per-block, not
   per-head-norm); large heads are handled by the block scale itself (`4096 → d16 = 32.25`,
   code 127 — verified).

## 4. Read-path contract (for the card window; not patched here)

Each of the 11 global-attention K-read sites currently does, per 4-elem lane chunk
(e.g. `g_ink_flash2_attn_ts2`, `g_ink_flash2_ts2_kload`, `g_ink_gqa_attn_ts2` + `_span_l1`,
`g_ink_gqa_attn_g16` + `_span_l1`, `g_ink_gqa_attn_ts2_8lane` + `_span_l1`):

```
%k4 = vector.load ... : vector<4xf8E4M3>   (from view<...x4xf8E4M3> at pos×1024)
%kf = vector.extf %k4 : vector<4xf8E4M3> to vector<4xf32>
```

becomes:

```
%kq = vector.load %k8view[...] : vector<4xi8>                (pos×1088 + h*128 + 4l..+3)
%d2 = view.load %sview[%h, %blk] : f16                        (pos×1088 + 1024 + h*8 + blk*2, blk = l/8)
%kd = vector.extf ... f16 -> f32 (splat)
%kf = vector.mulf %kext, %kd  where %kext = vector.extf %kq : vector<4xi8> to vector<4xf32>
```

plus the constant change `%pos_bytes 1024 → 1088` at each site. **One subtlety**: the scale is
per 32-elem block, so the 4-elem load at lane l needs the scale of block `l/8`; the natural
implementation loads the scale once per 32-elem block (lanes 8b..8b+7 share it) — e.g. widen the
K load to the 32-elem block, read one f16, dequant the whole block. No score-math change beyond
that: `q·d16` is a drop-in f32 value for the old `extf(e4m3)` input. V read sites are untouched
(V stays e4m3 at the same in-position offset; only the position stride grows).

## 5. Emulator verification (no card, no ssh)

`check_store.py` (all external invocations `timeout`-wrapped; artifacts under `work/`):

1. Copied the evidence program (sha256 verified), patched it (`work/llm.patched.loom`).
2. Compiled `--root=@g_ink_kv_prep_store` with
   `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile` (timeout 120): **base rc=0, patched rc=0** —
   the 5.8 MB program compiles a single store kernel standalone, and the patched kernel builds
   cleanly (hsaco 9,192 B; machine code differs at 2,130 byte positions from base).
3. Ran base and patched through the rocjitsu gfx1201 emulator
   (`QUAL=/home/austinsr/rocjitsu-venus run_bridge.sh`, timeout 300): **both rc=0**
   (8 workgroups × 256 threads; ~1 s each).
4. Compared device output against the numpy model on deterministic inputs (splitmix64 stream,
   seeds fixed) with crafted edge blocks (zero-amax, f16-underflow, amax=127 tie block, ±4096,
   ‖k‖>qk_thr, all-zero V token):

```
K codes exact (int8 vs numpy, half-away)      : 100.0000%  (8192/8192)
K codes within ±1 LSB (RNE reference)         : 100.0000%  (8192/8192)   [8/8192 = the crafted ties]
K scales bit-exact (f16 == f16(amax/127))     : 100.0000%  (256/256)
K base e4m3 (old path, harness/model control) : 100.0000%  (8192/8192)
V planes base vs patched byte-identical       : yes          (patch provably leaves V untouched)
V e4m3 (patched device vs numpy model)        : 100.0000%  (8192/8192)
```

Register cost (compile report): **VGPR 17 → 44 (rounded 48), SGPR 20 → 18, LDS 0 → 0**.
The store kernel is bandwidth-bound; +27 VGPR is immaterial to occupancy at these sizes.

## 6. Memory arithmetic (given facts, restated)

- 4 global layers × 196,608 tokens × 16 KiB/token (fp8 K+V) = 12 GiB.
- int8+block at 1.0625 B/elem (1 B code + 1 f16 scale per 2 elements... precisely 1024 codes +
  64 B scales per 1024-elem position block) → 17 KiB/token = **+6.25%** → **+768 MiB** → **12.75 GiB**.
- Kernel-level: the patch adds exactly 64 B per 1024-elem position block (1024 → 1088), i.e.
  1.0625×, which scales to the 12.75 GiB total at the given 16 KiB/token figure.
- The 20 sliding-window layers are unaffected: fixed 1,024 ring, `g_kv_offset8`/e4m3 untouched.

## 7. The three risks a card window must settle

1. **Numerical gate** — emulator proves the *store* is exact; it cannot prove the *task* is.
   int8+block dequantizes to values that differ from e4m3 by the measured 6.10× smaller error
   (offline study: score error 0.00310 vs 0.01890), but quality parity of the deployed model
   (perplexity / downstream task) needs the card. The store-side exactness (this SPEC) means the
   gate's only free variable is the read-path dequant — a 10-line change per site (§4).
2. **Read-path equivalence** — 11 K-read sites must change dequant + stride; one missed site
   silently reads a misaligned layout (the 1088 stride desyncs every subsequent position).
   Suggested card-window check: byte-diff each attention kernel's K-dequant output against the
   emulator's (which this SPEC's harness can regenerate) on identical KV.
3. **Capacity/soak** — +768 MiB across 4 layers (12 → 12.75 GiB) plus the 2,048-token ring
   growth already shipped; long-context soak at the target working set must confirm headroom on
   the 30 GB card, and the +27 VGPR store kernel should be profiled for no bandwidth regression
   (it writes +64 B/token — a 6.25% store increase — while doing 8× the amax work).
