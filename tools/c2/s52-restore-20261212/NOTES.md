# s52-restore-20261212 — reconstruct the S52 LDS staging on the DEPLOYED q1 (c8ab834b)

**Date:** 2026-12-12. **Worktree:** `/home/austinsr/wt/s52r` (branch `s52/restore-20261212`).
**Host:** Venus (192.168.6.148) for compile + emulator L1; APU wall (L2) is a separate window.

## What was done

The S52 LDS-staging arm (deployment-ledger row 15, 2026-12-05, `4632583b -> bbd1589a`,
**−24.2 % wall**) staged the decode-attention KV page through a 4 KiB workgroup buffer so the
96-lane workgroup's 3 subgroups fetch each KV line **once** (wave 0 fills LDS) instead of three
times. Row 17 (2026-12-07, `854354a3 -> c8ab834b`) dropped it: the rebase rebuilt the attention
family from a lineage that never carried the staging. In `c8ab834b` the decode kernel is
`g_ink_attn_split_span_q1` — a **rewrite** (16×8 Q layout, xor-shuffle reductions, 64 vs 256
splits, split FAR/NEAR loop); `span_l1` does not exist (0 occurrences) and the whole 192K decode
path is LDS 0. So the staging was **re-derived for q1's layout** (not a textual transplant),
keeping the S52 shape identical.

The deployed q1's FAR loop (Loop 1, the hot arm) has a `%ri` consumer loop over 8 row-blocks in
which each lane loads `K/V[rb, hf, c]` with **no `%wave` term** — so all 3 subgroups fetch the
same 4096 B page slice. That is exactly the redundancy the staging removes.

## The patch (5 hunks, all inside `g_ink_attn_split_span_q1`, L45273..L45935)

| # | site | change |
|---|---|---|
| 1 | kernel scope, after `%scale8` | +4: `%cLDS = 4096`, `%lds = buffer.alloca<workgroup>`, `%ldsv = view<2x8x2x16x8xf8E4M3>` (2 planes × 8 rb × 2 hf × 16 c × 8 B) |
| 2 | FAR loop, before the `%ri` consumer loop | +12: wave-0-only `scf.if` × `scf.for %si [0..8)` storing K (`%ldsv[0,si,hf,c,0]`) and V (`%ldsv[1,si,hf,c,0]`) from the page, then `kernel.barrier<workgroup>` |
| 3 | consumer loop, K load | 1:1 `%kpg_far[rb,hf,kh,c,0]` → `%ldsv[0,rb,hf,c,0]` |
| 4 | consumer loop, V load | 1:1 `%vpg_far[rb,hf,kh,c,0]` → `%ldsv[1,rb,hf,c,0]` |
| 5 | after the consumer loop, before the FAR yield | +1: `kernel.barrier<workgroup>` (wave 0 must not overwrite the single buffer while subgroups read) |

The NEAR loop (Loop 2) keeps its direct global loads, as the original span_l1 left its near arm
direct. Wave 0's 32 lanes cover all 32 (hf,c) slots × 8 rb × 2 planes = the full 4096 B, so
every subgroup reads back the same (plane,rb,hf,c) bytes it would have loaded from global →
bit-identical (L1).

**Patch script:** `patch_q1_lds.py` — fail-closed (exit 2, writes nothing unless every anchor
matches the expected count in the brace-matched q1 body, `--expect-sha256` checked, refuses a
double-patch, and verifies the only lines that change are the 5 hunks).

## Inputs / outputs (sha256)

| item | sha256 | size |
|---|---|---|
| base program (deployed, `c8ab834b`) | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | 8,017,381 B / 110,227 lines |
| **patched program** | **`bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501`** | 8,018,501 B / 110,244 lines (+17 lines, +1,120 B) |
| base q1 hsaco | `9619538e579368a8033ea66abe16b9261a61261898cdc2aeb5bd98c6d573157a` | 33,776 B |
| **patched q1 hsaco** | **`1b706b6de07fa0bc3566cc14b31ca136fafced77c91c1fa6ce671166c65cbbe1`** | 33,776 B |

## Compile table (loom-compile 0.3.0, `--target=amdgpu:gfx1151`)

