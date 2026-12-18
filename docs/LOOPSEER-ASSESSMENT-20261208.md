# LoopSeer (arXiv:2612.10513) against the deployed Inkling-2-Mini Loom program

Written 2026-12-08. **Nothing here is adopted and nothing was measured on a card.** The question is
whether a paper's speculative-decoding framework transfers to the program running on strix-play
(`c8ab834b…`, deck `draft_depth 3`, ledger row 18), and what the smallest experiment is that decides it.

Provenance:

| what | where, and how read |
|---|---|
| paper | `https://arxiv.org/pdf/2612.10513v1`, 519,555 B, 19 pages, 22 tables; full text extracted to `/tmp/loopseer/paper.txt` (1,234 lines, `pdftotext -layout`) and read end to end |
| our model card | `docs/MODEL-CARD-INKLING2-20261206.md` (24 layers, `loop_config` 6/18/3 = 48 visits, `sconv_kernel_size 4`, 128 experts top-8, drafter `block_size 8`, `target_layer_ids [5,23,41,48]`) |
| our deployed program | `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`, sha256 `c8ab834bde52a74f…`, 8,017,381 B, 248 `kernel.def` + 36 `template.def`; census from `lean-kernel:docs/51-DEPLOYED-KERNEL-INDEX-APU.md` |
| our decode numbers | `tools/c2/apu-deployed-d3-decode-20261207/REPORT.md` run `20261207T180901Z`; `docs/BENCH-RECORD-20261206.md`; `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` row 18 |
| labels | every number below is `[paper Table N]`, `[ours: file]`, `[derived: arithmetic on those]`, or `[extrapolation]`. No paper number and no ours is averaged together. |

---

## 0. What the paper claims, in the cells that concern us

| claim | exact cell | value `[paper]` |
|---|---|---|
| single request, **our** model row (Inkling 2 Mini, R=3, native MTP) | Table 1 row 1 | AR 150.5 → 315.0 tok/s = **2.09×**, 3.58 tok/step |
| the same row with the *aligned linear chain* (no tree) | Table 1 row 1 | 296.0 tok/s = **1.97×** |
| single request, best number in the paper | Table 1 last row | 2.37× — **TML-varloop, R=5, external DFlash-2** |
| native per-domain | Table 22 | 2.20× / 2.24× / 2.31× / 1.69× (GSM8K / MATH-500 / HumanEval / SpecBench) |
| batched | Tables 3, 8 | 1.47×–2.22×, 1,837.3 tok/s (TML R=2 DFlash-2, B=8, T=24) |
| exactness | Tables 15, 16 | +0.19 macro points over 27 cells; 140/140 FP32 top-1 match |

**Retraction of a line in the brief.** The brief says the 2.37× is on "our exact model". It is not: it is
the `TML-varloop` checkpoint at **R=5** with the **555.8M external DFlash-2** drafter. Our model's row is
Inkling 2 Mini at R=3, whose native figure is **2.09×** (Table 1) and whose per-domain figures are
2.20–2.31× (Table 22). The paper's abstract is consistent with its tables; the brief collapsed the
external-drafter-at-R=5 cell onto our row. Nothing else in the paper's headline set is misstated: "over
twofold native" holds per-domain (Table 22) and reads 1.78–2.11× in the aggregate table (Table 1), and
1.47×–2.22× / 1,837 tok/s batched is verbatim Table 3.

**Second correction, to the brief's premise about our drafter.** The brief describes ours as "a drafter
that currently takes the target's embeddings and LM head". It also takes the target's *hidden states*:
`llm.loom:105203-105205` — `// DSpark warm: fuse 4 target taps [5, 23, 41, 48] -> context KV (layers 0 & 2
into SWA rings in %carry, layer 1 into paged FP16 %arena) + last-token f_rnn`, realised as
`@llm_dflash_warm`. Those four visit indices are exactly the paper's `(5, 23, 41, 48)` MTP layout at
R=3 `[paper Table 7]`. The Unsloth note ("borrows the target's embeddings and LM head") is about
*weights*, not features.

