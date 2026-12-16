# RUN-SHEET — Lane W18-D two-arm KL capture (534f6e73 vs 113c95b7), depth 102 plain_qa

For a card lane on **casper GPU 1** (`loom-serve-gfx12`, :8402). Pre-registered in `PLAN.md` —
verdict rule, controls and stop rules live there; this sheet is the execution. **Not run here**
(this lane had no card). Budget: **≤ 90 min card occupancy** (expected ≈ 40 min; W15-A's whole
window was ≈ 35 min), 2400 s host-driver timeout per arm phase. Venus scoring ≈ 5 min, no card.

Hard rules: one `loom-serve` per device (production stopped before any arm); never GPU 0, never
`loom-serve-qwen35`, never `casper-gpu-api`; every phase fail-closed on pins; `timeout` on every
poll/capture; evidence committed to this lane's `records/` before any document cites it.

## 0. Pins (re-verify everything; the driver refuses on any mismatch)

| what | sha256 |
|---|---|
| production llm.loom (B, live) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` |
| production prepare/control/service/storage/model.json | `3a111c8a…` / `ebe653e0…` / `a390abcfc00a5cd0…` / `5133094f…` / `00c66e64…` (full values in `bin/window_w18d.sh` header) |
| arm A capture pkg llm.loom (113c95b7 + kl patch) | `8a0dc174f5a2ef3c430755d4084e238b80f6d1887bbcfa13ed151436b08949ef` |
| arm B capture pkg llm.loom (534f6e73 + kl patch) | `9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159` |
| capture support files (both arms, identical) | storage `5ca4b9c6…`, prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…`, model.json `ea19784b…` |
| deck `bin/deploy-w18d-kl.json` | `5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871` |
| prompt ids `l2-ids-103.json` | `b43011dc4a8f1f28da340b65e2fdbefcd8cc9de3eb5f0329565abc925aaf3d52` (103 ids) |
| kl_probe.py / kl_capture.py / registration_poll.py | `6a743635…` / `b4a003df…` / `06a41442…` |
| kl-patch-seq.py (if arms are rebuilt instead of staged) | `2a7fba05039e3c5178b46a23e2d3c4c638eb5d97fef4e7ed295d28685ea83986` (d2edf75) |
| arm A source (if rebuilt) | `w8a-combined/build/step0-pristine.loom` = `113c95b7adade76d…` |

Full pin table + build/compile receipts: `evidence/build-arms-20261217.log`,
`evidence/compile-arms-20261217.log`, `records/w18d-inputs-20261217.json`.

## 1. Venus: (re)build the arms — optional, only if the staged copies are lost

The built packages live in `/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-{A,B}`
(NFS-visible). If they are gone, rebuild deterministically (refuses over an existing build;
re-proves every anchor; re-runs the identity rule):

```bash
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm
timeout 300 python3 bin/build_arms.py /home/user/projects/loom-optimized/tmp/w18d-20261217-rebuild
# compare the six shas per arm against §0 / evidence/build-arms-20261217.log — they must match
```

