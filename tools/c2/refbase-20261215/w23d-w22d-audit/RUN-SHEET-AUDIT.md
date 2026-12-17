# RUN-SHEET-AUDIT — W23-D (implement-halogen): audit + stage-check of the W22-D fp8 multi-position KL windows

**Date:** 2026-12-17 · **Audits:** W22-D (`tools/c2/refbase-20261215/w22d-kl-followup`, PLAN.md frozen
2026-12-17, not re-registered) · **Purpose:** make windows M and O runnable by a card lane.
**This lane touched no card and no service** (read-only ssh to casper; W22-D's artefacts untouched).

**Artifacts in this lane**

| file | what |
|---|---|
| `RUN-SHEET-AUDIT.md` | this document (as-run commands, budgets, restore list, blockers) |
| `bin/window_w22d-multi.sh`, `bin/window_w22d-oldpair.sh` | **fixed as-run copies** of the two W22-D drivers (one defect fixed, D1 below; pin literals byte-identical) |
| `bin/w23d-stage-check.sh` | stage-check that mirrors the RUN-SHEET §2 layouts and runs the **W23-D** drivers' `--stage-check` |
| `evidence/w22d-audit-pins-rerun.txt` | `w22d-audit-pins.py` re-run: **80 checks, 0 failures**, byte-identical to the committed `../w22d-kl-followup/evidence/evidence-audit.txt` |
| `evidence/w22d-stage-check-rerun.txt` | W22-D `w22d-stage-check.sh` re-run from `/tmp` (cwd-independent): **STAGE-CHECK PASS**, both mirrors |
| `evidence/w23d-stage-check-fixed.txt` | **STAGE-CHECK PASS** for the fixed (W23-D) drivers, both mirrors |
| `evidence/w23d-fix-parity.txt` | `diff` W22-D → W23-D drivers (only the disk-probe line) + identical pin-literal set hash |
| `evidence/casper-live-20261217.txt` | casper read-back: live package shas == the six production pins, unit/drop-ins/listeners/disk |
| `evidence/scorer-pins.txt` | scorer + November-anchor shas the audit does *not* cover (kl_npz.py, kl-stats.py, kl-a1/f16-fresh npz) |
| `evidence/row-identity-anchor.txt` | `w22d-row-identity.py` reproduced on the anchors + position-set parity vs the 184k capture |
| `evidence/old-band-rescore-rerun.txt` | `analyze-old-band.py` re-run: reproduces the F2 band exactly |

---

## 1. Audit — PASS (re-run, not transcribed)

```bash
cd / && timeout 600 python3 /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup/bin/w22d-audit-pins.py
```
```
AUDIT PASSED: every pin literal recomputed from source; drivers clean.     (exit 0)
  [OK  ] patcher sha — 2a7fba05039e3c51
  [OK  ] armD source recompute — 2dae5af2eb2b3fd8      [OK] armD source file matches recompute
  [OK  ] pkg-armD llm == recompute(534 + span_l1 swap + d2edf75) — c5639f248050fe9d
  [OK  ] pkg-oldfp8 llm == recompute(3037bff8 + d2edf75)        — ca67f6e9b6d6ebda
  [OK  ] reverse_nov_patch exits 0 / P' == 10d92c99e9241270 / pkg-oldf16 llm — 2a89f07604389d34
  [OK  ] oldf16 llm vs 6ed9429d: exactly 13 changed lines — 13 lines
  [OK  ] fp8 patched storage == recompute(5133094f + d2edf75)   — 5ca4b9c6e294b13f
  [OK  ] support prepare/control/service/model.json identical across all five packages (aa8d5185/3d9ac16a/b1c75c8e/ea19784b)
  [OK  ] cap-pkg-armD / cap-pkg-oldfp8 / cap-pkg-oldf16 / cap-3037-d2edf75 == 21fb8573...
  [OK  ] both drivers parsed pin literals — {'bin/window_w22d-multi.sh': 21, 'bin/window_w22d-oldpair.sh': 17}
```
80 `[OK]` lines, 0 FAIL; the output is **byte-identical** to the committed receipt
(`diff` clean, both 6,956 B) → nothing in the tree drifted since the W22-D receipt. Full file:
`evidence/w22d-audit-pins-rerun.txt`.

**Venus artefacts (§1 of the sheet) — all present, no rebuild needed.** The audit itself reads
`tmp/w22d-kl-followup/{pkg-armD,pkg-oldfp8,pkg-oldf16}`, `tmp/w18d-20261217/pkg-kl-B`,
`tmp/w18c-fp8-twin/build/pkg-kl-C`, `tmp/w15a/pkg-base`, the decks, ids and hsacos; the
stage-check additionally asserts 33 source files exist. Compile-receipt **contents** verified
(`evidence/cap-*.log` → `exit=0 hsaco=21fb8573…`, `spanl1-armD → 1f52c96b…`, `kvprep-Pf16 →
a3e49e9b…`) and the same hsacos are sha-asserted by the audit; the regenerator was not re-invoked
(5 × ≤900 s compiles whose outputs are byte-asserted already) — see Friction F2.

**Gap closed (the audit is venus-only):** the **live** package on casper — what `restore()`
actually compares against — was read back directly (`evidence/casper-live-20261217.txt`):

```
534f6e7353c0544f… program/llm.loom      3a111c8a5efd8251… program/prepare.loom
ebe653e0ea884177… program/control.loom  a390abcfc00a5cd0… program/service.loom
5133094f7abd220a… program/storage.loom  00c66e6404d2d52c… model.json
```
All six equal the drivers' production pins → the restore target on the real host is exactly the
registered one. Also on that read-back: unit `active`; drop-in dir = `10-variant.conf` +
`20-stop-timeout.conf` (the preflight `grep '^10-variant.conf$'` will pass); single listener on
8402 and none on 8405 (one `loom-serve` on the device); `/opt/loom/venv03/bin/loom-serve` exists
and its base-unit `ExecStart` args match the drivers' drop-in template (`--device=amdgpu://GPU-df296ae94fa9916a
--pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:8402`);
`/v1/models` serves `inkling-4x192k-agent` (the preflight curl gate passes); `sudo -n` works;
disk `df -k` = **116,188,040 KB (~110 GB) free** ≥ the 4 GiB gate.

## 2. Stage-check — PASS ×2 (and ×2 again on the fixed drivers)

```bash
cd /tmp && bash /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup/bin/w22d-stage-check.sh   # exit 0
cd /tmp && bash /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23d-w22d-audit/bin/w23d-stage-check.sh    # exit 0
```
Run from `/tmp` to prove cwd-independence (both scripts are absolute-path only). W22-D's run
reproduced `STAGE-CHECK PASS: mirrors at …/tmp/w22d-kl-followup/work/stage-mirror-{m,o}` and
both drivers answered `STAGE-CHECK OK: all staged pins + pairwise integrity verified`. The W23-D
run mirrors the same layouts from the same packages and runs the fixed drivers →
`STAGE-CHECK PASS: W23-D mirrors at …/w23d-w22d-audit/work/stage-mirror-{m,o}`. The M mirror's
`stage/PINS` matches §0 row-for-row (`9e5c760f`/`5ca4b9c6`/`75ed0d64`/`798d36ca`/`c5639f24` +
`ea19784b`); the O mirror gives `ca67f6e9`/`5ca4b9c6` and `2a89f076`/`798d36ca`.

`bash -n` clean on all seven shell files (both W22-D drivers, W22-D stage-check,
compile-receipts, W23-D drivers, W23-D stage-check); `python3 -m py_compile` clean on all five
python files. Driver-arg spot-check: `--stage-check` is accepted only as `$1` after the optional
`--stop-after` pair, which is how both stage-checks invoke it ✓.

## 3. Defects / risks

| id | sev | defect | action |
|---|---|---|---|
| **D1** | **blocker (both windows)** | Both drivers' preflight runs `free_kb=$(df -PK "$WORK" …)`. **Neither host's `df` accepts `-K`** (GNU coreutils — casper 9.7 *and* venus: `df: invalid option -- 'K'`). With `set -u` and no `set -e`, `free_kb` becomes empty and `[ "" -ge 4194304 ]` dies → `FAIL-CLOSED: insufficient disk:  KB free < 4194304`, i.e. **`--stop-after preflight` can never pass as written**, and every later phase needs preflight's `records/preflight.json` + `backup/`. W20-D's driver had no disk probe; the line is new in W22-D and unexercised because the lane had no card and `--stage-check` skips preflight. | **fixed** in `w23d-w22d-audit/bin/*` → `df -k` (+ a `case` guard so a non-numeric probe names itself). Fix is pin-neutral: `evidence/w23d-fix-parity.txt` shows the one-line diff and identical pin-literal hashes |
| **D2** | high (kill path) | RUN-SHEET §4's die-mid-arm command is `window_w22d-<m\|oldpair>.sh` → `window_w22d-m.sh`, **which does not exist** (the M driver is `window_w22d-multi.sh`). Same class as W22-A's actual death: `bash: …/w20d-restore-verify.sh: No such file or directory → DIE: RESTORE_VERIFY_FAILED rc=127`. | fixed in §4 of this document: exact per-window command names |
| **D3** | high (timeouts) | The documented `timeout 2400` per phase is **smaller than the phase's own internal budget**: `arm-c` = 4 × `timeout 900` polls + `600`+`600` depth captures + `1800`+`1800` corpus captures ≈ **8,164 s (3.4× the wrapper)**; `arm-b`, `arm-ofp8`, `arm-of16` ≈ 4,206 s each; `arm-d` = 3,000 s. A slow capture would be killed by the *wrapper*, mid-arm, with production down — a self-inflicted version of the §4 "driver dies mid-arm" path. | this document issues per-phase timeouts matched to the drivers' own budgets (no driver semantics changed) |
| **D4** | medium (budget text) | PLAN §8 / RUN-SHEET §7 say window M = "**6 corpus captures** + **4 depth-102**"; the driver performs **3 corpus + 5 depth-102** (B1, C1, C2, D1, D2; D-corpus is explicitly out of scope per PLAN §6.3-M2). Window O's "(2 corpus + 2 depth-102)" is correct. | reported (changing registered scope is not this lane's call); §5 below restates the correct count/cost |
| **D5** | medium (scoring path) | RUN-SHEET §5's pull is `scp -r "host:/home/austinsr/$W/{kl,records,log}" …`. Brace expansion does not happen inside the quotes and scp (SFTP transport, no remote shell) never expands them → `No such file or directory`, rc 1. W20-D's sheet used explicit paths (`scp host:$S/kl/* dest`). | fixed in §6: three explicit `scp` per window |
| **D6** | low | `capture_one`'s expectation parse is unguarded: `row=$(python3 -c "…m['row_sha256']…")` — a failed parse yields an empty `row` and a WARN instead of naming the meta file (W20-D grepped the file). The `cp … \|\| true` on the meta copy also swallows a missing file. Expectations are documented as non-gates, so behaviour stays correct; left as-is, reported. | reported only |
| **R1** | risk | **The f16 arms install the `798d36ca` storage over production `5133094f`.** Any abort between `install_arm pkg-c/of16` and its `stop_arm` leaves the f16 storage installed; the documented recovery (`--stop-after restore`, which reinstalls from `$WORK/backup`) covers it, and the live shas now match the pins, so a restore can be proven by read-back. | run order in §4 keeps `restore` inside every arm's path |
| **R2** | risk | `poll_ready` writes `poll-<tag>-<TS>.log` and `capture_one` writes `kl-<label>.log`; if a phase is **re-run** with the same TS the logs are overwritten (`>`), and `records/kl-rep-shas.txt` is append-only, so a re-run duplicates rows. Mitigation: one `--stop-after` per phase per TS (as the sheet instructs); pull the tree promptly. | noted in §4 |
| **R3** | verified non-risk | O1/O2 row-identity needs *identical position sets*: both November anchors carry exactly `{512·k : k=1..359} ∪ {183999}` = 360 rows, the same set a 184k/chunk-512 capture produces → the helper will not exit 2 (`evidence/row-identity-anchor.txt`). The helper reproduces its recorded results verbatim (0/360 identical, first div pos 512, max Δ 1.353e+01 at pos 58880, exit 1; pad 360/360 sentinel). | verified |
| **R4** | verified non-risk | The band re-score reproduces exactly (`evidence/old-band-rescore-rerun.txt`): `KL(fp8‖f16)` mean **0.0028036**, p50 5.968e-05, p95 0.014264, p99 0.041315, max 0.081331, top-1 359/360; reverse 0.0030428. W21-A's 0.004956 sits at percentile 86.9 of that distribution — the F3 threshold question stays open for the dispatcher either way. | verified |

## 4. Exact run commands (as-run, replacing RUN-SHEET §2–§4)

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); echo "$TS"                     # one TS for BOTH windows and any retry
L22=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup
L23=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23d-w22d-audit      # fixed drivers
T=/home/user/projects/loom-optimized/tmp/w22d-kl-followup                              # built packages
H=austinsr@192.168.4.15

# ---- preflight checks before touching the card (all three must print OK) ----
python3 "$L22/bin/w22d-audit-pins.py" | tail -1                     # AUDIT PASSED (80 checks)
bash "$L23/bin/w23d-stage-check.sh" | tail -1                       # STAGE-CHECK PASS (fixed drivers)
timeout 30 ssh -o BatchMode=yes $H 'systemctl is-active loom-serve-gfx12; df -k /home/austinsr | awk "NR==2{print \$4\" KB free\"}"'

# ---- stage both trees (from the BUILT packages; never from pkg-base) ----
timeout 60 ssh $H "mkdir -p /home/austinsr/w22d-m-$TS/{stage/pkg-b/program,stage/pkg-c/program,stage/pkg-d/program,decks,backup,kl,records,log,dd} \
                      /home/austinsr/w22d-o-$TS/{stage/pkg-ofp8/program,stage/pkg-of16/program,decks,backup,kl,records,log,dd}"
for spec in "w22d-m-$TS/pkg-b:/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B" \
            "w22d-m-$TS/pkg-c:/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C" \
            "w22d-m-$TS/pkg-d:$T/pkg-armD" \
            "w22d-o-$TS/pkg-ofp8:$T/pkg-oldfp8" \
            "w22d-o-$TS/pkg-of16:$T/pkg-oldf16"; do
  w=${spec%%:*}; s=${spec#*:}; d=${w#*/}
  for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom program/service.loom model.json; do
    timeout 120 scp "$s/$f" "$H:/home/austinsr/$w/stage/$d/$f"
  done