---

## 1. The three mechanisms, precisely

### (a) Stage-aligned drafter feature extraction

**Algorithm.** A Looped MoE target is `L_pre` prelude layers, an `L_core` core iterated `R` times, and
`L_coda` coda layers. A drafter tap `j` is a visit index `a_j(R)`; the paper maps it as
`δ_j` (prelude), `L_pre + p_j(R)·L_core + δ_j` (core), `L_pre + R·L_core + δ_j` (coda), with `δ_j` the
zero-indexed intra-stage offset (`δ_j = L_coda` for the post-norm exit), the core-exit tap pinned at
`p_exit(R) = R−1`, and interior passes rescaled with a half-pass rounding toward the reference depth
(§3.1, Eq. 1). Prelude and coda offsets never move; only core passes redistribute.

**State it needs.** `(L_pre, L_core, L_coda, R_ref, R)` and one `δ_j` per tap — four integers per tap.
No parameters, no training, no weights; the whole mechanism is a table.

**Cost it adds.** Zero on the device. The real constraint is that the *target must expose hidden states
at the mapped visits*, which a static program can only do if those visits exist in its compiled form.

**Isolated numbers.** Table 17 (200 prompts, matched beam W=8): at R=2, frozen-R=3 taps clip onto the coda
and "Final Layer Only" ties them at 310.9 tok/s, while stage alignment reaches 376.9 (+21.2 %); at R=4
198.5 → 236.6 (+19.2 %); at R=5 168.5 → 198.9 (+18.1 %); DFlash-2 at R=2 155.1 → 438.8 (2.83×, because a
5-tap external drafter has no single-layer fallback). Table 18, zero-shot R=6/R=8: 1.97×/1.94× (MTP) and
2.13×/2.03× (DFlash-2) while proportional rescaling *falls below AR* (DFlash-2 R=5: 93.9 tok/s vs AR
94.6). Table 7's caption states the baseline the whole mechanism is measured against: "At R=3, both
layouts match the upstream drafters identically."

### (b) Hardware-matched budget, global slot allocation by survival score

**Algorithm.** Each request `b` has a draft tree `T_b` rooted at its last accepted token, branching
`k_b`, horizon `d_max`, per-request cap `W_max`. Node `v` carries a cumulative survival score `ŝ(v)` =
product of conditional draft probabilities along the root-to-`v` path. With `B` requests and a total
budget `T`, keep every root and select the globally top `T−B` non-root nodes subject to `|S_b| ≤ W_max`,
breaking ties by smaller depth then deterministic request/token order (Eq. 2, Proposition 1). Prefix
closure is implied: `ŝ` is non-increasing along a path, so a parent always outranks its child and the
lazy best-first heap (Algorithm 1, lines 7-15) emits the exact forest in at most `T−B` expansions. A
fairness floor `m` reserves each request's top `m−1` nodes before the global fill. The budget itself is
chosen offline against measured throughput (`W* = argmax A(W)/(t_ver(W)+t_draft(W))`).

**State it needs.** The draft tree per request, `ŝ` per node (so the drafter must expose `k_b`
conditional probabilities per position, not just argmax), a global budget `T`, a per-request cap, and an
allocator that can move slots *between* requests mid-flight.

**Cost it adds.** Host-side search only — lazy expansion is 1.4×–3.5× cheaper than eager (Table 11:
B=8,T=24: 28 → 16 expansions, 100 % exact forest match). It spends GPU work on draft waves
(Sequential-wave MTP amortizes these at deeper loops, §4.3).

