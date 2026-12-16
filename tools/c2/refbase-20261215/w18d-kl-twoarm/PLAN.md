# PLAN — Lane W18-D: two-arm KL capture (L2) for the deployed pair 534f6e73 vs 113c95b7 — PRE-REGISTERED

Lane W18-D (implement-qwen4), pre-registered 2026-12-16/17 on venus. **Nothing here has been run on
a card.** This file is the pre-registration: arms, instrument, verdict rule, budget — frozen before
any card window. The executable companion is `RUN-SHEET.md` + `bin/window_w18d.sh`.

## 1. Why this window exists

`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` row 20 deployed the combined candidate
`534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` over the previous deployed
program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` with an explicit gate
note: **"NOT run: the formal docs/23 L1/L2 ladder; the L2 KL capture was NOT run for this
candidate"** (AGENTS §1 deviation, authorized by the W10-A brief). W15-A then ran the L2 instrument
on 534f6e73 (A-vs-A floor only) and recorded: *"reference-vs-candidate L2 not run (no second arm
exists)"* (`w15a-gates-window/REPORT.md`). A second arm now exists: **113c95b7 is the previous
deployed program**, preserved at casper
`/home/austinsr/deploy/llm.loom.pre-w10acombined.20261215T204719Z` (+ `.sha256` sidecar) and as
byte-identical local copies. This window closes the deviation: one KL capture, reference vs
candidate, at the same depth and prompt W15-A used.

The candidate is a dispatch-wiring change over byte-identical kernel arithmetic (W4-B gemv group
fusion + W6-D FK1-lite + W7-B FK3-sound on 113c95b7; `w8a-combined/REPORT.md` §1-§3): untouched
kernels compile to identical hsaco from both programs, the one new fused kernel reproduces the five
launches it replaces row-for-row (W4-B `EQUIV.md`, declared tolerance **0 — exact byte equality**).
**Expected result: KL exactly 0.000000.** A non-zero result is informative, not a pass (verdict
rule §5).

## 2. Arms (both verified available; shas below, receipts `evidence/`)

| arm | program | sha256 | where |
|---|---|---|---|
| **A — reference** | previous deployed program | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | casper backup `llm.loom.pre-w10acombined.20261215T204719Z` (re-verified read-only 2026-12-17, `evidence/casper-readonly-check-20261217.log`); local `w8a-combined/build/step0-pristine.loom`; corroborating `inkling:tmp/reproduce/live/llm.loom` (sha-checked campaign input — READ ONLY, never modified) |
| **B — candidate** | deployed program (live on casper now) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | casper `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` (re-verified read-only); local `w8a-combined/build/casper-deployed.w8a-combined.loom`, `tmp/w15a/pkg-base/program/llm.loom` |

Support files are **the same for both arms** — the candidate was a program-only swap
(ledger row 20; W10-A pre-deploy read-back `w10a-deploy/evidence/preflight-inputs/`:
control `ebe653e0…`, storage `5133094f…` under 113c95b7, identical to today's pins re-read off the
live host 2026-12-17):

| file | sha256 (both arms) | provenance |
|---|---|---|
| prepare.loom | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` | W15-A pin; W10-A read-back; ledger rows 0-20 unchanged |
| control.loom | `ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633` | ledger row 11 pin; W10-A pre-deploy read-back |
| service.loom | `a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b` | ledger row 11 pin |
| storage.loom | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` | W10-A pre-deploy read-back (`preflight-inputs/storage.loom`) |
| model.json (base) | `00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607` | live host read-back 2026-12-17; `tmp/w15a/pkg-base/model.json` |

**Capture packages** (built 2026-12-17, `evidence/build-arms-20261217.log`, rebuilt by
`bin/build_arms.py` from the pins above): arm packages are `<support files + llm.loom of the arm> +
kl-patch-seq.py patch`, both from **one patcher run**:

- patcher: `inkling:bin/kl-patch-seq.py` @ commit `d2edf75`, sha256
  `2a7fba05039e3c5178b46a23e2d3c4c638eb5d97fef4e7ed295d28685ea83986`, `--selftest` PASS
  (`evidence/selftest-kl-patch-seq-20261217.log`).
- **Anchor check (the task's open question): all 16 anchors (llm 3, storage 2, prepare 5, control
  5, service 1) hit exactly once on BOTH programs** — the patcher is fail-closed per anchor and
  both builds succeeded. No adaptation needed: 113c95b7 and 534f6e73 carry identical anchor
  regions (the w4b/w6d/w7b patches do not touch them).
- Identity rule (docs/23 §Correction; kl_build.sh rule): support files byte-identical between arms
  (storage `5ca4b9c6…`, prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…`, model.json
  `ea19784b…` — all five post-patch shas equal across arms and equal to W15-A's served support
  files); llm.loom diff source pair = capture pair = **2287 ±-lines**.
