# KV6 scale-dtype and asymmetric K/V pre-screen (campaign `kv6-scale-20261218`)

**Question.** The 6-bit candidate cell is `I6G16` with f16 scales — 896 B/plane-position
(768 B of 6-bit codes + 128 B of f16 scales), `gate_x 0.675`. Two levers were claimed to be
cheaper or better, and neither had been measured:

1. **shrink the scale sidecar**: f16 scales cost 128 B/plane-position (8 heads x 8 groups x 2 B).
   A 1-byte scale encoding (e4m3fn or e8m0) saves 64 B/pp, taking I6G16 to **832 B/pp**;
2. **split the K and V bit widths** (K7/V6, K6/V7, K7/V5, K8/V6, K6/V8) so one plane buys quality
   with the bytes the other plane does not need.

Everything here is **synthetic inference**: `claim_vocabulary = "synthetic inference (no real
captured KV arena; no card, no GPU, no measurement on hardware)"`. No card, no GPU, no
strix/casper ssh was touched. The gate is the calibrated fp8-vs-f16 anchor (0.0028), not a card
measurement.

## Provenance (read back from the record, not restated)

```
script             /home/user/projects/loom-optimized/tools/c2/kv6-scale-20261218/prescreen_scale.py
script_sha256      17055d5b491947b9162e03b1ef75f5ec65fcd019742786603fd2a2e90e6c30fc
campaign           kv6-scale-20261218
generated_utc      2026-12-18T22:25:57Z
host               austinsr-Venus-series
python / numpy     3.14.4 / 2.3.5            ml_dtypes 0.7.0
seed / pos / nqs   0x20261128 / 32768 / 512   <- the predecessor's seed and shape
n_arms             22
wall_s             687.0
selftest           158 / 158 PASS
```

Lineage: `prescreen_scale.py` is **derived from**
`tools/c2/kv6-prescreen-20261218/prescreen_bits.py` (itself a port of
`tools/c2/ablation/kv4_prescreen/prescreen_kv4.py`, docs/RESULTS.md SS48). **That file was not
edited** — the brief forbids it and it is unchanged. Corpora, `RefSim`, `error_table`, the
single-rounding quantiser rule and the gate are the inherited ones; only the scale layer, the
asymmetric arm constructor and the reporting layer are new. `--pos 32768` reproduces the
predecessor's corpora byte-for-byte (proof below).

## Exact command lines

```bash
cd /home/user/projects/loom-optimized/tools/c2/kv6-scale-20261218

python3 -m py_compile prescreen_scale.py                      # acceptance gate 1 -> OK
timeout 900  python3 prescreen_scale.py --selftest-only \
        > /home/user/projects/loom-optimized/tmp/kv6-scale-20261218/selftest.txt   # 158/158
timeout 2700 python3 prescreen_scale.py \
        > /home/user/projects/loom-optimized/tmp/kv6-scale-20261218/run32768.stdout.txt
                                                            # default --pos 32768, all 22 arms
```

Artefacts: `records/prescreen_scale.json` (465,267 B) and
`records/prescreen_scale.stdout.txt` (29,301 B, the verbatim console output above). Scratch under
`tmp/kv6-scale-20261218/`. Nothing was committed (git commit forbidden by the brief); the files
are left for the orchestrator.

## Lineage check — the inherited f16 paths reproduce the published record exactly

```
predecessor cross-check (kv6-prescreen-20261218, shared f16 arms):
  applicable=True arms=5 exact_match=True max_rel_diff=0%
  FP8         vs FP8    max_rel_diff=0%  max_abs_diff=0
  I8G32_f16   vs I8G32  max_rel_diff=0%  max_abs_diff=0
  I6G16_f16   vs I6G16  max_rel_diff=0%  max_abs_diff=0
  I6G32_f16   vs I6G32  max_rel_diff=0%  max_abs_diff=0
  I7G32_f16   vs I7G32  max_rel_diff=0%  max_abs_diff=0
```

