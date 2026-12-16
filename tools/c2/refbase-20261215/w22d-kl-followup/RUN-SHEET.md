# RUN-SHEET — Lane W22-D: fp8-twin KL follow-up (window M multi-position + window O old-pair control)

Execution sheet for two card windows on **casper GPU 1** (`loom-serve-gfx12`, :8402,
`amdgpu://GPU-df296ae94fa9916a`). Pre-registered in **`PLAN.md`** (frozen 2026-12-17 — verdict
rules PLAN §6; **not re-registered here**). This sheet is the execution only, adapted from the
W20-D sheet + driver lessons. **Not run here** (this lane had no card; everything below the
staging line is for the dispatcher). Budget: window M ≤ 120 min, window O ≤ 90 min card
occupancy, 2400 s host-driver timeout per phase, venus scoring ≈ 15 min, no card.

Hard rules (lean-kernel/AGENTS.md §1, loom-optimized/AGENTS.md §4): one `loom-serve` per device —
production stopped before any arm; never GPU 0, never `loom-serve-qwen35`, never `casper-gpu-api`;
every phase fail-closed on pins; `timeout` on every poll/capture; evidence committed to this
lane's `records/` before any document cites it; restore is mandatory and is the last phase of
each window. The two windows are **serialized** (same device): run M to completion (incl.
restore + verify), then O.

## 0. Pins — re-verify everything; the driver refuses on any mismatch

All values below were byte-level verified on venus by `bin/w22d-audit-pins.py` on 2026-12-17 —
**AUDIT PASS, 80 checks, 0 failures**, receipt `evidence/evidence-audit.txt`. Do not transcribe
shas from rendered text (W19-A: a mangled sha digit failed closed with production down). Full
values live in the two driver headers; the audit recomputes every one from source.

