# W6-B — root-cause the deep-context nondeterminism found by W5-A (2026-12-15)

Lane: W6-B (halogen). Scope per task: no card windows, no service restarts, read-only casper,
writes only in this dir. This report cites files for every claim and separates **[observed]**
(things I read or computed from committed files) from **[hypothesis]** (mechanisms inferred).
Companion data: `evidence/variant-matrix.txt` (all tables below are reproduced there verbatim,
plus the exact files/commands they were computed from). The task's prior-document list named
docs/50 rows 146–159, lean-kernel:docs/23-EQUIV-METRICS.md, attnvar-window-20261213,
casper-prod-4stream-20261213; I additionally found and used `tools/c2/apu-spanl1-lds-20261203/`
(FINDINGS.md + base.llm) and `tools/c2/refbase-20261215/w4a-draft0-c4/`, both reachable from
docs/50.

## Pattern from evidence

**[observed] The W5-A report is internally correct; I recomputed its tables from the sidecars.**
From `w5a-gemvgroup-window/evidence/`: e0_a, e1_a (program 113c95b7), e2_b (3c56d474), x3_a
(113c95b7), T=0 seed 7, prompts_sha `9beebe042a47214e…`, max_new 256, fresh restart per slot
(driver.log lines for each install). e0_a vs e1_a differ exactly on sessions 1 and 3, matching
`equivalence_gate.json` (`E0_vs_E1 diffs=2`); first-diff positions computed from the sidecar
texts: sess1 **char 10** — the reason text begins at char 1, so **the first decoded token itself
differs** ("The user has pasted" vs "The user asks"); sess3 char 250; sess0 (e0 vs x3) char 285.
All content fields on all 33k runs are empty (`e3b0c44298fc…` = sha256 of ""), so text_sha ≡
sha(empty+NULL+reason) — the same collapse lean-kernel FINDINGS §5 documented on the APU.

**[observed, new] W5-A's "one replicate of arm A produced arm B's session-0 text" is not an
anomaly — it is the norm.** The 2026-12-13 attnvar window stored full session texts for 51 slots
(17 cycles × 3 arms: `113c95b7`, `eecaa2dd` (v1), `9f9f0426` (v2), same prompt set `9beebe04…`)
but its GATE scored timing only ("status ok" = tok/s ratio). Hashing its 17 arm-A slots together
with W5-A's A runs (20 slots) and e2_b gives, at 33,390 tokens:

| session | distinct texts (21 runs) | distribution |
|---|---|---|
| 0 | 4 | 861089a4×9, 6cf3969e×6, dddf3b53×5, 97381798×1 |
| 1 | 3 | 06c740c3×8, 76a0c9ff×8, a3f9f180×5 |
| 2 | 3 | 7a68923b×15, 8dadd754×5, 559c67c1×1 |
| 3 | 4 | 9a180dc1×6, 1d5b57d9×6, ea9c74fa×5, 0a081fb3×4 |

Two runs of the same program at 33k are identical on all four sessions only **10 of 210 pairs
(4.8 %)**; 47 pairs share zero sessions. And **[observed] the variant sets are program-invariant**:
every sha produced by e0_a, e1_a, x3_a (113c95b7) and by e2_b (the W4-B fused program 3c56d474)
is contained 4/4 in the 2026-12-13 arm-A pool; the 12/13 arm-B (eecaa2dd) and arm-C (9f9f0426)
pools are the same pools (sess0 {861089a4, 6cf3969e, dddf3b53, 97381798} in all three arms;
arm-B sess2 {7a68923b, 8dadd754} ⊂ arm-A sess2 set). `861089a4cfa9…` — the "arm B" text W5-A
flagged — was produced 7× by program 113c95b7 on 12/13, 5× by eecaa2dd, and twice on 12/15 (by
3c56d474 in e2_b and by 113c95b7 in x3_a). Four different programs have never produced a 33k
text outside these per-session pools.

**[observed]** Short context (~102 tokens, 4 sessions): s0_a == s1_a == s2_b byte-identical
(`diag_equiv.json short_determinism.s0_eq_s1=true, short_arm_equiv.s0_eq_s2=true`), and the t=1
probe output equals the t=4 matrix output (both `037660081999a613…`). Determinism at short depth
is perfect across 22 run-pair observations (2 short runs of A, 1 short run of B, t=1 vs t=4).

