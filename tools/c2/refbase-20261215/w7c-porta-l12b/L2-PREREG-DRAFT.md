# L2 pre-registration (DRAFT) — Port A L1.2 candidate, full-vocabulary KL

Lane: W7-C (halogen), work dir `tools/c2/refbase-20261215/w7c-porta-l12b/`.
Written 2026-12-15. **Status: draft, registered before any L2 run — no L2 measurement for this
candidate exists yet, and none was run while writing this file.** Task item 3 of W7-C.

Authoritative spec being applied: `lean-kernel/docs/23-EQUIVALENCE-METRICS.md`
(`status: normative`, `owner: engine`, written 2026-11-26, corrected 2026-12-10). Every threshold
below is quoted from that file or from `tools/c2/refbase-20261215/w6b-determinism/REPORT.md`;
nothing here is a number somebody liked. Where this draft *adds* to the spec instead of applying
it, the addition is labelled **[addition]**.

---

## 1. Subject under test (the candidate) and the reference arm

| | what it is | provenance |
|---|---|---|
| **Arm A (candidate)** | Port A L1.2 program: fp8-e4m3 KV state + `vector.extf e4m3→f16` reader + fptrunc e4m3 writer, as built in `tools/c2/refbase-20261215/w2d-porta-impl/` (`tmp_ref` tree, `attn_tile.loom` 548 lines). | `inkling_attn_tile.hsaco` sha `2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14`, `inkling_attn_merge.hsaco` sha `bd99372589b7f84f3df45afca7c5d223e85ec7d4d2c9da497c55893983dfa72d` |
| **Arm B (reference)** | the pristine f16 program: `w2d-porta-impl/tmp_ref_ref/` (`attn_tile.loom` 546 lines), and for the program-level reference the published f16 package `a0c2d09a…` used as D-A in the determinism lane. | `inkling_attn_tile.hsaco` sha `c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741`; D-A receipt quoted in `w6b-determinism/REPORT.md` §"Verdict for our gates" |

L1 evidence for arm A (the rung this candidate has cleared) is this work dir:
`records/oracle-results-all-arms.json` — 15 graded runs, every graded statistic 3–6 orders of
magnitude inside the registered L1 tolerance — plus `../w6c-porta-l12/` (11 arm dirs, bridge runs,
mutation controls). L1 is *not* what this draft registers; L2 is the next rung.

## 2. The question L2 answers, and why L1 cannot answer it

23 §"L1 cannot be replaced by L2 … L2 cannot be replaced by L1": a kernel can be byte-identical on
its own outputs and still shift the next-token distribution once its error composes over 48
layers. For **this** candidate the need is sharper than the general argument, because W6-B measured
that at any depth ≥ one prefill epoch the deployed program is **not** bit-reproducible
(P(two runs of the same arm agree) ≈ 4.8 %, `w6b-determinism/REPORT.md` §"Verdict for our gates"),
so at the depths we care about, byte-equality of generations is a dead instrument and only a
logit-space metric can score the candidate.

## 3. Instrument (fixed by the spec, not chosen here)

| piece | source | role |
|---|---|---|
| package patcher | `bin/kl-patch-seq.py` | turns a card package into a `kind: sequence` capture package (`@llm.capture_logits`, `@llm.capture_tail`, `g_logits_capture` kernel cloned from `g_logits_export`, `@capture_epoch` residual triples, `@sequence_prepare_request_v1` root, model.json sequence service + variant + preset) |
| two-arm build | `tools/c2/spangard-20261130/card/scripts/kl_build.sh` | builds **both** capture packages and fails closed on instrument identity |
| arm runner | `…/kl_arm.sh` | second drop-in on `:8405`, capture probe bounded 30×20 s, 184k corpus in 512-token appends, production drop-in restored byte-identical and re-verified |
| scorer | `tools/kl-depth2.py` (capture) + `tools/kl-stats.py` (score) | full-vocab KL, llama.cpp truncation-rule KL, same-top-token rate, RMS Δp |
| traps | `docs/KL-CAPTURE-NOTES.md` | `llm.capture_logits` does not reach `storage.loom`; the tail belongs *inside* the residual region; capture slots must cover spans per append; one card, one model |

