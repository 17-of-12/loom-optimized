# RUN-SHEET-AUDIT — Lane W24-C: audit and fixed command set for the W23-B EXP-2 window

**Lane:** W24-C (implement-halogen), 2026-12-17. No card, no service; venus-only work plus one
read-only ssh read-back of casper.
**Audits:** `tools/c2/refbase-20261215/w23b-exp2-logit` — the W23-B lane that built the EXP-2
logit-hash artefacts (arms A/B/C on one `pkg-kl-B`) and pre-registered the window in its
`RUN-SHEET.md` (§0–§9) but never ran it.
**Precedent:** `../w23d-w22d-audit/RUN-SHEET-AUDIT.md` (W23-D auditing W22-D). Same shape, same
reason for existing: re-run the lane's own checks, find the blockers the lane's own checks
cannot see, and publish a **fixed command set** here rather than rewriting the audited lane.
**Verdict:** the artefacts are sound (177 pin checks, one real defect, §2/F1) but **the window
cannot be run as written** — `RUN-SHEET.md` §2 and §3 contain four commands that fail or silently
do nothing. All four are reproduced here and fixed in `w24c-exp2-audit/bin/`; §4 is the command
set to actually run.

---

## 0. What was re-run, and what it said

| # | check (all read-only w.r.t. W23-B) | result | evidence |
|---|---|---|---|
| 1 | `w24c-audit-pins.py` — recompute all 41 PINS literals with hashlib and compare against every file that quotes them (PINS, driver, stage-check, ids receipt, stage-check receipt, campaign index, live casper) | **177 checks, 1 failure** (F1) | `evidence/w24c-audit-pins.txt` |
| 2 | W23-B's own `w23b-stage-check.sh`, re-run with `MIRROR=` pointed into this lane | **STAGE-CHECK PASS**, byte-identical to W23-B's committed receipt | `evidence/w24c-stage-check-pristine.txt`, `evidence/w24c-stage-check-pristine-20261217.json`, `work/stage-mirror-pristine/` |
| 3 | all four `--selftest` tools, re-run on the audited copies (system python 3.14.4 **and** the `tokenizers 0.21.0` venv), plus `kl_npz.py` run on a real W20-D capture | **ALL PASS** (14 PASS lines) | `evidence/w24c-selftests.txt` |
| 4 | `w23b-build-ids.py` re-run end-to-end against the shipped ids + the W22-A G-id-1/G-id-2 gates | **PASS** — rebuild reproduces every shipped id byte-for-byte; G-id-1 `[33375×4]` MATCH, G-id-2 1010 == service 1010 MATCH | `evidence/w24c-selftests.txt` §3, `work/ids-rebuild-receipt.json` |
| 5 | casper read-back (ssh, no writes): unit state, `/opt/loom/Inkling-2-Mini-fp8kv/*`, drop-ins, live deck, listener, `sudo -n`, disk | **active**, all six prod files + 2 drop-ins + live deck match the task facts and W23-B's pins; 115 306 220 KB free | `evidence/casper-live-20261217.txt` |
| 6 | this lane's `w24c-stage-check.sh` — W23-B's check + the **fixed** driver + two negative tests | **PASS** | `evidence/w24c-stage-check-fixed.txt`, `records/w24c-stage-check-20261217.json` |
| 7 | D1 repro (as-shipped vs fixed dispatch) and fix parity (pin literals) | reproduced; pin set identical | `evidence/w24c-d1-repro.txt`, `evidence/w24c-fix-parity.txt` |

W23-B's committed stage-check receipt vs this lane's re-run (the parity question):

```
field                W23-B committed                     W24-C rerun            verdict
verdict              STAGE-CHECK PASS                    STAGE-CHECK PASS       SAME
staged_driver_sha256 78379f27aaf24d15aae785ccb11ee12bbc01652a3be2fdf931a7…     SAME
source_driver_sha256 b4f958fb6d276287dd0fd6f9ab042b1941cb532a47e0ffae42fb…     SAME
pins entries         17 vs 17                                                  IDENTICAL
mirror tree          only log/driver.log differs (the two runs' own log lines)  expected
```

---

## 1. Artefacts audited (sha256, as measured 2026-12-17)

