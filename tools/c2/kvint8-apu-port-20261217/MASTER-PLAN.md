# kvint8-apu-port-20261217 — master-architect design (qwen4-max)

Status: design deliverable from the read-only master-architect pass, 2026-12-17. To be
reviewed and executed. Live target: strix-play APU program `bad80905` (local copy
`/home/user/projects/loom-optimized/tools/c2/s52-restore-20261212/programs/patched.loom`),
storage `5133094f` (`apu-rebase-20261206/out/storage.rebase-fp8.loom`).

---

## 1) Recommendation and rationale

**Port K and V both to int8, per-32-element f16 block scales (`d = f16(amax/127)`), in a scale side-arena; keep the code stride at 1024 B/position and the 16-position page geometry exactly as live. Build from `bad80905` (live), not from `c8ab834b` + re-patch: the S52 q1 LDS staging is part of the live kernel and must be re-derived for int8, not dropped.**

Decisions and why:

- **K+V, not K-only.** On gfx1151 every e4m3 element decode is the same 3–4-instruction software
  sequence (`v_bfe_u32`+`v_cvt_f16_f32`+`v_bfi_b32`(+`v_perm_b32`), 18.69% of `flash2_far`
  wave-instructions at 8K prefill, `research/FP8-EMULATION-AUDIT-20261213.md` §3). K-only removes
  half the tax and leaves V — the error-dominant plane under fp8 (rel-L2 0.0248 V vs 0.0094 K,
  `FP8-KV-PERFORMANCE-20261217.md` §4) — in software emulation on every read, including the q1 LDS
  consumer. The old sidecar already reserved 8 unused V scale slots per position, so **K+V costs
  exactly the same bytes as the old K-only sidecar (17,408 B/pos)** and makes the whole pool one
  format: one pairing rule, one oracle, zero `f8E4M3` left in the 13 defs. The encode side wins
  too: both `vector.fptrunc → f8E4M3` software encodes in all 3 writers disappear.
- **Sidecar, not packed-row 1088/1152.** The 1088 in-pool stride is a *measured APU failure class*
  (host commit-scheduling fault, `docs/KVINT8-APU-AB.md`, quoted in `SPEC-SIDECAR.md` §1). The
  sidecar keeps `%kv_position_bytes 1024`, `%block_bytes 16384`, the 16-position page table, and
  every `@g_kv_offset8` code offset byte-identical; only the arena allocation grows. It registered
  and served at 127K on this same SDK 0.3.0 on this same box (`docs/APU-KVINT8-CLEAN-20261202.md`).
  Trap 52 is satisfied by construction: no new allocation id — the side arena lives inside
  allocation 1, declared by the same `%biased_pool` arithmetic the old sidecar used.
- **Per-32 f16 amax/127 scales** (8 heads × 4 blocks × f16 = 64 B/plane/position): the
  emulator-proven granularity of the old branch (codes 8192/8192 exact half-away, scales 256/256
  bit-exact, zero-group and underflow corners verified, `kvint8-spec-20261129/SPEC.md` §3/§5).
  Per-128 would save 48 B/plane/pos but is unproven and coarser.
- **Keep both per-head normalizers; quantize the *normalized* values.** K keeps
  `kf = min(22.627416610717773/(‖k‖+eps), 1)`; V keeps `rsqrt(mean(v²)+eps)`. Those are part of
  the model's computed function (readers never undo them; the model card's softcaps). **Deliberate
  deviation from the old branch:** the old sidecar prep-store dropped the K clamp while the old
  dynfix dyn-store quantized `%kout` *post-clamp* — the old writers disagreed with each other.
  This port makes all three writers identical: amax over the post-normalization 32-block,
  `q = roundf(x/d16)` with zero-group select, `fptosi`. At `draft_depth 3` the verify-path writer
  (`g_ink_kv_prep_store`) runs on every accepted draft, so writer uniformity is a correctness
  requirement here.
- **Do not inherit the old +11.7% number** (trap 47b). It is a directional prior only. The
  pre-registered band is recomputed from this program's own instruction mix (§6, gate G7).
- **Out of scope, hard:** casper/R9700 anything; SDK/host changes; f16 arena experiments (trap 46);
  reference f16 KV on APU.

