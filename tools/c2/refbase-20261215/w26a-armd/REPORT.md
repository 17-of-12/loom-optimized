# REPORT — Lane W26-A: EXP-2 arm D — fresh-overrun multi-row logit capture

Date: 2026-12-17. Card: casper GPU 1 only (`loom-serve-gfx12`, :8402); GPU 0 / qwen35 /
casper-gpu-api untouched. Window `w26a-20261217T035219Z`: **146 s** wall (install 2 s, arm-d 65 s,
arm-d2 66 s, restore 13 s). Production restored + verified (on-card `VERIFY_FAILS=0` + independent
venus read-back `records/venus-readback.txt`). No git commit. Pre-registered `PLAN.md` first.
Claim class **`tested`**, scope = captured cells of arms D/D2 only (sequences API on pkg-kl-B —
not the chat/production-program text path).

## Preflight

Venus gates: 4 tool selftests PASS (rowdiff/dedupe/meta-convert/kl-multi). `ids4-1028.json` built
by `bin/w26a-build-ids4-1028.py` (one-line diff of pinned `e0dff77e…`, `records/w26a-build-ids.diff`)
under tokenizers 0.21.0 — G-id-1/G-id-2 PASS, **equivalence gate 6/6**: every regenerated shipped
ids file byte-identical to the W23-B pins incl. `ids4-1025 = a17e6ee2…`; new
**`ids4-1028 = 89d194a4…1bf301a967ba`** (full in `records/w26a-ids-build-receipt.json`; prefix
parity `[:1025]==ids4-1025`, `[:1024]==ids4-1024`).
Driver `bin/window_w26a.sh` (`732ce72f…` source; staged `e4a2d3f4…` after PIN_MULTI
substitution): W24-C fixed driver `ee134407…` + PHASES `preflight install arm-d arm-d2 restore`
+ `PIN_IDS4_1028` (diff `records/w26a-driver.diff`); `--stage-check` PASS + 2 tamper tests
FAIL-CLOSED (phase drift, wrong pin) — `records/w26a-stage-check.txt`. Casper pre-check: 6/6 prod
pins, unit active, ddir = 2 prod drop-ins, one loom-serve (PID 2788451). Staged per RUN-SHEET-AUDIT
§4: `PINS-OK` from inside `stage/`. Deviations: none material; T arm (text re-confirm) skipped as
pre-registered (PLAN §2: production program ≠ pkg-kl-B; W22-A/A4 records committed).

## Arm D result

The engine packs the 4 concurrent fresh submissions as **3 full spans + 1 truncated span filling
the 4096 budget exactly + a continuation epoch**; **which session is truncated varies across fresh
restarts**: D (t_pre 4100): r1-3 truncate s2 (`split@1021+1025`; 3×1025+1021=4096), r4 s0; D2
(t_pre 4112): r1,r2 truncate s1, r3,r4 s2 (`split@1012+1028`; 3×1028+1012=4096). Each chunk = one
row (200058 softcapped f32 + 6 pad), keyed by `next_position` — **not** 1025 positions/session.
The truncation choice is not attributable from the records (`issue_t_utc` second-granular).
Per-cell sha verdict across the 4 fresh reps (`records/w26a-pairing.json`; 12 cells, **4 differ**):

| cell | reps (factorisation → row sha12) | verdict |
|---|---|---|
| D s0@1025 | r1-3 single `fb1af6228e11` ×3; r4 split `903bf48ade69` | **DIFFER** |
| D s2@1025 | r1-3 split `ee0fd09585c1` ×3; r4 single `285c7d98392f` | **DIFFER** |
| D2 s1@1028 | r1,r2 split `8c7763e45163`; r3,r4 single `68ce42caba17` | **DIFFER** |
| D2 s2@1028 | r1,r2 single `8c83801311ce`; r3,r4 split `8be3981780e5` | **DIFFER** |
| D s1,s3@1025; D2 s0,s3@1028 | fixed factorisation 4/4 | identical |
| split intermediate rows (1021/1012 keys) | reps holding them | identical |

The differing cells are **exactly** the sessions that changed factorisation class across reps;
within each class rows are bit-identical across fresh restarts (3/3, 2/2, 4/4). First differing
captured position = the **continuation-epoch output row**. Quantification (`records/rowdiff/`;
31 comparisons, rule-4 **OK 31 / WARN 0 / IMPOSSIBLE 0**; dv/dx values verbatim in the txts):

| pair | max\|Δv\| | max\|Δx\| raw | cols >256 ULP | margins capped a/b | am flip |
|---|---|---|---|---|---|
| D s0@1025 single-vs-split | 1.27684 | 1.49011 | 200011/200058 | 6.681/6.764 within | no |
| D s2@1025 split-vs-single | 0.599149 | 1.11441 | 199957/200058 | 5.692/5.671 within | no |
| D2 s1@1028 split-vs-single | 3.0047 | 3.81665 | 200044/200058 | 4.897/5.263 within, **> m/2** | no |
| D2 s2@1028 single-vs-split | 6.67324 | 7.67349 | 200047/200058 | 6.154/6.039 **exceeds margin** | no |

