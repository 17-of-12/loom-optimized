# SPEC-SIDECAR — int8 KV with a side arena (stride stays 1024)

Date: 2026-12-01. All work on copies; `evidence/` untouched.

## 1. Relationship to the 1088 variant (replace vs keep)

The 1088 variant (`kvint8-spec-20261129/patch_store.py`, `kvint8-read-20261130/patch_read.py`,
`kvint8-storage-20261201/patch_storage.py`) cannot load on the APU: a host commit-scheduling fault
isolated to the 1088 position stride (`docs/KVINT8-APU-AB.md`). This variant keeps the stride at
1024 and moves the per-32-element f16 block scales out of the code plane into a side arena.

The sidecar chain patches the **pristine** deployed program, not the 1088-patched one, so nothing
is textually replaced; the 1088 variant's site set is **superseded**:

| 1088-variant site | sidecar disposition |
|---|---|
| `storage.loom` `%kv_position_bytes = 1024 → 1088` | **kept at 1024** (the whole point) |
| `llm.loom` `%pos_bytes = 1088` in 2 store + 8 reader kernels | **kept at 1024** (pristine value) |
| `llm.loom` new `@g_kv_offset8i` (1088-stride offset fn) + 20 call-site rewrites `g_kv_offset8 → g_kv_offset8i` | **not done** — all 24 pristine `g_kv_offset8` call sites are untouched; a new `@g_kv_offset8s` (64-B side stride) is added instead |
| store: f16 scale written in-slot at `ko + 1024 + h*8 + b*2` (inside the 1088 position) | **replaced** — scale written to the side arena at `sc_base + g_kv_offset8s(...) + h*8 + b*2` |
| readers: K dequant `int8 load × in-slot f16 scale` from the 1088 position | **replaced** — K codes stay at the pristine 1024-stride offset; the f16 scale is read from the side arena |
| K code load `xf8E4M3 → xi8` + `sitofp × mulf` dequant unit | **kept** (same unit, new scale source) |
| V plane: e4m3, unchanged by any variant | **kept** |

Chain: pristine `llm.loom` (sha `113c95b7…`) → store stage (sha pin `427a9b7b…`) → read stage →
final llm (sha pin `37e60bdc…`); pristine `storage.loom` (sha `5133094f…`) → storage stage →
sidecar storage (sha pin `41b3c7b9…`). The patcher is fail-closed on every pin, site count, and
drift check.

## 2. Arena layout (byte map of the KV arena buffer)

Per plane, per position: **1024 B** of K/V codes (8 KV heads × head_dim 128, e4m3 V / int8 K),
unchanged. 16 planes (K and V per attention layer).

```
offset 0                          : code region, 16 planes × pool × 1024 B
offset pool × 16384               : side arena, pool × 1024 B  (NEW)
offset pool × 16384 + pool × 1024 : end of pool (before alignment bias)
```

- `16 × 1024 B = 16384 B` per position in the code region → code region = `pool × 16384` B; the
  side arena therefore starts at byte `pool × 16384`, right after the code region.
- Side arena per position: **16 planes × 64 B = 1024 B**, where one plane's 64 B =
  8 heads × 4 blocks of 32 elements × f16 (block scale `d = f16(amax/127)`, same as 1088).
  Only the 8 K planes are written; the 8 V-plane slots are reserved, unused (kept so the side
  arena mirrors the 16-plane code geometry and `g_kv_offset8s` is a verbatim clone of
  `g_kv_offset8` with `%position_bytes = 64`).
- Address of the scale of plane `pl`, position `p` (row/origins page map as usual), head `h`,
  block `b`: `pool × 16384 + (pl × pool + slot(p)) × 64 + h × 8 + b × 2`, `slot(p) = 16 × page_map[page(p)] + (p mod 16)`.
- At pool = 589,824 (4 × 147,456, `docs/KVINT8-APU-AB.md`): side arena = 589,824 × 1024 =
  603,979,776 B = 576.0 MiB, and the whole pool region (code + side) = pool × 17408 =
  10,267,656,192 B = 9.5625 GiB — **byte-identical to the 1088 variant's total pool**,
  because 16 × (1088 − 1024) B = 1024 B per position, exactly the side arena's per-position cost.
  (The bare-minimum layout of 128 B/position would be 75,497,472 B = 72.0 MiB; we pay 8× for
  the symmetric addressing, see §1/§4.)

