# W6-C (halogen) — Port A L1.2: the decode/split arm, a non-zero `kv_origin`, and multi-tile grids in the emulator

**Date** 2026-12-15 · **Lane** W6-C (halogen) · **Subject** Port A `inkling_attn_tile`, L1 level
**Parents** W2-D `tmp_ref` (patched fp8 reader) + `tmp_ref_ref` (pristine f16 reader) · W4-C (e4m3
oracle) · W5-C (reader L1b — the prefill arm that this lane continues)
**Scope** emulator only. No card, no service, no casper writes. Nothing outside
`tools/c2/refbase-20261215/w6c-porta-l12/` was created or modified (no git commit, as instructed).

---

## 1. Verdict

5 fixtures, **14 bridge runs, every one `rc=0`**. In every fixture the patched fp8 reader and the
pristine f16 reader produced **byte-identical** output buffers, the write maps agree slot for slot,
and every mutation control moved exactly the slots it should and no others.

| fixture | arms | what it drives | rc (all arms) | fp8 vs f16 | structural check | mutation control |
|---|---|---|---|---|---|---|
| `d1` | fp8, f16, fp8-mut | **mode 1 (decode/split)**, 1 span, 1 block, `kv_origin` 0, grid `[1,8,1]` | 0,0,0 | `partial.raw` **bit-identical** (`d724b1a6…`) | 24/24 head slots written in both arms; `out.raw` untouched in both | 3 slots changed = exactly `span0/head{0,1,2}/split0` ✅ |
| `d2` | fp8, f16, fp8-mut | **mode 1 + 2 KV pages → 2 splits + non-zero `kv_origin`** (131072 fp8 / 262144 f16), grid `[1,8,2]` | 0,0,0 | `partial.raw` **bit-identical** (`71dc3ab7…`) | 48/48 slots written; both splits finite and *different* (see §6.2); `out.raw` untouched | 3 slots changed = exactly `span0/head{0,1,2}/split0` — the byte lives in page 0, which only split 0 reads ✅ |
| `d2b` | fp8, f16 | same fixture, launched with the **exact `@inkling_hook_attn` recipe** for a global layer with context 128 (`max_splits` = min((2+1)/1, 64) = 3), grid `[1,8,3]` → the 3rd split has `has_work == false` | 0,0 | `partial.raw` **bit-identical** (`21a1a106…`) | 48 slots written + the 24 slots of split 2 left at the `0xAA` init in **both** arms ✅ | — (shares `d2`'s control) |
| `d3` | fp8, f16, fp8-mut | **mode 1, 2 spans** → the multi-`x` decode grid `[2,8,1]`; 2 row records + 2 page maps in `rows.raw` | 0,0,0 | `partial.raw` **bit-identical** (`909f745c…`) | 48/48 slots written (2 spans × 24 heads) | 6 slots changed = `span{0,1}/head{0,1,2}/split0` — key 0 is in both spans' contexts ✅ |
| `p2` | fp8, f16, fp8-mut | **mode 0 (prefill) with 24 tokens → 2 tiles** (tile 1 = 8 valid + 8 masked rows) **+ non-zero `kv_origin`** | 0,0,0 | `out.raw` **bit-identical** (`3803431d…`) | `partial.raw` untouched in both; **rows 0..7 byte-reproduce W5-C's `r-fp8-global/out.raw`** (§6.3) | changed rows 0..23 × heads `[0,1,2]` = exactly what `attn_tile.loom` says that byte reaches ✅ |

The four mode-1 fixtures close the arm W5-C could not run, and the pair (`d2`, `p2`) closes the
`kv_origin` item in both modes. "Multi-tile" is covered on all three grid axes: `grid_x` (`d3`,
`p2`), `grid_y` (8 KV heads in mode 1 / 24 query heads in mode 0) and `grid_z` (`d2`, `d2b`).

---

## 2. What W5-C §6 left open, and where each item now stands

| open item in `w5c-porta-l1b/READER-L1.md` §6 | driven here by | status |
|---|---|---|
| the decode/split arm (mode 1) | `d1` (minimal), `d2` (2 splits), `d2b` (hook recipe with an empty split), `d3` (2 spans) | **closed** for the reader; the *consumer* of `partial.raw` (`attn_merge` / `attn_post`) is still untested — see §7 |
| non-zero `kv_origin` (page offset) | `d2`/`d2b` in mode 1, `p2` in mode 0 (both with the region before the origin filled with a distinct value so a dropped addition is visible) | **closed** for `global = 1`; the ring (`global = 0`) arm with a non-zero origin in mode 1 was not driven (W5-C covered ring in mode 0) |
| multi-tile grids | `p2` (2 prefill tiles), `d3` (2 spans), `d2`/`d2b` (2 and 3 splits) | **closed** for grids up to 48 workgroups |
| the L1.2 tile-math oracle | not built (see §7) | still open |

---

## 3. Provenance

```
hsaco (patched, fp8 reader)  sha256 2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14
  ← w2d-porta-impl/build/tmp_ref/inkling_attn_tile.hsaco  (build record: build/tmp_ref/build.json)
hsaco (pristine, f16 reader) sha256 c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741
  ← w2d-porta-impl/build/tmp_ref_ref/inkling_attn_tile.hsaco  (build record: build/tmp_ref_ref/build.json)
bridge   /home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh  (QUAL=/home/austinsr/rocjitsu-venus)
device   DEVICE name=AMD Radeon AI PRO R9700 arch=gfx1201 cus=32 wave=32 lds_kb=64 global_mem_gi=29.9 uuid=36393934626638323538363632633030
kernel   inkling_attn_tile          block [128,1,1] in every spec
```
Both hsacos are recorded per run in `records/bridge-runs.json` together with the full spec and its
sha256, so each output byte is bound to the exact launch that produced it.

**Tooling reproducibility check.** Before trusting my own specs I re-ran W5-C's *own* work dir from
a scratch copy (their tree was read-only for this lane):

```
$ cp -r w5c-porta-l1b/bridge/r-fp8-global /tmp/x1 && rm -f /tmp/x1/out.raw && <run_bridge on /tmp/x1>
harness: ok kernel=inkling_attn_tile grid=[1,24,1] block=[128,1,1] args=20
$ sha256sum /tmp/x1/out.raw
00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777  /tmp/x1/out.raw
$ sha256sum w5c-porta-l1b/bridge/r-fp8-global/out.raw
00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777  .../w5c-porta-l1b/bridge/r-fp8-global/out.raw
```
(the first line above is what the current harness prints; the sha match is the point — the emulator
plus W2-D's hsaco reproduce W5-C's archived fp8 output exactly, so nothing about this lane's
results depends on a tool change since W5-C ran).

**Repo gate re-check** (read-only, nothing rewritten by it):

```
$ python3 gate/derive.py --check      →  derive: registries and rendering match the records
$ bash gate/check.sh                  →  …  no blocking defect   (rc 0)
```

---

## 4. How the fixtures were built, and the layout facts they lean on

All work dirs come from one generator, `bridge/gen_l12_fixtures.py`, which derives every byte from
the two kernel sources rather than from a hand-written blob, and records `spans`/`rows`/input
sha256 per config and per arm in `bridge/fixtures.json`. The header of that file carries the
layout citations; the load-bearing ones:

| fact | source (patched `tmp_ref/program/kernel/attn/attn_tile.loom` unless stated) |
|---|---|
| launch signature = 7 × `index` + 1 × `offset` (`kv_origin`) + 12 × `buffer` (10 in, 2 out) | `:215` (`kernel.def @inkling_attn_tile` at `:209`) |
| page = 131072 B (patched) / 262144 B (pristine); KV-head stride 16384 / 32768; K sub-block at +0, V at +8192 / +16384 | `:233-236` (`%c32768 = 16384`, `%c16384 = 8192`, `%c262144 = 131072`), `:433-435`; the same lines in `tmp_ref_ref` hold 32768/16384/262144 |
| `global = 1` addressing `addr = kv_origin + page*131072 + kvh*16384 + kind*8192 + …` | `:423-428` (global branch: `%page_bytes = scale page, %c262144`, `%at = add %kv_origin, %page_bytes`), `:429-431` (ring branch: `%ring = rem(bb, 16)`), `:433-435` (`%k_off`, `%v_off`) |
| the fp8 read itself: `view<8192xf8E4M3>` + `vector.load → vector<8xf8E4M3>` + `vector.extf → vector<8xf16>` | `:43`, `:72-73`, `:90-91` (staging helper `@inkling_attn_stage_block`, called from `:437`) |
| `rows` table = 5 × i64 per row record, field[4] = byte offset of that row's page map, map = `max_blocks` × i32 page indices | `:410-416` (`view<5xi64>` at `row*40`, `view.load %row_record[4]`, `view<[%max_blocks]xi32>`); same format in `program/storage.loom:85-104` |
| grid recipe: mode 0 → `[ceil(cap/16), 24, max_splits]`; mode 1 → `[span_cap, 8, max_splits]`, with the 3 query heads of the KV head produced inside one workgroup | `program/dispatch/hooks_attn.loom @inkling_hook_attn`; `:270` (`%head_div = %wg_y / 3`), `:271-275` (`%kvh = min(kvh0, 7)`, `%head = min(wg_y, 23)`), `@inkling_attn_row` (`%decode_head0 = kvh*3 + r`) |
| mode 1 requires `len == 1` in the span record, reads keys `< pos0` from the cache and keys `>= pos0` from `k_act`/`v_act`, and writes `partial` and never `out` | `:260` (`%dc_single = eq %dc_len, 1`), `:261-262`, `:437` (staging merges cache + `k_act`), `:516-520` (`%base = span_split * 136`, `%partial_elements = total_splits * 136`) |
| `partial` record per (query head, split) = `[max, sum-of-exp, 128 dims, 6 pad]` = 136 floats | `:228` (`%c136 = index.constant 136`), used at `:516-520` |
| for a **global** layer the key range starts at key 0, so every tile reads the whole prefix | `:296-306`, in particular `:300` (`%kmin = scf.select %is_global, %c0, %lo_shift`) and `:303-306` (`%b_lo = kmin/64`, `%b_hi = p_hi/64`, `%nblocks`) |
| the f16 arm's cache for the same logical KV is exactly `f16[i] == fp8_e4m3_decode(fp8[i])`, so its `kv_origin` must be 2× the fp8 arm's | the whole `tmp_ref_ref` diff (`view<8192xf16>` + `vector.load → vector<8xf16>` vs `f8E4M3` + `vector.extf`, and 32768/16384/262144 vs 16384/8192/131072 = exactly 2× per element); W5-C applied the same rule |

Two extra consistency checks fall out of building the fixtures that way, and both are recorded:

* `bridge/d1-fp8-mut/state.raw` sha `1bf5c0e6338ce429680de8c89806d69d86c55f3a93cf70585bc9bfd92396e4ea`
  **equals** `w5c-porta-l1b/bridge/r-fp8-mutate/state.raw` — the generator reproduces W5-C's
  mutated cache byte-for-byte from their page, so `d1`'s control is W5-C's control, not a new one.
* `configs.p2.w5c_cache_row_bytes_match = true`: the K and V bytes of cache rows 0..7 in `p2`'s
  page are byte-identical to W5-C's `r-fp8-global/state.raw` (checked for all 8 heads × 2 kinds ×
  8 rows), which is what makes the §6.3 tie possible.

