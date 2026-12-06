# FINDINGS — the f16-arena first-run fault: static arena-addressing triage

Date: 2026-12-06/07 (analysis) · Box: venus, CPU only · strix-play untouched (wedged; no ssh)
Subject: `tools/c2/apu-f16-arena-20261206/work/ours_f16.llm` sha256 `8b470204886afd5f8513fb21015372a161f8d88427897eb696bd5b2ea27fb39b`
Question: is the variant's arena addressing out of bounds against the arena the service actually provided?

## Verdict summary

1. **The task's premise is refuted against the served arena.** The failed candidate serves were *not*
   registered against the deployed 16,384 B/position storage. The window staged the candidate package
   with the **reference's f16 `storage.loom`** (`window.py:76-83` `REF_STORAGE_SHA = d1b75d64…`,
   `window.py:815-822` stage refuses any other sha), and Stage 0's live readback confirms the served
   geometry: `data-evidence/stage0.json` — `kv_position_bytes 2048`, `plane_count 16`,
   `bytes_per_position 32768`, `block_bytes_declared 32768`, `memory_bytes_status 68719476736`,
   `derived_pool 2097152`, `derived_pool × 32768 == memory_bytes` (`holds: true`). So the service
   billed **32,768 B/position**, exactly what the f16 program addresses. `refuted` (OOB-vs-served-arena
   hypothesis), scope: static files, pool = 2,097,152, valid page map.
2. **Against the served f16 arena the variant's max addressed byte is in bounds** — arithmetic below.
   `proved_symbolic`.
3. **New finding — the package is internally layout-split.** The variant converted only the readers
   (far, ts2-rdna3). All 22 remaining `@g_kv_offset8` sites — including every KV **writer**
   (`g_ink_kv_prep_store`, launched 8×, `ours_f16.llm:23348`, `layer ∈ [0,7]` → planes 0..15) — still
   write fp8 at 1,024 B/plane. Reader plane *p* = writer planes *2p ∪ 2p+1*; reader planes 8..15 read
   arena bytes no writer ever wrote. In bounds, numerically incoherent — the variant could not have
   produced correct output even without faulting. `proved_symbolic`. Not a fault mechanism (reads of
   unwritten in-arena bytes cannot fault); it invalidates any quality verdict for this variant.
4. The OOB fault mode the incident hypothesised **exists, but requires fp8 billing** (pool = 4,194,304):
   then plane stride = 8 GiB, planes ≥ 8 start at ≥ 64.0 GiB = arena end, plane 15 at 120 GiB.
   `proved_symbolic` as a counterfactual; `refuted` as the 2026-12-06 mechanism by item 1's receipts.
5. Undetermined from files: the runtime's page-allocator billing, the reference storage's non-KV
   geometry, and the wedge mechanism itself (dynamic).

## 1. Storage declarations (per region)

Copies used: `work/ref/storage.loom` — sha256 `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f`,
byte-identical to `tools/c2/kvint8v2-20261202/work/storage.loom`,
`tools/c2/apu-profile-20261202/pkg/storage.loom`, `tools/c2/kvint8-storage-20261201/storage.loom`
(all `5133094f…`; the `orderb` copy differs only in line offsets, same constants). **Note:** BUILD-REPORT.md:54
labels this file "the reference (F16) source pair" — the label is wrong; the file is the deployed fp8
storage (line 1: "fp8 E4M3"; `:51` `kv_position_bytes 1024`). The reference f16 storage (`d1b75d64…`)
has **no copy in either tree** — it lives only on strix-play (`$HOME/models/Inkling-2-Mini-Swift-loom/program/storage.loom`,
`window.py:76`), unreachable; its contents are known only through Stage 0's three parsed constants.

