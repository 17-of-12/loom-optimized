# kv6-prescreen-20261218 — CARD-FREE KV bit-width / scale-granularity offline pre-screen (venus)

Date 2026-12-18. Host `austinsr-Venus-series` only. Writes confined to
`tools/c2/kv6-prescreen-20261218/` and scratch `tmp/kv6-prescreen-20261218/`;
no card, no GPU, no service, no strix/casper contact, no git commit, no edits
outside those two directories. Existing files used read-only
(`tools/c2/ablation/kv4_prescreen/prescreen_kv4.py`, `docs/RESULTS.md` §48,
`tools/c2/apu-profile-deep-20261218/analysis/decode_dispatches.csv`).

## Question

The deployed APU KV cache is int8 symmetric, one f16 scale per 32-dim block per
(plane, position, head) → 1,024 B codes + 64 B scales = **1,088 B per
plane-position**, and q1 attention is at the measured hot-bandwidth ceiling
(13.37 GB per 4-row decode step at ~185.7 GB/s ≈ 72 ms; 47.6 % of the profiled
decode window). §48 answered 4-bit: **NO**, by 3–300×. This campaign asks the
in-between question: does a **7/6/5-bit** symmetric grouped-scale code (and/or
a coarser 8-bit scale granule, and/or a Walsh-Hadamard rotation) pass the same
calibrated gate **with margin**, and what is the minimum viable bit-width?

Per the task brief, §48's exact cells were not re-run for their own sake: the
four §48 arms (FP8, P0, E1, P0H32, P0H128) are kept **as the port's regression
check**, and their published values are re-derived from the same seed.

## Artifacts

| file | role |
|---|---|
| `prescreen_bits.py` | port of the frozen §48 script, generalised to symmetric N-bit codes (sha256 recorded in the JSON `meta`) |
| `records/prescreen_bits.json` | the run record: self-tests, per-corpus error tables (per plane / per head / per position bucket / worst element), σ_out, ratios, KL_pred, verdicts, published cross-check |
| `records/prescreen_bits.stdout.txt` | exact console output of the recorded run |
| `tmp/kv6-prescreen-20261218/prescreen_bits.run1.stdout.txt` (+ `.json`) | scratch: the first run of the same script, kept after a cross-check-table fix (see Friction) |

## Command

```
cd /home/user/projects/loom-optimized/tools/c2/kv6-prescreen-20261218
python3 -m py_compile prescreen_bits.py                                  # OK
python3 prescreen_bits.py --selftest-only                                # selftest: 50/50 PASS
python3 -u prescreen_bits.py --pos 32768 --reps all \
    > records/prescreen_bits.stdout.txt 2>&1                             # wall 2809.9 s
```

Record: `records/prescreen_bits.json`, `script_sha256 =
7dd7b29bb93bbfc790fe6274aa2eab593283a7138df3ecc3e2f0bdf8fb99ecdd`,
`generated_utc = 2026-12-18T19:46:36Z`, python 3.14.4 / numpy 2.3.5, host
`austinsr-Venus-series`. The full console output (self-tests + both tables +
cross-check line) is `records/prescreen_bits.stdout.txt`.

## Port verification (this script vs the frozen §48 artifact)

* Corpora are byte-identical to §48: same seed `0x20261128`, same draw order
  (query set first, then U, G, Gc, Gc5, T), same `POS = 32768`.
  Verified numerically, not by inspection — `records/prescreen_bits.json` →
  `published_crosscheck` (5/32768-shape cells):