**Corpus (pinned, not `/tmp`-ephemeral):** `loom-optimized:tools/c2/kl-capture-corpus/kl-entropy.txt`,
sha256 `030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3`, 184,000 tokens.
Procedure: stage to `/tmp/kl-entropy.txt`, **verify the sha, stop if it differs** — two arms fed
different corpora produce a KL number that means nothing.

**Teacher forcing is mandatory** (23 §"Teacher forcing"): compare posteriors at the same positions
on the same token sequence; never compare two free-running generations as a quality metric. The
sequence-package path is teacher-forced by construction (the corpus *is* the input).

## 4. Instrument-identity claim, and the amendment this candidate forces

The spec's identity rule: both arms must carry an **identical** capture patch and the patch text
must be verified identical between arms, or the comparison measures the patch. `kl_build.sh`
enforces: identical hunk counts, support files byte-identical between arms, and the `llm.loom` diff
between the capture pair equal in *size* to the diff between the source pair.

**Recorded amendment (required by 23 §"Three things the identity rule forces", item 1):** this is a
*format-changing* pair, so `storage.loom` cannot be byte-identical — the KV geometry differs by
construction (fp8 KV = 2,048 B/token vs f16 KV = 4,096 B/token, i.e. `attn_tile.loom` P:236
`%c262144 → %c131072` page bytes, P:233 `%c32768 → %c16384` head stride, P:234 `%c16384 → %c8192`
sub-block offset). The claim becomes *"support files identical **except** `storage.loom`, whose diff
must be exactly those KV geometry constants"*, and that claim is checked and recorded in the arm
record, not assumed. The `w2d-porta-impl` P-vs-R pair already satisfies the shape of that check —
5 hunk headers, 6 removed / 6 added lines, all inside the three constants plus the two `cache_view`
loads (recorded verbatim in `records/oracle-results-all-arms.json` → `pristine_pair`) — so the
amendment is checkable from the existing record before any card time is spent.

**Second recorded constraint** (23 item 2): L1 tolerances are per-program-class, so a format change
needs its own draw (`CALIBRATION_DRAW_MISMATCH` refusal,
`loom-optimized:tools/c2/apu-ts2-oracle-20261209/records/rescore-fp4v.json`). The L1 tolerance
this candidate passed is registered in `records/oracle-results-all-arms.json` → `tolerance`
(mean ≤ 4.5e-2, single ≤ 7.0e-2, source `w4c-porta-l1/REPORT.md` S5) and is *not* transferable to
another program class without a new draw.

## 5. Controls and thresholds (registered before the run)

| id | control | value / expectation | source |
|---|---|---|---|
| **C1** | **A vs A** — arm A twice, cold cache, same depth | **KL exactly 0.0** below one prefill epoch (bit-identical logits over 184,000 tokens, measured 2026-11-26). At depth ≥ 8,192 the control itself **branches** (measured 2026-12-03, table below) → the cell is **UNINTERPRETABLE**, never reported as a mismatch | 23 §"Thresholds come from controls" ¶1 + §"Measured floor (2)" |
| **C2** | **accepted scale for a KV-format change** | `KL_mean = 0.00304`, top-1 99.72 %, 184,000 positions (Inkling fp8 vs f16 KV). Corroborating rows on another architecture: Qwen3.6-35B short 240 pos → 0.00680 / 99.17 %; Qwen3.6-35B ~22K, 24 pos → 0.00314 / 95.83 % | 23 §"Correction, 2026-12-10" table |
| **C3** | **[addition] variant-set fingerprint** | the per-session set of distinct output texts, e.g. sess0 `{861089a4×9, 6cf3969e×6, dddf3b53×5, 97381798×1}`, sess1 `{06c740c3×8, 76a0c9ff×8, a3f9f180×5}`, sess2 `{7a68923b×15, 8dadd754×5, 559c67c1×1}`, sess3 `{9a180dc1×6, 1d5b57d9×6, ea9c74fa×5, 0a081fb3×4}` — stable across programs, repeats, and is cheaper and sharper than KL. Offered as an **addition**; the pre-registered route stays C1+C2 | `w6b-determinism/REPORT.md` §"Verdict for our gates" (b) and §"Pattern from evidence" |
| **C4** | **D-A receipt** (published reference program at the same depth/restart cadence) | reference `a0c2d09a…` → one hash at 32k; arm A `854354a3…` → three hashes; 27/30-stable arm B recorded in the same lane | `w6b-determinism/REPORT.md` §"Verdict for our gates" (b) |

