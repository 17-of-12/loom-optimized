# Night 2026-12-19 — 6-bit KV (int6 g16) + NemoChonk + APU scale-out, consolidated

`tools/c2/kv6-night-docs-20261219/SUMMARY.md` · written 2026-12-19, ~07:35 EST.
Consolidates the 48 campaign directories listed in `CAMPAIGN-INDEX.md` (39 `kv6-*` including this one,
8 `nemochonk-*`, 1 `apu-scaleout-mechanism-*`; 2 lanes still running). Every figure below is read from
the named artifact; the program and deck shas were re-hashed by this document's author (`sha256sum`).
No existing file was edited by this lane. Companions: `CAMPAIGN-INDEX.md` (per-dir statuses + the commit
checklist) and `OPEN-ITEMS-DRAFT.md` (proposed `lean-kernel:docs/50-OPEN-ITEMS.md` rows 468–482 plus a
proposed amendment to row 458).

## 1 · 6-bit KV port — the program lineage (six programs, one lineage, nothing adopted)

| program | sha256 | produced by | state |
|---|---|---|---|
| `s52-restore-20261212/programs/patched.loom` (f8 input) | `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` | prior campaign | the single f8 source every kv6 generator reads |
| `kv6-apu-port-20261218/out/llm.int6g16.loom` | `87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485` | first port | **superseded** — its `g_ink_kv_prep_store` was refuted |
| `kv6-apu-port-fix-20261219/out/llm.int6g16.loom` | `4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5` | `kv6-apu-port-fix-20261219` | the **reference program**: 15 later campaigns pin it; 0 pre-patch HSACO among 183 audited |
| `kv6-reader-far-fix-20261219/out/llm.int6g16.loom` | `c787053c9342454d7f90a74fc9ede6383edc1ef13403b6caaf2ee273d0b99eaa` | `kv6-reader-far-fix-20261219` | `4dd2db53` + the far-def fix only (953→953 lines, one def) |
| `kv6-optimized-combine-20261219/out/llm.int6opt.loom` | `e5cd3f4bb5f77e8ae9e3703c44c20e269f233a520ab685a4293c822870f38350` | q1 `safe` + q2/q4 `all` over `4dd2db53` | `candidate_ready_for_window`; also emitted by `gen_kv6_apu.py --opt` |
| `kv6-final-candidate-20261219/out/llm.int6final.loom` | `b608deabae20a32d5110dbaca5003e71575b8810626ea9eb2a56c494014f13bd` | the same opts applied to the **far-fix** base | newest union build (`records/final-candidate.json` `6bc14596…`); `tested`, equivalence on the *combined* program not claimed |
| storage (unchanged throughout) | `3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb` | `kv6-apu-port-20261218` | docs/23 item-1 diff = exactly 4 non-comment lines (`kv6-window-plan-20261219` §3) |

**Adoption is undecided**: `kv6-window-plan-20261219/records/plan.json` carries
`arms.B.program_sha256 = PENDING` and calls both observed candidates "observed, not adopted" (REPORT §7).

### 1a · The writer fix — the refutation the night started from
`kv6-g2-writer-20261219/records/l1-writer-6bit.json` → **`refuted`** (verdict FAIL, 83 code mismatches, 8 stray non-poison bytes); `kv6-g2-writer-audit-20261219` confirmed the FAIL and disclosed harness weaknesses W1–W5. `kv6-apu-port-fix-20261219` applied both generator fixes — `gen_kv6_apu.py:45146` `%kv8_42 = index.constant 2` (the real `3g+2` for writer W2) and `:45171` `vector.shrui %kv8_50, %kv8_57` (`u >> 4` for the high-2 pack) — and re-ran: `records/l1-writer-6bit-fixed.json` → **PASS**, 1536/1536 code bytes and 256/256 scale bytes equal the oracle (re-hashed byte-identical, not weakened), 0 unexpected non-poison bytes, and the two rounding probes that scored `neither` now score `rne`. Blast radius (`records/program-diff.txt`): 280 shared defs, **3** bodies differing (the three store defs), 113 923→113 953 lines. `kv6-writer-l1-clean-20261219` re-ran six arms (`records/{S,LV}_*`, `pair-*.json`, `lv-vs-store.json`) and `kv6-writer-w1-20261219` (`records/l1-writer-sconv1-6bit.json` sha `9e858dde…`) PASSed with **0 differing arena bytes** × 3 arms. `kv6-writer-census-20261219` enumerates the surface: **10** defs / 332 six-bit sites (its REPORT says 11 — audit finding F7).