| region | ours-deployed `5133094f…` | reference f16 `d1b75d64…` (Stage-0 parse only) | what the variant program addresses |
|---|---|---|---|
| KV pool (arena prefix) | `:51` 1,024 B/pos × `:52` 16 planes = **16,384 B/pos**; at 64 GiB pool = 4,194,304 → 68,719,476,736 B | `:—` **2,048 B/pos** × 16 planes = **32,768 B/pos**; at 64 GiB pool = 2,097,152 → 68,719,476,736 B | far/ts2: 2,048/plane, planes 0..15; 22 fp8 sites: 1,024/plane, planes 0..15 |
| block_bytes (geometry[12]) | `:191` 16,384 | **32,768** (`stage0.json`) | far `%page_bytes 32768` (`:25324`) ✓ f16 |
| drafter cache (alloc 9) | `:114` `draft_pos_bytes 2048`, 2 planes, 0 B at `draft_depth 0` | unknown | drafter kernels only (`g_dsp_kv_store_paged:41474`, `g_dsp_attn_split_full:42313`, planes 0/1); dead at draft 0 |
| recurrent / private / table | `recurrent_bytes 174227456`, row_stride etc. | unknown (only 3 constants parsed) | unchanged kernels |

**Explicit answer to the task's question:** the *production* service (Inkling-attnv2-pool64 + `5133094f…`)
bills 16,384 B/position (pool 4,194,304 at 64 GiB — `apu-pool64-20261203/patch_pool_bound.py` docstring:
"pool (positions) × 16,384 B"). The *failed candidate* service billed 32,768 B/position (item 1 receipts).
The mismatch "service 16,384 vs program 32,768" never existed at serve time; it exists only against the
production package, which the variant never ran against.

## 2. Addressing followed through; max offset at production shape

Production shape: 4 rows × 196,608 = **786,432 positions** → 49,152 pages; max physical page 49,151;
max slot = 49,151×16 + 15 = **786,431**. Served pool = 2,097,152; f16 plane stride = 2,097,152 × 2,048
= 4,294,967,296 B (4 GiB); declared pool region = 16 × 4 GiB = **68,719,476,736 B** (= `memory_bytes`).

Addressers (`ours_f16.llm`): `@g_kv_offset` (f16, `:10-35`, `%position_bytes 2048` at `:14`) and
`@g_kv_offset8` (fp8, `:37-62`, `1024`) both compute `slot = physical×16 + position%16`,
`plane_slot = plane×pool + slot`, `bytes = plane_slot × position_bytes`. far hoists the same math
(`:25319-25331` plane strides; `:25462-25482` page-map read → `%po0_pro = physical × page_bytes`);
la1 = la0 + `ld_d1` (K +128, V +2,048), loads `view<8xf16>` (16 B). Launch planes: far/ts2 get
`%fslot_* = 0..7` (`:53265…`, 16 launches) → `k_plane = 2·layer`, v_plane = k_plane+1 → planes 0..15.

far/ts2 max byte (plane 15 = layer 7's V, last used page, both K and V paths tile a page exactly —
intra-page last byte = 32,767):

```
15 × 2,097,152 × 2048      = 64,424,509,440   (plane-15 start)
49,151 × 32,768            =  1,610,579,968   (page term)
intra-page last byte       =         32,767
max                        = 66,035,122,175   < 68,719,476,735 (arena last byte)  margin 2,684,354,560 B = 2.5 GiB
```

ts2 via the addresser gives the identical bound: `(15×2,097,152 + 786,431) × 2,048 + 2,047 = 66,035,122,175`.
**Verdict: in bounds** against the served f16 arena. Full-pool check: with slot → 2,097,151
(physical → 131,071) the max is `64,424,509,440 + 4,294,934,528 + 32,767 = 68,719,476,735` — the arena's
last byte **exactly**. The f16 geometry tiles the declared f16 arena with zero overshoot, at any depth.

fp8 writers/readers (1,024/plane): max `(15×2,097,152 + 786,431)×1,024 + 1,023 = 33,017,561,087` — in
bounds, but confined to the pool's first 30.75 GiB, i.e. the reader/writer layout split of verdict 3.
`g_ink_kv_prep_store_lv` (`:84122`, `layer ∈ [0,47]` → planes up to 95) would be OOB, but it has **zero
launch sites** in base and variant (defined once, never launched) — dead code, `not_attempted` at runtime.

