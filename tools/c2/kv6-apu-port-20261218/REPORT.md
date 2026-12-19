# kv6 APU port — stage 1 (G1 + G3) report

Campaign: `kv6-apu-port-20261218` · task #1 · 2026-12-18 · APU (gfx1151, Strix Halo)

## Artifacts (pinned)

| file | sha256 |
|---|---|
| input `apu-rebase-20261206/out/llm.int6.loom` (pinned) | `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` |
| **`out/llm.int6g16.loom`** | `87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485` |
| storage input `apu-rebase-20261206/out/storage.rebase-fp8.loom` (pinned) | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` |
| **`out/storage.int6g16.loom`** | `3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb` |
| `records/storage-diff.txt` | `069585c28fd1da69a239b9ed757ab22557723ebfdc76c37931c62af516634df1` |

Determinism probe: re-ran `python3 gen_kv6_apu.py --no-compile --no-check --quiet`
(EXIT=0) → `sha256sum out/llm.int6g16.loom` = `87abb5f9…ab485`, byte-identical to the
recorded output. Both outputs regenerate deterministically from the pinned sources.

## llm program patch (G1) — what changed

`gen_kv6_apu.py` applies 13 defs + the `@g_kv_offset8s` clone (14 MARKs, marker_count=14,
header identity identical):

- **Addressers**: source `@g_kv_offset8` retyped 1024 → 768 B/plane-position (kv6 code view);
  clone `@g_kv_offset8s` = 128 B/plane-position (scale view), position_bytes 64 → 128.
- **Readers** (far, partial, ts2, split, split_span{,_q1,_q2,_q4}, swa_span, direct, listed,
  dsp_full, sconv1): code loads re-derived to 12-byte u-code rows with the 12-op
  `E_unpack_half` (probe6-verified bit semantics, `shrui` per-byte on xi8) feeding
  `view<8x24x4xi8>`; f16 scale loads via `view<8x8xf16>` slices at the 128 B/plane stride
  (V slice = K slice + pool×128).
- **Writers** (kv_prep_store{,_lv}, sconv1_dyn): `truncf i8` → kv6 u-code pack through a
  2048 B workgroup LDS staging block (`buffer.alloca<workgroup>` + `kernel.barrier<workgroup>`),
  2 stores + 2 truncs per writer def.
- **far unpack on SGPRs**: the vector (VGPR) half-unpack cost far +22 VGPR over the int8
  baseline at the 256 limit (ladder: +2 loads 0, low8 3-ops +22, hi 7-ops +42); the final
  far path builds the unpack through scalar ops (`vector.from_elements` on scalar-derived
  values, zero VGPR), leaving far at **231 VGPR (input 238, int8 209), spill 0**.

Patch stats (records/l1-patch.json): views 50, loads 88, scale_views 92, scale_loads 88,
exts 86, stores 6, truncs 6, inserted lines 3640.

## Verification evidence (pasted)

### 1. G1 compile matrix — 19/19 output roots rc=0 (records/l1-compile.json)

```
$ python3 -c "import json; d=json.load(open('records/l1-compile.json')); [print(...) ...]"
g16_ink_attn_split_listed vgpr=68   sgpr=38   lds=0      spill=0 occ=100%
g_dsp_attn_split_full     vgpr=64   sgpr=32   lds=0      spill=0 occ=100%
g_dsp_kv_store_paged      vgpr=21   sgpr=48   lds=0      spill=0 occ=100%
g_ink_attention_flash2_far     vgpr=231 sgpr=58  lds=18944 spill=0 occ=37%
g_ink_attention_flash2_partial vgpr=249 sgpr=84  lds=31040 spill=0 occ=18%
g_ink_attention_flash2_ts2     vgpr=254 sgpr=75  lds=41600 spill=0 occ=31%
g_ink_attn_combine            vgpr=23   sgpr=24   lds=0     spill=0 occ=100%
g_ink_attn_direct             vgpr=72   sgpr=32   lds=0     spill=0 occ=100%
g_ink_attn_split              vgpr=68   sgpr=40   lds=0     spill=0 occ=100%
g_ink_attn_split_span         vgpr=168  sgpr=60   lds=0     spill=0 occ=56%
g_ink_attn_split_span_q1      vgpr=148  sgpr=104  lds=4608  spill=0 occ=56%
g_ink_attn_split_span_q2      vgpr=170  sgpr=80   lds=0     spill=0 occ=50%
g_ink_attn_split_span_q4      vgpr=220  sgpr=106  lds=0     spill=0 occ=37%
g_ink_attn_split_swa          vgpr=56   sgpr=35   lds=0     spill=0 occ=100%
g_ink_attn_split_swa_span     vgpr=144  sgpr=55   lds=0     spill=0 occ=62%
g_ink_far_zero                vgpr=2    sgpr=6    lds=0     spill=0 occ=100%
g_ink_kv_prep_store           vgpr=44   sgpr=38   lds=2048  spill=0 occ=100%
g_ink_kv_prep_store_lv        vgpr=44   sgpr=40   lds=2048  spill=0 occ=100%
g_ink_sconv1_dyn_kv_prep_store vgpr=56  sgpr=48   lds=2048  spill=0 occ=100%
tag counts: {'input': 19, 'output': 19}
```

All 38 rows (19 input-tagged + 19 output) rc=0; zero spills; every route ≤ 254 VGPR
(limit 256). Register deltas vs the int8 port (kvint8-apu-port-20261217/records/l1-compile.json,
same input baseline): far 209→231 (+22, still 7 below the 238 input), partial 248→249, ts2
254→254 (same patched reader in both ports; the count tie is coincidental — ts2
does read the paged arena: 2× `g_kv_offset8` + 2× `g_kv_offset8s` calls in its body), split_span 144→168, q1
66→148 (LDS 4352→4608), q2 120→170, q4 168→220, swa_span 144→144, writers 39/52→44/56
(+2048 B LDS for the u-code pack staging).

### 2. Pairing checker — rc=0 on the final artifact

```
$ python3 check_pairing_kv6.py --selftest
[ok] unclassified pool-shaped arena view   ... expect=fail ...
[ok] paged K int8 + paged V e4m3 (one-format rule) ...
SELFTEST PASS (5 controls, 0 failures)

