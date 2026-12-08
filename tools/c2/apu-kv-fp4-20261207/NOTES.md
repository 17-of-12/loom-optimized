# apu-kv-fp4 lane 2 — scale geometry and the e2m1→e4m3fn widening certificate

**Scope.** CPU-only continuation of `REPORT.md` (commit 62518af). No card, no deploy,
no program change. Two holes filled: the scale geometry Dovetail §3.2 demands (lane 1
registered the block_1d-32 geometry, which is *not* either favourable geometry), and
the exactness of the e2m1→e4m3fn widening, now proved in the verifier tree.

## 1. The 16-code widening table (verified from the format definitions)

e4m3fn is defined by the SDK: `loom/dialect/encoding/numeric_formats.py:99-105`
(exponent_bits=4, mantissa_bits=3, exponent_bias=7, `FINITE_NAN` — NaN is S.1111.111
only, signed zero exists). e2m1 is carried by the SDK as the keyword `"f4e2m1"`
(`numeric_formats.py:51`) with no `Fp8Format` record; its layout (S1/E2/M1, bias 1,
subnormals, no inf/NaN) is the OCP FP4 convention and is corroborated twice by the
deployed APU program (`c8ab834b…`, sha-verified by the script): the NVFP4 codebook at
`llm.loom:401` and the dequant LUT at `llm.loom:63947-63948`.

`work/verify_fp4_widen.py` recomputes every entry from the bit definitions (exact
dyadic arithmetic, `fractions.Fraction`, no float rounding) and cross-checks the e4m3fn
side against the harness oracle `fp8_e4m3_encode_rne`
(`apu-l1-harness-20261206/work/gen_inputs.py:174`). Result — **every entry of the
lane-2 brief's list is correct**:

```
nib  s e m   value    e4m3fn    nib  s e m   value    e4m3fn
0x0  0 0 0      0     0x00      0x8  1 0 0     -0     0x80
0x1  0 0 1     1/2    0x30      0x9  1 0 1    -1/2    0xB0
0x2  0 1 0      1     0x38      0xA  1 1 0     -1     0xB8
0x3  0 1 1     3/2    0x3C      0xB  1 1 1    -3/2    0xBC
0x4  0 2 0      2     0x40      0xC  1 2 0     -2     0xC0
0x5  0 2 1      3     0x44      0xD  1 2 1     -3     0xC4
0x6  0 3 0      4     0x48      0xE  1 3 0     -4     0xC8
0x7  0 3 1      6     0x4C      0xF  1 3 1     -6     0xCC
```

Sign is transferred independently (bit 3 → bit 7). Each magnitude has a **unique**
non-negative non-NaN e4m3fn encoding (the script searches all 256 bytes).

**Negative zero — three policies, one value.** Code `0x8` maps to `0x80` (−0) under
sign transfer; the deployed arithmetic codebook (`llm.loom:401`, ninth entry `%k0`)
normalises it to `+0`; the harness oracle also normalises (its sign OR is gated on
`a > 0`, `gen_inputs.py:200-201`). All three decode to zero. The certificate pins
sign transfer (the descriptor-table mechanism) and names the alternatives.

## 2. The certificate (verifier tree)

`tmp/lark/lean/Lark/NumericFormats.lean` — standalone (no project imports), core-only,
every statement a closed `Nat` computation discharged by `decide`; values are dyadic
`num / 2^pow` with cross-multiplied equality, so no rounding can hide in the argument.
The LUT is **derived, not assumed**: `widen_lut_is_exact` proves each entry is the
*unique* exact e4m3fn byte for its magnitude (`e4m3ExactBytesFor` filters all 128
non-negative bytes). Check file: `tmp/lark/tests/lean/NumericFormatsChecks.lean`.

```
'NumericFormats.widen_lut_is_exact' depends on axioms: [propext, Quot.sound]
'NumericFormats.widen_exact' depends on axioms: [propext, Quot.sound]
'NumericFormats.widen_pos_zero' depends on axioms: [propext]
'NumericFormats.widen_neg_zero' depends on axioms: [propext]
'NumericFormats.zero_bytes_decode_to_zero' depends on axioms: [propext]
'NumericFormats.widen_never_nan' depends on axioms: [propext, Quot.sound]
```

Within the tree's bar (`propext`, `Quot.sound`; no `sorryAx`, no `Classical.choice`).
`grep -n 'sorry\|admit'` over both files: empty.

## 3. Scale geometry: per-instance, and both Dovetail geometries are expressible

**Verdict: `scale_group_elements` is a parameter of the encoding *instance*, not of the
program, and the topology is not bound to `block_1d`.** Three pieces of evidence:

