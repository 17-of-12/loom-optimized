# Verification lane — scaleout window2 + L1 q2/q4 gap
Campaign `tools/c2/kvint8-apu-port-20261217`. Scope: writes only under `work/verify-scaleout/`;
read-only elsewhere; no card, no service, no git commit, no production change.
Run 2026-12-18: light checks 06:01 UTC; CPU-heavy work started 11:40:03 UTC, when the second
`work/window3/records/GATE.txt` appeared (window3 ended 11:39:05Z — polled, not assumed).
Follow-up run 2026-12-18 ~12:45 UTC, write scope `work/window2/`, `work/window3/`,
`work/verify-scaleout/`: the q2/q4 compare artifacts were committed, `analyze.py`'s G3 reader was
fixed in both windows (§4.6), `verify_window2.py` was updated to mirror the corrected reader and
re-run, and §4.5/§4.6 were added. The §4.1 opt4 fix was **not** applied — `work/opt4/` is
outside this scope — see the status line under §4.1.

## 1. window2 — recomputed from `records.jsonl`, not from its report
`work/verify-scaleout/verify_window2.py` → `VERIFY-window2.txt`, raw stdout `analyze-stdout.txt`.

| check | result |
|---|---|
| records parse / count | OK 111 (`init 1 preflight 1 capture 1 swap 33 warm 33 round 32 refusal 1 pair_abort 1 verify-live 4 restore 4`) |
| rounds | OK 32, all series `S1`, A=16 B=16, zero `None` program shas, exactly two shas `5ade575ff7f7…` / `7f5aefe6f9d1…` |
| arm-expected model/deck/sha on every round record | OK 0 mismatches (both 48-char shas match) |
| pairing | OK pairs 1..16, both arms per index, 16/16 complete, **0 orphan indices** → amendment 2 holds |
| all 32 rounds `valid` (recomputed) | OK 0 invalid; 16/16 pairs positive, min 0.06363 max 0.08688 |
| medians / gain / p recomputed | OK A 23.369 → B 21.482 ms/tok, **+8.032 %**, p one-sided **1.5e-05**, bar 0.01 → **CONFIRMED** |
| G1 / G2 / G4 | OK · G3 now **PASS with values** (arm A and arm B `retained.committed_bytes` median 27,081,981,952 B) — the analyzer used to report "pool data absent"; see §4.6 |

## 2. Reproducibility shas (exact commands, outputs captured in this dir)
| command | result |
|---|---|
| `python3 gen_kvint8_apu.py --opt-variant all_scaleout --out work/verify-scaleout/repro.loom --no-compile --no-check` | `7f5aefe6f9d12452…` 8,077,502 B — **== deployed `out/llm.int8so.loom` and `work/opt2/variants/scaleout.loom`** (`gen-all_scaleout.stdout.txt`) |
| `… --opt-variant all --out repro-int8all.loom` | `5ade575ff7f7adbe…` 8,073,742 B — **== `out/llm.int8.loom` / `work/opt2/variants/base.loom`** (`gen-all.stdout.txt`) |
| `… --opt-variant all_scaleout_p1 --out repro-p1.loom` | `71703037531c75f4…` (`gen-all_scaleout_p1.stdout.txt`) |
| `python3 kvint8_scaleout.py --selftest` (+ `--in/--out` form) | **PASS** both (`kvint8_scaleout-selftest.txt`, `-explicit-in.txt`) |
| `python3 work/opt2/apply_scaleout.py` (run captured `opt2-apply-run.txt`) + `work/opt2/apply_scaleout.py` selftest | output sha `7f5aefe6f9d12452…`; `work/opt2/records/apply-scaleout.json` re-derived as `apply-scaleout.mine.json` — identical to the committed record except the `input`/`output` paths it names |
| fresh `loom-compile` (SDK 0.3.0) of q2 and q4 from `work/opt2/variants/base.loom` → `compile-fresh/` | **hsaco AND report.json byte-identical** to `work/opt2/compile/base__…q2|q4.hsaco` (`1490134244ccefad…`, `5fac84740f1d1ce5…`) |
| `work/opt2/compile/compile-table.json` all 6 rows vs their report JSONs + hsacos + provenance + gate block | `verify_compile_table.py` → `VERIFY-compile-table.txt`, **0 failures** |
| `work/opt2/records/l1-scaleout.json` — every pin re-hashed, both arms vs their run dirs, plugin logs re-parsed | `verify_opt2_records.py` → `VERIFY-opt2-records.txt`, **0 failures** (was 1 — see §4.1) |

