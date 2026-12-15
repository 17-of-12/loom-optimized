# L0.md -- W2-D (halogen) Port A -- fp8 e4m3 KV on the reference modular tree

- **Date:** 2026-12-15
- **Tree under test:** `tmp_ref`; **reference:** `tmp_ref_ref` (pristine copy of `/home/user/projects/loom-optimized/tmp/ref-r9700`)
- **Design checked against:** `tools/c2/refbase-20261215/q2-fp8kv/PLAN.md`
- **Generator:** `l0.py` (sha256 `3a47037634330e6a…`); raw record `records/l0.json` (sha256 `d5d9401abc4050ac…`)
- **Result:** **35/35 checks passed** (exit 0)

Every number is parsed out of the two trees or derived from the architecture in `config.loom`; nothing is asserted against a value typed in by the author. The plan's own `| :line | old | new |` tables are re-parsed from `q2-fp8kv/PLAN.md` and replayed against both trees (section D).

## What L0 is and is not

L0 is static. It proves byte arithmetic, element/view types, the allocation table, and conformance with the design of record. It does **not** execute the kernel: fp8 rounding, runtime address arithmetic and GPU page/pool admission stay untested until L1 (see the lane report's *What remains before L1*).

## Checks

| check | ok | evidence |
|---|---|---|
| `A1 plane_token_bytes == kv_heads x 2 kinds x head_dim x element_size` | PASS | fp8 derived 8x2x128x1=2048: storage %plane_token_bytes=2048, config @inkling.kv_token_bytes=2048; f16 derived 4096: storage 4096, config 4096 |
| `A2 page_bytes == block_tokens x plane_token_bytes (and page_tokens unchanged)` | PASS | fp8 64x2048=131072 vs storage 131072; f16 64x4096=262144 vs storage 262144; config @inkling.page_tokens=64 (reference 64) -- the page-map granularity is unchanged, only the element size |
| `A3 kv_token_bytes == planes x plane_token_bytes (bytes per position, D1 reading)` | PASS | fp8 8x2048=16384 vs storage 16384; f16 8x4096=32768 vs storage 32768; planes 8 == config @inkling.global_visits 8 (the reference's 8-plane reading is preserved, not reinterpreted) |
| `A4 all 13 KV size constants equal the architecture derivation in BOTH trees (one exact halving, no double-scaling)` | PASS | 13 constants checked (storage 3, writer 5, reader 3, hooks 2); mismatches: none |
| `A5 hooks KV addressing per D1 port map -- global (visit/6)*pool*plane, local (visit-visit/6)*ring_visit` | PASS | patched %o4096=2048 (was 4096), %o4194304=2097152 (was 4194304) |
| `A5b local ring total == 40 local visits x ring_visit == the conv-state base` | PASS | fp8 40 x 2097152 = 83886080 vs hooks %o167772160=83886080; f16 40 x 4194304 = 167772160 vs hooks 167772160 |
| `A5c config.loom diff is exactly {kv_token_bytes, conv_origin, ring_bytes, slot_bytes} (all other keys byte-identical to the reference)` | PASS | changed: kv_token_bytes 4096 -> 2048; ring_bytes 167772160 -> 83886080 (== 40 x 2097152, the same product as hooks %o167772160=83886080, checked in A5b); slot_bytes 171606016 -> 87719936 (== storage %recurrent_bytes=87719936, checked in A6); conv_origin 167772160 -> 83886080 (== ring end, the U1 fix from w4c-porta-l1/records/u1-config-fix.md; every other key byte-identical) |
| `A6 recurrent_bytes == local ring + conv state, both trees` | PASS | fp8 storage 87719936 == 40 x 2097152 + 48 x 79872 = 87719936; f16 storage 171606016 == 171606016 |
| `A6b row_stride and arena come from an arithmetic chain identical to the reference's (row = control 256 + recurrent + token 2048 + progress 256)` | PASS | storage.loom: %tokens_offset = %recurrent_origin + %recurrent_bytes; %progress_offset = %tokens_offset + %token_bytes; %row_stride = %progress_offset + %progress_extent; %private_bytes = %row_stride x %slot_count; %pool_bytes = %pool x %kv_token_bytes; %arena_bytes = %private_bytes + %pool_bytes -- the chain is identical in both trees (['arena_bytes', 'origin_bytes', 'pool_bytes', 'private_bytes', 'progress_offset', 'row_stride', 'table_bytes', 'tokens_offset']); evaluated: fp8 row_stride 87722496 == 256 + 87719936 + 2048 + 256, f16 171608576 == 256 + 171606016 + 2048 + 256; %origin_stride 40 == config @inkling.local_visits 40 (the reference's own relation) |
| `A6c arena rows=4 ctx=131072 == Q2's number to the byte` | PASS | storage.loom %arena_bytes evaluated with rows=4 pool=524288 slot_count=4: fp8 8940824576 B (8.3268 GiB) == 4 x 87722496 + 524288 x 16384; reference f16 17866303488 B (16.6393 GiB) -- PLAN.md sec.3: fp8 8.33 GiB, f16 16.64 GiB |
| `A6c arena rows=4 ctx=33024 (informational)` | PASS | storage.loom %arena_bytes evaluated with rows=4 pool=132096 slot_count=4: fp8 2515150848 B (2.3424 GiB) == 4 x 87722496 + 132096 x 16384; reference f16 5014956032 B (4.6705 GiB) |
| `A6c arena rows=1 ctx=131072 (informational)` | PASS | storage.loom %arena_bytes evaluated with rows=1 pool=131072 slot_count=1: fp8 2235206144 B (2.0817 GiB) == 1 x 87722496 + 131072 x 16384; reference f16 4466575872 B (4.1598 GiB) |
| `A6c arena rows=8 ctx=131072 (informational)` | PASS | storage.loom %arena_bytes evaluated with rows=8 pool=1048576 slot_count=8: fp8 17881649152 B (16.6536 GiB) == 8 x 87722496 + 1048576 x 16384; reference f16 35732606976 B (33.2786 GiB) |
| `A6c arena rows=1 ctx=33024 (informational)` | PASS | storage.loom %arena_bytes evaluated with rows=1 pool=33024 slot_count=1: fp8 628787712 B (0.5856 GiB) == 1 x 87722496 + 33024 x 16384; reference f16 1253739008 B (1.1676 GiB) |
| `A6c arena rows=2 ctx=8192 (informational)` | PASS | storage.loom %arena_bytes evaluated with rows=2 pool=16384 slot_count=2: fp8 443880448 B (0.4134 GiB) == 2 x 87722496 + 16384 x 16384; reference f16 880088064 B (0.8196 GiB) |
| `A7 conv state size untouched (79872 B/visit, 48 visits, 3833856 B) and its origin equals the patched ring end` | PASS | patched == reference: conv_visit_bytes 79872, conv_bytes 3833856, hooks %o79872 79872 -- conv state is not KV and stays f16; @inkling.conv_origin 83886080 == hooks %o167772160 == @inkling.ring_bytes 83886080 (reference 167772160 == its own ring 167772160), i.e. the U1 fix moved the origin to the patched ring end without touching the conv size |
| `A7b fork copy chunk arithmetic is exact for both trees (grid 1024 unchanged)` | PASS | fp8 85664 == 21416 x 4, 1024 x 85664 = 87719936 == recurrent 87719936; f16 167584 == 41896 x 4, 1024 x 167584 = 171606016 == its own 171606016 |
| `A8 storage.loom constants outside the change set are untouched` | PASS | {"block_tokens": 64, "planes": 8, "origin_stride": 40, "control_bytes": 12, "token_bytes": 2048, "progress_bytes": 32, "progress_extent": 256, "recurrent_origin": 256, "allocation_bytes": 264} |
| `B1 every indexed view access in the program addresses a view declared in the same file and stays in range` | PASS | 991 indexed accesses across 74 .loom files; violations: none |
| `B2 every buffer the six edited files view is a declared parameter or alloca in its own file` | PASS | unresolved: none |
| `B3 the allocation table (ids + byte operands) is unchanged versus the reference -- no buffer added or removed` | PASS | 7 allocation calls, identical to the reference's 7: ['%c0', '%c1', '%c2', '%c3', '%c4', '%c5', '%slot'] ids -> byte operands ['%arena_bytes', '%cohort_token_bytes', '%metadata_bytes', '%output_bytes', '%residual_bytes', '%table_bytes', '%zero64'] |
| `C1 writer: every f8E4M3 store view is exactly 8 bytes == the chunk stride constant` | PASS | patched [(92, 'view<8xf8E4M3>', 8)] vs %c16_o=8 (reference had [(90, 'view<8xf16>', 16)] at %c16_o=16 -- same number of store sites, half the bytes) |
| `C2 reader: cache view 8192 x f8E4M3 = 8192 bytes == the K->V stride constant (the reference's view matched its stride too -> the 2x class is closed)` | PASS | patched [(43, 'view<8192xf8E4M3>', 8192)] vs %c16384=8192; reference [(43, 'view<8192xf16>', 16384)] at its %c16384=16384 |
| `C3 no stale f16 KV view left in either kernel` | PASS | f16 cache views remaining in the patched files: none (the reference has [(90, 'view<8xf16>'), (43, 'view<8192xf16>')]) |
| `C4 f16 activation views kept and are 2048 B/token == storage %token_bytes (activations are not the cache)` | PASS | [(64, 'view<[%cap]x1024xf16>', 2048), (65, 'view<[%cap]x1024xf16>', 2048), (42, 'view<[%cap]x1024xf16>', 2048)] vs %token_bytes 2048 |
| `C5 f8E4M3 occurs only in the two KV kernels plus pre-existing (unchanged) uses` | PASS | patched {'combined_gu.loom': 2, 'ref_full.loom': 2, 'ref_dedup.loom': 2, 'ref_ok.loom': 2, 'program/kernel/attn/attn_kv_append.loom': 4, 'program/kernel/attn/attn_tile.loom': 7, 'program/lib/inkling/nvfp4.loom': 2}; reference {'combined_gu.loom': 2, 'ref_full.loom': 2, 'ref_dedup.loom': 2, 'ref_ok.loom': 2, 'program/lib/inkling/nvfp4.loom': 2}; new occurrences outside the change set: none |
| `C6 writer and reader share identical KV strides and match storage.loom` | PASS | writer 131072/16384/8192 == reader 131072/16384/8192; c32768 == 2 x c16384 (K then V); c262144 == %page_bytes 131072 |
| `C7 spans.loom fork-copy views are view<21416xi32> == chunk_bytes and the old 41896-word view is gone` | PASS | [(150, 'view<21416xi32>', 85664), (151, 'view<21416xi32>', 85664)] vs %chunk_bytes=85664; the reference's view<41896xi32> (167584 B) is gone from the patched file |
| `C8 reader: the full set of buffer views equals the reference's with only the KV view type swapped (LDS stage view<64x136xf16> untouched)` | PASS | patched ['view<1024x16xf32>', 'view<128x16xf16, %q_t_layout>', 'view<16x128xf32>', 'view<16x136xf16>', 'view<16x16xf32>', 'view<16x2xf32>', 'view<5xi64>', 'view<64x136xf16>', 'view<64x24xf16>', 'view<64x24xf32>', 'view<8192xf8E4M3>', 'view<[%cap]x1024xf16>', 'view<[%cap]x24xf32>', 'view<[%cap]x3072xf32>', 'view<[%cap]x384xf32>', 'view<[%max_blocks]xi32>', 'view<[%partial_elements]xf32>']        predicted ['view<1024x16xf32>', 'view<128x16xf16, %q_t_layout>', 'view<16x128xf32>', 'view<16x136xf16>', 'view<16x16xf32>', 'view<16x2xf32>', 'view<5xi64>', 'view<64x136xf16>', 'view<64x24xf16>', 'view<64x24xf32>', 'view<8192xf8E4M3>', 'view<[%cap]x1024xf16>', 'view<[%cap]x24xf32>', 'view<[%cap]x3072xf32>', 'view<[%cap]x384xf32>', 'view<[%max_blocks]xi32>', 'view<[%partial_elements]xf32>']        reference ['view<1024x16xf32>', 'view<128x16xf16, %q_t_layout>', 'view<16x128xf32>', 'view<16x136xf16>', 'view<16x16xf32>', 'view<16x2xf32>', 'view<5xi64>', 'view<64x136xf16>', 'view<64x24xf16>', 'view<64x24xf32>', 'view<8192xf16>', 'view<[%cap]x1024xf16>', 'view<[%cap]x24xf32>', 'view<[%cap]x3072xf32>', 'view<[%cap]x384xf32>', 'view<[%max_blocks]xi32>', 'view<[%partial_elements]xf32>'] |
| `C9 every fp8 value the reader produces is extended back to f16 (no fp8 operand reaches the mma path)` | PASS | 2 fp8 cache loads -> 2 matching extf (reference has 2 f16 cache loads); fp8 vector types mentioned: 4 = 2 x 2 (one load result + one extf source each) |
| `D1 PLAN.md change tables parsed` | PASS | 22 rows across 6 files: {'program/config.loom': 1, 'program/dispatch/hooks_attn.loom': 3, 'program/dispatch/spans.loom': 2, 'program/kernel/attn/attn_kv_append.loom': 6, 'program/kernel/attn/attn_tile.loom': 5, 'program/storage.loom': 5} (design of record: q2-fp8kv/PLAN.md sec.2 -- '~20 sites in 5 files' + config.loom) |
| `D2 every plan row is realised in the port tree` | PASS | 22/22 rows located; locations: [('storage.loom', [31], ('exact', 31)), ('storage.loom', [32], ('exact', 32)), ('storage.loom', [34], ('exact', 34)), ('storage.loom', [37], ('exact', 37)), ('storage.loom', [12], ('exact', 12)), ('hooks_attn.loom', [55, 88], ('exact', 55)), ('hooks_attn.loom', [57, 90], ('exact', 57)), ('hooks_attn.loom', [62, 95], ('exact', 62)), ('attn_kv_append.loom', [16], ('exact', 16)), ('attn_kv_append.loom', [18], ('exact', 18)), ('attn_kv_append.loom', [19], ('exact', 19)), ('attn_kv_append.loom', [20], ('exact', 20))]...; missing: none |
| `D3 every plan row's OLD value is present in the pristine reference tree` | PASS | 22/22 rows' old values confirmed in tmp_ref_ref |
| `D4 the files Port A edited == the files the plan names` | PASS | plan names ['program/config.loom', 'program/dispatch/hooks_attn.loom', 'program/dispatch/spans.loom', 'program/kernel/attn/attn_kv_append.loom', 'program/kernel/attn/attn_tile.loom', 'program/storage.loom']; edited ['program/config.loom', 'program/dispatch/hooks_attn.loom', 'program/dispatch/spans.loom', 'program/kernel/attn/attn_kv_append.loom', 'program/kernel/attn/attn_tile.loom', 'program/storage.loom'] |
| `D5 the two trees hold the same file set and differ in exactly the edited files` | PASS | 74 .loom in the port tree, 74 in the reference; only-in-one: none; differing: ['program/config.loom', 'program/dispatch/hooks_attn.loom', 'program/dispatch/spans.loom', 'program/kernel/attn/attn_kv_append.loom', 'program/kernel/attn/attn_tile.loom', 'program/storage.loom'] |

## Derived architecture and sizes

```json
{
 "architecture": {
  "kv_heads": 8,
  "head_dim": 128,
  "visits": 48,
  "global_visits": 8,
  "local_visits": 40,
  "hidden": 2304
 },
 "fp8": {
  "plane_token_bytes": 2048,
  "page_bytes": 131072,
  "kv_token_bytes": 16384,
  "local_visit_ring_bytes": 2097152,
  "recurrent_bytes": 87719936,
  "row_stride": 87722496
 },
 "f16_reference": {
  "plane_token_bytes": 4096,
  "page_bytes": 262144,
  "kv_token_bytes": 32768,
  "local_visit_ring_bytes": 4194304,
  "recurrent_bytes": 171606016,
  "row_stride": 171608576
 }
}
```

## Scan payloads

```json
{
 "b_scan": {
  "files_scanned": 74,
  "indexed_view_accesses": 991,
  "allocation_calls": 7
 },
 "d_plan": {
  "rows": 22,
  "located": 22,
  "missing": [],
  "changed_files": [
   "program/config.loom",
   "program/dispatch/hooks_attn.loom",
   "program/dispatch/spans.loom",
   "program/kernel/attn/attn_kv_append.loom",
   "program/kernel/attn/attn_tile.loom",
   "program/storage.loom"
  ]
 }
}
```

