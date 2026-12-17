# REPORT — Lane W8-A: combined candidate (gemv fusion + FK1-lite + FK3-sound), compiled and A/B windowed

Date: 2026-12-15. Window on casper R9700 GPU 1, 18:55:33Z → 19:31:53Z (36 m 20 s).
Pre-registered in `PLAN.md` (frozen before any swap; mtime 2026-12-15T18:53Z). All receipts in
this directory: `evidence/ASSEMBLY.md`, `evidence/pins.json`, `evidence/w8a-casper-evidence/`,
`evidence/ANALYZER-OUTPUT.txt`, build logs in `build/`.

## Verdict (frozen analyzer output, pasted verbatim)

    FINAL VERDICT: PASS — median(rT)=0.9807, count(rT<1)=16/16 (P(X>=12|Bin(16,1/2))=0.0384) — bar met: median<=0.995 and 16/16 favour B

The combined candidate `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`
(w4b gemv group fusion + w6d FK1-lite + w7b FK3-sound on monolith `113c95b7…`) cut the
4×33K/256 T=0 decode-time sum by a median **1.93 %** (rT median 0.9807), with **all 16 measured
adjacent pairs favouring B** — against the pre-registered bar (median ≤ 0.995 AND ≥ 12/16). The
dispatch's mixed branch (REPORT-ONLY) was never reached. Claim class: **tested** — end-to-end
paired A/B on the live service, one window, one deck (draft0), one workload.

## 1. Assembly (receipts: `evidence/ASSEMBLY.md`)

Three patches applied to pristine monolith `113c95b7…` (83,582 lines); pairwise disjointness in
pristine coordinates verified with 3-line context extension (`bin/overlap_check.py`, exit 0);
each patch alone reproduces its lane artifact byte-exactly (`3c56d474…`, `631fffd0…`,
`e5d5f703a018…`).

