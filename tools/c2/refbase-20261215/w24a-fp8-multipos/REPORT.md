# W24-A REPORT — fp8-vs-f16-twin multi-position KL (184k corpus) — card window as-run

**Lane:** W24-A (implement-qwen4) · **Date:** 2026-12-17 · **Card:** casper GPU 1 (`loom-serve-gfx12`, :8402)
**TS:** `20261217T004104Z` (one TS for both windows) · **Drivers:** W23-D fixed copies (D1 `df -k` fix only;
pin literals audited byte-identical by `w22d-audit-pins.py` 80/80 before staging)
**Pre-registration:** `../w22d-kl-followup/PLAN.md` (frozen 2026-12-17) + `../w23d-w22d-audit/RUN-SHEET-AUDIT.md`

## 1. Preflight (venus, all PASS)

| check | result | receipt |
|---|---|---|
| `w22d-audit-pins.py` re-run (cwd `/`) | AUDIT PASSED, 80 `[OK]`, 0 FAIL | `evidence/w24a-audit-pins-rerun.txt` |
| `w23d-stage-check.sh` re-run (cwd `/tmp`) | STAGE-CHECK PASS, both mirrors | `evidence/w24a-stage-check-rerun.txt` |
| casper live state | unit active; qwen35 inactive; 116,187,768 KB free; single :8402 listener; `/v1/models` = inkling-4x192k-agent | (session log; §4 read-back repeats) |
| staging | both trees staged; casper PINS == venus stage-mirrors (diff clean, both windows) | `evidence/w24a-staging.txt`, `work/PINS-casper-*.txt` |

**Deviation D7 (sheet defect, fixed in lane copy):** RUN-SHEET-AUDIT §4's staging loop scp destination
`"$H:/home/austinsr/$w/stage/$d/$f"` double-nests (`$w` already ends in `/pkg-X`; mkdir never creates the
double path) → first attempt died `scp: dest open ...: No such file or directory`, rc≠0, fail-closed, nothing
uploaded. Fixed in `work/stage-both.sh` to `$win` (window only). Pin literals untouched; PINS matched after fix.

## 2. Captures (window M COMPLETE; window O FAILED at arm-ofp8)

Window M (00:41:32Z–00:48:38Z, ~7 min of the 120-min budget), per-phase timeouts per RUN-SHEET-AUDIT §4 (D3-matched):

| phase | result | captures |
|---|---|---|
| preflight | PASS (disk 116,187,748 KB; D1 fix exercised) | — |
| arm-b | PASS | B1@102 row `588ca82f…` **== W21-A expectation (live match)**; B-corpus 360 rows (117 s) |
| arm-c | PASS | C1@102 `7f81b1b9…` **== expectation**; C2@102 (cold); C1/C2-corpus (cold restart) |
| arm-d | PASS | D1@102, D2@102 (cold) |
| restore | PASS — pins, drop-ins, registration, 8-token completion | — |

Window O (preflight PASS 00:48:40Z; arm-ofp8 FAILED 00:49:xx):

```
registration=failed after 3.0s (model w18d-kl-seq) — TERMINAL rejection; not waiting out the timeout
"error": {"code": 3, "message": "weight policy for 'output.weight' requires 259275168 bytes,
          reflected parameter has 492106752"}
```

Same decks + same December support registered for arms b/c/d minutes earlier → the variable is the
**November-generation arm program** (3037bff8+d2edf75) vs the December support weight policy. Deterministic
at prepare time; a fresh-TS retry of the identical construction cannot differ. Stop reason per PLAN §8 →
restore, report verbatim. **arm-of16 not_attempted** (same construction class, predicted identical
rejection; untested — a confirmation run is the first step of any follow-up). **All OF* captures
not_attempted; O1/O2/O3/O4/O5 not computable.** Window O as constructed (November program + December
support) is not executable on the December stack: W22-D proved compile gates but no old arm was ever
registration-tested on a card. Follow-up needs generation-paired support files, or a registration smoke
test before dispatch (a compile gate cannot catch a weight-policy rejection).

**Deviation D8 (driver defect, worked around, not code-changed):** after the terminal registration failure
the unit stayed **active** on the arm deck (registration failed but the server process kept running), and
`stop_arm` never ran → `30-w22d-kl.conf` remained in the drop-in dir. Driver `restore()` (a) died on the
ddir diff, and after manual drop-in removal, its `systemctl start` was a **no-op on the active unit** →
poll timed out 840 s (`registration=missing`, server still serving failed `w18d-kl-seq`). Manual recovery:
`sudo rm 30-w22d-kl.conf` + `sudo systemctl daemon-reload` + `sudo systemctl restart loom-serve-gfx12`,
then re-ran `--stop-after restore` → **RESTORE VERIFIED 01:04:03Z**. `restore()` should restart (or
stop-then-start) and remove any stale arm drop-in.

Card session total 00:41:32Z–01:04:03Z ≈ **22.5 min** (registered 210 min).

## 3. Scoring (venus; scorer `60448f59…`, npz `ab319690…`, anchors `e9a43ff7…`/`46ca61a7…`)

**§6.1 gates — all PASS:**