done
for w in w22d-m-$TS w22d-o-$TS; do
  timeout 120 scp "$L22"/../w15a-gates-window/bin/kl_probe.py "$L22"/../w15a-gates-window/bin/kl_capture.py \
    "$L22"/../w15a-gates-window/bin/l2-ids-103.json "$T/corpus-ids-184k.json" \
    /home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py "$H:/home/austinsr/$w/stage/"
  timeout 120 scp "$L22"/../w18d-kl-twoarm/bin/deploy-w18d-kl.json   "$H:/home/austinsr/$w/decks/deploy-w20d-kl.json"
  timeout 120 scp "$L22/bin/deploy-w22d-kl-corpus.json"               "$H:/home/austinsr/$w/decks/deploy-w22d-kl-corpus.json"
  timeout 60  ssh $H "cd /home/austinsr/$w/stage && sha256sum */program/*.loom */model.json kl_probe.py \
    kl_capture.py registration_poll.py l2-ids-103.json corpus-ids-184k.json > PINS"
  timeout 60  ssh $H "cat /home/austinsr/$w/stage/PINS" | diff - <(cd "$( [ "$w" = "w22d-m-$TS" ] && echo "$L23/work/stage-mirror-m" || echo "$L23/work/stage-mirror-o")/stage" && cat PINS) \
    && echo "PINS match the venus mirror for $w"