Five of the 22 arms are the predecessor's cells; their `kl_by_corpus` agree to 0 % relative
difference with `tools/c2/kv6-prescreen-20261218/records/prescreen_bits.json`. That pins the
corpora, the seed, the sim and the quantiser: the new numbers differ from the old ones only where
the scale encoding or the K/V split differs. The same record keys are checked in the console line
(`records/prescreen_scale.stdout.txt`, last line):

```
predecessor cross-check (kv6-prescreen-20261218, shared f16 arms): applicable=True arms=5 exact_match=True max_rel_diff=0%
```

and the single-rounding rule (the code is derived from the f16 *stored* scale, never from the raw
group max) is enforced independently by the 49 `q_I{4,5,6,7,8}G{8,16,32,64,128}_*_vs_scalar_ref`
tests, each reporting `max|deq-ref|=0 max|s-ref|=0` against an independent scalar reference — e.g.
`q_I6G16_f16_vs_scalar_ref: 64x16 groups; 8 rows vs scalar ref: max|deq-ref|=0 max|s-ref|=0;
codes integer:True in[-31,31]:True err<=s/2 on unclipped:True clipped_elems=0`.

## Self-tests — 158/158 PASS

Paste (full text in `tmp/kv6-scale-20261218/selftest.txt`, also embedded in the record under
`selftest`):

```
[PASS] fwh_matches_sylvester_H8: max|fwh-H@v|=1.192e-07 (tol 1e-6)
[PASS] rotate_extent128_matches_blockwise_hadamard: 1 blocks x 128: max|rotate-H@block/sqrt(n)|=2.384e-07
[PASS] scale_f16_roundtrip_exact_vs_numpy: exact vs numpy float16 cast on 4096 values and idempotent, max|f16(x)-x|=3.902e-03
[PASS] scale_f16_overflow_saturates_to_dtype_max: d=1e9 -> stored s=65504 (dtype max 65504)
[PASS] scale_bf16_bits_match_ml_dtypes: 4096 f32 values, byte-exact vs ml_dtypes.bfloat16: 4096/4096 equal (0 mismatched)
[PASS] scale_bf16_tie_rounds_to_even: f32 0x40198000 (2.3984375) -> bf16 0x401A (RTNE picks the even pattern 0x401A = 2.40625)
[PASS] scale_bf16_max_f32_becomes_inf: f32 max -> bf16 inf (bf16 max finite 3.38953e+38)
[PASS] scale_e4m3fn_table_matches_ml_dtypes_all_256: all 256 bytes byte-identical to ml_dtypes.float8_e4m3fn; max finite 448/-448, NaN at [127, 255]
[PASS] scale_e4m3fn_specials(448,1.0,2^-9,-448,0)_and_saturate: 448~448; 1~1; 0.00195312~0.00195312; -448~-448; 0~0; encode(448)==0x7E:True; encode(1e9)==0x7E (saturating, no inf):True
[PASS] scale_e4m3fn_all_magnitudes_roundtrip: encode/decode byte-exact for all 127 finite magnitudes
[PASS] scale_e4m3fn_relative_error_bound: 200000 normal-range magnitudes [2^-6, 448]: max relative error 0.0588223 <= 1/16 = 0.0625 (3-bit mantissa, RTNE)
[PASS] scale_e4m3fn_subnormal_abs_error_bound: 50000 subnormal magnitudes: max absolute error 4.76837e-07 <= half the subnormal ulp 2^-10 = 0.000976562 (relative error there reaches 1.0, which is the format, not a bug)
[PASS] scale_e8m0_decode_is_power_of_two(E-127): decode(E)==2^(E-127) for E in 0,1,100,126,127,128,200,254; decode(0)=5.87747e-39 decode(127)=1 decode(254)=1.70141e+38
[PASS] scale_e8m0_E255_is_reserved_NaN: decode(255)=NaN (the format has no infinity); table length 256
[PASS] scale_e8m0_ceil_rule_non_powers: 1.5->E128(want 128); 3->E129(want 129); 1->E128(want 128); 0.75->E127(want 127); 31->E132(want 132); 0.6->E127(want 127)
[PASS] scale_e8m0_clamp_high_and_low: 2^200 -> 2^127 (E=254 clamp: 1.70141e+38); 2^-200 -> 2^-127 (E=0 clamp: 5.87747e-39; undershoots, so codes clip there)
[PASS] scale_e8m0_ceil_never_undershoots: 580 magnitudes (500 lognormal + exact powers of two): stored scale >= |v| in every case
[PASS] scale_e8m0_rn_rule_rounds_to_nearest_exponent: 1->E127(want 127); 2->E128(want 128); 3->E129(want 129); 0.5->E126(want 126); 1.4->E127(want 127); 2.9->E129(want 129); 0.75->E127(want 127); 1.5->E128(want 128); 0.6->E126(want 126); 5->E129(want 129); 7->E130(want 130)
[PASS] scale_e8m0_zero_group_encodes_E0: encode(0)=E0 -> 2^-127=5.87747e-39 (no zero in an exponent-only format)
[PASS] scale_rt_rejects_undefined_dtype: ValueError: undefined scale dtype 'e5m2' (implemented: f16, bf16, e4m3fn, e8m0, e8m0rn)
[PASS] q_I6G16_f16_vs_scalar_ref: 64x16 groups; 8 rows vs scalar ref: max|deq-ref|=0 max|s-ref|=0; codes integer:True in[-31,31]:True err<=s/2 on unclipped:True clipped_elems=0
[PASS] q_I6G16_e4m3fn_vs_scalar_ref: 64x16 groups; 8 rows vs scalar ref: max|deq-ref|=0 max|s-ref|=0; codes integer:True in[-31,31]:True err<=s/2 on unclipped:True clipped_elems=33
[PASS] codes_I6G63_e4m3fn_s1_all_codes_exact: stored s == 1 exactly: True; max|deq/s - k|=0 over 63 codes -M..M
[PASS] zero_block_I6G32_e8m0: all-zero group -> stored s=5.87747e-39, all codes 0, dequant finite and exactly 0 (row1 has a 1e-30 element: max|deq|=9.86076e-31)
[PASS] maxcode_I6G32_e4m3fn: 4096 groups: max|deq| == M*s for every group: True; max|code| == clip(rint(amax/s), M) on every group; groups whose top code is clipped (scale rounded down): 1304
[PASS] bytes_model_matches_the_brief: table {I6G16:896/832, I6G32:832/800, I7G32:960/928, I8G32:1088} and asymmetric combined bytes all as stated; no mismatch; q1 model check: I6G16 f16 896 B/pp -> 59.36 ms at 185.5 GB/s, 59.29 ms at 185.7 GB/s (prev campaign published 59.29 at 185.7)
selftest: 158/158 PASS
```