Fixture matrix (full detail incl. per-arm sizes in `bridge/fixtures.json`):

| fixture | mode | grid | cap | span_cap | split_blocks | max_splits | max_blocks | `kv_origin` fp8 / f16 | state derivation |
|---|---|---|---|---|---|---|---|---|---|
| `d1` | 1 | `[1,8,1]` | 8 | 1 | 1 | 1 | 1 | 0 / 0 | W5-C's pages copied (fp8 `3b418cce…`, f16 `615f5610…`); only `spans.raw` differs (len 8 → 1) |
| `d2` | 1 | `[1,8,2]` | 64 | 1 | 1 | 2 | 2 | 131072 / 262144 | fresh 64-token context (seed 20261216): fp8 pages = `encode(k_act,v_act)`, f16 = `decode(fp8)`; page map {0,1}; 131072 B before the origin filled with e4m3 `0x38` (+1.0) |
| `d2b` | 1 | `[1,8,3]` | 64 | 1 | 1 | 3 | 2 | 131072 / 262144 | identical inputs to `d2`, `max_splits`/`grid_z` set to the hook's value |
| `d3` | 1 | `[2,8,1]` | 8 | 2 | 1 | 1 | 1 | 0 / 0 | W5-C's pages; `rows.raw` = 2 records, both mapping page 0 |
| `p2` | 0 | `[2,24,1]` | 24 | 1 | 1 | 1 | 1 | 131072 / 262144 | W5-C's rows 0..7 (q/r/sink/gate + cache K/V) + 16 new rows (seed 20261218/20261219) |