### 1b · The far reader (blocked → fixed)
`kv6-reader-far2-20261219` recorded **`blocked` / `unsupported`** — every oracle mode failed every arm. `kv6-reader-far-fix-20261219` named three defects with proof and fixed them in a generator copy: **D1** a stray head term (`kv*96`) the headless `@g_kv_offset8` ABI does not have; **D1b** K chunk-2 windows `3(g1+4)+j` where the `la1` +48 B view delta already supplies group +4; **D2** scalar half-unpack order `A0,B0,A1,B1…` instead of `A0..A3,B0..B3`. Result (`records/l1-reader-far-fixed.json` sha `b06fee89…`): doc-arm **PASS** on base/deep/gate (max_abs 7.32e-4 / 0.844 / 8.87e-4, tolerances unchanged), the prefix control FAILs by exactly far2's recorded delta (34.232453 vs 34.232454 — proof there is no fourth defect), 18/18 negative controls fail as designed, and the fix **drops 46 VGPR (231→185) and 6 SGPR**. Closes window blocker **B1**.

### 1c · Register optimizations (q1/q2/q4) — the survey's one decision-grade finding, fixed
`kv6-resource-survey-20261219`: no root is a static blocker (19/19 compile rc=0, max 254/256 VGPR), and
the one decision-grade regression is **q1 100 %→56 %** across the 96-VGPR line — the exact boundary where
the int8 port had a stop-and-redesign rule.

| kernel | base | optimized | evidence |
|---|---|---|---|
| `g_ink_attn_split_span_q1` | 148 VGPR / 56 % | **92 / 100 %** (`safe`: NEAR K-site/K-consumer interleave, `pdepth 3→1`, sharepos, vecstage) | `kv6-q1-opt-20261219/records/q1-opt.json` (9 variants); two rejected with reasons (`scaleout` 148→168, `scaleout2` 92→112 — the int8 precedent does not transfer) |
| verified q1 program | — | HSACO `f4e47035…`, 5/5 reader arms bit-identical to base outputs, 6/6 controls fail | `kv6-q1-safe-verify-20261219/records/q1-safe-verify.json` sha `f2f6d4cb…` |
| `…_span_q2` | 170 / 50 % | **114 / 75 %** (`all`) | `kv6-q2q4-opt-20261219/records/q2q4-opt.json`; dynamic wave-inst **−3.47 %** |
| `…_span_q4` | 220 / 37 % | **191 / 50 %** (`all`, 2 VGPR under its next tier) | same record; dynamic wave-inst **−2.62 %**, `l1_bitwise_ab.verdict: PASS`, 6/6 `BIT_IDENTICAL` |

q2→100 % needs ~22 more VGPR and no source-level lever was found. `kv6-generator-opt-20261219`
(`records/optimized-generator.json` sha `817c0d7c…`, 41 checks `all_pass: true`) promotes the layer into
the generator as **`--opt`, default OFF**, re-pinning the engines by sha at import so the generator cannot
optimise with unverified code.

### 1d · L1 coverage and the comparator audit
`kv6-l1-audit-20261219/records/audit.json`: **63/63 claimed shas re-hash correctly**; of 183 `*.hsaco`, 146 bind to the fixed program's 19-root table and **0 is a pre-patch code object**; 13 findings (2 high, 5 medium, 6 low). `kv6-comparator-hardening-20261219` hardened the four NaN-blind comparators (F1/F2/F5/F12 + the rc-only control drivers F3) **in a new directory** and re-ran every clean arm: zero verdict changes, zero tolerance flips, 20/20 discrimination self-test — plus a new finding, that the blindness is not NaN-specific (`+Inf` expectation ⇒ `bound = Inf`, `Inf > Inf` is False). Claim `tested`; F6 and F9 explicitly not addressed. Still open for a window: q2/q4 had no numeric oracle until `kv6-reader-q2q4-oracle-20261219` (now `tested`, `records/l1-reader-q2q4-6bit.json` `5fe390e3…`), and `g_dsp_attn_split_full_v2` — the f16 kernel the program actually launches (line 109,484) — has no L1 while the L1'd `_full` is never launched. Refuted premises worth keeping: `kv6-reader-dspfull-20261219` and `-v2` both refuted "this is a 6-bit reader" (f16 bodies, zero g16 markers); `kv6-reader-direct-20261219` showed `g_ink_attn_combine` is not an arena reader; `kv6-reader-farzero-combine-20261219` tested `g_ink_far_zero` on its real contract (300/300 words zeroed, OOB tail untouched).

