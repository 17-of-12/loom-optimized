# Design note — scale-8 / scale-16 KV scale-granularity variants (card-free next step)

Campaign deep-q1-far-20261218, 2026-12-18. NOT started — design only. Status of every site below:
**inferred** from the deployed sources read this session (line numbers re-verified by grep on
`out/llm.int8so.loom` sha `7f5aefe6…` and `out/storage.int8.loom` sha `8d386b65…`), unless marked
**measured** (this lane's census).

## 0. What changes conceptually

Current contract (MASTER-PLAN §2.1–2.2, kvint8-apu-port-20261217): one f16 scale per
**32-dim block** per (plane, position, KV-head): scale page = 8 kh × 4 blocks × 2 B = **64 B/pos/plane**
(view `<16x8x4xf16>` per page; side arena `pool×1024` B/plane at `pool×16384`). Variants:

| variant | granule | blocks/pos/kh | scale B/pos/plane | scale page | side arena/plane | B/plane/pos (codes+scale) |
|---|---|---|---|---|---|---|
| today | 32 dims | 4 | 64 | 1,024 B | pool×1024 | 1,088 |
| **G16** | 16 dims | 8 | 128 | 2,048 B | pool×2048 | 1,152 |
| **G8**  | 8 dims  | 16 | 256 | 4,096 B | pool×4096 | 1,280 |

Motivation: finer quantization granularity lowers per-block amax → smaller codes error. Cost: scale
side-arena bytes ×2 / ×4 (capacity, §2.4 math below) and wider scale staging.

## 1. Writer sites (3 kernels, identical §2.2 contract) — deployed-file anchors

All in `out/llm.int8so.loom`:
- `g_ink_sconv1_dyn_kv_prep_store` @42404; K scale store @42547–42557, V @42658–42661
- `g_ink_kv_prep_store` @44485 (verify path, runs at d3); K @44568–44578, V @44622–44625
- `g_ink_kv_prep_store_lv` @108068; K @108167, V @108214
- helper `@g_kv_offset8s` @63 (`%position_bytes = 64` → becomes 128 (G16) / 256 (G8))

Per-writer edits (each of the 6 store sites):
1. amax reduction: today cross-lane xor 4/2/1 over the **8 lanes** of a 32-dim block (lane holds
   `vector<4xf32>`, store `view<8x32x4xi8>[%kh,%lane,0]` @42546). G16: amax over **4 lanes**
   (xor 2/1); G8: over **2 lanes** (xor 1). The shuffle-xor pattern is the only amax machinery
   (MASTER-PLAN §2.2; verbatim shape `patch_dynstore.py:59–94` in the old tree).
2. scale store index: `b = lane/8`, `view<8x4xf16>[%kh, %kv8_42]` (@42553–42557) →
   G16: `b = lane/4`, `view<8x8xf16>`, assume `range(0,7)`; G8: `b = lane/2`, `view<8x16xf16>`,
   assume `range(0,15)`. Code store, clamp (`-127` @42540), `fptosi`, zero-block select: unchanged.
3. `@g_kv_offset8s` constant 64 → 128/256 (one def, shared; its callers' arithmetic is all
   `pool`-scaled, so call sites need no edit).

## 2. Reader sites — q1/q2/q4 (this lane's census kernels) + family-A readers

q1 `g_ink_attn_split_span_q1` @45640 (q2 @46453, q4 @47663 — same shapes; apply_scaleout.py's
record `work/opt2/records/apply-scaleout.json` counts 90/108/144 edits per kernel for the
scale-out transform — the granule transform touches a strict subset):
- block index: `%kv8_12 = index.div %c, %kv8_10` (`%kv8_10 = 4`) @45733–45735, assume `range(0,3)`
  → G16: `/2`, assume `range(0,7)`; G8: `/1`, assume `range(0,15)`. (8-elem chunk c covers dims
  8c..8c+7; granule G ≥ 8 keeps one chunk inside one granule: b = 8c/G.)
- page views `view<16x8x4xf16>` @45814–45815 (FAR staging src), @45915–45916 (NEAR) →
  `<16x8x8xf16>` / `<16x8x16xf16>`.
- FAR scale staging: `vector.load %kv8_18[%vst_u0,%kh,%c0] -> vector<4xf16>` @45841/45848 →
  `vector<8xf16>` / `vector<16xf16>`; LDS scale view `%kv8_2` @45705 (`<2x16x4xf16>`, 256 B at
  offset 4096) → `<2x16x8xf16>` (512 B) / `<2x16x16xf16>` (1 KB); `%cLDS` @45701: 4352 → 4608 /
  5120; LDS scale consumers @45858/45863 (index shape unchanged).
- NEAR scalar scale loads `view.load %kv8_41[%pos,%kh,%kv8_12]` (16 sites/kernel, e.g. @45926) —
  index expression unchanged, view type changes.
- Dequant math **unchanged** (scale-out arm: `scalar.extf` @45860+ then post-dot `scalar.mulf`;
  one scale per 8-elem chunk is exactly the current shape).
- Family-A readers (R1–R7: split/span/direct/listed/ts2/partial/far, `b = l/8` 4-elem chunks):
  same two edits (index divisor, view type). Sites in MASTER-PLAN §3.2 table (line ranges are for
  `patched.loom` bad80905 — **re-anchor by grep on the deployed file before transforming**; the
  deployed file's line numbers differ).

## 3. f64 oracle + L1 gates

- `oracle_q1.py` (work/l1-reader) + this lane's `oracle_far.py`: `scale_off(pos,kh,blk) = pos*64 +
  kh*8 + blk*2` → G16: `pos*128 + kh*16 + blk*2`; G8: `pos*256 + kh*32 + blk*2`; blk range 4→8/16.
  Decode exactness assert (code×scale f16-exact) must be re-derived per variant (the [-2,2]×k/512
  design stays exact for any granule).
- Fixture generators `gen_fixture_q1.py` / `gen_fixture_far.py`: scale page fill (1024→2048/4096
  B), `ARENA_*_BYTES` formula, spec `arena_bytes`.
- Gates: compile-table gate (q1 occ 100%/tier 16/spill 0/rounded VGPR ≤ 96 — LDS 4352→4608/5120
  must not become the limiting resource; **measured** today: limiting = max_waves, LDS not
  limiting); compare_q1.py tolerances unchanged (output shapes invariant); q2/q4 gates now exist
  (`work/verify-scaleout/gen_q2q4_fixtures.py` + `compare_q2q4.py`, row-0 oracle via q1).
- **Negative control (required)**: a granule-32 arena fed to a granule-8 build must FAIL compare —
  a granule mismatch is the single most likely silent bug (stride reinterpretation, not a crash).
- Writer/reader pairing gate: run all 3 writers against all readers on one fixture set (the d3
  pairing lesson, MASTER-PLAN trap list).

## 4. Cross-artifact coupling (the real risk)

`out/storage.int8.loom` declares the side arena: allocation 1 size `pool×1024` + the second
cache-region tuple in the geometry record (header comment lines 3–14; "without that tuple the side
arena's pages are never demand-committed and the first store faults" — review B1). G16/G8 must
change, **in lockstep**: (a) storage.int8.loom allocation size + geometry tuple, (b) the host
geometry gate's expected sidecar size, (c) writer+readers. A partial rollout = fault or silent
wrong scales. Capacity (MASTER-PLAN §2.4 math, at pool 2,097,152): sidecar delta pool×1024 →
pool×2048 (G16) / pool×4096 (G8) = 4 GiB / 8 GiB instead of 2 GiB. Committed-pool medians on
record are regime-specific (27,081,981,952 B median in the window2/3 G3 records — 4×33K windows;
42,852,564,992 B in MASTER-PLAN §2.4 — the 4×196,608 deck); do **not** mix them. Re-run the APU
pool ceiling check (docs/APU-POOL-CEILING-REVISIT-20261206.md) against the target deck before any
G8 card window; G8 quadruples the side-arena term this campaign added to the pool budget.

## 5. Suggested order (all card-free)

1. Parameterize generator+oracle by granule (this lane's scripts are the template; add
   `--granule` with fail-closed geometry asserts).
2. Writer transform + selftest with negative controls (pattern-anchor like `apply_scaleout.py`,
   6 store sites + 1 helper, anchored on `view<8x4xf16>` stores).
3. Reader transforms q1→q2→q4 (subset sites; anchored on `%kv8_10 = index.constant 4` +
   `view<16x8x4xf16>`), compile-table gate per kernel.
4. L1: R8 + FAR-512 fixtures (this lane's) × {G16, G8} × {base, scaleout} arms; q2/q4 row-0.
5. Negative control (granule-mismatch arena must fail); then stop — capacity + pairing verdicts
   need the card window, which is out of scope here.

Estimated card-free effort: steps 1–4 are script-level; the only new hardware question is
occupancy under larger LDS staging, answered by the compile table in seconds.