| what | sha256 (prefix) |
|---|---|
| production llm.loom (live; restore target) | `534f6e7353c0…` |
| production prepare/control/service/storage/model.json | `3a111c8a…` / `ebe653e0…` / `a390abcf…` / `5133094f…` / `00c66e64…` |
| **window M** arm b = `pkg-kl-B` (W20-D) llm / storage | `9e5c760f…` / `5ca4b9c6…` |
| **window M** arm c = `pkg-kl-C` (W18-C) llm / storage | `75ed0d64…` / `798d36ca…` |
| **window M** arm d = `pkg-armD` (this lane) llm / storage | `c5639f24…` / `5ca4b9c6…` |
| **window O** arm ofp8 = `pkg-oldfp8` (this lane) llm / storage | `ca67f6e9…` / `5ca4b9c6…` |
| **window O** arm of16 = `pkg-oldf16` (this lane) llm / storage | `2a89f076…` / `798d36ca…` |
| shared support (identical in all five packages) | prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…`, model.json `ea19784b…` |
| capture kernel hsaco (all five arms) | `21fb85736770…` (== W20-D instrument) |
| deck-102 `w18d-kl-twoarm/bin/deploy-w18d-kl.json` (name `w18d-kl-seq`; staged as `decks/deploy-w20d-kl.json`) | `5a2d7b11b4a0…` |
| deck-corpus `bin/deploy-w22d-kl-corpus.json` (name `w22d-kl-corpus`, rows 1 / context 200704 / prefill 1024) | `dbddd6379f9e…` |
| prompt ids `l2-ids-103.json` (103 ids) / `corpus-ids-184k.json` (184,000 ids) | `b43011dc…` / `21aa0ec7…` |
| kl_probe.py / kl_capture.py / registration_poll.py | `6a743635…` / `b4a003df…` / `06a41442…` |
| kl_npz.py (venus) / kl-stats.py (venus scorer) | `ab319690…` / `60448f59…` |
| reproduction expectation, NOT a gate: W21-A B1 / C1 rows | `588ca82f…` / `7f81b1b9…` |

Provenance + build receipts: `records/w22d-inputs-20261217.json`; compile gates
`evidence/cap-*.log`, `evidence/unrooted-pkg-*.log`, `evidence/spanl1-armD.log`,
`evidence/kvprep-Pf16.log`.

## 1. Venus: build artifacts — present and verified (no rebuild needed)

| artifact | path | status 2026-12-17 |
|---|---|---|
| arm b / c packages | `tmp/w18d-20261217/pkg-kl-B`, `tmp/w18c-fp8-twin/build/pkg-kl-C` | present; match §0 |
| arm d package | `tmp/w22d-kl-followup/pkg-armD` | present; llm `c5639f24…`, storage `5ca4b9c6…` |
| window O packages | `tmp/w22d-kl-followup/pkg-oldfp8`, `tmp/w22d-kl-followup/pkg-oldf16` | present; llm `ca67f6e9…` / `2a89f076…` |
| arm-D unpatched source | `tmp/w22d-kl-followup/armD-llm.loom` | `2dae5af2…` (534f6e73 + twin span_l1 def; 76-line diff, def-confined) |
| old-f16 reconstructed unpatched | `tmp/w22d-kl-followup/P-f16-reconstructed.loom` | `10d92c99…` (round-trip verified; see PLAN §9) |
| corpus ids | `tmp/w22d-kl-followup/corpus-ids-184k.json` | `21aa0ec7…`; re-tokenized from `kl-entropy.txt` `030644e7…` with tokenizer `a45fdc4e…`, element-wise identical |
| rebuild path if lost | `bin/reverse_nov_patch.py` + `inkling/bin/kl-patch-seq.py` (`2a7fba05…`) + the def-swap in `bin/w22d-audit-pins.py` §1 | re-proves every anchor; compile gates in `evidence/` |

**Pre-window verification on venus (fail closed HERE, not on the card):**

```bash
W22=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup
python3 "$W22/bin/w22d-audit-pins.py"     # every driver pin recomputed from source -> AUDIT PASSED
bash    "$W22/bin/w22d-stage-check.sh"    # mirror both layouts + run each driver --stage-check -> PASS
```

Both passed 2026-12-17 (`evidence/evidence-audit.txt`; stage mirrors
`tmp/w22d-kl-followup/work/stage-mirror-{m,o}`).

## 2. Venus → casper staging (from the BUILT packages — never from pkg-base)

Stage all six files per arm from the built capture packages (W19-A defect 1: staging support from
`pkg-base` carries PRODUCTION pre-patch pins and fails closed with production down). The two
windows share tools/decks/ids but get separate `$WORK` trees; stage each window's tree separately.

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); echo $TS    # remember it; the window and any retry share it
W22=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup
W15A=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window
T=/home/user/projects/loom-optimized/tmp/w22d-kl-followup

# ---- window M tree (pkg-b, pkg-c, pkg-d) ----
timeout 120 ssh austinsr@192.168.4.15 "mkdir -p /home/austinsr/w22d-m-$TS/{stage/pkg-b/program,stage/pkg-c/program,stage/pkg-d/program,decks,backup,kl,records,log,dd}"
for arm in b:/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B \
           c:/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C \
           d:$T/pkg-armD; do
  s=${arm%%:*}; p=${arm#*:}
  for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom program/service.loom; do
    timeout 120 scp "$p/$f" austinsr@192.168.4.15:/home/austinsr/w22d-m-$TS/stage/pkg-$s/$f
  done
  timeout 120 scp "$p/model.json" austinsr@192.168.4.15:/home/austinsr/w22d-m-$TS/stage/pkg-$s/model.json
done

# ---- window O tree (pkg-ofp8, pkg-of16) ----
timeout 120 ssh austinsr@192.168.4.15 "mkdir -p /home/austinsr/w22d-o-$TS/{stage/pkg-ofp8/program,stage/pkg-of16/program,decks,backup,kl,records,log,dd}"
for arm in ofp8:$T/pkg-oldfp8 of16:$T/pkg-oldf16; do
  s=${arm%%:*}; p=${arm#*:}
  for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom program/service.loom; do
    timeout 120 scp "$p/$f" austinsr@192.168.4.15:/home/austinsr/w22d-o-$TS/stage/pkg-$s/$f
  done
  timeout 120 scp "$p/model.json" austinsr@192.168.4.15:/home/austinsr/w22d-o-$TS/stage/pkg-$s/model.json
done

# ---- tools, decks, ids (both trees) ----
for W in w22d-m-$TS w22d-o-$TS; do
  timeout 120 scp "$W15A/bin/kl_probe.py" "$W15A/bin/kl_capture.py" "$W15A/bin/l2-ids-103.json" \
    "$T/corpus-ids-184k.json" austinsr@192.168.4.15:/home/austinsr/$W/stage/
  timeout 120 scp /home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py \
    austinsr@192.168.4.15:/home/austinsr/$W/stage/
  timeout 120 scp /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/bin/deploy-w18d-kl.json \
    austinsr@192.168.4.15:/home/austinsr/$W/decks/deploy-w20d-kl.json    # content = 5a2d7b11
  timeout 120 scp "$W22/bin/deploy-w22d-kl-corpus.json" \
    austinsr@192.168.4.15:/home/austinsr/$W/decks/deploy-w22d-kl-corpus.json  # content = dbddd637
done
timeout 120 scp "$W22/bin/window_w22d-multi.sh"   austinsr@192.168.4.15:/home/austinsr/w22d-m-$TS/
timeout 120 scp "$W22/bin/window_w22d-oldpair.sh" austinsr@192.168.4.15:/home/austinsr/w22d-o-$TS/

# ---- PINS files (the drivers' preflight verifies these) ----
for W in w22d-m-$TS w22d-o-$TS; do
  timeout 60 ssh austinsr@192.168.4.15 "cd /home/austinsr/$W/stage && \
    sha256sum */program/*.loom */model.json kl_probe.py kl_capture.py registration_poll.py \
      l2-ids-103.json corpus-ids-184k.json > PINS && cat PINS"
done
```