### 1e · Static gates and the L2 / window blockers
* `kv6-geometry-audit-20261219` — **safe to proceed**: pool 3 728 256, 466 048 inside the program range, all host gates pass, ≥70 % headroom. Its F1 is answered by `kv6-d0-bound-20261219` (`records/d0-bound.json` 34/34 PASS, d0-safe program `ec37a968…`): the inherited 4 194 304 bound is 599 184 positions short of the d0 pool 4 793 488 at 64 GiB — a deployment would pass every host gate and then refuse the pool inside the program.
* **B1** closed (§1b). **B2 whole-model G2** open — no composed writers→arena→readers run exists
  (`kv6-window-plan-20261219` §4; `records/prearm-status.json`: 17 KV carriers, 12 tested / 1 blocked / 4
  with no own L1). **B3 L2 KL** — `kv6-l2-plan-20261219` `PLANNED-UNARMED`; the circulating `gate_x
  0.675` (`kv6-prescreen-20261218`) is a *predicted* ratio against a 0.0028 gate, real margin ~1.3×, so a
  FAIL is a live outcome; `kv6-l2-box-extension-20261219` finished the instrument locally
  (`LOCAL-PREPARATION-COMPLETE / CARD-STILL-REQUIRED`) by pulling the three strix-only program files +
  `model.json` into `box/`, making the four arms real five-file packages.
* **The window cannot be armed today**: `kv6-window-plan-20261219` `stage/check_static.py` → 6 PASS +
  1 DEFERRED-TO-BOX = **NOT PASS** (exit 1, correct) — B5/B6/B7 need a box read-back of four support-file
  shas and arm B's program sha is `PENDING`. `analyze.py --selftest` 19/19 (incl. LOSS and G2-MISSING) and
  `--plan-check` 50/50 exist, and it states α = 0.011 instead of inheriting the "p ≤ 0.01" prose its own
  k(16) = 13 contradicts.

## 2 · NemoChonk — five ranked levers, two ship-ready

Source: `nemochonk-lowhanging-20261219/REPORT.md` + `records/recommendation.json`, with `verify.py` →
`records/verify.txt` **137/137** checks re-deriving every figure below from the cited artifacts.

| # | lever | status | worth |
|---|---|---|---|
| 1 | serve `chat-1m` with **`prefix_cache_capacity 64`** (was 16) | **CONFIRMED** at the table; session gain extrapolated | **−1 774 s = −43.7 %** of model time (68 → ~38 min) |
| 2 | cap thinking level (`xhigh`→`high`/`low`) | inferred from the fit, unmeasured at lower effort | −1 054 s ≈ −26 % of wall at a 50 % output cut |
| 3 | **keep `draft_depth 7`** (do not set 0) | **CONFIRMED** (screening only) | **+49.33 %** decode on short completions |
| 4 | `max_tokens` 65 536 → 32 768 | no measured gain; its stated rationale (H2) falsified | 0 s — hygiene |
| 5 | kernel work on the hot chain | hardware-bound; no candidate quantified | see §2 bullets |

* **Prefix cache 16 → 64.** `nemochonk-prefix-window-20261219/REPORT.md` (§Re-sent probe verdicts; deck
  shas p16-d7 `9b1f144a…`, p16-d0 `f6e66031…`, p64-d7 `52e65461…`, p64-d0 `6a06087b…`): the cap-16 arms
  report `{capacity:16, endpoints:16}` and **evict** the re-sent chain record (cached 0 of 4 096 expected);
  the cap-64 arms report `{capacity:64, endpoints:21/22}` and **retain** it at full depth (12 288). The
  chain curve is identical on all four arms (11/11 expected matches, mean cached ratio 0.6667) — capacity
  acts through eviction, not through the curve.