| §48 published | computed here | max Δ over the 5 corpora |
|---|---|---|
| FP8 rms_abs U 0.0136 / G 0.0265 / Gc 0.0349 / Gc5 0.0727 / T 0.0323 | 0.0136405 / 0.0265414 / 0.0348695 / 0.0726669 / 0.0323051 | 0.2916 % |
| P0 KL U 9.28 / G 0.835 / Gc 2.09 / Gc5 0.0312 / T 0.0572 | 9.280111 / 0.835297 / 2.09143 / 0.0311799 / 0.0571872 | 0.0684 % |
| P0 rms_abs U 0.0405 / G 0.0937 / Gc 0.1624 / Gc5 0.4077 / T 0.1651 | 0.0404942 / 0.0936713 / 0.162348 / 0.407605 / 0.164915 | 0.0227 % |
| E1 KL U 9.36 / G 0.835 / Gc 2.10 / Gc5 0.0346 / T 0.0543 | 9.35774 / 0.834885 / 2.10064 / 0.0345859 / 0.0543154 | 0.0408 % |
| E2 KL U 15.17 / G 2.26 / Gc 3.68 / Gc5 0.0266 / T 0.0870 | 15.1717 / 2.25813 / 3.68096 / 0.0265484 / 0.0870361 | 0.1942 % |
| P0H32 KL U 3.58 / G 0.853 / Gc 0.350 / Gc5 0.0090 / T 0.0285 | 3.57704 / 0.852985 / 0.34988 / 0.00901408 / 0.0284802 | 0.1565 % |
| P0H128 KL U 3.48 / G 0.857 / Gc 0.345 / Gc5 0.0104 / T 0.0301 | 3.48161 / 0.85727 / 0.344519 / 0.0103684 / 0.0300668 | 0.3034 % |

  35 cells, `max_rel_diff = 0.3034 %` — the published rounding (3–4 significant
  figures), not a code difference. One genuine port difference is documented in
  the header: generic symmetric arms derive the code from the **stored f16
  scale** (single rounding), while p40 quantises with the unrounded divisor and
  stores `f16(d)` — ≤1 ulp of the scale, immaterial at 4 bits. The
  P0/E1/P0H32/P0H128 arms use the §48 code path unchanged.

## Self-tests (`--selftest-only`, 50/50 PASS)

FWH vs explicitly built Sylvester matrices (n = 8/32/64/128), orthonormality
`‖Hx‖ = ‖x‖`, self-inverse `H(Hx) = x`, blockwise equality for the head-dim
rotation path; f16 round-trip exact/idempotent; e4m3fn specials (448, 1.0,
2⁻⁹, −448, 0) and all 127 magnitudes round-trip byte-exact; per (N, group)
cell the generic quantiser matches an independent scalar reference exactly
(`row0 diff = 0`), codes stay inside `±(2^(N-1)-1)` over 6.4 M elements per
bit-width with the error bound `|deq − v| ≤ s/2·(1+2⁻¹⁰)`, and all codes
−M…M are hit exactly; p40 group vs hand calculation (code 0 ↔ +a, code 15 ↔
−7/8 a — §48 finding 4).

One real bug was found and fixed by these tests before the recorded run:
`rotate()` applied the FWH to the wrong axis of the reshaped 5-D view, so an
H128 rotation was a no-op and an H32 rotation was an FWH over 4 elements. The
blockwise-Hadamard test caught it; the fix is in `prescreen_bits.py:188-195`.

## Result — matrix (31 arms × 5 corpora, pos 32768, seed 0x20261128)

`B/pp` = bytes per plane-position (1,024 elements + f16 scales); `vs1088` = vs
the deployed int8-g32 layout; `q1_ms` = the same step's time rescaled at the
measured 185.7 GB/s (inference, not a card run); `KL_worst`/`KL_best` over the
5-corpus family; `gate_x` = KL_worst / 0.00280; verdict is conservative (any
corpus above the gate rejects the candidate).