---

## 5. The 14 runs

`records/bridge-runs.json` holds one entry per run (workdir, kernel, hsaco sha, full spec + spec
sha, cmd, rc, `.run-stdout`, `.run-stderr`, output shas + sizes, plugin log list, UTC timestamp).
Compressed view:

| workdir | cfg | arm | rc | harness line | `out.raw` (bytes) | `partial.raw` (bytes) |
|---|---|---|---|---|---|---|
| `bridge/d1-fp8` | d1 | fp8 | 0 | `harness: ok kernel=inkling_attn_tile grid=[1,8,1] block=[128,1,1] args=20` | `20058e6e…` (98304) | `d724b1a6…` (13056) |
| `bridge/d1-f16` | d1 | f16 | 0 | same grid | `20058e6e…` (98304) | `d724b1a6…` (13056) |
| `bridge/d1-fp8-mut` | d1 | fp8-mut | 0 | same grid | `20058e6e…` (98304) | `2088414f…` (13056) |
| `bridge/d2-fp8` | d2 | fp8 | 0 | `… grid=[1,8,2] block=[128,1,1] args=20` | `0a8dbaa9…` (786432) | `71dc3ab7…` (26112) |
| `bridge/d2-f16` | d2 | f16 | 0 | same grid | `0a8dbaa9…` (786432) | `71dc3ab7…` (26112) |
| `bridge/d2-fp8-mut` | d2 | fp8-mut | 0 | same grid | `0a8dbaa9…` (786432) | `48c25e16…` (26112) |
| `bridge/d2b-fp8` | d2b | fp8 | 0 | `… grid=[1,8,3] block=[128,1,1] args=20` | `0a8dbaa9…` (786432) | `21a1a106…` (39168) |
| `bridge/d2b-f16` | d2b | f16 | 0 | same grid | `0a8dbaa9…` (786432) | `21a1a106…` (39168) |
| `bridge/d3-fp8` | d3 | fp8 | 0 | `… grid=[2,8,1] block=[128,1,1] args=20` | `20058e6e…` (98304) | `909f745c…` (26112) |
| `bridge/d3-f16` | d3 | f16 | 0 | same grid | `20058e6e…` (98304) | `909f745c…` (26112) |
| `bridge/d3-fp8-mut` | d3 | fp8-mut | 0 | same grid | `20058e6e…` (98304) | `50580ea9…` (26112) |
| `bridge/p2-fp8` | p2 | fp8 | 0 | `… grid=[2,24,1] block=[128,1,1] args=20` | `3803431d…` (294912) | `528444e1…` (13056) |
| `bridge/p2-f16` | p2 | f16 | 0 | same grid | `3803431d…` (294912) | `528444e1…` (13056) |
| `bridge/p2-fp8-mut` | p2 | fp8-mut | 0 | same grid | `1e500485…` (294912) | `528444e1…` (13056) |

