# PLAN.md — W17-C pre-registration: the cache-capacity ablation window (+ H-B fingerprint comparison)

Lane W17-C (implement-qwen4), 2026-12-16. Written card-free on venus; **no card window opened by
this lane**. This file is the pre-registration: it is fixed before any round runs, and the
controller executes it verbatim. Deviations are allowed only as recorded additions (number that
forced them), never as post-hoc rule changes (§10).

The window settles one mechanism-locality question and prices one candidate fix. It does **not**
prove H-B is the defect mechanism, and it does not prove the W17-C patch fixes the nondeterminism
(W16-B REPORT.md:31: "whether it *is* the mechanism is unproven").

---

## 0. The question, and the two verdicts

W16-B traced the chat-path state machine (REPORT.md:15-25): the host publishes records
`[i, read_origin, origin, row->position]` atomically with every COW (`model.c:1148-1153`), but
`row_trim` releases the anchor without republishing (`model.c:1691` → `state.c:59-62`); on chat,
`start != fork` on 6/9 prefill spans and every decode span, `diff_slot` sticky-true from epoch 2,
and under 4-session contention (capacity 2) eviction makes pin timing schedule-dependent — the COW
timeline varies across restarts. The mid-prefill pin submits the row's slot to the prefix cache
(`service.c:640-669`, capacity 2); the checkpoint holds the slot, the row's next grow COWs it
(`state.c:916-1015`) and republishes.

**Hypothesis under test (W16-B REPORT.md:40, Arm A):** the chat-path nondeterminism lives on the
prefix-cache pin/COW path. Ablation: production deck with `prefix_cache_capacity 2` (production,
path alive) vs the same deck with `prefix_cache_capacity 0` (no evictable endpoints retained ⇒ no
mid-prefill pin ⇒ no checkpoint ⇒ no cold-COW-after-pin ⇒ no `row_trim` anchor release). Zero
program change; both outcomes are verdicts:

- **LOCALIZES_TO_PREFIX_CACHE**: cap 2 diverges, cap 0 gives one fingerprint ⇒ the cap-2 pin/COW
  path is causally implicated. Next step: host-side fix lane (loom-serve `row_trim`
  republish / record protocol; W11-A REPORT "What still needs the card" item 4).
- **ELSEWHERE**: both diverge ⇒ the prefix-cache reuse path is exonerated; the defect is
  paged-KV / H-B / drafter-side (W16-B outcome (iii)). Next discriminator: the H-B fingerprint
  comparison (§6), already priced into this window.

Note what cap 0 does **not** assume: docs/RESULTS.md:80 records the observed behaviour "not serving
repeats" — the cache may never serve a cross-request repeat. The ablation does not need reuse
*hits*; it needs the pin/COW **state machine** to run (cap ≥ 1) or not (cap 0). Whether the pin
runs with capacity 0 is exactly what this window measures, on the deployed binary (source checkout
17.11.7688725750-1 vs deployed 17.11.7718286333-1 may differ — W16-B REPORT.md:11).

## 1. Fixed inputs (pins; read back every one at window preflight, fail closed)

| input | pin (sha256) | source |
|---|---|---|
| deployed program `llm.loom` (userspace copy) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | `w8a-combined/build/casper-deployed.w8a-combined.loom`; arms A/B use it **unmodified** |
| H-B candidate `casper-deployed.w17c-hb.loom` | `0a080d3553e0f6b83c1c6e160c80e9f60659b3bb2397d4b0a550c939a02e369c` | this lane; parity OK (build/parity.txt): 166 roots, 137 compiled-both, 29 pre-existing identical failures, exactly 4 changed roots (the edited kernels), 0 outside |
| H-B patch (round-trip verified) | `b51fdadfe90ca57605b3f6693915488a4cf7b9ac9621d1a25cc7017e0de28c25` | `w17c-hb.patch` |
| production deck | `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` | casper `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json`; fields read back by W9-A PLAN.md:18: `name inkling-4x192k-agent, draft_depth 2, context_capacity 196608, max_tokens 8192, prefix_cache_capacity 2, admission_overtakes 0` |
| prompts | `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` | `w10a-deploy/evidence/casper-work/prompts_base.json` (4 pairwise-distinct prompts, 197,430 chars each; server-side prompt_tokens ≈ 33,390; W15-A window.sh pins the same sha) |
| workload driver | `6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d` | `w9a-combined-proddeck/bin/w6a_workload.py`, used verbatim |
| fingerprint gate | `d433e6f736ef57a8ddef242db6f656c5a5866b27a8213282b4a702017aecaeef` | `w11a-determinism-a/bin/fingerprint_gate.py`, used verbatim |
| decision scorer | this lane `bin/ablation_decision.py` (selftest: 7 cases PASS) | rule §5 |
| S1 prompts | `c8d7752a64bf71ac0aed810ac6ba7b27f3ed1cfabf08701c15434992a4e2e665` | `w15a-gates-window/bin/s1-prompts.json` (4 prompts, short-context arm) |