## 3. The q1/q2/q4 L1 gap
**What exists in `work/l1-reader/`:** q1 only — `gen_fixture_q1.py`, `oracle_q1.py`, `compare_q1.py`,
`runs/q1/{int8,fp8,int8_p1,int8_p16,int8_sensK,sensV,sensF,zerobias,negq1_*}`, `runs/r1/`. **No `q2/`
or `q4/` fixture exists anywhere**, and the q1 tooling is single-row by construction
(`q_in.reshape(1,24,16,8)`, metadata length 1). Per the IR (`work/opt2/q{1,2,4}_body.txt`):
q1 `eq %length %c1` (1 row), q2 `eq %length %c2` (2 rows), q4 `uge %length %c3` (4-row chunk), all
three sharing `workgroups(%spans,8,64)/workgroup_size(96,1,1)` and the same arena recipe → the q1
int8 arena `9a057f7cd97661a9…` is byte-identical-usable at start=1040 (66 pages for rows 0..3).

**q1 replays (the must-do — both arms, fresh bridge runs, `rc=0`, `harness: ok
kernel=g_ink_attn_split_span_q1 grid=[1,8,64] block=[96,1,1] args=14`, outputs re-fetched):**

| replay (inputs copied w/o `pm/pl/po.raw`) | outputs vs the recorded run dir | `compare_q1.py` | `wave_instructions` |
|---|---|---|---|
| `emu-q1-base/` (`kernel.hsaco 42cad52048ce…`) | `pm 7f1031dbb2379ccf pl 9a87b33a821a9af2 po 45d55932008dca05` — **byte-identical** to `work/opt2/runs/q1/base/` | `PASS`, `n_active 33`, pm `1.7671073784808478e-08` / pl `4.518676004039435e-06` / po `1.8614246788395405e-07` | `2,788,584` (log total `2,847,428`, byte-equal to the recorded base log) |
| `emu-q1-scaleout/` (`kernel.hsaco 5a417466b92f…`, the deployed program) | `pm 076e47e1b935814c pl b7d14e3f7ec2a963 po 070dbc718158168e` — **byte-identical** to `work/opt2/runs/q1/scaleout/` | `PASS`, `n_active 33`, pm `1.7493815118729827e-08` / pl `4.518676004039435e-06` / po `1.665416380358664e-07`; `compare.json` parsed-equal to the recorded one | **`2,656,560`** — the figure the task names, reproduced |

Those three scaleout shas are exactly what `work/opt4/records/compare_base.json` stores (§4.1).

**q2/q4 status: PASS (built here, no faked oracle).** `gen_q2q4_fixtures.py` → `q2/`, `q4/`
(`FIXTURES-q2q4.txt` lists every sha; row 0 `q_in`/`r_in` copied byte-for-byte from the reference q1
fixture, rows 1..3 separate draws; hsacos re-verified against the compile table). Both bridge runs
`rc=0` with correct sizes (q2 pm/pl 12,288 B, po 1,572,864 B; q4 24,576 / 3,145,728 B); plugin logs
`wave_instructions 3,763,920` (q2), `6,537,408` (q4). `compare_q2q4.py` → `COMPARE-q2q4.txt`:

```
Q2 (tokens=2) no 0x5a sentinel OK / all values finite OK; row0 pm/pl/po vs q1 oracle
  max|d| 1.767107e-08 / 4.518676e-06 / 1.861425e-07, n_over 0  (Q4: same result, same deltas)
CROSS-KERNEL row0 (q2 vs q4): max|d| 0.000000e+00, differing 0/1536 pm = sha 7f1031dbb2379ccf
  = sha(opt2 q1 base pm.raw);  pl 9a87b33a821a9af2;  po 45d55932008dca05, 0/196608 differ
```
Rows 1..3 of q2/q4 have no oracle here and are checked structurally only — stated, not passed off
as an oracle verdict.

## 4. Discrepancies found (all filed; §4.6 was fixed in the 2026-12-18 follow-up run, the rest left to their owners)
1. `126c48c7` — **`work/opt4/records/compare_base.json` is not the base program's compare**: its
   rundir `kernel.hsaco` is `5a417466b92fb5ea…` (the **scale-out** build) and its `pm/pl/po.raw`
   are byte-identical to `work/opt2/runs/q1/scaleout/*` (`076e47e1b935814c/b7d14e3f7ec2a963/
   070dbc718158168e`), so it reports `pm 1.7493815118729827e-08 / po 1.665416380358664e-07` where
   opt2's base reports `pm 1.7671073784808478e-08 / po 1.8614246788395405e-07` (`pl` identical).
   `work/opt4/REPORT.md` itself pins base = `out/llm.int8so.loom 7f5aefe6… / 5a417466b92fb5ea` —
   correct — but the same file says "oracle deltas identical to **opt2 base** (pm 1.749e-08…)",
   which are opt2's *scaleout* deltas. My script now names this instead of failing obscurely.
   All four opt4 `compare_*` records are one identical `oracle_cmp` despite four different hsacos,
   matching opt4's own "All arms: outputs bit-identical" claim (now corroborated by §3).
   **Status 2026-12-18 12:50 UTC: not fixed.** `work/opt4/` is outside this follow-up's write scope
   (windows2/3 + verify-scaleout), and the tracked record at `work/opt4/records/compare_base.json`
   (md5 `2c26554096579a2d2633162205f8da5a`) still carries the scale-out block (`pm
   1.7493815118729827e-08`, `po 1.665416380358664e-07`) — read back, not assumed. An earlier pass
   of this lane logged the fix as applied at `work/opt4/records/q1/compare_base.json` with a
   `records/q1/pre-fix/` archive; neither path exists (the file has no `q1/` segment), so that fix
   is not in the tree and is recorded here as unverified rather than repeated as a receipt.
   `work/opt4/REPORT.md` still quotes the scale-out deltas as "opt2 base", which is lane A prose.
2. `7fdd3cb1` — the q2/q4 fixture gap itself (now filled in this lane; `work/l1-reader/` owns
   adopting it and writing a real q2/q4 oracle).
3. `1093ae90` — cosmetics: compile-table provenance tiers are `str` in `expected` vs `int` in
   `got`/rows; opt4's report quotes the p1 sha as 10 chars `7170303753` vs the 12-char convention
   `71703037531c`.
4. `7dc85986` — `work/window2/plan.json` describes S1 as "candidate int8 5ade575f vs production
   fp8 bad80905", but its arms block and all 32 round records are A=`5ade575f` vs
   B=int8so `7f5aefe6`: the published +8.032 % is int8so vs the unoptimised **int8** build, not vs
   the fp8 program (stale string, echoed verbatim by `analyze.py` → `GATE-independent.txt`).
5. **The q2/q4 compare exists only in this lane, not in the record set its siblings use** (found
   2026-12-18 while committing the artifacts). What was committed here is
   `work/verify-scaleout/compare_q2q4.json` (md5 `d45b0239e17b8e4f876329317eb3d131`) and its
   rendering `work/verify-scaleout/COMPARE-q2q4.txt` (md5 `01d0703ba4c36fb1e7dc36183b0abc8c`); the
   two agree on every number re-checked here (q2 row0 vs q1 oracle `max|d| pm 1.7671073784808478e-08
   / pl 4.518676004039435e-06 / po 1.8614246788395405e-07`, and the q2-vs-q4 row0 shas
   `pm 7f1031dbb2379ccf… pl 9a87b33a821a9af2… po 45d55932008dca05…`), and its `q1_expected`
   path `work/opt2/runs/q1/base/expected.npz` resolves. But `work/opt2/records/` holds only
   `apply-scaleout.json`, `compile-table.json`, `l1-scaleout.json` — there is no q2/q4 record
   there, while every other comparator result in the campaign is recorded next to its run
   (`work/opt2/runs/q1/base/compare.json`, `work/opt4/records/compare_*.json`). Owner: `work/opt2/`
   (out of scope here). Earlier prose in this lane referred to a `work/opt2/records/q2q4/compare.json`;
   no such file exists — the paths above are the ones on disk.
