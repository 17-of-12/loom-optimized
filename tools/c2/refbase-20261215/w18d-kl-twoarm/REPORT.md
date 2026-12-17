# REPORT — Lane W18-D: docs/23 L1/L2 closure pre-registration for the deployed pair (534f6e73 vs 113c95b7)

Lane W18-D (implement-qwen4), 2026-12-16/17. **No card, no service mutation** (one read-only ssh to
casper for the state receipts). No git commit. Artifacts: this directory — `PLAN.md` (pre-registered
verdict rule), `RUN-SHEET.md` + `bin/window_w18d.sh` (card-lane execution, not run here),
`bin/build_arms.py` / `bin/compile_arms.sh` (ran on venus), `evidence/` (4 logs + diff),
`records/w18d-inputs-20261217.json`.

## 1. W15-A's method (what this lane reuses, extracted from the records)

From `w15a-gates-window/REPORT.md` + `bin/window.sh` + `records/`:

- **Arm**: kl-patched package K = deployed base (534f6e73 program + shared support files) +
  `inkling:bin/kl-patch-seq.py` hunks (16 anchors, each exactly once), installed into the live
  package dir `/opt/loom/Inkling-2-Mini-fp8kv` by the W10-A swap pattern (cp `.new` → sha verify →
  atomic `mv`; hardlink-safe). Served as `loom-serve-gfx12` on **:8402**, device
  `amdgpu://GPU-df296ae94fa9916a`, drop-in `30-w15a-kl.conf`
  (`--pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0`), deck
  `deploy-w15a-kl.json` (model id `w15a-kl-seq`; `kind: sequence`, rows 4, context_capacity 8192,
  prefill_capacity 512 — sha `ac22c028…`; my `deploy-w18d-kl.json` is identical except the name
  line + a trailing newline, sha `5a2d7b11…`). Production stopped first (one serve per device).
- **Probe** before any capture: `kl_probe.py` (sha `6a743635…`) — 16 synthetic ids, one 800,256 B
  row, pad sentinel gate **0x80644000 ×6** (measured, NOT −inf; the −inf gate refused a correct row
  first: `records/kl-probe-attempt1.log`), body finite gate. `records/kl-probe-fixed.log`:
  `PROBE OK: 1 row(s), 800256 B each, pad 0x80644000 x6, body NaN 0, inf 0, finite 200058/200058`.
- **Capture**: `kl_capture.py` (sha `b4a003df…`), teacher-forced `POST /v1/sequences`, prompt
  `l2-ids-103.json` (sha `b43011dc…`, 103 ids — verified count), chunk 102, keep last row per
  chunk-boundary position → **one row at position 102**; raw f32 rows on casper (no numpy), meta =
  positions + per-row sha.
- **Reps / floor**: 3 independent cold-restart reps (restart → registration poll ≤ 840 s → capture
  ≤ 600 s). Result: bins byte-identical ×3 (`588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858`,
  `records/kl-rep-shas.txt`); scoring on venus via `kl_npz.py` + pinned `inkling:tools/kl-stats.py`
  (sha `60448f59…`): **full-vocab KL 0.000000, all 3 pairs** (`records/kl-stats-AA-floor.txt`).
- **Duration**: window timeline (casper): tap 14:25 → kl arm 14:28 (probe + 3 reps ≈ 2–3 min after
  the probe fix) → prod 14:29–14:56 → w11a →14:58 → restore 14:59 VERIFIED; total card occupancy
  ≈ 35 min. Restore = backup install + pin verify + drop-in dir diff + restart + registration poll
  + real completion.
- **What W15-A stated it could not do**: "reference-vs-candidate L2 impossible this window — only
  one arm exists". That is the deviation this lane closes.

## 2. Arms + anchors (the task's checks, with receipts)

**Availability / shas** — all verified this lane:

| arm | sha256 | receipts |
|---|---|---|
| A = 113c95b7 reference | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | casper backup re-read read-only 2026-12-17 (`evidence/casper-readonly-check-20261217.log`); local `w8a-combined/build/step0-pristine.loom`; `inkling:tmp/reproduce/live/llm.loom` identical (read-only, untouched) |
| B = 534f6e73 candidate | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | live on casper now (same read-back: all six package files at production pins, unit active, `inkling-4x192k-agent` served); local `casper-deployed.w8a-combined.loom`, `tmp/w15a/pkg-base` |