## 3. The two independently-suspicious sites

- **far's five constants** (`:25323-25324` pos/page 1,024→2,048 / 16,384→32,768; `:25361-25363`
  c256_o/c16_o/c128_o 128→256 / 8→16 / 64→128): against the served f16 arena these are the donor's
  values and tile each 32,768-B page exactly (§2). Against a 16,384 B/pos arena they would be OOB
  (plane ≥ 8 past the end) — but that arena was not served (§1). The compiled far object is
  byte-identical to the reference's (`BUILD-REPORT.md` §4, sha `3256b161e9c8…63d8adf`), and the
  reference runs this geometry on this silicon.
- **ts2's retargeted read path** (`:26123`, `:26145` `@g_kv_offset8` → `@g_kv_offset`): with
  `pos_bytes` doubled and pool still the derived slot count, max `plane_slot` = 15×2,097,152 +
  786,431 = 32,243,711 < 16×pool = 33,554,432; max byte 66,035,122,175 (§2). **No kernel addresses
  beyond 16×pool×2,048 = 68,719,476,736 B = the declared arena.** The "2×pool×2048" framing in the
  task is not an arena boundary: 2×pool×2,048 = 8 GiB is one K/V plane pair; the arena is 16 planes,
  and kernels legitimately address planes 2..15 (layers 1..7). Note also AGENTS.md §4's "V half =
  slots [pool, 2×pool)" does not match the code: V is plane k_plane+1 at the *same* slot
  (`%vo = %ko + %plane_stride`, e.g. `:24654`); a slot ≥ pool crosses into the V plane, which is the
  collision mechanism that note describes. The unsuspended residual: the addresser's `%physical`
  assume cap is 134,217,727 > pool/16 = 131,072 with **no slot↔pool bound** (AGENTS.md §4) — a page
  map carrying physical ≥ 131,072 escapes the arena. Whether the runtime's page allocator can emit
  such ids under f16 billing is `undetermined` from files (the allocator is not in either tree).
- Not in the diff but noted: the ts2-**rdna4** twin (`:26910+`, calls `@g_kv_offset8` at `:27173/:27197`)
  was not converted. Dead on gfx1151 (@rdna3); it would run on gfx1201 — the variant is not portable
  to casper as-is.

## 4. The gate we skipped

The L1 that exists (`apu-l1-harness-20261206/REPORT2.md`: far_zero→far→ts2 chained, tokens=128,
context=1280, pool=1280, layer=0, identity page map — block i → physical page i, 80 blocks;
max_abs 1.8e-3) **could not have caught this class as built**, for two independent reasons:

1. `gen_inputs.py:44-50,476` sizes the arena from **the program's own constants**
   (`(layer·2+2)·pool·arena_plane_bytes`, plane = `%page_bytes/16`) — self-consistent with whatever
   geometry the program carries, so a program↔storage disagreement is invisible by construction.
2. At **layer=0** the plane term is 1–2 planes (≤ 2×1,280×2,048 ≈ 5.2 MB), below both candidate arena
   sizes (21 MB fp8 / 42 MB f16) — no mismatch fires even with a storage-sized arena.
3. The oracle scores **content**, not bounds.

**Emulator behaviour: it does not report the fault.** No bounds-check path is documented in the bridge
(exit codes 0–5 carry no memory-violation class, `loom-bridge/README.md:68-69`); trap 30 (AGENTS.md §5)
is the receipt — the emulator stayed clean while the card hung on a size disagreement; trap 34's card
GCVM fault was caught by a *static* preflight, not the emulator. Under rocjitsu an out-of-allocation
access most plausibly reads/writes adjacent host memory silently (`undetermined` for the exact
behaviour; untested). The detection mechanism that has worked in this tree is the spanfault idiom —
`inkling/tools/c2/results-spanfault-20261127/fixture_preflight.py:154-156`: *"max computed K/V offset
… >= arena … refuse"* — applied at fixture time.

**The required gate for any arena-layout change — "arena-geometry gate", two halves, both required:**

