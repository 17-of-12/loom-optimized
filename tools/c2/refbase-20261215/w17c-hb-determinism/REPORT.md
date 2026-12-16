# W17-C report — H-B candidate patch (built, parity-checked) + pre-registered cache-capacity ablation

Lane W17-C (implement-qwen4), 2026-12-16. No card, no service touched; everything below is venus-side.
No git commit (controller commits). Lane dir: `tools/c2/refbase-20261215/w17c-hb-determinism/`.

## 1. H-B analysis (semantics with citations)

**Definition (W7-D REPORT.md §2, :253, verbatim):** "H-B (secondary, and it is the one the program
can actually fix by itself). Indirect dispatch makes a *launch size* a memory read, and the value
read is produced by relaxed atomics."

**The relaxed-atomic builder** is `g_attention_fallback_list` (deployed base def at `:17876`;
line numbers identical in stock 113c95b7 and in 534f6e73 — the file grew *below* this point,
83,583 → 84,701 lines). It compacts two lists — short-run tokens and block-start tokens — by
stealing slots with two workgroup-relaxed atomic RMWs:

```
:17979  %slot32  = view.atomic.rmw<addi> %c1_i32, %scratch_view[%c256_slot] {ordering = relaxed, scope = workgroup} : i32, view<260xi32> -> i32
:17991  %pslot32 = view.atomic.rmw<addi> %c1_i32, %scratch_view[%c258_slot] {ordering = relaxed, scope = workgroup} : i32, view<260xi32> -> i32
:18005  view.store %fallbacks, %count_view[0] : i32, view<1xi32>
```

so the ENTRY ORDER of both lists is a function of atomic arrival order. `count[0]` is then read
back as the **grid size** of three consumer kernels at 192 launch sites
(`kernel.launch @g16_ink_attn_{split_listed ×16, split_listed_swa ×80, combine_listed ×96}
[%fallback_count](...) : [buffer](...)` — census on the base: 192 `[%fallback_count]` launches,
192 ` : [buffer](` lines, all of them these sites). W7-D's point (§2): W6-B's value-neutrality of
list *contents* does not cover "the count itself is stale or the entries it counts are not yet
visible: a short count silently launches fewer workgroups, and the tokens whose partials are never
written leave stale `%po`/`%pm`/`%pl` partials that the combine kernel then consumes without any
way to tell 'not computed' from 'computed'".

**What "dense-list port" means (W11-A's (c), itself verbatim from W8-B):** delete the atomics;
make the list dense — `list[t] = token+1` if token t is listed else `0`, every position written
once by its owner lane — and change the consumer launch dimension from the buffer-derived
`[%fallback_count]` to the token index expression `[%t]` with an early exit on empty entries.
Then `list[]`/`count[0]` are functions of the packets alone: no schedule dependence, no
memory-read launch size. W8-B SOUNDNESS.md:6: "(c) removes H-B unconditionally (IR-provable,
done)"; W8-B REPORT.md:57: "both relaxed atomics gone, the list is a pure function of the packets".

**Why H-B is the candidate here and what is unproven:** W16-B REPORT.md:31 — "Program-only fixable:
the H-B class. The deployed base still has the relaxed-atomic fallback-list builder (`:17979/
:17991`; W11-A census); W11-A's dense-list port removes it IR-provable. H-B is schedule-dependent
and shared by all four same-lineage programs — consistent with W6-B's program-invariance
observation; **whether it *is* the mechanism is unproven** (W6-B: value-neutral audit; W7-D: the
count case is the counter)." W16-B also rules out the cov class for chat (traced host publishes
the fork word atomically with every COW; cov would be a chat no-op) — so the H-B candidate is the
only program-side lever left, and this lane prices it rather than claims it.

## 2. Patch + compile (what was built, what passed)