**Isolated numbers.** The premise is that **verification latency is nearly invariant to draft topology**:
0.1 %–1.1 % spread across four policies and **≤0.20 ms** absolute (Tables 5, 12), because the active
expert union `U(S)` is set by the shared draft prefix, not by the tree shape — 57–61 experts/layer at
T=24 versus 100.8 under independent top-8 routing (Table 3, §4.3). The budget sweep peaks at **W=8**: on
Inkling R=3, 256.4 (W=4) → 279.5 (W=6) → **281.9** (W=8) → 273.8 (W=10) → 264.7 (W=12) (Table 19); offline
`Auto-W*` lands within 2.9 % of the measured peak. Branching saturates by `k_b = 3` — `k_b = 4` is within
0.2 % (Table 20). Against tuned confidence-threshold pruning the fixed budget gains +6.6 % to +21.6 %
(Table 21; +21.5 % on Inkling R=3). Against the two static extremes, Global Forest gains +3.4 % to
+10.3 % over Uniform Linear in 10 of 14 settings, and the one negative cell on our model's row
(Inkling R=3, B=8, −0.8 %) becomes +0.1 % with the `m=2` floor (Table 9).

**The number that matters for us:** on the Inkling R=3 row the *aligned linear chain* already reaches
296.0 of LoopSeer's 315.0 tok/s `[paper Table 1]`, so **88 % of the gain over AR (145.5 of 164.5 tok/s)
is bought by width alone**, and the entire forest-plus-allocator machinery is worth the remaining 6.4 %.

### (c) Pass-synchronised path-only ShortConv verification

**Algorithm.** Verify all `T` forest tokens through the prelude, all `R` core passes and the coda inside
one static graph (a pass-synchronous schedule), instead of pipelining different passes of different
tokens. Branch isolation comes from three things per candidate node `v` at logical depth `L + d(v)`:
a **path-only attention mask** (committed prefix slots plus true root-to-node predecessors only), a
**lag table** `ℓ(v) = (v, π(v), …, π^{L_c−1}(v))` so the width-`L_c` causal ShortConv gathers strictly
along the predecessor chain (resolving positions above the root into committed prefix history), and
token-wise MoE routing with no cross-token capacity dropping. Acceptance then compacts KV, ShortConv
histories and features in place along the accepted path (Algorithm 1 lines 16-20).

**State it needs.** A parent map `π`, per-node logical depth, and per-node lag indices — i.e. the
verifier must know the tree, not merely a list of candidate tokens.

**Cost it adds.** It gives up cross-pass pipelining: the paper measures the core-MoE latency overhead of
synchronised over mixed-pass batches at **3.6 %–3.8 %** across four width-8 configurations (Appendix A).
The lag gather itself is not separately timed.

**Isolated numbers.** Table 4, 1,142 forked nodes over 200 prompts: flat buffers mix sibling activations
into the window and pull BF16 top-1 agreement to 88.5 %–91.9 % with logit L1 error ~1.0; path-only
gathers cut L1 error 4.7×–6.5× (0.155–0.227 vs 0.962–1.073) and raise top-1 to 97.7 %–98.9 %, with FP32
restoring 100 % exact match (Table 16: 140 nodes, 20 of them off-spine forks, mean L1 ≤ 5e-6). Lossless
sampling needs the target-draw walk, worth +9.4 % to +16.8 % over linear rejection (Table 14).

**Note on what this mechanism is.** It is a *cost* mechanism, not a correctness fix for everyone: the
corruption it removes is a property of a verifier that gathers the conv window from a flat batch buffer.
A verifier that never puts two candidates in one buffer cannot have the defect. §2.3 shows which of the
two our program is.

---

## 2. Fit to the deployed program

Our program is `c8ab834b…`, 248 kernel defs, 9,093 static launch sites, and — this is the fact every
other statement follows from — it is compiled for **one** loop count: the attention kernels bind
`layer ∈ [0,47]` (48 visits), `g_ink_swa_fork_copy_all` hard-codes `%cN = 40` SWA visits as its grid
extent (`llm.loom:42621`), and the census carries that split as launch counts — 80 launches of
`g_ink_attn_split_swa` (40 SWA visits × 2 paths) and 40 of `g_ink_sconv_span_add_c2304` (`docs/51`).
R is not a runtime knob.

### 2.1 Mechanism (a): inapplicable at R = R_ref, and unimplementable as a knob

