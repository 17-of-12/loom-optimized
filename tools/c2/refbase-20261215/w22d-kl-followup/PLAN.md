# W22-D PLAN — fp8-twin KL follow-up: multi-position measurement + writer/reader bisect

**Lane:** W22-D (implement-qwen4) · **Status:** PRE-REGISTERED, frozen 2026-12-17 on venus **before
any card contact.** Comparisons and verdict rules below are fixed here; the windows execute the
two drivers (`bin/window_w22d-multi.sh`, `bin/window_w22d-oldpair.sh`), venus scores with the
pinned scorer, and the verdict is applied mechanically from §6. No claim in this lane may be
written outside these rules.

**Hosts:** everything in this document up to §8 was produced on **venus** (builds, compiles,
disassembly, re-scoring). No casper connection was made by this lane. Windows M and O run on
**casper GPU 1** (the Inkling card) under the W20-D serialized-window discipline; GPU 0, the qwen
service and `casper-gpu-api` are never touched.

---

## 0. What this lane was asked, and what it delivers

W21-A (`w20d-twin-kl-window/records/w20d-kl-verdict-20261216.json`) scored
KL(B-new-fp8 534f6e73 ‖ C-f16-twin a9a9bd03) at depth 102, n=1, and **FAILed**: mean 0.004956
> the registered band, top-1 0/1. Its pre-registered next step — quoted verbatim from that
record — is:

> "PLAN §4 FAIL path: bisect the two no-oracle post-fork defs
> (`g_ink_sconvt_dyn_kv_prep_store`, `g_ink_attn_split_span_l1`) first — writer-only twin vs
> reader-only twin — before any kernel-level debugging. Note the band-transfer caveat (w18c PLAN
> §1): the 0.00304 band was measured against the older C=64 f16 arm 6ed9429d; the twin carries
> C=256-era span constants, so part of the 0.004956-vs-0.00304 excess may be program drift rather
> than the two suspect defs — the bisect is what separates them."

This lane delivers two things:

1. **Multi-position measurement** — the corpus-scale (184,000 ids, 360 rows) KL distribution of
   the new pair on the December stack, plus a reproduction of W21-A's n=1 rows in the same window
   (window M, §3), and the old-pair control pair that separates program drift from stack drift
   (window O, §4).
2. **The writer/reader bisect** — §5 shows the pre-registered "writer-only vs reader-only twin"
   is **not constructible as a valid measurement arm** (measured evidence, not assertion), and
   pre-registers the constructible substitute: an arm-D reader-def-revert inertness probe plus the
   window-O natural control, with a writer-side bisect held as the next step if M/O localize to
   sconvt.

## 1. Established facts (all cited; re-scored or re-measured on venus 2026-12-17)

