# RUN-SHEET — Lane W20-D: fp8-twin KL closure window (arm B 534f6e73+kl vs arm C f16-twin+kl)

For a card lane on **casper GPU 1** (`loom-serve-gfx12`, :8402). Pre-registered in
`../w18c-fp8-twin/PLAN.md` (frozen 2026-12-17 — verdict rule PLAN §4; **not re-registered
here**). This sheet is the execution, adapted from W18-D's sheet + the W19-A as-run driver
lessons. **Not run here** (this lane had no card). Budget: **≤ 90 min card occupancy**
(expected ≈ 5–10 min; W19-A's 3-capture window took 3.2 min wall), 2400 s host-driver
timeout per phase, venus scoring ≈ 5 min, no card.

Hard rules: one `loom-serve` per device (production stopped before any arm); never GPU 0,
never `loom-serve-qwen35`, never `casper-gpu-api`; every phase fail-closed on pins; `timeout`
on every poll/capture; evidence committed to this lane's `records/` before any document cites
it. This window is the **paired-measurement** form of lean-kernel/AGENTS.md §1: stop, serve
scratch, measure, restore, verify — restore is mandatory and listed in §8.

## 0. Pins (re-verify everything; the driver refuses on any mismatch)

All values below were byte-level verified on venus (hashlib) by `bin/w20d-audit-pins.py`
on 2026-12-17 — **AUDIT PASS**, receipt `records/w20d-staging-audit-20261217.json`. Do not
transcribe shas from rendered text (W19-A: tool rendering mangled a sha digit and the
one-char defect failed closed with production down).

| what | sha256 |
|---|---|
| production llm.loom (live; restore target) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` |
| production prepare/control/service/storage/model.json | `3a111c8a…` / `ebe653e0…` / `a390abcfc00a5cd0…` / `5133094f…` / `00c66e64…` (full values in `bin/window_w20d-twin.sh` header) |
| arm B capture pkg llm.loom (534f6e73 + kl patch d2edf75) | `9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159` |
| arm B capture pkg storage.loom (fp8 geometry, patched) | `5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793` |
| arm C capture pkg llm.loom (f16 twin a9a9bd03 + kl patch d2edf75) | `75ed0d64f74d75786434b7c7c0b06960fa70669d396f7f297dffa27dd8c1b357` |
| arm C capture pkg storage.loom (f16 geometry, patched) | `798d36cab5ed1b23e1224d6575bb4df2ee1e438815031f648b4109a3543da0f3` |
| shared support files (identical in pkg-b AND pkg-c; W18-D identity pins) | prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…66c75…` (offset 23 = `5` — the W19-A-corrected digit), model.json `ea19784b…` |
| twin llm (unpatched, provenance) | `a9a9bd032efe0146b46e438dc45726e478cba4aa9b0697522c4dfecebd2bbf48`; twin storage = f16 source `d1b75d64…` |
| deck `w18d-kl-twoarm/bin/deploy-w18d-kl.json` (name `w18d-kl-seq`; staged as `decks/deploy-w20d-kl.json`, content byte-identical) | `5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871` |
| prompt ids `l2-ids-103.json` (103 ids, plain_qa) | `b43011dc4a8f1f28da340b65e2fdbefcd8cc9de3eb5f0329565abc925aaf3d52` |
| kl_probe.py / kl_capture.py / registration_poll.py | `6a743635…` / `b4a003df…` / `06a41442…` |
| kl_npz.py (venus) / kl-stats.py (venus scorer) | `ab319690…` / `60448f596fe32efa9271106877391cf7976a3bb261e53858975ed3fe64052d83` |
| cross-window expectation, NOT a gate: W19-A's B1 row (arm B's exact package) | `588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858` |

Full pin table + receipts: `records/w20d-staging-audit-20261217.json` (this lane). Build/
compile receipts: `../w18c-fp8-twin/{REPORT.md,records/w18c-inputs-20261217.json,
evidence/compile-gate.log}` (capture kernel hsaco `21fb8573…` = W18-D arm B = W15-A served).