| field | base q1 | patched q1 | acceptance |
|---|---|---|---|
| LDS bytes | 0 | **4096** | ✅ becomes 4096 |
| VGPR (units / rounded) | 82 / 96 | 82 / 96 | ✅ unchanged (no tier crossing) |
| SGPR (units / rounded) | 64 / 128 | 64 / 128 | — |
| occupancy | 100 % | 100 % | ✅ |
| limiting resource | max_waves | max_waves | ✅ stays max_waves |
| tier (current / best) | 16 / 16 | 16 / 16 | ✅ stays tier 16 |
| spill | 0 | 0 | ✅ no spill |
| `ds_store`/`ds_load` (machine) | 0 / 0 | 2× `ds_store_b64` + 8× `ds_load_b64` | staging is real |

`records/compile-table-20261212.json` — all four acceptance flags true.

## L1 correctness — 12/12 EXACT

Two-arm emulator differential (rocjitsu gfx1151 harness). Base arm = `c8ab834b` kernels
(c1f 20261212 base fixtures); variant arm = same with `kernel.hsaco` swapped to the patched q1
for the two q1 shapes only. Inputs byte-identical; `pm/pl/po` compared f32 bitwise.

| shape | kernel | pm | pl | po |
|---|---|---|---|---|
| dense-p128 / dense-p2048 | g_ink_attn_split | EXACT | EXACT | EXACT |
| **q1-long / q1-short** | **g_ink_attn_split_span_q1** | **EXACT** | **EXACT** | **EXACT** |
| q2-long / q4-long | g_ink_attn_split_span_q2 / _q4 | EXACT | EXACT | EXACT |
| span-4tok / span-far | g_ink_attn_split_span | EXACT | EXACT | EXACT |
| swa-long / swa-short | g_ink_attn_split_swa | EXACT | EXACT | EXACT |
| swa-span-long / swa-span-short | g_ink_attn_split_swa_span | EXACT | EXACT | EXACT |

**OVERALL: 12/12 EXACT** (all 24 runs rc=0). `records/l1-20261212.json`.

## Allocation check

- **Static ABI** (`allocation-check.py --compare`): both arms **PASS**, **0 findings**, no
  renames. Delta is exactly **+1 workgroup alloca (326→327)** and **+1 view (4739→4740)** = the
  staging buffer.
- **Per-kernel hsaco** (gfx1151, base vs patched): **only `g_ink_attn_split_span_q1` differs**
  (`9619538e…` → `1b706b6d…`); `g_ink_attn_split`, `_swa`, `_span`, `_swa_span`, `_span_q2`,
  `_span_q4` all **byte-identical**. (`_rel_slab`/`_rel_slab_log2` fail standalone-compile on
  both sides — producer ABI, unchanged by the patch.)

`records/allocation-check-20261212.json`.

## L2 — the −24.2 % wall (READY, not yet run)

Row 15 measured **4×192K decode** on the APU (strix-play): 189.294 → 143.398 ms/tok (median,
16/16 paired, sign test p=1.5e-5). The same measurement for this arm is a **dedicated,
pre-registered, production-disrupting APU window** (stop `loom-serve-apu`, 16 pairs × 4×192K,
~4 h budget, restore + gate) — see `l2/` (two-arm package builder, deck, plan, driver,
`run_window.sh`). It is **not** run inline in this session.

- **Arm A (control):** the deployed package, `program/llm.loom` = `c8ab834b…`.
- **Arm B (treatment):** full copy, `program/llm.loom` = `bad80905…` (this patch).
- Pre-registered bar: `median(A−B) > 0`, ≥ 16 pairs, sign test, one-time arm-A-variance bar
  (0.05 unless arm-A MAD ratio > 0.025). Directional expectation: same sign as row 15; the
  magnitude need not equal 24.2 % (q1 is a rewritten kernel, not span_l1).

## Files

- `patch_q1_lds.py` — the fail-closed patch script.
- `programs/base.loom`, `programs/patched.loom` (= `patched.llm`) — inputs/outputs.
- `records/compile-table-20261212.json`, `records/l1-20261212.json`,
  `records/allocation-check-20261212.json`, `records/allocation-check.json`.
- `work/` — reports, per-shape check json, `ak/` per-kernel hsaco comparison.
- `l2/` — the ready-to-run wall window (builder + deck + plan + driver).