Arm B deck drop-in: copy the production deck, set `definition.prefix_cache_capacity: 0`, nothing
else. W16-B REPORT.md:40: "definition-field drop-in; SDK auto-cap `iree_min(2,…)` bypassed by the
explicit field — `prod-deck.json` notes". The drop-in file is sha-pinned at window time and its
served fields are read back (§5 canary). If the served deck does not show `prefix_cache_capacity
0`, arm B is INVALID (named error `CAP0_NOT_HONOURED`), not silently reinterpreted.

Host: casper GPU 1 (`loom-serve-gfx12`, :8402) — the Inkling card. GPU 0 / `loom-serve-qwen35` /
`casper-gpu-api` are never touched (AGENTS.md §4; lean-kernel AGENTS.md §1). One `loom-serve` per
device: stop → serve → measure → restore → verify, serialized. strix-play is not involved.

## 2. Why W15-A's rounds were different (required record; task item 2)

W15-A's 32-round fingerprint control (REPORT.md:67, the 14-distinct-fingerprint FAIL baseline) ran
on a **different deck** than this window's arm A:

| | W15-A control | this window, arm A |
|---|---|---|
| deck file | `deploy-fp8-4x192k-big.draft0.json`, pin `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` | `deploy-inkling-4x192k-agent.json`, pin `ab5de9d3…` |
| draft_depth | 0 | 2 (production) |
| prefill_capacity | **not recorded in this refbase** (see below) | 4096 (W16-B REPORT.md:25) |
| program | unmodified production 534f6e73 (restored first) | unmodified production 534f6e73 |
| rounds / sessions / tokens | 32 / 4 / 256 new at ≈33,390 prompt tokens | identical |
| sampler | T=0, seed 7 | identical |
| prompts | `9beebe04…` | identical |

**The prefill_capacity discrepancy, recorded (task: "record why W15-A's rounds differed").**
W16-B REPORT.md:25 states "W15-A's *chat* rounds ran `prefill_capacity 512` — `deploy-w15a-kl.json`
read-back", and builds the fork-gate argument on it (COW spans 512 < 1024 ⇒ gate would fire,
opposite of the production deck's 4096 ≥ 1024). **That citation does not hold on the repo
evidence**: `deploy-w15a-kl.json` (w15a-gates-window/bin/) is the *sequence-service* KL deck
(`"kind": "sequence", "context_capacity": 8192, "prefill_capacity": 512`) used for W15-A's L2 KL
arm — not the deck its chat fingerprint rounds ran on (window.sh `arm-prod` starts
`prod-d0 /home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json`). The draft0 chat
deck's own `prefill_capacity` is **not recorded anywhere in this refbase** (W9-A read back only the
production deck's fields; docs/REPRODUCE.md:21 records `prefill_capacity=2048` for the
non-draft0 `deploy-fp8-4x192k-big.json`). Consequences, both fail-closed:

1. The W15-A baseline is a **lower bound** on the production defect level, not an equality —
   deck delta (draft0 vs draft2, unknown vs 4096 prefill) is unpriced. W16-B acceptance (i)
   already forces arm A to reproduce the defect (≥ W15-A's 14-fingerprint level) or the
   comparison is INVALID; this PLAN keeps that rule (§5).
2. Window preflight reads back the draft0 deck's fields from casper (read-only file read, no
   service interaction) and records them, so the next lane does not repeat the W16-B mis-citation.
   If the read-back contradicts this table, the table is corrected in the window record with the
   read-back pasted — never edited silently afterwards.

**"Salted" rounds, resolved.** W11-A REPORT.md:97 pre-registered a "pinned salted prompt set", but
both W11-A's positive control and W15-A's control ran the *fixed* `9beebe04…` prompt set for all
rounds (W15-A window.sh:252-256 — one `--prompts` file, per-round variation is the label `fp_$r`
and the cold restart only). The divergence mechanism under test is host state across restarts, not
prompt sampling; a per-round prompt salt would add a second varying input and break comparability
with the 14-fingerprint baseline. This window uses the fixed pinned set. Recorded as a deviation
of the W11-A prose from its own implementation, not of this PLAN from anything.