Coverage of the 158 (counted from the `selftest` array in the record): fwh/rotate 11; f16 scale 3;
bf16 scale 7 (byte-exact vs `ml_dtypes`, the RTNE tie pattern, f32-max -> inf, scalar==vector);
e4m3fn scale 6 (all 256 bytes vs `ml_dtypes`, the 448/1.0/2^-9/-448/0 specials, saturating encode,
the 1/16 relative bound on normal magnitudes, the absolute bound on subnormals, scalar==vector);
e8m0/e8m0rn scale 10 (decode-is-power-of-two, E=255 NaN, ceil and rn rules, 2^±200 clamps,
never-undershoots, rules-distinct, scalar==vector, zero group); dispatcher rejects any other dtype 1
(`e5m2` raises `ValueError`); quantiser vs the independent scalar reference 49 (f16 at 5 bit widths
x 5 group sizes = 25, plus 6 each for bf16/e4m3fn/e8m0/e8m0rn at bits 6,7,8 x groups 16,32); every
representable code hit exactly 55; zero block 5; max code 10; byte table vs the brief 1.

## Scale encodings implemented (the brief's list, exhaustively)

| name | B | rule | max finite | note |
|---|---|---|---|---|
| `f16` | 2 | IEEE binary16 RTNE cast | 65504 | baseline, byte-identical to the predecessor |
| `bf16` | 2 | bfloat16 (1/8/7) RTNE | 3.3895313892515355e+38 | byte-exact vs `ml_dtypes.bfloat16` |
| `e4m3fn` | 1 | E4M3fn, RTNE via midpoint bounds, saturate | 448 | 256-byte table byte-exact vs `ml_dtypes.float8_e4m3fn`; **UE4M3** is treated as the same unsigned interpretation of that format — one encoding exists |
| `e8m0` | 1 | `2^(E-127)`, `E = clamp(ceil(log2|v|)+127, 0, 254)` | 2^127 | the OCP/MX rule; never undershoots |
| `e8m0rn` | 1 | `2^(E-127)`, `E = clamp(rint(log2|v|)+127, 0, 254)` | 2^127 | the alternative rounding, named separately |
| `e5m2` | – | **not implemented** | – | not asked for; `scale_rt` raises `ValueError` and a test asserts it |