| # | fact | evidence |
|---|---|---|
| F1 | W21-A FAIL: KL(B-fp8‖C-f16) mean **0.004956** @ depth 102 n=1; reverse 0.005522; top-1 0/1; C1-vs-C2 floor byte-identical (instrument valid) | `w20d-twin-kl-window/records/w20d-kl-verdict-20261216.json` |
| F2 | Authoritative November band record: **kl_mean 0.0028036**, direction `KL(softmax(ref)‖softmax(cand))` with **ref = fp8 arm 3037bff8** (`kl-a1.npz`), cand = f16 6ed9429d (`kl-f16-fresh.npz`); 360 rows, positions 512..183999; p50 5.97e-5, p95 0.01426, p99 0.04131, max 0.08133; top-1 359/360 (99.72%); no non-finite | `inkling/tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsF16.json` |
| F3 | The "0.00304" threshold used by W20-D/W21-A is the **original** C=64-fp8-arm run, ~7% above the fresh record's 0.0028036; the README calls 0.00280 a reproduction of it. W21-A's FAIL value exceeds **both**, so its verdict is direction- and threshold-robust. | F2 `note` field; bundle `README.md:10,41,50` |
| F4 | `g_ink_attn_split_span_l1` def is **byte-identical** between November production 3037bff8 and December production 534f6e73 | `extract_defs.py` diff = 0 lines (this lane) |
| F5 | capture(3037bff8) == capture(69fe2cdb) **byte-identical over the full 184k corpus**: `kl-a1.npz` == `kl-ent-fp8.npz` (sha `e9a43ff7…`). 3037bff8 launches span_l1 16×; 69fe2cdb launches span_l1 0×. Removing/keeping the span_l1 launches changed **no captured row**. | November npz shas; this lane re-verified |
| F6 | The span_l1 **def body bakes in** the read geometry: stride `%pos_bytes` 1024 (fp8) vs 2048 (f16); dtype `view<…xf8E4M3>` vs `view<…xf16>`; offset helper `@g_kv_offset8` vs `@g_kv_offset`. Writer/reader launch at the **same layer slots** (5,11,…,47; 16 sites each) sharing `%pool/%blocks/%fslot_N`; pool geometry (`kv_position_bytes`, `block_bytes`) lives in **storage.loom and is global per package**. | `bin/w22d-audit-pins.py` + `/tmp/spanl1-diff.txt` (76 changed lines, all stride/dtype/helper) |
| F7 | The November-generation capture kernel (6ed9429d arm) **fails SDK 0.3.0**: rooted `g_logits_capture` compile exit=1 on gfx1201 and gfx1151, `[TARGET/005] index.cast requires non-negative range`. The old arms therefore carry the December (d2edf75) instrument; a round-trip audit proves the **model code is untouched** (November-vs-d2edf75 capture-kernel text differs by exactly 13 lines, all comments/`index.assume` bounds — annotations, not arithmetic). | `evidence/cap-6ed9-nov{,-1151}.log`; `records/w22d-inputs-20261217.json` |
| F8 | W17-D: fp8 math identical across lineage — 10/12 defs byte-identical; the 2 post-fork **no-oracle** defs are sconvt and span_l1 | W17-D report (cited in W21-A verdict) |
| F9 | W19-A: KL(113c95b7 ‖ 534f6e73) = 0 @ depth 102 — bounds the December-side fp8 drift | W19-A record (cited in W21-A verdict) |

**Band-reference decision (pre-registered).** All KL quantities in this lane use the F2 direction
and scorer: **KL(fp8-arm ‖ f16-arm)**, fp8 as ref/first, `kl-stats.py <fp8.npz> <f16.npz>`
(kl-stats.py computes KL(argv1‖argv2)). The verdict threshold is the **fresh record value 0.0028036**
as primary and **0.00304** as the continuity threshold; a comparison is reported against both and
the verdict is the *stricter* (smaller) threshold — fail-closed. The F3 discrepancy is recorded as
a finding, not silently resolved.

## 2. Questions

- **Q1 (multi-position).** At corpus scale (360 positions, 512..183999, entropy corpus
  `030644e7…`), what is the KL(B-new ‖ C-twin) distribution on the December stack, and is W21-A's
  n=1 FAIL value an n=1 artifact of the distribution or a real scale effect?
- **Q2 (bisect).** Does the W21-A excess localize to sconvt (writer), span_l1 (reader), the
  C-era span constants, the other 10 defs, or stack (instrument-generation) drift?
- **Q3 (control).** Does the old-pair band reproduce under the December instrument, and can the
  corpus KL be decomposed into program-drift vs stack-drift components?

## 3. Window M — multi-position measurement

**Driver:** `bin/window_w22d-multi.sh` (adapted from W20-D `window_w20d-twin.sh` 93bef40e;
stages `pkg-b`, `pkg-c`, `pkg-d`; both decks; `--stage-check` verified on venus).

| arm | package | llm | storage | role |
|---|---|---|---|---|
| b | `pkg-kl-B` (W20-D) | `9e5c760f…` (534f6e73 + d2edf75) | `5ca4b9c6…` (fp8) | new fp8 |
| c | `pkg-kl-C` (W18-C) | `75ed0d64…` (twin a9a9bd03 + d2edf75) | `798d36ca…` (f16) | new f16 twin |
| d | `pkg-armD` (this lane) | `c5639f24…` (534f6e73 + twin span_l1 def + d2edf75) | `5ca4b9c6…` (fp8) | reader-def-revert inertness probe (§5.3) |

