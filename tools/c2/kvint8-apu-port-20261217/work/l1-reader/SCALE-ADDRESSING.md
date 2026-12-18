# Static scale-addressing derivation — kvint8 L1 reader differential (gfx1151)

Date: 2026-12-17. Program under test: `out/llm.int8.loom` sha256
`0d5b2b20ab20bad0f54e117bca3ce5e820ba93e244d8ff74e7895a8433532436` (read back at lane start).
Base arm: `tools/c2/s52-restore-20261212/programs/patched.loom` sha256 `bad80905…`.
Storage fork contract (MASTER-PLAN §2.1): code region unchanged (plane·pool+slot)·1024;
scale side arena at `scb = pool·16384`, per-plane stride `pool·64`, per-position 64 B =
8 heads × 4 blocks × f16, element (h,b) at `+h·8 + b·2`.

Every line below was read out of the generated IR (line numbers in `out/llm.int8.loom`).

## 0. Addressers (`@g_kv_offset8` L37, `@g_kv_offset8s` L63)

Both: 40-B row record, `map64` at record slot 4 → map array of `blocks` i32;
`page = position/16`, `physical = map[page]`, `slot = physical·16 + position%16`,
`plane_slot = plane·pool + slot`, return `plane_slot · position_bytes`.
Only difference: `%position_bytes = 1024` (codes) vs `= 64` (scales). Otherwise
byte-identical walks — so a scale slot and a code slot for the same (plane, position)
are the *same page walk*, guaranteeing code/scale position agreement by construction
whenever both are called with the same (row, position, blocks, plane, pool).
✓ matches contract. (Note: `@g_kv_offset8s` is a verbatim clone with the one constant
changed, as §3.1 of the plan required.)

## R1 `g_ink_attn_split` (def L44612; int8 HSACO sha256 `292e617b…`, fp8 `01d92965…`)

Prologue inside `scf.if %sp_active` (L44725-44731 region):

| IR | value | role |
|---|---|---|
| `%pos_bytes = 1024` | unchanged | code stride |
| `%kv8_1 = 16384`, `%kv8_2 = pool·16384` | `scb` | side-arena base ✓ storage fork |
| `%kv8_3 = 64`, `%kv8_4 = pool·64` | scale plane stride | ✓ §2.1 |
| `%kv8_6 = lane/8`, assume range(0,3) | `b` | block of the lane's 4-elem chunk ✓ §2.1 (`b=l/8`) |
| `%ko_base = @g_kv_offset8(origins,row,lo_pos,blocks,k_plane,pool)` | code base of page containing `lo_pos` | |
| `%kv8_8 = @g_kv_offset8s(origins,row,lo_pos,blocks,k_plane,pool)` | scale base, same walk, 64-B units | |

Per page `%pg ∈ [pg0, pg1)`: `lo_pos = max(16·pg, st_pos)`, `hi_pos = min(16·pg+16, en_pos)`,
so `{lo_pos..hi_pos}` lies in ONE 16-position page; per key `j ∈ [0, n_in_pg)`,
`kp = lo_pos + j`, and `slot(kp) = slot(lo_pos) + j` (within-page linearity).

Per-key loads (NEAR branch L44742-44760; FAR branch identical shape, L44770+):

| load | offset | view / index | byte range within the 64-B scale slot / 1024-B code slot |
|---|---|---|---|
| K codes | `ko_base + j·1024` | `view<8x32x4xi8>[kh, lane, 0]` | `kh·128 + 4·lane … +4` (i8) |
| K scale | `scb + kv8_8 + j·64` | `view<8x4xf16>[kh, lane/8]` | `kh·8 + (lane/8)·2 … +2` (f16) |
| V codes | `ko + pool·1024` | same as K | same |
| V scale | `scb + kv8_8 + j·64 + pool·64` | same as K | same |

Contract checks:
- **plane**: K = `k_plane = 2·layer`; V = `+pool·1024` (codes) / `+pool·64` (scales) = plane `2·layer+1`. ✓
- **page phys**: addresser map walk; within-page linear `+j` valid by the single-page loop bound. ✓
- **position**: `slot(lo_pos)+j = slot(kp)` (shown above). ✓
- **head**: loads index `%kh` (0..7), the *KV* head; the 24 q-heads map `hd = kh·3 + wave`
  (GQA 3:1) but share KV head `kh`. ✓ (oracle must use the same mapping)
- **block**: lane `l` covers head-elements `4l..4l+3` → `b = l/8 = e/32`. ✓
- **dequant**: `sitofp(i8)→f32` × `splat(extf(f16→f32) scale)` in f32 — f32 consumer per §2.3 ✓
  (no f16 intermediate). ISA read-back: int8 HSACO has 4× `global_load_d16` (the four
  f16 scale loads: K/V × near/far loop copies) and 0 in the fp8 HSACO; fp8 HSACO instead
  carries the software-e4m3 signature (32× `v_bfi_b32`, 24× `v_perm_b32`, 0× `v_cvt_f32_i32`).