---

## 2) Layout / byte arithmetic and capacity

### 2.1 Arena map (per KV arena buffer, allocation 1)

```
offset 0                            : code region, 16 planes × pool × 1024 B   (UNCHANGED)
offset pool × 16384                 : scale side arena, 16 planes × pool × 64 B (NEW)
offset pool × 17408                 : end (before +255 alignment bias, 256-B slot rounding)
```

- Code position: 1024 B = 8 KV heads × 128 int8 codes, head-major. K plane = 2·kv_slot,
  V plane = 2·kv_slot+1. Identical layout to fp8 except element type `f8E4M3 → i8`.
- Scale position (per plane): 64 B = 8 heads × 4 blocks × f16 LE. Scale of plane `pl`, logical
  position `p`, head `h`, block `b`:
  `sc_base + (pl·pool + slot(p))·64 + h·8 + b·2`, `sc_base = pool·16384`,
  `slot(p) = 16·map[p/16] + (p mod 16)` — the same page map walk as `@g_kv_offset8`.
- Per position total: 16×1024 + 16×64 = **17,408 B = +6.25%** vs fp8. Code page stays 16,384 B;
  scale page = 1,024 B/plane.
- Block index of a head-dim element range: `b = dim/32`. A 4-elem lane chunk at lane `l`
  (writer/family-A readers): `b = l/8`. An 8-elem chunk at chunk index `c` (q1/q2/q4): `b = c/4`.
  A 16-elem tile at `st_dim` (ts2/partial, `st_dim` multiple of 16): `b = st_dim/32`.

### 2.2 Quantization contract (all 3 writers, both planes, identical)

```
x      = post-normalizer f32 value (kout = k·kf, or vout = v·rsqrt(mean+eps))
amax   = max |x| over the 32-element block (exact f32 max; cross-lane xor 4/2/1 over the 8 lanes of the block)
d16    = f16(amax / 127.0)            (f32 RNE divide, RNE f32→f16 — the STORED scale)
q      = fptosi( select(amax≠0, roundf(x / f32(d16)), 0) )   (roundf = half-away, MEASURED on gfx1201;
                                                             re-verify mode on gfx1151 emulator in L5)
store  : q at the pristine code offset (g_kv_offset8, 1024 stride), view<8x32x4xi8>
         d16 at sc_base + g_kv_offset8s(plane) + kh·8 + (lane/8)·2, view<8x4xf16>
```

Corners: zero block → codes 0, scale +0.0; underflow `0 < amax < 127·2^-24` → d16 = 0, `fptosi`
saturates, read returns `q·0 = 0`; amax = 4096-class → d16 = 32.25, code 127. Codes use the
*stored* scale. The 8 lanes of a block all store the same f16 to the same address — benign
identical-value race, kept verbatim from the proven precedent.

### 2.3 Read contract

`extf(e4m3)` becomes `sitofp(i8) → mulf(splat(extf(d16)))`. Consumers that need f16
(far/ts2/partial MMA paths) add `fptrunc → f16` after the multiply. q1/q2/q4 and family-A readers
consume f32 directly. **No score-math change anywhere**: softmax, sinks, rel-bias, tau hysteresis,
combine untouched.

### 2.4 Capacity at the live deck (rows 4, ctx 196,608, d3, prefix 16, `--memory_bytes=64gib`)

- Logical positions: 4 × 196,608 = 786,432 (49,152 pages). Draft region is a separate allocation
  (2 planes × pool × 2048 B, `%draft_block_bytes 32768`) — untouched, no aliasing (trap 42).
- Sidecar delta = exactly `pool × 1024 = arena_code_bytes / 16`. Committed pool median measured on
  this deck with this program is **42,852,564,992 B** (`s52-window-20261212/RESULTS.md`, G3, both
  arms identical). Code arena is a subset of committed, so delta ≤ 42,852,564,992/16 =
  2,678,285,312 B = 2.494 GiB, hence new committed ≤ 45.35 GiB of the 64 GiB budget — margin ≥
  18.6 GiB. If pool = 2,097,152, delta = exactly 2.0 GiB.
