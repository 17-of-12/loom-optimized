# apu-kv-fp4q lane A — NOTES

FP4 KV quantizer oracle, fixtures, contract reader, selftest.
Worktree `/home/austinsr/wt/fp4q`, commit `63d9d84` (fixtures+code), docs commit follows.
Program the fixtures are stamped against: **`c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`**
(deployed APU `llm.loom`; `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`).
The fp4 variant program does not exist yet — **restamp when it lands** (reader refuses
mismatches, so a stale stamp fails loudly, never silently).

Format settled by `tools/c2/apu-kv-fp4-20261207/{REPORT,NOTES}.md`; nothing here re-derives it.

## 1. Oracle semantics (`work/fp4_quant.py`)

Pure functions, no torch, no server. Exact reference is `fractions.Fraction`; the
vectorized numpy path is cross-checked against it element-for-element (selftest P4).

| piece | semantics |
|---|---|
| grid | e2m1 magnitudes `{0, 1/2, 1, 3/2, 2, 3, 4, 6}`; codes `0x0..0x7` positive, `0x8..0xF` negative (sign transfer, the descriptor-table mechanism the certificate pins) |
| rounding | RNE onto the grid; ties take the even code (e2m1 code LSB = mantissa LSB, so "even code" is IEEE even-mantissa). `\|x\|>5` → 6; no inf exists, satfinite automatic |
| amax→scale | `k = ceil(log2(amax/6))` computed exactly, `B = 127+k` → amax lands in `[3, 6]` after quantisation. `amax == 0` → all-zero payload + `B = 0x00` |
| e8m0 | `B = 2^(B-127)`; `0x00` = zero-scale fallback marker (SDK default `zero_scale_fallback=true`, `loom/format/cxx/expressions.py:66`) — group decodes to zero; `0xFF` = NaN, **refused, fail closed** |
| f16 materialisation | device forms `(B-127+15)<<10` as f16 (apu-kv-fp4 NOTES §3): exact for `B ∈ [113, 142]`; `[103, 112]` f16-subnormal (representable, formula broken); outside `[103, 142]` not f16-representable |
| packing | little-endian nibbles: payload byte `i` = element `2i` in the LOW nibble, `2i+1` in the HIGH |
| −0 policy | three defensible readings: arithmetic codebook normalises −0→+0; harness oracle (`fp8_e4m3_encode_rne`, `apu-l1-harness-20261206/work/gen_inputs.py:174`) same; the descriptor table transfers sign. All three decode to zero. This oracle **transfers sign** (0x8 for −0.0 in a non-zero group) because the fixtures must carry both zero codes; the fallback path (amax 0) emits +0 codes only — a zero group has no sign to transfer under the "group is zero" reading |

Public surface: `e2m1_decode/e2m1_encode/e2m1_magnitude_code`,
`e8m0_value/e8m0_f16_formula_exact/e8m0_f16_representable/scale_byte_for_amax`,
`quantize_with_scale/quantize_from_amax/dequant_codes`,
`pack_little_endian_nibbles/unpack_little_endian_nibbles`,
geometry constants + `k_group_of/v_channel_of/v_scale_row_for_channel/
v_scale_offset_in_row/assemble_v_table`, numpy path `quantize_group_np/
quantize_from_amax_np/dequant_payload_np`, `tables_json()`.

## 2. Geometry and byte costs

| geometry | scales | row bytes | verdict |
|---|---|---|---|
| K favourable: `scale_group_elements=128`, `scale_topology=per_token` | 8 per position (one per (token, head), group along dims) | 520 content, **528 padded** (16-B alignment) | OK |
| V favourable: `scale_group_elements=32`, `scale_topology=channel` | 1024 per 16-position tile (one per channel), 64 B carried per row | **576** | OK |
| V wrong axis: one scale per (position, channel) | 1024 per position | **1536 = 1.5× fp8** | **REFUSED** (`contract_verdict: REFUSED_WRONG_AXIS`) |

Per-token arithmetic over the 16-plane arena (8 K + 8 V planes), from
`records/gen-summary.json` `byte_costs`:

```
fp8                16 * 1024 = 16384 B/token
favourable pair     8*520 + 8*576  =  8768 B/token   (1.87x)
K padded            8*528 + 8*576  =  8832 B/token   (1.85x)
wrong-axis pair     8*520 + 8*1536 = 16448 B/token   (1.00x — no saving)
```