All 14 ran in 3.5 s wall for the whole set (`bridge/run_all.py`), serialised on the bridge's own
`$GUEST/.run_bridge.lock`. `out.raw` being identical between a mode-1 fixture and its mutated twin
is expected and checked: mode 1 never writes `out` (see the `out_is_init` column in
`records/compare.json`, `true` for every mode-1 arm).

---

## 6. Evidence detail behind the verdict

### 6.1 The decode arm is not vacuous — the write map matches slot for slot
For every mode-1 fixture `records/compare.json` lists all `span_cap × 24 × max_splits` slots of
`partial.raw` with `state ∈ {written, init}`, and for written slots the `m`, `l_sum` recorded in
the record plus an all-finite flag:

| fixture | slots | written | left at 0xAA | non-finite written slots |
|---|---|---|---|---|
| `d1` | 24 | 24 | 0 | 0 |
| `d2` | 48 | 48 | 0 | 0 |
| `d2b` | 72 | 48 | **24 — exactly the 24 heads of split 2** | 0 |
| `d3` | 48 | 48 | 0 | 0 |

`d2b` is the interesting one: the kernel's `has_work` test (`sb0 < sb1`) suppresses the write for
the empty third split, and both arms leave exactly those 24 slots at the spec init — the empty
split path is exercised without writing garbage.

