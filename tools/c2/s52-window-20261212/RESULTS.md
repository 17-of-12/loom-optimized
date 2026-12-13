# RESULTS — s52-window-20261212 (measured, 2026-12-12 → 2026-12-13)

Every number in this file is copied from `data/GATE.txt` (rendered by `analyze.py` from
`data/records.jsonl`) or from `plan.json`; nothing here is typed from memory. The committed
read-backs:

| file | sha256 |
|---|---|
| `data/records.jsonl` (187 records) | `3922c301ade24847ad248ab960b5f735d5bb8ee943a04b7ab4bfd484eed193c5` |
| `data/GATE.txt` | `decc2d5cfebef73a686852ae127dc3ec74e481dbff5de2e88924e9e57b61b8a6` |
| `analyze.py` (the renderer that produced GATE.txt) | md5 `33aad07e14af892e15fdad5876e1656b` (identical on strix-play and in this tree) |

## Verdict

```
VERDICT: OUT-OF-BAND
```

`analyze.py:verdict_prereg` order of evaluation (analyze.py:452-471): gates → n → `NULL` if
`|gain_pct| < 2.5` → `NO-SIGN` if `sign_pos < k` → `OUT-OF-BAND` if `|gain_pct|` is outside the
pre-registered `prediction.band_pct` → `SIGN-DIVERGENCE` → `CONFIRMED`. Here all four gates pass,
n = 16, `gain_pct = 3.651` (≥ 2.5, so not NULL), `sign_pos = 16 = k` (so not NO-SIGN), and
3.651 ∉ [15.0, 28.0] → **falsifier (b) fired: the effect is real and unanimous in sign but its
size is outside (below) the band the S52 thread predicted.**

| | pre-registered (`plan.json prediction`) | measured |
|---|---|---|
| statement | "restoring the S52 LDS staging on q1 removes 15.0-28.0 % of the 4 × 192K decode wall; point prediction -19.1 % (trace-derived) with the row-15 measurement -24.2 % as the second anchor" | −3.65 % (`ratio` 0.03651) |
| band | [15.0, 28.0] % | 3.651 % — 4.1× below the band floor, 6.6× below the −24.2 % row-15 anchor |
| trace basis | `g_ink_attn_split_span_q1` = 94.78 ms of the 138.05 ms step (68.66 %) | — |

So: **the lever works, the model of the lever does not.** Arm B beat arm A in 16 of 16 pairs
(p_one_sided 1.5e-05), which is the same unanimity row 15 reported, but the magnitude is 3.65 %
of the decode step, not 24.2 %.

## Gates (verbatim from data/GATE.txt)

```
records: /home/austinsr/s52-window-20261212/data/records.jsonl (187 records)
scheme: prereg-v2
round records: S1=34  S2=0

[G1_SHA]     PASS — 34 round records checked; pre-registration 7ea6c9f9279d (2026-12-12T16:21:07Z):
                      34 round records, 0 predate it
[G2_PAIRING] PASS — 16 complete valid pairs (16 required); 0 orphan pair index/indices none
[G3_POOL]    PASS — arm A committed median 42852564992.0 B committed median 42852564992.0,
                      0 B values outside +/-5%; memory_bytes seen: 64gib
[G4_RESTORE] PASS — 5 restore/verify-live record(s) at or after the last round 2026-12-13T02:20:11Z;
                      5 verified
```

G3 is exact, not merely within tolerance: both arms report the same committed pool median
(42,852,564,992 B), so arm B's package did not change memory geometry. G4: production
(`c8ab834b…`) was verified live after the last round.

## The 16 pairs (S1 — 4 × 192K decode, max_tokens 256)

