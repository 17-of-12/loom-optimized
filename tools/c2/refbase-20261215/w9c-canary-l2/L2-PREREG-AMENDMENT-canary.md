# L2 pre-registration amendment (canary) — the per-input dimension for Port A's L2 battery

Lane **W9-C** (halogen), work dir `tools/c2/refbase-20261215/w9c-canary-l2/`, written 2026-12-15.

**Status: amendment to a draft, registered before any L2 run.** It amends
`../w7c-porta-l12b/L2-PREREG-DRAFT.md` (sha256
`c680a5e09c5ebbe97bd794a607d2abb97eaf53b2727b22ac7b327f2dcd584716`) **without editing it in
place** — W7-C owns that file. Everything the draft registers (arms, C1–C4, the 0.00304 band, the
six depths, the instruments, the 60-card-minute budget, the promotion rule) stands; this file adds
one dimension to §5/§6 (prompt group) and one rule to §7 (a failing group blocks the cell).

It is consumed mechanically, not as prose: `../w8c-l2-harness/l2battery.py` parses §4 and §6 below
(`l2battery.py:parse_amendment`), derives the cell × group matrix of §5, and records the sha of this
file in `../w8c-l2-harness/cells.json` (`amendment_sha256`), so editing this document without
regenerating `cells.json` fails `--check-cells` exactly the way an edited draft does.

| | |
|---|---|
| amends | `w7c-porta-l12b/L2-PREREG-DRAFT.md` §5 (controls), §6 (registered matrix), §7 (verdict rules) |
| code amended | `w8c-l2-harness/l2battery.py`, sha before `14412fc050dd3acb3876a20d1d827f3d6ad0887793b8b669466387c1beb11239`, after `SHA_AFTER_PLACEHOLDER` |
| new corpora | `corpora/plain_qa.json` (sha `63dec7381cd646da7f55dd00c80e527efa08305e9cbde2f87329692bb1cdfc0e`), `corpora/tool_call.json` (sha `bccfa574e67219b49bb65ca37df2d099a85f9b220069d3248e69e4aaf6a93d0c`) |
| source | arXiv:2612.19731 — https://arxiv.org/abs/2612.19731 (v1, 2026-12-12), full text https://arxiv.org/html/2612.19731v1 |

---

## 1. Why this amendment exists

Port A applies `e4m3` to **all 48 KV visits**; the deployed program quantised 8 global visits only
(`../w2d-porta-impl/`, recorded in the draft §1/§4). That is a new numerics regime, and the L2
battery as drafted scores a cell from a single number per (cell, arm): `KL_mean` over the whole
captured prompt set, plus the C1 control. A single aggregate is exactly the instrument the newest
KV-compression literature says is *input-blind*:

> arXiv:2612.19731, §1: "CompilerKV states the assumption plainly: the mapping from prompt-level
> risk to a safe retention threshold 'is a property of the calibration distribution, not any
> individual prompt' [6]. **That assumption does not hold on our grid.**"

and, for the model family that matters most here — the paper measures Qwen2.5, and its own
perplexity-vs-behaviour result kills the "one aggregate number" reading directly:

> §4: "**Perplexity is a poor proxy for behaviour.** … of the 25 the perplexity gate rates safe, 16
> change more than 20 % of generated tokens, median first divergence at token 20 of 48".

So a candidate can pass L2 on the aggregate while being damaged on the input class an agent
actually serves. The battery must therefore (a) name the input classes it will report separately,
and (b) refuse to let an aggregate pass mask a class that fails.

## 2. What the paper measures, in the words that matter for a registration