- Pathological worst case (all 16 prefix endpoints full + 4 live rows): 3,932,160 positions ×
  17,408 = 63.9 GiB codes+scales — still under 64 before draft; the elastic budget would refuse
  admission long before this. Live operating point is ~40 GiB; 4×192K + d3 + prefix 16 is admitted
  with room.
- Program assume ceiling: `range(%pool_arg, 16, 4194304)` → at the ceiling the arena would be
  64 GiB + 4 GiB sidecar. Host never passes that pool for this deck. The geometry gate's
  `refuse:OUT_OF_BOUNDS` on this pair is inherited (reference readers admit layer 0..47 → plane 94
  against 16 declared planes) and stays the registry expectation. Do not weaken it.

---

## 3) Change surface (kernel table, line ranges in `patched.loom` = `bad80905`)

### 3.1 New helper (function section)

- **`@g_kv_offset8s`** — insert immediately after `@g_kv_offset8` (ends L62; Q4_K comment at L63-64
  is the anchor). Verbatim clone of `@g_kv_offset8` (L37–62) with one change:
  `%position_bytes = index.constant 64 : offset`. Same 40-B row record, same map64 at slot 4, same
  16-position page walk, same `index.assume` bounds. Returns `(plane·pool + slot)·64` — offset
  *inside* the side arena.
- **`@g_kv_offset8` (L37–62) and `@g_kv_offset` (L10–35): byte-identical.** `@g_kv_offset` (2048
  B/pos f16) is used only by the drafter (`g_dsp_kv_store_paged` L58689, `g_dsp_attn_split_full`
  L59733) against the draft arena.
- Call-site census of `@g_kv_offset8` in `bad80905`: **1 def + 15 calls** — ts2 ×2 (L1946, L1970),
  dyn-store ×1 (L42330), prep_store ×1 (L44332), split ×1 (L44474), direct ×1 (L44770), span ×1
  (L44969), partial ×6 (L53120, L53143, L53167, L53913, L53936, L53960), listed ×1 (L55224),
  prep_store_lv ×1 (L107197). **far, q1, q2, q4 have zero calls — inline page arithmetic.**

### 3.2 Per-kernel hunk plan (13 defs; anchors brace-matched, counted, fail-closed)

Every patched kernel gets a prologue insert after its existing `%plane_stride` line:

```
%c16384o = index.constant 16384 : offset
%sc_base = index.scale %pool, %c16384o : index, offset -> offset
%c64o = index.constant 64 : offset
%sca_plane_stride = index.scale %pool, %c64o : index, offset -> offset
```

`%pos_bytes 1024`, `%page_bytes 16384`, all code offsets: **unchanged everywhere.**