## Results — the full 22-arm table (verbatim from `records/prescreen_scale.stdout.txt`)

```
arm            K  V  grp   scale   B/pp  vs1088  q1@185.5  q1@185.7   KL_worst   wc    KL_best   bc   gate_x  <=0.8 verdict
FP8            8  8    1    none   1024   94.1%     67.84     67.76     0.0028    U     0.0028    U    1.000      -  ANCHOR
I8G32_f16      8  8   32     f16   1088  100.0%     72.08     72.00 0.000231462  Gc5 7.35052e-05    U    0.083      Y    PASS
I6G16_f16      6  6   16     f16    896   82.4%     59.36     59.29 0.00188896   Gc 0.000911216    T    0.675      Y    PASS
I6G16_bf16     6  6   16    bf16    896   82.4%     59.36     59.29 0.00189518   Gc 0.000909519    T    0.677      Y    PASS
I6G16_e4m3     6  6   16  e4m3fn    832   76.5%     55.12     55.06 0.00286506   Gc 0.00152037    U    1.023      n    FAIL
I6G16_e8m0     6  6   16    e8m0    832   76.5%     55.12     55.06 0.00477047   Gc  0.0019922    T    1.704      n    FAIL
I6G16_e8m0rn   6  6   16  e8m0rn    832   76.5%     55.12     55.06  0.0339503   Gc 0.00158793    U   12.125      n    FAIL
I6G32_f16      6  6   32     f16    832   76.5%     55.12     55.06 0.00302292  Gc5 0.00126704    U    1.080      n    FAIL
I6G32_bf16     6  6   32    bf16    832   76.5%     55.12     55.06 0.00298985  Gc5 0.00126773    U    1.068      n    FAIL
I6G32_e4m3     6  6   32  e4m3fn    800   73.5%     53.00     52.94 0.00375109  Gc5 0.00149145    U    1.340      n    FAIL
I6G32_e8m0     6  6   32    e8m0    800   73.5%     53.00     52.94 0.00696552  Gc5  0.0033982    T    2.488      n    FAIL
I6G32_e8m0rn   6  6   32  e8m0rn    800   73.5%     53.00     52.94  0.0268798   Gc 0.00140335    U    9.600      n    FAIL
I7G32_f16      7  7   32     f16    960   88.2%     63.60     63.53 0.00090931  Gc5 0.000315097    U    0.325      Y    PASS
I7G32_e4m3     7  7   32  e4m3fn    928   85.3%     61.48     61.41 0.00241077  Gc5 0.000410093    U    0.861      n    PASS
I7G32_e8m0     7  7   32    e8m0    928   85.3%     61.48     61.41  0.0016957  Gc5 0.000714042    T    0.606      Y    PASS
K7V6_G32       7  6   32     f16    896   82.4%     59.36     59.29 0.00147599   Gc 0.000598174    T    0.527      Y    PASS
K6V7_G32       6  7   32     f16    896   82.4%     59.36     59.29 0.00284254  Gc5 0.000560233    U    1.015      n    FAIL
K7V5_G32       7  5   32     f16    832   76.5%     55.12     55.06  0.0048088   Gc 0.00131595    T    1.717      n    FAIL
K8V6_G32       8  6   32     f16    960   88.2%     63.60     63.53 0.00113387   Gc 0.000287711    T    0.405      Y    PASS
K6V8_G32       6  8   32     f16    960   88.2%     63.60     63.53 0.00279554  Gc5 0.000385216    U    0.998      n    PASS
K7V6_G16       7  6   16     f16    960   88.2%     63.60     63.53 0.00103331    U 0.000268881    T    0.369      Y    PASS
K6V7_G16       6  7   16     f16    960   88.2%     63.60     63.53 0.00157976  Gc5 0.000548218    U    0.564      Y    PASS
```