`storage.loom` is the single place the size lives: `%sca_bytes = pool × 1024` is added into
`%biased_pool` before the slot arithmetic, so the arena allocation, slot count, and all downstream
origins grow consistently.

## 3. New helper: `@g_kv_offset8s` (llm.loom)

Inserted after the pristine `@g_kv_offset8` definition (pristine line 63; sidecar lines 64–96,
`func.def` at 70), anchored on the `Q4_K` comment line (fail-closed anchor check).

Verbatim clone of `@g_kv_offset8` — same row-record read (5 × i64, `map64` at record slot 4), same
16-position page map (`page = pos / 16`, `physical = map[page]`, `slot = 16 × physical + pos mod 16`),
same `index.assume` bounds — with one change: `%position_bytes = 64 : offset` instead of 1024.
Return: `(plane × pool + slot) × 64`, i.e. the offset *inside* the side arena. 22 call sites
(1 per store twin, 1 per split-family page base, per-key in listed/flash2 tiles — see §5).
**Scope note (added 2026-12-06):** these 22 are `@g_kv_offset8s` sites in the *sidecar variant*
program (verified: 22 `func.call @g_kv_offset8s(` in `work/llm-sc17.loom`). They are **not**
`@g_kv_offset8` sites in the deployed program — that addresser has 24 sites, **zero** of them in
`g_ink_attention_flash2_far`; see `tools/c2/apu-f16-arena-20261206/SPEC-CORRECTION.md` (the
f16-arena task misattributed this figure to `flash2_far`/`flash2_ts2`).

## 4. How each kernel obtains the side-arena base

Every patched kernel computes the arena-relative base once from the runtime `pool` argument:

```
%c16384o  = index.constant 16384 : offset
%sc_base  = index.scale %pool, %c16384o : index, offset -> offset      ; pool × 16384
```

- **Store kernels** (`g_ink_kv_prep_store`, `g_ink_kv_prep_store_lv`): the K block keeps the
  pristine normalization (`qk_thr / (rms + eps)`, min 1.0) and writes the K codes to the pristine
  offset (`g_kv_offset8`, 1024 stride) as `xi8`. After the code store it computes
  `%sco0 = g_kv_offset8s(origins, row, pos, blocks, k_plane, pool)` and
  `%sco = %sc_base + %sco0`, then `view.store %kd16, %ksv[%kh, %kblk]` into `view<8x4xf16>` at
  `%sco`. `%kblk = lane / 8` (32-element block per lane group) with the same
  `index.assume … [range(…, 0, 3)]` used everywhere else in this kernel. The scale `d = f16(amax/127)`
  is the per-32-block amax over the **unnormalized** input block (identical reduction to the 1088
  variant), so `q = round(k / d)` uses `d` before the kernel-scale `kf` is applied — the same
  order of operations as 1088.
- **Split-family readers** (`g_ink_attn_split`, `g_ink_attn_split_span`, `g_ink_attn_split_span_l1`):
  `%sc_base` in the prologue; per page, `%sco_base = g_kv_offset8s(…, lo_pos, …)` once, then
  inside the page's key loop `%sco0 = %sco_base + j × 64` and `%sco = %sc_base + %sco0`
  (the `+ %sc_base` is mandatory — see the “Incident” note in NOTES.md §What is verified). K codes still use the
  pristine `%ko = g_kv_offset8(…) + j × 1024`. Dequant unit: `xi8` load → `sitofp` → `mulf` with
  the `extf`'d f16 scale.
- **Listed reader** (`g16_ink_attn_split_listed`): per key `%sco0 = g_kv_offset8s(…, kp, …)`,
  `%sco = %sc_base + %sco0`; identical dequant unit.