Our deployment is R=3 with a 6/12/6 prelude/core/coda split — that is `[ours: MODEL-CARD]` — and R=3 is
the paper's reference depth. By the paper's own Table 7 caption, at R=3 the stage-aligned layout and the
upstream layout **are identical**, and both produce our taps `(5, 23, 41, 48)`. Our program already
fuses those four visits (`@llm_dflash_warm`, `llm.loom:105203-105205`).

So mechanism (a) buys **exactly zero** on this deployment, and cannot buy anything else: changing R means
recompiling a program whose 48 visits are literal launch sites, not running a different depth on the same
binary. The paper's entire gain for (a) comes from rows where the test-time depth differs from the
calibration depth (Table 17: R=2/4/5, Table 18: R=6/8).

Verdict on (a): **reject, scope = this program**. It is not a defect in the paper; it is a property of a
fixed-depth deployment. It becomes live only if we ever ship a variable-depth program (the TML-varloop
style), and then it is a host-side table.

### 2.2 Mechanism (b): engine-owned, and the program is chain-shaped

Where the shape is decided:

- `draft_depth` is a deck field; `prepare.loom:95` refuses `> 7` (code 3). Live: `draft_depth 3`,
  `rows 4`, `context_capacity 196608` `[ours: ledger row 18]`.
- Acceptance is **chain-only**. `g_spec_accept` (`llm.loom:58043`) walks a span's candidate rows in order
  (`%rj = %r + %j`), compares the target prediction against exactly one drafted id
  (`%cand_e = %cand_i * %id_stride`; `id_stride` is 8 only when the header's "mixed" word is set, and even
  then element 0 is the one consulted, `llm.loom:58072-58125`), and stops at the first mismatch. The span
  width is assumed `< 8` (`%length_b [range(%length32, 1, 8)]`, `llm.loom:58103`). There is no parent map,
  no per-node depth, no survival score: a tree cannot be expressed to this kernel.
- The drafter's joint head exists but is not launched. `g_dsp_markov_joint` (`llm.loom:61936`) takes
  `%step ∈ [1,7]`, 192 workgroups × 128 threads and a `%joint_w`/`%joint_b`, i.e. the fused multi-step
  Markovian scorer the paper's native drafter needs; it has **0 launch sites** in this program (its only
  textual occurrence is its own def). The live path uses `g_dsp_markov_static` (1 launch) and
  `g_dsp_markov_dyn` (2), matching `llm.loom:105489`: "DSpark proposals: 3 non-causal layers over
  [anchor, mask x 7], then **draft_depth Markov RNN steps**". (`refs = 0` is a statement about this file,
  not proof of dead code — `docs/51`'s caveat, repeated here.)

So (b)'s *policy* (budget, global allocation, fairness floor) lives in loom-serve, which we do not build
or modify; its *interface* (a forest with scores) is absent from the program. Both halves need work we
cannot do from a deck: the engine change is outside our boundary, the acceptance change is inside it but
only useful after the engine change.

### 2.3 Mechanism (c): structurally different from the paper — and more expensive for trees

Our verifier is **span-forked**, not flat. `g_gdn_slots` (`llm.loom:716`) reads a per-row 40-byte origins
record and, when a span's start equals the record's **fork** pointer (`records[3]`), reads the committed
ring and writes to a copy. `g_ink_swa_fork_copy_all` (`llm.loom:42619`) performs that copy, guarded on
`start ≠ 0 && start == fork && read ≠ write && length < 1024`: 1040 slots × 8 KV heads × 32 lanes × 4 f16
× 2 planes = 4,259,840 B per SWA layer, × 40 SWA layers = **170.4 MB per forked span per verify step**
`[derived: kernel constants; the same 170 MB/span figure is in lean-kernel:docs/15-KERNEL-QUEUE.md:304]`.

Two consequences, both load-bearing:

1. **Within a span there is no sibling to corrupt.** `g_ink_sconv_span_c2304` (`llm.loom:40728`) loads the
   three pre-conv history values from `arena[reader]` and then carries `(p0,p1,p2)` forward over the
   span's own token order (`%tk = %first + %j`); `g_ink_attn_split_swa_span` (`llm.loom:48966`) bounds the
   key count by that span's own absolute position — `%wlo_0 = select(gt_0, sb_0, 0)`,
   `%n_keys = pos_last − wlo_0 + 1`, assumed `[1, 1028)` (`llm.loom:49035-49108`). Isolation is by
   *row*, so path-only gathers are already the semantics — the paper's Table 4 defect (L1 error 1.035
   from flat buffers) is not reachable on this program within a span. Cost of the mechanism for us:
   **zero, because the hazard does not exist.**
2. **A forest would be expressed by forking per branch, and that is what makes it expensive.** Each branch
   needs its own row (its own ring copy) or its writes at the same logical position collide. At W=8 that
   is 8 × 170.4 MB = **1.36 GB of resident ring plus 1.36 GB of copy per verify step**, on top of a
   `cached` pool that sat at 3.3 GiB after one 4×60K round (ledger row 18). LoopSeer's lag table shares
   one ring and pays one copy. So (c) is not "already done" — it is the cheap alternative to what our
   kernel generations currently provide, and it is the piece a tree port would have to write: a parent
   map plus lag indices in the 29 `g_ink_sconv*` defs, the path mask in the 10 `g_ink_attn*` defs, and a
   tree walker in `g_spec_accept`.

Rough cost of the fork, for scale `[extrapolation]`: our d3 step is ~41–46 ms at D32 (see §3 — that step
time divides the window-wide 1.87 tokens/step by the two D32 block rates, because the accepted counter
cannot be split per depth), and a
170 MB copy at an APU-bandwidth 250 GB/s ≈ 0.68 ms, i.e. ~1.5 % of a step today; eight branches ≈ 5.4 ms,
~12–13 % of a step, before any verification work. The paper's equivalent is ~0.28 ms against a 15.35 ms
verify step on H200 `[derived: 170 MB × 8 / 4.8 TB/s vs paper Table 5]`, ~1.8 %.

---

## 3. The comparison that matters

| | ours (live) `[ours]` | LoopSeer "native, zero external weights" `[paper]` |
|---|---|---|
| what drafts | the checkpoint's own 3-layer DSpark block head, `mtp_config`, `block_size 8`, `markov_rank 256`, Q8_0 GGUF (402 MB, 54 tensors) | the same head family ("built-in MTP", 317.9M / 0.64 GB, Table 6), 4 target taps `(5,23,41,48)` |
| what it reads | 4 target hidden-state taps `[5,23,41,48]` + the target's token embedding table + the target's LM head (`@llm_dflash_warm`) | the same 4 taps at R=3, then a fused top-`k_b` full-vocabulary log-sum-exp Markovian kernel |
| proposal shape | one chain, `draft_depth 3` (legal range 0..7) | a forest of up to `T = B·W_max` nodes, `W_max = 8`, `k_b = 3`, `d_max = 7` |
| verifier | span-forked, chain acceptance, width ≤ 7, path-correct by row | one graph, all passes, path-only masks + lag table, target-draw acceptance |
| measured tokens/step | **1.87** `[derived: 211 accepted `draft_accepted_inputs` 29→240 against 454 generated tokens on the d3 arms of run 20261207T180901Z]` | 3.58 (Table 1) / 3.27 (Table 2) at R=3 |
| measured decode | 45.86 / 40.34 tok/s at D32 (d0: 35.98), 34.77 / 35.20 at D132 (d0: 25.91 / 25.76) | 315.0 tok/s AR 150.5 (H200, CUDA graphs) |
| per-step verify cost | ~1.5× an AR step at W=4 `[derived: 35.98 tok/s = 27.8 ms/AR step at D32; 1.87 tok/step ÷ 45.86 tok/s = 40.7 ms = 1.47×; at 40.34 tok/s, 46.3 ms = 1.67×]` | 1.33× an AR step at W=8, R=3 `[paper Fig. 3a]` |