`bin/mkw17c.py` — fail-closed scripted patch on the **pristine deployed base 534f6e73**
(`../w8a-combined/build/casper-deployed.w8a-combined.loom`, sha256+md5 pinned; stated base as the
task requires). (c) code taken byte-identically from `w11a-determinism-a/mkw11a.py` §(c) (itself
the verbatim W8-B port; only comment labels moved). W11-A's (a) records[2]/cov and (b') fork-gate
blocks are **not** ported — the artifact isolates H-B: post-asserts check records[2] census == 0
and that `@g_gdn_slots` / `g_ink_swa_fork_copy_all` are byte-unchanged vs base. Four edited
blocks: the builder + the three consumers; plus the 192 launch-site re-annotations in the command
band (`@llm_advance`/`@llm_verify`, not compile roots but typechecked by every root-scoped compile).

Artifact pins (read-back):

```
0a080d3553e0f6b83c1c6e160c80e9f60659b3bb2397d4b0a550c939a02e369c  casper-deployed.w17c-hb.loom
b51fdadfe90ca57605b3f6693915488a4cf7b9ac9621d1a25cc7017e0de28c25  w17c-hb.patch   (round-trip verified: patch -p1 reproduces the artifact)
534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb  base (w8a-combined, unchanged)
```

Note: re-running `bin/mkw17c.py` deterministically regenerates the artifact and patch and rewrites
`artifacts.sha256` as the 4-entry subset (base / artifact / patch / patcher — mkw11a convention);
the full list (also `build/` outputs, PLAN.md, REPORT.md) is the window-time record, and the four
subset hashes are unchanged by it.

Post-patch census on the artifact: `[%fallback_count]` 0 (was 192), `[%t]` launches 192,
`view.atomic.rmw` 2 — both the out-of-scope `g_moe_bucket` scatter atomics (`:43522/:43585`, left
per W8-B/W6-B C2); the builder's two relaxed atomics are gone.

**166-root gfx1201 parity** (`bin/compile-all.sh` + `bin/parity.py`, SDK 0.3.0 loom-compile,
w14b/w14c pattern; output `build/parity.txt`):

```
roots 166  compiled-both 137  pre-existing-parity 29
affected set 4 = the 4 edited kernels (no func.def edited, so no transitive callers)
changed 4  derived_but_identical 0  no .hsaco (both-fail) 0
extra (outside affected set) 0
PARITY: OK
```

The 29 both-fail roots (FAILED_PRECONDITION) are the **same set** as W14-B's sweep (verified
against `w14b-cov-rebuild/build/root_outcomes.json`: `same set: True`, compiled-both 137 on both).
Rules enforced: equal exit codes per root; status parity on both-fail; `invalid_ir_op_count == 0`;
byte-parity in both directions (only the 4 affected roots differ — rule 4a; every edited kernel
that compiles MUST differ — rule 4b, all 4 do); artifact pin re-checked against
`artifacts.sha256`. The affected-set derivation is an independent recomputation in parity.py
(cross-checked against the recorded JSON), so patcher bookkeeping bugs cannot hide from it.

