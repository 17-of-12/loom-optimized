# apu-kv-fp4b-patch-20261208 — FP4 KV lane B: the program patch (favourable geometry)

**Scope.** CPU only, as dispatched: no card, no service, no deploy, no registration. Worktree
`/home/austinsr/wt/fp4p` @ `ee2e3fa`. Every number below is printed by a script in `work/` or is a
command output kept in `records/` / `compile/`.

**Deliverable.** The deployed APU program (`c8ab834b…`, 248 `kernel.def`, 320 defs of the five
kinds, 9,093 `kernel.launch @`) with its KV addressing forked to the favourable f4e2m1 + e8m0
scale pair, plus the storage that declares that pair, plus the patcher that makes both repeatable.

| question | verdict | evidence |
|---|---|---|
| Can the favourable pair be expressed in this program's addressing? | **yes**, and with fewer edits than the plane-contiguous reading of the brief | 77 classified references, 0 refused, 12 `status OK` compiles |
| Does the forked addresser lower on gfx1151? | **yes** | probes + 6 kernels, `compile/SUMMARY.md` |
| Is the pair coherent with a storage? | **yes** — gate `pass` | `records/gate-fp4-pair-fp8-deck-pool.json` |
| Bytes/token? | **8,832 B**, not the design's 8,768 | derived from the patched text (§3) |
| Is it servable? | **no** — geometry only: no quantizer, no dequant, e4m3 views (§6) | same boundary lane 1 drew |

## 1. The fork

`@g_kv_offset8` is the one inline-stride addresser; 13 kernel definitions carry their own inline
1,024-byte stride (the inventory in `records/kv-sites-apu-c8ab834b.json`, re-derived by
`work/patch_fp4_pair.py`, 14 = 1 + 13 ✓ trap 41: `tools/gen_fp8.py`'s docstring says 11 — that
number describes the fp8 fork, not this artifact).

K and V now have different strides, and two layouts can carry that. **Plane-contiguous** (K region
`pool x 528`, V region `pool x 576`) makes the K→V gap slot-dependent (`pool*528 + slot*48`), so
the addresser must return two offsets (or be called twice at all 16 call sites), the page stride
splits 8,448 / 9,216 in the four self-addressing kernels, and every inner-loop position stride
splits. **Pair-interleaved** — one 1,104-byte record holding K then V for one position — makes the
gap a constant (528), the page a constant (17,664) and the position stride a constant (1,104) for
both planes: no select anywhere, the addresser keeps its signature. The arena is the same size
either way (`8 x 528 + 8 x 576 = 8 x 1,104 = 8,832` B/token), so (B) buys identical bytes for a
fraction of the edits and puts a position's K and V in one 1,104-byte window (the fused writer's
access pattern). This patch is (B). The cost is a topology change: the arena is addressed by
(pair = plane/2, slot), so a plane reaching `@g_kv_offset8` must be a K plane — proved at every
caller (`PLANE_NOT_EVEN` refuses otherwise), and `%k_plane = index.mul %layer|%kv_slot, %c2` with
the source assumed `0..7` in all 13, giving 8 pairs and 16 planes from the artifact.

Addresser, after the patch (`work/llm.f4e2m1-pair-kv.loom:37`):

```
  %c2 = index.constant 2 : index
  %max_plane = index.constant 15 : index
  %bounded_plane = index.assume %plane [range(%plane, 0, %max_plane)] : index
  %position_bytes = index.constant 1104 : offset     // was 1024
  %kv_gap = index.constant 528 : offset
  ...
  %pair = index.div %bounded_plane, %c2 : index      // was %plane_slot = madd %plane, %pool, %slot
  %isv = index.rem %bounded_plane, %c2 : index
  %pair_slot = index.madd %pair, %pool, %slot : index
  %bytes_k = index.scale %pair_slot, %position_bytes : index, offset -> offset
  %bytes_v = index.scale %isv, %kv_gap : index, offset -> offset
  %bytes = index.add %bytes_k, %bytes_v : offset
```

Per-definition counts (all 77 rows, with the before/after text of each, are in
`records/fp4-pair-patch-c8ab834b.json` and `records/site-table.md`): 14 stride constants
1,024→1,104, 13 `%plane_stride = %pool x %pos_bytes` splits into `%pair_stride = %pool x 552`
(552 = (528+576)/2, exact because `%k_plane` is even) and `%kv_gap = 528`, 4 plane-base scales
retargeted to `%pair_stride`, 24 K→V adds retargeted to `%kv_gap`, 4 `%page_bytes` 16,384→17,664,
and 17 pass-through references (page arithmetic, `index.scale %j, %pos_bytes`, far's
`scf.select %is_k, %c128_o, %pos_bytes`) that need no edit because the constant they read is the
one that moved. Untouched, on purpose: the drafter/SWA-ring 2,048-byte region — `@g_kv_offset`
(4 sites) and the 11 defs with `%pos_bytes = index.constant 2048` — and every `index.assume`
(trap 42). Line count 110,226 → 110,246; defs and launch sites unchanged.