**Replace, sit beside, or conflict.** It **sits beside and extends** the drafter we run; it does not
replace it. The native mode is the same head reading the same four target visits — the difference is the
*schedule* above the head (forest instead of chain, global budget instead of fixed depth, target-draw
acceptance instead of first-mismatch). So the honest framing is: LoopSeer would **replace our
verification schedule**, not our drafter. It **conflicts** with two things we have: the chain-only
`g_spec_accept` (needs a program change) and the engine's ownership of the span shape (needs a loom-serve
change we cannot make). It does **not** conflict with the fork machinery, which is what a tree would have
to reuse — at W× the ring cost.

The external-drafter mode (DFlash-2, 555.8M, 1.11 GB, 5 taps at `(2, 31, 36, 41, 46)` for R=3 per Table 7)
is a **different artifact**: our `@llm_dflash_warm` fuses exactly four taps and our weight bundle carries
`blk.0/1/2.dflare_*` names. A 5-tap external head is a new warm kernel plus a new weight set — a port,
not a deck field — and it is the source of the 2.37× headline, so it is out of scope for this lane on
VRAM and on provenance grounds.

**Why our tokens/step is under half the paper's, stated as a hypothesis.** Two visible differences are on
our side: the live head runs *step-wise* Markov RNN steps while the joint (multi-step) kernel sits
unlaunched, and the verify window is 4 rows (depth 3 + anchor) against their 8. Both are testable; only
the second is testable without a program change.

---

## 4. Bounded experiment design

The claim to test is *not* "the forest is better". It is: **"widening the verify window is nearly free on
our hardware"** — the premise every LoopSeer mechanism rests on, and, on the paper's own R=3 row, 88 % of
the gain. That is decidable with a deck field we already have and no program change.

### E0 — CPU accounting (30 min, no card, no build)

A script over the program's own constants: `170.4 MB` per forked span per step; our measured step time
from the d3 record; the paper's verify-invariance table. Deliverable: the pre-registered prediction that
a per-branch-row forest must beat a chain by >12 % of step time to be worth building, and that a W=8
chain costs ≤1.6× a W=4 step. This is arithmetic, not measurement, and it is labelled so.

### E1 — CPU correctness probe of the only tree mechanism we can express (bridge, no card)

The deployed program **cannot** be asked for a tree (§2.2), so a bridge test of `g_spec_accept` as a tree
would be a test of a program that does not exist. What *can* be checked is the mechanism a port would
have to use: two spans on **distinct rows** equals two independent sequential decodes, and two spans on
the **same row** collide. Targets: `g_ink_sconv_span_c2304` (`llm.loom:40728`, 1 span, length 2, 2304
wide) and `g_ink_attn_split_swa_span` (`llm.loom:48966`), via
`scripts/rocjitsu-qual/loom-bridge/run_bridge.sh` (spec schema in that directory's `README.md`; absolute
paths, trap 5).

What it decides: whether "tree by per-branch row" is correct in this program at all, with the collision
as the negative control. What it **cannot** decide: cost. The emulator gives `wgs`, `wave_instructions`
and an instruction mix, and **no cycles** (AGENTS §3) — so no speed claim may come from E1, and the
fork-copy cost stays an extrapolation until E2 or a memcpy microbenchmark on the card.

### E2 — the decisive window: width, deck-only (card, pre-registered)