**Captures** (deck-102 = `5a2d7b11…` w18d-kl-seq / l2-ids-103 / chunk 102; deck-corpus =
`dbddd637…` w22d-kl-corpus rows 1 / context 200704 / prefill 1024 / corpus-ids-184k `21aa0ec7…`
/ chunk 512):

- arm b: **B1**@102 (expect row sha `588ca82f…` — W21-A reproduction), **B-corpus** (360 rows)
- arm c: **C1**@102 (expect `7f81b1b9…`), **C2**@102 (cold restart, depth-102 floor),
  **C1-corpus**, **C2-corpus** (cold restart, corpus floor)
- arm d: **D1**@102, **D2**@102 (cold restart; arm-D floor)
- restore: production back, pins + drop-ins + registration + a real completion verified.

All five arm packages share the December support files (`aa8d5185/3d9ac16a/b1c75c8e/ea19784b`),
and all five capture kernels are the **same** hsaco `21fb8573…` (verified on venus,
`records/w22d-inputs-20261217.json`). Corpus captures are ~288 MB each; preflight requires
≥ 4 GiB free.

## 4. Window O — old-pair control arms

**Driver:** `bin/window_w22d-oldpair.sh` (stages `pkg-ofp8`, `pkg-of16`).

| arm | package | llm | storage | provenance |
|---|---|---|---|---|
| ofp8 | `pkg-oldfp8` (this lane) | `ca67f6e9…` | `5ca4b9c6…` (fp8) | 3037bff8 + d2edf75, December support |
| of16 | `pkg-oldf16` (this lane) | `2a89f076…` | `798d36ca…` (f16) | 6ed9429d reverse-patched to P′ (`10d92c99…`) + d2edf75, December support, the November f16 arm's own storage |

**Captures:** **OF1**@102, **OF-corpus** (ofp8); **OF16**@102, **OF16-corpus** (of16); restore.

Window O's purpose is the **decomposition** in §6.2: it is the bridge that separates program drift
(what changed in the kernels) from stack drift (what changed in the instrument/glue/generation),
which is exactly the band-transfer caveat W21-A flagged.

## 5. The writer/reader bisect

### 5.1 What was pre-registered
W21-A rule 4: bisect sconvt and span_l1 with a **writer-only twin vs reader-only twin**.

### 5.2 Why that exact arm is not constructible (measured, not asserted)
sconvt (writer) and span_l1 (reader) are a **paired** producer/consumer over the **same** pool, at
the **same** layer slots, under **one** global pool geometry (F6). The read geometry is baked into
the reader def body (stride 1024/2048, dtype f8E4M3/f16, offset helper), and the pool geometry is
global in storage.loom. Therefore:

- a "writer-only twin" (fp8 sconvt writer + f16-form span_l1 reader def) reads fp8 bytes as f16 at
  **double stride** → garbage reads, not a measurement;
- a "reader-only twin" (November fp8 writer + f16 reader) is the same mismatch mirrored.

A **per-layer** mixed-geometry arm (fp8-format KV on some layers, f16 on others) would require
storage.loom page-table surgery so the two stride schemes coexist in one pool. That is out of
scope and is **not** pre-registered here. Class: `unsupported` (constructibility), evidence F6.

### 5.3 The constructible substitute (pre-registered here)
1. **Arm D — reader-def-revert inertness probe.** 534f6e73 with **only** the span_l1 def swapped to
   the twin's f16-form def (sconvt writer untouched; launch wiring intact: span_l1=16, sconvt=16,
   span=16 — asserted at build). This is format-mismatched *by construction*; it is a valid probe
   **only** under the November inertness result (F5). Prediction, pre-registered:
   - **D1 == B1 == `588ca82f…` byte-identical** ⇒ span_l1 is inert on the December stack too; it
     is **cleared** as a cause of the W21-A FAIL, and the excess localizes to sconvt / C-era
     constants / the other 10 defs / stack. The garbage reads land in an unused buffer.
   - **D1 ≠ B1** ⇒ the inertness result does **not** transfer; span_l1 is **live** on the capture
     path, and the divergence mechanism is identified (a different span_l1 read changes captured
     logits). Arm D's rows are then *not* interpretable as "twin-like" — they are garbage-read rows
     — and the follow-up is the writer-side bisect (5.4), not kernel debugging of D.
   - D2 (cold restart) is the arm-D floor; D1 ≠ D2 ⇒ window M UNINTERPRETABLE (§6.1).