Note: the driver reads the corpus ids as `stage/corpus-ids-184k.json`; the scp above lands them
under exactly that name. Verify each `PINS` read-back against §0 before leaving venus.

## 3. Casper: the windows (serialized; M to completion, then O)

```bash
timeout 60 ssh austinsr@192.168.4.15    # connectivity; then on casper:

# ---- window M (multi-position: arm b B1+B-corpus, arm c C1/C2@102 + C1/C2-corpus, arm d D1/D2@102) ----
cd /home/austinsr/w22d-m-$TS
timeout 2400 TS=$TS bash window_w22d-multi.sh --stop-after preflight   # pins, backups, stage verify
timeout 2400 TS=$TS bash window_w22d-multi.sh --stop-after arm-b       # fp8: swap, serve, probe, B1, B-corpus
timeout 2400 TS=$TS bash window_w22d-multi.sh --stop-after arm-c       # twin: C1/C2@102 + C1/C2-corpus (cold restarts)
timeout 2400 TS=$TS bash window_w22d-multi.sh --stop-after arm-d       # reader-revert: D1/D2@102 (cold restart)
timeout 2400 TS=$TS bash window_w22d-multi.sh --stop-after restore     # production back + verified

# ---- window O (old-pair control: ofp8 OF1+OF-corpus, of16 OF16+OF16-corpus) ----
cd /home/austinsr/w22d-o-$TS
timeout 2400 TS=$TS bash window_w22d-oldpair.sh --stop-after preflight
timeout 2400 TS=$TS bash window_w22d-oldpair.sh --stop-after arm-ofp8
timeout 2400 TS=$TS bash window_w22d-oldpair.sh --stop-after arm-of16
timeout 2400 TS=$TS bash window_w22d-oldpair.sh --stop-after restore
```

Each `--stop-after` run re-executes only that phase; production is stopped inside the arm phases
and restored by the restore phase. **Between phases the production service is DOWN** — that is the
serialized card window; do not leave it in that state. Expected: preflight < 2 min; each arm phase
≈ 5–20 min (corpus captures dominate: ~288 MB, 360 rows, 1800 s bound); restore ≈ 3 min.