## 2. Storage

`work/storage.f4e2m1-pair.loom` (sha256 `697d1256…`), from the registered fp8 storage `5133094f…`
by `work/gen_f4e2m1_pair_storage.py`: `%kv_position_bytes` 1,024→**1,104** (the pair record),
`%plane_count` 16→**8** (a region now holds K and V), `%block_bytes` 16,384→**17,664** = 1,104 x
the storage's own 16 slots/page. The per-plane scale regions are in the byte map, not implied:
`%rec_k_bytes 528 = %rec_k_payload 512 + %rec_k_scale 8 + %rec_k_pad 8`, `%rec_v_bytes 576 =
%rec_v_payload 512 + %rec_v_scale 64`, each annotated with the axis its group runs along (K:
`scale_group_elements = 128`, `per_token`, the dim axis QK reduces; V: the per-channel table of a
16-position page, 1,024 e8m0 inline at 64 B/position, the token axis PV reduces). A payload-only
512-byte record would be a different and wrong arena, so the generator refuses a byte map that
does not sum to its stride.

## 3. Byte accounting, from the patched text

```
record 1104 = K 528 (512+8+8) + V 576 (512+64);   16 B aligned: record OK, K OK, V OK
constants   14 stride site(s) at 1104 B; 4 %page_bytes at [17664]; 16 x 1104 = 17664 OK
pairs       8  (callers' index.assume 0..7, inclusive) x 2 planes = 16 = the storage's plane_count
token       8 x 1104 = 8,832 B = K payload 4096 + K scales 64 + K pad 64 + V payload 4096 + V scales 512
vs design 8,768 (K unpadded 520)   +64 B/token (+0.73 %)
vs lane 1 8,704 (block_1d-32)     +128 B/token (+1.47 %)
vs fp8 16,384                   -7,552 B/token (-46.09 %)
arena at the program's admitted pool 4,194,304: 37,044,092,928 B (34.50 GiB) vs fp8 64.00 GiB
```