| # | kernel | body lines | f8 sites | change |
|---|---|---|---|---|
| W1 | `g_ink_sconv1_dyn_kv_prep_store` (serving store, advance) | 42289–42475 | 8: K 42399–42401, V 42468–42470 | Replace each `fptrunc→f8` + `view<8x32x4xf8E4M3>` store with §2.2 quant of `%kout` / `%vout` (registers → dynfix shuffle-xor-4/2/1 amax pattern, `patch_dynstore.py:59–94` verbatim shape), code store `view<8x32x4xi8>` at pristine `%ko`/`%vo`; +`@g_kv_offset8s` call per plane (`%k_plane`, `%k_plane+1`), scale store `view<8x4xf16>[%kh, %lane/8]`. Conv state stores (`%knew`/`%vnew` f32) untouched. |
| W2 | `g_ink_kv_prep_store` (verify path — runs at d3) | 44294–44364 | 8: K 44344–44346, V 44356–44358 | Identical conversion on `%kout`/`%vout`. Keep the kf/rsqrt lines verbatim. |
| W3 | `g_ink_kv_prep_store_lv` | 107153–107228 | 8: K 107209–107211, V 107221–107223 | Identical (twin of W2). |
| R1 | `g_ink_attn_split` | 44365–44560 | 16: NEAR 44483–44489, FAR 44521–44527 | Per key: K/V loads `view<8x32x4xi8>` → `vector<4xi8>`, `sitofp→f32`, `mulf` splatted scale; scale = `view.load` f16 at `%sc_base + @g_kv_offset8s(…,lo_pos…) + j·64 + %kh·8 + (lane/8)·2` (hoist the per-page `sco_base` next to `%ko_base` L44474; V scale = K scale + `%sca_plane_stride`). `j_off` stays `j·1024`. |
| R2 | `g_ink_attn_split_span` | 44819–45272 | 16: 44981–44987, 45130–45136 | Same unit as R1; `ko_base` L44969. |
| R3 | `g_ink_attn_direct` | 44703–44818 | 8: 44771–44777 | Same unit, per-key `@g_kv_offset8s` next to L44770. |
| R4 | `g16_ink_attn_split_listed` | 55132–55271 | 8: 55225–55231 | Same unit, per-key next to L55224. |
| R5 | `g_ink_attention_flash2_ts2` | 1622–2445 | 16: p0 1948–1953, p1 1972–1977 | `view<8x128xi8>` at pristine `k_off_pX`/`v_off_pX`; load `vector<16xi8>` at `[%kv, %st_dim_pX]`; `sitofp→f32`, `mulf` scale, `fptrunc→f16`. One scale f16 per plane per tile: `sco_pX = %sc_base + @g_kv_offset8s(…,kp_pX…) + %kv·8 + (%st_dim_pX/32)·2` (+assume `range(0,3)`); V scale + `%sca_plane_stride`. |
| R6 | `g_ink_attention_flash2_partial` | 52802–55131 | 48: p0 53122–53127, p1 53145–53150, p2 53169–53174, p0_pt 53915–53920, p1_pt 53938–53943, p2_pt 53962–53967 | Six copies of the R5 unit (pt variants use own `kp_pX_pt` args). |
| R7 | `g_ink_attention_flash2_far` | 1031–1621 | 16: prologue 1301–1306, in-loop 1429–1434 | Inline scale addressing: `s_plane_off = k_plane·pool·64`; per-lane scale base `= s_plane_off + %kv·8 + k_in_pg·64 + (l_d4/4)·2` (K waves) / `+ v_kp0·64 + (v_ch0/4)·2` (V waves); page term `phys·1024` selected by existing `%ld_use_p1`. K second load scale delta = +4 B; V second key delta = +64 B. Loads `view<8xi8>`; dequant `sitofp→f32 · scale → fptrunc→f16` **before** existing LDS stores. `%c256_o=128`, `%c16_o=8`, `%c128_o=64` unchanged. MMA, softmax, epilogue, `%o0..%o7` yields untouched. |
| R8 | `g_ink_attn_split_span_q1` | 45273–45953 | 68 (incl. S52 comment L45332) | §4 — LDS re-derivation. FAR page views 45432–45433 → `…xi8`; staging 45441–45444 → i8 + scale staging; consumer 45451–45454 → LDS i8 + LDS scale dequant; NEAR views 45501–45502 + 32 loads 45504–45535 → direct i8 + per-position scale loads. |
| R9 | `g_ink_attn_split_span_q2` | 45954–47032 | 58: FAR views 46117–46118, consumer 46124–46127; NEAR 46203–46237 | No LDS. FAR consumer loads `vector<8xi8>` from `view<8x2x8x16x8xi8>`, dequant with scale at position `2·rb+hf`, block `c/4` (one scale load per plane per rb, shared by both fused tokens). NEAR: 32 loads → i8 + scale at position `crN+hf` (crN ∈ {0,2,…,14} are position offsets, not row-blocks). |
| R10 | `g_ink_attn_split_span_q4` | 47033–48982 | 58: FAR 47241–47251, NEAR 47387–47421 | Identical to R9 (4 fused tokens share the loads). |

### 3.3 Must stay byte-identical (assert by per-kernel HSACO sha vs base build)

SWA surface, drafter (`g_dsp_*`), combine, far_zero, copy_buf/slot, logits_export, all templates,
all non-KV defs (313 total defs; 13 change, 300 byte-identical). No program-level
`buffer.copy`/`buffer.fill` on `%arena`.

---

## 4) S52 / q1 interaction — LDS staging re-derived for int8 + scales

Keep the S52 shape (wave 0 fills, 3 subgroups read once; −3.65% measured, 16/16 sign), change payload:

1. **Kernel scope (after `%scale8`, L45331):** `%cLDS = index.constant 4352 : offset` (was 4096);
   one workgroup alloca; two views:
   - codes at offset 0: `view<2x8x2x16x8xi8>` (4096 B),
   - scales at offset 4096: `view<2x16x4xf16>` (256 B = 2 planes × 16 positions × 4 blocks,
     head `%kh` only).
2. **FAR staging (inside existing `scf.if %w0f`, after `%si` code loop):** 32 wave-0 lanes stage
   the 256 B of scales in one shot: lane `l` → plane `p = l/16`, position `u = l%16`; load
   `vector<4xf16>` (8 B) from
   `sc_base + (k_plane+p)·pool·64 + phys·1024 + u·64 + kh·8`, store to LDS `[p, u, 0]`.
   32×8 B = 256 B exactly. Existing barrier stays.
3. **FAR consumer (L45451–45454):** `%kq8 = vector.load %ldsv[%c0,%rb_i,%hf,%c,%c0] : …xi8`;
   scale `view.load %lds_s[0, 2·rb_i+hf, c/4]` → extf f32 → splat 8; `%kf_r = mulf(sitofp(%kq8), %ks8)`.
   V identical plane 1. Two `extf f8→f16` lines disappear; downstream f32 dot/xor-shuffle/tau logic
   byte-identical. Trailing barrier stays.
4. **NEAR loop (L45501–45535):** direct; loads become `vector<8xi8>`; per loaded position add one
   f16 scale load per plane at
   `sc_base + plane·pool·64 + phys·1024 + pos·64 + kh·8 + (c/4)·2`. FAR `rb` ↔ position `2·rb+hf`;
   NEAR position = `crN + hf`. Do not double the NEAR index.
5. **Occupancy arithmetic:** 4352 B/WG; wave-limited tier 16 waves/SIMD → ≤10 WGs of 3 waves per
   WGP → 10×4352 = 43,520 B ≤ 64 KiB LDS. Compile gate must show LDS 4352, VGPR ≤ 96 rounded
   (base 82/96), occupancy 100%, tier 16/16, spill 0, limiting max_waves. If VGPR crosses a tier
   or LDS forces occupancy < 100%, **stop and redesign** (fallback: stage codes only, load scales
   direct from global in the consumer; decide by compile table, not by guess).
6. q2/q4 never had staging; do not add it in this port.

---

## 5) Storage / ABI / control delta

**`storage.loom` fork (2 hunks, from `5133094f`):**
- S1: header comment documents side arena (`pool × 1024 B at byte pool × 16384; 16 planes × 64 B
  f16 per-32-block scales, K and V`).
- S2: after `%pool_bytes = scalar.muli %plane_bytes, %plane_count : i64` insert
  `%sca_pos_bytes = scalar.constant 1024 : i64`, `%sca_bytes = scalar.muli %pool, %sca_pos_bytes : i64`,
  `%pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes : i64`;
  change `%biased_pool = scalar.addi %pool_bytes, %alignment_bias` →
  `%biased_pool = scalar.addi %pool_plus_sca, %alignment_bias`.
- **Unchanged:** `%kv_position_bytes 1024`, `%plane_count 16`, geometry[10]/[11]/[12], allocation
  count 11, all ids, draft region (allocation 9, 2×pool×2048, `%draft_block_bytes 32768`),
  recurrent 174,227,456, logits region, private/origins/map arithmetic (all derive from
  `%biased_pool` — single-point property the old sidecar proved).
- **No new allocation id anywhere** (trap 52): side arena inside allocation 1; only new alloca in
  llm.loom is q1's workgroup LDS (resized 4096→4352). `allocation-abi-check.py` /
  `allocation-check.py --compare` must show 0 new private allocations, 0 renames.
- **Control/prepare/service programs: unchanged.** Deck: unchanged for arm B except `name` +
  `model.path`.
- **Compile matrix: gfx1151 only is the gate.** Roots: 13 converted + controls (`swa`, `swa_span`,
  `g_dsp_kv_store_paged`, `g_dsp_attn_split_full`, `far_zero`, `attn_combine`). Acceptance: 19/19
  rc 0, 0 spills on converted roots; protected roots' HSACO byte-identical to a base `bad80905`
  compile.

---

## 6) Verification ladder (gates in order; each fails closed before the next)