| artefact | W23-B value | independent check |
|---|---|---|
| `bin/window_w23b.sh` (source) | `b4f958fb6d276287dd0fd6f9ab042b1941cb532a47e0ffae42fb4283ec197324` | PINS + stage-check receipt + §6.1 of the audit |
| `bin/window_w23b.sh` (staged, `PIN_MULTI` substituted) | `78379f27aaf24d15aae785ccb11ee12bbc01652a3be2fdf931a7…` | reproduced in `work/stage-mirror-pristine`, byte-identical |
| `bin/w23b-stage-check.sh` | `940fee0d…` (PINS) | re-run from source, PASS |
| `bin/w22b-kl-multi.py` | `acf67b346fbb450349b88322706aac828ef84efc27e72d30068e53a044e45adb` | re-hash + `--selftest` PASS |
| `bin/w22b-rowdiff.py` | `c7e2762d…` | re-hash + `--selftest` PASS |
| `bin/w23b-dedupe.py` | `67ac4d5b…` | re-hash + `--selftest` PASS (both interpreters) |
| `bin/w23b-meta-convert.py` | `564a38a5…` | re-hash + `--selftest` PASS (both interpreters) |
| `bin/w23b-build-ids.py` | `e0dff77e…` | re-hash + end-to-end rebuild of all 7 ids files |
| `bin/deploy-w22b-kl-rows4-p4096.json` (deck B) | `ff03baf4ae68154f…` | re-hash; `definition` re-parsed: `kind sequence, rows 4, context_capacity 16384, prefill_capacity 4096` |
| `bin/deploy-w22b-kl-rows1-p4096.json` (deck C) | `a39c458e…` | re-hash; `rows 1, max_sessions 1, context_capacity 16384, prefill_capacity 4096` |
| deck A = `../w18d-kl-twoarm/bin/deploy-w18d-kl.json` | `5a2d7b11b4a063a1…` | re-hash at the path W23-B names; `w18d-kl-seq, rows 4, context_capacity 8192, prefill_capacity 512` |
| 6 ids files + `w22b-base-ids.json` | PINS §2 | re-hash **and** rebuild (G-id-1/G-id-2 gates MATCH) |
| `pkg-kl-B` six program files | `9e5c760f / 5ca4b9c6 / aa8d5185 / b1c75c8e(6c75) / 3d9ac16a…` + `model.json ea19784b…` | re-hash at `tmp/w18d-20261217/pkg-kl-B` |
| live casper (prod program ×5, model.json, 2 drop-ins, live deck) | `534f6e73 3a111c8a ebe653e0 a390abcf 5133094f 00c66e64 / 7c5804bf 4aa49897 / 7581042b` | ssh read-back, §6 of the audit — all match |

---

## 2. Findings

Severity order. **D1 is the reason this lane exists**: it would have burned the card window and
produced nothing.

### D1 — blocker: the three documented arm-phase commands are silent no-ops
`window_w23b.sh:53` declares `PHASES="preflight install arm-a arm-b arm-c restore"` (dashes, and
the header comment at lines 31–36 names them the same way) but the arm functions are defined as
`arm_a()` / `arm_b()` / `arm_c()` (underscores, lines 340/355/404 of the source), and `do_phase`
(line 297) invokes the **phase name as a command**:

```bash
do_phase() { local p=$1; if phase "$p" || [ "$STOP_AFTER" = all ]; then log "PHASE $p START"; "$p"; log "PHASE $p DONE"; fi; }
```

With `set -u` and no `set -e`, `arm-a` resolves to nothing: bash prints
`bash: arm-a: command not found` (rc 127), `do_phase` then logs `PHASE arm-a DONE`, and the arm is
skipped in silence. So every one of `RUN-SHEET.md` §3's arm commands
(`--stop-after arm-a|arm-b|arm-c`) would complete, `WINDOW COMPLETE` would print, and **zero
capture rows would exist** — the exact W19-A `rc=127` class W23-B cites as a lesson learned.
Reproduced in `evidence/w24c-d1-repro.txt` (as-shipped shape → `command not found`, `rc=0`).
`--stage-check` cannot see it: that mode returns before the dispatcher.

**Fix (in `w24c-exp2-audit/bin/window_w23b.sh`), two ways so the class cannot recur:**
(a) functions named exactly as the phases — `arm-b() {` — which is the convention W20-D's executed
driver and both W23-D fixed drivers use (`arm-b()`, `arm-ofp8()`);
(b) `do_phase` refuses any phase that names no function, and a new `check_phases()` validates the
whole `PHASES` table from **both** the `--stage-check` path and the dispatcher.
Measured: the fixed driver's `--stage-check` passes, and renaming `arm-b` back to `arm_b` in a
variant makes it fail with `FAIL-CLOSED: PHASES lists 'arm-b' but no function 'arm-b' is defined`.