- Arm B's re-build differs from the package W15-A actually served in **llm.loom only, 6 lines —
  the d2edf75 comment-only change** (`evidence/build-arms-20261217.log` §4 + the pasted diff);
  the emitted capture kernel is byte-identical anyway: `g_logits_capture` root-compiles from BOTH
  arms' patched files to the same hsaco `21fb8573677068db316bcad06910429da20f2844e20e7f7fcd2183656f145409`,
  identical to the hsaco W15-A served (`evidence/compile-arms-20261217.log`). Untouched-kernel
  identity re-proved on both arms: `g_ink_swa_fork_copy_all` `f13df3fd…`, `g_ink_sconvt_stat_add_c2304`
  `10e2ef11…` (pristine == patched, both arms); unrooted arm A: only the documented
  mixed-entry-category rejection, 0 STRUCTURE errors.

## 3. Instrument and capture protocol (W15-A's proven shape, reused verbatim)

- Serving: the W15-A kl-arm pattern — stop production `loom-serve-gfx12`, swap the 6 package files
  (cp `.new` → sha verify → atomic `mv`; hardlink-safe), serve on `:8402` via drop-in
  `30-w18d-kl.conf` with deck `bin/deploy-w18d-kl.json` (sha `5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871`;
  model id `w18d-kl-seq`; `kind: sequence`, rows 4, context_capacity 8192, prefill_capacity 512;
  **no draft_depth key exists in a sequence deck** — drafting cannot interfere, independent of any
  concurrent W18-A production-deck change). One loom-serve per device; GPU 0 / qwen service never
  touched.
- Capture: `w15a-gates-window/bin/kl_capture.py` (sha `b4a003df5dc51eb0b6e2aef1d011ed9e9c921ed5511045e5c9ed8bd3dfb5b552`)
  — teacher-forced by construction: POST `/v1/sequences` with the pinned token ids, keep the last
  row per chunk-boundary position. Probe first per arm: `kl_probe.py` (sha
  `6a743635334b55e3ff99030bdec948fa763fd8ed52e2de453c3a30061438f9b4`) — 800,256 B row, pad
  sentinel **0x80644000 ×6** (the measured sentinel, NOT −inf; W15-A records
  `kl-probe-fixed.log`), body finite gate.
- **Pinned prompt (depth 102, plain_qa)** — W15-A's, reused:
  `w15a-gates-window/bin/l2-ids-103.json` sha256
  `b43011dc4a8f1f28da340b65e2fdbefcd8cc9de3eb5f0329565abc925aaf3d52` (103 ids, verified count),
  human text `l2-text-103.txt` sha `1fa7cc84eedb723120313e5e35345ae28e32c61b76264b1fad8254b2c186bdd7`
  ("Report 0 of four. The maintenance log records routine inspection…", ×4 + "The---").
  Chunk 102 → one append (ids[0:102] at position 0) → **one captured row at position 102** per
  capture, identical position and identical input on both arms (teacher forcing; docs/23 §Teacher
  forcing — never free-running).
- Reps: **A ×1** (reference), **B ×2** (B1, B2 — cold restart each; B-vs-B is the C1 floor). Each
  rep: unit restart → registration poll (≤ 840 s) → capture (≤ 600 s) → row sha recorded. Raw rows
  written on casper (no numpy there); npz build + scoring on venus.
- Scoring: **pinned `inkling:tools/kl-stats.py`** sha256
  `60448f596fe32efa9271106877391cf7976a3bb261e53858975ed3fe64052d83` over the two npz files
  (built by `kl_npz.py` sha `ab3196907cee7161cbad96d8fcca929ec91f57972259efeec5bf68522dbd614d`,
  keys `d<position>` — the W15-A path). Output: full-vocab KL (mean/p50/p95/p99/max), llama.cpp
  truncation-rule KL, same-top-token %, RMS Δp — plus the lane records row shas and non-finite
  counts.