done
# ---- drivers (the FIXED copies) ----
timeout 120 scp "$L23/bin/window_w22d-multi.sh"   "$H:/home/austinsr/w22d-m-$TS/"
timeout 120 scp "$L23/bin/window_w22d-oldpair.sh" "$H:/home/austinsr/w22d-o-$TS/"
```

```bash
# ---- window M (arms b/c/d) — per-phase timeouts matched to each phase's own budget (D3) ----
cd /home/austinsr/w22d-m-$TS
timeout  300 TS=$TS bash window_w22d-multi.sh --stop-after preflight
timeout 4500 TS=$TS bash window_w22d-multi.sh --stop-after arm-b        # B1@102 + B-corpus
timeout 8700 TS=$TS bash window_w22d-multi.sh --stop-after arm-c        # C1/C2@102 + C1/C2-corpus
timeout 3300 TS=$TS bash window_w22d-multi.sh --stop-after arm-d        # D1/D2@102
timeout 1200 TS=$TS bash window_w22d-multi.sh --stop-after restore      # production back + verified

# ---- window O (old-pair control) — only after M's restore is verified ----
cd /home/austinsr/w22d-o-$TS
timeout  300 TS=$TS bash window_w22d-oldpair.sh --stop-after preflight
timeout 4500 TS=$TS bash window_w22d-oldpair.sh --stop-after arm-ofp8   # OF1@102 + OF-corpus
timeout 4500 TS=$TS bash window_w22d-oldpair.sh --stop-after arm-of16   # OF16@102 + OF16-corpus
timeout 1200 TS=$TS bash window_w22d-oldpair.sh --stop-after restore
```

Abort path (D2 corrected): from `w22d-m-$TS` use **`window_w22d-multi.sh`**, from `w22d-o-$TS`
use **`window_w22d-oldpair.sh`**, always `TS=$TS bash <driver> --stop-after restore`; confirm with
`sha256sum` on the six `/opt/loom/Inkling-2-Mini-fp8kv` files against §1 of this document, then
`/v1/models` + one `max_tokens=8, temperature=0` completion.

## 5. Card / wall budget per arm (measured, not guessed)

Measured inputs: W20-D's as-run `driver.log` (`stop` 3 s, `start`→registered 9 s, probe ≤1 s,
depth-102 capture ≤1 s, cold `restart`→registered 9 s, `restore` 13 s, whole 3-capture window
**58 s**); W22-A's driver.log (~15–18 s per 512–4,097-token round, rows=1); W19-C's measured casper
prefill `33,390 tok / 30.77–31.24 s warm` ≈ **1,075 tok/s** → a 184,000-id corpus capture ≈
**171 s** of prefill + row reads ⇒ **~3–6 min** against its 1,800 s bound (5–10× headroom).

| window / phase | driver-internal bound | realistic estimate | sheet's wrapper | matched wrapper (D3) |
|---|---|---|---|---|
| M preflight | ~2 s | 2 s | 2,400 | 300 |
| M arm-b | 4,206 s | **5–7 min** (B1 ~1 s + B-corpus ~170–360 s) | 2,400 ✗ | 4,500 |
| M arm-c | 8,164 s | **9–13 min** (2 depth-102 ~2 s, 2 corpus ~340–720 s, 2 cold restarts ~20 s) | 2,400 ✗ | 8,700 |
| M arm-d | 3,000 s | **1–2 min** | 2,400 ✗ | 3,300 |
| M restore | ~985 s (measured 13 s) | 15 s | 2,400 ✓ | 1,200 |
| **window M total** | 16,355 s worst case | **≈ 16–23 min** (budget 120 min ✓) | | |
| O arm-ofp8 / arm-of16 | 4,206 s each | **5–7 min each** | 2,400 ✗ | 4,500 |
| O preflight + restore | ~1,285 s | ~20 s | 2,400 ✓ | 300 / 1,200 |
| **window O total** | 9,697 s worst case | **≈ 11–15 min** (budget 90 min ✓) | | |
| staging upload (both trees, ~31 MB + drivers) | — | 1–3 min | 120 / file | — |
| venus scoring (§6) | — | ~15 min, **no card** | | |

**Run both windows in ONE card session: yes.** Serialized M→O the realistic occupancy is
**≈ 30–40 min** (staging + M + O + both restores), i.e. a quarter of the registered 210 min, and
leaving the card between M and O would only add a second stop/restore cycle and a second
fingerprint of the environment (the two windows share one TS, one stage pair, one restore chain).
Budget the session 60 min (worst realistic) and keep the 2,400 s-per-phase rule replaced by the
matched timeouts above.

## 6. Storage

| artefact | bytes | where |
|---|---|---|
| one 184k corpus capture (`<label>.bin`, 360 × 800,256) | 288,092,160 (274.7 MiB) | `$WORK/kl/` |
| window M captures (3 corpus + 5 depth-102) | 868,277,760 (~0.81 GB) | `w22d-m-$TS/kl/` |
| window O captures (2 corpus + 2 depth-102) | 577,784,832 (~0.54 GB) | `w22d-o-$TS/kl/` |
| staged packages (5 × ~6.2 MB) + ids 1,127,982 + tools/decks | ~32 MB | `$WORK/stage`, `$WORK/decks` |
| **casper total, both windows** | **~1.45 GB** vs the 4 GiB per-window gate; host has **~110 GB** free | verified `evidence/casper-live-20261217.txt` |
| venus side, 5 corpus npz (`kl_npz.py`, ~258.8 MB each) + pulled `kl/`, `records/`, `log/` | ~1.3 GB | NFS mount has 33.8 GB free ✓ |

Scoring pull (D5 fixed — explicit paths, one per directory):

```bash
for w in w22d-m-$TS w22d-o-$TS; do
  mkdir -p "$L23/work/$w"
  timeout 300 scp -r "$H:/home/austinsr/$w/kl"      "$L23/work/$w/"
  timeout 300 scp -r "$H:/home/austinsr/$w/records" "$L23/work/$w/"
  timeout 300 scp -r "$H:/home/austinsr/$w/log"     "$L23/work/$w/"