1. **Schema.** `scale_group_elements` is an `AttrDef` of the encoding-instance
   parameters (`loom/dialect/encoding/defs.py:272`, `_OPERAND_PARAMETERS`, used by the
   `encoding.operand` family; the alias `encoding.f4e2m1` fixes only `element_format`,
   `defs.py:827-837`). An instance is a per-type attachment: `ShapedType.encoding`
   (`loom/ir.py:299-329` — "Tile/tensor/view types may carry an encoding/layout
   attachment … frozen and hashable"). Two views ⇒ two types ⇒ two instances.
   `ScaleTopology` (`defs.py:142-166`) has 13 members: `none, tensor_global, row,
   column, channel, group_1d, block_1d, block_2d, subblock_in_superblock, hierarchical,
   per_token, per_head, per_page` — Dovetail's two geometries are nameable directly.
2. **Compiled artifact** (SDK 0.3.0, `--target=amdgpu:gfx1151`, status OK):
   `probe.loom` (sha256 `7ddb2761b099c4bd58f4f05706f2da838116cc69a7bbf577f9bcd5914bef9472`)
   puts two views in one kernel, each with its own composed storage encoding —
   `encoding.define #encoding.storage {layout = %dense, schema = %k_schema}` with
   `%k_schema = #encoding.f4e2m1<scale_format = e8m0, scale_group_elements = 128,
   scale_operands = 1, scale_topology = per_token>` and `%v_schema = …
   scale_group_elements = 32 … scale_topology = block_1d` — HSACO
   `7903a5efecbe08de8a72b3f00c816e0e2674d8872141bdb13d599cd9aaf36a54`.
   `probe2.loom` swaps V to `scale_topology = channel` — also OK. The verifier enforces
   per-instance completeness: an instance missing the topology/group/operand set is
   refused `STRUCTURE/014` ("all-zero for none or topology/group/operand count for
   scaled") — observed, then fixed by supplying the full parameter set.
   (`/home/austinsr/tmp/fp4-lane2/`, reports alongside.)
3. **The layout binding, stated precisely.** With `scale_topology = block_1d` the group
   runs along the view's *linear* (row-major) layout — contiguous elements. For a
   `[head][dim]` K plane that is the dim axis: per-head-per-token scales are block_1d
   groups of 128, the favourable K geometry, for free. For a `[token][dim]` V plane the
   contiguous axis is again dim, so per-channel scales (constant across *tokens*) are
   **not** block_1d groups — they need the `channel` topology (compiled, probe2) or a
   strided/transposed layout (`encoding.layout.strided` exists, `defs.py:913-940`). The
   encoding is not *bound* to the linear layout; `block_1d` is, and it is the default.

## 4. Byte cost of the two geometries, folded into 544

Per plane position (1024 elements = 8 heads × 128 dims), payload 512 B, e8m0 scales
1 B each:

| geometry | scales/plane/pos | plane | 16-B aligned | note |
|---|---|---|---|---|
| block_1d-32 default (lane 1) | 32 B | 544 B | yes | neither plane's favourable geometry |
| **K per-head** (group 128 along dim) | 8 B | 520 B | no → pad 528 | favourable: constant across the QK reduction |
| K per-token (group 1024) | 1 B | 513 B | no → pad 528 | favourable but coarser (head amaxes pooled) |
| **V per-channel, tile = page (16)** | 64 B | 576 B | yes | favourable: constant across the PV reduction |
| V per-channel, tile 128 | 8 B | 520 B | no | needs a side structure outside the page bytes |
| V per-channel, tile 1 (wrong axis) | 1024 B | 1536 B | yes | **1.5× the fp8 plane** — Dovetail's 34%-error geometry is also the expensive one |

**V costs more, and why:** K's scale count is set by the number of dot products per
position (8 heads, or 1 token); V's is set by the number of channels (1024), amortised
over the tile's tokens. At tile = page (the self-contained choice — the page map is the
unit of residency, and the scales then live inside the page's own bytes): V carries 64 B
of scales per position against K's 8 B.

**Does 544 move?** Yes, but little. Favourable pair (K per-head + V per-channel@16):
per token over the 16-plane arena (8 K + 8 V planes) `8×520 + 8×576 = 8,768 B` vs
lane 1's `8,704 B` — **+64 B (+0.7 %)**; with the 16-B alignment pad on K (528):
`8,832 B` (+1.5 %). Versus fp8's 16,384 B/token: −46.5 % (−46.1 % padded) against
lane 1's −46.9 %. Per plane the figure moves −24 B (K) / +32 B (V); the 544 B figure
remains the correct statement of the *block_1d-32 default* geometry, which is what
lane 1's registered gate pair (`apu-kv-fp4-converted`, 544/8,704) measures — **a
favourable-geometry variant is a different arena and needs its own gate pair.**

**The scale domain is new.** The deployed APU program has no KV scale sidecar (lane 1
§2: `g_kv_offset8s` is casper's), so fp8 KV today is effectively unscaled e4m3. fp4
introduces scales for the first time: the write path must compute the group amax →
e2m1 payload + e8m0 scale, and the read path must dequant. The arena grows by the scale
table above; `arena-geometry-check.py` checks the stride/block constants, so the
favourable geometry must be registered, not assumed.

## 5. The kernel constraint (the paragraph the kernel must satisfy)

> Each plane's scale group must run along the axis the MMA reduces over. K's group runs
> along the **dim** axis (one e8m0 scale per head-token, `scale_group_elements = 128`
> on the `[head][dim]` view, or the `per_token` topology): the QK dot product reduces
> over the 128 dims of one head at one token, so a scale constant across that reduction
> factors out of the MMA and is applied once afterwards. V's group runs along the
> **token** axis (one scale per channel per page-sized tile of 16 positions, the
> `channel` topology — not a block_1d group, which on a row-major `[token][dim]` view
> runs along dim): the PV reduction runs over cached tokens, so only a scale constant
> across the reduced tokens permits post-MMA rescaling. If a plane's group runs along
> the wrong axis, the scale varies inside the reduction: applying one scale after the
> MMA gives Dovetail's measured ~11 % relative error (K, per-channel scales over 64
> tokens) and pushes the median channel to 34 % with the smallest channels destroyed
> (V, a scale shared across the reduction); applying per-element scales inside the MMA
> loop costs the fusion's whole benefit. The L1 chain catches a wrong choice only if
> the fixture can tell the axes apart: the writer's scales must vary **per position**
> (distinct amaxes per token — synthetic zero/uniform fixtures cannot, trap 35), the
> reader must be checked against the writer's own scale table at the *same*
> (head, token) / (channel, tile) coordinates a wrong-axis read would shift, the
> boundary page map must exercise a max-slot term on the arena's last byte (REPORT3's
> pattern) with `pool >= max_slot + 1` (AGENTS §4), and codes `0x0`/`0x8` must be in
> the fixture so the zero policy (sign transfer vs normalisation, §1) is checked, not
> assumed.

## 6. The descriptor-table link (brief item 6)

The deployed NVFP4 dequant (`g_nvfp4_deq16_low`, `llm.loom:63944-63990`) is a
descriptor table: `v_perm_b32` LUT (`lut_lo/lut_hi` = `[0x00, 0x58, 0x5C, 0x5E, 0x60,
0x62, 0x64, 0x66]`) + independent sign OR (`0x80808080` mask). `verify_fp4_widen.py`
R2/R4 prove, in exact arithmetic over **all 16 codes × 128 non-NaN scale bytes**:

* the LUT bytes are the f16 high bytes of `2^8 ×` the e2m1 magnitudes, low bytes zero
  (so the table is an exact widening plus a uniform power-of-two scale);
* the caller's scale bitcast `(B & 0x7F) << 7` read as f16 equals `ue4m3(B) × 2^-7`
  over the whole range — normal **and** subnormal ue4m3 (checked, not assumed);
* therefore the descriptor path computes `2 × mag × ue4m3_scale` = the arithmetic
  codebook path (`llm.loom:401`: codebook = `2 ×` magnitudes, `−0 → +0`) **for every
  code and every scale byte**. The two deployed decode paths are numerically equal;
  they differ only in the zero sign (descriptor: `−0.0`; codebook: `+0.0`).

So: the descriptor-table *mechanism* (magnitude LUT + sign OR, no arithmetic) is
provably equal to the arithmetic map, and the certificate's `widen` is the same
mechanism with the e4m3fn LUT (`0x00, 0x30, …, 0x4C`) in place of the f16-high-byte
LUT — a KV widening kernel can carry the certificate's table in the same `v_perm`
structure. What is **not** claimed: the deployed f16 LUT is not the e4m3fn map (the
targets differ by the `2^8`/`2^-7` scale bookkeeping), and the `v_perm` selector
constants' bit-level semantics were not re-derived from the ISA — the receipt is the
LUT contents, the masks, and the exhaustive path equality.

## 7. Premise correction: the KV read surface is 13 kernels, not 3

The brief says "the three kernels that currently read K and V as
`view<8x128xf8E4M3>`". In the deployed APU program (`c8ab834b…`) that exact view shape
occurs in **2** kernels: `g_ink_attention_flash2_partial` (24 sites) and
`g_ink_attention_flash2_ts2` (8 sites); `g_ink_attention_flash2_far` reads 8-element
pro/nxt rows as `view<8xf8E4M3>` (8 sites). The full fp8-KV surface is 13 kernels over
3 view shapes (`8x128` ×32 sites, `8x32x4` ×36, `8x2x8x16x8` ×66) plus far's rows —
census by enclosing-definition scan, consistent with lane 1's 14 stride sites (the 14th
is the addresser `g_kv_offset8`). `g_ink_attention_flash2_swa` reads the **GDN ring**
(`g_gdn_slots`, 2048 B/pos, f16 — trap 42's region), not the fp8 KV arena. An fp4
regeneration touches the 13, not 3.

**The 13, named (addendum, close-out lane 2026-12-08).** Enclosing-definition scan of
every `kernel.def` body in `c8ab834b…` for `view<…xf8E4M3>` types — 13 kernels, four
spellings (the three plane shapes plus far's pro/nxt rows):

| kernel.def | view shape | sites |
|---|---|---:|
| `g_ink_attention_flash2_partial` | `view<8x128xf8E4M3>` | 24 |
| `g_ink_attention_flash2_ts2` | `view<8x128xf8E4M3>` | 8 |
| `g_ink_attn_split` | `view<8x32x4xf8E4M3>` | 8 |
| `g_ink_attn_split_span` | `view<8x32x4xf8E4M3>` | 8 |
| `g16_ink_attn_split_listed` | `view<8x32x4xf8E4M3>` | 4 |
| `g_ink_attn_direct` | `view<8x32x4xf8E4M3>` | 4 |
| `g_ink_kv_prep_store` | `view<8x32x4xf8E4M3>` | 4 |
| `g_ink_kv_prep_store_lv` | `view<8x32x4xf8E4M3>` | 4 |
| `g_ink_sconv1_dyn_kv_prep_store` | `view<8x32x4xf8E4M3>` | 4 |
| `g_ink_attn_split_span_q1` | `view<8x2x8x16x8xf8E4M3>` | 22 |
| `g_ink_attn_split_span_q2` | `view<8x2x8x16x8xf8E4M3>` | 22 |
| `g_ink_attn_split_span_q4` | `view<8x2x8x16x8xf8E4M3>` | 22 |
| `g_ink_attention_flash2_far` | `view<8xf8E4M3>` | 8 |

Shape histogram (kernels / sites): `8x128` 2/32, `8x32x4` 7/36, `8x2x8x16x8` 3/66,
far's pro/nxt rows `view<8xf8E4M3>` 1/8. The writers among them (`g_ink_kv_prep_store`,
`g_ink_kv_prep_store_lv`, `g_ink_sconv1_dyn_kv_prep_store`) carry the same
`8x32x4` shape on the store side. Cross-checks: the addresser-resolved subset in
`records/kv-sites-apu-c8ab834b.json` (sha256
`45503a567c8eb09cbfeddac6eedc652afe2eeb9836b2acf53696dcc501438423`) is exactly the
7 defs with `views_on_kv_offsets` (`8x128` ×2, `8x32x4` ×5) — the remaining 6 carry
the stride inline or via the split family's own offset arithmetic; and the scan's 13
plus the addresser `g_kv_offset8` are lane 1's 14 stride-carrying definitions.
`flash2_swa` is absent from the scan by construction: `llm.loom:2446-3249` has one
`@g_gdn_slots` call, zero `@g_kv_offset8`/`@g_kv_offset` calls, zero `f8E4M3` views,
56 f16 views. Reproduction: the scan is the `kv-sites.py` enclosing-definition walk
over `kernel.def` bodies with the type regex `view<[^>]*xf8E4M3[^>]*>`; the program
sha is re-verified from the record's own `sha256` field before any count is quoted.

## Artifacts

| file | sha256 / identity |
|---|---|
| `work/verify_fp4_widen.py` | this directory; PASS over R1-R4 (exit 0), pinned to `c8ab834b…` |
| `tmp/lark/lean/Lark/NumericFormats.lean` | verifier tree, this window's commit; builds under 4.19 |
| `tmp/lark/tests/lean/NumericFormatsChecks.lean` | axiom audit above |
| `/home/austinsr/tmp/fp4-lane2/probe.loom` / `.hsaco` | `7ddb2761b099c4bd58f4f05706f2da838116cc69a7bbf577f9bcd5914bef9472` / `7903a5efecbe08de8a72b3f00c816e0e2674d8872141bdb13d599cd9aaf36a54`, gfx1151 status OK (copied to `work/`) |
| `/home/austinsr/tmp/fp4-lane2/probe2.loom` | `635f3469b72996397018af9840fdc7e7a4e059a427c0a7e78223426b6a87b112`, `channel` topology variant, status OK (copied to `work/`) |

Not done here (card-side, per lane 1 §5): the quantizer/dequant regeneration of the 13
kernels, the favourable-geometry gate pair, the L1 chain with the axis-distinguishing
fixture, and the casper `gfx12-generic` target record.