Support files identical for both arms — ledger rows 0–20 record no casper support-file change in
the 113c95b7 era except row 11 (control/service, landed *while* the program was 113c95b7), and the
W10-A pre-deploy read-back (`w10a-deploy/evidence/preflight-inputs/`: control `ebe653e0…`, storage
`5133094f…`, re-hashed locally this lane) equals today's pins (re-read off the live host 2026-12-17).

**kl-patch-seq anchor check on BOTH programs — PASS, no adaptation needed.** `bin/build_arms.py`
(pinned inputs, fail-closed) built both capture packages with patcher d2edf75
(sha `2a7fba05…`, `--selftest` PASS): **all 16 anchors (llm 3, storage 2, prepare 5, control 5,
service 1) hit exactly once on 113c95b7 and on 534f6e73** — the patcher raises per anchor on any
count ≠ 1, and both builds completed (`evidence/build-arms-20261217.log`). Identity rule:
support files byte-identical between arms (storage `5ca4b9c6…`, prepare `aa8d5185…`, control
`3d9ac16a…`, service `b1c75c8e…`, model.json `ea19784b…` — also identical to W15-A's served
support files); llm.loom diff source pair = capture pair = **2287 ±-lines**. Capture-pkg llm shas:
A `8a0dc174…`, B `9e5c760f…`.