## 1. Venus: build artifacts — present and verified (no rebuild needed)

| artifact | path | status 2026-12-17 |
|---|---|---|
| arm B package | `/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B` | present; all 6 files match §0 |
| arm C package | `/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C` | present; all 6 files match §0 |
| twin llm / twin storage | `/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/twin-f16-{llm,storage}.loom` | present; `a9a9bd03…` / `d1b75d64…` |
| rebuild path if lost | arm B: `../w18d-kl-twoarm/bin/build_arms.py`; arm C: `../w18c-fp8-twin/bin/build_twin.py` (refuses over an existing build; re-proves every anchor + storage byte-equality) + `../w18c-fp8-twin/bin/compile_gate.sh` | L0 gate already passed (w18c evidence) |

## 2. Venus → casper staging (from the BUILT packages — never from pkg-base)

W19-A defect 1: W18-D's sheet staged support files from `tmp/w15a/pkg-base`, which carries
the PRODUCTION pre-patch pins, while the driver checks POST-patch pins — it failed closed
with production already stopped. **Stage all six files per arm from the built capture
packages.** (`pkg-base` is used on venus only as the production-pin audit mirror.)

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); echo $TS   # remember it; the window and any retry share it
W20=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w20d-twin-kl-window
B=/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B
C=/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C
W15A=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window
timeout 120 ssh austinsr@192.168.4.15 "mkdir -p /home/austinsr/w20d-$TS/{stage/pkg-b/program,stage/pkg-c/program,decks,backup,kl,records,log,dd}"
# arm B package: all six files from the built package
for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom program/service.loom; do
  timeout 120 scp "$B/$f" austinsr@192.168.4.15:/home/austinsr/w20d-$TS/stage/pkg-b/$f
done
timeout 120 scp "$B/model.json" austinsr@192.168.4.15:/home/austinsr/w20d-$TS/stage/pkg-b/model.json
# arm C package: same, from pkg-kl-C
for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom program/service.loom; do
  timeout 120 scp "$C/$f" austinsr@192.168.4.15:/home/austinsr/w20d-$TS/stage/pkg-c/$f
done
timeout 120 scp "$C/model.json" austinsr@192.168.4.15:/home/austinsr/w20d-$TS/stage/pkg-c/model.json
# scripts + deck + prompt
timeout 120 scp "$W15A/bin/kl_probe.py" "$W15A/bin/kl_capture.py" "$W15A/bin/l2-ids-103.json" \
  austinsr@192.168.4.15:/home/austinsr/w20d-$TS/stage/
timeout 120 scp /home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py \
  austinsr@192.168.4.15:/home/austinsr/w20d-$TS/stage/
timeout 120 scp "$W20/bin/window_w20d-twin.sh" austinsr@192.168.4.15:/home/austinsr/w20d-$TS/
timeout 120 scp /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/bin/deploy-w18d-kl.json \
  austinsr@192.168.4.15:/home/austinsr/w20d-$TS/decks/deploy-w20d-kl.json   # content = 5a2d7b11, name unchanged
# PINS file (the driver's preflight verifies it)
timeout 60 ssh austinsr@192.168.4.15 "cd /home/austinsr/w20d-$TS/stage && \
  sha256sum pkg-b/program/*.loom pkg-b/model.json pkg-c/program/*.loom pkg-c/model.json \
    kl_probe.py kl_capture.py registration_poll.py l2-ids-103.json > PINS && cat PINS"