done
```
then run the §5 scorer set of the W22-D sheet (labels `B1 C1 C2 D1 D2 B-corpus C1-corpus
C2-corpus` / `OF1 OF16 OF-corpus OF16-corpus`; all produced by the two drivers — names verified
against the drivers' `capture_one` calls), plus the two `w22d-row-identity.py` invocations and
`analyze-old-band.py` (already re-run here, see `evidence/old-band-rescore-rerun.txt`).

## 7. Restore list (both windows; mandatory, last phase of each)

1. `/opt/loom/Inkling-2-Mini-fp8kv/{program/llm.loom, program/prepare.loom, program/control.loom,
   program/service.loom, program/storage.loom, model.json}` ← each window's own `$WORK/backup/…`,
   installed `cp → .new → sha verify → atomic mv`, then re-verified against the six production
   pins (`534f6e73… 3a111c8a… ebe653e0… a390abcf… 5133094f… 00c66e64…` — **live values confirmed
   equal** in `evidence/casper-live-20261217.txt`, which is what makes a read-back proof possible).
2. remove the arm drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/30-w22d-kl.conf`
   (done by every `stop_arm`), `daemon-reload`, and diff `log/ddir-before.txt` vs `ddir-after.txt`
   (dir must contain exactly `10-variant.conf`, `20-stop-timeout.conf` — confirmed on the host).