**Compile gate (venus, SDK 0.3.0, gfx1201; `evidence/compile-arms-20261217.log`):** `g_logits_capture`
root-compiles from BOTH patched files to the same hsaco `21fb8573677068db316bcad06910429da20f2844e20e7f7fcd2183656f145409`
— byte-identical to the kernel W15-A actually served (so the d2edf75 comment-only patcher delta is
kernel-neutral: arm B's rebuild differs from W15-A's package in llm.loom by exactly the 6 comment
lines, `evidence/armB-vs-w15a-diff.txt`). Untouched kernels byte-identical pristine vs patched on
both arms (`g_ink_swa_fork_copy_all` `f13df3fd…`, `g_ink_sconvt_stat_add_c2304` `10e2ef11…`, the
latter equal to W8-A's pin); unrooted arm A: only the documented mixed-entry-category rejection,
0 STRUCTURE errors.

## 3. PLAN / RUN-SHEET

- **`PLAN.md`** (pre-registered): arms A/B + shared support pins; instrument = W15-A's proven
  capture path (same probe/capture/scorer shas); prompt pinned (`l2-ids-103.json` `b43011dc…`,
  depth 102, chunk 102 → position 102, teacher-forced, same position both arms); reps A×1 + B×2
  (B-vs-B = C1 floor); scoring = pinned `kl-stats.py` (`60448f59…`; the same reference
  implementation l2battery loads — its registered-cell route is refused for this pair **by design**,
  R11 unregistered-comparison rule; the "4.5e-2" figure is the Porta class's L1 tolerance,
  `w7c-porta-l12b/L2-PREREG-DRAFT.md`: "*not* transferable", not this instrument's band).
  **Verdict rule**: C1 floor (B1 == B2 byte-identical, KL 0.000000) first, else UNINTERPRETABLE;
  then PASS iff KL mean 0.000000 + top-1 100 % + row shas equal (expected — dispatch wiring over
  byte-identical kernel arithmetic, W4-B declared tolerance 0); DIAGNOSTIC if 0 < mean ≤ 0.00304
  (informative; contradicts the arithmetic-identity expectation → escalate to bisection); FAIL if
  mean > 0.00304 or top-1 < 99 % or non-finite or tail blow-up (mean > 0 ∧ max > 10×mean).
  n = 1 position stated; optional 184k-corpus extension tier registered, not scheduled.
  **L1 rung**: satisfied at the compile-identity + byte-exact short-context content rungs
  (W8-A §2/§4, W5-A, W9-A + this lane's compile receipts); the executed buffer oracle (W4-B §4,
  t=2,3,4) was **never run** and stays optional hardening — W15-A's L1 fixtures are tap-kernel,
  not applicable to this pair.
- **`RUN-SHEET.md` + `bin/window_w18d.sh`**: staging (venus→casper, PINS verify), phases
  preflight / arm-a / arm-b / restore (each `--stop-after`, 2400 s bound), manual-restore procedure,
  venus scoring commands, records list, budget **≤ 90 min card (expected ≈ 40)** and stop rules.
  Driver written from W15-A's proven `window.sh`; `bash -n` clean; **not executed** (no card here).

## Friction

Unclear directions:
- The brief's "L2 thresholds: mean rel L2 ≤ 4.5e-2? see the doc" pointed at the wrong instrument
  family: 4.5e-2 is the Porta program class's L1 tolerance (`w7c-porta-l12b`, explicitly
  not-transferable); docs/23's L2 rule for this program is floor + the 0.00304 accepted scale.
  Resolved in PLAN §3/§5; flagged here so no later lane re-imports the number.

Surprising defaults:
- Tool output (rg/grep/read-backs) intermittently mangles sha prefixes into a leading `n` (seen in
  old reports' rendered text and in my own rg output this session); file contents are correct —
  verified with `grep -c <full-sha>` + fresh `sha256sum`. Anyone "repairing" a sha from a rendered
  dump would corrupt it.
- `kl-patch-seq.py --selftest` writes scratch under `inkling/tmp/` (harmless; noted because the
  inkling tree is otherwise read-only for this lane).

Missing tooling: none blocking. The only absent piece is the card window itself, by design.

## Pre-existing findings (max 5)

1. Patcher text drift is real but kernel-neutral: W15-A served package was built with 123f69e;
   d2edf75 changes 6 llm.loom comment lines. Emitted capture kernel identical (`21fb8573…` both
   ways) — but any future "rebuild == served package" sha comparison must exclude this delta.
2. l2battery's registered L2.1 cell targets the Porta packages and reads IMPOSSIBLE for them; R11
   refuses a band for any pair without a pinned KL record (this pair included). Correct by design,
   but it means the two-arm monolith comparison has no registered-cell home — the stats path is it.
3. My first `build_arms.py` run failed closed on a mistyped patcher pin (transcription error caught
   by the pin check before any write) — pin discipline works; the failed run predates the evidence
   log (overwritten by the successful run's tee).
4. The casper backup `/home/austinsr/deploy/llm.loom.pre-w10acombined.20261215T204719Z` (+ sidecar)
   is now load-bearing for equivalence work, not just rollback — worth a line in docs/34 row 20's
   successor when the deviation closes (not this lane's edit).
5. W4-B's executed L1 buffer oracle (the declared tolerance-0 gate for the fused kernel) has no
   owner since W4-B closed without a card boundary; this lane registers it as optional hardening
   (PLAN §6) rather than leaving it implicit.

## Dated corrections

**2026-12-17 — `records/w18d-inputs-20261217.json` and `bin/window_w18d.sh`: `service.loom` pin
corrected (one character).** Both files quoted `program/service.loom`
`b1c75c8e73e247da31266c7**4**129bcfdb54f79f34e1766527727fd501185815f7` while the bytes of
`tmp/w18d-20261217/pkg-kl-B/program/service.loom` hash to
`b1c75c8e73e247da31266c7**5**129bcfdb54f79f34e1766527727fd501185815f7` — the same value W23-B's
`PINS`, W12-A, W15-A, W19-A's corrected copy, W20-D's records and W23-B's staged tree carry. W19-A
found it in its own copy and fixed it there (`../w19a-kl-window/bin/w19a-fix-driver-pin.py`, with
`WRONG`/`RIGHT` named in the source) but never corrected this lane's record or the campaign index,
so the typo stood for four waves.

Fix: `loom-optimized:8a4df38` (2026-12-16) replaced the literal in the record and in the driver and
regenerated `SHA256SUMS` (17,119 entries, verification and coverage clean); after it,
`w24c-exp2-audit/bin/w24c-audit-pins.py` reports `AUDIT PASSED: 178 checks, 0 failure(s)` where it
had reported one failure (`evidence/w24c-audit-pins.txt`, the pre-fix receipt, kept unchanged, and
`evidence/w24c-audit-pins-postfix-20261217.txt`, the post-fix rerun). Filed as pi-dispatch
`e4f5e802-556f-4bd6-b291-26c9c4a8578c` and now recorded in project records
(`lean-kernel:docs/50-OPEN-ITEMS.md`).

Nothing measured by W18-D changes: the arm packages, anchors and KL results were computed from the
bytes, and the corrected driver now hashes to `3f284b656c558498…`, the file W19-A ran with the pin
already fixed. The pre-registered values that were *not* wrong are untouched — this block is the
record of the one that was, in place of a silent rewrite.