- **Flash2 kernels** (`g_ink_attention_flash2_ts2{,_rdna4}`, `g_ink_attention_flash2_partial{,_rdna4}`):
  per tile `%sco = %sc_base + g_kv_offset8s(…, kp_tile, …)`; K codes keep the pristine
  `g_kv_offset8` offset; dequant is `xi8 → sitofp → mulf(scale) → fptrunc f16` (flash2 keeps f16
  K values for its downstream f16 dot, exactly where the 1088 variant also truncated). Block
  index `kbl = st_dim / 32` (the tile's 128-wide dim) with the standard 4-block assume.

No kernel, and no other buffer, learns the side arena's location: `pool × 16384` derives from the
`pool` argument every kernel already receives, and the page map comes from the same `origins`
buffer as the code planes, so eviction/swapping pages move code and scales together.

## 5. Full site list (file:line, before → after)

`before` = pristine file; `after` = sidecar copy. Llm file pairs:
before `evidence/programs/llm.v0.1.2-deployed.loom`, after `work/llm-sidecar.loom`.
Storage: before `kvint8-storage-20261201/storage.loom`, after `work/storage-sidecar.loom`.

Line numbers are 1-based; `A–B → C–D` = old lines A–B replaced by new lines C–D; `after A → C–D`
= new lines C–D inserted after old line A. The rows below are the verbatim `diff` hunk list for
each file pair (2 hunks in storage, 100 in llm), grouped per site.

### storage.loom (2 sites)

| site | before | after | what |
|------|--------|-------|------|
| S1 header | 1 → 1–4 | comment documents the side arena (`pool × 1024` B at byte `pool × 16384`) |
| S2 arena size | 55 → 58–66 | +`%sca_pos_bytes = 1024 : i64`; +`%sca_bytes = pool × %sca_pos_bytes`; +`%pool_plus_sca = %pool_bytes + %sca_bytes`; `%biased_pool = %pool_plus_sca + %alignment_bias` (was `%pool_bytes + %alignment_bias`) |

### llm.loom — function section (1 site)

| site | before | after | what |
|------|--------|-------|------|
| F1 | after 63 (end of `@g_kv_offset8`; `Q4_K` anchor comment at pristine 64 → sidecar 97) | 64–96 | new `@g_kv_offset8s` inline fn: comment 64–69, `func.def` 70, body 71–96 |

### llm.loom — store kernels (2 sites, 2 hunks)

| site | kernel | before | after | what |
|------|--------|--------|-------|------|
| K1 | `g_ink_kv_prep_store` | 23390–23400 → 23423–23449 | K block: +`%kblk = lane/8` (+assume), +32-wide block view +`amax` reduce, +`d = fptrunc(amax/127) → f16` (round-tripped to f32 `%kdf`), `q = fptosi(select(nz, round(k/d), 0))`, code store `view<8x32x4xf8E4M3> → view<8x32x4xi8>`, +`%sc_base = pool × 16384`, +`%sco0 = g_kv_offset8s(…)`, +`%sco = %sc_base + %sco0`, +`view.store %kd16, %ksv[%kh, %kblk]` into `view<8x4xf16>` |
| K2 | `g_ink_kv_prep_store_lv` | 83370–83380 → 83704–83730 | identical rewrite in the `_lv` twin |

(`%pos_bytes = index.constant 1024 : offset` in both store kernels is a pristine line, **kept**.)

### llm.loom — reader kernels (8 kernels, 97 hunks)

Preamble sites (each kernel gets exactly one): `%c16384o`, `%sc_base = index.scale %pool, %c16384o`,
`%c64o = 64 : offset` — inserted right after the kernel's pristine `%pos_bytes` line.
Unit sites (the dequant rewrite, identical shape everywhere): the pristine e4m3
`vector.extf` of the K cache becomes `vector.load … vector<…xi8>` + `buffer.view %arena[%sco] → view<8x4xf16>`
+ `view.load` f16 scale + `scalar.extf` + `vector.splat` + `vector.sitofp` + `vector.mulf` (flash2
adds a `vector.fptrunc → f16` since its K values stay f16). Flash2 tile units additionally carry
`%kbl = st_dim/32` (+assume) and the new `%sco0/%sco` pair after the pristine `%k_off`.

| kernel | hunks (before → after) |
|--------|------------------------|
| `g_ink_attn_split` | preamble after 23502 → 23552–23557; per-page `%sco_base` after 23528 → 23584; unit A (near): after 23535 → 23592, 23537–23539 → 23594–23603; unit B (far): after 23573 → 23638, 23575–23577 → 23640–23649 |
| `g_ink_attn_split_span` | preamble after 24037 → 24110–24115; `%sco_base` after 24137 → 24216; unit A: after 24147 → 24227, 24149–24151 → 24229–24238; unit B: after 24296 → 24384, 24298–24300 → 24386–24395 |
| `g_ink_attn_split_span_l1` | preamble after 24487 → 24583–24588; `%sco_base` ×2 after 24535 → 24637, after 24545 → 24648; unit A: 24547–24549 → 24650–24659; four-way unroll part 1: after 24596 → 24707, after 24597 → 24709, after 24598 → 24711, after 24599 → 24713, after 24600 → 24715–24716, after 24601 → 24718–24719, after 24602 → 24721–24722, 24604–24611 → 24724–24733 (4 × `js_off_i/sco0_i/sco_i/kc_i xi8/kq4_i`); part 2: 24624–24627 → 24746–24769 (4 × scale view+load+extf+splat+sitofp+mulf); unit B: after 24694 → 24837, 24696–24698 → 24839–24848 |
| `g16_ink_attn_split_listed` | preamble after 31654 → 31977–31981; per-key unit 31666–31668 → 31993–32002 |
| `g_ink_attention_flash2_ts2` (rdna3) | `%sc_base` after 25233 → 25384–25386; tile p0: after 25361 → 25515–25516, 25363 → 25518, 25365 → 25520, 25367 → 25522–25530; tile p1: after 25385 → 25549–25550, 25387 → 25552, 25389 → 25554, 25391 → 25556–25564 |
| `g_ink_attention_flash2_ts2_rdna4` | `%sc_base` after 26287 → 26461–26463; tile p0: after 26415 → 26592–26593, 26417 → 26595, 26419 → 26597, 26421 → 26599–26607; tile p1: after 26439 → 26626–26627, 26441 → 26629, 26443 → 26631, 26445 → 26633–26641 |
| `g_ink_attention_flash2_partial` (rdna3) | `%sc_base` after 27306 → 27503–27505; tile p0: after 27459 → 27659–27660, 27461 → 27662, 27463 → 27664, 27465 → 27666–27674; tile p1: after 27482 → 27692–27693, 27484 → 27695, 27486 → 27697, 27488 → 27699–27707; tile p2: after 27506 → 27726–27727, 27508 → 27729, 27510 → 27731, 27512 → 27733–27741; tile p0_pt: after 28219 → 28449–28450, 28221 → 28452, 28223 → 28454, 28225 → 28456–28464; tile p1_pt: after 28242 → 28482–28483, 28244 → 28485, 28246 → 28487, 28248 → 28489–28497; tile p2_pt: after 28266 → 28516–28517, 28268 → 28519, 28270 → 28521, 28272 → 28523–28531 |
| `g_ink_attention_flash2_partial_rdna4` | `%sc_base` after 29554 → 29814–29816; tile p0: after 29707 → 29970–29971, 29709 → 29973, 29711 → 29975, 29713 → 29977–29985; tile p1: after 29730 → 30003–30004, 29732 → 30006, 29734 → 30008, 29736 → 30010–30018; tile p2: after 29754 → 30037–30038, 29756 → 30040, 29758 → 30042, 29760 → 30044–30052; tile p0_pt: after 30427 → 30720–30721, 30429 → 30723, 30431 → 30725, 30433 → 30727–30735; tile p1_pt: after 30450 → 30753–30754, 30452 → 30756, 30454 → 30758, 30456 → 30760–30768; tile p2_pt: after 30474 → 30787–30788, 30476 → 30790, 30478 → 30792, 30480 → 30794–30802 |

Count cross-checks (computed from the sidecar file): `@g_kv_offset8s` = 1 def + 22 calls
(store 1, store_lv 1, split 1, span 1, span_l1 1, listed 1, ts2 2, ts2_rdna4 2, partial 6,
partial_rdna4 6); `%sc_base = index.scale %pool, %c16384o` = exactly 1 in each of the 10
patched kernels; pristine `g_kv_offset8(` line count unchanged at 25 (1 def + 24 calls,
including the store/reader K-code and V-plane sites); total 1 (function) + 2 (store kernels)
+ 97 (reader) = 100 hunks in llm, matching `diff`, plus 2 hunks in storage.

## 6. What is intentionally NOT changed

- `%kv_position_bytes` / `%plane_bytes` / any stride constant in `storage.loom` or llm kernels.
- All 24 `g_kv_offset8` call sites (K code, V code, and the store's own code offset).
- V-plane encoding (e4m3), V offsets (`+ %plane_stride`), rel-bias path, sinks, softmax, output
  writes, combine/merge kernels, SWA kernels, every non-KV kernel.
- The `index.assume` proofs: every assume in the patch is one the pristine kernel or the 1088
  variant already carries with identical bounds; `g_kv_offset8s` clones `g_kv_offset8`'s assumes.
  No proof was broken — the stop condition in the task brief never triggered.
