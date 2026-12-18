# kv6-unpack-proto-20261218 — 6-bit g16 KV bit-plane pack/unpack micro-prototype

Date: 2026-12-18. Host: venus (no card, no emulator on strix/casper). Target: gfx1151.
Verdict vocabulary per AGENTS §7; every number below has an artifact path.

## 1. What was asked

Build and run a card-free gfx1151 Loom micro-prototype for the 6-bit g16 KV
bit-plane format, with an independent oracle and compile/emulator evidence.

Format (per group of 16 dims, 12 bytes, 4-byte aligned at `g*12`; head dim 128
= 8 groups, head stride 96 B, plane-position stride 768 B):

- bytes 0..7 = low4 nibbles: byte i low nibble = code i, high nibble = code i+8.
- bytes 8..11 = high2 bits: byte j bits[1:0]=code j, bits[3:2]=code j+4,
  bits[5:4]=code j+8, bits[7:6]=code j+12 (little-endian).
- decode: `u = low4 | (high2 << 4)`, `u in 0..63`, `value = (u - 32) * d`,
  `d = f16(amax/31)` per group; offset-binary (code 32 = zero), q in [-31,31].

## 2. What was built (files, hashes)

Campaign dir `/home/user/projects/loom-optimized/tools/c2/kv6-unpack-proto-20261218/`,
scratch `/home/user/projects/loom-optimized/tmp/kv6-unpack-proto-20261218/`.

| file | sha256 (full) | what |
|---|---|---|
| `kv6_proto.loom` | `2548caac940487a45707ca66437211eff022b72db7559eef3c3b8b961b6257a1` | 4 kernels: `g_kv6_decode`, `g_kv6_decode_block32`, `g_kv6_pack`, `g_kv8_decode` |
| `kv6_debug.loom` | `217d9ac712735f680703ed21a143a36e45d586835421b5b99946bea44b8d05e5` | single-group debug kernel dumping every intermediate |
| `kv6_micro.loom` | `4ec1e89b13e9c35bef3aded1fca30a87b98f0ab121011137afd5f0b1a866bb95` | 3 micro-probes that isolated the mask bug |
| `ops_probe.loom` | `edf9509362b096741a40db348e28f2dee6affeab93728d8e6714630e19159f4f` | 18 op-availability probe roots |
| `oracle.py` | `2b1272f251dc7afe85528a70b1191d1806c55f78cce3c5c72205be2b105c8474` | independent Python oracle: layout pack/unpack, quantize, expected outputs, spec writer, checker |
| `drive.sh` | `61d466a7036aa1ad5549e498165252e0da5004440a44c789842ec859049f248f` | case driver: gen -> bridge -> check, exit 0 iff every case gave its expected verdict |

HSACOs (gfx1151, SDK 0.3.0 `loom-compile`, first 16 hex of sha256):
`g_kv6_decode` `f52095dac729ccb4`, `g_kv6_decode_block32` `b3883a91ddd1a7ee`,
`g_kv6_pack` `d3ddc0182a5c3947`, `g_kv8_decode` `940629f3eea3f68c`.
Static resources (compile reports, `proto/*.report.json`): decode 25 VGPR /
16 SGPR, block32 44/20, pack 63/18, kv8 24/18; all 100% occupancy, limiting
resource max_waves, no spills.

## 3. Op-availability probes (compile evidence)

18 roots in `ops_probe.loom`; 17 compile for gfx1151, 1 fails:

- **PASS**: `vector.concat/interleave/deinterleave` (i8/i32, incl. 4-way variadic),
  `vector.from_elements` (i8, i32), `vector.bitcast` (i32<->i8 both widths),
  i8 arith (`addi/subi/andi/ori/shli/shrui`), `uitofp/sitofp i8->f32`,
  `roundevenf`, `minimumf`, `reduce<maxnumf>`, `shuffle` (i8 rotate), f16 scale
  path (`view.load f16`, `extf`, `splat`, `mulf`, `fptrunc`).
- **FAIL**: `probe_table_lookup` — `error [TARGET/001]: target
  '__loom_target_context_0_0' export 'probe_table_lookup' ... has no target-low
  contract for 'scalar.poison'` (`probes/probe_table_lookup.compile.log`).
  A gather/table-lookup on a `scalar.poison`-typed index has no gfx1151 target-low
  contract in 0.3.0. Not needed for this design (the format uses pure arithmetic
  unpack); recorded as a finding for any future LUT-based decode.

## 4. Emulator results (all `tested` on the rocjitsu gfx1151 bridge)

Harness: `PRESET=gfx1151 HARNESS=/home/austinsr/rocjitsu-venus/guest/harness-gfx1151`,
`run_bridge.sh`, device `AMD Radeon Graphics arch=gfx1151 cus=16 wave=32`.
Full-suite log: `tmp/kv6-unpack-proto-20261218/suite-final.log`, drive rc=0.
Shape: 2048 groups (heads 8 x positions 32 x 8 groups), grid [8,32,1] block [8,1,1]
(block32: [8,1,1] with block_x=4).