```
  pair  A ms/tok   B ms/tok      d ms      ratio 1-B/A
     1    148.195     142.092      6.104      0.04119
     2    144.172     139.324      4.848      0.03362
     3    145.225     142.258      2.967      0.02043
     4    145.369     140.910      4.459      0.03067
     5    145.873     143.062      2.811      0.01927
     6    146.736     141.523      5.213      0.03553
     7    146.113     140.145      5.969      0.04085
     8    146.324     146.176      0.148      0.00101
     9    153.043     142.184     10.859      0.07096
    10    146.764     144.912      1.852      0.01262
    11    148.018     140.857      7.160      0.04837
    12    145.979     140.959      5.020      0.03439
    13    147.191     141.125      6.066      0.04121
    14    147.994     142.492      5.502      0.03718
    15    147.990     140.898      7.092      0.04792
    16    148.658     141.580      7.078      0.04761

{"P1": false, "P2": true, "a_median_ms": 146.75, "b_median_ms": 141.552, "bar": 0.05,
 "d_median_ms": 5.358,
 "drift": {"A_first_half": 145.993, "A_second_half": 147.993,
           "B_first_half": 141.808, "B_second_half": 141.353},
 "gain_pct": 3.651, "k": 13, "median_pair_ratio": 0.03635, "n": 16, "p_one_sided": 1.5e-05,
 "ratio": 0.03651, "sign_neg": 0, "sign_pos": 16, "sign_ties": 0}
bar note: bar: 0.05 (no bar-decision.json; the default stands)
```

Two readings of the same statistic, both printed by the analyzer:

* **pre-reg-v2 (decision):** `gain_pct` 3.651 vs band [15.0, 28.0] → OUT-OF-BAND.
* **classic (P1/P2):** `P1 = false` (ratio 0.03651 < bar 0.05), `P2 = true` (sign 16/16 ≥ k 13)
  → significant direction, sub-threshold size.

**Drift, stated honestly:** arm A drifted +2.0 ms/tok between the first and second half of the
schedule (145.993 → 147.993) while arm B was flat (141.808 → 141.353). ~1.1 points of the
3.65 % gain is that A-side drift, i.e. the pair-median gain is close to the A-arm's own session
drift; the paired design removes drift from the *pairing* but not from the arm-level medians.
Pair 8 (d = 0.148 ms, ratio 0.001) and pair 10 (1.852 ms) are the pairs where the arms are
indistinguishable. S2 (the advisory short-prompt series, feeds falsifier e) was never run:
`round records: S1=34 S2=0`.

## Arms (read back from the box after the run)

| | arm A (control, deployed) | arm B (treatment, S52 q1-LDS) |
|---|---|---|
| program sha256 | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` |
| program path | `~/models/Inkling-attnv2-pool64/program/llm.loom` | `~/models/Inkling-attnv2-pool64-s52q1lds/program/llm.loom` |
| model.json sha256 | `9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411` | `9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411` (identical) |
| deck | `~/loom-decks/inkling-apu-pool64-d3-rebased.json` `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` | `~/loom-decks/inkling-apu-pool64-s52q1lds.json` `08a0fc65e77b0a58470d41e50689034d8516ba9672219da97da77445d27c1b62` |
| package | 64 GiB pool, `amdgpu://id/000000e200000080ae8bb2b429a187f4`, `--memory_bytes=64gib` | same geometry (G3 exact match above) |

Arm B was staged by `work/stage_armB.py` (copy of the production package with only
`program/llm.loom` replaced; every other entry verified byte-identical — see
`records/staging-armB-bad809057596.json`), and its C0 serve-correctness record is
`records/serve-correctness-B-bad809057596.json` (probe rc 0, `17 x 23 -> 391`).

## Schedule actually run

Pre-registration: `PRECOMMIT.json` / `data/plan_commit.json` — precommit
`7ea6c9f9279d73a38d33c5025b612314025eae28`, committed 2026-12-12T16:21:07Z, recorded 16:22:20Z.