| rep | bits | grp | rot | B/pp | vs 1,088 | q1 ms | KL_worst | worst corpus | KL_best | best corpus | gate_x | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| FP8 | 8 | 1 | – | 1024 | 94.1 % | 67.76 | 0.0028 | U | 0.0028 | U | 1.000 | ANCHOR (§48 arm) |
| P0 | 4 | 32 | – | 576 | 52.9 % | 38.12 | 9.28011 | U | 0.0311799 | Gc5 | 3314.325 | FAIL (§48 arm) |
| P0H32 | 4 | 32 | 32 | 576 | 52.9 % | 38.12 | 3.57704 | U | 0.00901408 | Gc5 | 1277.515 | FAIL (§48 arm) |
| P0H128 | 4 | 32 | 128 | 576 | 52.9 % | 38.12 | 3.48161 | U | 0.0103684 | Gc5 | 1243.432 | FAIL (§48 arm) |
| E1 | 4 | 32 | – | 576 | 52.9 % | 38.12 | 9.35774 | U | 0.0345859 | Gc5 | 3342.048 | FAIL (§48 arm) |
| E2 | 4 | 16 | – | 640 | 58.8 % | 42.35 | 15.1717 | U | 0.0265484 | Gc5 | 5418.473 | FAIL (§48 arm) |
| I8G8 | 8 | 8 | – | 1280 | 117.6 % | 84.70 | 7.06124e-05 | Gc | 2.16439e-05 | T | 0.025 | PASS |
| I8G16 | 8 | 16 | – | 1152 | 105.9 % | 76.23 | 0.000127063 | Gc5 | 5.32308e-05 | T | 0.045 | PASS |
| I8G32 | 8 | 32 | – | 1088 | 100.0 % | 72.00 | 0.000231462 | Gc5 | 7.35052e-05 | U | 0.083 | PASS (deployed layout) |
| I8G64 | 8 | 64 | – | 1056 | 97.1 % | 69.88 | 0.000388716 | Gc5 | 7.14311e-05 | U | 0.139 | PASS |
| I8G128 | 8 | 128 | – | 1040 | 95.6 % | 68.82 | 0.000526762 | Gc5 | 8.8098e-05 | U | 0.188 | PASS |
| I8G32H32 | 8 | 32 | 32 | 1088 | 100.0 % | 72.00 | 0.00016811 | U | 1.69444e-05 | T | 0.060 | PASS |
| I8G32H128 | 8 | 32 | 128 | 1088 | 100.0 % | 72.00 | 0.000145962 | U | 2.46097e-05 | T | 0.052 | PASS |
| I7G16 | 7 | 16 | – | 1024 | 94.1 % | 67.76 | 0.000454881 | Gc | 0.000169316 | T | 0.162 | PASS |
| I7G32 | 7 | 32 | – | 960 | 88.2 % | 63.53 | 0.00090931 | Gc5 | 0.000315097 | U | 0.325 | PASS |
| I7G64 | 7 | 64 | – | 928 | 85.3 % | 61.41 | 0.0013368 | Gc5 | 0.000324001 | U | 0.477 | PASS |
| I7G32H128 | 7 | 32 | 128 | 960 | 88.2 % | 63.53 | 0.000678288 | U | 0.000129154 | T | 0.242 | PASS |
| I6G8 | 6 | 8 | – | 1024 | 94.1 % | 67.76 | 0.00118644 | Gc | 0.000315465 | T | 0.424 | PASS |
| I6G16 | 6 | 16 | – | 896 | 82.4 % | 59.29 | 0.00188896 | Gc | 0.000911216 | T | 0.675 | PASS |
| I6G32 | 6 | 32 | – | 832 | 76.5 % | 55.06 | 0.00302292 | Gc5 | 0.00126704 | U | 1.080 | FAIL |
| I6G64 | 6 | 64 | – | 800 | 73.5 % | 52.94 | 0.0051075 | Gc5 | 0.00139316 | U | 1.824 | FAIL |
| I6G128 | 6 | 128 | – | 784 | 72.1 % | 51.88 | 0.00810062 | Gc5 | 0.00142711 | U | 2.893 | FAIL |
| I6G32H32 | 6 | 32 | 32 | 832 | 76.5 % | 55.06 | 0.00286888 | U | 0.000336773 | T | 1.025 | FAIL |
| I6G32H128 | 6 | 32 | 128 | 832 | 76.5 % | 55.06 | 0.00261544 | U | 0.000517879 | T | 0.934 | PASS |
| I6G16H32 | 6 | 16 | 32 | 896 | 82.4 % | 59.29 | 0.00201976 | U | 0.000295087 | T | 0.721 | PASS |
| I5G16 | 5 | 16 | – | 768 | 70.6 % | 50.82 | 0.00821334 | Gc | 0.00294622 | T | 2.933 | FAIL |
| I5G32 | 5 | 32 | – | 704 | 64.7 % | 46.59 | 0.0125611 | Gc | 0.00491901 | T | 4.486 | FAIL |
| I5G64 | 5 | 64 | – | 672 | 61.8 % | 44.47 | 0.018449 | Gc5 | 0.00640283 | U | 6.589 | FAIL |
| I5G32H32 | 5 | 32 | 32 | 704 | 64.7 % | 46.59 | 0.0120789 | U | 0.00134236 | T | 4.314 | FAIL |
| I5G32H128 | 5 | 32 | 128 | 704 | 64.7 % | 46.59 | 0.0111842 | U | 0.00142986 | T | 3.994 | FAIL |
| I4G32 | 4 | 32 | – | 576 | 52.9 % | 38.12 | 0.0591062 | Gc | 0.0275687 | U | 21.109 | FAIL |