- **Why not an l2battery registered cell:** the l2battery L2.1 cell registers the Porta packages
  (`porta_f16_ref9700` vs `porta_fp8_impl`, depths 102) and its dry record already reads
  `IMPOSSIBLE` for them; W11-C rule R11 refuses a band for a comparison no pinned record measured
  (route `none`) — a 113c95b7-vs-534f6e73 pair has no pinned KL record, so the harness would refuse
  by design. That refusal is correct behaviour, not a gap. l2battery's `kl_stats()` **loads the same
  `inkling:tools/kl-stats.py` reference implementation** and selftests against it (D5), so the stats
  path is the formula path; `--logits-ref/--logits-cand` remain available as a record-formatter but
  carry no registered band for this pair. The 4.5e-2 figure sometimes quoted for "L2" is the **Porta
  program class's L1 tolerance** (`w7c-porta-l12b/L2-PREREG-DRAFT.md`: "mean ≤ 4.5e-2 … *not*
  transferable to another program class without a new draw") — it is not a threshold of this
  instrument and is not used here.

## 4. Controls (docs/23 §"Thresholds come from controls")

- **C1 floor — arm B twice, cold (B1 vs B2):** the instrument has no noise at this depth; requirement
  **byte-identical rows → KL 0.000000**. Prior evidence on the same program and the same emitted
  capture kernel: W15-A's 3-rep floor, bins byte-identical ×3
  (`588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858`), full-vocab KL 0.000000 all
  3 pairs (`w15a-gates-window/records/kl-stats-AA-floor.txt`). Depth 102 < 8,192, so the
  free-running-branch hazard of docs/23 §"Measured floor (2)" does not apply; the capture is
  teacher-forced regardless.
- **C2 accepted scale:** KL mean 0.00304, top-1 99.72 % (Inkling fp8-vs-f16 KV, 184,000 positions,
  docs/23 §Correction) — the scale of a change this programme already accepted. Used only as the
  outer bound of the DIAGNOSTIC band (§5), never as a target.
- **C3 (addition, W15-A precedent):** body softcap-consistency check (all values within ±30, the
  capture kernel's softcap) on both arms' rows; any non-finite in-vocabulary value refuses the row.

## 5. Verdict rule (frozen now, not after the run)

Let `KL` = full-vocab KL(A, B) at position 102 from the pinned scorer, `rows` = the captured row
sha256s.

1. **C1 gate first:** B1 vs B2 must be byte-identical (KL 0.000000). If not → window verdict
   **UNINTERPRETABLE**; stop; no candidate verdict; report. (docs/23: every threshold is a multiple
   of the floor; a broken floor voids the instrument.)
2. **PASS — deviation closed:** `KL mean = 0.000000` AND top-1 agreement 100.000 % AND
   `row_sha(A) == row_sha(B)` (the strong form: identical 800,256 B rows). Claim class `tested`
   (end-to-end on the live service, one depth, one position). This is the expected outcome: the
   candidate is dispatch wiring over byte-identical kernel arithmetic; "KL = 0" is a real result,
   not a rounding (docs/23).
3. **DIAGNOSTIC — informative, deviation NOT closed:** `0 < KL mean ≤ 0.00304`. Report mean/p50/
   p95/p99/max, trunc KL, top-1, top-5 overlap, RMS Δp, non-finite counts, per-row shas. A
   dispatch-wiring change moving the distribution at all is itself a finding (it contradicts W4-B's
   arithmetic-identity expectation) → escalate to kernel-level bisection before any promotion claim.
4. **FAIL:** `KL mean > 0.00304`, OR top-1 < 99.000 %, OR any non-finite in-vocabulary logit on
   either arm, OR (mean > 0 AND max > 10 × mean — a mean hiding a tail blow-up is a fail,
   docs/23). Deviation stays open; the pair is characterized, not cleared.
5. **Sample-size honesty:** n = 1 position. docs/23's own precedent (Qwen ~22K, n=24: "too small to
   claim 'no depth growth'") applies a fortiori: a PASS closes the ledger's named deviation ("L2 KL
   NOT run") **at depth 102, plain_qa, one position**, and is not a distribution-level claim at
   other depths. The optional extension tier (§7) is the band-scale evidence if anyone needs it.

## 6. The L1 rung (docs/23 level 1) — what exists for this pair, and the verdict

Evidence inventory for 534f6e73 vs 113c95b7:

1. **Compile-time identity** (this lane re-proved it, `evidence/compile-arms-20261217.log`): every
   kernel the patch stack does not modify compiles to identical hsaco from BOTH source programs
   (`g_ink_swa_fork_copy_all` `f13df3fd…`, `g_ink_sconvt_stat_add_c2304` `10e2ef11…` — pristine A,
   pristine B, patched A, patched B, all equal); W8-A §2 adds the four touched-kernel pins
   (`714f50f1…`, `85946d2d…`, `ba8c9cac…`, `e56f9c34…`) and the same-class unrooted rejection.
2. **The one new kernel** (`g_ink_attngrp8_t4_q8_r1`, the gemv group fusion): hsaco byte-identical
   standalone vs in-monolith (`714f50f1…`, W4-B BUILD); dot4 arithmetic identity 32 == 32
   (static_instruction_mix + objdump `v_dot4`); construction argument proved_symbolic with declared
   tolerance **0** (W4-B EQUIV.md §1-§3: verbatim launch bodies, uniform selects, exact dispatch
   complement at t ≤ 4, input-liveness checked per visit).
3. **Content-level service gates (tested):** W5-A — fused t=4 path byte-identical A vs B at ~102 tok,
   4 sessions, T=0, plus t=1 wrapper transparency; W8-A §4 — GATE_PASS all four groups (t=1/2/4,
   ~102 tok, draft0 deck), byte-identical on (text_sha256, tokens, prompt_tokens); W9-A — the same
   content-level gate under the production draft2 deck (14/16 rT bar met).
4. **NOT run:** W4-B EQUIV.md §4's **executed** buffer oracle (@llm_advance at t=2,3,4 on both
   programs, hash the eight output buffers, tolerance 0) — the lane that designed it had no card
   boundary. W15-A's L1 fixtures (`gen_fixtures_w15a.py`, 3/3 PASS) target the records-tap kernel
   `g_ink_records_tap`, which is in neither arm — **not applicable to this pair**.