| question | what the paper does (quoted) |
|---|---|
| **which conditions** | "On 75 cells …" — Table 1: "**75 cells (5 models × 5 corpora × 3 seeds, 4K)**". The five models are the ⋆-marked checkpoints of App. A (Llama-3.2-1B-Instruct, Gemma-2-2B-it, Qwen2.5-3B-Instruct, Llama-3.1-8B-Instruct, Mistral-Nemo-Instruct-2407); the five corpora are "WikiText-2 [21], **Glaive function-calling traces [23]**, CodeParrot [24], Chinese Wikipedia [25], and OpenThoughts reasoning traces [26]; PG-19 [22] is used only for the 16K probe-truncation runs." |
| **how the probe is built** | §2 "**The probe.** Before committing to a lossy policy, run one forward pass with the candidate degradation applied to the actual input and record the relative perplexity change. Call it the reading `r`. It costs one prefill, needs no labels and no calibration corpus, and measures model and input jointly." Quantisation is shared by probe and policy: "symmetric abs-max integers, one fp16 scale per group of 32 channels along the head dimension, per token and per KV head, with no zero-point; the cache is dequantised to fp16 for attention. The probe stores every K and V vector of every layer in INT4 and exempts nothing." A truncated variant exists: "a 512-token probe costs 15 % of the full probe but two of its five disagreements with the full-context decision are *permissive* … while 2048 tokens reproduce all 36 [36/36]" and end-to-end early-exit costs "54.1 % … of a full probe at q = 1.2 % (1.006 s → 0.594 s)". |
| **what a quality budget is** | §2 "**From hand-set threshold to declared budget.** With κ measured, the threshold stops being hand-set. An operator declares `q`; the gate applies the full INT4 policy when `r/κ < q` and otherwise floors at INT8. The threshold `κq` is **derived and logged, never typed**." `κ = 2.684` is deployed — "the lower end of the 95 % confidence interval of an earlier fit, rather than that fit's 2.948 point estimate — which sits above Nemo-12B's 2.93 and would break the property on our own grid. 2.684 is below every per-model value from the 75 cells". Budgets swept: `q ∈ {0.5 %, 1.2 %, 3.0 %}`; the headline is 1.2 % → "**the gate holds 74/75 inside a 1.2 % budget at 1.94x compression**" vs 57/75 for a fixed fuse. |
| **how held-out was split** | three separate splits, none of them clean: (i) in-sample admission — "We chose the bound over the point estimate **after seeing the per-model values above, so the 74/75 below is not a held-out result**"; (ii) leave-one-model-out — "Refitting the bound with each model left out gives **72/75 at q = 1.2 % when Qwen2.5-3B is kept out of the fit and 67/75 when it is in**", and "Only five models received full policy runs, so κ's held-out set is **n = 4**: indicative, not validation"; (iii) leave-one-corpus-out for the truncation brackets — "Brackets are fit leave-one-corpus-out: on four corpora and measured on the fifth", with the failure recorded: "brackets fit on PG-19 alone give seven permissive decisions across the same 225 pairs". The 4K and 36-cell grids are "**fixed in advance**", and the seed triplets are not treated as independent: "Cluster bootstrap (10,000 resamples) over the 25 model × corpus clusters, since the three seeds of a cell are not independent." |
| **its own negative results** | "Two results are negative: a graded ladder adds at most 0.02x, and **the gate declines compression it had measured as safe**" (Gemma-2-2B: measured +0.54 % ΔPPL inside a 1.2 % budget at 3.56×, delivered 2.07×, "**That leaves 1.72× on the table**"). And on the tool-call claim: "**The tool-call ordering rests on one model, Qwen2.5-3B.** … Our tool-call corpus is synthetic, largely single-turn function-calling data; real agent traces interleave tool results, errors and accumulated state … whether the corpus ordering survives that shift is untested." And the functional gate it wanted: "JSON validity applies to the 15 tool-call cells, and **in all 15 the uncompressed continuation was already invalid at 48 greedy tokens, so nothing remained for compression to break — zero breakage here is vacuous, not reassuring**". |

## 3. What this amendment changes, and what it refuses to change