- **A (static, primary; the receipt-producing control).** At package-staging time, for every
  (program, storage.loom, deck) triple: parse the storage declaration (pos_bytes × planes →
  bytes_per_position; pool = memory_bytes ÷ bytes_per_position — the runtime's rule), compute for
  *every* kernel addressing %arena its max addressable byte from the kernel constants + launch assumes
  (plane term + page term + intra-page, with max physical = min(assume cap, pages−1)), and refuse if
  (i) any kernel's max ≥ declared pool region, or (ii) any writer's per-plane stride disagrees with
  the storage's `kv_position_bytes` (the layout-split check this incident missed — verdict 3).
- **B (dynamic L1, content).** REPORT2's chain re-run at **layer=7** (planes 14/15 — at any pool the
  f16 kernel's plane-15 term alone is 1.875× the fp8-declared arena, so both mismatch directions fire
  statically under A), arena allocated at the **storage-declared** size, pool launch argument = the
  derived value, identity page map plus a boundary map (physical = pool/16 − 1), and the chain
  **extended with `g_ink_kv_prep_store` as the arena producer** so the oracle models the storage
  layout: a writer/reader split then shows up as an arena-content mismatch the existing oracle scores.
  Shape: REPORT2's (tokens=128, context=1280, pool=1280) with layer 7; the OOB direction is caught by
  A's arithmetic, the split by B's content check — neither substitutes for the other.

## 5. Verdicts

| claim | verdict | scope / artifact |
|---|---|---|
| variant addressing OOB vs the arena the failed serves provided | **refuted** | static; `stage0.json` (served geom 2048/16, pool 2,097,152) + §2 arithmetic vs `ours_f16.llm` `8b470204…` |
| f16 max-offset arithmetic at 4×196,608 (66,035,122,175 < 68,719,476,735) | **proved_symbolic** | §2; program constants at cited lines |
| OOB mode under fp8 billing (planes ≥ 8 past a 64 GiB arena) | **proved_symbolic** (counterfactual) / **refuted** as the 2026-12-06 mechanism | §1 item 1 receipts; §3 |
| package layout-split: fp8 writers + f16 readers, in bounds, numerically incoherent | **proved_symbolic** | 22 `@g_kv_offset8` sites incl. `g_ink_kv_prep_store:23348`; §2 |
| runtime page allocator cannot emit physical ≥ 131,072 under f16 billing | **undetermined** | allocator not in either tree |
| reference storage non-KV geometry matches the program's assumptions | **undetermined** | no local copy of `d1b75d64…`; weak counter-evidence: candidate `memory.storage.committed_bytes` 151,445,504 (c261, `records.jsonl`) equals the reference package's own serve value (`apu-reference-diff-20261203/NOTES.md:60`) |
| the wedge mechanism (DATA_LOSS / ring timeout / MES teardown) | **undetermined** from files | dynamic; `apu-f16-arena-20261206/REPORT.md` timeline is the record |

## Friction

Unclear directions: the task's "state explicitly whether our service bills 16,384 B/position" carried a
premise the window's own Stage-0 evidence contradicts (the candidate shipped the reference f16 storage);
per AGENTS.md §8 I treated the refutation as the result rather than forcing the comparison basis.
Surprising defaults: `BUILD-REPORT.md:54` labels the deployed fp8 storage `work/ref/storage.loom` as
"the reference (F16) source pair" — a wrong label that inverts the whole comparison if trusted; the file
header (fp8 E4M3) and `:51` (1024) are the truth. Also: AGENTS.md §4's "V half = slots [pool, 2×pool)"
does not match any addresser in the program (V = next plane, same slot).
Missing tooling: no copy of the reference package's `storage.loom` (`d1b75d64…`) exists in either tree —
only three of its constants were ever parsed — so the non-KV geometry comparison is impossible offline;
a package-staging copy step (store the paired storage.loom beside the program, as `fixtures/` does for
the program) would close it. The L1 harness has no writer kernel in its chain and sizes the arena from
the program, so it cannot express an arena-geometry gate at all (see §4).