* **draft7 vs 0** (screening A/B, `max_tokens` 64, temp 0, n=2/arm): p16 **56.737 vs 37.995** decode tok/s
  (**+49.33 %**), p64 **55.084 vs 39.197** (+40.5 %); wall +23 % (TTFT-dominated). Opposite of Inkling on
  casper, where the SDK rows>1 draft gate makes depth pure cost at rows=4 (row 467) — depth pays here. MTP
  acceptance is measured nowhere in the tree; evidence is indirect (3.50/3.56/2.29 tokens per head pass at
  depth 7 of max 8) plus the A/B.
* **Agent-time decomposition** (`nemochonk-agent-slow-20261219/records/session-analysis.json`): wall
  4 069.0 s, model 4 060.45 s, tools 7.3 s → **wall−model 8.5 s (0.21 %)**; 99.8 % of a 68-minute agent run
  is model time. Fit `duration = 0.523642 ms × uncached_input + 22.929 ms × output`, R² 0.9927 → prefill
  1 910 tok/s (1 984 s, 48.9 %), decode 43.6 tok/s (2 107 s, 51.9 %); one output token costs as much wall
  as 43.8 input tokens. **The latch:** `cacheRead` freezes at 151 552 = 37 × 4 096 from turn 13 and holds
  for all 52 later turns while the prompt grows to 269 138, so 3 491 407 of 3 608 479 post-plateau prefill
  tokens were recomputation (45.0 % of model time); an unbounded table removes 89 % of them. Regime note:
  the provider samples temp 1.0/1.0/0, so 43.6 tok/s is not comparable with the windows' greedy 60.5/55.7.
* **Hardware-bound chain** (`nemochonk-profile-analysis-20261219/records/analysis.json` `948049c2…`,
  `nemochonk-kernel-review-20261219`): Q8_0 GEMM chain **40.4–41.0 TFLOP/s and 167.8–170.3 GB/s on three
  unrelated shapes** (35.5 % of 32 K prefill), MXFP4 MoE pair 31.0/32.6 TFLOP/s (29.0 %), wide-residual f16
  kernel 207.0 GB/s (3.5 %), launch overhead ≤0.37 %, 99.9 % device-busy. A shape-independent rate is a
  machine rate. **Carried retraction:** "41.0 TFLOP/s = 94 % of the 43.8 TFLOP/s i8-WMMA peak" does not
  hold — all 1 322 `vector.mma` sites in the 17 sources are `vector<16xf16>`; the ceiling is a byte
  ceiling. Keep the two 32 K prefill regimes apart: 2 597 tok/s device-phase vs 1 856 client-side (the
  latter includes a 7.19 s cold activation).
* **Recommended deck path**: `nemochonk-lowhanging-20261219/decks/nemochonk-p64-d7.json`, sha
  `52e6546117117374b6fa1eb98c16696bbdb0ec6f8813f7a9f73dc57d594dea82` — **byte-identical** (`cmp`,
  `records/deck-check.txt`) to the deck the measured p64-d7 arm served, i.e. the recommended file is the
  measured one. Serve with `window.sh --deck nemochonk-p64-d7 --yes` (snapshots pins, stops Inkling,
  restores on any exit; the five `restore.txt` all read `units: active active` / `probe_verdict: ok 391`).
  Two documented traps: `/v1/models` answers HTTP 200 with `data:[]` while registering, and the served
  **model id becomes the deck name**, so a provider pinned to the card id silently loses the model.
* **Kernel work is not low-hanging**: `nemochonk-kernel-opt-20261219` built the C1 prototype (wide residual
  streams as f16, `nc_hc_fused.loom:2869-2987`) and evaluated it statically — ceiling ≈3.6 % of prefill —
  and every `nc_*` candidate is blocked at step 2 because no L1 fixture exists for any `nc_*` kernel.

## 3 · APU scale-out — the mechanism claim is retracted

