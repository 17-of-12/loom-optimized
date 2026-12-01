# SPEC-READ — int8+block-scale KV **read path** for the Inkling-2-Mini deploy

Date: 2026-11-30. Companion to `../kvint8-spec-20261129/SPEC.md` (store half).

Program: `/home/user/projects/loom-optimized/evidence/programs/llm.v0.1.2-deployed.loom`
(5,849,037 B, sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`)

Chain of artifacts (all in this directory):

| artifact | sha256 |
|---|---|
| pristine deploy (`evidence/programs/llm.v0.1.2-deployed.loom`) | `113c95b7…` |
| store-patched (`work-store-patched.loom`, out of `patch_store.py`) | `da937059900e94c7078ddfe42efefae9bb4e650e6c4297eb6e1fa17c0a74c7ba` |
| read-patched (`work-read-patched.loom`, out of `patch_read.py`) | `37dd1ea08f2026ac53e5cd51ccdc918cb04df7cfd164464d404bc11de06dd38f` |

## 1. Site-count correction (the "11 sites" claim)

`SPEC.md` (store spec) names **11 K-read sites**. The program disagrees. A full census of the
pristine deploy (grep for every `vector.extf` from an `f8E4M3` K-vector, plus every
`g_kv_offset8` call site in reader kernels) gives:

- **8 reader kernels** (not 11) dequantize K from the dense arena:
  `g_ink_attn_split`, `g_ink_attn_split_span`, `g_ink_attn_split_span_l1`,
  `g16_ink_attn_split_listed` (split family) and `g_ink_attention_flash2_ts2{,_rdna4}`,
  `g_ink_attention_flash2_partial{,_rdna4}` (flash2 twins).
- **27 K-dequant `vector.extf` lines** in those kernels:
  - 7 four-element units (`vector<4xf8E4M3> -> vector<4xf32>`, one per near/far key pass):
    split x2, span x2, span_l1 x2 (near+far), listed x1
  - 1 four-way block of 4 extf lines (span_l1 mid pass)
  - 16 sixteen-element passes (`vector<16xf8E4M3> -> vector<16xf16>`, flash2: ts2 x2,
    ts2_rdna4 x2, partial x6, partial_rdna4 x6)
- **20 `func.call @g_kv_offset8(` sites** in the same 8 kernels (1+1+1+1+2+2+6+6).
- **8 `%pos_bytes = index.constant 1024 : offset`** constants (one per kernel) that must become
  1088.

Post-census proof that no reader was missed: every `view<8x…xf8E4M3>` in the pristine program
lives in exactly the 4 store kernels (K+V `vector.store`, the two of them patched by the store
half; the two SWA-ring stores left e4m3 by scope) or in the 8 reader kernels above (K and V
`vector.load`). **V dequants are unchanged everywhere** — the store half kept V as e4m3.

The store spec's "11" does not match any slice of this census (8 readers, 10 dense-arena
kernels, 12 e4m3-K-view kernels). Recorded as a correction, per the task's instruction.

## 2. What the read path consumes (from the store half)

Per pool position, 1088 B (was 1024 B), produced by the store-patched kernels:

```
+0x000  1024 B  int8 codes, head-major [kh][lane][c0]  (8 heads x 32 lanes x 4 elems)
+0x400     64 B  f16 scales [kh][kbl]                  (8 heads x 4 blocks of 32 elems)
+0x440  1024 B  e4m3 V (unchanged by both halves)
```

`g_kv_offset8i(origins,row,p,b,k,pool)` (already in the store-patched program) returns the
origin of the **1024-byte code half** of the slot; the scale block is at `+1024` and V at
`+2048` relative to the 1088-stride slot base — i.e. all existing `%ko`/`%vo` arithmetic keeps
working once `%pos_bytes` is 1088 and the offset call is `g_kv_offset8i`.

## 3. The dequant change

Old (every K-read site):

```
%k4  = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>          # 4-elem unit
%kh  = vector.extf %kh8 : vector<16xf8E4M3> to vector<16xf16>        # flash2 pass
```

New (per unit, 9 lines replacing 3):

```
%kc    = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
%kq4   = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
%kso   = index.add %ko, %c1024o : offset                    # %c1024o = offset.constant 1024
%ksv   = buffer.view %arena[%kso] : buffer -> view<8x4xf16>
%ks16  = view.load %ksv[%kh, %kbl] : view<8x4xf16> -> f16   # %kbl = (lane / 32) in {0..3}
%ksf   = scalar.extf %ks16 : f16 to f32
%ksv4  = vector.splat %ksf : vector<4xf32>
%kx4   = vector.sitofp %kq4 : vector<4xi8> to vector<4xf32>
%k4    = vector.mulf %kx4, %ksv4 : vector<4xf32>
```

Flash2 16-element passes (view `8x128xf8E4M3` -> `8x128xi8`, load `vector<16xi8>` at
`[kv, st_dim]`, then the same 10-line scale block with `view.load %ksv[kv, kblk]` where
`kblk = st_dim / 32` in {0,1,2}, followed by `sitofp -> vector<16xf32>`, `mulf`, and
`fptrunc -> vector<16xf16>` so the downstream `f16` accumulators are untouched).

### Preamble (per kernel, inserted at the `%pos_bytes` site)

split-family kernels (4 lines after `1088`):

```
%zero_o  = offset.constant 0
%c1024o  = offset.constant 1024
%c32k    = index.constant 32
%kbl     = index.assume (index.div %lane, %c32k) [range(., 0, 4)] : index
```

flash2 kernels (2 lines; the block index is derived per pass because the lane coordinate is
the 16-element tile index, not a 32-lane id):

```
%zero_o  = offset.constant 0
%c1024o  = offset.constant 1024
```

### `index.assume` / proof flags

**No site required breaking an existing `index.assume` or a proof.** The only new assumes are
`%kbl [range(.,0,4)]` (mirrors the existing `%st_dim [range(.,0,N)]` assumes each flash2 kernel
already carries) and the per-pass `%kblk [range(.,0,3)]`. All 10 kernels (8 readers + 2 store
twins, gfx1151 + gfx1201) compile clean after the patch (`work/compile-gates.log`), which is
the proof-level check.

## 4. Per-kernel site table

Line numbers: "before" = `work-store-patched.loom`, "after" = `work-read-patched.loom`.

### g_ink_attn_split (def L23465 / L23465)

| site | before | after |
|---|---|---|
| %pos_bytes 1024 -> 1088 + 4-line preamble | L23548 | L23548 (+ L23549-23552) |
| g_kv_offset8 -> g_kv_offset8i | L23574 | L23578 |
| K unit (near, kp_local) 3 -> 9 lines | L23583-23585 | L23587-23595 |
| K unit (far) 3 -> 9 lines | L23621-23623 | L23631-23639 |

### g_ink_attn_split_span (def L24033 / L24049)

| site | before | after |
|---|---|---|
| %pos_bytes + preamble | L24083 | L24099 (+ L24100-24103) |
| offset call | L24183 | L24203 |
| K unit (near) | L24195-24197 | L24215-24223 |
| K unit (far) | L24344-24346 | L24370-24378 |

### g_ink_attn_split_span_l1 (def L24487 / L24519)

| site | before | after |
|---|---|---|
| %pos_bytes + preamble | L24533 | L24565 (+ L24566-24569) |
| offset call | L24581 | L24617 |
| K unit (near) | L24593-24595 | L24629-24637 |
| 4-way K loads x8 | L24650-24657 | L24692-24699 |
| 4-way K extf x4 -> 28 lines | L24670-24673 | L24712-24739 |
| K unit (far) | L24742-24744 | L24808-24816 |

### g16_ink_attn_split_listed (def L31619 / L31843)

| site | before | after |
|---|---|---|
| %pos_bytes + preamble | L31700 | L31924 (+ L31925-31928) |
| offset call | L31711 | L31939 |
| K unit | L31712-31714 | L31940-31948 |

### g_ink_attention_flash2_ts2, target(@rdna3) (def L25155 / L25227)

| site | before | after |
|---|---|---|
| %pos_bytes + 2-line preamble | L25279 | L25351 (+ L25352-25353) |
| offset calls x2 | L25407, L25431 | L25481, L25514 |
| pass p0: view / load / extf->10 | L25409 / L25411 / L25413 | L25483 / L25485 / L25487 |
| pass p1: view / load / extf->10 | L25433 / L25435 / L25437 | L25516 / L25518 / L25520 |

### g_ink_attention_flash2_ts2_rdna4, target(@rdna4) (def L26198 / L26290)

| site | before | after |
|---|---|---|
| %pos_bytes + preamble | L26333 | L26425 (+ L26426-26427) |
| offset calls x2 | L26461, L26485 | L26555, L26588 |
| pass p0 | L26463 / L26465 / L26467 | L26557 / L26559 / L26561 |
| pass p1 | L26487 / L26489 / L26491 | L26590 / L26592 / L26594 |

### g_ink_attention_flash2_partial, target(@rdna3) (def L27212 / L27324)

| site | before | after |
|---|---|---|
| %pos_bytes + preamble | L27352 | L27464 (+ L27465-27466) |
| offset calls x6 | L27505, L27528, L27552, L28265, L28288, L28312 | L27619, L27651, L27684, L28406, L28438, L28471 |
| pass p0 | L27507 / L27509 / L27511 | L27621 / L27623 / L27625 |
| pass p1 | L27530 / L27532 / L27534 | L27653 / L27655 / L27657 |
| pass p2 | L27554 / L27556 / L27558 | L27686 / L27688 / L27690 |
| pass p0_pt | L28267 / L28269 / L28271 | L28408 / L28410 / L28412 |
| pass p1_pt | L28290 / L28292 / L28294 | L28440 / L28442 / L28444 |
| pass p2_pt | L28314 / L28316 / L28318 | L28473 / L28475 / L28477 |

### g_ink_attention_flash2_partial_rdna4, target(@rdna4) (def L29449 / L29617)

| site | before | after |
|---|---|---|
| %pos_bytes + preamble | L29600 | L29768 (+ L29769-29770) |
| offset calls x6 | L29753, L29776, L29800, L30473, L30496, L30520 | L29923, L29955, L29988, L30670, L30702, L30735 |
| pass p0 | L29755 / L29757 / L29759 | L29925 / L29927 / L29929 |
| pass p1 | L29778 / L29780 / L29782 | L29957 / L29959 / L29961 |
| pass p2 | L29802 / L29804 / L29806 | L29990 / L29992 / L29994 |
| pass p0_pt | L30475 / L30477 / L30479 | L30672 / L30674 / L30676 |
| pass p1_pt | L30498 / L30500 / L30502 | L30704 / L30706 / L30708 |
| pass p2_pt | L30522 / L30524 / L30526 | L30737 / L30739 / L30741 |

Totals: 8 pos-byte sites (+44 preamble lines), 20 offset calls, 27 K-extf lines
(7 units x 3 lines + 1 four-way (8 load + 4 extf lines) + 16 flash2 passes). `patch_read.py`
reports **71 patch operations** (hit list: `work/patch_hits.txt`).

## 5. Out of scope (unchanged by this patch)

- **SWA-ring kernels** (`g_ink_sconv1_dyn_kv_prep_store`, `g_ink_sconvt_dyn_kv_prep_store`
  and their readers): the store spec scoped the ring out; they remain e4m3/1024-B. A layer
  reading the ring still sees e4m3 — mixed-format until a ring spec (the ring stores also do
  not compile standalone, trap `TARGET/005`).
- **V dequant** in all 8 readers: still `vector.extf` of `f8E4M3`.
- **Store kernels**: untouched by this patch (already int8 from the store half).

## 6. Verification summary

Full detail in `NOTES.md` and `check_read.py`:

- `patch_read.py --selftest`: 4/4 pass.
- Compile gates: all 10 kernels compile for gfx1151 and gfx1201 (store half's 2 + readers' 8)
  on the read-patched program; a deliberately wrong target (gfx1250) fails, proving real
  per-target compilation.
- Emulator (gfx1151 preset) probe of `g_ink_attn_split` (256-split dense reader) on an
  int8+scale arena written by the **patched store kernel**: pm/pl/po 100.0000% within
  rtol=atol=1e-4 vs the numpy reference (int8 x f16 block scale), single-key tokens bit-exact,
  inactive splits left as FILL.
- Emulator probe of `g16_ink_attn_split_listed` (smallest reader, 16 splits): part_ml.m /
  part_ml.l / part_acc 100.0000% within gate, single-key bit-exact, inactive untouched.
- Negative controls: wrong scale block -> 78.6% of po beyond gate; e4m3-era K interpretation
  -> 100% of pm beyond gate; correct int8 reference -> 0.000000 beyond gate.