Cross-arm R4 (`d-r1-sK` vs W25-A `b-r1-r2-sK` @1025, same texts/package/deck): **all 4 differ**,
max|Δv| 0.657–2.544, argmax preserved. New crossref (`records/w26a-crossref-clean-decompositions.json`):
text 0's arm-A chunked fresh-1025 rows **==** arm-B 1024+cont rows at both 1024 (`66ac320f…`) and
1025 (`bd5028b8…`), 4/4 reps — clean decompositions agree; **arm D's overrun rows match neither**.

## Interpretation

1. **The known-nondet cell is captured and its logit rows are NOT bit-identical across fresh
   restarts** — EXP-2's "bit-reproducible" scope stops at the clean cells. The variation is fully
   explained by the epoch factorisation: given a fixed factorisation the KL arm remains
   bit-reproducible (new result, extending EXP-2 into the overrun cell); what varies across
   restarts is the **packer's choice of which session to truncate** → a different final row.
2. **Systemic, not rounding**: ~99.97% of columns differ by >256 ULP (max|Δv| up to 6.67 capped).
   The continuation output is a different numeric regime (inference from W25-B §2: t=4/16 hits the
   t<64 kernel family vs the large-t family — not instrumented here).
3. **Argmax preserved at every captured position** (0 flips; one pair exceeds top1−top2 without
   flipping — sound rule is one-way, no contradiction). The text fanout is therefore **not** an
   argmax flip at the final prefill row; "logits identical ⇒ fanout must be in sampling/decode"
   is refuted for this cell (logits do differ), but the row-difference→token-family chain is
   **not_attempted** (kl tap exports chunk-final rows only; text records are chat-template
   geometry on the production program).
4. **W25-A tension #2 resolved**: the fresh-overrun submission is a different epoch factorisation
   and its numerics follow it — arm B's clean 1024+cont result does not extend to it.

## Restore

Driver restore reinstalled all six prod files from pin-verified backups, `verify_prod_pins` +
ddir diff clean, registration ok, completion `tokens=50 finish=stop`, `w20d-restore-verify.sh
b8a4e2a2` (staged path) → **VERIFY_FAILS=0** (`records/restore-verify.txt`, `records/pins-after.txt`).
D8 honoured: both arms ended in `stop_arm` before restore. Independent venus read-back (separate
ssh, `records/venus-readback.txt`): **9/9 pins == production** (`534f6e73 3a111c8a ebe653e0
a390abcf 5133094f 00c66e64 / 7581042b 7c5804bf 4aa49897`), unit active, ddir exactly
`10-variant.conf 20-stop-timeout.conf`, 0 stray `.new`, `/v1/models` ready. Window dir left on casper at `/home/austinsr/w26a-20261217T035219Z`.

## Friction

**Unclear directions:** (1) "expected 1025 positions per session?" — answer: "no: 1 row per
engine chunk, keyed by next_position"; undocumented except by observation. (2) The D2 note "4100→
4112 aligned overrun" reads as if 4100 were the aligned cell; 4100 mod 16 = 4 — treated as "D2 =
the aligned one", per W25-A A4.
**Surprising defaults:** (1) The engine truncates exactly one session to fill 4096 and the choice
varies across fresh restarts by no resolvable arrival measure — a restart changes which session's
logits take the continuation path. (2) The whole window ran in 146 s, not 5–10 min. (3) `ssh`
behind `setsid nohup … &` still hangs to timeout (rc=124, W25-A's third occurrence) — costs 25 s.
**Missing tooling:** (1) No scorer consumes `w22b-kl-multi.py` metas directly; the chain needed a
lane copy for `d`/`d2` labels (one-line LABEL_RE change, `bin/w26a-dedupe.py`). (2)
`issue_t_utc` second-granularity cannot resolve arrival skew; sub-ms timestamps would settle it. (3) `gate/derive.py` not run (W25-A precedent: lane records only).

## Pre-existing findings (max 5)

1. **The nondet locus is now measurable at the logit level**: in the overrun cell the final
   prefill logit row differs across fresh restarts (factorisation-driven, max|Δv| up to 6.67,
   >256 ULP on ~all columns) while argmax is preserved. "Only sampling" claims must explain this;
   "an argmax flip" is refuted at the captured positions. `records/w26a-armd-verdict-20261217.json`.
2. **Clean decompositions are mutually equivalent** (arm A chunked 512/512/1 == arm B 1024+cont,
   text 0 at 1024/1025, 4/4 reps) — a determinism result W25-A had but never cross-compared; the
   overrun decompositions match neither. `records/w26a-crossref-clean-decompositions.json`.
3. **The packer truncates exactly one session to fill 4096** (3×1025+1021 / 3×1028+1012), the
   choice varies across restarts — W24-B M1's "unequal spans" has a measured shape; a
   reproducible overrun factorisation is not obtainable from fresh restarts alone.
4. **The kl tap exports chunk-final rows only** — intermediate-position logits are invisible; the
   row-difference→token-family chain needs a different instrument (not_attempted).
5. **W24-C's D1-class guard earned its keep again**: the PHASES/function drift tamper test fails
   closed on the lane driver (`records/w26a-stage-check.txt`); standardise in `tools/c2/windowlib/`.