2. **Window O — natural control / decomposition** (§6.2). Constructible, format-consistent within
   each package, and it answers Q2/Q3 without any mixed-format arm.

### 5.4 Writer-side bisect (held as next step, NOT run in this lane)
If M/O localize to sconvt: build 534f6e73 with sconvt reverted to 3037bff8's
`g_ink_kv_prep_store`(+`_lv`) form. This is **format-consistent** (fp8 write + fp8 read; the
span_l1 reader def is byte-identical across generations, F4), so it is a valid arm. It requires
launch-wiring surgery (replace 16 sconvt launches with 16 kv_prep_store + 8 kv_prep_store_lv), so
it is **not** built here. Pre-registered as the immediate follow-up if sconvt is implicated.

### 5.5 What did not work (with the number that killed it)
- **Serving the November-patched arms as-is.** The 6ed9429d-generation capture kernel fails
  SDK 0.3.0 (`TARGET/005`, exit=1, both gfx1201 and gfx1151 — F7). Killed the "reuse the November
  instrument" option; the old arms carry the December instrument instead, with the round-trip audit
  (13-line assume-only delta) proving the model code is untouched.
- **Mixed-format writer-only/reader-only arms.** Killed by F6 (stride/dtype/helper baked into the
  def; global pool geometry) — they read garbage, so no KL from them is interpretable.

## 6. Comparisons and verdict rules (mechanical; applied on venus after the windows)

Scorer: `inkling/tools/kl-stats.py` (`60448f59…`), KL(argv1‖argv2), full vocabulary. All corpus
comparisons are **position-aligned**. The pinned `kl_capture.py` (`b4a003df…`) keys `kept[pos]`
*after* the chunk advance, i.e. by the **semantic** position the captured row answers for; over the
184,000-id corpus at chunk 512 it yields exactly `{512·k : k=1..359} ∪ {183999}` = 360 rows — the
same set as the November npz (`kl-a1.npz` first `512,1024,1536`, last `183296,183808,183999`)
and W20-D's `C1.meta.json` (`[102]`), verified on venus 2026-12-17. `kl_npz.py` writes `d<pos>`
keys, so the corpus npz's line up one-to-one with F2's distribution.

### 6.1 Fail-closed gates (checked first; any failure ⇒ window UNINTERPRETABLE, no verdict)
1. **Reproduction:** B1 row sha == `588ca82f…` AND C1 row sha == `7f81b1b9…`. A mismatch means the
   window's stack does not reproduce W21-A — diagnose, do not score.
2. **Depth-102 floor:** C1 == C2 byte-identical (KL 0.000000). (W21-A already established this;
   re-checked here.)
3. **Corpus floor:** C1-corpus == C2-corpus byte-identical across a cold restart. If not, corpus
   captures are not deterministic ⇒ every corpus comparison UNINTERPRETABLE.
4. **Arm-D floor:** D1 == D2.
5. **Probe:** pad sentinel `0x80644000 ×6`, finite body gate on every served arm.
6. **Restore:** production pins + drop-ins + registration + completion verified.

### 6.2 Window O decomposition (answers Q2/Q3; run before the M verdict)
Let `OF`, `OF16`, `B`, `C` denote the corpus npz's, and `a1`, `f16fresh` the November captures.