`verdict` is `PASS`/`FAIL` on `kl_worst <= 0.0028` (the conservative rule inherited from SS48: the
worst of the five corpora decides the cell); `<=0.8` is the brief's stronger bar
(`gate_ratio_worst <= 0.8`). `FP8` is the anchor, never a candidate (`verdict = ANCHOR`).

## Answers to the two questions

**1. Does any 1-byte scale encoding keep 6-bit g16 under gate 0.8 — or even under 1.0?**
**No.** All three 1-byte encodings at I6G16 (832 B/pp) are worse than the 2-byte f16 cell at
896 B/pp, and none of them passes the gate at all:

| I6G16 scale | B/pp | KL_worst | worst corpus | gate_x | <=0.8 |
|---|---|---|---|---|---|
| f16 (baseline) | 896 | 0.00188896 | Gc | 0.675 | Y |
| bf16 (2 B, free swap) | 896 | 0.00189518 | Gc | 0.677 | Y |
| **e4m3fn** | 832 | 0.00286506 | Gc | **1.023** | n |
| **e8m0 (ceil)** | 832 | 0.00477047 | Gc | **1.704** | n |
| **e8m0rn** | 832 | 0.0339503 | Gc | **12.125** | n |

Why: a 6-bit code already spends its error budget on the mantissa, so the scale's own error is
*added* to a cell that has little margin. e4m3fn carries 3 mantissa bits (measured max relative
error on the scale itself 0.0588223) and pushes the cell 2.3 % over the anchor; e8m0 is
power-of-two only, so the stored scale overshoots |v| by up to 2x, which nearly doubles the cell
error; `e8m0rn` (round-to-nearest exponent, so the scale sometimes *undershoots*) is 7x worse
again — undershooting the group max clips the codes, and clipping is what the metric punishes
hardest (`q_I6G16_e4m3fn_vs_scalar_ref` reports 33 clipped elements on a 64x16 group sample, and
the same cell at f16 reports 0). No 832 B/pp cell passes the gate at all: the 832 B/pp cells
measured here are I6G16_e4m3 1.023, I6G16_e8m0 1.704, I6G16_e8m0rn 12.125, I6G32_f16 1.080,
I6G32_bf16 1.068, I6G32_e4m3 1.340, I6G32_e8m0 2.488, I6G32_e8m0rn 9.600 and K7V5_G32 1.717.

**2. Does an asymmetric K/V split beat symmetric I6G16 on bytes while passing gate <= 0.8?**
**Yes — and it is the best result of this campaign.** At **exactly the same 896 B/pp** as the
specified candidate cell:

| cell (896 B/pp) | KL_worst | worst corpus | gate_x | verdict |
|---|---|---|---|---|
| I6G16_f16 (the specified cell) | 0.00188896 | Gc | 0.675 | PASS |
| **K7V6_G32** | **0.00147599** | Gc | **0.527** | **PASS** |
| K6V7_G32 | 0.00284254 | Gc5 | 1.015 | FAIL |

Moving one bit from V to K at g32 buys a 22 % reduction in worst-corpus KL at identical bytes. The
direction is **asymmetric in the expected direction**: K needs the bits (K is scored by every query
through the softmax, so a K error moves every output), V does not — `K6V7_G32` is 1.9x worse than
`K7V6_G32` at the same bytes. The same asymmetry shows at g16 and at 960 B/pp
(`K7V6_G16` 0.369 vs `K6V7_G16` 0.564) and at 8/6 vs 6/8 (0.405 vs 0.998).

The byte-vs-quality frontier that falls out (passing cells only, cheapest first):