| | |
|---|---|
| arms | **A** = live deck `inkling-apu-pool64-d3-rebased.json` (`draft_depth 3`); **B** = the same deck rendered with `draft_depth 7` (deck-only diff: `name` + one field, the exact method of `apu-deployed-d3-decode-20261207/mkdeck.py`). One program, `c8ab834b…`, both arms |
| why 7 | the verify window becomes 8 rows = the drafter's trained `block_size` and the paper's `W_max = 8`; `prepare.loom:95` makes 7 the legal maximum; 4..7 has never been measured on either host |
| shape | D32 and D132, `rows 4`, blocks executed `A B B A`, 8 records, harness `window.py` + `analyze.py` from the d3 window (protocol committed at `dc28a9e`), prefill out of scope (one program, identical by construction) |
| metric | `decode_tps` per depth; `draft_accepted_inputs` on both sides of every probe; tokens/step derived as `generated / (generated − Σaccepted)` because `/metrics` schema 2 has no `draft_proposed_tokens` |
| decision rule | **SHIP-width** iff composite (geometric mean over depths) ≥ **1.035** with no depth LOSS, `[ours: the MDE the d3 window pre-registered]`; **REJECT-width** iff any depth LOSS or composite < 1.0; otherwise IND and the line is closed |
| prerequisite gate | pool burst with the d7 deck — 4×60K, `cached`/`committed` and GTT before and after, refuse on growth beyond the registered bound or code 8. Do **not** use the retracted 21.4 GiB "drafter state" signature: that cache was deactivated primary weights after a failed burst; the in-model head costs ~0.4 GiB weights + ~1-2 GiB draft region/state. The deck's 64 GiB pool stood at 28.66 GiB committed after the d3 soak, so depth 7 exercises more drafter state but has ample headroom |
| why this settles the paper question | if width pays, the LoopSeer line is worth a program change and E1 becomes the first step of it; if width does not pay at 8 rows, the paper's own Table 1 says the forest adds only +6.4 % on top of a chain, so the forest cannot pay either — and the line closes with one window instead of a port |
| card-hours | the d3 window took **353 s** wall for 8 records, one render-serve and one restore; E2 ≤ 0.2 h, pool gate ≤ 1 h cold, total **≤ 1.5 card-hours**. E0/E1: 0 |

This is designed, not run: this lane has no card access and no build permission. The window driver, the
pool gate and the deck render are the card lane's to execute under trap 29's EXIT-restore discipline.

---

## 5. Verdict

| item | verdict | scope |
|---|---|---|
| full LoopSeer framework on the deployed APU program | **defer** | needs a loom-serve change (forest shape, global budget) *and* a program change (tree acceptance, per-node lag) *and* W×170 MB of fork ring at W=8. Ordered behind E2 |
| mechanism (b)'s width axis | **trial** | deck-only, E2, ≤1.5 card-hours, pre-registered; this is the cheapest test of the paper's premise and it is not LoopSeer-specific |
| mechanism (a) stage alignment | **reject** | R is fixed at 3 = `R_ref`; the paper's own Table 7 makes the layouts identical there; our visits are literal launch sites, not a runtime depth |
| mechanism (c) path-only verification | **defer** | the hazard does not exist intra-span here; its real value is *cheaper* isolation than per-branch forking, and that is only worth writing once E2 says a wider window pays |
| external DFlash-2 drafter | **reject** | 1.11 GB, 5 taps `(2,31,36,41,46)`, new warm kernel + weight set; not a config change and not the source of our row's number |

Claim vocabulary: every fit statement above is `tested` against the program text (line-cited) or
`derived` arithmetic on committed records. **No claim here is `proved_*` and none is a card measurement.**
The paper's numbers are `[paper Table N]` and describe H200 SXM with CUDA graphs and Triton.

**What would change the verdict.** E2 SHIP-width (composite ≥ 1.035, no LOSS) promotes (b) from trial to
adopt-if-ported and makes (c) the next design step, starting with E1's 2-span fixture. E2 REJECT or IND
closes the LoopSeer line for this program and hardware: the remaining lever is then the unlaunched
`g_dsp_markov_joint` head (§2.2), which is a drafter-side question, not a verification-side one. E1
failing its distinct-row oracle would mean per-branch forking is broken in a way nobody has noticed, and
would block (c) regardless of E2. A variable-depth program appearing would reopen (a).

---

## 6. What this assessment cannot see

The engine. `g_spec_accept` reads a 9-i32 span packet (`length, start, ?, row, cursor, ?, flags, ?, ?`)
and a header carrying an EOS id and a "mixed" word; who fills those packets, and whether loom-serve can
be told to emit more than one speculative span per request, is not visible from the package. Everything
in §2.2 that says "engine-side" is that gap, not a finding about laziness on our side. The SDK binary is
not instrumented and `loom-compile 0.3.0` has no emulator, so nothing here claims a dispatch count.