| case | kernel | verdict | evidence |
|---|---|---|---|
| decode | `g_kv6_decode` | **PASS** bit-exact | 32768 f32 values, 0/2048 groups mismatched |
| block32 | `g_kv6_decode_block32` | **PASS** bit-exact | 32768 f32 values, 0/2048 groups mismatched |
| kv8 (int8 control) | `g_kv8_decode` | **PASS** bit-exact | 32768 f32 values, 0/2048 groups mismatched |
| pack | `g_kv6_pack` | **PASS** bit-exact | udbg 32768 codes 0 bad; scales 2048 f16 0 bad; packed 24576 B 0 bytes bad |
| pack_tie | `g_kv6_pack` | **PASS** | 128 codes 0 bad; rounding-mode probe below |
| neg_nibbleswap | decode on corrupted input | **FAIL as designed** | 1856/2048 groups mismatched |
| neg_byteflip | decode on corrupted input | **FAIL as designed** | 1/2048 groups mismatched (1 value) |
| neg_layoutswap | decode on wrong layout | **FAIL as designed** | 2045/2048 groups mismatched |

Negative controls prove the oracle is not blind: swapping the two nibbles of
every low4 byte, flipping one byte, or storing the high2 plane first each produce
large mismatches under the unchanged decode kernel.

**Rounding mode** (`pack_tie` group 0, `run-pack_tie/udbg.raw`): v/s in
{+-0.5, +-2.5, +-1.5, +-3.5, ...} gives codes `32,32,34,30` — round-half-to-even
(0,2,-2,-2 in q-space); round-half-away would give `33,31,35,29`. So
`vector.roundevenf` on gfx1151 is RNE, matching the oracle's `np.rint`.

## 5. Bugs found and fixed during the run (all ours, none in the compiler)

1. **Mask constant typo (kernel)**: `vector.splati 50462976` is `0x03020100`,
   not `0x03030303` (correct decimal `50529027`). Symptom: high2 plane decoded
   as `c&3` / `c&2` lane patterns. Isolated by `kv6_debug.loom` (raw words load
   correctly, low4 chain correct, high2 chain wrong) + `kv6_micro.loom`
   (`probe_mask_splat` reproduced `word & 0x03020100` exactly;
   `probe_bitcast_1xi32` and `probe_concat4_i8` passed, clearing bitcast/concat).
   Fixed in `kv6_proto.loom` + `kv6_debug.loom`.
2. **Wrong bits in pack high2 assembly (kernel)**: `t = u & 3` instead of
   `t = (u >> 4) & 3`. Symptom: low4 plane perfect (0 bad bytes in 16384),
   high2 plane bad in 2044/2048 groups; all-zero for u=32 groups. Fixed.
3. **Oracle signed-zero scale (oracle)**: zero-scale groups: kernel derives
   `+0.0` from `amax >= 0`; oracle expected the input `-0.0` (366 "bad" scales),
   and the tie path divided by `±0.0` producing NaN codes. Fixed: expect `+0.0`,
   zero-scale special-case in both pack paths.
4. **Oracle case-dict gaps (oracle)**: `kv8` missing from the hsaco/kernel dicts
   in `gen` (KeyError). Fixed.

## 6. What this proves / what it does not

- **tested** (scope: gfx1151 emulator, this fixture set, artifact hashes above):
  the 12-byte g16 layout decodes bit-exactly through the arithmetic unpack
  (both per-group and 4-groups-per-wave shapes); the quantize+pack path
  reproduces the oracle's codes, f16 scales and packed bytes bit-exactly,
  including zero/subnormal/large edge scales; `roundevenf` is RNE on gfx1151.
- **not proved**: anything on real silicon (emulator only, no card per task
  boundary); performance (the emulator gives no cycles); the full 768 B
  plane-position stride under a real multi-head launch (the prototype uses a
  flat group index; the stride arithmetic is `g*12` within a 96 B head, which
  the layout constant encodes, but no production-shaped launch was run);
  equivalence to the deployed int8 KV program's numerics (the kv8 control is a
  layout control, not a semantic equivalence claim).

## 7. Reproduce

```bash
cd /home/user/projects/loom-optimized/tools/c2/kv6-unpack-proto-20261218
# compile (one root at a time):
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile kv6_proto.loom --target=amdgpu:gfx1151 \
  --format=amdgpu-hsaco --root=@g_kv6_decode --output=$SCRATCH/proto/g_kv6_decode.hsaco \
  --compile-report=details --compile-report-output=$SCRATCH/proto/g_kv6_decode.report.json
# run the suite (all 8 cases; rc=0 iff every case gave its expected verdict):
bash drive.sh
```

## Friction

Unclear directions: none — the layout spec in the task was complete and matched
the oracle once the two kernel-side bit bugs were fixed.
Surprising defaults: `vector.splati` takes a plain decimal literal with no
hex form, so a hand-converted mask constant (`0x03030303` -> `50462976` vs
`50529027`) compiles clean and misbehaves silently; only an executed probe
catches it. The emulator reports `wave=32` for gfx1151 while the deployed
APU program is authored for wave64 semantics — fine for arithmetic unpack,
worth stating before any LDS-shape work.
Missing tooling: no Loom-level unit-test runner that executes a kernel against
a Python-computed expected buffer in one step; `drive.sh` here is that glue
(oracle.py gen/spec/check + run_bridge.sh), and the same glue would serve the
int8 KV program's kernels.