- Body diff fp8↔int8 (`/tmp/r1_*.txt`, 76 diff lines): only the K/V decode unit, the
  scale-offset arithmetic and the `%_kvint8_apu_port_20261217%` marker differ; q-scale
  constant `0.08838834764831843`, rel-bias, softmax, sinks, stores identical. ✓

No mismatch found.

## R8 `g_ink_attn_split_span_q1` (def L45620; int8 HSACO sha256 `17b5011f…`, LDS 4352)

Geometry (L45690-45726): `%hf = lane/16 ∈ {0,1}`, `%c = lane%16 ∈ 0..15`;
`k_plane = 2·layer`; code plane stride `pool·1024`; `scb = pool·16384` (`%kv8_4`);
scale plane stride `pool·64` (`%kv8_6`); scale-page stride `1024` (`%kv8_8`, = 16 pos × 64 B);
`%kv8_11 = c/4 ∈ 0..3` (block of the lane's 8-elem chunk `c`).

FAR page (L45786-45800): `phys` from the inline map walk (`%map[%pg]`, no addresser call —
`@g_kv_offset8s` call census for q1 = 0, as §3.1 requires):
- codes: `ko_far = k_plane·pool·1024 + phys·16384`, `view<8x2x8x16x8xi8>[si, hf, kh, c, 0]`
  → byte `si·2048 + hf·1024 + kh·128 + c·8 … +8`; position in page = `2·si + hf` ✓.
- K scales: `scb + k_plane·pool·64 + phys·1024`, `view<16x8x4xf16>[2·si+hf, kh, c/4]`
  → byte `pos·64 + kh·8 + (c/4)·2 … +2` ✓ contract.
- V scales: `+ pool·64` ✓.

LDS (L45681-45686): `%cLDS = 4352`; codes `view<2x8x2x16x8xi8>` at 0 (4096 B),
scales `view<2x16x4xf16>` at 4096 (256 B = 2 planes × 16 pos × 4 blocks, head `kh` only).

Staging (wave 0, L45805-45822, per `si ∈ [0,8)`): each of 32 lanes stages
`vector<8xi8>` code chunk → `ldsv[plane, si, hf, c, 0]` AND one f16 scale
`kv8_18/19[2·si+hf, kh, c/4]` → `kv8_2[plane, 2·si+hf, c/4]`.
Per si per plane: 32 lanes → 2 pos × 4 blocks = 8 distinct f16 addresses, each hit by
4 lanes (c ∈ 4b..4b+3): same-address f16 loads and identical-value LDS stores — the same
benign race pattern the writers use (§2.2). Totals: 8 si × 2 planes × (256 B codes + 16 B
scales) = 4096 B + 256 B ✓ exactly fills the LDS regions.
**Deviation from plan §4.2** (one-shot 32-lane `vector<4xf16>` staging): the generator
instead stages scales inside the existing per-code-load wave-0 loop. Same data, same LDS
layout, different instruction shape — recorded, not a correctness issue per se.

Consumer (L45825-45844): per `rb_i ∈ [0,8)`: LDS codes `ldsv[plane, rb_i, hf, c, 0]`,
LDS scale `kv8_2[plane, 2·rb_i+hf, c/4]`; dequant **in f16**:
`sitofp(i8)→f16` ⊗f16 `splat(scale)` → `extf →f32`. NOTE: this is a *coarser* rounding
than R1 (f16 intermediate, eps 2^-11 vs f32 2^-24) — the q1 oracle must model
`f32(f16(code·scale))`, not the R1 f32 product. Matches the task's "f16 consumers
dequant with vector.sitofp i8->f16 + f16 mulf" fact. ✓

NEAR (L45891-45920+): direct page views (`ko_nr/vo_nr`, same `phys·16384` page term),
per loaded position `crN ∈ {0..7}` row-blocks: codes `kpg_nr[crN, hf, kh, c, 0]`,
scales `kv8_41/42[2·crN+hf, kh, c/4]` — position = `2·row-block + hf`, block `c/4` ✓
(task fact: "pos=2*row-block+hf, block=c/4"). No double-indexing of NEAR found.

Score pipeline (span family): q viewed `view<[tokens]x24x16x8xf32>` (8-elem chunks),
`q8 = q·scale8`, `r1·log2e`, 8-elem `dotf` + `shuffle<xor 1>` pairwise reduce, tau
constant 8.0, pipeline/unroll pragmas — a different score structure from R1; the q1
oracle must reproduce it (see report for what was/wasn't attempted).

No mismatch found in the scale addressing of R8.

## Fixture geometry used for the differential (R1)

`pool=128, blocks=8, tokens=1, layer=0, sliding=0, row=0, pos=127` (info), identity page
map 0..7. `n_keys=128 → s_eff=16, chunk=8`; each split `sp∈[0,16)` covers keys `[8sp, 8sp+8)`
inside ONE page (chunk 8-aligned, page 16-aligned) → per split exactly one page-loop
iteration, 8 keys. Splits 16..63 inactive → pm/pl/po must stay sentinel `0x5a5a5a5a`.
Code offsets: `(plane·128 + pos)·1024`. Scale offsets: `2097152 + (plane·128 + pos)·64`.
Arena buffer size 2,113,536 B (max touched byte: V plane 1, pos 127, last scale element).
## R8 `g_ink_attn_split_span_q1` — differential addendum (same date, second pass)

Kernel export confirmed in both programs: `g_ink_attn_split_span_q1` (int8 HSACO sha256
`17b5011f7423c95ae5e17d6fc16081418e2b030bf495eb6dfb9b7ada760da63a`, fp8 control
`1b706b6de07fa0bc3566cc14b31ca136fafced77c91c1fa6ce671166c65cbbe1`). Score pipeline
identical between arms (disassembly diff: only the decode section differs); f16 scale
loads present in int8 arm, absent in fp8 arm ✓. **No LDS ops in either compiled arm** —
the backend lowered the staged LDS path to direct global loads (recorded; same data,
different instruction shape as the static section already noted for the consumer side).

### NEAR slot→position mapping (the one real finding of this pass)

The NEAR consumer's mask/bias offsets are `ko_idx = cr_2j + hf` (L46115+: `cr0, cr2,
cr4, …, cr14`), i.e. slot `j`, lane-half `hf` ↔ page position **2j+hf** — consistent
with the K/V page view `[si, hf, kh, c, e]` and the FAR staging scale index
`kv8_21 = si·2 + hf`. An oracle that pairs K/V slot (j,h) with mask position `j+h`
scores positions {0..8} with duplicates and misses 9..15: it was wrong, and the kernel
is right. Found via a probe ladder, not by reading:

- single-key probe (START=0, one valid position): pm/pl/po matched to 4.3e-9/0/0 →
  decode, dot, hd mapping, store layout, inactive sentinels all correct;
- 16-position zero-bias probe (START=15): po delta 0.886 → mapping-level divergence;
- sensK/sensV probes: kernel split→position response exactly as the 2j+h mapping
  predicts (e.g. sensK at page 30 pos 5 → splits covering it, sp 15 only).

### Differential results (gfx1151 emulator, bridge rc=0 all arms)

Fixture: pool=1056, start=1040, 2 pages active per split, splits 0..32 active, 33..63
inactive (sentinel `0x5a5a5a5a` checked). Oracle = independent f64 reimplementation of
the span geometry incl. FAR hysteresis (tau=8.0, exp2 domain, first-trigger rule);
int8 arm dequantizes as `f32(f16(code·scale))` (kernel's f16 intermediate).

| arm | verdict | pm max Δ | pl max Δ | po max Δ | over-tol cells |
|---|---|---|---|---|---|
| int8 | PASS | 1.8e-08 | 4.5e-06 | 1.9e-07 | 0/0/0 (tol 1e-3/2.5e-2/1e-2) |
| fp8 (control) | PASS | 4.7e-08 | 4.1e-06 | 5.6e-07 | 0/0/0 |

Sensitivity controls (one scale block perturbed; expected cells from geometry):
- sensK (page 30, pos 5, kh 2, blk 1): pl/po changed exactly at {(6,15),(7,15),(8,15)},
  pm moved at {(7,15)} — the optional argmax flip the design allows ✓;
- sensV (page 10, pos 3, kh 5, blk 3): po changed exactly at {(15,5),(16,5),(17,5)},
  pm/pl bit-identical ✓ (V enters only the weighted sum);
- sensF (FAR page 0, pos 3, kh 1, blk 2): pl/po changed exactly at {(3,0),(4,0),(5,0)},
  pm unchanged ✓ (FAR page 0 is only in sp0's page range).

Negative controls (corrupted oracle scale addressing vs the clean int8 outputs; all
must FAIL, all did): scb dropped → 792 pm over (NaN scale); block0 → 760/747/55071
over; vplane → po-only 95802 over (discriminates the V scale path); head → 581/579/
70005 over; page0 → 716/743/22273 over.

Comparator bugs found and fixed en route (recorded because they briefly masked the
real signal): 2-D mask `.any()` flagging whole heads; numpy-2.x `array_equal(col,
scalar)` shape-mismatch returning False for every inactive split.