```

**Pre-window verification on venus (fail closed HERE, not on the card):**

```bash
python3 "$W20/bin/w20d-audit-pins.py"        # every driver/restore-verify pin vs its venus file
bash "$W20/bin/w20d-stage-check.sh"          # mirror the §2 layout + run the driver's --stage-check
```

Both passed 2026-12-17 (receipts in `records/`). The casper-side `PINS` + preflight repeat
the same checks on the host.

## 3. Casper: the window

```bash
timeout 60 ssh austinsr@192.168.4.15   # connectivity; then, on casper:
cd /home/austinsr/w20d-$TS
timeout 2400 TS=$TS bash window_w20d-twin.sh --stop-after preflight   # pins, backups, stage verify
timeout 2400 TS=$TS bash window_w20d-twin.sh --stop-after arm-b       # fp8: swap, serve, probe, B1
timeout 2400 TS=$TS bash window_w20d-twin.sh --stop-after arm-c       # twin: swap, serve, probe, C1, cold restart, C2
timeout 2400 TS=$TS bash window_w20d-twin.sh --stop-after restore     # production back + verified
```

Each `--stop-after` run re-executes only that phase; production is stopped inside arm-b/arm-c
and restored by the restore phase. **Between phases the production service is DOWN** — that
is the serialized card window; do not leave it in that state. Expected: preflight < 2 min;
arm-b ≈ 3–5 min; arm-c ≈ 5–8 min (two cold captures + one restart); restore ≈ 3 min.
Registration poll bounded 840 s; capture bounded 600 s; probe bounded 120 s — all fail closed.

Driver phases and captures: **arm-b** = install pkg-b (llm `9e5c760f…`, storage `5ca4b9c6…`),
serve, probe, capture **B1**. **arm-c** = install pkg-c (llm `75ed0d64…`, storage `798d36ca…`),
serve, probe, capture **C1**, `restart_unit` (cold), capture **C2**. C1-vs-C2 is the C1 floor
(w18c PLAN §4.1). Probe gate on both arms: pad sentinel `0x80644000` ×6, body finite gate
(identical wording to W15-A/W19-A's recorded probe).

## 4. Failure handling

- **Driver dies mid-arm** (production down, arm drop-in installed): manual restore —
  ```bash
  sudo -n rm -f /etc/systemd/system/loom-serve-gfx12.service.d/30-w20d-kl.conf
  cd /home/austinsr/w20d-$TS && for f in program/llm.loom program/control.loom program/prepare.loom \
      program/service.loom program/storage.loom model.json; do
    cp -p backup/$(echo $f | tr / _) /opt/loom/Inkling-2-Mini-fp8kv/$f.w20d-new
    mv /opt/loom/Inkling-2-Mini-fp8kv/$f.w20d-new /opt/loom/Inkling-2-Mini-fp8kv/$f
  done
  sudo -n systemctl daemon-reload && sudo -n systemctl reset-failed loom-serve-gfx12
  sudo -n systemctl start loom-serve-gfx12
  # verify: the six shas = §0 production pins; /v1/models = inkling-4x192k-agent; one real completion
  ```
  (or re-run `TS=$TS bash window_w20d-twin.sh --stop-after restore` — same effect, with the
  driver's own verification). Record the arm FAILED; no partial capture is ever scored.
- **Probe refusal on an arm**: fail closed, restore, report verbatim. The pad sentinel is
  `0x80644000 ×6`; a −inf expectation is the known-wrong gate (W15-A `records/kl-probe-attempt1.log`).
- **C1 floor failure (C1 ≠ C2)**: window verdict UNINTERPRETABLE (w18c PLAN §4.1); keep all
  rows + logs, restore, report. Do not compute a candidate verdict.
- **Registration timeout**: same manual restore path; the retry starts clean (fresh TS).
- **Stop reasons to honour**: pin mismatch anywhere; probe refusal; registration timeout;
  C1 floor failure; any sign of a second loom-serve on the device.

## 5. Venus: scoring (after the window; no card)

```bash
W20=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w20d-twin-kl-window
W15A_BIN=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin
S=/home/austinsr/w20d-$TS
mkdir -p "$W20/work"
timeout 120 scp "austinsr@192.168.4.15:$S/kl/*" "$W20/work/"
cd "$W20/work"
for r in B1 C1 C2; do
  timeout 120 python3 "$W15A_BIN/kl_npz.py" $r $r.npz