## 3. Window 1 layout (one card window, serialized)

Order (minimises program swaps; arms A/B/scan share the unmodified production program):

1. **Preflight** — pins of §1 read back on casper (program files, deck, prompts); draft0-deck field
   read-back (§2 item 2); `w6a_workload.py --selftest` and `fingerprint_gate.py` run once on venus
   copies; disk space and unit state checked; `pi-dispatch ./bin/status` drain checked (W15-B
   WINDOW-NOTES §2 item 3). Any pin mismatch ⇒ stop, named error.
2. **Arm A** — production deck as published (`prefix_cache_capacity 2`), production program.
   32 rounds, §4 protocol. Expect FAIL (≥2 fingerprints) — this is the positive control; a PASS
   here invalidates the window (§5).
3. **Arm B** — deck drop-in `prefix_cache_capacity 0` (program still unmodified). 32 rounds.
   One-sided canary after round 1 (§5).
4. **Restore deck** — production deck (pin `ab5de9d3…`) re-installed, pin-verified, before any
   program swap.
5. **Depth scan** — §5 (descriptive; can run interleaved with 2-3 if the controller prefers, but
   the verdict rule never consumes it).
6. **H-B arm** — program swap: `llm.loom` ← `casper-deployed.w17c-hb.loom` (pin-checked swap, the
   W15-A S1-B mechanic; the other five package files stay production), production deck (cap 2).
   32 rounds + 3 S1 no-regression rounds per program (§6).
7. **Restore** — §7.

Per-round protocol (identical for every round of every arm; this is W15-A's control protocol
verbatim, window.sh:248-257):

```
restart_unit                                  # cold restart: the defect is a fresh-restart state-assembly effect
registration_poll --model <arm model id> --timeout 840 --interval 3
w6a_workload.py fp_$r --model <arm model id> \
  --prompts prompts_base.json \
  --expect-sha 9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c \
  --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
  --out <arm-dir>/fp_$r.json
```

Validity is re-checked by the scorer exactly as `fingerprint_gate.py` does it: 4 rows, `tokens ==
256`, `prompt_tokens ∈ (30000, 34000)`, `cached_tokens == 0`, `cached_tokens_all_zero == true`.
The workload's own refusal gates (PREFIX_CACHE_REFUSED / SHAPE_REFUSED / TOKEN_COUNT_REFUSED) make
a contaminated round write no summary — a refused round is recorded as a refusal line and does not
count toward the 32.

## 4. Round budget and first-round gate