| cmp | quantity | isolates | reading |
|---|---|---|---|
| O1 | rows(OF) == rows(`a1`)? | **fp8-side stack drift** (Nov vs Dec instrument, same program 3037bff8) | byte-identical ⇒ instrument generation is row-neutral; the band transfers across stacks |
| O2 | rows(OF16) == rows(`f16fresh`)? | **f16-side stack drift** (same program 6ed9429d) | same reading |
| O3 | KL(OF ‖ OF16) corpus mean & distribution | **band under the December instrument** | vs 0.0028036 / 0.00304 and vs F2's p50/p95/p99/max |
| O4 | KL(B ‖ OF) corpus (same Dec stack) | **fp8-side program drift** (sconvt + wiring + C-era + Nov→Dec fp8) | ≈0 ⇒ fp8 side not drifting; excess is f16-side or C-era |
| O5 | KL(C ‖ OF16) corpus (same Dec stack) | **f16-side program drift** (twin vs old f16) | localizes f16-side excess |

O1/O2 are the decisive band-transfer checks: if both are byte-identical, O3 is directly comparable
to F2 and the whole November→December comparison is sound; if either differs, the instrument
generation matters and only the December-internal comparisons (O3, O4, O5, M1) are valid.

### 6.3 Window M verdict (applied to KL(B-corpus ‖ C-corpus), fp8 first)
Report: mean, p50, p95, p99, max, top-1 agreement, non-finite counts, and the **percentile rank
of the depth-102 n=1 value** is *not* computable (position 102 is not a corpus position — different
prompt); instead the n=1 reproduction (gate 1) and the corpus distribution are reported side by
side. Then, per the W20-D rule set adapted to corpus scale:

1. Any §6.1 gate failed → **UNINTERPRETABLE**, stop.
2. KL mean == 0.000000 AND all rows identical → **SUSPICIOUS** — diagnose before any claim.
3. `0 < KL mean ≤ 0.0028036` (stricter primary threshold) AND top-1 ≥ 99.000% AND no non-finite
   in-vocab logits → **PASS**, class `tested`, scope: corpus 184k / entropy corpus / December stack
   / one window per arm. (Report against 0.00304 as well; if the verdict differs between the two
   thresholds, say so and use the stricter.)
4. `KL mean > 0.0028036` OR top-1 < 99.000% OR non-finite OR (mean > 0 AND max > 10×mean) →
   **FAIL**; combine with the O-decomposition and the arm-D result (§6.4) to localize.
5. **Arm-D result (M2):** D1 == B1 ⇒ span_l1 cleared (report class `tested`, scope depth 102 +
   this corpus if D-corpus were added — it is not, in this lane). D1 ≠ B1 ⇒ span_l1 live; the
   W21-A excess is *not* explained by the reader being inert; escalate to the writer-side bisect
   (§5.4).

### 6.4 Localization decision table (the bisect answer)

| O1/O2 | O4 (B‖OF) | O5 (C‖OF16) | D1 vs B1 | conclusion |
|---|---|---|---|---|
| identical | ≈0 | ≈0 | == | old pair reproduces; **W21-A excess is an n=1/scope artifact** — the corpus distribution is within band |
| identical | ≈0 | ≫band | == | **f16-side program drift** (twin); sconvt + span_l1 cleared |
| identical | ≫band | ≈0 | == | **fp8-side program drift** (sconvt/C-era); escalate to writer-side bisect (§5.4) |
| identical | ≫band | ≫band | == | both sides drift; C-era constants implicated; writer-side bisect + twin-def audit |
| identical | any | any | ≠ | **span_l1 live** — inertness does not transfer; writer-side bisect is the next step |
| differ | any | any | any | **instrument generation matters**; only December-internal comparisons valid; re-derive band under Dec instrument (O3) |

## 7. Confounds (enumerated honestly)

- **O4 includes Nov→Dec fp8 math drift** beyond sconvt: the 3037bff8→113c95b7 delta is not measured
  at corpus scale; W19-A (F9) bounds the December-side portion (113c95b7 vs 534f6e73 KL 0 @102).
  If O4 ≫ band, sconvt and this unmeasured drift are not separated by window O alone — that is what
  §5.4 resolves.
- **O5 includes the C-era**: the twin carries C=256-era span constants, old-f16 is C=64; O5's
  program drift conflates the twin's def reverts with the C era.