$ python3 check_pairing_kv6.py out/llm.int6g16.loom
ring            : 36 sites (W 12, R 24) family ['f16']
swa_cur         : 10 sites (W 4, R 6)  family ['f16']
draft f16 paged :  8 sites (W 2, R 6)  family ['f16']
ignored pool-shaped views on non-pool buffers: 23 (view<8xi8> x23)
PAIRING PASS (160 sites: K 23, V 23, X 8, S 50, L 2, R 36, C 10, F 8)
CHECKER_EXIT=0
```

(The checker's kv6 shape sets were extended in this session: 12-byte u-code rows,
`view<8x24x4xi8>`/`view<8x8xf16>` scale shapes, 768/128 B provenance constants; the
int8-era `2x16x4xf16` q1 staging rule was superseded by the kv6 scale shape.)

### 3. Stage-1 isolated test (llm side)

```
$ python3 test_stage1_isolated.py
T1 source @g_kv_offset8  position_bytes: %position_bytes = index.constant 768 : offset
T1 clone  @g_kv_offset8s position_bytes: %position_bytes = index.constant 128 : offset
T1 PASS: source=768, clone=128
T2 stats: {'defs_patched': 1, 'views': 2, 'loads': 0, 'stores': 2, 'truncs': 2, 'exts': 0, 'scale_views': 2, 'scale_loads': 0, 'inserted': 175}
T2 PASS: writer handler ran, unapply round-trip held, kv6 markers present
T2 output sha256: 5a172194cfaf71990b895f8e1def53c69657a9deae8ea8eb41edb655f27c2fe4
ALL STAGE-1 ISOLATED TESTS PASS
```

## Storage fork (G3) — what changed

The previous lane had left `patch_storage_kv6.py` as a verbatim copy of the **int8**
storage patch (constants 64/1024, `%kv_position_bytes 1024` asserted unchanged). It was
converted to the campaign kv6 geometry this session:

- **S0** (new): `%kv_position_bytes 1024 → 768`; `%plane_bytes`/`%pool_bytes` derive
  (pool×768, pool×12288 — lines untouched); `%block_bytes 16384 → 12288`.
- **S1**: header comment documents the retyped code arena + scale side arena.
- **S2**: `%sca_pos_bytes 128`, `%sca_plane_bytes = pool×128`, `%sca_bytes = pool×2048`,
  `%sca_block_bytes 2048`; `%biased_pool = pool_bytes + sca_bytes + alignment_bias`.
- **S3** (review B1): `%geometry_one/%geometry_two` 104/144 → 144/184.
- **S4** (review B1): side-region tuple at geometry byte 104 = [allocation 1, origin
  `%pool_bytes`, planes 16, plane_bytes pool×128, per-page 2048]; drafter tuple
  `%region_at` 104 → 144.

Diff vs the pinned fp8 storage: 46 lines added, 6 lines changed (records/storage-diff.txt,
sha above). Consistency: the scale plane stride pool×128 matches the llm-side addressing
(checker `scaflip` rule V = K + pool×128; far reads `view<8x8xf16>` = 128 B per K/V slice);
the code block 12288 = 16 positions × 768 matches the llm-side page geometry.

```
$ python3 patch_storage_kv6.py --selftest
...
SELFTEST PASS (21 controls, 0 failures)