Measured anchors: W15-A fp control ≈ 27 min for 32 rounds + 6 S1 rounds (REPORT.md "Fingerprint
control" / "S1") ⇒ ≈ 43 s/round incl. restart+registration at 33K. W16-B's tier-scaled estimate is
106 s/round ("casper differs — measure the first round"). Pre-registered budget rule:

- Round 1 of arm A is timed. If wall > 3 × 106 s ≈ 320 s, **stop the window** (the host is not in
  the measured regime; report `timeout` with the number) rather than discovering it at round 32.
- Window-1 estimate: 64 main + 32 scan (primary depths) + 32 H-B + 6 S1 = 134 rounds ≈ 1.6-4 h
  at 43-106 s/round. Boundary-depth contingency (§5) adds up to 64 more; the controller may drop
  it pre-registered if the timed round-1 extrapolation exceeds 4 h.

## 5. Depth scan + decision rule (script-computed)

**Depth scan (descriptive only — cannot override the binary verdict).** Primary depths: 8,183 and
15,990 tokens (the task's 8K/16K; W11-A S2's exact numbers), 33,390 is covered by the main arms.
8 rounds per depth per arm (cap 2 and cap 0), same per-round protocol. Prompts: each of the four
pinned prompts truncated to a character offset whose server-side `prompt_tokens` lands within ±2 of
the target, found by bounded binary search against the usage readback during preflight (≤ 12 probes
per (depth, prompt); probes are 1-token T=0 completions; the resulting scan prompt files are
sha-pinned before any scan round). If ±2 is unreachable for a (depth, prompt), the achieved depth
is recorded and that depth is marked bracketing-only. The scan verdict is the per-depth
fingerprint count + modal agreement per arm, reported as a table; no verdict is computed from it.

**Boundary probe (secondary, droppable per §4):** depths 4,090 / 4,096 / 4,097 / 4,100 (W16-B's
list; straddles the production prefill_capacity 4096 boundary — W6-B measured 4,096 as first
stable depth, 33,390 as varying, W7-D REPORT.md:246-248), same 8-round protocol. Answers whether
cap 0 cleans single-span prompts too. Recorded either way.

**Decision rule — `bin/ablation_decision.py` (selftest 7 cases PASS; exit codes mirror
fingerprint_gate.py):**

| arm A (cap 2) gate | arm B (cap 0) gate | VERDICT | exit |
|---|---|---|---|
| FAIL (≥2 fingerprints) | PASS (1 fingerprint, ≥16 valid) | `LOCALIZES_TO_PREFIX_CACHE` | 0 |
| FAIL | FAIL | `ELSEWHERE` (prefix-cache path exonerated; paged-KV / H-B / drafter-side) | 1 |
| not FAIL | any | `INVALID` — defect does not reproduce on the production deck; W16-B acceptance (i): deck delta invalidates comparison; STOP, no mechanism claim | 2 |
| any | INCONCLUSIVE | `INVALID` — extend that arm to 48 rounds (pre-registered), re-score | 2 |

- The rule is **binary**. A partial attenuation (arm B ≥2 fingerprints but far higher modal
  agreement) is reported descriptively by the script (NOTE line) and supports no causal claim.
- **Cap-0 canary (one-sided, after arm B round 1):** one warm-repeat probe — same prompt twice in
  one service lifetime, no restart — expecting `cached_tokens == 0`. `cached_tokens > 0` ⇒ the
  explicit 0 was not honoured (SDK auto-cap) ⇒ arm B INVALID, named error `CAP0_NOT_HONOURED`,
  restore and stop. `cached_tokens == 0` is *ambiguous* (consistent with cap 0 honoured, and with
  cap 2 "not serving repeats", docs/RESULTS.md:80) and does not block; the deck read-back plus the
  fingerprint outcome are the evidence. Recorded as one-sided by design.
- The gate itself (`fingerprint_gate.py`) is run unmodified on each arm's round directory as an
  independent receipt (its verdict line must agree with the scorer's per-arm gate column; a
  disagreement stops the window — two scorers of the same rule must not disagree).

## 6. H-B fingerprint comparison (baseline 534f6e73 vs patched; task item 2)

The W17-C artifact (`0a080d35…`, §1) is the H-B candidate: W7-D fix (c) — dense-list port — alone
on the pristine deployed base, no cov/records change (mkw17c.py docstring; REPORT.md §"H-B
analysis"). What the fingerprint gate would test here:

- **Pre-registered expectation (from the equivalence argument):** the port is value-preserving
  (W8-B SOUNDNESS §4; W11-A REPORT), and W16-B holds that H-B is *unproven* as the mechanism. If
  H-B is not the mechanism, the patched arm reproduces the defect at baseline level (both FAIL,
  comparable repertoires) ⇒ the patch is exonerated as a determinism fix (it stays as an
  IR-provable schedule-independence hardening: builder relaxed-atomics census 2→0, `[%fallback_count]`
  census 192→0, verified on the artifact).
- **Strong-implication outcome:** patched arm PASS (1 fingerprint over ≥16 valid) while baseline
  arm A FAILs ⇒ H-B is strongly implicated as the mechanism. This would be a major result and
  **requires a replication window** (second window, same protocol, fresh restarts) before any
  claim is written — a single clean arm is `tested`, not `proved`.
- S1 no-regression (W15-A S1 pattern): 3 rounds per program (production, patched), short context
  (`s1-prompts.json` `c8d7752a…`, pmin 1 pmax 1024, max_new 64, nsess 4, T=0 seed 7, cold restart
  per round). Acceptance: all 6 rounds × 4 sessions produce identical per-session content+reason
  fingerprints across the two programs (W15-A S1 measured `4a06f06d…` etc. — the fingerprints are
  prompt-determined, so they must match exactly). A mismatch stops the window: the patch regressed
  short-context behaviour.
- The H-B arm runs on the **cap-2 production deck** in both directions of the comparison basis:
  if §5 already returned LOCALIZES, the H-B arm still runs (it prices the candidate on the surface
  where the defect lives); if §5 returned ELSEWHERE, it is the pre-registered next discriminator.

## 7. Receipt B — checkpoint-restore ≡ cold-COW sequence tap (window 2, pre-registered separately)

W16-B REPORT.md:41 Arm B: W15-B tap on the sequence service — publish prefix to P, detach →
checkpoint, restore-continue with a short (<1024) and a long (≥1024) span, dump records per span.
Acceptance: the restore-continue span shows `diff_slot ≠ 0 ∧ start == fork` (the deployed binary
publishes the fork word atomically with COW — closes W12-B's host-first/fork-first question **on
the binary**); following in-place spans show stale fork word ∧ writer = row's own slot.

**Feasibility assessment (this lane, card-free):**

- Tooling exists and is pinned: `w15b-prep/work/{llm,storage,prepare,control}.origins-tap.loom`
  (`529a9fb5…`, `13aa0656…`, `e4d7e9b5…`, `f54a14df…`; WINDOW-NOTES.md §1), patcher
  `bin/patch_origins_tap.py` (sha-checks all four bases, `--check` re-proves a copy),
  `bin/trap52_check.py`. **Nothing has ever run on a card** (W15-B friction: "nothing about this
  package has ever run on the card").
- The tap reads W11-A's R1/R2/R3 back **from the device** per span (origin row
  `[magic, span, row, start, read, write, cov, fork]` at `llm.origins_tap_tail + span*64`), and
  changes no existing kernel body (`g_ink_copy_buf`/`g_ink_moe_topk` compile byte-identically).
- **Scope limit, stated plainly:** this is the *sequence* service. W15-A's sequence receipts
  (`diff_slot 0/207`, no rotation; B's continuation publish `fork: 0, at_fork: false`) show the
  sequence path did not exercise cross-request reuse — so this receipt validates record
  publication on the deployed binary for the sequence traffic shape (append, detach/checkpoint,
  restore-continue), **not** the chat pin/COW timeline. W16-B's own gap statement: "mid-prefill
  pin COW needs the chat service, which has no readback channel; Arm A closes that gap by logic,
  not by records" (REPORT.md:41). Receipt B therefore cannot substitute for the ablation, and the
  ablation cannot substitute for it: B checks the binary's publication contract, A checks the
  chat-path locality.
- Go/no-go for window 2 (any failure ⇒ `not_attempted` with the named reason): (1) the four
  deployed pins re-verified (`patch_origins_tap.py --check`), (2) `trap52_check.py` passes on the
  copy to be installed, (3) the `service.loom`/`model.json` gap is closed — driver runs
  `kl-patch-seq.py`'s service/model hunks or proves the deployed `service.loom` already declares
  `@prepare_request` (WINDOW-NOTES §2 item 2), (4) one `loom-serve` per device, production stopped.

Optional receipt C (tap/chat inertness parity, W16-B REPORT.md:42): one chat scratch round,
acceptance = service up + completions bit-identical to production; de-risks a future chat-readable
tap. Not scheduled by this lane; recorded so the next driver does not rediscover it.

## 8. Restore obligations (every arm, and at window end)

1. After arm B: production deck re-installed (pin `ab5de9d3…` verified by read-back), **before**
   any program swap. The cap-0 drop-in must not survive the window.
2. After the H-B arm: production `llm.loom` (`534f6e73…`) restored; all six package files
   pin-verified (the W15-A restore pattern, REPORT.md "Restore").
3. Window end (W15-A pattern, re-checked independently): `llm.loom` = PIN_LLM; all 6 package files
   at pin; drop-in dir exactly `10-variant.conf` + `20-stop-timeout.conf`; `/v1/models` =
   `[inkling-4x192k-agent]`; unit active; a real completion probe recorded
   (`restore-completion.json`, finish observed) plus an independent 64-token probe.
4. Records: every arm's round directory, verdicts, scans, pins and restore logs committed under
   `tools/c2/refbase-20261215/w17c-hb-determinism/records/` **before** any document cites them
   (AGENTS.md §3). A record in `/tmp` on a GPU host is one reboot from gone.

## 9. Friction carried into the window (from this lane's prep)

- The draft0-deck `prefill_capacity` is unrecorded in the refbase and W16-B's 512 citation points
  at the sequence KL deck (§2). Read it back; correct the table with the read-back.
- W15-A's restore check printed `head: ''` (reads `message.reasoning`; this build emits
  `message.reasoning_content`) — cosmetic; the window's restore check should not depend on it.
- `w15b-prep` and `w8c-l2-harness/prompts/` are untracked in git (W15-B friction 5): records must
  be committed by the controller before the window report cites them.

## 10. Pre-registration statement

This PLAN is fixed before any round runs. The decision rule (§5) is script-computed
(`bin/ablation_decision.py`, exit codes 0/1/2/3) and may not be edited after the first round of
arm A — a rule change after seeing outcomes invalidates the window. Round counts (32/32/8/8/3/3),
the deck drop-in, the canary, the INVALID conditions and the extension rule (48 rounds) are part
of the pre-registration. Any deviation actually taken in the window is recorded with the number
that forced it, in the window record, before the report is written.
