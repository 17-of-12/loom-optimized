# RUN-SHEET — Lane W23-B: EXP-2 logit-hash window (arms A/B/C on one pkg-kl-B)

> **SUPERSEDED 2026-12-17 — W24-C audit (`../w24c-exp2-audit/RUN-SHEET-AUDIT.md`).**
> **§2 (staging) and §3 (window commands) are not runnable as written; the per-phase
> timeouts in §7 are undersized.** Run this window from the audit's **§4 (fixed command
> set)** instead: it stages the **fixed driver** (`../w24c-exp2-audit/bin/window_w23b.sh`,
> sha `ee134407…`; staged form `2b8a2357…` from `../w24c-exp2-audit/work/stage-mirror-fixed`)
> and sizes each phase's timeout from the driver's own bounds.
> Defects (audit §2, all reproduced in `../w24c-exp2-audit/evidence/`):
> - **D1 (blocker):** the shipped driver declares `PHASES="… arm-a arm-b arm-c …"` but defines
>   `arm_a/arm_b/arm_c`; `do_phase` invokes the phase name, so `--stop-after arm-a|arm-b|arm-c`
>   are silent no-ops (rc 127 swallowed under `set -u`, no `set -e`) — the window would end
>   "WINDOW COMPLETE" with **zero captures** (`evidence/w24c-d1-repro.txt`).
> - **D2a:** §2's `mv /home/austinsr/w23b-$TS/stage-tree /home/austinsr/w23b-$TS` renames the
>   source onto itself (rc 1); **D2b:** §2's `cd $TS && sha256sum -c stage/PINS` resolves the
>   stage-relative paths from the wrong cwd (17 × No such file or directory).
> - **D3:** the shipped driver has no free-space probe (`df` appears nowhere) — the W22-D/W23-D
>   4 GiB `df -k` gate never propagated; **D4:** §7's uniform 2400 s/phase is below arm B's
>   (≤4800 s) and arm C's (≤9600 s) own capture budgets.
> The fix is behaviour-only: both drivers carry the same 25 pin literals (set-hash
> `674b2b7420015210`; `evidence/w24c-fix-parity.txt`). **This lane's own files stay as shipped**
> (the audit lane does not rewrite the audited lane; W24-C's checks re-verify this lane
> byte-for-byte, including `w24c-audit-pins.py`'s source-driver sha against this lane's committed
> stage-check receipt). The original §2/§3/§7 text below is preserved unchanged as the audited
> record.