**The disagreement with 8,768 is the 8 B alignment pad on K**: 8 pairs x 8 B = 64 B. NOTES.md §4
predicts exactly this ("520 → not 16-aligned → pad 528"; "with the 16-B alignment pad on K (528):
8,832"), and under the pair record the pad is unavoidable — an unpadded K half of 520 B would put
the V payload at offset 520, which is not a 16 B boundary and breaks the four-register
(`payload_registers = 4`) load the encoding needs. The favourable pair is therefore **8,832
B/token**, −46.09 % against fp8, and any claim quoting 8,768 is a claim about K unpadded.

## 4. Patcher

`work/patch_fp4_pair.py` — gen_fp8 style: base sha pinned, the 14-def set cross-checked against
`records/kv-sites-apu-c8ab834b.json` (which must have been built from that sha), every reference
classified or the run refuses, per-class counts asserted (`stride_const 14, pair_def 13,
pair_scale 4, gap_add 24, page_const 4, page_use 10, pos_use 6, select_use 1, addr_tail 1`), each
site printed, post-conditions re-checked on the output (no 1,024 stride or `%plane_stride` left in
any KV def, def/launch/drafter-stride counts unmoved, and every introduced symbol defined before
its first use in its own definition). Nothing is written on refusal.

`--selftest` (full output in `records/selftest.txt`) builds a reduced program — the addresser plus
one caller of each of the three shapes — patches it, asserts the rewritten lines and the retired
symbols, and runs **seven negative controls, each refused by name**: `unclassified →
UNCLASSIFIED_SITE`, `odd_plane → PLANE_NOT_EVEN`, `page_shape → UNEXPECTED_STRIDE`, `missing_class
→ COUNT_MISMATCH`, `count → COUNT_MISMATCH`, `foreign_stride → UNEXPECTED_STRIDE`, `late_def →
POST_CONDITION`; plus `full → COUNT_MISMATCH`, proving the deployed count table cannot be passed
by a reduced program. `selftest PASS`.

## 5. Compile and gate evidence (CPU)

Twelve roots compiled `status OK` on `amdgpu:gfx1151`, both programs, same command
(`compile/SUMMARY.md`, numbers in `compile/reports.json`): `g_ink_kv_prep_store` 297→297,
`g_ink_attn_split` 634→605, `g_ink_attn_direct` 408→393, `g_ink_attention_flash2_ts2` 3,947→3,819,
`g_ink_attention_flash2_far` 2,080→2,077, `g_ink_attn_split_span_q1` 3,458→3,406. The base
`g_ink_attn_direct` count reproduces REPORT.md §3's 408, so the columns share a measuring stick;
the fork is instruction-neutral-to-negative because the K→V gap stopped being a runtime
`%pool x 1024` scale. Instrument code, not service code (AGENTS.md 32) — relative counts only.
gfx1151 only: the APU program's f4e2m1 lowering is bound to `gfx11-generic` and gfx1201 still dies
on `ERR_TARGET_052` at `llm.loom:5133`.

`--root=@g_kv_offset8` is **refused on the deployed program as well as the patch** — a `func.def`
is not a HAL entry point (`AMDGPU/025 … requires descriptor register-class ID 0 … but found
reg<amdgpu.vgpr>`, full text in `compile/g_kv_offset8.refusal.txt`). The addresser's arithmetic is
evidenced directly instead: `work/gen_addr_probe.py` copies it verbatim out of each program into a
one-kernel probe with one call per plane parity — fp8 addresser 36 instructions `OK`, pair
addresser 34 `OK`. A third probe with the added `index.assume` removed also compiles `OK` (34),
which is why the assume is documented as self-containment rather than necessity: the func-as-root
path is exactly where an unbounded `%plane` fails, and the first attempt at this patch produced
`[TARGET/003] … rejected 'index.rem' address-width 'u32' … constraint 'amdgpu.address.u32' is not
satisfied` on `%isv = index.rem %plane, %c2`.

Gate (read-only, `lean-kernel/scripts/arena-geometry-check.py`, nothing registered):

| pair | deck | verdict |
|---|---|---|
| patched program x `storage.f4e2m1-pair.loom` | 68,719,476,736 / 4 rows / 196,608, pools stated | **pass** — 1,104 B x 8 and 2,048 B x 2; arena 37,044,092,928, max offset 32,630,654,160 |
| **deployed** program x the same storage | same deck | `REFUSE STRIDE_MISMATCH` — `program [1024, 2048] vs storage [1104, 2048]` |
| patched program x the same storage, pool derived | same deck, no `--pool` | `REFUSE POOL_NOT_ADMITTED` — deck derives 7,780,737 slots, the program assumes ≤ 4,194,304 |

The middle row is the control that keeps the first from being vacuous; the last is lane 1's
finding restated for this geometry — the pool the program admits is a contract and must be stated.

## 6. What the next round inherits, and what is deliberately not done

1. **Views are still e4m3.** `view<8x128xf8E4M3>` / `8x32x4` / `8x2x8x16x8` / `view<8x…>` are
   1,024-byte shapes read at a 528/576-byte record, so they overlap their neighbours — exactly the
   state lane 1's 544 patch was in (REPORT.md §5.1). The conversion lane must retype the views to
   f4e2m1 with the encoding's own storage, add the quantizer on the three writers and the dequant
   on the ten readers, and halve the **intra-record** dim/head steps (`%kv_off = %kv * 128`,
   `%kc_off = %l_d4 * 8`, `%c128_o = 64`), which this patch left at their e4m3 byte values on
   purpose: they are arithmetic, not arena geometry.
2. **Pair topology.** Plane `2L+1` is not a region — it is record + 528. Anything that computes a
   plane base outside the 14 definitions (a future clear/copy kernel, a fixture generator, the L1
   harness's arena sizing) must use `(pair*pool + slot)*1104 + (plane%2)*528`.
3. **`plane_count` 16 → 8** in the storage's geometry record: the record is a single-stride
   structure and cannot carry two plane geometries; the K/V split lives in the `%rec_*` constants.
   Anything reading `geometry_view[10]` as "number of K/V planes" must be told.
4. **V's scale placement is a decision, recorded not hidden.** 576 B/position treats the
   per-channel table as inline per position (64 B each). If the next round wants the table stored
   **once per page** (1,024 B at the page tail, V position stride 512), the record becomes
   528 + 512 with a page-tail block, the uniform 1,104 position stride no longer holds for V, and
   the K→V gap stops being a constant — a different patch, same byte total. The brief's
   `scale_group_elements = 32` for V is also not what 64 B/position implies (1,024 channels over a
   16-position page = one e8m0 per channel per page = a 16-element group along the token axis);
   NOTES.md §4's own table is the source of 576, and the axis argument in NOTES.md §5 is what
   should decide the final geometry, not the label.
5. **No gate registration, no `arena-pairs.json` edit, no card, no service.** The gate runs here
   were read-only; registering `apu-kv-fp4b-pair` with its expectations is a triage decision for
   whoever owns the registry.

## 7. Reproduce

```
cd /home/austinsr/wt/fp4p/tools/c2/apu-kv-fp4b-patch-20261208
cp /home/user/projects/inkling/tmp/reproduce/apu/llm.loom work/llm.base.loom   # c8ab834b…
python3 work/patch_fp4_pair.py --selftest
python3 work/patch_fp4_pair.py                              # -> work/llm.f4e2m1-pair-kv.loom 26b5ff49…
python3 work/gen_f4e2m1_pair_storage.py                     # -> work/storage.f4e2m1-pair.loom 697d1256…
python3 work/gen_addr_probe.py work/llm.base.loom work/llm.f4e2m1-pair-kv.loom compile/
# compile commands: compile/SUMMARY.md ; gate commands: records/gate-*.json "inputs"
```