- **Arm D circularity:** D's validity rests on the November inertness result (F5), which is itself
  the hypothesis under test on the December stack. The circularity is broken because inertness is
  re-measured as row identity (D1 vs B1), not assumed — but if D1 ≠ B1, D's rows are garbage-read
  rows and must not be read as "twin-like."
- **Corpus determinism:** tested by the C1/C2-corpus cold-restart floor (gate 3); if it fails, no
  corpus verdict.
- **Band threshold ambiguity (F3):** 0.0028036 (fresh record) vs 0.00304 (original); verdicts use
  the stricter and report both.
- **O4/O5 are cross-window.** O3 (band reproduction) is within window O; but O4 = KL(B-corpus ‖
  OF-corpus) and O5 = KL(C1-corpus ‖ OF16-corpus) compare a window-M capture against a window-O
  capture. They are valid only under instrument determinism *across* windows, which rests on (a)
  the byte-identical pinned instrument in both windows (capture kernel `21fb8573…`, support
  `aa8d5185/3d9ac16a/b1c75c8e/ea19784b`, decks `5a2d7b11/dbddd637`, ids), and (b) the within-window
  corpus floor (C1-corpus == C2-corpus, gate 3). The O-decisions are qualitative (≈0 vs ≫band), a
  coarse gap, not a fine distinction. For a strict within-window variant, window O would have to
  re-capture B-corpus and C1-corpus as cross-window floors — a budget increase not taken here; if
  the dispatcher wants it, add it before dispatch.

## 8. Budget and failure modes

| item | budget |
|---|---|
| card occupancy, window M (all phases) | ≤ 120 min (6 corpus captures ~288 MB + 4 depth-102 + restarts) |
| card occupancy, window O | ≤ 90 min (2 corpus + 2 depth-102) |
| host-driver timeout per phase | 2400 s |
| registration poll | 840 s bound |
| corpus capture / probe | 1800 s / 120 s bound; depth-102 capture 600 s |
| venus scoring | ≈ 15 min, no card |

- **Driver dies mid-arm** (production down, arm installed): re-run `--stop-after restore` (driver's
  own verify) or the W20-D manual restore path; record the arm FAILED; no partial capture scored.
- **Probe refusal / registration timeout / pin mismatch / second loom-serve on device:** stop
  reasons — fail closed, restore, report verbatim.
- **Corpus floor failure (C1-corpus ≠ C2-corpus):** window UNINTERPRETABLE; keep all rows + logs,
  restore, report; no candidate verdict.
- **Disk:** preflight requires ≥ 4 GiB free (6 corpus captures + stage + margin).

## 9. What remains unproven after these windows

- **No L2 content-level equivalence is proved.** KL on captured rows is a *measurement*
  (class `tested`), not a proof; the L2 instrument is content-only at depth, and reasoning text is
  not reproducible at ≥ 8k context on this service by measurement.
- **span_l1 inertness is empirical** on this corpus/deck/stack (F5, and D if run); it is not proved
  for other serve paths (vision, batching, different chunking, depths outside the captured set).
- **The writer-side bisect (§5.4) is not run in this lane.**
- **The old-f16 arm rests on a reconstructed unpatched program** (P′ `10d92c99…`): the unpatched
  6ed9429d was never recorded; P′ is a *reconstruction*, validated by round-trip (re-applying d2edf75
  reproduces 6ed9429d up to the 13-line assume-only delta) and compile gates — not a recovery.
- **The 3037bff8→113c95b7 fp8 delta is unmeasured at corpus scale** (§7).

## Friction
Unclear directions: the "0.00304 band" is used as a threshold in W20-D/W21-A but the authoritative
fresh record (F2) is 0.0028036 — ~7% apart; the pre-registration had to pick and flag (F3, §1, §7).
Surprising defaults: the November capture kernel silently fails on the current SDK (F7) — an arm
that was "served and captured" in November cannot be re-served now, which is invisible unless you
recompile. Missing tooling: no recorded unpatched 6ed9429d (had to reconstruct P′ and prove the
round-trip); no per-layer mixed-geometry storage tooling (blocks the literal writer-only/reader-only
bisect, §5.2).