Metrics (`build/metrics_out.txt`; W11-A field sources): builder VGPR 13→16, SGPR 32→34,
LDS(scratch) 1040→2080 B, icount 526→803, **atomic 2→0**, occ 100%, spills 0 — the same numbers
W11-A measured for the identical (c) code, confirming the port is byte-faithful. Consumers:
`split_listed` icount 324→338, `combine_listed` 203→223 (identical to W11-A's deltas);
`split_listed_swa` 305→**317** here vs W11-A's 346 — explained, not a discrepancy: this kernel is
one of the 27 callers of `@g_gdn_slots` (verified by census on the base), so W11-A's artifact
carries its (a) inline cost (+29 icount, +2 SGPR) which W17-C deliberately does not. Its SGPR
stays 44 (base value) here, exactly the isolation the ablation needs.

**Equivalence status:** `proved_symbolic` (construction) — value-preserving by W8-B SOUNDNESS §4 /
W11-A's argument, verbatim port: listed-token SET unchanged (same predicates), per-token compute
untouched and token-indexed, active-workgroup launch set unchanged (one (slot|t, kh, sp) triple
per listed token, unlisted positions written on neither side), `count[0]`/`tiles[]` keep meaning
and writer, partial-tile list changes ORDER only for an order-independent consumer
(`g_attention_flash2_partial`, untouched). `tested` (compile level) — the sweep above. **Not
proved:** L1/L2 runtime equivalence; that H-B is the mechanism; that the patch fixes the observed
nondeterminism. The fingerprint gate is the receipt (PLAN.md §6).

## 3. Ablation pre-registration (`PLAN.md`, fixed before any round)

Window 1, casper GPU 1 only, production program unmodified for arms A/B/scan:

- **Arm A** — production deck `ab5de9d3…` as published (`prefix_cache_capacity 2`, draft_depth 2,
  prefill 4096): 32 fresh-restart rounds × 4 sessions × 256 tokens at ≈33,390 prompt tokens,
  T=0 seed 7, pinned prompts `9beebe04…`, driver `w6a_workload.py` + gate `fingerprint_gate.py`
  both verbatim (shas in PLAN.md §1). Positive control: expect FAIL.
- **Arm B** — same deck, `prefix_cache_capacity 0` drop-in: 32 rounds + one-sided cap-0 canary
  (warm-repeat probe; `cached_tokens > 0` ⇒ `CAP0_NOT_HONOURED` ⇒ INVALID).
- **Decision rule — script-computed** (`bin/ablation_decision.py`, selftest 7 cases PASS, exit
  codes mirror the gate): A FAIL ∧ B PASS ⇒ `LOCALIZES_TO_PREFIX_CACHE` (0); A FAIL ∧ B FAIL ⇒
  `ELSEWHERE` (1); A not FAIL ⇒ `INVALID` — deck delta invalidates comparison, W16-B acceptance
  (i) (2); either arm < 16 valid ⇒ `INVALID`, extend to 48 rounds (2). Binary by design;
  attenuation reported descriptively only. The unmodified gate must agree with the scorer per arm.
- **Depth scan** (descriptive, cannot override): 8,183 / 15,990 (task's 8K/16K), 8 rounds/arm,
  token-exact truncated prompts (±2, bounded search, pinned); droppable boundary probe
  4,090/4,096/4,097/4,100 per W16-B's list.
- **H-B fingerprint comparison**: baseline vs `0a080d35…` artifact, cap-2 deck, 32 rounds + 3+3
  S1 short-context no-regression rounds (identical fingerprints required or stop). Clean patched
  arm ⇒ H-B strongly implicated ⇒ replication window before any claim.
- **Why W15-A's rounds differed (recorded, task item 2):** W15-A's 14-fingerprint baseline ran on
  the **draft0** deck `50b7453c…` (draft_depth 0), not the production deck — and W16-B's
  "prefill_capacity 512" citation for those rounds points at `deploy-w15a-kl.json`, which is the
  *sequence-service* KL deck (`kind: sequence`, prefill 512), not the chat deck the rounds ran on
  (window.sh `arm-prod` starts `deploy-fp8-4x192k-big.draft0.json`). The draft0 chat deck's
  `prefill_capacity` is unrecorded in this refbase. So the baseline is a lower bound, not an
  equality; window preflight reads the draft0 deck's fields back and corrects the table with the
  read-back (PLAN.md §2). "Salted" resolved too: W11-A's prose says "salted prompt set", both its
  control and W15-A's ran the fixed pinned set; this window keeps the fixed set for comparability.
- **Receipt B (checkpoint-restore ≡ cold-COW tap)** pre-registered as window 2 with go/no-go and
  an explicit scope limit: the W15-B tap (`529a9fb5…` etc., never run on a card) validates record
  publication on the **sequence** path; W15-A's sequence receipts show no reuse there
  (`diff_slot 0/207`), so it cannot substitute for the chat ablation and vice versa (W16-B's own
  gap statement). Feasible, scheduled separately.
- Budget: 134 rounds ≈ 1.6-4 h; round-1 timing gate (> 320 s ⇒ stop); restore obligations
  (deck before program swap; six-file pin verification; W15-A restore pattern); records committed
  before any citing document (AGENTS.md §3).

## 4. What remains unproven (honest statement)

- H-B as the defect mechanism: **unsupported** (W16-B:31; W7-D: the count case is the counter).
  The patch removes the class IR-provably; whether removing it changes the fingerprint repertoire
  is the window-1 H-B arm's question — `not_attempted` here (no card).
- The ablation outcome: `not_attempted`. Both verdicts are pre-registered; neither is claimed.
- L1/L2 runtime equivalence of the patched artifact: `not_attempted` (no card, no service).
- Whether the deployed binary honours the traced publication invariant (source 17.11.7688725750-1
  vs deployed 17.11.7718286333-1): open until receipt B runs.
- The draft0 deck's `prefill_capacity`: `not_determined` here (file lives on casper; read-back is
  a window-preflight item).

## Friction

**Unclear directions:**
- W16-B's "W15-A chat rounds ran prefill_capacity 512" cites `deploy-w15a-kl.json` (sequence KL
  deck) — the chat fingerprint rounds ran `deploy-fp8-4x192k-big.draft0.json` whose prefill field
  is unrecorded in the refbase. I could not resolve which is right without reading a casper file;
  PLAN.md §2 makes the read-back a preflight item instead of guessing.