**Changed (three things, all in the draft's own §5/§6/§7 vocabulary):**
1. §6 registers a **prompt group** per cell (§4 below): every cell names which groups it is
   measured on, and every cell must report per group.
2. §7 gains rule **R3b (group blocks the cell)** — a registered group that fails its budget makes
   the cell's verdict non-PASS even when the aggregate passes (§7).
3. §5's registered replicate count is now **per (cell, group)** instead of per cell, and the cell's
   cost is the per-group cost × the number of groups that can actually be measured (R4).

**Not changed** (each of these would be a second pre-registration, per the draft's §5 rule 4 "No
threshold rescaling after the fact"): the arms and their hsaco hashes, the C1 rule and the D-A
replicate rule, the C2 accepted scale `0.00304`, the C3 fingerprint, the C4 receipt, the six
depths, the instrument table, the 60-card-minute budget, the promotion rule and the L3 dependency.
**Not adopted:** the paper's κ-calibration machinery, its INT4/INT8 policy ladder and its
per-input *decision* (choose a policy). L2 measures one fixed candidate; it does not choose a
compression policy per input, so κ has nothing to gate here. §9 keeps the numbers on record so a
later lane can adopt them without re-reading the paper.

## 4. Registered prompt groups  ← parsed by `l2battery.py:parse_amendment`

The group registry is a table of corpora, not a prose promise: one row per (group, corpus), each
row carrying the sha the code re-hashes before it will score anything. The rule that decides which
corpus serves a depth is `est_tokens >= depth`; nothing is scored against a corpus shorter than the
depth it claims to fill.

| group | corpus | sha256 | chars | est_tokens | source |
|---|---|---|---|---|---|
| plain_qa | `tools/c2/refbase-20261215/w9c-canary-l2/corpora/plain_qa.json` | `63dec7381cd646da7f55dd00c80e527efa08305e9cbde2f87329692bb1cdfc0e` | 2576 | 836 | constructed (W9-C): 4 question/answer prompts, literal text, no RNG |
| plain_qa | `tools/c2/kl-capture-corpus/kl-entropy.txt` | `030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3` | 567210 | 184000 | pinned as `PINNED["corpus.kl-entropy.txt"]` (draft §3 corpus; 23 §Correction 2026-12-10) — the long-context stratum of the same group |
| tool_call | `tools/c2/refbase-20261215/w9c-canary-l2/corpora/tool_call.json` | `bccfa574e67219b49bb65ca37df2d099a85f9b220069d3248e69e4aaf6a93d0c` | 3387 | 1099 | constructed (W9-C): 4 single-turn function-calling traces (spec → request → assistant tool-call JSON → tool response → answer), literal text, no RNG |
| tool_call | `tools/c2/refbase-20261215/w15b-prep/corpora/tool_call_long.json` | `88328cc07091f4cf9fcc9f912a7d6f592c676aa422ca82090016530c3e8c512e` | 26430 | 8574 | constructed (W15-B): `corpora/build_tool_call_corpus.py`, 32 single-turn function-calling traces (two per function over a 16-function vocabulary), literal text, no RNG — the ≥4,090-token stratum §8 A-2 opens, and the shallow row above stays registered as the sub-1K stratum of the same group |

Construction rules and why these two groups:

* **`tool_call`** is the group the paper makes load-bearing: tool-call traces "are the Llamas'
  safest input and Qwen's most damaging (1303 %)" while code — Qwen's safest — "is second-worst for
  the Llamas". A KV-format change applied to 48 visits must be reported on that class, and the
  candidate in this lane will be deployed on agent traffic. The corpus is in the shape the paper's
  corpus has (glaive-function-calling-v2, "synthetic, largely single-turn function-calling data")
  and the same caveat is inherited here (§8 A-2). W9-C registered only the sub-1K stratum, so every
  cell above 1,099 tokens was `CORPUS_BLOCKED` for this group; W15-B adds the 8,574-token stratum
  (`w15b-prep/corpora/tool_call_long.json`, builder committed next to it), which unblocks L2.2
  (4,090/4,096/4,097/4,100) and L2.3 (8,183) and leaves L2.4 (15,990), L2.5 (31,996) and L2.6
  (179,996) blocked — A-2 stays open until a corpus reaches 179,996.
* **`plain_qa`** is the non-agentic contrast class, and at depth it *is* the pinned 184,000-token
  corpus the draft already names (§3 of the draft); the constructed QA set covers the short depths
  where the pinned prose is not the registered set. `kl-entropy.txt` is prose, not QA — stated
  rather than papered over; the paper's own plain strata are prose too (WikiText-2, PG-19).
* **no third group yet.** The paper's other corpora (code, multilingual, reasoning traces) are
  registered as §8 A-3, not invented here: a CodeParrot/OpenThoughts slice cannot be added to a
  registration by copying text out of a dataset nobody hashed in this repo.
* **the token estimate** is `chars / 3.0827`, where 3.0827 = 567,210 bytes ÷ 184,000 tokens — the
  repo's own measured pair for the one corpus whose token count is registered. It is quoted as an
  estimate; the exact count needs the package tokenizer (§8 A-1). A group corpus is only used at
  depths ≤ its `est_tokens`.

## 5. Cell × group matrix  ← generated (`l2battery.py --groups`), not typed

```
| cell | depths | plain_qa | tool_call |
|---|---|---|---|
| L2.1 | 102 | run (kl-entropy.txt, 184000 tok) | run (tool_call.json, 1099 tok) |
| L2.2 | 4090, 4096, 4097, 4100 | run (kl-entropy.txt, 184000 tok) | blocked |
| L2.3 | 8183 | run (kl-entropy.txt, 184000 tok) | blocked |
| L2.4 | 15990 | run (kl-entropy.txt, 184000 tok) | blocked |
| L2.5 | 31996 | run (kl-entropy.txt, 184000 tok) | blocked |
| L2.6 | 179996 | run (kl-entropy.txt, 184000 tok) | blocked |
```

(Pasted from `python3 l2battery.py --groups --markdown`; the same call regenerates it, and the
reasons behind each `blocked` cell are in §8 A-2 — a group whose registered corpora cannot fill
the cell's depth is reported unmeasurable rather than measured on a short prompt.)

## 6. Per-group budgets  ← parsed by `l2battery.py:parse_amendment`

| group | metric | budget | source |
|---|---|---|---|
| plain_qa | `kl_full_mean` | `0.00304` | draft §5 C2 (23 §Correction 2026-12-10) — the same band the draft already applies to the aggregate, now applied per group |
| plain_qa | tail set (`kl_full_p99`, `kl_full_max`, top-1, top-5, RMS Δp, non-finite) | reported, no new number | draft §5 rule 2 |
| tool_call | `kl_full_mean` | `0.00304` | draft §5 C2, applied per group |
| tool_call | tail set (`kl_full_p99`, `kl_full_max`, top-1, top-5, RMS Δp, non-finite) | reported, no new number | draft §5 rule 2 |
| tool_call | `tool_call_json_validity` | **non-vacuous**: arm B (reference) must yield ≥ 1 parseable tool call in its captured generations, otherwise the check is recorded `FUNCTIONAL_VACUOUS` and the group cannot be scored PASS | arXiv:2612.19731 §4 (the 15/15 already-invalid-uncompressed receipt: "zero breakage here is vacuous, not reassuring") |

No new threshold is invented for either group: the per-group budget **is** the draft's registered
band, evaluated once per group. Raising or moving it would be the draft's own
"re-registered as a second pre-registration", not an edit to this file.

## 7. The rules (formal)

* **R1 — registration precedes measurement.** A cell's verdict may only be computed from groups
  its registration names. A result that arrives with no group label, or with a group label the cell
  does not register, is `BLOCKED` (`UNGROUPED_OBSERVATION`), never silently pooled — the same
  discipline that made the draft refuse a cell measured on an unregistered prompt set.
* **R2 — per-group reporting.** Every cell record carries `groups.<gid>` with its own prompt set
  (file, sha, source), its own C1, its own KL set and its own verdict; the cell's aggregate `kl`
  field stays in the record too, next to the per-group numbers rather than instead of them.
* **R3b — a group blocks the cell** (the paper's per-input rule, localised). If the cell would
  otherwise be `PASS` and any registered, measurable group is `FAIL`, the cell's verdict becomes
  `FAIL` with reason `GROUP_BUDGET_BLOCK: <gid> …`. A group whose measurement is
  `UNINTERPRETABLE`/`BLOCKED` demotes the cell to that verdict instead — a pass earned while one
  registered input class is unmeasured or unreadable is not a pass. An aggregate that passes while
  `tool_call` fails is exactly the paper's failure mode and must not be booked as PASS.
  `l2battery.py:compose_cell_verdict` implements it as one rule with two clauses, so there is no
  unimplemented letter: a cell whose own verdict is a *registration* answer (`IMPOSSIBLE`,
  `BLOCKED`, `DIAGNOSTIC_ONLY`) reports that answer — no group verdict can manufacture a
  measurement the cell does not have — and every other cell's verdict is the worst verdict among
  the groups it measured, ordered by `SEVERITY`
  (`PASS < FAIL < NOT_RUN < UNINTERPRETABLE < BLOCKED < IMPOSSIBLE`). That also closes R4's other
  half: with groups registered, a *pooled* C1 figure (6 generations against a registered 3, say)
  can no longer void two correct per-group measurements, because the pooled figure is reported in
  `group_rule.aggregate_verdict` and judged per group. `groups.<gid>` carries each group's own
  record, and `group_rule` carries `applied`, `blocking` and the aggregate it replaced.
* **R4 — replicates and cost are per (cell, group).** The draft registers 3 (or 5) replicates per
  arm per cell; after this amendment that count is per arm **per group**, and the cell's cost is
  the per-arm cost × the number of measurable groups. The registered card-minute budget is not
  silently raised: `cell_cost` prints both the draft's budget column and the group-multiplied
  number, the way it already prints the measured model next to the drafted one.
* **R5 — a check that cannot run cannot pass.** For `tool_call`, if arm B's captured generations
  contain no parseable tool call, the functional check is `FUNCTIONAL_VACUOUS` and the group's
  verdict is `UNINTERPRETABLE` (the paper's 15/15 vacuous receipt), and R3b applies to that verdict.

## 8. Open items this amendment opens (and does not close)

1. **A-1 tokenizer.** The token length of a corpus is estimated (`chars/3.0827`); the exact count
   needs the package tokenizer. Every depth gate in the battery is a token count, so an
   off-by-N here moves cell boundaries — the same class of defect as the draft's §8 item 3.
2. **A-2 tool-call corpus at depth.** The constructed set holds ~1,099 tokens, so `tool_call` is
   measurable only at L2.1 (102) today; at 4,090+ there is no tool-call corpus in this repo, so the
   group is registered `BLOCKED_CORPUS` for L2.2–L2.6 (see §5). Closing it means importing a real
   trace corpus (the paper's is glaive-function-calling-v2-derived and it says so itself: "real
   agent traces interleave tool results, errors and accumulated state, are longer and more
   heterogeneous") and pinning its sha. Until then the per-input dimension is only *fully*
   satisfiable on L2.1 — which is also the cheapest cell (§7 order of operations already says run
   L2.1 first).
3. **A-3 other input classes.** code / multilingual / reasoning-traces corpora, as the paper's grid
   has them. Not added here because an unhashed dataset slice cannot be registered.
4. **A-4 behaviour-side metric.** The paper shows perplexity alone mis-rates 16/25 safe cells; the
   `tool_call_json_validity` metric registered in §6 is the minimum viable version and inherits the
   paper's own caveat ("a usable functional gate needs generations long enough to close the object"
   — their 48-token generations were all invalid *uncompressed*). Closing it properly means
   scoring generations long enough to contain a complete call, which the L2 capture path (K=16,
   `max_new_tokens` 64) can do but the draft never asked for.

## 9. Not folded in, with the numbers kept on record

| paper mechanism | why it is not part of L2 |
|---|---|
| κ calibration (`ΔPPL = r/κ`, per-model κ 2.93–13.0, deployed 2.684) | it prices *a policy choice per input*; L2 scores one fixed candidate, so there is no gate to calibrate. Reusable when an L4 "which quantisation for this deployment" lane exists. |
| the graded ladder `rung(r,q)` with `m = (1,2,5,∞)` | the paper's own negative result: "a graded ladder adds at most 0.02x", "at the tightest budget it gives up two cells (66/75 against 68/75) for +0.01×"; "We recommend the binary calibrated gate." |
| probe truncation / early-exit brackets (54.1 % of a full probe; 2048 tokens reproduce 36/36) | it is a cost lever for *serving*; here the L2 run itself produces the logits being scored. Relevant later if a per-input gate is ever added to the deployed service. |
| per-input **decision** (compress or floor per request) | out of scope for an equivalence battery. |

## 10. Commands (updated window)

```
cd tools/c2/refbase-20261215/w8c-l2-harness
python3 l2battery.py --selftest                       # must stay PASS (79 checks)
python3 l2battery.py --check-cells                    # now also checks amendment_sha256
python3 l2battery.py --groups                         # the §4 registry + §5 derived matrix
python3 l2battery.py --groups --markdown              # just the §5 table (what §5 pastes)
python3 l2battery.py --cell L2.1 --dry-run            # both groups, per-group report
python3 l2battery.py --cell L2.1 --group tool_call --dry-run
python3 l2battery.py --all --plan                     # per-cell cost with the group multiplier
python3 l2battery.py --cell L2.1 --execute --url http://HOST:PORT --arm A
python3 l2battery.py --cell L2.1 --execute --url http://HOST:PORT --arm B \
    --tool-call-audit captured_tool_calls.json        # R5 needs the text, not only a sha
python3 l2battery.py --cell L2.1 --execute --url http://HOST:PORT --arm B \
    --logits-by-group groups.json                     # {group: {ref, cand}} per-group captures
python3 l2battery.py --write-cells                    # regenerate cells.json after editing §4/§6
```

---

## Friction

*Unclear directions*
* The task said "prompt groups = (plain QA)" while the corpus this repo actually owns at depth is
  prose (`kl-entropy.txt`), and the paper's plain strata are prose as well. Registered as
  `plain_qa` with the built QA set at short depths plus the pinned prose at long depths, and
  A-1/A-3 record what that costs in precision.

*Surprising defaults*
* `cells.json` was derivable from the draft only; a second registration file needs a second field
  (`amendment_sha256`) or it is invisible to `--check-cells`. Added rather than assumed.
* Replicate counts were per cell. Moving to per-group changes what a full cell costs (R4) with no
  way to keep both readings except by printing both, which is what the cost section already does
  for the measured-vs-drafted pair.

*Missing tooling*
* No tokenizer accessor in this repo: token counts are estimated from a byte/token pair measured on
  one corpus (A-1). Every depth gate is a token count.
* No tool-call corpus at ≥4,090 tokens to attach to the deep cells (A-2), so the per-input
  dimension is only fully satisfiable on L2.1 today.
* The paper itself ships no public artefacts ("The harness, the experiment scripts and the complete
  per-cell logs are available from the authors on request"), so the methodology had to be read out
  of the HTML rather than checked against a repo.