Compile gate already passed for both arms (`evidence/compile-arms-20261217.log`): capture kernel
root-compiles from both patched files to identical hsaco `21fb8573…` (= W15-A's served kernel);
untouched kernels byte-identical pristine vs patched on both arms; unrooted rejection is the
documented class only. Re-run `bin/compile_arms.sh` only if the packages are rebuilt.

## 2. Venus → casper staging

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); echo $TS   # remember it; the window and any retry share it
W18=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm
B=/home/user/projects/loom-optimized/tmp/w15a/pkg-base           # support-file source of truth
timeout 120 ssh austinsr@192.168.4.15 "mkdir -p /home/austinsr/w18d-$TS/{stage/pkg-a/program,stage/pkg-b/program,decks,backup,kl,records,log,dd}"
# arm A package: 113c95b7 llm + shared support files
timeout 120 scp $B/program/{prepare,control,service,storage}.loom \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/pkg-a/program/
timeout 120 scp $B/model.json austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/pkg-a/
timeout 120 scp /home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-A/program/llm.loom \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/pkg-a/program/llm.loom   # use the built file, not step0-pristine
# arm B package: same support files + the d2edf75-patched 534f6e73 llm
timeout 120 scp $B/program/{prepare,control,service,storage}.loom \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/pkg-b/program/
timeout 120 scp $B/model.json austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/pkg-b/
timeout 120 scp /home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B/program/llm.loom \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/pkg-b/program/llm.loom
# scripts + deck + prompt
timeout 120 scp $W15A/bin/{kl_probe.py,kl_capture.py} $W15A/bin/l2-ids-103.json \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/          # W15A=…/refbase-20261215/w15a-gates-window
timeout 120 scp /home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/stage/
timeout 120 scp $W18/bin/window_w18d.sh austinsr@192.168.4.15:/home/austinsr/w18d-$TS/
timeout 120 scp $W18/bin/deploy-w18d-kl.json \
  austinsr@192.168.4.15:/home/austinsr/w18d-$TS/decks/
# PINS file (the driver's preflight verifies it)
timeout 60 ssh austinsr@192.168.4.15 "cd /home/austinsr/w18d-$TS/stage && \
  sha256sum pkg-a/program/*.loom pkg-a/model.json pkg-b/program/*.loom pkg-b/model.json \
    kl_probe.py kl_capture.py registration_poll.py l2-ids-103.json > PINS && cat PINS"
# verify every staged sha against §0 BEFORE the window (fail closed here, not on the card):
#   pkg-a/program/llm.loom = 8a0dc174…   pkg-b/program/llm.loom = 9e5c760f…
#   support files = the five shared pins; scripts/deck/ids = §0
```

## 3. Casper: the window

```bash
timeout 60 ssh austinsr@192.168.4.15   # connectivity; then, on casper:
cd /home/austinsr/w18d-$TS
# dry rehearsal of the driver's phase list is not possible (it mutates); go straight in,
# phase by phase so a failure leaves a known state:
timeout 2400 TS=$TS bash window_w18d.sh --stop-after preflight   # pins, backups, stage verify
timeout 2400 TS=$TS bash window_w18d.sh --stop-after arm-a       # A: swap, serve, probe, capture A1
timeout 2400 TS=$TS bash window_w18d.sh --stop-after arm-b       # B: swap, serve, probe, capture B1+B2
timeout 2400 TS=$TS bash window_w18d.sh --stop-after restore     # production back + verified
```

Each `--stop-after` run re-executes only that phase (the driver's phase machine); production is
stopped inside arm-a/arm-b and restored by the restore phase. Expected duration per phase:
preflight < 2 min; arm-a ≈ 10-15 min (one swap + registration + probe + 1 capture); arm-b ≈ 15-20
min (one swap + registration + probe + 2 cold captures); restore ≈ 5 min. Registration of a
sequence package happens at startup; the first arm of a session may be slower than the estimate
(kl-c1 precedent) — the poll is bounded at 840 s and fails closed.

**Between phases the production service is DOWN** — that is the serialized card window; do not
leave it in that state (see failure handling).

## 4. Failure handling

- **Driver dies mid-arm** (production down, arm drop-in installed): manual restore —
  ```bash
  sudo -n rm -f /etc/systemd/system/loom-serve-gfx12.service.d/30-w18d-kl.conf
  # reinstall the six production files from the window's own backups (preflight wrote them):
  cd /home/austinsr/w18d-$TS && for f in program/llm.loom program/control.loom program/prepare.loom \
      program/service.loom program/storage.loom model.json; do
    cp -p backup/$(echo $f | tr / _) /opt/loom/Inkling-2-Mini-fp8kv/$f.w18d-new
    mv /opt/loom/Inkling-2-Mini-fp8kv/$f.w18d-new /opt/loom/Inkling-2-Mini-fp8kv/$f
  done
  sudo -n systemctl daemon-reload && sudo -n systemctl reset-failed loom-serve-gfx12
  sudo -n systemctl start loom-serve-gfx12
  # verify: the six shas = §0 production pins; /v1/models = inkling-4x192k-agent; one real completion
  ```
  (or simply re-run `TS=$TS bash window_w18d.sh --stop-after restore` — same effect, with the
  driver's own verification). Record the arm FAILED; no partial capture is ever scored.
- **Probe refusal on an arm** (shape/pad/finite): fail closed, restore, report verbatim. The pad
  sentinel is `0x80644000 ×6` (measured, both hosts); a −inf expectation is the known-wrong gate
  (W15-A `records/kl-probe-attempt1.log`).
- **C1 floor failure (B1 ≠ B2)**: window verdict UNINTERPRETABLE (PLAN §5.1); keep all rows + logs,
  restore, report. Do not compute a candidate verdict.
- **Registration timeout**: same manual restore path; the retry starts clean (fresh TS).

## 5. Venus: scoring (after the window; no card)

```bash
W18=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm
W15A_BIN=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin
S=/home/austinsr/w18d-$TS
mkdir -p "$W18/work"
timeout 120 scp "austinsr@192.168.4.15:$S/kl/*" "$W18/work/"
cd "$W18/work"
for r in A1 B1 B2; do
  timeout 120 python3 "$W15A_BIN/kl_npz.py" $r $r.npz