### D2 — high: the §2 staging commands fail on casper
Two independent breaks in the same block (`RUN-SHEET.md` §2):

* **D2a `mv` onto itself.** `scp -r "$W23/work/stage-mirror" host:/home/austinsr/w23b-$TS/stage-tree`
  then `mv /home/austinsr/w23b-$TS/stage-tree /home/austinsr/w23b-$TS`. The destination is the
  source's own parent, so `mv` renames `…/$TS/stage-tree` → `…/$TS/stage-tree`:
  `mv: '…/stage-tree' and '…/stage-tree' are the same file`, rc 1 (measured locally). Staging
  stops after the copy has already landed.
* **D2b wrong cwd for the pin check.** `cd /home/austinsr/w23b-$TS && sha256sum -c stage/PINS`
  resolves PINS' paths (which are **relative to `stage/`**: `pkg-b/program/llm.loom`,
  `ids1-512.json`, `kl_probe.py`, …) against `$TS`, giving 17 × `No such file or directory` and
  rc 1 (measured on the mirror) — `echo PINS-OK` never runs. The driver itself does it correctly:
  `( cd "$WORK/stage" && sha256sum -c PINS --quiet )`.

**Fix:** one `scp -r` **without** the `mkdir`+`mv` dance, and the check from inside `stage/`
(§4). Not exercised on casper (this lane is read-only there); both halves were measured on the
local mirror, whose layout §2 itself declares *is* the staging layout.

