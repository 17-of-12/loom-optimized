<!--
OPEN-ITEMS-DRAFT.md — proposed rows for /home/user/projects/lean-kernel/docs/50-OPEN-ITEMS.md
Written by the documentation lane `loom-optimized:tools/c2/kv6-night-docs-20261219/`, 2026-12-19.
NOT filed: docs/50 rows are written by the orchestrator from a report's `## Pre-existing findings`
section (that file's own header rule), so this is the draft to fold in. 15 rows, 468-482, plus one
amendment to existing row 458. Machine-checked by ./validate-50.py in this directory.
-->

# Proposed `lean-kernel:docs/50-OPEN-ITEMS.md` rows — night of 2026-12-19

## 1 · The format the gate enforces (read before appending)

`/home/user/projects/lean-kernel/scripts/check-open-items-table.py` hardcodes
`DOC = ROOT/"docs"/"50-OPEN-ITEMS.md"`, so it checks only the real document — never a draft. Its
three invariants, quoted:

```
* a row marker `| N |` starts a line;
* row numbers are unique;
* a row has the same number of unescaped cells as the header above it (4 columns).
```

* header (line 17 of the live doc): `| # | what | where | state |`; separator (line 18):
  `|---|---|---|---|` → exactly **4 cells**, so every literal pipe inside a cell is written `\|`;
* rows live in the `## Open` table and the table ends before `## Cleared` (line ~500,
  `| # | cleared |`). Appending at EOF would land after `## Cleared` and trip the
  `if not line.startswith("|")` branch — the concatenation defect that broke this file twice on
  2026-12-10/11 and made the script exist;
* live state, verified 2026-12-19: `python3 scripts/check-open-items-table.py` →
  `open-items-table: 461 rows, unique, line-anchored; numbering gaps (retired/merged):
  [62, 69, 70, 71, 72, 73]`, rc=0 → **max live row = 467**, so the proposals are **468–482**;
* rows are never deleted, only marked `CLEARED <date> <commit>`; gaps are documented, not errors.

## 2 · Proposed rows (copy-paste block — insert after the current row 467)

| # | what | where | state |
|---|---|---|---|
| 468 | the 6-bit reader-l1 comparator was NaN-blind (`bad = delta > bound`, line 77), used a flat 2e-3 `pl` tolerance instead of the documented `1e-3*\|ref\|` (line 87), and gated only unwritten-cell poison, never non-finite values; the same blindness sits in `compare_q1.py`, `compare.py` (span), `compare_dspfull.py` and the byte-identical chain copy (sha `567ad7ce…`) — 5 files, 4 distinct comparators — and it is not NaN-specific (`+Inf` expectation ⇒ `bound = Inf`, `Inf > Inf` is False ⇒ rc 0) | `loom-optimized:tools/c2/kv6-reader-l1-20261219/compare_l1.py` (findings F1/F2/F12 in `loom-optimized:tools/c2/kv6-l1-audit-20261219/REPORT.md`; hardened copies `loom-optimized:tools/c2/kv6-comparator-hardening-20261219/hardened/`) | fixed in a new directory, not in place: the hardened set re-ran every clean arm with **zero verdict changes** and 20/20 discrimination self-test, but the four source campaigns still ship the defective originals — needs the hardened comparators adopted back (the int8 analogue is already row 449) |
| 469 | the q2/q4 span readers had no numeric oracle — `compare_ab.py` proved only base == variant, so a computation wrong in both builds passes, and its degeneracy test (`written > 0`) is weaker than the "every cell written" claim shipped with it | `loom-optimized:tools/c2/kv6-q2q4-opt-20261219/compare_ab.py`, `.../runs/q2/{base,all}/compare.json`, `.../runs/q4/{base,all}/compare.json` | open, partially closed: `loom-optimized:tools/c2/kv6-reader-q2q4-oracle-20261219` (tested, `records/l1-reader-q2q4-6bit.json` sha `5fe390e3…`) now supplies the oracle for those two kernels; the `compare_ab.py` weakness stands (int8 analogue row 459) |
| 470 | which 6-bit program is the card candidate is undecided — four coexist (`4dd2db53…` fixed base, `c787053c…` base+far fix, `e5cd3f4b…` base+q1/q2/q4 opts, `b608deab…` the union of both), the pre-armed plan still records `arms.B.program_sha256 = "PENDING"`, and the two newest carry no deck and no ledger entry | `loom-optimized:tools/c2/kv6-window-plan-20261219/records/plan.json`, `.../kv6-final-candidate-20261219/out/llm.int6final.loom`, `.../kv6-optimized-combine-20261219/out/llm.int6opt.loom`, `.../kv6-reader-far-fix-20261219/out/llm.int6g16.loom` | open: both candidates are documented as "observed, not adopted"; adopt one (the union build is the only program carrying both the far fix and the register work) and pin it in `docs/20` / `docs/51` |
| 471 | `g_dsp_attn_split_full_v2` — the f16 dsp-full kernel the fixed program actually launches (`out/llm.int6g16.loom` line 109,484) — has **no L1 record** and is absent from the 19-root compile matrix, while the L1'd `g_dsp_attn_split_full` is never launched by any deck | `loom-optimized:tools/c2/kv6-apu-port-fix-20261219/out/llm.int6g16.loom`:109484, `.../kv6-reader-dspfull-v2-20261219/REPORT.md` (f16-contract L1 tested), `.../kv6-d0-bound-20261219/records/` (19-root matrix), finding F9 in `.../kv6-l1-audit-20261219/REPORT.md` | open: F9 named and explicitly not addressed by `kv6-comparator-hardening-20261219`; needs one compile + L1 arm for the launched variant |
| 472 | no whole-model G2 exists for the 6-bit format: correctness is proven per kernel but nothing composes writers → arena → readers at one deck page geometry, so a wrong arena/pairing geometry would still ship green | `loom-optimized:tools/c2/kv6-window-plan-20261219/REPORT.md` §4 (blocker B2), `.../records/prearm-status.json` (17 KV carriers: 12 tested, 1 blocked, 4 with no own L1) | open: `kv6-g2-writer-20261219` produced a card-ready writer HSACO pair, not a chain |
| 473 | the L2 KL arm for the 6-bit format is designed but unarmed, and the number in circulation is not a measurement: `gate_x 0.675` is the *predicted* prescreen ratio against a 0.0028 gate, so real margin is ~1.3× and a FAIL is a live outcome | `loom-optimized:tools/c2/kv6-l2-plan-20261219/REPORT.md` (`PLANNED-UNARMED`, `records/l2-plan.json`), `.../kv6-l2-box-extension-20261219/REPORT.md` (`LOCAL-PREPARATION-COMPLETE / CARD-STILL-REQUIRED`, `records/box-extension.json`), prediction from `.../kv6-prescreen-20261218` | open: the instrument is complete locally (four real five-file arms); needs one card day on strix-play |
| 474 | `check_pairing_kv6.py` validates only that a buffer's dtype family matches the operand it feeds, so whole-kernel-class **addressing** defects are invisible at generation time — all three far-reader defects (stray head term, double-counted group offset, wrong element order) passed it and were caught only by an oracle | `loom-optimized:tools/c2/kv6-apu-port-fix-20261219/check_pairing_kv6.py`, defects D1/D1b/D2 in `.../kv6-reader-far-fix-20261219/REPORT.md` | open: needs an addressing-pairing mode (computed byte ranges vs declared views/blocks, or a static alias oracle); every reader campaign re-derives addressing by hand today |
| 475 | hardcoded paths in shared harness code, in three shapes: `gen_kv6_apu.py:83` sets `TMPDIR = Path("tmp")` and never creates it (every compile then dies with `[Errno 2]`, costing a full 315 s + 9 s + 266 s regeneration cycle); `:1719` stamps `kv6-apu-port-20261218` into the generated program's comments and `MARK` whatever campaign is building; and `build_record.py` pins its own directory with a literal `ROOT=` instead of `Path(__file__)`, so **running a copy of a harness rewrites the parent campaign's record** (one observed incident, file re-verified byte-identical after restore) | `loom-optimized:tools/c2/kv6-apu-port-fix-20261219/gen_kv6_apu.py:83`, `:1719`; `.../kv6-optimized-combine-20261219/build_record.py`, `.../kv6-q1-safe-verify-20261219/build_record.py`, `.../kv6-reader-far-fix-20261219/build_record.py`, `.../kv6-reader-span-20261219/drive.sh` | open: three one-line fixes plus one policy (derive, never copy an absolute path). Same class as row 466 (`test_loom_bridge.py` `/tmp` workdir) |
| 476 | HSACO staging layout varies across **six** patterns — `records/`, `compile/` + `runs/<arm>/`, `base/`\+`candidate/compile-reports`, `compile/<arm>/compile-reports` + `l1/<target>/…`, `runs/<def>/<variant>/`, `staged/<case>/r1/` — so no single glob binds one program's code objects, which blocks `docs/51` regeneration for the 6-bit programs and any provenance gate | `loom-optimized:tools/c2/kv6-writer-l1-clean-20261219/records/`, `.../kv6-reader-span-20261219/compile/`, `.../kv6-q1-safe-verify-20261219/{base,candidate}/compile-reports/`, `.../kv6-final-candidate-20261219/compile/base/compile-reports/` + `.../l1/far/…`, `.../kv6-q2q4-opt-20261219/runs/q2/base/`, `.../kv6-comparator-hardening-20261219/staged/` | open: `drive_l1.sh` cannot be copied between campaigns verbatim (it stages a 6-file subset and omits `u_codes.raw`); the fix is a documented layout, not another script |
| 477 | record hygiene on the 6-bit campaigns: provenance shas printed where artifact shas belong (`kv6-reader-q1-20261219/REPORT.md` cites `ae5e3bd3…`, an int8-era hash, as its comparator sha — the file hashes `9f43c537…`), 6 of 16 records carry no §7 claim word, and two verdict labels (`blocked`, `candidate_ready_for_window`) sit outside the §7 vocabulary | `loom-optimized:tools/c2/kv6-reader-q1-20261219/REPORT.md`; findings F8/F10/F13 in `.../kv6-l1-audit-20261219/REPORT.md` | open: mechanical — the audit ships the sed script. This is the class `gate/derive.py` exists to kill; see row 478 |
| 478 | `loom-optimized/gate/` has no provenance checker: it ships `derive.py`, `check.sh`, `claims/measurements/receipts/renderings.json` and `update_gate.py`, and `receipts.json` holds **9** registered receipts, all `20261206`-era — none for any 2026-12-19 campaign | `loom-optimized/gate/` (listing verified 2026-12-19 07:2x), `loom-optimized/gate/receipts.json` | open: needs `gate/provenance-check.py` — for every `tools/c2/*/records/*.json` declaring `inputs` / `program_sha256` / `provenance`, re-hash each path, fail on the first mismatch, print `ok N pins`. The one campaign that does this manually (63/63 shas, `.../kv6-l1-audit-20261219/records/audit.json`) shows the check is cheap |
| 479 | `loom-optimized:docs/` holds 62 documents with **no index**: `docs/INDEX.md` does not exist (verified by `ls`), so the task's premise that it does is false, and the gate renders only `docs/BENCH-RECORD-20261206.md` — a campaign can be cited by three documents and still be unregistered | `loom-optimized:docs/` (62 files, verified), `.../gate/renderings.json` (`"tables": []`, prose exemptions only), `.../gate/check.sh` | open: the model to copy is `lean-kernel:docs/INDEX.md` — generated by `scripts/docs-index.py` from each doc's front matter and diffed in CI ("Generated artefact — do not edit by hand"), so it cannot drift |
| 480 | no `docs/23`-class L1 fixture exists for **any** `nc_*` (NemoChonk) kernel, so every kernel candidate from the review — C1 `hc_fused` included — is blocked at verification step 2 whatever its design | `loom-optimized:tools/c2/nemochonk-kernel-review-20261219/REPORT.md`, `.../nemochonk-kernel-opt-20261219/REPORT.md`, `.../nemochonk-lowhanging-20261219/REPORT.md` | open: a `docs/23` entry for the `nc_*` family is the prerequisite for all kernel work on that model |
| 481 | NemoChonk report defects: `nemochonk-profile-analysis-20261219` §4 still divides a measured rate into a **43.8 TFLOP/s i8-WMMA peak that kernel does not use** (all 1,322 `vector.mma` sites are `vector<16xf16>`) — a retraction that lives only in `nemochonk-kernel-review-20261219` findings; `nemochonk-agent-slow-20261219/records/session-analysis.json` stores two plateau values (`196608` and first-mismatch `159,744`) and the report prints only the second; `nemochonk-prefix-window-20261219` ran 10 windows but keeps 5 `restore.txt` | `loom-optimized:tools/c2/nemochonk-profile-analysis-20261219/REPORT.md` §4, `.../nemochonk-agent-slow-20261219/records/session-analysis.json`, `.../nemochonk-prefix-window-20261219/` (its own §6 says re-running a deck replaces that evidence directory) | open: three documentation fixes; none invalidates a measured number (see also row 467, the inkling `draft_depth 3` counterpart) |
| 482 | four 2026-12-19 lanes have no REPORT.md — two finished with their evidence absorbed by another campaign (`nemochonk-prefix-test-20261219`, `nemochonk-profile-20261219`), two in flight with `work/` populated and `records/` empty (`kv6-chain-writer-far-20261219`, `kv6-reader-far-20261219`) — so `ls` cannot tell abandoned from in-progress, and AGENTS §3 (records committed before the document that cites them) is unverifiable for them | `loom-optimized:tools/c2/{nemochonk-prefix-test,nemochonk-profile,kv6-chain-writer-far,kv6-reader-far}-20261219/`; plus `tools/kv6-optimized-combine-20261219` — a 0-byte file at the `tools/` root left by a relative-path write | open at 07:25 (two lanes are running); the stray 0-byte file is a commit-or-delete call, precedent `loom-optimized:.gitignore` `/work/neg2/` (ignore with the reason written down) |

## 3 · Proposed amendment to **row 458** (rows are amended, not deleted)

Row 458's `state` reads *"open: mechanism amplification unexplained (measured e2e +8.032 % stands,
order bias ruled out; q1 kernel-time share per arm still unmeasured)"*, and its `what` asserts the
gain *"is 3.2-3.9x what the -4.73% wave-instruction delta predicts"*.
`loom-optimized:tools/c2/apu-scaleout-mechanism-20261219/REPORT.md` (+ `records/analysis.json`,
re-runnable via `derive.py`) refutes the framing: the 3.2–3.9× is not a measurement but a **choice**
of attention share inside the inherited fp8-era 44–54 % band, and for any share ≤ 1 the instruction
account caps the explainable gain at **1.69×** — while at the band's own 0.36 share it predicts
−2.89 %, the opposite sign of the measured +8.032 %. Two stream-matched windows give +0.047 % for a
−1.056 % instruction cut and +0.064 % for a −20.057 % cut, so the model does not even order the
effects correctly. The cited figures also came from an older document than the row cites
(`APU-TIMING-20261202.md`:158-161 says −4.71 % / +0.047 %).
**Proposed replacement `state`:** `refuted for the instruction×share account 2026-12-19
(kv6-night-docs-20261219): ceiling 1.69x at any share <= 1 and wrong-signed at 0.36; +8.7 % slowness
of 5ade575f holds only on the stream each build itself produces (n_eff = 1 across 16 "pairs"). One
paired S1 capture of both arms settles it and doubles as the window plan's arm-A ground truth.`
This also closes the read-outs in rows 455 and 457 that depended on the same framing.

## 4 · Deliberately **not** filed (subjects already covered by rows 440–467)

Rows 440–467 were read in full this session. These 2026-12-19 findings already have live rows, and
duplicating them would be the failure mode the file's own rules exist to prevent: `5ade575f`
determinism and the deploy preflight (441, 442); deploy-ledger anchors (443, 465); the int8
`compare_q1.py` tolerance class (449, cited by row 468); the int8 source's dead `q1_far_sharepos`
transform (450) and compiler-internal address arithmetic (451); the scale_out review family
(455, 456, 457, 458 — handled by the amendment in §3); the int8 q2/q4 L1 gap (459, cited by row 469);
the window2/window3 analyzer-gate class (453, 461); `run_bridge.sh` relative-path refusals (452,
464); `test_loom_bridge.py`'s `/tmp` workdir (466, cited by row 475); the inkling `draft_depth 3`
loss (467, cited by row 481); and the docs/51 duplicated-header fix (444).