For a card lane on **casper GPU 1** (`loom-serve-gfx12`, :8402). Design pre-registered in
`../w22b-logit-export/REPORT.md` §4 (frozen; verdict rules §4.5 are the scorer's, not this
sheet's — **not re-registered here**). This sheet is the execution: stage, serve, capture,
restore, verify. **Not run here** (this lane had no card). Budget: **≤ 90 min card occupancy**
(REPORT §4.6 estimate 25–35 min; W20-D's whole window was 58 s of service time + swaps),
2400 s host-driver timeout per phase, venus scoring ≈ 10 min, no card.

Hard rules: one `loom-serve` per device (production stopped before any arm); never GPU 0,
never `loom-serve-qwen35`, never `casper-gpu-api`; every phase fail-closed on pins; `timeout`
on every poll/capture; evidence committed to this lane's `records/` before any document cites
it. Paired-measurement form: stop, serve scratch, measure, restore, verify — restore is
mandatory (§8). Serialisation: run only when no other card window is live (W22-A/W22-D
windows); one `loom-serve` per device.

## 0. Pins

Master list with provenance: **`PINS`** (this lane). Every literal was hashed on venus on the
staging date — receipts: `records/w23b-stage-check-<date>.json` (staged tree + driver shas),
`records/w23b-ids-build-receipt.json` (ids gates G-id-1/G-id-2 PASS, tokenizers 0.21.0).
Never transcribe a sha from rendered text (W19-A lesson); `bin/w23b-stage-check.sh` re-hashes
every source before mirroring.

Short form (full values in `PINS` and `bin/window_w23b.sh` header):

| what | sha256 (12-char) |
|---|---|
| capture package pkg-kl-B (THE one package; all arms run it) | llm `9e5c760f…`, storage `5ca4b9c6…`, prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…`, model.json `ea19784b…` |
| production package (restore target; = W20-D §0) | llm `534f6e73…`, storage `5133094f…`, + 4 more (PINS) |
| deck A `5a2d7b11…` (w18d-kl-seq; rows4/8192/p512) | staged as `decks/deploy-w18d-kl.json`, content byte-identical |
| deck B `ff03baf4…` (w22b-kl-rows4-p4096; rows4/16384/p4096; capture_slots 4) | `bin/deploy-w22b-kl-rows4-p4096.json` |
| deck C `a39c458e…` (w22b-kl-rows1-p4096; rows1/16384/p4096, max_sessions 1) | `bin/deploy-w22b-kl-rows1-p4096.json` |
| ids1-512/1024/1025/1026 (flat, base text 0) | `57020d31…` / `9a9a4956…` / `3fc0a9a8…` / `47af825e…` |
| ids4-1024/1025 (per_session: 4 arrays, one per session) | `8cf08441…` / `a17e6ee2…` |
| tools | probe `6a743635…`, capture `b4a003df…`, poll `06a41442…`, restore-verify `b8a4e2a2…`, kl-multi `acf67b34…` |
| venus scorers | rowdiff `c7e2762d…`, dedupe `67ac4d5b…`, meta-convert `564a38a5…`, kl_npz `ab319690…`, kl-stats `60448f59…` |

Deck legality checked against the installed program (`tmp/w18d-20261217/pkg-kl-B/program/llm.loom`,
`9e5c760f…`): `config.decl @llm.context [16, 1048576]` ⊇ 16384; `@llm.tokens [1, 8192]` ⊇ 4096;
rows=4 precedented by deck A on this package; rows1/max_sessions-1 precedented by W22-D's
`dbddd637` form. `capture_slots = min(span_capacity, rows) = min(16384/4096, 4) = 4` (REPORT §3.3).

## 1. Venus: artifacts — present and verified (no rebuild needed)

| artifact | path | status |
|---|---|---|
| capture package | `/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B` | present; all 6 files match PINS |
| id files | `work/ids/*.json` (7 files incl. `w22b-base-ids.json`) | built by `bin/w23b-build-ids.py`; receipt in `records/` |
| tools | `bin/w22b-rowdiff.py`, `bin/w22b-kl-multi.py`, `bin/w23b-dedupe.py`, `bin/w23b-meta-convert.py` | selftests PASS (28/35/8/7 checks) |
| driver + dry check | `bin/window_w23b.sh`, `bin/w23b-stage-check.sh` | `--stage-check` PASS; negative test: tampered staged file → rc=1 |
| rebuild path if lost | ids: `bin/w23b-build-ids.py` (gates G-id-1/G-id-2, fail closed); packages: W18-D `build_arms.py` records (not needed — install the recorded package) | — |

Corpus facts (measured this lane, for the scorer): the four salted base texts differ at
**exactly token index 2** (the salt digit) and nowhere else across all 33,375 tokens;
`ids4-*[k]` therefore gives arm B's four sessions single-token-different inputs — the same
geometry as W22-A's x4 rounds. `ids1-*` uses base text 0, the convention of W22-A's
`prompts1.json = cuts[0]` (`w22a-cut.py:73`). W22-A's pin-1025 chat cut (k=1010) was verified
byte-equal to `ids1-1025[:1010]` — the EXP-2 ids are tied to the W22-A corpus by content.

## 2. Venus → casper staging

> **Superseded 2026-12-17 (W24-C, D2a/D2b).** The block below fails as written (`mv` onto
> itself; pin check from the wrong cwd). Use `../w24c-exp2-audit/RUN-SHEET-AUDIT.md` §4 step 1:
> one `scp -r` of `w24c-exp2-audit/work/stage-mirror-fixed` (which carries the fixed driver),
> then `cd /home/austinsr/w23b-$TS/stage && sha256sum -c PINS --quiet`.

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); echo $TS   # remember it; the window and any retry share it
W23=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23b-exp2-logit
B=/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B
W15A=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin
W20D=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w20d-twin-kl-window/bin
timeout 300 bash "$W23/bin/w23b-stage-check.sh"        # source pins + mirror + driver check + selftests
# (the stage-check mirror under work/stage-mirror IS the staging layout; scp it whole)
timeout 120 ssh austinsr@192.168.4.15 "mkdir -p /home/austinsr/w23b-$TS"
timeout 300 scp -r "$W23/work/stage-mirror" austinsr@192.168.4.15:/home/austinsr/w23b-$TS/stage-tree
timeout 120 ssh austinsr@192.168.4.15 "mv /home/austinsr/w23b-$TS/stage-tree /home/austinsr/w23b-$TS && \
  cd /home/austinsr/w23b-$TS && ls stage/PINS decks/ && sha256sum -c stage/PINS --quiet && echo PINS-OK"
```

(`w23b-stage-check.sh` regenerates the staged driver with `PIN_MULTI` substituted; the staged
copy is what gets scp'd. Do not hand-copy `bin/window_w23b.sh` — the placeholder must be
substituted, and the staged driver sha is recorded in `records/driver-sha.txt` by preflight.)

**Pre-window verification on venus (fail closed HERE, not on the card):**

```bash
timeout 300 bash "$W23/bin/w23b-stage-check.sh"   # PASS required; receipt in records/
```

## 3. Casper: the window

> **Superseded 2026-12-17 (W24-C, D1/D4).** In the shipped driver the `--stop-after arm-a|arm-b|
> arm-c` runs below are silent no-ops (D1), and the 2400 s ceilings are below arms B/C's own
> capture budgets (D4). Use `../w24c-exp2-audit/RUN-SHEET-AUDIT.md` §4 step 2: the fixed driver
> (staged from `w24c-exp2-audit/work/stage-mirror-fixed`) with per-phase timeouts 600 / 1800 /
> 6600 / 6600 / 11400 / 1800 s. The arm mechanics and stop reasons in the prose below stand
> unchanged.

```bash
timeout 60 ssh austinsr@192.168.4.15   # connectivity; then, on casper:
cd /home/austinsr/w23b-$TS
timeout 2400 TS=$TS bash window_w23b.sh --stop-after preflight   # pins, backups, stage verify (prod UP)
timeout 2400 TS=$TS bash window_w23b.sh --stop-after install     # stop prod; install pkg-kl-B (ONCE)
timeout 2400 TS=$TS bash window_w23b.sh --stop-after arm-a       # deck A: 4 reps x (2 captures)
timeout 2400 TS=$TS bash window_w23b.sh --stop-after arm-b       # deck B: 4 reps x (r1 4-session + r2 cont)
timeout 2400 TS=$TS bash window_w23b.sh --stop-after arm-c       # deck C: 4 reps x (4 captures)
timeout 2400 TS=$TS bash window_w23b.sh --stop-after restore     # prod back + verified
```

Each `--stop-after` run re-executes only that phase. **Between `install` and `restore` the
production service is DOWN** — that is the serialized card window; do not leave it in that
state. Probe gate (kl_probe.py) before each arm's first capture; registration poll bounded
840 s; every capture bounded 600 s; all fail closed.

Arm mechanics (driver `bin/window_w23b.sh` header is the authority):

- **arm A** (deck A, rows4/8192/p512): per rep, cold restart, then two fresh single-session
  captures — `ids1-1025` (depth 1025) and `ids1-1026` (depth 1026) — each ONE submission;
  the engine chunks >prefill submissions into cohorts ("Longer prompts span multiple
  submissions"), expected rows at 512/1024/1025 (s1) and 512/1024/1026 (s2). Rows at 512 and
  1024 are the **intra-process control** (identical prefixes, same serve process; verdict
  rule §4.5.6 — reported separately, never merged into S silently).
  **kl_capture.py cannot express this cell**: its `len(ids)-1` boundary (W20-D as-run log:
  103 ids → max depth 102) drops the final id, so a 1025-id file yields no row at 1025 —
  the REPORT §3.2 claim "512+512+1 = 3 appends" is refuted for that tool. The multi tool's
  full-depth submission is the mechanism; **fallback if the engine refuses >prefill
  submissions instead of chunking** (named stop, rule 5): sequential kl_capture.py runs,
  recording the boundary deviation (rows 512/1024 from s1; 512/1024/1025 from s2; no 1026).
- **arm B** (deck B, rows4/16384/p4096): per rep, cold restart, then round 1 = four
  CONCURRENT fresh sessions (in-process thread barrier in `w22b-kl-multi.py`), each its own
  salted text `ids4-1024[k]` (4×1024 = 4096 = one full prefill → one 4-span epoch,
  capture_slots 4); round 2 = the same four sessions (handles from round-1 meta) continued
  one token each (`ids4-1025[k][1024]`, position 1024 → 1025) — the second-epoch 1-token-span
  path (verdict rule 3). 8 rows/rep. **Epoch grouping is recorded, never gated**: the driver
  logs each session's chunk structure; arrival skew can split an epoch and a split is a
  measurement (REPORT §4.4). A session returning 0 rows is a stop (nothing to score).
- **arm C** (deck C, rows1/16384/p4096, max_sessions 1): per rep, cold restart, then four
  FRESH single-session captures at depths 512/1024/1025/1026 (`ids1-*`) — W22-A's x1
  fresh-round protocol reproduced in logit space (its EXP-1 arm;
  `records/casper-scan/rows1/`). 4 rows/rep.

## 4. Failure handling

- **Driver dies mid-window** (production down, arm drop-in installed): manual restore —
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
  (or re-run `TS=$TS bash window_w23b.sh --stop-after restore` — same effect, with the
  driver's own verification). Record the arm FAILED; no partial capture is ever scored.
- **Probe refusal / any capture REFUSED / 0-row capture**: stop reason (rule 5), restore,
  report verbatim. The pad sentinel is `0x80644000 ×6`.
- **Registration timeout**: same manual restore path; the retry starts clean (fresh TS).
- **Stop reasons to honour**: pin mismatch anywhere; probe refusal; capture refusal; 0-row
  capture; registration timeout; any sign of a second loom-serve on the device;
  arm A engine refusing >prefill submissions (→ documented kl_capture fallback or stop).

## 5. Venus: scoring (after the window; no card)

```bash
W23=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23b-exp2-logit
S=/home/austinsr/w23b-$TS
mkdir -p "$W23/work/window-$TS"
timeout 300 scp -r "austinsr@192.168.4.15:$S/kl" "$W23/work/window-$TS/"   # rows + metas + logs
timeout 120 scp -r "austinsr@192.168.4.15:$S/records" "$W23/work/window-$TS/records"
timeout 120 scp -r "austinsr@192.168.4.15:$S/log"    "$W23/work/window-$TS/log"
K="$W23/work/window-$TS/kl"
# 1. row identity dedupe (REPORT §4.3.1) — FIRST, every number derives from these metas
timeout 120 python3 "$W23/bin/w23b-dedupe.py" "$K" --json "$W23/records/w22b-row-dedupe.json"
# 2. position views for the pinned scorers (multi-meta -> kl_capture format)
for meta in "$K"/*.p*.meta.json; do
  base=$(basename "$meta" .meta.json)          # e.g. a-r1-s1.p0
  lbl=${base%.p*}; k=${base##*.p}
  timeout 60 python3 "$W23/bin/w23b-meta-convert.py" "$K" "$lbl" "$k" \
    "$W23/work/window-$TS/view-$lbl-s$k"
done
# 3. row differences (REPORT §4.3.2): arm A control pairs + any |S|>1 cell of rules 1-3
timeout 120 python3 "$W23/bin/w22b-rowdiff.py" "$W23/work/window-$TS/view-a-r1-s1-s0" \
                                                 "$W23/work/window-$TS/view-a-r1-s2-s0" \
  --json "$W23/records/w23b-rowdiff-a-r1.json"
# 4. KL metrics where a comparison is called for (REPORT §4.3.3; scorer = W20-D's pin)
timeout 120 python3 "$W15A/bin/kl_npz.py" "$W23/work/window-$TS/view-<x>-s<k>" "$W23/work/window-$TS/<x>.npz"
timeout 300 python3 /home/user/projects/inkling/tools/kl-stats.py <ref>.npz <cand>.npz \
  | tee "$W23/records/kl-stats-<pair>.txt"
# 5. tie-out (REPORT §4.3.4, optional): decode argmax(row) with tokenizer.json a45fdc4e,
#    compare against the first token of the same prompt's completion in
#    ../w22a-exact-bisect/records/casper-scan/rows4/1025/x4_1025_<r>.json rows[].content
```

Verdict rules are REPORT §4.5 (mechanical, pre-registered) — applied to
`records/w22b-row-dedupe.json` + the rowdiff outputs, never to prose. Rule 4's instrument
check is implemented in `w22b-rowdiff.py` in its **sound** form (see §9.1): IMPOSSIBLE fires
only on `d ≤ max(margin)/2` with a differing argmax; the literal-W22-B zone
(`max/2 < d < max`) is reported as a recorded deviation, not a stop. Write
`records/w23b-exp2-verdict-<date>.json`: per-cell |S|, rowdiff summaries (both the sound
bound and the literal-zone counts), scorer output verbatim, instrument identity block
(package pins, deck pins, ids pins, driver sha, tool shas, ids-build receipt), claim class +
scope, and the rule-4 correction note from §9.1.

## 6. Records to commit (AGENTS §3) before any document cites a number

- `records/w23b-ids-build-receipt.json` (ids gates + output shas) — written ✓
- `records/w23b-stage-check-<date>.json` (staged tree + driver shas) — written ✓ (re-run after any tool edit)
- after the window: `records/w22b-row-dedupe.json` FIRST, then rowdiff/kl-stats outputs,
  `records/w23b-exp2-verdict-<date>.json`, the pulled `kl/` rows+metas, driver logs
  (`log/driver.log`, `log/kl-*.log`, `log/poll-*.log`), `records/preflight.json`,
  `records/restore-verify.txt`, `records/pins-after.txt`, `records/driver-sha.txt`,
  `records/deck-shas.txt`, `records/kl-rep-shas.txt`
- `PINS` (this lane) — committed with the tools

## 7. Budget and stop

| item | budget |
|---|---|
| card occupancy (all phases) | ≤ 90 min (REPORT §4.6 estimate 25–35 min) |
| host-driver timeout per phase | 2400 s |
| registration poll | 840 s bound |
| capture | 600 s bound each; probe 120 s bound |
| rows | 72 (A 24 + B 32 + C 16) × 800,256 B = 57.6 MB raw, ~21 MB gz (REPORT §4.6) |
| venus scoring | ≈ 10 min, no card |

(A = 6 rows/rep × 4 = 24; B = 8 rows/rep × 4 = 32; C = 4 rows/rep × 4 = 16; total 72.)

> The "host-driver timeout per phase = 2400 s" row is **superseded 2026-12-17 (W24-C, D4)**:
> arm B's 8 captures and arm C's 16 captures exceed 2400 s inside their own 600 s/capture
> budgets. The audit's §4 sizes each phase from the driver's own bounds: preflight 600 s,
> install 1800 s, arm-a 6600 s, arm-b 6600 s, arm-c 11400 s, restore 1800 s.

## 8. Restore plan (mandatory)

The window installs pkg-kl-B (six files) over production. Restore (driver `restore()`):

1. reinstalls all six from the window's own preflight backups (`$WORK/backup/`), each via
   cp → sha verify → atomic `mv` (hardlink-safe), then re-verifies every production pin
   (llm `534f6e73…`, storage `5133094f…`, prepare `3a111c8a…`, control `ebe653e0…`,
   service `a390abcfc…`, model.json `00c66e64…`).
2. removes the arm drop-in `30-w23b-kl.conf` (done at each `stop_arm`; restore diffs the
   drop-in dir against its pre-state — exactly `10-variant.conf 20-stop-timeout.conf`).
3. daemon-reload → start → registration poll (≤ 840 s) → one real completion (8 tokens).
4. independent verification by the STAGED path (`bash "$WORK/stage/w20d-restore-verify.sh"` —
   W22-A's rc=127 lesson): six package pins + live deck `7581042b…` + both drop-ins + no
   stray `.new` + unit active + `/v1/models` = `inkling-4x192k-agent` ready + needle
   `17 x 23` → `391` (max_tokens 256) + qwen35 unit state (info only). Require rc=0;
   `records/restore-verify.txt` + `records/pins-after.txt` written.

## 9. Deviations from the W22-B pre-registration (all deliberate; recorded here and in the verdict)

1. **Rule-4 sound bound (instrument correction).** REPORT §4.5 rule 4 wrote
   "max|Δx_raw| < top1 − top2 AND different argmax → impossible". That literal bound is not
   sound: a flip to column c needs δc − δa1 > gap(a1,c) ≥ margin, and with d = max|Δx| the
   sharpest universal statement is **differing argmax ⟹ d > max(margin_a, margin_b)/2**.
   (The REPORT's own example — "margins 10, third column 9 below top1, d = 4.5" — is
   internally inconsistent: a column 9 below top1 IS the second column when top2 is 10 below
   top1, so the margin would be 9, not 10.) `w22b-rowdiff.py` implements: IMPOSSIBLE only on
   `d ≤ max(m)/2` + differs (a theorem-level contradiction → stop); the literal zone
   `max/2 < d < max` + differs → OK with a recorded-deviation note; WARN reserved for
   tied top-1 (saturation ties make "the argmax" ill-defined) or non-finite margins.
   Because the sound bound is a theorem over comparable columns, IMPOSSIBLE can only fire on
   data that is not what it claims — which is what "stop and investigate" is for.
   Selftest covers the decision table on the SHIPPED function (not a copy).
2. **Arm A mechanism.** §3.2's "512+512+1 = 3 appends" is refuted for kl_capture.py by its
   `len(ids)-1` boundary (103 ids → max depth 102, W20-D as-run log). Arm A runs via
   `w22b-kl-multi.py` full-depth submissions, letting the ENGINE chunk (>prefill submissions
   "span multiple submissions"). Fallback + its deviation recorded in §3/§4.
3. **ids4-* = per-session 4-array files.** §4.1 names one file per depth but the verdict
   rule 2 cross-check ("argmax against W22-A's 4 families") and W22-A's x4 geometry require
   four DIFFERENT texts, one per session. ids4-* are `{"ids": [arr0..arr3]}`; measured: the
   four texts differ at exactly token index 2 across all 33,375 tokens. ids1-* = base text 0
   (W22-A's `prompts1.json = cuts[0]` convention).
4. **Arm C = fresh sessions per depth** (W22-A's x1 fresh-round protocol), not one session
   with cumulative appends — cross-depth KV contamination would answer a different question.
5. **Harness form.** §4.4 offered "file-gate + wait" or kl_capture fan-out; this lane uses
   `w22b-kl-multi.py`'s in-process `threading.Barrier` (the "(equivalent)" option, tighter
   arrival skew, and it keeps ALL rows per session instead of kl_capture's `rows[-1]`, which
   matters if an epoch response carries k rows).
6. **prompts_base.json location.** The REPORT cites `w22a-exact-bisect/work/prompts_base.json`;
   that path does not exist on venus. The file with the pinned sha `9beebe04…` is
   `w10a-deploy/evidence/casper-work/prompts_base.json` — same content, used as source.
7. **Scoring bridge.** The multi tool's metas differ from kl_capture's; `w23b-meta-convert.py`
   bridges them (positions = chunk next_position, kl_capture's keying convention) so the
   pinned kl_npz/kl-stats/rowdiff run unmodified. Multi-row chunks are refused by the bridge
   until a real window shows the engine's row layout — no guessed position keys.
8. **kl-stats direction note.** Carried from W20-D §5: kl-stats.py computes KL(argv1 ‖ argv2);
   any KL pair in the verdict must state its direction explicitly.