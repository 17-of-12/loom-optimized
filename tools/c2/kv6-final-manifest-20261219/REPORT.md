# kv6 final manifest — coverage, verified pins and what may be claimed before a card window

Campaign `kv6-final-manifest-20261219` · 2026-12-19 · read-only audit of **42 kv6 campaign directories**
(16 already audited by `kv6-l1-audit-20261219`, 26 added since) · no card, no strix/casper, no service,
no edit to any existing campaign, no commit. Records: `records/{manifest,coverage-matrix,sanity2,defects,scope-check}.json`.
Reproduce: `scan.py && sanity2.py && coverage.py && defects.py && scope_check.py` (~25/16/5/3/3 s).
Snapshot **2026-12-19T12:2x UTC**; the tree is live — `kv6-chain-writer-partial-20261219` appeared
empty at 07:00 and completed during this audit (included); `kv6-night-docs-20261219/SUMMARY.md` (a
consolidation doc, no records) also landed; six campaigns were written by concurrent lanes.
Out of scope by program: `nemochonk-*` (8 dirs, a different GGUF model on strix-play) and
`apu-scaleout-*` — zero kv6 carriers.

## 1. Programs (all re-hashed here; `manifest.json → programs`)

| name | sha256 | bytes | role |
|---|---|---|---|
| fp8 | `bad80905…12230501` | 8,018,501 | `s52-restore-20261212/programs/patched.loom`, the generators' input (110,243 lines) |
| prefix | `87abb5f9…490ab485` | — | kv6 before the writer fix — **refuted** |
| fixed | `4dd2db53…87f3d5` | 8,250,563 | kv6 base every reader L1 was taken on; carries the **blocked** far def |
| farfix | `c787053c…0b99eaa` | 8,250,537 | fixed + the far fix (1 def differs) |
| d0bound | `ec37a968…73766fe` | 8,250,563 | fixed + pool bound 4,194,304→4,793,488 (compile-invisible) |
| q1safe | `688e1038…457cee8c` | 8,250,526 | fixed + q1 `safe` |
| opt | `e5cd3f4b…870f38350` | 8,250,526 | q1safe + q2/q4 `all`; **does not carry the far fix** |
| final | `b608deab…c014f13bd` | 8,250,500 | farfix + all three opt transforms — **observed only** (parallel lane; `l1/` empty) |

Lineage receipts: `kv6-reader-far-fix/compile/far_old.hsaco` = `c783fd0f…` = `far2/compile/far_fixed.hsaco`
(pre-fix object recompiled from `4dd2db53`, byte-identical); `far_fixed.hsaco` = `7667b976…`; the final
candidate's matrix prints the same `7667b976`.

## 2. Pins — 525/633 verified; the rest are unkept artifacts, not contradictions

```
n_campaigns 42 (16 audited, 26 new) | pins 633, verified 525, unverified 108
compile-table rows 696 bound to a kept code object 692 | *.hsaco kept 361: 343 bound, 18 unbound
```