**Pattern statement.** Below one prefill epoch (4,096 on casper) output is a pure function of
(program, prompt). At 33,390 tokens (8.15 → 9 epochs) each session has a small fixed repertoire
of 3–4 full 256-token outputs; every run draws one, identically across program variants; some
draws differ from the next run starting at the first token, others mid-stream; the repertoire and
the draws do not depend on which attention variants the program contains.

**[hypothesis]** This signature — one token flips among ~3 near-ties and the rest of the 256-token
continuation is then identical — is what fp8 logit/state quantization plus inter-epoch state
differences predicts: a tiny state difference propagates to the next near-tie argmax and the
continuation re-converges onto one of a few attractors. The cross-program invariance of the pool
is consistent with all our program variants sharing the same state-assembly machinery and the same
quantization grid; it is NOT consistent with any of the attention-kernel variants (v1/v2/fused)
being the source.

## Candidate causes (ranked)

Precedence note: the APU lane `tools/c2/apu-determinism-defect-20261206/FINDINGS.md`
(+ `M3-PREREG.md`, `M3-REPORT.md`, cited via docs/50 row 14: "arm A's reasoning channel splits
29/30 multi-epoch cells… M1/M2 refuted, M3 dirty-arena control not run") already root-caused this
defect class for the APU program and left two live candidates. My static pass on
`tmp/from-tmp-20261210/feat/casper-deployed.loom` (sha `113c95b7adade76d…`, the exact arm-A file
from W5-A's `evidence/pins.json`) ranks causes as follows.

**Genealogy [observed]:** `diff` between casper-deployed.loom and the APU arm-A program
`tools/c2/apu-spanl1-lds-20261203/base.llm` (sha `4632583b80b36cfe…`, sha256sum run this session)
is **232 changed lines out of ~83.6k**; every FINDINGS-cited line matches exactly (@g_kv_offset8
:37, g_head_select :17655, g_ink_sconv_replay_all :20932, g_ink_swa_fork_copy_all :21075). The
diffs are (i) five `index.assume %pool_arg` upper bounds 4194304→2097152 (64 GiB→32 GiB pool at
16 KiB pages) and (ii) `g_ink_attn_split` (:23419) where base.llm stages K/V through workgroup
LDS (:23426–23429 `buffer.alloca<workgroup>` + barrier) and the casper build loads from the arena
directly. So the casper program is the same generation as the program the APU lane measured
unstable, and the APU receipts transfer to it directly. (Which of the spanl1-lds lane's arms each
file descends from is not resolvable from files alone; see Notes.)

1. **C1 — Multi-epoch prefill-state assembly (the FINDINGS surviving candidates: M2 SWA ring
   fork gate, M1 pool collision/staleness, k16 unmeasured).** Primary. Why: nondeterminism
   appears only when the number of prefill epochs exceeds one — perfect at 1 epoch (102 tokens,
   22/22 observations), broken at 9 (4.8 % pairwise identity); the decode path at t=4 vs t=1 at
   short depth gives bit-identical results, so per-step decode numerics are not the issue.
   Cited code: `g_ink_swa_fork_copy_all` :21075 (fork gate unverified, M2; launched every step
   :51048/:66815), @g_kv_offset8 :37 (the pool map M1 targeted; the M3 clean-arena control came
   back negative on APU but FINDINGS §"M1 is half-refuted: the relabel-by-proof covers slots
   within an epoch, the collision/staleness form never received its receipt"). Testable: M1
   4,090/4,096/4,097 scan and M2 device-statistics counts (see Discriminating checks).
2. **C2 — atomics (W5-A's (a)).** Present but value-neutral by structure. All four sites:
   `view.atomic.rmw<addi>` at **:17979** and **:17991** (inside `g_attention_fallback_list`
   :17876, the t≥64 prefill attention list builder — code comment "order does not matter, each
   is computed on its own") and **:42849**, **:42912** (inside `g_moe_bucket` :42803, expert
   count/cursor fill). Consumers recompute each token independently (`g16_ink_attn_split_listed`
   :31573 has no atomics; docs/50 row 151 records the same finding), and FINDINGS §7 row 2 proves
   the value of the MoE combine slots invariant to the atomic order for this program lineage
   (:43201,:43271). Remaining unproven bit: tie-breaking/ranking uses of these counters, if any.
3. **C3 — reduction order across splits (W5-A's (b)).** Ruled out structurally. Split count is a
   pure function of token count — `s_eff0 = index.min %s_need, %cS`, `s_eff = assume [range(…,1,256)]`
   at **:22496** (g_ink_attn_split_swa), **:23489** (g_ink_attn_split), **:23678**, **:23819**
   (g_ink_attn_combine_l1), **:24109** (g_ink_attn_split_span), **:24509** (g_ink_attn_split_span_l1)
   — and the combine loop consumes partials in fixed index order; nothing about runtime state
   changes the order (FINDINGS §7 rows 2–3, with the base.llm line numbers :23492–23500/:23777–
   23778 which match the casper file within ±4 lines). The earlier 2026-12-03 story
   ("nondeterministic cross-span combination", 23-EQUIV-METRICS lineage) was explicitly superseded
   by that proof; W5-A repeating it was a regression.
4. **C4 — fp8 e4m3 KV quantization (W5-A's (c)).** Not a cause, an amplifier: quantization is
   exact for given inputs (scale constant `0.08838834764831843` at :22466/:23452/:24026), so it
   cannot vary across runs; it can only snap small upstream state differences onto discrete
   argmax streams — matching the observed attractor structure. FINDINGS: "not a mechanism, an
   amplifier".
5. **C5 — drafter/verification (W5-A's (d)).** Ruled out for the evidence at hand: every W5-A
   slot (e0_a, e1_a, e2_b, x3_a, t1_diag, diag) ran the **draft0** deck — driver.log:7,16,24
   `dropin draft0 active`, drop-in `bb3135a8…` (their pins.json / bin/*.py:15, and identical to
   `w4a-draft0-c4/deck-draft0.json` `50b7453c…` → drop-in `bb3135a8…`, sha256sum + their
   swap.log, cross-checked). Speculation was OFF (draft_depth 0). **The task's statement
   "deployment deck draft_depth 2" does not match W5-A's evidence** — the draft_depth-2 deck
   (`ab5de9d3…`/drop-in `7c5804bf…`) was only ever the backup/restore target in that window.
   (docs/50 row 147's acceptance 0.0–0.002 at T=0 is the *other* W4-A record; irrelevant to
   W5-A's slots since drafting was off there.)
6. **C6 — prefix cache (W5-A's (e)).** No effect on W5-A's measurements: every summary carries
   the `cached==0` gate and the gate file confirms it (fresh restart per slot, distinct prompts).
   But casper-prod-4stream-20261213/NOTES.md shows the cache serving 32,767/32,768-token whole
   prefixes at capacity 2 in production; **cached-vs-recomputed numeric equivalence at depth is
   untested on casper** — if a cached KV page and a recomputed one differ by an ulp, every cached
   run becomes a distinct variant source. Keep on the list; adjacent to M1's staleness form.
7. **C7 — server batching/scheduling (W5-A's (f)).** Ruled out on the APU by
   `apu-determinism-defect-20261206/FINDINGS.md` (arm A diverges running alone 3/3 and 2-up 2/2 —
   table read this session) and by the D-A receipt — the **reference program (`a0c2d09a…`) run
   on the same server at 32k produced one single text** — so the server is not intrinsically
   nondeterministic. On casper the direct test (serve the reference at 33k) needs a card window;
   the t=1-vs-t=4 byte-equality at short depth is one (weak) supporting data point.

## Discriminating checks

Cheap, no card (all executed this session):
1. **Text-set differential** (above): decomposes W5-A's "which replicate differs where" into a
   fixed repertoire per session, shared across four programs → discriminates "the fused kernel
   changed outputs" (answer: it didn't) from "the shared state-assembly machinery varies" (yes).
2. **First-diff position vs token boundary** (sidecars): sess1 e0 vs e1 differs at the first
   token → the logits of the prefill's final row differed → the nondeterminism is created during
   **prefill**, before any decode step and any drafter activity.
3. **Deck/drop-in provenance cross-check** (pins.json vs w4a-draft0-c4/deck-draft0.json,
   swap.log) — rules out "the slots secretly ran different configs": W5-A's D0 byte-for-byte
   equals W4-A's generated draft0 drop-in; their prod pin equals W4-A's `deck-prod.json`.
4. **attnvar corpus re-hash** — turns W5-A's n=4 observation into n=21/22 and shows its own
   gate's "status ok" entries silently contained the same nondeterminism two days earlier.
5. **Program genealogy diff** (232 lines) — establishes the casper program and the APU arm-A
   program are near-identical, so APU lane conclusions (M3 ruled out, M1-collision/M2 unruled)
   transfer.

Card-time checks (propose; each contradicts exactly one hypothesis, hours→minutes):
- **M1 epoch-boundary scan** (FINDINGS' pre-registered test): prompts at 4,090 / 4,096 / 4,097 /
  4,100 tokens, 3 runs each, byte-compare. Discriminates pool-offset collision (flips at 4,097+
  only) from "any second epoch" generality. ~1 min card.
- **M2 dispatch-count observation** (`--print_device_statistics`, count of
  `g_ink_swa_fork_copy_all` per step across two restarts): tests the fork-gate condition without
  patching. ~2 min card.
- **D-A at casper**: serve the published reference program at the same depth and restart cadence;
  if stable there (as on APU), the defect is confirmed ours on this platform too. ~15 min card.

## Verdict for our gates

**(a) Is this a correctness-gate problem for L2 equivalence work? Yes — and the metric already
exists; do not invent one.** lean-kernel `docs/23-EQUIV-METRICS.md` "Measured floor (2)" already
prescribes: token identity is only valid strictly below 8,192 tokens; at ≥ 8,192 use the L2/KL
logprob-capture route; **run the A-vs-A control at the same depth first — if the control itself
branches, the cell is UNINTERPRETABLE, not a mismatch.** W5-A's proposal ("first-N-token match
for short prompts; logprob match for deep") is the same route. Concretely for L2 gates:
- depth < one prefill epoch → byte-equality stands (proven: 22/22 at ~102 tokens; APU 23-EQUIV:
  deterministic < 8,192);
- depth ≥ one epoch → byte-equality is dead (P(two runs agree) ≈ 4.8 % measured); gate must be
  (i) logprob-capture/KL vs the reference + the A-vs-A control rule, or (ii) the now-measurable
  **variant-set fingerprint** — the set of per-session texts (e.g. sess0 {861089a4, 6cf3969e,
  dddf3b53, 97381798}) is stable across programs and repeats and is a cheaper, sharper program
  fingerprint than KL; a candidate change that adds/removes a pool member changes the program's
  outputs in a detectable way, and one that doesn't is byte-equivalent-by-construction anyway.
  (This is offered as an addition; the pre-registered rule is (i).)
- W5-A's `EQUIV_UNSTABLE` verdict for the W4-B cherry-pick should be re-labelled
  **UNINTERPRETABLE** under the correct rule, and the arm-B equivalence decision at 33k deferred
  to the sub-epoch regime + t∈{2,3,4} fused path, where byte-equality is achievable and was
  already demonstrated (s2_b == s0_a).

**(b) Bug in our program, or expected server behavior under fp8?** On the evidence: **our
program, not the server.** The APU D-A receipt is dispositive for the same program generation
(FINDINGS D-A table: reference `a0c2d09a…` one hash at 32k; arm A `854354a3…` three hashes;
27/30-stable arm B recorded in the same lane), and the casper program is that arm-A program
(232-line diff). What exactly is unruled: M2 (SWA
ring fork gate) and M1's collision/staleness form (M3 already refuted); the cheapest decisive test
is the 1-minute M1 scan. **The W4-B fused program (3c56d474) is implicated too** — it draws from
the same repertoires — so any fix to the defect must be re-validated on the fused path, and the
currently deployed program (this file) carries the defect into production today at every depth
≥ one epoch.

## Notes

- The prior record the task didn't name (`apu-determinism-defect-20261206`) both helped and hurt:
  its §7 proofs and D-A receipts are load-bearing here, but docs/50 row 14's "M1/M2 refuted"
  wording (vs FINDINGS' own "M1 is half-refuted, M2 unruled") is why W5-A and possibly the
  dispatcher treated the class as closed.
- The task-side claim "4 sessions" vs diag's 3 short runs and the two text-file formats (inline
  `text` in x3-style summaries vs `content`/`reason` sidecars in e0/e1/e2-style) forced schema
  reconciliation before any hash could be trusted; I verified both formats agree where they
  overlap (all four W5-A shas recompute exactly).
- t1_diag's recorded prompt (`388acf4cdbe1…`) is not byte-equal to the short-run prompt set
  (`c61154254e99…`) although both report 102 prompt tokens and the outputs hash identically
  (`037660081999a613…`); the "t=1 vs t=4 same prompt" claim holds only if the t1 prompt is the
  same session-0 text from a different file — flagged, not resolved.
- The 232-line presence/absence of the LDS-staging block inside g_ink_attn_split (present in
  base.llm 4632583b, absent in the casper build) does not change attention results per the LDS
  window's own L1-equivalence (134/135 kernels byte-identical), and is orthogonal to C1: it is
  *where* bytes are staged, not *which* bytes the pool holds.

## Friction

**Unclear directions**
- "deployment deck draft_depth 2" in the task facts contradicts W5-A's own evidence (every slot
  ran draft0; draft_depth-2 deck was only the restore target). One of the two is wrong; the
  evidence side wins, but the dispatch should say which it meant.
- "one replicate of arm A produced arm B's session-0 text" reads as an anomaly; measured,
  cross-arm text-sharing is the norm (10/210 full-agreement pairs). No instruction on whether
  root-cause must be casper-proven (needs card) or may be imported from the APU lane (this report).
- The work dir was to be "created" — pre-existing conventions (records-before-report, commit
  discipline) were followed, but no template for a *analysis-only* lane's acceptance existed; the
  W5-A/w4a layout was imitated.

**Surprising defaults**
- A timing window's default gate (attnvar 2026-12-13) stores full output texts but compares only
  tok/s; 49 slots of determinism evidence sat unhashed for two days.
- The W5-A sidecar default of hashing `content+NULL+reason` collapses to a reason-only hash
  because content is empty in every 33k row — silently narrowing what the equivalence gate
  actually measures (the same defect FINDINGS §5 flagged).
- Device-specific `index.assume` pool constants are baked into program source (4194304 vs
  2097152), so per-device program hashes can never be equal for the same source; cross-host
  program identity checks require a diff, not a sha.

**Missing tooling**
- No project-wide **determinism ledger** keyed by (program, prompt-set, depth) → text shas. Two
  lanes collected the data independently and W6-B had to re-derive it by hand from three file
  formats. A standard `run → sidecar → ledger` tool (generalizing W5-A's `w5a_workload.py`) is
  the fix.
- No .loom **build-diff classifier** (given two builds, summarize changes per `kernel.def`);
  the 232-line genealogy diff was done with raw `diff`/`grep`.
- No runner that executes the **A-vs-A control** before an equivalence gate (FINDINGS §5's "only
  fix"); W5-A spent a card window discovering a control requirement that had been documented on
  2026-12-06.

## Pre-existing findings (max 5)

1. `docs/50-OPEN-ITEMS` row 14 (APU) states "M1/M2 refuted, M3 dirty-arena control not run"
   while `apu-determinism-defect-20261206/FINDINGS.md` itself calls row 14 an overstatement (M1
   half-refuted — collision/staleness form never receipted; M2 unruled) and M3 was run and refuted
   on 2026-12-07 (`M3-REPORT.md` exists). Stale ledger wording.
2. The `attnvar-window-20261213` gate scored timing only while storing every slot's output text;
   the 33k nondeterminism W5-A found was fully present and detectable in its files two days
   earlier (17 arm-A slots × 4 sessions = 3–4 variants/session; now measured in
   `evidence/variant-matrix.txt`).
3. Task framing "deployment deck draft_depth 2" vs W5-A evidence (all slots draft0, driver.log
   lines cited above) — a dispatch fact that contradicts its own source document.
4. W5-A's evidence uses two output-text schemas (inline `text` in `equiv-phase/x3_a.summary.json`
   vs `content`/`reason` sidecar files for e0/e1/e2) and a third prompt file for t1
   (`388acf4cdbe1…`) whose relationship to the pinned short-prompt set is undocumented — forces
   per-file hash conventions to be guessed.
5. The production program currently deployed on casper (`113c95b7…`, serving all 12/13–12/15
   traffic incl. the 4-stream 161.54 tok/s round) is a member of the program generation that is
   nondeterministic at every depth ≥ one prefill epoch (this report) — i.e. production
   outputs at ≥4,097 tokens are not reproducible across restarts; no open item on docs/50 covers
   the casper instance (row 14 covers APU only).