Per-corpus columns are in the JSON; the console copy is in
`records/prescreen_bits.stdout.txt`.

## Verdicts per bit-width / granule

* **8-bit** — the deployed control reproduces with KL 7.35e-05…2.31e-04
  (gate ratio 0.083, 12× margin) — i.e. the script agrees with the expected
  "int8-with-scales is far below the fp8-calibrated gate" behaviour, which is
  the correct direction for the control (an 8-bit fixed-point code has ~6×
  smaller per-element error than e4m3, so KL ≈ 0.0028·(σ/σ_fp8)² ≈ 0.083·gate).
  **Coarser 8-bit granules cost most of the error and save almost no bytes**:
  g64 → 1,056 B (−3 %) for 1.7× the error, g128 → 1,040 B (−4 %) for 2.3×;
  finer g8/g16 cost *more* bytes (1,280 / 1,152 B). Rotation at 8 bits is a
  small win (I8G32H128 0.052 vs 0.083) but changes no byte count. Not a
  byte lever.
* **7-bit** — **PASS at every granule tested** (g16 0.162, g32 0.325, g64
  0.477; g32+H128 0.242). Best byte-saving-with-margin: **7-bit g64 = 928 B
  (−14.8 %, gate 0.477)** and **7-bit g32 = 960 B (−11.8 %, gate 0.325)**.
  7-bit is the highest-bit-width answer to the task's question and it is a
  clean pass on all five corpora.
* **6-bit** — **marginal / fails as specified**. 6-bit g32 = 832 B gives gate
  ratio **1.080 (KL 3.02e-03 vs gate 2.80e-03)** → FAIL under the conservative
  rule (worst corpus Gc5). It can be pulled under the gate only by paying
  bytes back elsewhere: g16 (896 B, 0.675), g8 (1,024 B, 0.424) or g32+H128
  (832 B, 0.934 — 7 % margin, no byte margin over the g32 layout). Coarser
  granules get worse (g64 1.824, g128 2.893). So 6-bit has *no comfortable
  cell*: the best 6-bit candidate still needs a >5 % margin argument before
  anyone spends kernel work on it.
* **5-bit** — **FAIL at every granule** (best 2.93× at g16; g32 4.486×;
  g32+H128 3.994×). No path to the gate.
* **4-bit** — §48's NO is reproduced **and separated**: P0 (p40 packer,
  asymmetric grid) is 3,314× while a *symmetric* 4-bit grid at the same group
  size is 21.1× — same 576 B, same corpora, similar per-element error
  (rms_abs 0.0405 vs 0.0394 on U) but σ_out 18× smaller (5.61e-03 vs 3.06e-04).
  The difference is exactly §48 finding 4: p40's grid carries a positive DC
  bias that survives softmax averaging, and the KL ratio amplifies it far
  beyond the elementwise-error ratio. The verdict stands (4-bit NO), but the
  honest 4-bit number for a *symmetric* KV packer is 21×, not 3,314×.
* **Minimum viable bit-width: 7-bit.** With margin ≥3× on every corpus
  (g32 → 960 B/plane-position, −11.8 % bytes, q1 72 → 63.53 ms at the measured
  rate). 6-bit only reaches the gate by burning the byte saving back (g16,
  896 B) or by a 7 % margin (g32+H128).

## Q1 time (task item 4 — inference, not a card claim)

At the measured 185.7 GB/s and the given 13.37 GB per 4-row decode step,
q1 time scales with bytes/plane-position (the step reads 13,369,065,472 B =
8 × 4 × 191,996 tokens × 2,176 B/token-pair, consistent with 1,088 B/plane):