The 108 by key: 54 `hsaco_sha256` of scratch compiles (re-derivable by recompiling), 52 writer
`body_sha256` whose body was never kept, 2 `generator_sha256` from D3. The 18 unbound objects: `g_dsp_attn_split_full_v2`
(4 copies, **no** 19-root table — D7), `probe_wmma` (9, a probe kernel), `g16_ink_attn_combine_listed`
(5, not in the survey's 19 roots). None is an object of a program outside the eight in §1.

## 3. Coverage — 33 rows, vocabulary kept apart (`records/coverage-matrix.md`)

`tested_PASS` 16 · `non_arena_tested` 5 · `refuted` 3 · `blocked` 1 · `equivalence_only` 1 ·
`static_only` 3 · `built_not_L1` 1 · `not_attempted` 3. Two chains over the writer's *own* arena now
exist: q1 (4 arms; three-way arena sha equality re-verified here) and partial (3 poison pairs, 36
controls, chain-vs-arena 0.0). **Three state changes since the audit:**

| audited claim | now | evidence |
|---|---|---|
| F9: "`g_dsp_attn_split_full_v2` has no L1; the L1'd `_full` is never launched" | **superseded** — `_v2` is **not a 6-bit reader** (0 `@g_kv_offset*`, 0 6-bit views, 0 `shrui` in 1832 lines) and now has an L1 on its real f16 contract (1920 active cells, 47,232 sentinels bit-exact, 7/7 controls). `_full` stays dead. | `kv6-reader-dspfull-v2/records/l1-reader-dspfull-v2-6bit.json` |
| F6 + window-plan "q2/q4 have no numeric oracle" | **superseded for the base program** — an independent f64 oracle now PASSes q2 (2 arms) and q4 (3 arms), 33/7 active splits; q1 row-0 is bitwise identical to both. Variant evidence stays `equivalence_only`. | `kv6-reader-q2q4-oracle/records/l1-reader-q2q4-6bit.json` |
| far2's `blocked`/`unsupported` | **superseded on the far-fix program only** — three named defects fixed; 3 arms PASS, 18/18 controls FAIL as designed, prefix control separates old from new. On `4dd2db53` the far def is still **blocked**, and that is what any candidate without the fix carries. | `kv6-reader-far-fix/records/l1-reader-far-fixed.json` |

## 4. Safe to claim before a card window

1. **The fixed writer writes the arena the readers read**: `g_ink_kv_prep_store` (6 poison-twin
   pairs), `_lv` (2 arms), `sconv1_dyn` (3 arms), plus the two chains above.
2. **Nine arena readers match independent f64 oracles** on gfx1151 — split, span, q1, q2, q4, listed,
   direct, partial, ts2 — and far on `c787053c`. Scope: emulator, not silicon.
3. **The far defect is named**: head term `kv*96` + view row `%kv`; K upper-64 windows `3(g1+4)+j`;
   unpack order `SIGMA=[0,4,1,5,2,6,3,7]`. The prefix oracle reproduces the old kernel 3/3 arms.
4. **Program scope is tight**: prefix→fixed differs in 3 writer defs, fixed→farfix in 1, fixed→opt in
   3, every protected root's object byte-identical; the d0 pool-bound defect is fixed statically
   (`ec37a968`; 19/19 HSACO identical).

## 5. NOT safe to claim yet

- **No L2 KL exists for the 6-bit format.** `kv6-l2-plan` is `PLANNED-UNARMED` with 7 blockers; the
  only quality number in circulation (`gate_x` 0.675) is a ratio to a *predicted* KL, and docs/23
  requires L2 for a format change. **This is the blocker.**
- **No whole-model G2** (chains cover q1 and partial only), and **the far fix is not in the optimized
  program** (`e5cd3f4b`): only `c787053c` and the observed `b608deab` carry it; the latter has no L1.
- **q2/q4 control evidence is crash-only for 12 of 14 cases** (D1); **`g_dsp_attn_split_full_v2` is
  outside every compile/pairing table** (D7); **the card-window kit on disk is stale** (D6).
- **Not attempted anywhere**: `g_ink_attn_split_swa`, `g_dsp_kv_store_paged`, `g_ink_attn_combine`
  (non-listed), any dynamic addresser check. **Nothing ran on silicon**: no tok/s; static resources.

## 6. New defects — each reproduced by `defects.py` (full text in `records/defects.json`)

| id | sev | defect | exact fix |
|---|---|---|---|
| D1 | **high** | `compare_q2q4_6bit.py:170` raises `ValueError: too many values to unpack (expected 2, got 4)` on any FAIL with an over-tolerance **po** cell; 12/14 negative controls are recorded as `compare rc=1` only (audit F3's crash-counts-as-pass shape, realised). Clean-arm PASS unaffected (n_over 0 never reaches that branch). | unpack per dimension (`np.argwhere(over)[:5]`, index with the full tuple); re-run the 14 controls keeping one compare.json each. |
| D2 | medium | expected-side non-finite blindness recurs: NaN expectation → **rc=0 PASS** for dspfull-v2 (`compare_v2.py:66`) and q2q4 (`compare_q2q4_6bit.py:115,161`); +1.0 still FAILs. Same class as audit F5. | add `~np.isfinite(ref)` to the mask (`compare_direct.py:76` pattern). |
| D3 | medium | `kv6-generator-opt/records/l1-patch.json` pins `generator_sha256 54d5ae5f…`, no file in the tree; the same campaign's `optimized-generator.json` and `gen_kv6_apu.py` both say `ab20cdfb…`. | regenerate the record, or record `generator_at_build`/`generator_now`. |
| D4 | low | The baseline audit labels the compile table's `input:` rows "pre-patch"; the records' own field says `program: patched.loom`, i.e. **fp8** roots (52 such objects kept now). Its "0 pre-patch objects" holds for its snapshot, the class label does not. | name classes from the record's `program` field (here: `fp8_input_objects` / `prefix_kv6_objects`). |
| D5 | low | 108 claims name artifacts the tree does not keep (52 writer body hashes, 54 scratch objects). None contradicted; none re-derives from a kept file. | keep the extracted body beside its hash (as far-fix does), or drop the field. |
| D6 | medium | `kv6-window-plan` still reports the pre-far-fix carrier state and `arms.B.program_sha256 = PENDING`; a reader sees blockers four later campaigns already answered. | re-run `stage/collect_status.py` against this matrix; point `arms.B` at the adopted sha. |
| D7 | low | the one launched f16 attention root is in no compile table, in any program, including `b608deab`. | add it to `gen_kv6_apu.py`'s matrix and to the patcher's recorded-latent list. |

**Audit findings still open in their sources** (hardening exists only as copies): F1/F2/F11/F12
reader-l1 comparator; F3 neg drivers; F4/F5 span+dspfull; F7 (census still says 11 defs); F8 (q1
record cites `ae5e3bd3…`); F10 (labels outside §7); F13 (no `claim`/`scope`/`artifact_sha256` in
5 records). Closed or superseded: **F6, F9**.

## 7. Verification pasted

```
$ python3 scan.py
n_campaigns 42 | pins 633 verified 525 | compile-table rows 696 bound 692 | hsaco 361 bound 343
$ python3 sanity2.py
farfix         baseline rc=0  nan rc=1  mag rc=1  blind_to_nan=False
dspfull_v2     baseline rc=0  nan rc=0  mag rc=1  blind_to_nan=True
q2q4_oracle    baseline rc=0  nan rc=0  mag rc=1  blind_to_nan=True
combine_listed baseline rc=0  nan rc=1  mag rc=1  blind_to_nan=False
neg-controls far-fix 18/18 value evidence | dspfull-v2 7/7 | q2q4 2/14 | combine 8/8 | chain-q1 8/8
arena identity S1_A5/S1_5A/P1_A5/P1_5A identical=True distinct=1
$ python3 coverage.py
tested_PASS 16 | non_arena_tested 5 | refuted 3 | blocked 1 | equivalence_only 1 | static_only 3 | built_not_L1 1 | not_attempted 3   rows 33, problems []
$ python3 defects.py          # D1..D7 printed with their observed evidence
$ python3 scope_check.py
audit_artifacts_rehashed 183 | changed [] | unchanged 183
snapshot_diff: 2 campaigns with changed files (far-fix compare_far.json — mine, mtime only,
               disclosed below; 9 generator-opt record/pyc files — another lane, same sizes);
               9 campaigns with files added after that snapshot
```

## Notes for the controller

- **One write outside this directory, remediated and disclosed**: the first `sanity2.py` run staged
  run dirs with `cp -al`, and `compare_far.py` opens `<rundir>/compare_far.json` for writing, so that
  write landed on the shared inode and moved the mtime of
  `kv6-reader-far-fix-20261219/runs/base/compare_far.json` (re-hashes to `ba73fe75…c43c32`,
  **byte-identical** to that campaign's recorded comparator stdout; diff = only `print()`'s newline).
  `stage()` now uses `cp -r`; a later re-run moved nothing. No other outside file was written
  (183/183 baseline-audit artifacts re-hash unchanged).
- `kv6-final-candidate` is **observed, not depended on**: `build.json` is `all_pass` and its matrix
  carries the far fix and the opt engines, but its `l1/` dir is empty.
- `sanity2.py` re-stages into `work/` (~990 MB, deleted after the recorded run; re-created on re-run).

## Friction

Unclear directions: "verify pins/verdicts" does not say whether a record's sha is a *pin* or a
*content hash*; I reported `pin`/`artifact`/`value` separately rather than picking one, because
value hashes cannot be re-derived from any kept file (D5).
Surprising defaults: `cp -al` staging is the baseline audit's own pattern, but a comparator that
writes its JSON into the run dir rewrites the source through the hardlink — found by the mtime
sweep, fixed with `cp -r`. `compare_q1.py` writes nothing while `compare_far.py` always writes.
Missing tooling: no shared comparator library and no selftest wired into campaigns written after
`kv6-comparator-hardening`; D1/D2 are the bugs it had just fixed in copies. No tool answers "which
program does this hsaco belong to" without the `program` field the `l1-compile.json` tables lack.

## Pre-existing findings

1. `kv6-reader-q2q4-oracle` comparator crashes on any over-tolerance po cell (`compare_q2q4_6bit.py:170`);
   12/14 controls are crash-only.
2. `kv6-apu-port-20261218/records/l1-patch.json` still claims "tested" for the refuted `87abb5f9`.
3. `gen_kv6_apu.py` hardcodes campaign `kv6-apu-port-20261218` in `MARK`, inherited by 3 copies.
4. No kv6 campaign is committed; the whole `kv6-*` family is untracked, against AGENTS §3.
5. `kv6-window-plan`'s carrier table and `arms.B` placeholder are stale.