# PLAN — Lane W8-A (implement-qwen4): combined candidate (gemv fusion + FK1-lite + FK3-sound) A/B window, casper R9700 GPU 1

Pre-registered 2026-12-15 (this file's mtime is the freeze time), BEFORE any swap, probe or
measurement on casper beyond the read-only state read-back of §0. Any decision number taken
before this file existed is void. The decision rule (§3) is frozen here before a single slot
runs; the analyzer (`bin/analyze_w8a.py`, sha in §10) recomputes every ratio from raw committed
records and its output is the decision — never the driver's, never a mean of means.

## 0. State read back before this plan (read-only)

Casper (`ssh austinsr@192.168.4.15`, 2026-12-15T18:51:04Z):
- `systemctl is-active loom-serve-gfx12` → `active`; `/v1/models` → id `inkling-4x192k-agent`.
- `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` → `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (arm A = production).
- `.../program/prepare.loom` → `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`.
- drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf` → `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` (production).
- decks: `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` → `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` (production);
  `.../deploy-fp8-4x192k-big.draft0.json` → `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` (window deck).
- GPU-1 cumulative dmesg page faults: **87** (same baseline W6-A/W7-A ended at); no stray `*.new` files in the program dir.

Venus (local):
- Arm B artifact `build/casper-deployed.w8a-combined.loom` → `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`, 5,904,465 B, 84,701 lines (assembly receipts §1).
- 33k timing prompts `tools/c2/attnvar-window-20261213/evidence/prompts.json` → `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` ✓ (4 distinct prompts).
- W6-A harness shas re-verified in §10 before staging.

## 1. Arm B assembly (completed before this plan; receipts in `build/`, `evidence/ASSEMBLY.md`)

Arm B = the three refbase-20261215 patches applied to the pristine monolith
`113c95b7…` (83,582 lines), in the dispatch order w4b → w6d → w7b:

| patch | sha256 (of the patch file) | lane artifact it reproduces |
|---|---|---|
| `w4b-gemvgroup/w4b.patch` (gemv group fusion, advance band) | `2782cf97051a6d0a0d2a84f33d22c4d0bc5a89cb6bcfed0a9f62545c795aeccc` | `casper-deployed.w4b.loom` `3c56d474…` |
| `w6d-o1-impl/w6d-o1.patch` (FK1-lite stat+add fusion, verify band) | `8545790a4c19131b53682aae667ef932ab744bb1023896ecee42064df2edd29f` | `casper-deployed.w6d-o1.loom` `631fffd0…` |
| `w7b-fk3-sound/w7b-fk3.patch` (FK3-sound conv-chain rewrite, verify band) | `d02c2104ed87e4bfbca9277aad1aabe58cb7338e349671f0b7371b7e3cd46bda` | `casper-deployed.w7b-fk3.loom` `e5d5f703…` |

Assembly facts (all fail-closed checks passed; full log `evidence/ASSEMBLY.md`):
- Pairwise hunk disjointness in pristine coordinates, extended by 3 context lines: verified
  (`bin/overlap_check.py`, exit 0) — no two patches touch the same line or context.
- Each patch alone reproduces its lane artifact byte-exactly (pristine+w4b = `3c56d474…`;
  pristine+w6d = `631fffd0…`; pristine+w7b = `e5d5f703…`).
- **Trap found and handled**: w6d's hunk #1 is a zero-context pure insertion
  (`@@ -20421,0 +20422,178 @@`); patch(1) cannot anchor it and, applied after w4b's +435-line
  shift, inserted the FK1-lite kernel def mid-kernel-body (caught by whole-file typecheck:
  STRUCTURE/012, STRUCTURE/049 at combined :20422). Rebuilt: the 184 anchored w6d hunks applied
  normally (+933 offset, fuzz=0), and the 178-line def block — verified equal to both the patch's
  `+` lines and the byte-pinned w6d artifact's lines 20422..20599 — was inserted at the computed
  position (before line 20856 = pristine 20421 + 435).
- Step-2 invariants: verify band byte-identical to the w6d artifact's verify band (15,129 lines);
  advance band byte-identical to the w4b artifact's advance band (16,260 lines).
- **Order-independence proof**: the alternate route w7b → w6d → w4b produced a byte-identical
  file (`cmp` equal; both `534f6e73…`).

Compile (gfx1201, SDK 0.3.0, `build/compile-all.log`):
- unrooted: pristine and combined both rejected with the documented
  `error [COMPILE/REQUEST]: unrooted module has mixed default entry categories` — identical
  rejection class, no structure errors in the combined file (root-scoped compiles are this
  monolith's compile mode; each typechecks the whole file).
- root compiles from the combined file, all exit 0 / status OK, hsaco byte-identical to the lane
  artifacts: `g_ink_attngrp8_t4_q8_r1` `714f50f1…` (w4b pin), `g_ink_sconv_stat_add_c2304_t4`
  `85946d2d…` (w6d pin), `g_ink_sconvt_swa_kv_prep_store` `ba8c9cac…` (w7b pin = sconvt16
  card-verified), `g_ink_sconvt_dyn_kv_prep_store` `e56f9c34…` (w7b pin).
- untouched-kernel codegen stability: `g_ink_sconvt_stat_add_c2304` root-compiled from pristine
  AND combined → byte-identical hsaco `10e2ef11…` both.

Launch-count ledger (combined, `build/ledger-final.txt`; every lane number reproduced fail-closed):

| count | pristine | combined | delta |
|---|---:|---:|---:|
| verify-band dispatch sites (kernel.launch + template.apply) | 5158 (4006+1152) | **4974** (3822+1152) | −184 = −88 (FK1-lite) − 96 (FK3) |
| verify band, t4-reachable walk (`band_walk.py` t4) | 1979 | **1795** | −184 |
| verify band, t1-reachable walk | 1603 | **1603** | 0 (t=1 transparency) |
| advance band, t4-reachable walk | 1731 | **1603** | −128 (static-optimistic; see below) |
| whole-file strict kernel.launch | 8239 | **7863** | −376 = −192 − 88 − 96 |
| whole-file `kernel.launch` substring (lane "8403" convention) | 8403 | 8029 | −374 (+2 launch.config lines for 2 new defs) |

**Premise flag on the dispatch's expected 1,542**: the arithmetic 1,982 − 256 − 88 − 96 mixes
bands. The 1,982-dispatch clean decode iteration (casper-profwin-20261214) has the VERIFY band's
kernel composition (240× `g_mv_q8_0_k2304_t4_q8_r1`, 152× rms_norm_q8, 96× ctrl_apply — matching
the verify-band t4 walk, 1979 static ≈ 1982 dynamic), and the gemv fusion's −256 is an
ADVANCE-band, t∈{2,3,4} runtime figure (304 fusible → 48 fused; its static file delta is −192
because the 64 bf16 launch sites stay for t>4). No band of the combined file counts 1,542: the
verify band's t4 walk counts **1795**. The advance band's static t4 walk counts 1603 (the walker
counts the 64 `%w4sep`-wrapped bf16 sites optimistically; the runtime band figure is 304→48).
Stated as counted; the window measures end-to-end, not dispatch counts.

## 2. Question

Do the three launch-site fusions together — W4-B gemv group fusion (advance band, 304→48 per
t≤4 band visit), W6-D FK1-lite (verify band, stat+add fused, −88 launches), W7-B FK3-sound
(verify band conv chains 5→3 per else-path visit, −96 launches) — reproduce or exceed the ≈1.2 %
decode gain the gemv fusion alone showed (W6-A 12/16 + W7-A 13/16, pooled median rT 0.9876), on
the draft0 deck at 4×33K/256, such that the combined candidate clears the pre-registered bar?

## 3. Decision rule (FROZEN — the analyzer's output is the decision)

Definitions (identical metric family to W6-A/W7-A): per run `decode_time_sum` = Σ per-session
`decode_s`; per measured pair i: **rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)** (decision;
"median(B)/median(A) ≤ 0.995" is a TIME-ratio reading — the same reading W5-A/W4-B/W6-A/W7-A
applied to identical rule text), `rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)` (secondary, reported).
"Pair favours B" ⇔ rT_i < 1.

**PASS iff median(rT) ≤ 0.995 AND count(rT<1) ≥ 12/16.**

**The dispatch-specified mixed branch, stated pre-data: if median(rT) ≤ 0.995 but fewer than 12/16
pairs favour B → REPORT-ONLY.** The window reports the numbers, names the unmet clause, and stops:
no PASS verdict, no FAIL verdict, and **no extension phase is pre-registered** (W6-A's EXTEND
trigger belonged to the gemv-only window and its 32-pair pooled rule; arm B here is a different
program, so a pooled statistic across windows is not defined for it). The combined candidate stays
a candidate; the deployment decision is deferred to the controller. This is the dispatch's own
wording ("state what happens if <=0.995 but <12 (report only)"), frozen here before any slot runs.

**FAIL iff median(rT) > 0.995** (regardless of favour count; the unmet clause is named).

Sign-test context (analyzer-reported, not bars): P(X≥12|Bin(16,½)) = 0.0384.

## 4. Equivalence gate — the W6-A short-context byte-identical suite, re-run fresh

Same four groups as W6-A PLAN §1 / W7-A §1, same named outcomes, every run a fresh restart
(except G2b's r2), draft0 deck active, ~102-token prompts, 256 completion tokens, T=0 seed 7,
cached==0:

- **G1a** — t=4 regime, 4 sessions: `g1a_a1 g1a_a2 g1a_b1 g1a_b2`. PASS iff all four identical
  per session on (text_sha256, tokens, prompt_tokens).
- **G1b** — t=1 regime: `g1b_a1 g1b_a2 g1b_b1 g1b_b2`, 1 session.
- **G2a** — t=2 regime (FK1-lite/FK3 else-path lower edge), 2 sessions: `g2a_a1 g2a_a2 g2a_b1 g2a_b2`.
- **G2b** — same-restart repeats: `g2b_a_r1 g2b_a_r2 | g2b_b_r1 g2b_b_r2` (r2 no restart).

Within-arm mismatch → `GATE_UNSTABLE` (instrument); within-arm stable but cross-arm mismatch →
`GATE_FAIL` (wiring); overall `GATE_PASS` iff all four pass (comparator `bin/compare_gates.py`,
byte-identical W6-A reuse; analyzer re-checks from embedded summaries). **Any non-PASS: window
aborts before timing**, restore, verdict INCONCLUSIVE-GATE. Scope if GATE_PASS: content
equivalence **tested** at t=1/t=2/t=4, ~102-tok, ≤4 sessions, T=0 seed 7, on `534f6e73…` vs
`113c95b7…`; logprob-level `unsupported` (service computes no logprobs).

**33k full-text equality is NOT a gate** (W5-A `EQUIV_UNSTABLE`; W6-A/W7-A forensics: within-arm
restart flips ≥ cross-arm). Cross-arm 33k text-sha differences are forensics only.

## 5. Timing window — 16 adjacent pairs (cycle 1 warm-up discarded)

- **17 cycles**, each = 2 adjacent slots; **every slot starts from a fresh service** (program swap
  + restart: empty pool, empty prefix cache, cold page tables). Cycle order alternates: odd cycle
  (A,B), even cycle (B,A); cycle 1 = (A,B) warm-up, discarded (W5-A/W6-A/W7-A precedent);
  cycles 2..17 = the 16 measured pairs.
- Per slot: install arm program (backup + `.new` + sha verify + atomic `mv` + read-back) → restart
  → wait ready (bounded 900 s) → verify (program sha on disk, unit active, model id, one
  completion) → run the 4×33k workload (4 token-disjoint 33,390-token prompts, `max_tokens 256`,
  `temperature 0.0`, `seed 7`, streaming, 4 concurrent sessions) → record GPU state before/after
  (mclk, junction temp, VRAM, cumulative page faults; per-slot `page_fault_delta`).
- Per-slot gates: prompts-sha pin; shape gate prompt_tokens ∈ [30000, 34000]; prefix-cache gate
  cached_tokens == 0; token-count gate exactly 256 completion tokens (`TOKEN_COUNT_REFUSED`).
- Serialized arms: the two arms of a pair never run concurrently (one loom-serve per device).

## 6. Falsifiers and window-level outcomes (analyzer-computed)

1. **CARD_FAULT**: any run with GPU-1 page-fault delta > 0 → window void, restore once, NO retry
   (trap 46). Baseline cumulative count 87 recorded at setup.
2. **DRIFT**: |median(decode_time_sum A, cycles 14..17)/median(A, cycles 2..5) − 1| > 0.05 →
   INCONCLUSIVE-DRIFT.
3. **UNDERPOWERED-NO-DECISION**: fewer than 16 complete measured pairs → no decision (fail closed;
   the dispatch acceptance requires the full 16); descriptive subset stats reported.
4. Refusals (prompts-sha / shape / cache / token-count) → incomplete slot; **3 cumulative failed
   slots → halt**, restore, UNDERPOWERED path.
5. **GATE failure** → INCONCLUSIVE-GATE, abort before timing.
6. **HARD CAP**: 240 min from driver start, 15 min stop buffer; projection after each cycle; on
   breach: stop, restore, `cap_stop.json`, flag UNDERPOWERED. Expected usage ≈ 40 min (W7-A took
   36.5 min for the same 50-slot shape).
7. NOT falsifiers: 33k cross-arm text-sha differences (§4).

## 7. Restore contract (mandatory, every exit path — normal, gate abort, refusal, cap, ERR, SIGINT/TERM)

1. Program: restore `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` from the production backup
   (`.new` + sha verify `113c95b7…` + `mv` + read-back).
2. Drop-in: re-install the saved production `10-variant.conf` byte-identical (sha `7c5804bf…`
   verified after copy); `daemon-reload`; `restart loom-serve-gfx12`.
3. Verify: unit active; `lean-kernel/scripts/casper-serve-ready.sh` prints READY (from venus after
   the window, plus the in-driver checks); program sha `113c95b7…`; `prepare.loom` sha
   `3a111c8a…`; `/v1/models` id `inkling-4x192k-agent`; one real completion; deck read-back
   (drop-in `--model=` line points at `deploy-inkling-4x192k-agent.json`, deck file sha
   `ab5de9d3…`); page-fault delta recorded; `restore_receipt.json` written.
4. Any restore failure = CRITICAL, manual intervention named in the report. A window that ends
   without the restore receipt is reported as such, not as a clean finish.

## 8. Boundaries

GPU 1 only (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`). Never GPU 0 (`0000:05:00.0`), never
`loom-serve-qwen35`/radiance/`:8081`/`casper-gpu-api`. `/opt/loom` program swap only within the
window, with backup + `.new` + sha sidecar + restore (§7). `timeout` on every ssh/request/wait.
Never `find /`. Scratch on casper: `/home/austinsr/wt/w8a-combined/work/`. Local writes confined
to this directory; no git commit. Fail closed on any sha mismatch, refusal or HTTP failure:
stop, restore, report.

## 9. What this window does NOT claim

- No campaign benchmark number (T=0 paired comparison; `BENCHMARK-METHOD.md §0`).
- No kernel attribution: per `docs/45-PROFILING-STACK.md`, external profilers cannot see a Loom
  dispatch; the result is end-to-end. Launch-count facts are compile-time facts (§1), re-stated,
  not re-measured here.
- t=1 no-regression stays `not_attempted` as a PREREG-grade probe (G1b n=2 descriptive only).
- Whether the three fusions are individually or jointly responsible for any measured delta: the
  window measures the combined candidate only (per-fusion windows exist: W6-A/W7-A for gemv
  alone; FK1-lite and FK3-sound have no own window — their contribution is unattributable here).

## 10. Artifact set and frozen shas

This directory: `PLAN.md` (this file), `bin/` (w6a_workload.py, compare_gates.py — byte-identical
W6-A reuse; setup_casper.sh, run_window.sh — W8-A adaptations; analyze_w8a.py — the frozen
decision engine; overlap_check.py, compile_all.sh — assembly tooling), `build/` (assembly and
compile receipts), `evidence/` (pins.json, gate + timing records, driver.log, analyzer output,
restore receipts copied back from casper), `REPORT.md`.

W6-A reuse pins (re-verified before staging, §0): `w6a_workload.py` `6b142a96…`,
`compare_gates.py` `13a98dbb…`. `analyze_w8a.py` is derived from W6-A's `analyze_w6a.py` with
exactly one rule change (the §3 REPORT-ONLY branch replacing the EXTEND branch) and the arm
labels; its sha is recorded in `evidence/pins.json` and `window_meta.json` at driver start.

## 11. Rule provenance (quoted)

Dispatch: "PRE-REGISTER PLAN.md: arm A = 113c95b7, arm B = combined; equivalence gate = W6-A's
short-context byte-identical suite (t=1,2,4; ~102 tok); then 16 adjacent pairs at 4x33K/256, T=0
seed 7, draft0 deck, fresh restart per slot; rule: PASS iff median(B)/median(A) <= 0.995 AND
>=12/16 pairs favour B; state what happens if <=0.995 but <12 (report only). Restore contract."