- The task's acceptance list arrived truncated in my briefing; I reconstructed it from the lane's
  own task record (session recall) and the W16-B receipts list. If the truncation hid an
  acceptance item beyond "H-B semantics / parity / pre-registered window / honest unproven", it
  is not covered.

**Surprising defaults:**
- `mkw17c.py` (imported-style patchers in this lineage, e.g. mkw14b.py) guards `main()`; mkw11a.py
  does not. I followed mkw11a.py (linear script) and made parity.py self-contained with an
  independent re-derivation rather than importing — a checker that re-runs the patcher on import
  would be no checker.
- W11-A's own metrics table shows `split_listed_swa` 305→346; the identical (c) code compiles to
  317 here. The 29-instruction difference is W11-A's (a) inline in this kernel (one of 27
  `@g_gdn_slots` callers) — easy to misread as a port discrepancy if the call graph is not checked.

**Missing tooling:**
- No in-repo record of the draft0 chat deck's full fields (only its pin). Window preflight must
  read it back; until then every deck-comparison caveat has to be re-derived.
- `fingerprint_gate.py` has no depth-scan mode (its PROMPT_SHAPE gate invalidates <30k rounds);
  the scan needs the separate scorer I added (`ablation_decision.py --scan`), which is descriptive
  only by design.

## Pre-existing findings (max 5)

1. W16-B REPORT.md:25 attributes prefill_capacity 512 to W15-A's *chat* rounds via
   `deploy-w15a-kl.json` — that file is the sequence KL deck; the chat rounds' deck
   (`deploy-fp8-4x192k-big.draft0.json`, pin `50b7453c…`) has no recorded prefill field in this
   refbase. The fork-gate "opposite behaviour" argument (512 < 1024 vs 4096 ≥ 1024) rests on an
   unverified field for the chat side.
2. `g16_ink_attn_split_listed_swa` calls `@g_gdn_slots` (1 of 27 kernel callers) — any future
   builder/cov change to `@g_gdn_slots` silently changes this consumer's codegen; the W11-A vs
   W17-C icount delta (346 vs 317) is entirely that inline.
3. The two `g_moe_bucket` scatter atomics (`:43522/:43585` post-patch) are the only relaxed
   atomics left in the monolith after the H-B port; W6-B C2 found them value-neutral, W8-B left
   them — they are now the *only* H-B-class residue, worth one census line in any future port.
4. `w15b-prep` and `w8c-l2-harness/prompts/` remain untracked in git (W15-B friction 5, still
   true): receipt B's artifacts exist only as working-tree files until the controller commits.
5. W14-B's sweep and this lane's agree root-for-root on the 29 FAILED_PRECONDITION roots — the
   flash2/rms/concat/sconv/gemm family does not compile for gfx1201 on the deployed base at all;
   every future parity gate should keep comparing against that fixed set rather than re-deriving it.