done
timeout 300 python3 /home/user/projects/inkling/tools/kl-stats.py A1.npz B1.npz | tee "$W18/records/kl-stats-A-vs-B.txt"
timeout 300 python3 /home/user/projects/inkling/tools/kl-stats.py B1.npz B2.npz | tee "$W18/records/kl-stats-B-vs-B-floor.txt"
sha256sum A1.bin B1.bin B2.bin *.meta.json | tee "$W18/records/kl-rep-shas-venus.txt"
```

Scorer pin: `inkling:tools/kl-stats.py` = `60448f596fe32efa9271106877391cf7976a3bb261e53858975ed3fe64052d83`
(same file l2battery loads and selftests against — PLAN §3). The C1 floor pair is B1-vs-B2; the
candidate pair is A-vs-B. Apply the PLAN §5 verdict rule to the printed numbers; write the verdict
into `records/w18d-kl-verdict-<date>.json` with: both row shas per arm, the scorer output verbatim,
non-finite counts, the instrument identity block (patcher sha, support shas, diff sizes, capture
kernel hsaco `21fb8573…`), and the claim class (`tested`; scope = depth 102, plain_qa, one
position, one window).

## 6. Records to commit (AGENTS §3) before any document cites a number

- `records/kl-rep-shas.txt` (driver-written, per rep) + the pulled `A1/B1/B2.bin` + `*.meta.json`
- `records/kl-stats-A-vs-B.txt`, `records/kl-stats-B-vs-B-floor.txt`, `records/kl-rep-shas-venus.txt`
- `records/w18d-kl-verdict-<date>.json` (verdict rule application + instrument identity block)
- `records/preflight.json`, `records/restore-completion.json`, driver logs (`log/driver.log`,
  `log/kl-*.log`) — copy the window's `records/` + `log/` back to venus and commit
- `evidence/` already holds: build-arms log, compile-arms log, patcher selftest, casper read-only
  check (2026-12-17)

## 7. Budget and stop

| item | budget |
|---|---|
| card occupancy (all phases) | ≤ 90 min (expected ≈ 40) |
| host-driver timeout per phase | 2400 s |
| registration poll | 840 s bound |
| capture | 600 s bound |
| venus scoring | ≈ 5 min, no card |
| optional 184k extension tier | +20 min card, only on DIAGNOSTIC/FAIL (PLAN §7) |

Stop reasons to honour: pin mismatch anywhere; probe refusal; registration timeout; C1 floor
failure; any sign of a second loom-serve on the device. On stop: restore, verify, report with the
claim vocabulary (`tested` / `refuted` / `unsupported` / `timeout`), never an unqualified
"verified".