### D3 — medium: no free-space probe in the driver
`df` appears nowhere in `window_w23b.sh`; the driver stops production in `install` and only meets
an out-of-root later, at `install_file`'s sha compare — i.e. with the service down. This is the
W22-D blocker W23-D audited (their D1: `df -PK` is rejected by GNU coreutils, the probe returned
empty, the gate died with a bogus "insufficient disk") and fixed in both their drivers, but the
fix never propagated to W23-B. `--stage-check` skips `preflight`, so nothing tests it pre-window.
**Fix:** `MIN_FREE_KB=${MIN_FREE_KB:-4194304}` (W22-D/W23-D's 4 GiB) +
`df -k "$WORK" | awk 'NR==2{print $4}'`, with a non-numeric probe naming itself
(`disk probe failed: df -k … -> ''`) instead of masquerading as "insufficient disk". Casper today
has 115 306 220 KB free (`evidence/casper-live-20261217.txt`) — the gate passes; the point is the
next window.

### D4 — medium: per-phase host timeouts below the phases' own worst case
`RUN-SHEET.md` §7 fixes "host-driver timeout per phase = 2400 s" and §3 uses `timeout 2400` for
all six phases, while the same table bounds each capture at 600 s. Arm C is 4 reps × 4 captures =
16 captures ⇒ ≤ 9 600 s of capture time plus 4 cold restarts and an 840 s poll; arm B is 8
captures ⇒ ≤ 4 800 s. A 2 400 s ceiling kills those phases while they are still inside their own
protocol budget (W23-D's D3 was the same class — timeouts not matched to per-phase budgets).
**Fix:** the command set in §4 sizes each timeout from the driver's own bounds
(poll 900 s wrapper / 840 s inner, probe 120 s, capture 600 s × the phase's own count).

### F1 — the one real pin defect (filed as an investigation)
`records/pins-index-20261216.json` → `packages.pkg-kl-B_capture_live_arm.pins.program/service.loom`
is `b1c75c8e73e247da31266c7**4**129bcfdb…` while the bytes (and W23-B's `PINS`, the staged tree,
W12-A/W15-A/W19-A's corrected values, W20-D's records) are `b1c75c8e73e247da31266c7**5**129bcfdb…`.
The same typo'd literal also sits in `w18d-kl-twoarm/records/w18d-inputs-20261217.json:55` and in
the original `w18d-kl-twoarm/bin/window_w18d.sh` — W19-A documented and fixed it in its own copy
and never corrected the W18-D record or the index. **W23-B's own PINS, driver, stage-check and
mirror are all byte-correct** (`9e5c760f / 5ca4b9c6 / aa8d5185 / b1c75c8e6c75… / 3d9ac16a /
ea19784b`), so the W23-B window is unaffected; this is a stale index entry upstream of it. Filed
via `POST /api/v1/investigations` so it survives this session.
Full audit line: `[FAIL] index packages.pkg-kl-B_capture_live_arm.pins.program/service.loom — got
…6c74129… want …6c75129…` (the audit's only failure: `AUDIT FAILED: 177 checks, 1 failure(s)`).

> **Dated correction, 2026-12-17 (W25-C).** F1 has since been **fixed**: `loom-optimized:8a4df38`
> corrected the literal in the campaign index and in the two W18-D files, and the audit re-run now
> reports `AUDIT PASSED: 178 checks, 0 failure(s)`
> (`evidence/w24c-audit-pins-postfix-20261217.txt`; the original 177-check FAILING receipt is kept
> unchanged at `evidence/w24c-audit-pins.txt`, sha `4f1f8f34c9357e9c…`, and is what this section
> quotes). The index now carries a `corrections` entry naming the old value, the new value and the
> commit, so the fix is recorded in the file rather than only in git history. "filed as an
> investigation" in the heading is still true; "filed, not patched" (§7) no longer is.

---

## 3. Fixed artefacts shipped by W24-C

| file | what it is | sha256 |
|---|---|---|
| `bin/window_w23b.sh` | the fixed driver (D1 a+b, D3); content-identical to W23-B's apart from those two fixes | `ee1344078111202bfb98b45ec1f2115adcde91378eef1f3f8e63a18816c5d46e` |
| `bin/w24c-stage-check.sh` | one-command check of §0.2 + §0.6 (W23-B's check, the fixed driver, 2 negative tests, receipt) | `0f0769ab53773ecbfb8d157af165f1b4a5bb70cf9c8751c03a9318ab27e551c4` |
| `bin/w24c-audit-pins.py` | §0.1 (all pins, every quoting file, incl. the audit's own copy) → `evidence/w24c-audit-pins.txt` | `953ac867c524f90a46b55dfa50c8a199abbeacd578e1cbac66f81d8276fc0b8d` |
| `bin/w24c-selftests.sh` | §0.3 + §0.4, cwd-independent, both interpreters → `evidence/w24c-selftests.txt` | `1c7e110690b466183ceb7c849b08661b7f7f44ec067f60600c7b415a2609be8a` |
| `work/stage-mirror-pristine/` | W23-B's mirror rebuilt from W23-B's sources, unmodified | `78379f27` staged driver reproduced |
| `work/stage-mirror-fixed/` | the same tree with this lane's fixed driver staged in | `2b8a2357854d0a9c637c9724255d92e35e170ecb884200323d9688a9ee05f63e` |

**Fix parity** (`evidence/w24c-fix-parity.txt`): the full `diff -u` from `b4f958fb` to
`ee134407` plus the pin-literal sets — both drivers contain exactly the same **25** 64-hex
literals (set-hash `674b2b7420015210`), so the fix changed behaviour without touching a single
pin (the W23-D `w23d-fix-parity.txt` precedent).

---

## 4. Fixed command set (as-run, replacing W23-B `RUN-SHEET.md` §2–§3)

```bash
# ---- 0. on venus: every pre-window check in one command (fail closed HERE, not on the card) --
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w24c-exp2-audit
bash bin/w24c-stage-check.sh          # W23-B's check on a W24-C mirror + fixed driver + 2 tamper tests
bash bin/w24c-audit-pins.py           # 177 checks; the only failure is the filed F1 index typo

# ---- 1. stage (fixes D2a + D2b: one scp, no mkdir+mv; check from inside stage/) --------------
TS=$(date -u +%Y%m%dT%H%M%SZ); echo "$TS"        # ONE TS for the window and any retry
W24C=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w24c-exp2-audit
H=austinsr@192.168.4.15
timeout 300 scp -r "$W24C/work/stage-mirror-fixed" "$H:/home/austinsr/w23b-$TS"
timeout 120 ssh $H "cd /home/austinsr/w23b-$TS/stage && sha256sum -c PINS --quiet && echo PINS-OK"
timeout 60  ssh $H "cd /home/austinsr/w23b-$TS && ls -1 window_w23b.sh decks/ && sha256sum window_w23b.sh"   # expect 2b8a2357…
```

```bash
# ---- 2. on casper: the window (D1-fixed driver; timeouts sized per phase — D4) ---------------
cd /home/austinsr/w23b-$TS
timeout  600 TS=$TS bash window_w23b.sh --stop-after preflight   # prod up; pins, ddir, backups, disk
timeout 1800 TS=$TS bash window_w23b.sh --stop-after install     # stop prod; install pkg-kl-B (ONCE)
timeout 6600 TS=$TS bash window_w23b.sh --stop-after arm-a       # 4 reps × 2 captures   (≤4×1320+840)
timeout 6600 TS=$TS bash window_w23b.sh --stop-after arm-b       # 4 reps × (r1 + r2)    (≤4×1320+840)
timeout 11400 TS=$TS bash window_w23b.sh --stop-after arm-c      # 4 reps × 4 captures   (≤16×600+4×120+840)
timeout 1800 TS=$TS bash window_w23b.sh --stop-after restore     # prod back + pinned w20d-restore-verify
```

`--stop-after all` (no flag) runs the six in order; each phase re-validates its own preconditions,
so a phase may be re-run after a fix without restarting the window. **Between `install` and
`restore` the production service is DOWN** — that is the serialized card window; §5's abort path
is the only acceptable way to leave it early.

## 5. Abort / restore (W23-B §4, unchanged — it is correct)

```bash
sudo -n rm -f /etc/systemd/system/loom-serve-gfx12.service.d/30-w23b-kl.conf
cd /home/austinsr/w23b-$TS && for f in program/llm.loom program/control.loom program/prepare.loom \
    program/service.loom program/storage.loom model.json; do
  cp -p backup/$(echo $f | tr / _) /opt/loom/Inkling-2-Mini-fp8kv/$f.w23b-new
  mv /opt/loom/Inkling-2-Mini-fp8kv/$f.w23b-new /opt/loom/Inkling-2-Mini-fp8kv/$f
done
sudo -n systemctl daemon-reload && sudo -n systemctl reset-failed loom-serve-gfx12
sudo -n systemctl start loom-serve-gfx12
```
(or `TS=$TS bash window_w23b.sh --stop-after restore`, which adds the driver's own verification
and the pinned `w20d-restore-verify.sh`). Stop reasons to honour, verbatim from W23-B §4: pin
mismatch anywhere, probe refusal, capture refusal, 0-row capture, registration timeout, a second
loom-serve on the device, arm A's engine refusing >prefill submissions (→ documented
`kl_capture.py` fallback or stop).

## 6. After the window (venus scoring, W23-B §5 — audited, unchanged)

`w23b-dedupe.py` → `w23b-meta-convert.py` → `w22b-rowdiff.py` → `kl_npz.py` (W20-D's pin
`ab319690`, exercised in `evidence/w24c-selftests.txt` on a real W20-D capture), the W22-A tie-out
optional; records per W23-B §6 before any document cites a number. Nothing to change here.

## 7. Open / not verified by this lane

* The §4 staging commands are measured locally (mirror) but **not executed on casper** — this lane
  was read-only there. The first real run of `w24c-exp2-audit/bin/window_w23b.sh` on the card is
  still the acceptance test for D1/D2/D3, which is exactly the W23-D position their RUN-SHEET-AUDIT
  left too.
* W23-B's `REPORT.md` verdict text is not re-derived here (no EXP-2 experiment was run); this lane
  audits artefacts and runnability, not the EXP-2 science.
* F1 is filed, not patched in place: correcting `records/pins-index-20261216.json` rewrites
  another lane's record, which W23-D's precedent handles as an investigation rather than an edit.
  *(Dated correction, 2026-12-17: it has since been patched — `loom-optimized:8a4df38`, with a
  `corrections` entry in the index and a dated block in `w18d-kl-twoarm/REPORT.md`; see §2 F1.)*
* Whether `arm_a`'s engine really chunks a 1025-id submission on the p512 deck (W23-B's named
  fallback) is untestable without the card.

## Friction

* **`set -u` without `set -e` hides exactly the class of bug D1 is.** Every driver in this family
  has the same shape; the `check_phases()` guard added here is the pattern worth standardising in
  `tools/c2/windowlib/`, so a new driver cannot ship with a PHASES/function name mismatch.
* **W23-B's check suite has no way to test its own `RUN-SHEET.md`.** §2's staging commands exist
  only as prose and two of them are wrong; W23-D hit the same and also had to publish commands
  rather than checks. A `stage-check` that renders and dry-runs the §2 block (locally, into a temp
  dir) would have caught D2 without any ssh.
* **No shellcheck.** None of the four drivers in this family pass cleanly (dashed function names,
  `$(echo $f | tr / _)` style) and shellcheck reports the D1 class mechanically; running it in
  `bin/test` would prevent recurrence.
* Nothing else: the task's file list was exact, and `recall` covered everything the compaction
  dropped.