| launch (UTC) | outcome |
|---|---|
| 2026-12-12T16:40:02Z | `run.sh --arm-b-sha bad80905…` — `init`/`preflight`/`capture` OK, pair 1 served A and its round came back **invalid** (`cached=0 < 180000`, `ttft=848.002 > 600`); pair torn, run stopped. Records: `data/records.jsonl.20261212T165459Z.pair1-aborted` |
| 2026-12-12T17:26:49Z | same command after the warm-round fix — A round valid (148.195), then **arm B `C0 gate rc=3`** (`PASS record … lacks a passing probe`): the driver's record nested `probe` inside `evidence[]` instead of the top level. Records: `data/records.jsonl.20261212T172850Z.pair1-c0fail` |
| 2026-12-12T17:31:xxZ | `driver.py` died with `NameError: _latest_serve_correctness` (the C0 fix called an undefined helper). Records: `data/records.jsonl.20261212T173335Z.nameerror` |
| 2026-12-12T17:39:08Z → 2026-12-13T02:20:28Z | **the measured run**: 16 pairs, 8 h 41 m, pair cadence 32-33 min, final `rollback: already-production OK c8ab834bde52` + `verify-live restore-check: PASS`. Transcript: `run.log.measured`, analyzer output: `run-bench.3.out` |

## What this window cost to run (five defects, all fixed here)

1. `run.sh` — `--arm-b-sha` was only on the subcommand parsers; `init`/`preflight` take no
   options, so the measure path died at argparse with rc 2 (commit `s52-window-20261212: run.sh —
   pass --arm-b-sha on the top-level parser`).
2. Arm B was not staged on the box: staged `~/models/Inkling-attnv2-pool64-s52q1lds` + deck
   `inkling-apu-pool64-s52q1lds.json` from `work/stage_armB.py`, all non-program entries verified
   byte-identical to production; also repaired the in-repo staged-vs-deployed inventory
   (`tools/c2/s52-restore-20261212/work/inventory-staged-vs-deployed.json`).
3. `driver.py _write_serve_correctness` — the C0 artifact must carry `probe{rc,ok}` at the **top
   level** (`windowlib/verify_pre_registration.py:valid_pass`); it nested it under `evidence[]`,
   which exits 3 ("half-evidenced pass") and blocked every real serve of arm B.
4. `driver.py` — `_latest_serve_correctness` was called but never defined: `NameError` killed
   every serve/probe path.
5. `driver.py` — **the harness had no warm (soak) round.** A just-served arm has an empty prefix
   cache, so its first 4 × 192K round prefills (~850 s, `cached=0`) and can never satisfy S1's
   `per_row.cached_min 180000` / `ttft_max_s 600`; with the pre-registered schedule (one measured
   round per arm per pair, each behind its own serve) *every* pair is torn. The anchor window
   (`apu-spanl1-deploy-20261205/run.sh → run soak --stage warm`) had the soak; this port dropped
   it. Added `round --warm` (`rec=warm`, no `pair_index`, never a measurement) and
   `pair` = serve → warm → measure per arm. Measured rounds remain the only pair records, so
   strict adjacency (trap 20) is preserved and G2 is satisfiable.

## Friction

* The pre-registered schedule and the pre-registered validity rule contradicted each other
  (see defect 5): the schedule budget (240 min for 16 pairs) was computed from **cold** rounds
  (~850 s each) while the validity rule (`cached_min 180000`) can only be met by **warm** rounds.
  Resolving it one way (warm + measure per arm) costs ~33 min/pair → 8 h 41 m, 2.2× the budget.
  The other resolution (measure the cold round) yields zero valid pairs forever. Neither was
  noticed in the rehearsal because the rehearsal only ever ran `--probe-only` and an abort test.
* Two serial failures (`probe` nested under `evidence[]`, then the undefined
  `_latest_serve_correctness`) each cost a launch before the run could start; both were invisible
  to `preflight`, which records `c0_rc` for arm B but does not add it to `problems` — so
  `preflight PASS` coexisted with a C0 gate that fails on the first real serve of B.
* `data/state.json` is only written by `phase_rollback` on a *finalized* run; the box's live tree
  has no `state.json` after this run (`cat: No such file or directory`), so "is a window open?"
  cannot be answered from the state file — it has to be answered from `records.jsonl`.