**Pass band for the candidate (fixed now, not after the run):**

1. `KL_mean(A, B) ≤ 0.00304` — the accepted scale of a KV-format change (C2). A candidate *above*
   the accepted scale fails; a candidate far *below* it is not automatically better, it is a
   different measurement regime and must be labelled as such (this programme already retracted one
   KL claim whose denominator was a different regime).
2. Tail limits, reported whether or not they pass: **mean, p99, max KL, top-1 agreement, top-5
   overlap, RMS Δp, non-finite counts** (23 §"Thresholds" ¶3). A mean that hides a p99 blow-up is a
   **fail**.
3. `KL(A, A) = 0.0` must hold at every depth the candidate is scored at; where C1 branches, the
   depth's verdict is `UNINTERPRETABLE` and the cell does not count in either direction.
4. No threshold rescaling after the fact. If the run needs a different threshold to be decided, the
   run is re-registered as a second pre-registration, not edited.

## 6. Depth matrix (both regimes, with the control attached to every cell)

Registered from the two measured boundaries: the prefill epoch of the program under test, and the
8,192-token split-span boundary of 23 §"Measured floor (2)".

| cell | depth (prompt tokens) | regime | instrument | n replicates | cost |
|---|---|---|---|---|---|
| L2.1 | **102** (attnvar short set) | < one epoch → byte-equality stands | token/KL capture **and** byte compare; C1 required | 2 arms × 3 | ~10 card-min (arm pair at 184k) |
| L2.2 | **4,090 / 4,096 / 4,097 / 4,100** | the M1 epoch-boundary scan W6-B proposed | byte compare of greedy outputs, 3 runs each (~1 min card) | 4 depths × 3 | ~1 min |
| L2.3 | **8,183** | ≥ 8,192 → KL route only, C1 first | KL capture + C1 | 2 arms + 3 control | ~10 card-min |
| L2.4 | **15,990** | ≥ 8,192 | KL capture + C1 | 2 arms + 3 control | ~10 card-min |
| L2.5 | **31,996** | ≥ 8,192 | KL capture + C1 | 2 arms + 5 control (W6-B's 5-replicate steady state) | ~10 card-min |
| L2.6 | **179,996** | window diagnostic only — W6-B: one no-flip case, and the same window's A-vs-A control *does* diverge @ char 126 | KL capture + C1, reported as diagnostic, not as a gate | 2 arms + 2 control | ~10 card-min |

Measured basis for the boundary row (23 §"Measured floor (2)", strix-play
`loom-serve-apu.service`, model `inkling-apu-pool64`, pi-dispatch investigation
`46e5626b-4924-44f2-bad9-d4cf45c9d349`): 1,996 → all bit-identical; 4,991 → all bit-identical incl.
fresh vs cached; 8,183 → all 3 pairs diverge (reasoning chars 243–246); 15,990 → all 3 pairs
diverge (126–247); 31,996 → 9/10 pairs diverge (126–367); 179,996 → byte-identical in one
no-flip case. The boundary lands in (5,247, 8,439], i.e. on 2× the 4,096 prefill chunk; **the exact
span constant must be confirmed by the kernel team before L2.2 is interpreted** (open item, §8).

## 7. Verdict rules and stopping rule

* **PASS** — C1 = 0.0 at the cell's depth, `KL_mean ≤ 0.00304`, and every tail limit reported.
  The candidate may enter the deployment bundle *only if* the batch also has the L3 number (§9) and
  the L2 KL is within the control-derived bound (23 §"Promotion rule").
* **FAIL** — C1 = 0.0 but `KL_mean > 0.00304`, or a reported p99/max blow-up.
* **UNINTERPRETABLE** — C1 itself branches at that depth (23: "if the control diverges, the depth's
  verdict is UNINTERPRETABLE"), or the corpus sha mismatches, or the instrument-identity check
  (§4) fails. An uninterpretable cell is recorded and re-run at a depth where the control is
  stable; it is never booked as a pass or a fail.
* **Stopping rule**: max 60 card-minutes for the whole matrix (6 cells ≈ 50 card-min + the 1-min
  scan); stop early on the first uninterpretable cell at L2.1 (sub-epoch) because everything above
  it then rests on a control that is not yet characterised; stop immediately if
  `kl_build.sh` refuses on instrument identity. **No L2 cell may be scored before C1 for that cell
  exists in the record.**
* **[addition] Order of operations**: run L2.1 + the C1 pair first (cheapest interpretable cell),
  then the C3 variant-set fingerprint (minutes, no card), and only then buy the ≥ 8,192 cells — the
  fingerprint can already answer "did the candidate change the program's output repertoire at all",
  which is the question the expensive cells exist to answer.

## 8. Open items that must close before this draft becomes a registration

1. `kl-patch-seq.py` has **never** been run on a variant program (23 §"What is missing"): it needs a
   variant path **plus** a check that the patched region is text-identical between the two arms.
   Until that exists, arm A cannot be capture-patched and the whole matrix is unrunnable.
2. No A-vs-A noise floor has been recorded for the KL instrument on *this* program generation —
   the 0.0 floor on record is for the chat package (23 §"What is missing"). C1 in §5 is the
   measurement that closes it.
3. The exact split-span / prefill-epoch constant of the Port A program (W6-B: "the span constant is
   inside the compiled program, so the kernel team should confirm the exact value"). L2.2's four
   depths are chosen around 4,096; if the compiled constant differs, the depths must be re-registered.
4. The `storage.loom` amendment (§4) has to be written into the arm record at build time, not
   retroactively.
5. **[addition]** Cross-check the L2 arms against the L1 arms actually graded here: the fp8 arm's
   `storage.loom` must be the file that produced `state.raw` in
   `../w6c-porta-l12/bridge/d1-fp8|d2-fp8|d3-fp8` (pages 131,072 B, head stride 16,384 B, K sub-block
   +0 / V sub-block +8,192 B). If the capture package is built from a different KV layout than the
   one L1 graded, the L1 pass does not describe the L2 candidate.

## 9. L3 requirement inherited from the same spec (registered here for completeness)

23 §"Promotion rule" item 3: a batch ships only with an L3 perplexity number at the deployment
contexts (32k, 128k, 196k). L3 for us is `llama-perplexity` (`/opt/llama.cpp/rocm`,
`/opt/llama.cpp/rocm-lemonade-1201`, `/opt/llama.cpp/rocm-lemonade-1151` on casper) on the GGUF:
a **format-level anchor**, never citable as evidence about our kernels, because llama.cpp cannot
execute a Loom package. Long-context corpora exist for 184,000 tokens of hard text but **not** for
32k/128k/196k with independent sessions — that gap is registered as a dependency of this draft, not
resolved by it.

---

## Friction

* `docs/23-EQUIVALENCE-METRICS.md` lives in `lean-kernel`, but two of the artefacts it names are
  addressed as `inkling:bin/…` / `inkling:tools/…` and one as `loom-optimized:tools/…`; resolving
  `spangard-20261130/card/scripts/kl_build.sh` needed the prefix convention. A one-line table of
  repo prefixes → paths would remove the guesswork.
* The spec's thresholds are quoted in prose inside a section that has been corrected twice
  ("Correction, 2026-12-10", "Correction, 2026-11-29"). A machine-readable
  `thresholds.json` (accepted scale per change class) would make "did we reuse the right number" a
  check instead of a reading task — this work dir now carries exactly that for L1
  (`records/oracle-results-all-arms.json` → `tolerance`) and could do the same for L2.
* The 8,192-token boundary and the program's prefill-epoch constant are two different quantities
  that the two documents use almost interchangeably; L2.2 needs the compiled constant, which is not
  recorded anywhere in this repo.