6. **`analyze.py` G3_POOL passed by absence on every real record in both windows** (fixed
   2026-12-18 in `work/window2/analyze.py`, copied byte-identically to `work/window3/analyze.py`;
   window2 amendment-3 / window3 amendment-2). `pool_committed()` read only the flat
   `committed` / `committed_bytes` keys while driver.py writes the /v1/status snapshot nested under
   `retained`, so the extractor returned None for 32/32 rounds in window2 — which this lane's own
   `verify_window2.py` had already recorded ("G3 extractor finds no pool value (explains 'PASS by
   absence') OK 0/32 non-None", with the independent arm medians at `VERIFY-window2.txt:31-34`). The
   corrected reader resolves both shapes; re-run on the untouched records it gives arm A and arm B
   `retained.committed_bytes` median **27,081,981,952 B**, 0 B values outside the pre-registered
   ±5 %, matching this lane's independent figures, and window2's `analyze.py --selftest` (which also
   crashed `KeyError: 'service'` in part (2), the other half of the same port defect) now prints
   `SELFTEST: ALL EXPECTATIONS MET` with new G3 fixtures for both pool schemas. No verdict, rule,
   threshold, pair value or measured record changed in either window; pre-fix gate files archived as
   `work/window2/records/GATE-pre-g3fix-20261218.txt`,
   `work/window2/records/GATE-int8so-20261218-pre-g3fix.txt` and
   `work/window3/records/GATE-pre-g3fix-20261218.txt`. `verify_window2.py` now reports the pre-fix
   and corrected extractors side by side (re-run: `RESULT: ALL CHECKS OK (0 checks failed)`).
## Friction
- **The q2/q4 gap was invisible from the layout.** `work/l1-reader/runs/q1/` looks like it should
  have `q2/`, `q4/` siblings, and no filename or manifest says the generator is single-row — you
  only learn it by reading `gen_fixture_q1.py`'s constants and `compare_q1.py`'s `reshape(1,24,64)`.
  One `"kernel_family": "q1 only"` line in `runs/q1/manifest.json` would have made it discoverable.
- **`compare_q1.py` is not length-generic**, forcing a second comparator (`compare_q2q4.py`); its
  shapes could come from `spec.json`, which already records `tokens`.
- **`compare.out` vs `compare_*.json`** — lanes use different names *and* different formatting
  (compact vs pretty), so `cmp` reports "differ" on files whose parsed JSON is equal. Compare parsed
  JSON, and standardise the name.
- **The GATE contract gave no progress signal**: 3 minutes late versus the stated window end, with
  `window.pid`/`run.log` (not documented) the only way to tell the window was still alive.
- **`apply-scaleout.json` records absolute paths** for `input`/`output`, so re-running the transform
  anywhere but its original dir forces a path-only diff; relative paths would be reproducible.
- **No machine-readable place to record findings.** `work/verify-scaleout/` has `REPORT.md` prose
  and per-target `VERIFY-*.txt` files, but nothing in the lane's own artifacts lists what a previous
  run found and left pending, so a later run has to rebuild that list from prose (and can disagree
  with it — the first pass of §4.5 cited paths that are not on disk (§4.5 now quotes the ones that are). A `findings.json`
  (id, severity, status, owner) in the lane dir, or the API investigations the `subagent-feedback`
  protocol asks for, would make the handoff checkable. Recorded here rather than invented as a
  file format by this lane.