| B/pp | cells that pass (gate_x) | best |
|---|---|---|
| 896 | K7V6_G32 (0.527), I6G16_f16 (0.675), I6G16_bf16 (0.677) | **K7V6_G32** |
| 928 | I7G32_e8m0 (0.606) | I7G32_e8m0 |
| 960 | I7G32_f16 (0.325), K7V6_G16 (0.369), K8V6_G32 (0.405), K6V7_G16 (0.564) | I7G32_f16 |
| 1024 | FP8 (anchor, not a candidate) | – |
| 1088 | I8G32_f16 (0.083, the deployment) | – |

Cells at 928/960 that are marked PASS but not <=0.8 (I7G32_e4m3 0.861, K6V8_G32 0.998) are
excluded from the "best" column. Nothing below 896 B/pp passes: the 832 and 800 B/pp cells are
1.023-12.125 and 1.340-9.600 respectively.

## Recommendation

1. **Advance `K7/V6 G32 f16` (896 B/pp, -17.6 % vs the 1088 B/pp deployment, 59.36 ms q1 step at
   185.5 GB/s) as the 6-bit-class cell to build, alongside or instead of the specified
   `I6G16 f16`.** Same bytes, `gate_x 0.527` vs 0.675. This is a kernel-shape change (two
   different code widths and two different code unpack paths in one visit), so it costs implementation
   effort versus I6G16 — the pre-screen says the quality is better, not that it is cheaper to build.
2. **Drop the 1-byte scale sidecar (e4m3fn / e8m0) for 6-bit.** It saves 64 B/pp and costs more than
   the whole margin: 1.023 / 1.704 / 12.125 versus 0.675. The only place a 1-byte scale buys
   anything is at 7 bits, where `I7G32_e8m0` (928 B/pp, 0.606) is *closer* to the anchor than
   `I7G32_e4m3` (0.861) — a second signal that at 6-bit the cell, not the format table, is the
   binding constraint.
3. **Do not switch f16 to bf16 for its own sake**: 896 B/pp either way, and 0.675 -> 0.677 (a
   0.3 % KL increase). It matters only if some kernel path already carries bf16 scales natively.
4. If the goal is the largest byte cut that still passes the 0.8 bar with margin, the ranked
   candidates are `K7V6_G32` (896, 0.527), then `K7V6_G16` (960, 0.369), then `I7G32_e8m0`
   (928, 0.606). If the goal is only to beat the anchor cheaply at 6 bits, `I6G16_f16` remains the
   reference cell to compare any real-KV capture against.

## What this cannot say (limits)

* **Synthetic corpora, not the real KV arena.** Five synthetic corpora at POS=32768 and 512
  sampled queries; the published campaign is on the same footing, so the cells are comparable to
  each other, but the absolute KL is not a real-KV measurement and cannot be promoted past
  `synthetic inference` without the capture-and-score step the earlier campaign describes.
* **The gate is calibrated on the fp8-vs-f16 anchor (0.0028)**, and the whole ranking inherits that
  calibration. `gate_x` for a 6-bit cell is a ratio to a predicted KL, not a measured one.
* **`q1 ms` is a bandwidth model** (`bytes / 185.5 GB/s`, this brief) — the byte ratio is the wall
  ceiling, and the previous campaign's constant (185.7 GB/s) is carried alongside so the two
  campaigns' numbers are comparable. Real kernels never hit the model, and 6-bit g16 is not the
  deployed kernel.
* **Asymmetric arms assume one f16 scale format per plane**; no asymmetric cell was tested with a
  1-byte scale (the brief asks for f16 scales on asymmetric arms unless a cheaper one is explicitly
  named, and none was).
* **e8m0 was measured with both rounding rules** because the brief names one and there are two
  families; the difference between them (1.704 vs 12.125) is itself the finding — the choice of
  rounding rule is not a detail.

## Friction

See the dispatch report; the campaign-local notes are in this file. Files left uncommitted for the
orchestrator: `prescreen_scale.py`, `REPORT.md`, `records/prescreen_scale.json`,
`records/prescreen_scale.stdout.txt`.