done
# C1 floor (w18c PLAN §4.1): must be KL 0.000000 + byte-identical rows, else UNINTERPRETABLE
timeout 300 python3 /home/user/projects/inkling/tools/kl-stats.py C1.npz C2.npz \
  | tee "$W20/records/kl-stats-C1-vs-C2-floor.txt"
# candidate pair — VERDICT quantity, November direction: KL(B-fp8 || C-f16).
# kl-stats.py computes KL(argv1 || argv2); the recorded band's own scorer metadata says
# kl_direction "KL(ref||cand)" with ref = the fp8 arm (inkling tools/c2/ablation/bundle/
# kl-arm-2026-11-26/score-A1vsF16.json), i.e. fp8 first. w18c PLAN §4's comma notation
# "KL(C-f16, B-fp8)" is read against its own title "KL(fp8 || f16-twin)" accordingly.
timeout 300 python3 /home/user/projects/inkling/tools/kl-stats.py B1.npz C1.npz \
  | tee "$W20/records/kl-stats-Bfp8-vs-Cf16.txt"
# reverse direction, recorded for completeness (NOT the verdict quantity; covers the
# opposite reading of PLAN §4's notation — no re-run needed either way)
timeout 300 python3 /home/user/projects/inkling/tools/kl-stats.py C1.npz B1.npz \
  | tee "$W20/records/kl-stats-Cf16-vs-Bfp8-rev.txt"