### 6.2 The two splits of `d2` computed different, consistent halves
```
d2-fp8 span0/head0/split0  m = 2.9645400047302246   l_sum = 6.301321029663086   finite ✓
d2-fp8 span0/head0/split1  m = -1.032676339149475   l_sum = 1.0                 finite ✓
```
Split 0 owns page 0 (64 cached keys → a sum of 64 exponentials), split 1 owns page 1 where only
one row is valid (the span's own token at position 64) → `l_sum = 1.0`, i.e. the masked-row rule
("masked probabilities are replaced by zero") holds on the second page. The f16 arm agrees on both
records to the bit, so this is not one workgroup's result duplicated into two slots.

### 6.3 `p2` reproduces W5-C's fp8 output for the rows the two fixtures share
```
p2-fp8 out rows 0..7 (8×3072 floats)   sha256 00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777
w5c r-fp8-global/out.raw (whole file)  sha256 00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777
max_abs_diff = 0.0
```
`p2` reuses W5-C's `q/r/sink/gate` rows 0..7 and their cache rows 0..7, so causality says rows
0..7 of a 24-token launch must equal W5-C's 8-token result — and they do, byte for byte. That
separates "tile 0 of the 2-tile launch is correct" from "it wrote 24 rows that look plausible".
(The same sha is what §3's scratch re-run of W5-C's work dir produced, so the equality is between
their committed bytes and mine, not between two copies of one file I wrote.)

### 6.4 Mutation controls — predicted reach vs observed reach (GQA 3:1)

| fixture | mutated byte | predicted reach (and why) | observed | ok |
|---|---|---|---|---|
| `d1` | K code of key 0 / kv head 0 (`0x3e → 0x38`) | `span0/head{0,1,2}/split0` — the 3 query heads that share kv head 0 (`%decode_head0 = kvh*3 + r`) | exactly those 3 slots | ✅ |
| `d2` | K code of page 0 / key 0 / kv head 0 | the same 3, **and only split 0's** (split_blocks 1 → wg z=0 owns block 0) | exactly those 3 slots; split 1's 24 slots byte-identical | ✅ |
| `d3` | same byte as `d1` | 6 slots: heads 0..2 of **both** spans (key 0 sits in both contexts) | exactly those 6 slots | ✅ |
| `p2` | K code of page 0 / key 0 / kv head 0 | rows 0..23 × heads `[0,1,2]` — `attn_tile.loom:270` `head_div = wg_y/3` limits the heads, `:299` `%kmin = select(%is_global, 0, …)` extends the rows | rows 0..23 × heads `[0,1,2]`; `n_differing` 9216 of 73728 floats, max_abs 2.91e-3, rel_L2 3.31e-3 | ✅ |

`d1`'s mutated cache is W5-C's mutated cache (identical sha), so its control reproduces their
result on the decode arm; the `p2` control additionally confirms the arm-to-head map on the
prefill arm.

**A wrong prediction, corrected against the source (not silently).** My first expectation for
`p2` was rows 0..15 — the rows of tile 0. The run moved rows 0..23. `attn_tile.loom:296-306`
explains why (`:300`: `%kmin = scf.select %is_global, %c0, %lo_shift`): for a global layer the key
range starts at key 0 for every tile, so tile 1's queries read key 0 as well. The expectation in
the generator now carries that citation and records both the original prediction and the
correction, so the control stays falsifiable instead of being fitted to the data.

### 6.5 Instruction mix per arm — the two hsacos really are different code

| workdir | grid (as reported) | workgroups | wave inst. | vector | matrix | global | scalar | control | lds | sgpr/vgpr |
|---|---|---|---|---|---|---|---|---|---|---|
| `d1-fp8` | `[128,8,1]` | 8 | 92376 | 59456 | 512 | 3184 | 7008 | 15592 | 6624 | 128/256 |
| `d1-f16` | `[128,8,1]` | 8 | 79064 | 46336 | 512 | 3184 | 7264 | 15144 | 6624 | 128/256 |
| `d2-fp8` | `[128,8,2]` | 16 | 173680 | 111328 | 1024 | 5856 | 13440 | 28784 | 13248 | 128/256 |
| `d2-f16` | `[128,8,2]` | 16 | 146512 | 84352 | 1024 | 5856 | 13696 | 28336 | 13248 | 128/256 |
| `d2b-fp8` | `[128,8,3]` | 24 | 181456 | 114624 | 1024 | 6464 | 15680 | 30416 | 13248 | 128/256 |
| `d2b-f16` | `[128,8,3]` | 24 | 154288 | 87648 | 1024 | 6464 | 15936 | 29968 | 13248 | 128/256 |
| `d3-fp8` | `[256,8,1]` | 16 | 190000 | 120448 | 1024 | 6752 | 16576 | 31952 | 13248 | 128/256 |
| `d3-f16` | `[256,8,1]` | 16 | 163376 | 94208 | 1024 | 6752 | 17088 | 31056 | 13248 | 128/256 |
| `p2-fp8` | `[256,24,1]` | 48 | 720000 | 431424 | 3072 | 22848 | 64320 | 151104 | 47232 | 128/256 |
| `p2-f16` | `[256,24,1]` | 48 | 640128 | 352704 | 3072 | 22848 | 65856 | 148416 | 47232 | 128/256 |

(The three `*-fp8-mut` runs are in `records/plugin-counters.json`; their counts are identical to
their unmutated twins, as they must be — data does not change the instruction mix.)

Three things to read out of this table. Workgroup counts match every spec exactly (8/16/24/16/48),
so the launches really were the grids the fixtures claim. `matrix` and `global` counts are
**identical between arms** in every fixture (512/3184, 1024/5856, 1024/6464, 1024/6752,
3072/22848): the port did not change how many MMA operations or global memory accesses happen.
`vector` is consistently **higher** in the fp8 arm (+13120, +26976, +26976, +26240, +78720) —
the `vector.extf` conversions that turn f8E4M3 into f16 before the mma. That is the port's cost,
visible in the counters while the outputs stay bit-identical.

---

## 7. What could not be driven from this lane

* **The L1.2 tile-math oracle.** The task listed it as remaining work. This lane proves the
  patched reader *agrees with the pristine reader* (bit-exact, on 5 fixtures) and that its writes
  are structurally right, but it does not compute the attention output analytically for the decode
  arm. Building that means evaluating `softmax(QKᵀ)V` over the fp8-dequantised cache with the
  sink/gate/bias terms for mode 1 as W4-C did for mode 0, then matching `partial` and the merged
  result. Not attempted here — the differential was available and is stronger per hour.
* **The consumer of `partial.raw`.** `attn_merge` / `attn_post` (the second half of the decode
  protocol) are not exercised by `attn_tile` launches, so the split-protocol *merge* remains
  untested even though the per-split records are now verified.
* **`global = 0` (ring) in mode 1.** W5-C verified the ring read path in mode 0
  (`r-fp8-ring`); all four decode fixtures here are `global = 1`. A ring decode fixture with a
  non-zero origin is the natural next fixture — it was not added rather than being impossible.
* **The real dispatch path.** Specs here are hand-written from `@inkling_hook_attn`'s recipe; with
  no card and no service, the actual dispatch of a real model step cannot be run. `d2b` is the
  exact hook recipe (that is why it exists); `d2` deliberately deviates (grid_z 2 instead of 3) so
  that every launched workgroup has work.
* **Scale.** Grids up to 48 workgroups and contexts up to 128 keys (2 pages). Nothing here says
  anything about 16-page ring tables or the 64-block `@inkling_hook_attn` cap.

---

## 8. Files in this lane

```
w6c-porta-l12/
├── REPORT.md                       this file
├── bridge/
│   ├── gen_l12_fixtures.py         the only fixture builder: every byte derived from the two
│   │                               kernel sources + W5-C's pages (header carries the citations)
│   ├── run_all.py                  runs the 14 dirs through run_bridge.sh, snapshots, records
│   ├── compare_pair.py             the gate: bit-exactness + write maps + mutation reach
│   ├── fixtures.json               per-config spec (args, grid, sizes) + sha256 of every input
│   └── d1-fp8 d1-f16 d1-fp8-mut d2-fp8 d2-f16 d2-fp8-mut d2b-fp8 d2b-f16
│       d3-fp8 d3-f16 d3-fp8-mut p2-fp8 p2-f16 p2-fp8-mut      (spec.json, hsaco, inputs,
│                                                               out.raw, partial.raw, plugin-out/)
└── records/
    ├── bridge-runs.json            14 run records (rc, cmd, harness lines, output shas, counters)
    ├── compare.json                the gate result, incl. every partial slot's state/m/l
    ├── mutation-control.json       4 controls: expected vs observed reach
    └── plugin-counters.json        per-run emulator counters (extract_counters.py output)
```

Reproduce with:

```bash
cd tools/c2/refbase-20261215/w6c-porta-l12/bridge
python3 gen_l12_fixtures.py          # rebuild every work dir (deterministic)
python3 run_all.py                   # 14 bridge runs (~4 s) + compare_pair.py + records
python3 compare_pair.py              # or just re-run the gate on existing outputs
```

---

## Friction

1. **The bridge invocation contract is only discoverable by reading `run_bridge.sh`.** The task
   gave the runner path but not `QUAL`, not the `<workdir> <spec.json> [timeout]` form, not that
   `.run-stdout` / `.run-stderr` / `plugin-out/` are written into the workdir, and not the exact
   harness line format. I had to re-run W5-C's work dir in scratch to rule out "the tool changed
   since their record". Fix applied here: `records/bridge-runs.json` stores cmd + stdout + stderr
   + spec sha per run; the same one-liner should be added to `loom-bridge/README.md`.
2. **Nothing validates a spec against the kernel's internal expectations.** `max_splits`,
   `max_blocks` and `split_blocks` must agree with the grid and with the `rows`/page-map table or
   an `index.assume` fires at launch and the failure is a bare non-zero rc. `gen_l12_fixtures.py`
   now recomputes that tuple from (mode, cap, spans, context); it would be worth folding the same
   derivation into `loom-bridge` as a spec lint so other lanes cannot silently launch an
   inconsistent arg tuple.
3. **Fixture bytes dominate a lane dir.** The bridge layout needs every work dir to carry its own
   copy of every input, so 14 dirs = 26 MB, mostly the 3-page `state.raw` pair and the `cap = 64`
   `q.raw`/`gate.raw` for `d2`/`d2b`. A `--compact` mode (keep `spec.json` + outputs, gzip or
   hardlink shared inputs) would cut this by an order of magnitude without losing evidence.
4. **`out.raw` alone does not identify the arm that produced it** (all three mode-1 `d1` arms share
   `20058e6e…` because mode 1 never writes `out`). Recording the spec sha next to the output sha
   in `bridge-runs.json` is what disambiguates; the runner has done that since this lane.
5. **`gate/derive.py` cannot bind these records.** The gate binds numbers in the rendered document
   to records under the registered campaign set; a new `tools/c2/<lane>/records/*.json` with no
   commit and no claim registration is invisible to it (`--check` passes either way). Since this
   task forbade committing, that is unavoidable here, but it means this lane's numbers are not yet
   gated — worth remembering when the W6 results are folded into the rendered record.