Driver phases and captures — **window M:** arm-b = `B1`@102 (expect `588ca82f…`) + `B-corpus`;
arm-c = `C1`@102 (expect `7f81b1b9…`), `C2`@102 (cold), `C1-corpus`, `C2-corpus` (cold);
arm-d = `D1`@102, `D2`@102 (cold). **window O:** arm-ofp8 = `OF1`@102 + `OF-corpus`;
arm-of16 = `OF16`@102 + `OF16-corpus`. Probe gate on every served arm: pad sentinel `0x80644000
×6`, finite body gate (identical wording to W15-A/W19-A/W20-D).

## 4. Failure handling

- **Driver dies mid-arm** (production down, arm installed): re-run `TS=$TS bash
  window_w22d-<m|oldpair>.sh --stop-after restore` (driver's own verify), or the W20-D manual
  restore path (copy `backup/*` back over `/opt/loom/Inkling-2-Mini-fp8kv/*`, daemon-reload,
  reset-failed, start, verify the six production shas + `/v1/models` + one real completion).
  Record the arm FAILED; no partial capture is ever scored.
- **Probe refusal on an arm:** fail closed, restore, report verbatim. Pad sentinel is
  `0x80644000 ×6`; a −inf expectation is the known-wrong gate (W15-A `records/kl-probe-attempt1.log`).
- **Reproduction gate failure** (B1 ≠ `588ca82f…` or C1 ≠ `7f81b1b9…`): the window's stack does
  not reproduce W21-A — UNINTERPRETABLE, diagnose, do not score (PLAN §6.1 gate 1).
- **Corpus floor failure** (`C1-corpus` ≠ `C2-corpus`): corpus captures not deterministic —
  UNINTERPRETABLE (PLAN §6.1 gate 3); keep all rows + logs, restore, report.
- **Registration timeout / pin mismatch / sign of a second loom-serve:** stop reasons — fail
  closed, restore, report verbatim. Retry starts clean (fresh TS).

## 5. Venus: scoring (after the windows; no card) — verdict per PLAN §6

```bash
W22=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup
W15A=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window
KST=/home/user/projects/inkling/tools/kl-stats.py
# pull both windows' kl/ + records/ + log/ back to venus (bounded)
for W in w22d-m-$TS w22d-o-$TS; do
  mkdir -p "$W22/work/$W"; timeout 300 scp -r "austinsr@192.168.4.15:/home/austinsr/$W/{kl,records,log}" "$W22/work/$W/"
done
cd "$W22/work/w22d-m-$TS/kl"
for r in B1 C1 C2 D1 D2 B-corpus C1-corpus C2-corpus; do timeout 120 python3 "$W15A/bin/kl_npz.py" $r $r.npz; done
cd "$W22/work/w22d-o-$TS/kl"
for r in OF1 OF16 OF-corpus OF16-corpus; do timeout 120 python3 "$W15A/bin/kl_npz.py" $r $r.npz; done
# November anchors (venus, already present): kl-a1.npz e9a43ff7, kl-f16-fresh.npz 46ca61a7
NA=/home/austinsr/kl-arm/build
# --- PLAN §6.1 gates ---
timeout 300 python3 "$KST" C1.npz C2.npz        | tee "$W22/records/kl-stats-C1-vs-C2-floor.txt"
timeout 300 python3 "$KST" C1-corpus.npz C2-corpus.npz | tee "$W22/records/kl-stats-corpus-floor.txt"
timeout 300 python3 "$KST" D1.npz D2.npz        | tee "$W22/records/kl-stats-D-floor.txt"
# --- PLAN §6.2 window-O decomposition (KL(fp8 || f16), fp8 first) ---
timeout 300 python3 "$KST" OF-corpus.npz  OF16-corpus.npz | tee "$W22/records/kl-stats-O3-band-dec.txt"
timeout 300 python3 "$KST" B-corpus.npz   OF-corpus.npz   | tee "$W22/records/kl-stats-O4-fp8-drift.txt"
timeout 300 python3 "$KST" C1-corpus.npz  OF16-corpus.npz | tee "$W22/records/kl-stats-O5-f16-drift.txt"
# O1/O2 stack-drift row identity (byte compare of npz rows; position-aligned)
#   (venus helper: compare rows(OF-corpus) vs kl-a1, rows(OF16-corpus) vs kl-f16-fresh)
# --- PLAN §6.3 window-M verdict quantity ---
timeout 300 python3 "$KST" B-corpus.npz C1-corpus.npz | tee "$W22/records/kl-stats-M1-B-vs-C-corpus.txt"
timeout 300 python3 "$KST" C1-corpus.npz B-corpus.npz | tee "$W22/records/kl-stats-M1-rev.txt"
timeout 300 python3 "$W22/bin/analyze-old-band.py"    | tee "$W22/records/old-band-rescore.txt"  # F2 re-score
sha256sum "$W22"/work/*/kl/*.bin "$W22"/work/*/kl/*.meta.json | tee "$W22/records/kl-rep-shas-venus.txt"
```

Apply PLAN §6 mechanically: gates first (§6.1), then the O-decomposition (§6.2) and the
localization table (§6.4), then the M verdict (§6.3). Write
`records/w22d-kl-verdict-<date>.json` with: row shas per rep, every scorer output verbatim,
non-finite counts, the O1/O2 row-identity results, the D1-vs-B1 inertness result, the instrument
identity block (patcher `2a7fba05…`, support shas, capture kernel `21fb8573…`, driver shas, deck
shas), the band-reference note (PLAN §1: 0.0028036 primary / 0.00304 continuity, F3 discrepancy),
claim class + scope, and the direction note (KL(fp8‖f16), fp8 first).

## 6. Records to commit (AGENTS §3) before any document cites a number

- `records/w22d-inputs-20261217.json` (this lane — already written) + `evidence/evidence-audit.txt`
- pulled `kl/*.bin` + `*.meta.json` for both windows, `records/kl-rep-shas-venus.txt`
- `records/kl-stats-{C1-vs-C2-floor,corpus-floor,D-floor,O3-band-dec,O4-fp8-drift,O5-f16-drift,M1-B-vs-C-corpus,M1-rev,old-band-rescore}.txt`
- `records/w22d-kl-verdict-<date>.json`
- driver `records/preflight.json`, `records/restore-completion.json`, `log/driver.log`,
  `log/kl-*.log`, `log/poll-*.log` — copy each window's `records/` + `log/` back to venus and commit

## 7. Budget and stop

| item | budget |
|---|---|
| card occupancy, window M | ≤ 120 min |
| card occupancy, window O | ≤ 90 min |
| host-driver timeout per phase | 2400 s |
| registration poll | 840 s bound |
| corpus capture / depth-102 capture / probe | 1800 s / 600 s / 120 s bound |
| venus scoring | ≈ 15 min, no card |

Stop reasons: pin mismatch anywhere; probe refusal; registration timeout; reproduction-gate or
corpus-floor failure; any sign of a second loom-serve on the device. On any stop reason: restore,
verify, report verbatim — never leave production down, never score a partial window.

O1/O2 row identity is computed by `bin/w22d-row-identity.py` (venus, no card): it position-aligns
two corpus npz's and reports, per position, whether the captured logit rows are byte-identical,
plus the first divergent position and the max abs logit delta. Run it as part of §5 scoring:

```bash
timeout 300 python3 "$W22/bin/w22d-row-identity.py" \
  "$W22/work/w22d-o-$TS/kl/OF-corpus.npz"  /home/austinsr/kl-arm/build/kl-a1.npz         | tee "$W22/records/row-identity-O1-fp8-stack.txt"
timeout 300 python3 "$W22/bin/w22d-row-identity.py" \
  "$W22/work/w22d-o-$TS/kl/OF16-corpus.npz" /home/austinsr/kl-arm/build/kl-f16-fresh.npz | tee "$W22/records/row-identity-O2-f16-stack.txt"
```

## Friction
Unclear directions: the band threshold (0.0028036 fresh record vs 0.00304 original) — PLAN §1
picks the stricter and flags it; the dispatcher should confirm which threshold a PASS/FAIL near
the boundary is judged against before publishing. Surprising defaults: none beyond W20-D's
(serialization, restore-mandatory). Missing tooling: none — the O1/O2 row-identity helper
(`bin/w22d-row-identity.py`) is written and venus-tested below.