**G0 — pins.** `sha256sum` of `programs/patched.loom` == `bad80905…`, `programs/base.loom` ==
`c8ab834b…`, storage == `5133094f…`.

**G1 — patcher selftest.** `gen_kvint8_apu.py --selftest`: transform + negative controls
(corrupted anchor, re-apply refusal, wrong input sha, deliberately mixed-format output) all fail
closed exit 2. Output diff restricted to 13 bodies + helper insert; line-count delta asserted;
every `scf.yield` operand in far/q1/q2/q4 still defined.

**G2 — static pairing.** Port `kvint8-dynfix-20261201/check_pairing.py` to
`check_pairing_apu.py`: add shapes `8x2x8x16x8xi8`, `8xi8`, `8x128xi8`, scale `8x4xf16`, LDS
`2x8x2x16x8xi8` + `2x16x4xf16`; add inline-page provenance (far/q1/q2/q4 never call the
addresser). Rules: all paged-K one family, all paged-V one family, int8 ⇒ every K/V writer writes
scales and every reader reads them (per plane), ring/drafter f16 symmetric, unclassified
pool-shaped view = FAIL. Acceptance: PASS on int8 program; **FAIL on bad80905 with readers-only
patched** (mixed-format negative control); PASS on base bad80905 (all-e4m3 symmetric).

**G3 — geometry + ABI.** `arena-geometry-check.py` on int8 pair (rows 4, ctx 196608, memory
64gib): `stride_agreement` pass; verdict `refuse:OUT_OF_BOUNDS` with same inherited reach class;
code reach equals fp8 pair's 408,223,235,072 exactly; scale reach = code reach/16 + side base.
Register pair as `apu-kvint8-sidecar`, expect refuse:OUT_OF_BOUNDS; `allocation-abi-check.py
--selftest`; `allocation-check.py --compare` 0 findings. Offset-relation check modeled on
`apu-rebase-20261206/offset-half-check.py`; negative control = corrupted scale constant fails.

**G4 — compile.** §5 matrix on venus (`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
--target=amdgpu:gfx1151`, timeout 120 each). q1 compile table per §4.5. Record per-kernel
instruction counts, VGPR/SGPR/LDS/occupancy/tier/spill.

**G5 — L1 emulator, two harnesses (venus, rocjitsu gfx1151, timeout everything):**
- *Chain-gate* (`apu-l1-harness-20261206/work/chain3.py --mode program --kernel-map
  kernel-map.int8.json`, `chain-gate.py`) with int8 oracle (`oracle_int8.py`): writer codes exact
  vs numpy half-away, scales bit-exact `f16(amax/127)`, zero/underflow/tie blocks, V exact; readers
  vs f64 split-K recomputation from dequantized arena; existing `chain_metric.py` thresholds; sidecar
  boundary fixture (last plane, last slot, last block); `--controls` pass; zero-model must REFUSE.
- *Decode-family differential* (port `s52-restore/work/{run_l1.sh,check_l1.py}`, fix hardcoded path):
  12 shapes. For int8: (a) both arms rc 0, inputs byte-identical; (b) variant vs int8 f64 oracle
  within re-derived thresholds; (c) cross-arm fp8-vs-int8 difference finite and expected
  quantization size; (d) SWA shapes bitwise EXACT base-vs-variant. Regenerate fixtures per arm.
- Store↔reader composition: 17 store steps crossing a 16-position page boundary + reader at pos 16,
  both writers (dyn + verify) feeding same readers — the d3 pairing the old branch never graded.

**G6 — instruction-mix proof (closes docs/50 row 129).** Emulator instruction counts for
`flash2_far` at 8,192-token prefill (fixture: `tools/c2/flash2-pgring-20261213/run-8k-base/`) and
q1 at a decode shape, base vs int8. Acceptance: bit-splice signature (`v_bfe_u32` ≈
`v_cvt_f16_f32` paired, `v_bfi_b32`, decode `v_perm_b32`) gone from KV read path;
`v_cvt_f16_i16`/`v_cvt_f32_i32` present; total wave-instructions down; full before/after table.
Record as row 129's answer regardless of throughput verdict.

