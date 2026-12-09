# apu-attn-chain — device-vs-oracle verification of the attention split/combine family

Date: 2026-12-08. Host: venus, **CPU only** (rocjitsu gfx1151 emulator, preset `gfx1151`,
`rocm/dev-ubuntu-24.04:7.2.3` guest user-space). No card, no service, no deploy; the
program and the packages are read-only inputs. Builds on the L1 method of
`apu-l1-harness-20261206/REPORT3.md` and takes its addendum as a hard constraint: an
elementwise match-rate is a rounding fingerprint, not a correctness rate, and a metric
that is not calibrated against a known-bad arm is not a metric.

Program: `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`
`c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (the live APU
program, `docs/51-DEPLOYED-KERNEL-INDEX-APU.md`). Kernel line numbers below are that file's.

What this adds to the L1 record: the KV **reader** chain (`far_zero -> far -> ts2`) was
verified end-to-end; the **writer** of the attention output was not. `g_ink_attn_combine`
is where every attention value leaves the split/combine family and enters the Q8 moe path,
and nothing had compared its output against an independently computed attention.

---

## 1. The chain, and why the boundary is where it is

    g_ink_attn_split           --pm,pl,po-->  g_ink_attn_combine  --out-->  (Q8, moe)
    g_ink_attn_split_swa       --pm,pl,po--/
    g_ink_attn_split_swa_span  --pm,pl,po--/

`pm/pl/po` **is** the family's contract, and it is the only place the family can be cut:

| buffer | type | meaning (from the split bodies) |
|---|---|---|
| `pm` | `[tokens]x24x64xf32` | the split's **own** max of `s` (`%mf`, `-3.40282347e38` when empty) |
| `pl` | `[tokens]x24x64xf32` | `sum exp(s - pm)` over that split |
| `po` | `[tokens]x24x64x32x4xf32` | `sum exp(s - pm) * v`, 128 head dims |

All three split variants write that triple in the *same* layout, and exactly one combine
kernel reads it (`llm.loom:44561`, 96 launch sites in the live program). Justification for
cutting there and not elsewhere:

* **below** the triple is the KV store: the fp8 arena addressed by `g_kv_offset8`
  (dense/`_span` twins) or the f16 GDN ring at `kp % 1040` (`_swa` twins, AGENTS trap 49 —
  a different region, a different addresser). That side is REPORT3's chain, already scored.
* **above** the triple is a Q8 quantiser and the moe consumer: `out` is int8 groups plus
  `(f16 scale, int32 group-sum)` pairs, not a float tensor. Scoring it is only meaningful
  against a reference that is quantised the same way, which is what section 4 does.
* the combine is **shared** by every variant, so one chain definition covers the family and
  the "does the composition equal single-shot attention" property is tested once, not five
  times.

`flash2_*` (the prefill twins, host-gated behind `%gemm = t >= 64`) are **not** in this
family and not reachable as split/combine partners: they consume the arena themselves and
have no `pm/pl/po` signature. They were not touched.

## 2. The oracle, and what is exact

`work/attn_oracle.py` is a second implementation of the four bodies
(`g_ink_attn_split`, `g_ink_attn_split_swa`, `g_ink_attn_split_swa_span`,
`g_ink_attn_combine`) written from the IR, plus the single-shot reference the composition
must equal.

    s(kp) = sum_d q4[d]*K[kp][kh][d] + (dist < 1024 ? sum_j r[j]*RB[dist][j] : 0)
    q4    = f32(q * 0.08838834764831843)          # 1/sqrt(128), the kernel's %scale

Per-step arithmetic class:

| step | device | oracle | class |
|---|---|---|---|
| f8E4M3 / f16 decode | `vector.extf` | exact table / `np.float16` | **bit-exact** |
| `q4 = q*scale` | f32 mul | exact rational | **bit-exact** |
| `q.k` over 128 dims | f32 `dotf<reassoc\|contract>` | **exact** sum of exactly-representable products, one rounding | device residual measured |
| `r.b` over 16 dims | f32 dot | **exact**, same | same |
| `exp` | `expf<afn>` on f32 | `math.exp` on f64 | tolerance |
| running max / sum / rescale | f32, in key order | f64 from the f32 scores | tolerance, bounded by gamma_n |
| combine `d`, `a`, `1/d` | f32 fma chain | f64 | tolerance, bounded |
| Q8 tail | f32 divide, round, `fptosi` | f32 divide, `rint`, clamp | **integer: compared byte-for-byte** |

The score is exact in the strong sense: every f32 is decomposed to `(M, 2^e)` with `M` an
integer, each product `q4*k` is exact in integers, the sum is one big integer, and the
result is rounded **once** to f32 (`frac_to_f32`, with an ulp check). The device rounds
three times (128-term dot, 16-term dot, add); that difference is what `SPLIT_MAX` measures
below, and it is 4.8e-7 .. 1.4e-6 — the f32 ulp of a score of magnitude 1-4.

The property being checked (item 2 of the brief) is the composition identity, in two arms:

* `COMPOSE_identity_exact` — oracle split (no rounding of `pm/pl/po`) + oracle combine vs
  one softmax over all of the row's keys. Observed **1.6e-16 .. 2.7e-15** across 20 cases:
  the composition is the identity in exact arithmetic, i.e. the algebra (partial max,
  rescale, final normalisation, sink) is right.
* `COMPOSE_identity_f32` — same, but `pm/pl/po` rounded to f32 as the device stores them.
  Observed **9.3e-9 .. 2.6e-7**: the composition loses only the f32 storage of the
  partials. This is the bound the device arm is measured against.

## 3. Fixtures

20 cases in `work/attn_chain.py:CASES`, all in `records/*.json` with per-file sha256.
Deterministic (splitmix64 from a per-buffer seed of `sha256(case:buffer)`).

| what the brief asked for | fixture |
|---|---|
| multiple splits | `s_eff` swept 1,2,3,4,5,9,16,17,32,33,64 — 14 dense cases, 3 `_swa`, 3 `_swa_span` |
| non-uniform max per split | measured, not assumed: `split_max_spread` = max-min of `pm` over the row's splits, **0.02 .. 10.22** on every case with ≥2 splits and >1 distinct score |
| a boundary at the split size | `nk = 8,9` (s_eff 1→2), `16,17`, `128,129` (chunk 8, last split 1 key), `span-p1100` (chunk 17, 3 empty splits) |
| a row whose scores are all equal (ties) | `dense-ties`: `rel_bias = 0`, every K and V byte `0x40` ⇒ every score in a row identical (`distinct_scores_min = 1`); composition is then exactly `v` and `COMPOSE_identity = 1.6e-15` |
| a split that is empty | two kinds, both measured: (a) **empty inside `s_eff`** — `dense-nk1101` split 63 is `[1101,1101)`; the kernel writes `NEG_INF/0/0` (48/48 slots) and the combine's `exp(-3.4e38 - mx) = 0` contributes nothing; (b) **inactive** (`sp >= s_eff`) — `pm/pl/po` are staged as **NaN** (`rw` role), so any read of an inactive split poisons the output. NaN survived in **all** 1512/1488/…/768 such slots for the t==1 kernels. |
| the 4-token span path | `span-p3` (positions 0..3, one split covering all four, tests the `wlo_j <= kp <= pos_j` mask), `span-p1000`, `span-p1100` (ring wrap + 288 empty splits) |

K/V fixtures that are actually exercised: the f8 byte stream is restricted to exponent
fields 0..8 (|v| ≤ 3.75) and NaN-free. An unrestricted byte stream reaches 448, drives the
scores to O(±30), and the sink then dominates the denominator so completely that the
composed output underflows the Q8 scale — a fixture artefact that made the first draft of
`quantise` divide by zero. Recorded because it is the same class of defect as REPORT3's
truncated arena: the fixture, not the kernel.

## 4. Composed vs single-shot, per split count

`COMPOSE` is the device's `out` buffer — its own int8 codes against its own stored f16
scale, i.e. what the moe path dequantises — against a **single** softmax over the same
row's keys plus the sink, computed by the oracle from the same fixture bytes. `first diff`
is the first element (token, head, dim) that disagrees at all; `/amax` normalises by the
largest |value| in that case, because the output form is Q8 and a per-element relative
error against a near-zero element is meaningless (a defect REPORT3 hit in the other
direction).

| case | kernel | n_keys | s_eff | chunk | SPLIT_MAX | SPLIT_SUM | SPLIT_ACC | COMBINE_out | COMPOSE max_abs | /amax | max_rel | first diff | q8 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `dense-nk1` | `split` | 1 | 1 | 1 | 4.77e-07 | 0.00e+00 | 0.00e+00 | 1.087e-02 | 1.087e-02 | 0.0038 | 0.0362 | (0,0,0) 7.90e-06 | 0/3072 |
| `dense-nk8` | `split` | 8 | 1 | 8 | 4.77e-07 | 9.54e-07 | 1.91e-06 | 1.120e-02 | 1.120e-02 | 0.0039 | 0.0366 | (0,0,0) 2.20e-04 | 0/3072 |
| `dense-nk9` | `split` | 9 | 2 | 5 | 9.54e-07 | 7.15e-07 | 2.15e-06 | 1.082e-02 | 1.082e-02 | 0.0038 | 0.0355 | (0,0,0) 2.83e-03 | 0/3072 |
| `dense-nk16` | `split` | 16 | 2 | 8 | 4.77e-07 | 7.15e-07 | 2.62e-06 | 9.823e-03 | 9.823e-03 | 0.0038 | 0.0366 | (0,0,0) 1.34e-04 | 0/3072 |
| `dense-nk17` | `split` | 17 | 3 | 6 | 9.54e-07 | 4.77e-07 | 1.43e-06 | 9.239e-03 | 9.239e-03 | 0.0039 | 0.0365 | (0,0,0) 1.09e-03 | 0/3072 |
| `dense-nk33` | `split` | 33 | 5 | 7 | 4.77e-07 | 9.54e-07 | 1.79e-06 | 6.898e-03 | 6.898e-03 | 0.0039 | 0.0370 | (0,0,0) 3.23e-05 | 0/3072 |
| `dense-nk65` | `split` | 65 | 9 | 8 | 9.54e-07 | 9.54e-07 | 2.86e-06 | 9.348e-03 | 9.348e-03 | 0.0039 | 0.0365 | (0,0,0) 1.18e-03 | 0/3072 |
| `dense-nk128` | `split` | 128 | 16 | 8 | 9.54e-07 | 9.54e-07 | 3.34e-06 | 7.369e-03 | 7.369e-03 | 0.0039 | 0.0369 | (0,0,0) 1.95e-03 | 0/3072 |
| `dense-nk129` | `split` | 129 | 17 | 8 | 9.54e-07 | 1.19e-06 | 3.34e-06 | 8.576e-03 | 8.576e-03 | 0.0039 | 0.0368 | (0,0,0) 7.33e-04 | 0/3072 |
| `dense-nk257` | `split` | 257 | 33 | 8 | 9.54e-07 | 2.38e-06 | 3.34e-06 | 5.370e-03 | 5.370e-03 | 0.0039 | 0.0368 | (0,0,0) 1.54e-04 | 0/3072 |
| `dense-nk1101` | `split` | 1101 | 64 | 18 | 1.19e-06 | 2.86e-06 | 4.29e-06 | 2.687e-03 | 2.687e-03 | 0.0039 | 0.0370 | (0,0,0) 5.43e-04 | 0/3072 |
| `dense-ties` | `split` | 32 | 4 | 8 | 2.38e-07 | 0.00e+00 | 0.00e+00 | 7.042e-03 | 7.042e-03 | 0.0040 | 0.0272 | (0,0,0) 4.21e-04 | 0/3072 |
| `dense-nk17-t2` | `split` | 9..17 | 3 | 6 | 4.77e-07 | 7.15e-07 | 1.91e-06 | 9.355e-03 | 9.355e-03 | 0.0038 | 0.0365 | (0,0,0) 7.06e-04 | 0/6144 |
| `dense-nk17-sink` | `split` | 17 | 3 | 6 | 7.15e-07 | 7.15e-07 | 1.97e-06 | 5.060e-03 | 5.060e-03 | 0.0037 | 0.0358 | (0,0,0) 1.88e-04 | 0/3072 |
| `swa-p255` | `split_swa` | 256 | 32 | 8 | 9.54e-07 | 1.43e-06 | 1.19e-06 | 1.465e-03 | 1.465e-03 | 0.0037 | 0.0372 | (0,0,0) 2.51e-04 | 0/3072 |
| `swa-p1023` | `split_swa` | 1024 | 64 | 16 | 9.54e-07 | 2.38e-06 | 2.15e-06 | 1.189e-03 | 1.189e-03 | 0.0039 | 0.0370 | (0,0,0) 1.88e-04 | 0/3072 |
| `swa-p1100` | `split_swa` | 1024 | 64 | 16 | 1.43e-06 | 3.10e-06 | 2.50e-06 | 8.397e-04 | 8.397e-04 | 0.0038 | 0.0369 | (0,0,0) 1.39e-04 | 0/3072 |
| `span-p3` | `split_swa_span` | 1..4 | 1 | 4 | 4.77e-07 | 5.96e-07 | 5.96e-07 | 3.068e-03 | 3.068e-03 | 0.0039 | 0.0372 | (0,0,0) 6.90e-04 | 0/12288 |
| `span-p1000` | `split_swa_span` | 998..1001 | 64 | 16 | 1.43e-06 | 2.38e-06 | 1.79e-06 | 1.375e-03 | 1.375e-03 | 0.0039 | 0.0371 | (0,0,0) 5.28e-05 | 0/12288 |
| `span-p1100` | `split_swa_span` | 1024..1024 | 64 | 17 | 1.43e-06 | 2.86e-06 | 1.91e-06 | 1.802e-03 | 1.802e-03 | 0.0038 | 0.0372 | (0,0,0) 1.37e-04 | 0/12288 |

Reading it: **`COMPOSE /amax` is 0.0037 .. 0.0040 in every one of the 20 cases and at
every split count from 1 to 64.** The Q8 tail's own resolution is `d/2 = amax/254 =
0.00394·amax` (the kernel stores `d = amax/127` and rounds), so the composed device output
sits **at the quantisation floor** of a single-shot reference and never above it. The
`max_rel` column is the largest relative error over elements ≥ 0.1·amax (0.027 .. 0.037);
the elements with larger relative error are the ones near zero, where the Q8 quantum is
the whole value.

`q8` counts device int8 codes that differ from the oracle's quantisation of the same
composed value: **0 of 3072 (or 0 of 12288 for the 4-token spans) in every case.** The
combine's quantiser is therefore reproduced exactly, including the `f16` truncation of `d`
(`COMBINE_scale`, 96/96 groups bit-exact in `dense-nk1101`).

The `first diff` column is (0,0,0) everywhere: the composed form is int8 × f16, so it is
never bit-equal to a float reference. A match-rate read off this table would call a correct
kernel 0 % — the REPORT3 inversion, avoided by not computing one.

Supporting columns (`records/*.json`): `IDENTITY_f32` (oracle-compose with f32 partials vs
single-shot) **9.3e-9 .. 2.6e-7**; `IDENTITY_exact` (no rounding at all) **1.6e-16 ..
2.7e-15**; empty splits inside `s_eff` written `NEG_INF/0/0` — 48/48, 96/96, 288/288;
inactive splits left untouched — 1512/1512 etc. for the t==1 kernels.

### One measured difference between the siblings

For `sp >= s_eff` the t==1 kernels (`g_ink_attn_split`, `g_ink_attn_split_swa`) store
**nothing** (the staged NaN survives in every such slot: 1512/1512, 1488/1488, 768/768).
`g_ink_attn_split_swa_span` **does** store `NEG_INF/0/0` for every inactive split
(`span-p3`: 6048 slots, 0 left untouched). Both are harmless — the combine's loop runs to
`s_eff` and `exp(-3.4e38 - mx) = 0` — but the two siblings do not have the same write
footprint, and nothing in the program documents that.

## 5. Negative controls — and what each one can and cannot see

`--controls` re-scores each case five ways. Three mutate the **oracle**, one perturbs the
**device output**, one perturbs the **device input** and re-runs both stages. A control
counts only if the harness names the step that moved; `records/controls.json`.

| control | mutation | first failing step | refuses |
|---|---|---|---|
| `device-out-1byte` | one int8 code of `out.raw` ±1, everything else untouched | `COMBINE_out` | **20/20** |
| `device-q-x1.05` | `q_in[::7] *= 1.05`, split **and** combine re-dispatched | *(none — must ACCEPT)* | 0/20 REFUSE; `out` sha changed in 20/20 |
| `drop-max-rescale` | the online-softmax rescale `l,acc *= exp(m_old-m_new)` dropped from the split | `SPLIT_SUM` (+ `SPLIT_ACC`) | 18/20 |
| `split-stride` | the start index computed with stride and split id transposed (`st = sp` instead of `sp*chunk`) | `SPLIT_MAX` (+ `SPLIT_SUM`, `SPLIT_ACC`) | 16/20 |
| `omit-sink` | the sink's `exp(sink-mx)` term dropped from the single-shot denominator | `COMPOSE_single_shot` (15) / `COMPOSE_identity` (5) | 20/20 |

Verbatim, `dense-nk17`:

    device-out-1byte      -> REFUSE  COMBINE_out   SPLIT_MAX=ACCEPT SPLIT_SUM=ACCEPT SPLIT_ACC=ACCEPT COMBINE_out=REFUSE COMBINE_scale=ACCEPT COMPOSE_single_shot=REFUSE COMPOSE_identity_*=ACCEPT
    device-q-x1.05        -> ACCEPT  (none)        out_sha_unchanged=False
    drop-max-rescale      -> REFUSE  SPLIT_SUM     SPLIT_MAX=ACCEPT SPLIT_SUM=REFUSE SPLIT_ACC=REFUSE COMBINE_out=ACCEPT COMPOSE_single_shot=ACCEPT COMPOSE_identity_oracle_only=REFUSE
    split-stride          -> REFUSE  SPLIT_MAX     SPLIT_MAX=REFUSE SPLIT_SUM=REFUSE SPLIT_ACC=REFUSE COMBINE_out=ACCEPT COMPOSE_single_shot=ACCEPT COMPOSE_identity_oracle_only=REFUSE
    omit-sink             -> REFUSE  COMPOSE_single_shot  SPLIT_*=ACCEPT COMBINE_*=ACCEPT COMPOSE_single_shot=REFUSE

Four things this calibration establishes, all of them defects found in the harness itself
before they could become conclusions:

1. **The composed metric can fail.** `device-out-1byte` moves one LSB of one int8 code and
   refuses at `COMBINE_out`/`COMPOSE` in 20/20. The metric is not inverted.
2. **A correct arm is not scored 100 %.** `COMPOSE` is 0/3072 bit-exact on every clean run
   and still ACCEPTs, because the criterion is the per-group quantum, not equality.
3. **The tolerance has to be per 8-lane group, not per head.** The first draft used the
   head's `amax` for the whole 128 dims; on `dense-nk8` head 0 that is a tolerance of
   `dq/2 = 6.7e-3` (head `amax` 1.70), while the 1-LSB move it had to catch lived in group
   0, whose own `d` is **3.78e-3** (stored scale, read back from `out.raw`) — 0.0038 < 0.0067,
   so `device-out-1byte` ACCEPTed. The kernel quantises per group (`d` is stored per
   group), so the tolerance must be too. After the fix: 20/20.
4. **Some controls are no-ops on some fixtures, and that is a fixture property, not a
   harness gap.** `drop-max-rescale` cannot move anything when a split holds one key
   (`dense-nk1`) or when every score ties (`dense-ties`); `split-stride` cannot when
   `s_eff == 1` (`dense-nk1`, `dense-nk8`, `span-p3`) or, again, on ties (overlapping
   windows of identical keys give identical partials). Those are the 2/20 and 4/20 rows.
   `dense-ties` is the one fixture that is blind to both partition mutations by
   construction — which is why 19 other cases run the same controls.
5. **The composed comparison's resolution is the Q8 quantum.** `omit-sink` is caught by
   `COMPOSE_single_shot` in the 15 cases where the sink's share of the denominator exceeds
   one quantum, and only by the exact-math identity arm in the 5 where it does not
   (`dense-nk257`, `dense-nk1101`, and the three `swa`/`span` cases whose scores are 10x
   the sink). A mutation smaller than one stored LSB is invisible to *any* test of the
   stored output; that is a property of the output form, and `dense-nk17-sink` (sink 5..6,
   dominating the denominator) is the fixture that makes the sink omission visible at the
   composed step.

## 6. Command lines (every dispatch timeout-bounded)

Compile one kernel out of the program (0.16-0.22 s each, gfx1151 to match the preset —
a gfx1103/gfx1201 object in a gfx1151 preset is trap 2):

    /home/austinsr/loom/.venv/bin/loom-compile \
      /home/user/projects/inkling/tmp/reproduce/apu/llm.loom \
      --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split \
      --output=split.hsaco --compile-report=details --compile-report-output=split.hsaco.report.json

hsacos used (full sha256 in `records/*.json` → `manifest.hsaco`):

    split.hsaco            f4f5335bbe7f4d89…   9184 B   @g_ink_attn_split
    split_swa.hsaco        fd7f6c3259d175e4…   9192 B   @g_ink_attn_split_swa
    split_swa_span.hsaco   bda4854111ba8aaf…  13296 B  @g_ink_attn_split_swa_span
    combine.hsaco          bffb257440cb147f…   9184 B   @g_ink_attn_combine

One dispatch (`.run.log` in every stage directory holds the exact line):

    PRESET=gfx1151 HARNESS=/home/austinsr/rocjitsu-venus/guest/harness-gfx1151 \
      bash /home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh \
      /home/austinsr/tmp/apu-attn-chain-20261208/dense-nk17/split \
      /home/austinsr/tmp/apu-attn-chain-20261208/dense-nk17/split/spec.split.json 600

The whole sweep:

    cd /home/user/projects/loom-optimized/tools/c2/apu-attn-chain-20261208/work
    timeout 3000 python3 attn_chain.py --all --controls --timeout 600     # 6 m 28 s wall
    python3 attn_chain.py --list
    python3 attn_chain.py --case dense-nk17 --controls                    # one case, 1.3 s
    python3 attn_chain.py --case dense-nk129 --no-run --out /tmp/repro    # re-score only

Cost: 20 split dispatches totalling 7.4 s (max 1.0 s), 20 combine dispatches 3.9 s (max
0.4 s), the 20 `device-q-x1.05` re-runs 2x that. The 6.5 minutes is the Python exact-arithmetic
oracle (one 128-term rational dot per (token, head, key)) — the emulator is *not* the cost.
Re-scoring an existing run reproduces its numbers exactly (`dense-nk129`: identical step
metrics, identical `out.raw` sha).

Grid/block, from each kernel's `kernel.launch.config`:
`split*` = `workgroups(tokens|spans, 8, 64) workgroup_size(96,1,1)`;
`combine` = `workgroups(tokens, 24, 1) workgroup_size(32,1,1)`.

## 7. Coverage: which of the five variants, and which not

The `split-mutation` gate (`docs/16`) declares five kernels. Status here, from the launch
counts in `docs/51` for the live program `c8ab834b…`:

| kernel | launches | chain verified | note |
|---|---|---|---|
| `g_ink_attn_split_swa` | 80 | **yes** | SWA t==1; reads the GDN ring (f16, 2048 B/pos, `kp % 1040`) |
| `g_ink_attn_split_swa_span` | 80 | **yes** | the 4-token span twin, incl. the `wlo_j <= kp <= pos_j` mask |
| `g_ink_attn_combine` | 96 | **yes** | both chains; the Q8 tail is reproduced byte-exactly |
| `g_ink_attn_split` | **0** | yes | **not dispatched by the live program** — see below |
| `g_ink_attn_split_span` | **0** | **no** | 4-token span twin of the dense kernel, also never dispatched |

Not checked, with reasons:

* `g_ink_attn_split_span` (0 launches) and the three dispatched prefill span kernels
  `_span_q1` (32), `_span_q2` (16), `_span_q4` (16) are outside the five-name set. `_span`
  is the dense twin of `_swa_span` and would be a small extension of the same oracle
  (section 2's `plan_from` + the mask), but it has no dispatch site; the `_q1/q2/q4`
  kernels read the fp8 arena at *four query positions per workgroup* with a second
  row/plane indirection this fixture does not model (a different kernel body, not a
  parameter of this one).
* `flash2_*` is explicitly out of the family (no `pm/pl/po` signature) and host-gated
  behind `%gemm = t >= 64`.
* **`g_ink_attn_split` has zero launch sites in `c8ab834b…`.** The 14 dense cases above
  therefore verify the arithmetic of a kernel the shipped program does not dispatch. They
  are not wasted — it is one of the five the mutation gate targets, and it is the t==1
  non-SWA body whose twins (`_span`, `_span_q*`) are the live prefill path — but no claim
  here is a claim about a dispatch site that exists. The two live SWA paths and the shared
  combine are the load-bearing rows.

Also out of scope, stated so it is not assumed: silicon (all of this is the L1 emulator
under preset gfx1151); token counts other than 1, 2 and 4; positions above 1100; layers
(other than 0 — the arena plane term `layer*2` is in the oracle but only layer 0 was run);
the KV writer (REPORT3's chain); the moe consumer above `out`.

## 8. What could not be determined

* The Q8 tail's `%rd = vector.roundf` tie rule was never observable: no fixture element
  lands on an exact `.5` after division by `d` (counted, zero occurrences), so `rint`
  (ties-to-even) and `round` (ties-away) are indistinguishable here. REPORT3 had to probe
  the f8 tie rule on the card; this one cannot be probed on the emulator at all.
* Whether the device's `expf<afn>` is correctly rounded. Every exp enters through a
  tolerance bound (`4*gamma_n`), so a 2-ulp expf would be invisible; none of the residuals
  needed a bound that large.
* Whether the emulator's f32 dot and the card's are the same arithmetic. `SPLIT_MAX` shows
  the device is within 4 ulp of the exact score, which is consistent with any reassociated
  f32 sum; it does not identify the order.