sha256sum B1.bin C1.bin C2.bin *.meta.json | tee "$W20/records/kl-rep-shas-venus.txt"
# cross-window check (record, diagnose if it fails — not a gate):
#   B1 row sha must equal 588ca82f... (W19-A measured it 3x for this exact package)
```

Verdict per w18c PLAN §4, applied to `kl-stats-Bfp8-vs-Cf16.txt` (floor first):

1. C1 floor not byte-identical → **UNINTERPRETABLE**, stop.
2. KL mean = 0.000000 AND row_sha(B1) == row_sha(C1) → **SUSPICIOUS** — diagnose, then run
   the 184k extension tier (November corpus `030644e7…`, chunk 512, 360 rows; PLAN §3) before
   any claim.
3. `0 < KL mean ≤ 0.00304` AND top-1 ≥ 99.000 % AND no non-finite in-vocab logits → **PASS**,
   class `tested`, scope depth 102 / plain_qa / n=1 / one window; closes docs/34 row-20's
   "L2 KL NOT run" deviation at that scope.
4. `KL mean > 0.00304` OR top-1 < 99.000 % OR non-finite in-vocab logit OR (mean > 0 AND
   max > 10 × mean) → **FAIL**; bisect the two no-oracle post-fork defs
   (`g_ink_sconvt_dyn_kv_prep_store`, `g_ink_attn_split_span_l1`) first, writer-only vs
   reader-only twin, before any kernel-level debugging.

Write `records/w20d-kl-verdict-<date>.json`: row shas per rep, scorer output verbatim (both
directions), non-finite counts, instrument identity block (patcher `2a7fba05…`, support shas,
capture kernel `21fb8573…`, driver sha, deck sha), claim class + scope, and the direction
note from §5.

## 6. Records to commit (AGENTS §3) before any document cites a number

- `records/kl-rep-shas.txt` (driver-written, per rep) + the pulled `B1/C1/C2.bin` + `*.meta.json`
- `records/kl-stats-C1-vs-C2-floor.txt`, `kl-stats-Bfp8-vs-Cf16.txt`, `kl-stats-Cf16-vs-Bfp8-rev.txt`,
  `kl-rep-shas-venus.txt`
- `records/w20d-kl-verdict-<date>.json`
- `records/preflight.json`, `records/restore-completion.json`, driver logs (`log/driver.log`,
  `log/kl-*.log`, `log/poll-*.log`) — copy the window's `records/` + `log/` back to venus and commit
- already in this lane: `records/w20d-staging-audit-20261217.json` (staging audit, 2026-12-17)

## 7. Budget and stop

| item | budget |
|---|---|
| card occupancy (all phases) | ≤ 90 min (expected ≈ 5–10) |
| host-driver timeout per phase | 2400 s |
| registration poll | 840 s bound |
| capture | 600 s bound; probe 120 s bound |
| venus scoring | ≈ 5 min, no card |
| optional 184k extension tier | separate window, only on SUSPICIOUS/FAIL (PLAN §3/§4.2) |

## 8. Restore plan (mandatory; twin-specific surface)

The window swaps **six** production files per arm, including `storage.loom` (the intervention):
arm B installs storage `5ca4b9c6…`, arm C installs storage `798d36ca…`. Restore therefore:

1. reinstalls all six from the window's own preflight backups (`$WORK/backup/`), each via
   cp → sha verify → atomic `mv` (hardlink-safe), then re-verifies every production pin:
   llm `534f6e73…`, prepare `3a111c8a…`, control `ebe653e0…`, service `a390abcfc00a5cd0…`,
   **storage `5133094f…`**, model.json `00c66e64…` (driver `restore()` + `verify_prod_pins`).
2. removes the arm drop-in `30-w20d-kl.conf` (done at each `stop_arm`; restore diffs the
   drop-in dir against its pre-state, which must be exactly `10-variant.conf` +
   `20-stop-timeout.conf`).
3. daemon-reload → start → registration poll (≤ 840 s) → one real completion (8 tokens).
4. independent verification on the host: `bin/w20d-restore-verify.sh` — all six package pins +
   live deck `7581042b…` + both drop-ins + no stray `.w20d-new`/`.new` + unit active +
   `/v1/models` = `inkling-4x192k-agent` registration ready + needle `17 x 23` → `391`
   (max_tokens 256 — W19-A's 16-token attempt spent the budget on reasoning_content) +
   GPU-1 page-fault delta. W19-A ran the equivalent script; same pattern.

## 9. Deviations from the W19-A as-run pattern (all deliberate; nothing re-registered)

1. **Deck**: W18-D's `5a2d7b11…` (name `w18d-kl-seq`) is reused unchanged — it is the deck
   W19-A actually served; W15-A's `ac22c028…` differs only in the name line. No new deck sha
   is introduced; the registered model id during arm phases stays `w18d-kl-seq`. Staged under
   the filename `deploy-w20d-kl.json` (content byte-identical; the pin is on content).
2. **KL direction**: verdict quantity scored as KL(B-fp8 ‖ C-f16) = `kl-stats.py B1.npz C1.npz`
   (November band's own scorer metadata: ref = fp8 arm); reverse direction recorded too. The
   w18c PLAN §4 comma notation is ambiguous against its own title; both readings are covered
   without a re-run (§5).
3. **Storage is per-arm, not shared**: unlike W18-D (both arms identical fp8 storage), the
   twin window's shared-support pin list has four files; llm and storage are pinned per arm,
   and preflight adds a pairwise-integrity gate (pkg-b vs pkg-c must differ in exactly those
   two files and agree on the other four) — catches the staging mistake of copying one
   package into both arm dirs.
4. **Poll logs tagged per invocation** (`poll-<tag>-<TS>.log`): fixes W19-A finding 5 (arm-b's
   restart poll overwrote arm-a's).
5. **Restore-verify needle at max_tokens 256** (W19-A §6 trap) and stray-file suffix
   `.w20d-new`; drop-in renamed `30-w20d-kl.conf`.
6. **New pre-window tooling** (W19-A Friction, "missing tooling"): `bin/w20d-audit-pins.py`
   (byte-level pin audit of driver + restore-verify literals vs venus files) and the driver's
   `--stage-check` mode (the preflight pin verification without serving), driven by
   `bin/w20d-stage-check.sh`. Both ran clean 2026-12-17; negative tests confirmed fail-closed
   on tampered staged files and on a same-package-in-both-dirs staging error.
7. **B1 cross-window row** (`588ca82f…`) is a recorded expectation with a driver WARN, not a
   gate: a legitimate environment change must not block the window, but a silent divergence
   gets logged at capture time.