| layout | B/pp | q1 step | Δ |
|---|---|---|---|
| 1,088 B int8 g32 (deployed) | 1,088 | 71.99 ms | — |
| 6-bit g32 | 832 | 55.06 ms | −16.94 ms (−23.5 %) |
| 6-bit g16 | 896 | 59.29 ms | −12.71 ms |
| 7-bit g32 | 960 | 63.53 ms | −8.46 ms (−11.8 %) |

**No card speedup is claimed.** q1 is bandwidth-bound, so the byte ratio is
the ceiling of the effect; whether the kernel realises it (packing 4 codes per
3 bytes at 6/7-bit granularity changes the load path) is a card question, and
the KV byte change also has to be re-checked against the packer/writer cost.

## Caveat (claim vocabulary)

Everything in the table is **inferred** from a synthetic 5-corpus family through
the §48 ratio method; the only **measured** numbers are (a) the fp8-vs-f16
anchor KL 0.0028 that the whole scale rests on, and (b) the profile-derived q1
bytes/bandwidth (1,357.06 ms over 176 `g_ink_attn_split_span_q1` dispatches,
47.62 % of the profiled decode window, from
`tools/c2/apu-profile-deep-20261218/analysis/decode_dispatches.csv`). There is
still **no real captured KV arena**, so a 7-bit (or any) KV format needs a
real-KV card quality gate — capture or reconstruct real K/V, rerun the KL arm
pair against f16/fp8, and check generation quality — before adoption. The
gate's own p99/max thresholds (0.0413 / 0.0813) are reported in the JSON; only
the mean gate is used for the verdict, as in §48.

## Friction

1. `docs/RESULTS.md` §48 claims "self-tests in-script", but the frozen
   `prescreen_kv4.py` contains **no** self-test code. The tests had to be
   written from the description (and immediately found the `rotate()` axis bug).
2. `tools/c2/ablation/kv4_prescreen/prescreen_kv4.json` — the artifact §48
   cites and the port's natural regression source — **does not exist**; only the
   `.py` is there. Verification had to be done against the prose table
   (3–4 significant figures) instead of the JSON.
3. §48's published table prints a single per-element error figure per corpus
   while the script emits pooled / K / V. Verified against pooled == K == V to
   4 decimals for FP8, but the field mapping has to be guessed; recorded in the
   JSON as `matched_field`.
4. The task brief's "72 ms of a 116 ms steady step" and the profile CSV don't
   multiply out to the same step count (13.37 GB ÷ 185.7 GB/s = 71.99 ms, but
   13,369,065,472 B / 2,176 B per pair gives 6.14 M positions = 8 layers × 4
   rows × 191,996 tokens). Not resolvable without the step-structure record, so
   q1 times here are computed from the given 13.37 GB / 185.7 GB/s pair only.
5. Nothing else was unclear; the ratio method and gate copied cleanly.

## Pre-existing findings (not fixed here — outside this task's boundary)

1. `docs/RESULTS.md` §48 states self-tests exist in `prescreen_kv4.py`; the
   file has none. Fix: add the tests ported here back into the §48 artifact, or
   correct the sentence.
2. `tools/c2/ablation/kv4_prescreen/prescreen_kv4.json` is missing although
   §48 and the task brief both cite it as the artifact of record.
3. The first cross-check table in this campaign listed an `rms_abs` row for E1
   that §48 does not publish (only `kl_pred` is published for E1). Corrected in
   the script; the corrected run is the record (scratch copy of run 1 kept in
   `tmp/kv6-prescreen-20261218/`).
4. §48's headline "4-bit fails by 3–300×" conflates two separable causes —
   p40's asymmetric-grid DC bias and 4-bit step coarseness. For a symmetric KV
   packer the number is 21×, not 3,314×. §48's verdict is unaffected; the
   sentence should be split.
5. The task brief's q1 step arithmetic (72 ms vs 116 ms step) vs the profile
   CSV's 1,357.06 ms / 176 dispatches cannot both be right without a documented
   step shape. Worth a note in the profile campaign's record.