The V schema strings (`K_SCHEMA`, `V_SCHEMA_TARGET`, `V_SCHEMA_PROBE2` in
`fp4_quant.py`) carry the probe2 caveat: `probe2.loom` declared
`scale_group_elements = 1` in the `channel` topology; the settled 576 B/plane
figure fixes the effective coverage at 16 elements/scale. Both spellings are
recorded; the fixtures use the settled geometry.

## 3. Fixture contract (`work/gen_fp4_fixtures.py`, `work/read_fp4_fixtures.py`)

Shape: 32 tokens at context positions 480..511 of a 512-position context,
pool 512 slots (32 blocks × 16), boundary page map (referenced blocks reversed
within their contiguous range, `gen_inputs.page_map_of` convention), origins
records 40 B each with the map origin at bytes 32..39 (i64), read exactly as
`oracle._map_origin` reads it.

Per set: `spec.json` (args + `_meta.geometry` + `_meta.program_sha256`),
`<plane>.raw` (pool rows), `origins.raw`, `info.raw`, `tiles.raw`,
`expectations.npz` (dequantised values, codes, scale tables, amaxes).
`fixtures/PROGRAM.sha256` = first line is the program sha; every spec repeats
it in `_meta`. (The brief cites "trap 19"; no trap 19 exists in either
AGENTS.md — this is `gen_inputs.py`'s `expect_sha` + `_meta.program_sha256`
convention, implemented as a named refusal.)

Payload policy, all checked by the reader, none assumed:

- **unwritten slots**: payload `0x00`, scale `0xFF` (e8m0 NaN — refused, so an
  unwritten region cannot pass as data).
- **zero codes**: (t, head 0, dims 1,2) = +0, −0 at every position → K carries
  0x0/0x8 in a non-zero group (the head carries the dim-0 spike); V channels
  1,2 are zero across all tokens → fallback channels (0x0 codes); one
  single-token −0.0 at (7, head 4, dim 9) puts a 0x8 in a non-zero V channel.
- **fallback groups**: K (0, head 1) all-zero → `0x00` scale; V tile-0
  channels 900..907 (head 7, dims 4..11) all-zero across the 16 tokens.
- **amax model**: `amax(t) = 3·2^h(t)`, `h ~ U(−1.5, 1.5)`, 32 distinct levels,
  spread 5.66× — post-normalisation-like (the deployed writer normalises per
  head), every position's amax distinct (the axis-distinguishing property,
  apu-kv-fp4 NOTES §5), every e8m0 byte inside the f16-exact range. A dim-0
  spike of exactly ±amax(t) per head makes each group's amax exactly amax(t),
  so the scale byte is exactly `scale_byte_for_amax(amax(t))` — checked, not
  assumed.
- **boundary/max-slot**: the last written slot (511) ends exactly on the
  plane's last byte; the reader's BOUNDS check refuses any other arrangement.

Reader refusals (named, fail closed): `PROGRAM_SHA`, `STRIDE`, `PAGE_MAP`,
`BOUNDS`, `POISON`, `FALLBACK`, `ZERO_CODES`, `DECODE`, plus the wrong-axis
contract verdict (non-zero exit unless `--expect-refusal`). FALLBACK is checked
per group/channel/element, not per row — a V row's 64-B scale slice covers 64
channels while the payload covers 1024 elements; a row-level check both misses
violations and false-positives on legal rows (this was a real defect the first
reader draft had; see §6).

## 4. Measured error (fixture, `records/gen-summary.json`)

Element-wise relative error vs the exact input (32,768 elements per set):

| set | mean rel | p95 | max | >0.5 | exact |
|---|---|---|---|---|---|
| K favourable (per-token g128) | 0.1708 | 1.0 | 1.0 | 2617 (8.0%) | 321 |
| V favourable (per-channel g32) | 0.2860 | 1.0 | 1.0 | 6398 (19.5%) | 321 |
| V wrong-axis, own scale | 0.0875 | 0.184 | 0.200 | 0 | 321 |

V per-channel L1 (the reduction-relevant statistic, per 16-position tile):

| tile | median | p95 | max | >0.5 |
|---|---|---|---|---|
| 0 | 0.1240 | 0.1869 | 0.2701 | 0 / 1024 |
| 1 | 0.1281 | 0.1848 | 0.2804 | 0 / 1024 |

Scale bytes: K `{0x7d, 0x7e, 0x7f, 0x80}` (4 levels — the 32 amax levels fold
into 4 e8m0 bytes), V `{0x7e, 0x7f, 0x80}`, wrong-axis `[112, 128]`.