**Trap found and handled (the one real failure of this lane):** w6d's hunk #1 is a zero-context
pure insertion (`@@ -20421,0 +20422,178 @@`). patch(1) cannot anchor it; applied after w4b's
+435-line shift it inserted the FK1-lite `kernel.def` mid-kernel-body. Caught by the whole-file
typecheck: `STRUCTURE/012` + `STRUCTURE/049` at combined :20422 (`build/compile-unrooted-full.log`,
first attempt). Rebuilt position-exactly: 184 anchored w6d hunks (`--fuzz=0`, all offset +933) +
the 178-line def block (verified equal to both the patch's `+` lines and the byte-pinned w6d
artifact's lines 20422..20599) inserted before line 20856 (= pristine 20421 + 435).

Combined invariants: verify band byte-identical to the w6d artifact's (15,129 lines); advance band
byte-identical to the w4b artifact's (16,260 lines); alternate route w7b→w6d→w4b produced a
**byte-identical** file (`cmp` equal). Final: **84,701 lines, 5,904,465 B, sha `534f6e73…`**.

## 2. Compile (gfx1201, SDK 0.3.0; `build/compile-all.log`)

Root-scoped compiles from the combined file (each typechecks the whole file), all exit 0 / status
OK; hsaco byte-identical to the lane pins: `g_ink_attngrp8_t4_q8_r1` `714f50f1…` (w4b),
`g_ink_sconv_stat_add_c2304_t4` `85946d2d…` (w6d), `g_ink_sconvt_swa_kv_prep_store` `ba8c9cac…`
(= sconvt16 card-verified), `g_ink_sconvt_dyn_kv_prep_store` `e56f9c34…` (w7b). Untouched kernel
`g_ink_sconvt_stat_add_c2304` compiles to the **same hsaco** `10e2ef11…` from pristine and
combined. Unrooted compile: pristine and combined rejected with the identical documented
`COMPILE/REQUEST: mixed default entry categories` class — no new structural failure mode.

## 3. Launch-count ledger (`build/ledger-final.txt`; lane numbers reproduced fail-closed)

| count | pristine | combined | delta |
|---|---:|---:|---:|
| verify-band dispatch sites (launch+apply) | 5158 | **4974** | −184 = −88 (FK1-lite) − 96 (FK3) |
| verify band t4-reachable walk | 1979 | **1795** | −184 |
| verify band t1-reachable walk | 1603 | **1603** | 0 |
| advance band t4-reachable walk | 1731 | **1603** | −128 static-optimistic (runtime band claim 304→48) |
| whole-file strict kernel.launch | 8239 | **7863** | −376 = −192 − 88 − 96 |

**Premise flag:** the dispatch's expected 1,542 (1,982 − 256 − 88 − 96) mixes bands. The 1,982
dispatch capture (casper-profwin-20261214) has the *verify* band's kernel composition; the gemv
−256 is an *advance*-band t≤4 runtime figure (static file delta −192; the 64 bf16 sites stay for
t>4). No band of the combined file counts 1,542; the verify band's t4 walk counts **1795**. The
window measures end-to-end, not dispatch counts.

## 4. Equivalence gate (W6-A suite re-run fresh — `evidence/w8a-casper-evidence/equivalence_gate.json`)

**GATE_PASS**, all four groups byte-identical on (text_sha256, tokens, prompt_tokens),
cached==0, T=0 seed 7, draft0 deck, fresh restart per slot (G2b r2 same-restart):

    G1a (t=4, 4 sessions, ~102-tok): GATE_PASS  A_within=True B_within=True cross=True
    G1b (t=1): GATE_PASS   G2a (t=2, FK1/FK3 lower edge): GATE_PASS   G2b: GATE_PASS

Equivalence proved: **content-level** (byte-identical gate outputs at t=1/2/4, ~102 tok). Not
proved: logprob-level (service computes none), long-context content equality at ≥8k depth (L2
instrument is content-only there; 33k full-text equality is NOT a gate — W5-A `EQUIV_UNSTABLE`,
W6-A/W7-A forensics: 15/16 measured pairs differ cross-arm, within-arm restart flips ≥ cross-arm),
draft>0 decks, and any t=1 no-regression claim at PREREG grade (G1b descriptive: ratio 1.0131,
n=2/arm).

## 5. Timing window (16 adjacent pairs, warm-up cycle 1 discarded)

Protocol: draft0 deck (model `inkling-fp8-4x192k`), 4 × 33,390-token prompts, `max_tokens 256`,
`temperature 0.0`, `seed 7`, 4 concurrent streaming sessions, fresh restart per slot, program
swap with backup + `.new` + sha verify + atomic `mv` + read-back, GPU state + page-fault delta per
slot. Full pairs table: `evidence/ANALYZER-OUTPUT.txt`. Summary:

- median rT (decode-time B/A) = **0.9807**; rS (aggregate tok/s) median ≈ 1.0198 (+1.98 %).
- rT range 0.9540..0.9993; **16/16 < 1** (sign test P(X≥16 | Bin(16,½)) ≈ 1.5e-5).
- Falsifiers: card_fault_runs=[] (page faults 87 → 87 all window); drift 0.0174 ≤ 0.05;
  16/16 complete pairs; 0 failed slots; cap not approached (36 m 20 s of 240 min cap).
- Context (not a pre-registered statistic): gemv-alone pooled median was 0.9876 (W6-A 12/16 +
  W7-A 13/16 = 25/32). The combined candidate is at least as good and unanimous — but the two
  windows differ (program, deck state, day); treat as context, not a pooled claim.

## 6. Restore (independently verified from venus, 2026-12-15T19:32:09Z)

    113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224  program/llm.loom
    3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54  program/prepare.loom
    7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302  10-variant.conf
    active; model id inkling-4x192k-agent; page faults 87 (unchanged)
    casper-serve-ready.sh → READY: models=1 probe=READY

Driver-side restore receipt: `evidence/w8a-casper-evidence/restore_receipt.json` (deck read-back
`--model=…deploy-inkling-4x192k-agent.json`, deck sha `ab5de9d3…`).

## 7. Conclusions

1. The combined candidate clears the pre-registered bar decisively: **PASS, 16/16**, median
   decode-time −1.93 %. It is strictly stronger evidence than either single-fusion window alone.
2. The zero-context-insertion trap (w6d hunk #1) is a reusable warning for any future patch-stack
   work: **never apply a zero-context hunk after a line-shifting patch**; the whole-file
   typecheck is the catcher.
3. Per-fusion attribution remains open: FK1-lite and FK3-sound have no own windows; the combined
   candidate is measured as a whole.

## 8. What could not be determined here

- Attribution of the −1.93 % among the three fusions (no per-fusion windows for FK1-lite/FK3).
- Content equivalence at ≥8k context (L2 instrument limit) and at draft>0 deck.
- t=1 no-regression at PREREG grade (G1b n=2 descriptive, ratio 1.0131 — direction unfavourable
  but no noise-floor estimate exists for this instrument; not blocking, per PLAN §9).
- Whether the result replicates on a different day/window (single window; W7-A precedent shows
  ±1-pair replication variance).

## Friction

- Unclear directions: none — the dispatch's mixed-branch wording ("report only") was unambiguous.
- Surprising defaults: w6d's zero-context hunk #1 (the one trap; patch(1) accepts it silently
  against the wrong file state); w7a's `run_window.sh` carried pooled-extension logic, so the W8-A
  driver was rebuilt from the w6a single-window base instead of the w7a copy.
- Missing tooling: a `patch(1)` pre-flight that rejects zero-context hunks when the target file's
  line count differs from the patch's a-side by anything but an explained offset — would have made
  the trap impossible rather than caught-it-after.
## Correction 2026-12-17T13:26Z — the §3 ledger table's advance-band row "runtime band claim 304→48" is a runtime figure; the static figure is 304 → 112 (−192), and the premise flag's bf16 clause should read t==1 or t>4

Filed by lane W34-A. The whole original report above is preserved verbatim; this block
supersedes the reading of the §3 table's advance-band row and corrects one clause of the §3
premise flag.

Re-verified 2026-12-17 by brace-matching `@llm_advance` in the two committed programs
(`build/step0-pristine.loom` = program `113c95b7…`; `build/casper-deployed.w8a-combined.loom`
= program `534f6e73…`) and classifying every `kernel.launch` site by its enclosing `scf.if`
guards:

* pristine: 240 `g_mv_q8_0_k2304_t4_q8_r1` (all under `%le4_p*` t≤4 guards) + 64
  `g_ink_bf16_proj` (unguarded) = **304** sites.
* combined: 48 `g_ink_attngrp8_t4_q8_r1` (under `%le4_p*` guards) + 64 `g_ink_bf16_proj`,
  **all 64 under `scf.if %w4sep_*` guards** (= ¬(t>1 ∧ t≤4), i.e. t==1 or t>4) + 0 t4 =
  **112** sites.
* static delta: 304 → 112 = **−192**, matching this window's own ledger advance band
  (`build/ledger-final.txt`: launch 4,021 → 3,829; the w4b-only row already shows 3,829, so
  the gemv fusion is the whole advance-band delta).

Consequences, stated precisely:

1. **"304→48" is the runtime launch count at 2≤t≤4**, where the fused kernel subsumes the
   sink/conv work and the 64 bf16 sites are guarded out — G2a (t=2) GATE_PASS tested exactly
   that path. It is correct as a runtime figure and wrong as a static ledger count; the FINAL
   report's table now carries 304 → 112 (−192, static).
2. **The premise flag's "the 64 bf16 sites stay for t>4" should read "t==1 or t>4"**: the
   `scf.if %w4sep` condition is ¬(t>1 ∧ t≤4), and at t==1 all 64 bf16 sites still launch.
3. The premise flag's **−256** ("1,982 − 256 − 88 − 96") is likewise the t4-band / 2≤t≤4
   runtime delta (240 → 48), not a static count; the static advance-band delta is −192.
4. The §3 table's verify-band rows (−184 = −88 FK1-lite − 96 FK3; walk 1,979 → 1,795) and the
   whole-file −376 are correct and unaffected.

The counts are bound in `records/final-report-figures-20261217.json` (figure
`w8a_advance_fusible_counts`, brace-matched from the two programs, fail-closed).