3. `systemctl reset-failed` + `start loom-serve-gfx12`; poll `inkling-4x192k-agent` ≤ 840 s; one
   real completion (`max_tokens 8, temperature 0`) asserted `finish_reason ∈ {length, stop}` and
   `completion_tokens == 8` — W20-D's `records/casper-window/restore-completion.json` shows that
   exact shape on this service, so the assertion holds.
4. GPU-0 / `loom-serve-qwen35` / `casper-gpu-api` untouched: the drop-in pins
   `--device=amdgpu://GPU-df296ae94fa916a` and the same `memory_bytes=32256mib` as the base unit
   (diffed in §1), and only one listener exists on 8402.
5. commit per window: `records/preflight.json`, `records/restore-completion.json`,
   `records/kl-rep-shas.txt`, `records/kl-*.meta.json`, `log/driver.log`, `log/kl-*.log`,
   `log/poll-*.log` (AGENTS §3) before any document cites a number.

## 8. Blockers

**One blocker, fixed here:** D1 (`df -PK`) — without it neither `--stop-after preflight` can pass,
so no arm and no capture can run. Everything else is either a documentation correction shipped in
this file (D2, D3, D5) or a report-only finding (D4, D6). **No card-side work is blocked any more
than it was:** packages exist, pins re-audit byte-identically, stage-checks pass on both the
frozen and the fixed drivers, and the live casper package matches the restore pins.