The element-wise mean for V favourable (0.286) overstates the geometry's cost:
it amplifies inter-token amplitude differences inside the tile, which the PV
reduction averages out — the per-channel L1 (0.124/0.128, zero channels over
0.5) is the number the attention kernel actually sees. The wrong-axis set's
element-wise mean (0.0875) is the best of the three — which is exactly why the
refusal has to be a byte-cost refusal, not an error refusal (§5).

## 5. The wrong-axis cost is a number (`records/gen-summary.json`)

Three measurements, all on this fixture:

1. **Byte cost**: 1536 B/plane vs 576 favourable = 2.67×; the 8K+8V pair costs
   16,448 B/token vs fp8's 16,384 — the wrong axis saves **nothing** (−66 B,
   i.e. +0.4% over fp8). A wrong-axis deployment buys 1.5× the fp8 plane for V
   and loses the entire KV saving.
2. **Shared-scale collapse**: the PV MMA applies ONE scale per channel per
   tile; on a wrong-axis (per-element-scale) payload the only never-saturating
   choice is `S_c = max_t s[t,c]`. Decoding that way: per-channel L1 median
   **2.23 / 2.20**, with 1014 / 1022 of 1024 channels over 0.5 — vs median
   0.124/0.128 and 0/1024 for the favourable geometry. The wrong-axis payload
   cannot be read with a shared scale at all.
3. **K geometry applied to V** (K's per-(token,head) table read with one scale
   per channel across the tile): per-channel L1 median **1.65 / 1.41**,
   1014 / 1022 channels over 0.5. Same collapse, different wrong table.

The fixtures refuse the wrong axis by contract (`contract_verdict:
REFUSED_WRONG_AXIS` in `v_wrongaxis/spec.json`; reader exits non-zero without
`--expect-refusal`), and the set is kept so the refusal is exercised and the
cost above is reproducible.

## 6. What did not work (with the number that killed it)

- **2^29 amax spread** (28+ distinct power-of-two levels inside the f16-exact
  scale range, forced to exercise every scale byte): rejected before commit —
  it destroyed the favourable V geometry element-wise (mean rel error 0.84) for
  a reason unrelated to the geometry, conflating fixture stress with geometry
  cost. Replaced by the 5.66× post-normalisation-like spread above.
- **Row-level FALLBACK check**: the first reader draft checked "any 0x00 scale
  with any non-zero payload byte" per row — false-positived on every legal V
  row (a 64-channel scale slice vs a 1024-element payload) and missed
  nothing; replaced by per-group/channel/element checks. Caught by running the
  reader against the fixtures: `REFUSE FALLBACK: v_channel: slot 480 ...`.
- **Per-slot zero-code check**: required both zero codes in every written V
  slot; only token 7's slot carries a non-fallback 0x8, so it refused legal
  fixtures. The requirement is fixture-level ("codes must be in the fixture"),
  so the check is per-set.
- **N6 control offset bug**: flipped payload byte `PAYLOAD_BYTES + 64` = row
  offset 576 — past the 528-B row, into the next row's data; the reader caught
  it as DECODE, not FALLBACK. Payload starts at row offset 0; the scale block
  starts at 512. Control now self-verifies the byte it flips.
- **`quantize_with_scale` round-trip via `tables_json`**: first draft encoded
  the raw value instead of `value / scale` first — 90/128 rows inexact. Fixed;
  −0 needed signed floats through the table (Fraction cannot carry −0).

## 7. Open items for lanes B / C

- **Restamp** `fixtures/PROGRAM.sha256` + every `_meta.program_sha256` when the
  fp4 variant program lands; the reader refuses the old stamp until then (by
  design). The stamp comment in the generator says the same.
- **Arena addressing must use the padded stride** (K 528, not 520): the
  reader's STRIDE check enforces `pool * row_padded`; a writer that strides 520
  will be refused, correctly.
- **Device-side verification** (lane B/C): this lane proves the oracle and the
  fixture contract only. Nothing here has run on a card or under the emulator;
  the widening certificate (`apu-kv-fp4` REPORT) covers the fp8→fp4 reader
  shape, not these fixtures.
- **e8m0 byte range**: fixture scale bytes sit in `[112, 128]`; bytes outside
  `[103, 142]` are not f16-representable and outside `[113, 142]` the
  materialisation formula is not exact — a real model's amaxes must stay
  inside, or the kernel needs the subnormal path.
- The wrong-axis set's `dequantized_own_scale` expectation is kept so a future
  "but the error is better" argument can be refuted with the byte arithmetic in
  §5.1 instead of re-measured.