$ python3 patch_storage_kv6.py
input  sha256 5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f (...)
output sha256 3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb (out/storage.int6g16.loom)
anchors: S1 comment after line 2; S2 insert after line 54, S2 change line 55; S3 geometry line 174 (104/144 -> 144/184); S4 side-region tuple after line 193; S5 draft region_at line 195; +39 lines
compile check: input rc=0 artifact=e7580c50...c01321c; fork rc=0 artifact=e7580c50...c01321c; PASS
```

Content equality is proven by the reverse-patch byte-identity post-check (a control in the
selftest); the `--format=vm` artifact is a 16-byte module identical for input and fork, so
the compile check proves parse/elaborate rc=0 only (same caveat recorded for the int8 fork).

## Records written (this session)

- `records/l1-patch.json`, `records/l1-compile.json` — regenerated by the full pipeline
  (gen → 19-root compile → pairing checker), all rc=0; `l1-patch.json` was re-verified
  byte-identical by the determinism probe (same script, `--no-compile --no-check`).
- `records/g3-storage-fork.json` — storage fork receipts (input pin, output sha, diff sha,
  selftest, geometry table, line anchors).
- `records/probe6.sha256` — from the previous lane, unchanged.

## Open (out of scope for stage 1)

- **G2** numerical equivalence (oracle) on the APU — unstarted; this report is a
  tested-compile + pairing claim, **not** a numerical-equivalence claim.
- **G4/G5** (per the record's `claim` field) outstanding as recorded.
- q2/q4 VGPR headroom (170/220) is fine for stage 1 but the q2/q4 optimization pass
  (`--opt`) is explicitly deferred (module absent by design in stage 1).

## Friction

- `patch_storage_kv6.py` was committed as an int8 copy with its docstring claiming the
  kv6 spec "already" holds — the file and the campaign notes disagreed; verifying before
  trusting (as the task required) was the only way to catch it.
- The pairing checker takes a program path argument but the campaign's earlier runs
  invoked it bare (printing usage, exit 0) — an exit-0 usage error looks like a pass;
  the record should have pinned the exact invocation.
- `gen_kv6_apu.py` writes no record for the storage fork; the two artifacts are produced
  by two scripts with two record paths, so a future "full pipeline" needs an explicit
  list of both steps or one artifact silently goes stale (the misnamed
  `out/llm.kv6.loom` leftover from the previous lane was found the same way — deleted).