**G7 — card quality window (strix-play, ≤2 h, restore point first; trap 29).** Order: C0 probe
(17×23→391, hello; 1.5 s) with dmesg delta + serve-log fault scan (DATA_LOSS→reset is reboot-only:
stop, restore, report — never retry) → 12K cold smoke (reaches far >1056) → needle 127K both arms
(mt ≥ 512; mt-128 content-only is a known ceiling artifact) → prefix-fork correctness probe (two
rows sharing ≥8K prefix, graded continuation after fork; plus T=0 cached-repeat content-equality —
settles U2) → determinism guard (3 reps at 32K, cap 0, distinct(h)=1) → d3 spec gate (greedy
equivalence drafting-on vs off; acceptance >0 at depth) → KL/top-1 **if** logits route verifies
(U4); else state "KL not measured on APU; content-level gates only". Any failure → restore, no
throughput window.

**G8 — pre-registered throughput window.** Reuse `s52-window-20261212/` machinery (driver.py,
analyze.py prereg-v2, windowlib, warm-round fix, C0 top-level-probe fix). Arm A = live bad80905
package; arm B = int8 package (only `program/llm.loom` + `program/storage.loom` differ — amend
stage_armB's "every other file byte-identical" check to exactly these two files).
- S1 (decision): 4×192K decode, 256 gen, ≥16 adjacent pairs, warm+measure per arm, validity
  `cached ≥ 180000`, `ttft ≤ 600 s`, round timeout 300; statistic median(A−B)/median(A); PASS iff
  n≥16, gain ≥ bar (0.05 default, one-time arm-A MAD rule capped 0.10) and sign ≥13/16; NULL if
  |gain| < 2.5%. Band pre-registered by script deriving expected saving from G6's q1 instruction
  delta × q1 step share (S52 trace).
- S2: 127K single-row decode, ≥16 pairs (~12 min/pair) — depth regime the format is for.
- S3: 10K pairs (~4 min/pair) advisory regression guard; >2.5% regression reported.
- Charter rule: no window >2 h → chunk S1 into stages ≤3 pairs (~1.7 h), each ending in JSONL +
  restore point; G3 pool gate expects arm B committed ≈ arm A + arena/16 (pre-register ±5%
  tolerance around derived value). Every round reads back program+storage+deck shas. Restore +
  verify-live on every path; GATE.txt always written.

**G9 — publication.** Records committed before report; `gate/derive.py`, `--check`,
`bash gate/check.sh`; bind numbers or exempt with reasons; update `docs/50` row 129 with G6;
deployment only on controller decision → ledger row, staged package, restore discipline.

---

## 7) Lane sequence

| lane | content | where | est. | stop / acceptance |
|---|---|---|---|---|
| L0 | census + pins: sha256 read-backs, exact anchors for all 13 bodies, `records/census.json`; resolve U1 (pool value from serve log/registration record) | local | 1 h | G0 |
| L1 | `gen_kvint8_apu.py` (13 bodies + helper, counted anchors, brace-matched, sha-pinned, `--selftest`, negative controls) + `out/llm.int8.loom` | local | 6–8 h | G1 |
| L2 | storage fork + `check_pairing_apu.py` + offset-relation check + registry entry | local | 4 h | G2, G3 |
| L3 | compile matrix + q1 occupancy table + protected-ISA byte-identity | venus | 2 h | G4; falsifiers F1/F2 |
| L4 | `oracle_int8.py` + chain-gate int8 map + 12-shape differential port + store↔reader composition + sidecar-boundary fixtures | venus | 8–10 h | G5 |
| L5 | instruction-mix proof (far 8K + q1 decode), row-129 record | venus | 2 h | G6 |
| L6 | prereg arithmetic script + plan.json/PRECOMMIT for G8; stage arm B package on box (no service touched); rehearsal `--probe-only` + abort test with warm round | local + box staging | 3 h | precommit sha before graded request |
| L7 | card quality window (G7) | strix-play | ≤2 h card | all probes pass; else restore + stop |
| L8 | throughput window (G8), chunked ≤2 h stages | strix-play | S1 ~9 h + S2 ~3.5 h + S3 ~1 h card | GATE.txt; restore verified |
| L9 | report + gate binding + docs/50 + ledger proposal | local | 3 h | G9; gates green |

Card total ≈ 15.5–16 h + 2 h reserve — requires controller budget approval. Build lanes L1–L5
card-free. Every card stage: preflight + restore point, measurement, restore + verify; no stage
starts without predecessor restore record.

*What must be measured before any deployment:* G1–G6 green; G7 all green including prefix-fork and
d3 spec; G8 S1 PASS sign ≥13/16 and S3 no >2.5% regression; restore verified; records committed.

---

## 8) Risks / falsifiers

- **F1 — far VGPR/spill:** far at 238 VGPR / 37% occupancy; dequant chains may push past tier (256
  refused AMDGPU/052 precedent). G4 kills; mitigation = hoist scale loads into prefetch stage.
  K-only fallback for far only is NOT allowed (splits format — pairing fails closed); fallback is a
  redesign (stage dequantized f16 into existing LDS tiles).
- **F2 — q1 occupancy tier crossing:** LDS 4352 or VGPR >96 → G4 kills; fallback §4.5.
- **F3 — static gate regression:** stride_agreement fail, new OUT_OF_BOUNDS class beyond inherited
  plane-94 reach, new allocation id → G2/G3 kill.
- **F4 — store exactness fail on gfx1151 emulator** (rounding mode differs): G5 kills; oracle must
  use measured mode per target, never assumed.
- **F5 — decode sequence survives** (sitofp i8→f32 lowers to software, or f16 round-trip reintroduces
  perm/bfi): G6 kills.
- **F6 — host refuses sidecar storage at registration:** first C0 serve kills; static G3 precedes;
  dmesg delta scanned; never retry DATA_LOSS.
- **F7 — quality failure on card** (needle, determinism, d3 spec, prefix-fork): G7 stops before
  window; restore + report.
- **F8 — throughput NULL or <2.5% at 4×192K:** port closes with number (G6 still answers row 129);
  do not deploy, do not re-window without new design.
- Risk register: scale-load traffic +6.25% bytes; store kernel +10–20% (tiny: 76–84 ms of 31,840
  ms run); arm-A session drift (S52 saw +2.0 ms/tok half-over-half — paired design mandatory);
  unattributed 251 s concurrent-cache anomaly — never run two arms concurrently; polkit dialog on
  bare systemctl (trap 53) — use window driver's established path.

---

## 9) Unknowns

- **U1** exact pool host passes for live deck (read serve log/registration record; bound holds
  without it: delta ≤ committed/16 = 2.494 GiB).
- **U2** host page fork/eviction/copy mechanics for KV arena: no program-level arena copy exists;
  if host byte-copies pages at block_bytes granularity on fork it must copy 1024-B scale page.
  Settle by reading SDK host source and G7 prefix-fork probe.
- **U3** q2/q4/partial full-body anchors: patcher must brace-match/count every anchor.
- **U4** KL capture wiring on APU (`config @llm.logits` + `g_logits_export` exist; capture client
  unverified).
- **U5** `vector.sitofp` i8→f32/i8→f16 lowering on gfx1151: G4/G6 settle; assumes f32 sitofp +
  fptrunc where f16 needed.
- **U6** `vector.roundf` mode on gfx1151 emulator (half-away measured only gfx1201): G5 re-measures.
- **U7** hashes/line counts record-sourced; implementer re-hashes at G0.
- **U8** live deck copy: arm B deck cloned from **d3-rebased** deck, never repo d0 copy.

## Incidental findings (file as investigations)
1. Old int8 branch writers disagree on K softcap: `kvint8-sidecar-20261201/patch_sidecar.py:146`
   (clamp gone) vs `kvint8-dynfix-20261201/patch_dynstore.py:61,79` (post-clamp). Latent hazard if
   old branch revived. This port unifies on post-normalization quantization.
2. `s52-restore-20261212/work/check_l1.py:18` hardcodes worktree path; run_l1.sh fixture path
   gitignored — 12-shape L1 not re-runnable as committed without fixes.
3. Line-count convention drift: 110,244 vs 110,243 trailing newline for same sha.
4. `flash2_far`'s `%c256_o/%c16_o/%c128_o` carry values 128/8/64 (stale f16-era names).
5. `loom-optimized` has no findings surface of its own.