| gate | result |
|---|---|
| 1 reproduction | B1 `588ca82f…` ✓, C1 `7f81b1b9…` ✓ (row shas; full .bin shas equal too) |
| 2 depth-102 floor | C1 == C2 byte-identical (1/1; KL 0.000000) |
| 3 corpus floor | C1-corpus == C2-corpus **360/360 byte-identical across cold restart** (full .bin `1795621c…`; KL 0.000000) |
| 4 arm-D floor | D1 == D2 byte-identical (KL 0.000000) |
| 5 probe | PROBE OK ×3 arms: pad `0x80644000`×6, NaN 0, inf 0, finite 200058/200058 |
| 6 restore | verified (both windows) + independent venus read-back (§4) |

Receipts: `records/kl-stats-{c1-vs-c2-floor102,corpus-floor,d-floor102,M1-B-vs-C-corpus,M1-rev}.txt`,
`records/row-sha-gates.txt`, `records/kl-rep-shas-venus.txt`, `records/old-band-rescore.txt`.

**M1 — KL(B-new-fp8 ‖ C-new-f16-twin), nats, full vocab, 360 positions 512..183999**
(`records/m1-distribution-full.txt`):

```
mean=0.0028232768  p50=5.938167e-05  p95=0.01344251  p99=0.04182463  max=0.08637969  min=1.027646e-08
top-1 359/360 = 99.722% (divergent position 29696);  non-finite logits 0/72,023,040 per arm
bootstrap 95% CI on mean: [0.0019535, 0.0038257]  (10000 resamples, seed 20261217)
reverse KL(C‖B): mean 0.00306205, p95 0.01507412, max 0.1607101
```

Side-by-side with the November old-pair band (F2, re-scored this lane — reproduces exactly):

| stat | Nov band (old pair) | Dec new pair (M1) | Δ |
|---|---|---|---|
| mean | 0.0028036 | 0.0028233 | **+0.70%** |
| p50 | 5.968e-05 | 5.938e-05 | −0.5% |
| p95 | 0.014264 | 0.013443 | −5.8% |
| p99 | 0.041315 | 0.041825 | +1.2% |
| max | 0.081331 | 0.086380 | +6.2% |
| top-1 | 359/360 | 359/360 | = |
| reverse mean | 0.0030428 | 0.0030621 | +0.6% |

W21-A's n=1 value 0.004956: **86.7th percentile** of the new corpus distribution (86.9th of the Nov band) —
an ordinary upper-tail row, not an anomalous scale effect.

**Verdict per PLAN §6.3 (mechanical, stricter threshold, fail-closed):** mean 0.0028233 **> 0.0028036**
(+0.70%) → rule 4 **FAIL** (max clause also fires: 0.08638 > 10×mean; note the Nov band itself violates
that clause — max 0.08133 = 29× its own mean — so the clause is a PLAN defect at corpus scale, reported
not resolved). Within the continuity threshold 0.00304; the bootstrap CI contains the band value.
**M2 arm-D:** D1 == B1 byte-identical (`588ca82f…`, full .bin) → **span_l1 inert on the December stack;
CLEARED** as a cause of the W21-A FAIL; writer-side bisect (§5.4) not implicated.
**§6.4 table:** not traversable (O1/O2/O4/O5 need window-O captures). Established without window O:
span_l1 cleared; the December new pair's corpus distribution reproduces the November band within +6.2%/−5.8%
at every statistic.

**Ledger:** verdict FAIL per pre-registered rules → **no row 23** (W21-A precedent: FAIL → no row). Ledger
highest row verified = 22 (`docs/34-DEPLOYMENT-LEDGER.md:90`). No gates run (none warranted).

## 4. Restore + independent venus read-back (all PASS)

```
534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb  program/llm.loom      == pin
3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54  program/prepare.loom  == pin
ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633  program/control.loom  == pin
a390abcf...                                                       program/service.loom  == pin
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  program/storage.loom  == pin
00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607  model.json            == pin
units: loom-serve-gfx12 active; loom-serve-qwen35 inactive (untouched); casper-gpu-api active (untouched)
ddir: 10-variant.conf 20-stop-timeout.conf (exact); single :8402 listener; /v1/models = ['inkling-4x192k-agent']
completion: finish=length, 8 tokens; GPU page faults 85 total, 0 in window (last 2026-11-28; ledger row 22 also says 85)
```

Receipts: `evidence/w24a-restore-readback.txt`, `evidence/w24a-completion-faults.txt`,
`evidence/w24a-fault-dating.txt`, both windows' `records/restore-completion.json` (pulled under `work/`).

## 5. Skipped / not attempted

- Window O arm-of16 and all OF* captures: not_attempted (terminal registration rejection upstream; stop rule).
- O1/O2/O3/O4/O5: not computable (no OF/OF16 captures).
- Writer-side bisect (PLAN §5.4): not in this lane; not implicated by M2 anyway.
- D-corpus: out of scope per PLAN §6.3-M2 (unchanged).

## Records index (this lane; no git commit per dispatch)

`records/`: w24a-kl-verdict-20261217.json, kl-stats-*.txt (5), row-sha-gates.txt, kl-rep-shas-venus.txt,
old-band-rescore.txt, m1-distribution-full.txt · `evidence/`: audit/stage/staging/phase logs, restore
read-backs, fault dating · `work/`: stage-both.sh (D7 fix), TS.txt, PINS-casper-*.txt,
w22d-m-$TS/{kl,records,log} (8 captures + npz + driver logs), w22d-o-$TS/{records,log} (failure verbatim).