`apu-scaleout-mechanism-20261219/REPORT.md` + `records/analysis.json` (29 sha-pinned inputs, `derive.py
--check` fails on drift). `lean-kernel:docs/50` row 458 recorded the deployed int8 `7f5aefe6…` at
**+8.032 % wall** while q1 wave instructions fell **−4.73 %** — a "3.2–3.9× amplification", mechanism
unexplained. **Verdict: unresolved, and the instruction×share account is refuted** — arithmetically
(8.02/4.734 = **1.69×** ceiling even if q1 were 100 % of the step; at the largest admissible share the
model predicts −2.89 %, not +8.02 %) and empirically (two stream-matched windows give +0.047 % for a
−1.056 % cut and +0.064 % for a −20.057 % cut). The "3.2–3.9×" is a *choice* of attention share inside the
inherited fp8-era 44–54 % band, not a measurement, and the cited figures came from an older document than
row 458 cites. The surviving candidates are a code effect invisible to instruction counts (needs 216.4
GB/s vs the measured 185.49) or a **stream confound** — every pair compares two different greedy
continuations, so 16 "pairs" are n_eff = 1, and ~0.11 extra accepted drafts per token reproduces the whole
8.7 % with no code effect. What stands: `5ade575f` is reproducibly 8.7 % slower **on the stream it itself
produces**, in both serve orders, 0.03–0.57 % cross-window spread. One paired S1 capture (~20 min, ~50 MB)
settles it and doubles as the window plan's arm-A ground truth. → filed as the row-458 amendment.

## 4 · Next steps, ranked

1. **Arm the NemoChonk deck** (`nemochonk-p64-d7.json`) on strix-play — the only ship-ready win on the
   board: −43.7 % of model time, no code change, reversible by restore.
2. **Decide which program arm B is** (still `PENDING`): `4dd2db53` base, `c787053c` +far fix, `e5cd3f4b`
   +opts, `b608deab` the union — then close **B2** (composed writers→arena→readers G2 at the deck's page
   geometry) and **B3** (the L2 KL arm: kit exists, box read-back done, a card day required). Until then
   `kv6-window-plan-20261219` correctly refuses to arm (6/7 G1).
3. **File the open items** — `OPEN-ITEMS-DRAFT.md` (rows 468–482 + the row-458 amendment) and commit the
   night's records (nothing from 2026-12-19 is in git; `CAMPAIGN-INDEX.md` §7 gives the measured
   commit/ignore list, 6 696 MB → 409 MB).
4. **One paired S1 capture on the APU** to settle scale-out (§3).
5. **Build the two missing checks** (`gate/provenance-check.py`, `scripts/check-bridge-coverage.py`) —
   rows 478/479 hold the specs; they are what turns this week's 13 audit findings into a gate.

## 5 · Friction

**Unclear directions.** "The final candidate" has four referents (`4dd2db53`, `c787053c`, `e5cd3f4b`,
`b608deab`) and no adopted pin — I documented the lineage rather than picking one, and the brief's
directory list omits seven campaign dirs that exist (`kv6-reader-far`, `kv6-chain-writer-far`,
`kv6-comparator-hardening`, `kv6-final-candidate`, `kv6-final-manifest`, `kv6-l2-box-extension`,
`kv6-reader-q2q4-oracle`) — all now included.
**Surprising defaults.** A launch writes `work/` long before it writes a record, so an in-flight lane
(`kv6-chain-writer-far`, `kv6-reader-far`) is indistinguishable from an abandoned one by `ls`; three
reports (`kv6-final-candidate`, `kv6-final-manifest`, `kv6-chain-writer-partial`) landed *while* this
document was being written, and a 0-byte file `tools/kv6-optimized-combine-20261219` sits at the `tools/`
root from a relative-path write. And `docs/INDEX.md`, which the brief assumed exists, does not: this repo
has 62 documents and no index.
**Missing tooling.** `gate/receipts.json` registers **9** receipts, all `20261206`-era, so no 2026-12-19
campaign is registered and — per AGENTS §1, "a document is output" — this summary can only cite paths
instead of rendering derived figures; that is the gap rows 478/479 close. **Correction to an earlier
draft of this file**: it cited `loom-optimized:scripts/scan.py`; this repo has no `scripts/` directory —
the only `scan.py` is `tools/c2/kv6-final-manifest-20261219/scan.py`, a campaign script. Also corrected:
the `.pyc` cleanup attributed to a 2026-12-19 commit was actually `4800dbbf` (2026-12-10, *"…drop 195
tracked .pyc"*); HEAD is `35a064cb` (2026-12-18 20:42) and nothing from today is committed.