---

## Friction

1. **The preflight disk probe was never executable anywhere** — a `df -PK` line added on a host
   without a card, in a lane whose dry-check (`--stage-check`) deliberately skips preflight, and
   with no unit test that runs `preflight()`. The one function that cannot be dry-run is the one
   that decides whether the window can start. A `--preflight-dry` mode (everything except
   systemctl/sudo/curl) would have caught it on venus.
2. **Cross-lane copy drift without a checker.** D2 (wrong driver filename in §4), D4 (capture
   counts in PLAN §8) and D5 (the braced `scp`) are all mismatches between rendered instructions
   and the files they invoke; only the *pin* literals have a machine checker (w22d-audit-pins.py),
   so every other reference in a RUN-SHEET is verified by reading. A small lint that resolves the
   paths a sheet names and asserts them against the tree would catch this class.
3. **The audit cannot see the card host.** Every pin in W22-D is validated against venus copies
   while `restore()` compares against `/opt/loom/…` on casper; those two can differ (W19-A's
   family of bug). I had to ssh to close the gap by hand — a `remote-pins` mode in the auditor
   (or an as-run receipt) should be part of the window contract.
4. **Tooling ports:** `df -k` vs `df -PK` and shell brace expansion inside quoted scp arguments
   both worked in the sheet's source-of-inspiration (W20-D, venus) and do not work on the target;
   a 2-line shellcheck (or a dry `bash -x` of the sheet's command block on the target host) would
   flag both.
5. **Records layout is inconsistent between lanes**: W22-D's `bin/` holds the copies the drivers
   reference (`deploy-w22d-kl-corpus.json`) while the build tree keeps them under `decks/`, and
   `tmp/w22d-kl-followup/bin` lacks four files the lane `bin/` has (`w22d-row-identity.py`,
   `w22d-compile-receipts.sh`, `analyze-old-band.py`, `deploy-w22d-kl-corpus.json` — the last one
   is byte-identical in `decks/`, the first three are not present in the build tree at all).
   Harmless today (the drivers only need the drivers + reverse_nov_patch), but it means "the audit
   covers the lane" and "the lane's bin" are not the same set.