**Verdict:** L1 is **satisfied at the rungs this program family has** — kernel-compile identity
(byte-exact, receipts above) + byte-exact short-context content gates at t=1/2/4 — with the declared
deviation 0. The stricter executed-buffer-oracle rung (W4-B §4) **remains not-run**; it is optional
hardening (emulator `gfx1201_r9700` preset via `lean-kernel:scripts/rocjitsu-qual/loom-bridge/run_bridge.sh`,
no card, no service), NOT a blocker for this window: the deviation the ledger names is L2, and the
L2 KL instrument answers the distribution question directly. If a future lane wants L1 at the
executed rung, the fixture is the W4-B §4 shape (or the narrower standalone-kernel comparison:
fused kernel vs the five original kernels on identical buffers, t ∈ {2,3,4}; `attngrp8_standalone.loom`
`e50ee685…` and `build/base_mv_t4.hsaco` / `base_bf16.hsaco` already exist in `w4b-gemvgroup/`).

## 7. Scope, budget, stop rules

- **Primary tier (this window):** depth 102, plain_qa, 3 captures (A×1, B×2) + floor + restore.
  Budget: **≤ 90 min card occupancy** (W15-A's whole window was ≈ 35 min; the kl arm alone a few
  minutes; the budget covers registration variance and one probe-failure retry), 2400 s host-driver
  timeout per arm phase. Venus scoring: ~5 min, no card.
- **Optional extension tier (registered, NOT scheduled):** the 184,000-token pinned corpus
  `tools/c2/kl-capture-corpus/kl-entropy.txt` sha `030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3`
  (re-verified locally), 512-token appends, ~10 card-min per arm pair (docs/23) — run only if the
  primary tier returns DIAGNOSTIC/FAIL (to characterize) or if band-scale evidence is demanded.
  Deeper corpora (tool_call ≥ 4,090) are W15-B's lane, not this one.
- **Stop rules (fail closed, named error):** any pin mismatch (inputs, casper package, deck,
  scripts); probe refusal on either arm (shape/pad/finite gate); registration poll timeout;
  C1 floor failure; any `loom-serve` second-instance risk (one per device; production stopped
  before any arm); GPU 0 / `loom-serve-qwen35` / `casper-gpu-api` never touched.
- **Restore (every window, even on failure):** W15-A restore phase — install the six production
  files from the window's own backups (`.new` + sha verify + atomic `mv`), `verify_pkg_pins`
  against the pins in §2, drop-in dir back to exactly `10-variant.conf` + `20-stop-timeout.conf`,
  daemon-reload, restart, registration poll for `inkling-4x192k-agent`, real completion check.
  The pre-window casper backup of the production package is taken by the driver itself
  (`preflight` phase), not assumed.
- **Evidence:** rows + meta + shas + kl-stats output + window logs committed to this lane's
  `records/` before any document cites them (AGENTS §3). Claim vocabulary per report.

## 8. What this window does NOT prove

- Distribution equivalence at any depth other than the captured position; anything at ≥ 8,192
  (instrument limit, measured — W5-A EQUIV_UNSTABLE at 33k, docs/23 §"Measured floor (2)").
- Anything about the drafter path (sequence decks have no drafting; the production deck's
  draft_depth is irrelevant here and stays untouched).
- Performance (no timing claims from this window).
- The W4-B executed-buffer oracle (§6.4) — still not run unless §7's optional tier grows it.
