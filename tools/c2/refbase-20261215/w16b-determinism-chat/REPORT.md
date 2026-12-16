# W16-B — chat-path state machine, program-only options, and the receipts that would decide determinism

Lane `tools/c2/refbase-20261215/w16b-determinism-chat/` · 2026-12-16 · no card, no service touched.
Every host claim is from `/home/user/projects/inkling/reference/hrx-system` (checkout
`17.11.7688725750-1`); the casper binary is `17.11.7718286333-1`. **The trace is of the source tree, not the deployed binary** — the receipts in §3 exist because of that gap.

**Asked**: does the chat path (4×33K prefill, prefix cache, production deck) produce records with
`diff_slot != 0` / `start != fork`, and is W11-A/W14-B `cov` the right fix for chat? Are program-only options viable? Design the minimum receipt window that decides it.

**Did**: traced the chat state machine in hrx-system — `model.c` (record exposure :1148-1153, plan
:1263-1441), `state.c` (trim :59-62, reservation apply :1195-1215, grow/fork :916-1015), `service.c` (prefix capture :640-669), `control.c` (binding branches :131/:244/:258-272), `epoch.c`, `request_admission.c`, `reservation.c`; cross-checked deployed program `534f6e73…` (sha256 `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`), `control.loom` `ebe653e0…`, records W7-D/W8-B/W11-A/W12-B/W14-B/W15-A/W15-B. Hash read-backs: patched W11-A `ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b`; tap llm `529a9fb580c9d86d9e48f8f3c5236e71fd53e024b88e88d8f0069a6006431b01`; tap control `f54a14dfb022b7bbc9136f734ef0651215e9db79c775a607d1cb941dc3f0a3fb`.

## 1. The chat state machine (Q1)

**Publish is atomic with every fork; the fork word is the step's start.** Records `[i, read_origin, origin, row->position]` publish for dirty rows at submit (`model.c:1148-1153`). COW happens at three moments, each published the same step: (a) reservation fork of a new row (`state.c:1195-1215`); (b) **mid-prefill pin** — the capture loop (`service.c:640-669`; phase PREFILL ∧ retained==origin ∧ count ≥ block_size) submits the row's slot to the prefix cache (capacity 2, `prod-deck.json`); the checkpoint holds the slot, so the row's next grow COWs it (`state.c:916-1015` fork_recurrent) and republishes (contract comment `state.c:1208`); (c) checkpoint restore (cold COW, fork = checkpoint position = start). **But `row_trim` releases the anchor without republishing** (`model.c:1691` → `state.c:59-62`: no dirty → no exposure). Per one 33,390-token request (chunk 4096 → 9 spans, single session, no eviction):

| epoch | pin/COW | record after publish | span |
|---|---|---|---|
| 1 | fresh | `[r,S1,S1,0]` | start=0=fork, diff_slot=0 |
| 2 | COW (pin@4096) | `[r,S1,S2,4096]` | **start=fork**, diff_slot=1, len 4096 |
| 3 | — | stale `[r,S1,S2,4096]` | **start≠fork**, diff_slot=1 (stale) |
| 4 | COW (pin@12288) | `[r,S2,S3,12288]` | start=fork, diff_slot=1, len 4096 |
| 5-9, decode | — | stale | **start≠fork**, diff_slot=1 (stale) |

So on chat **`start != fork` occurs on 6/9 prefill spans and every decode span; `diff_slot` is sticky-true from epoch 2 on** (records change only at publishes; trim never republishes). Under 4-session contention (capacity 2) eviction makes pin timing schedule-dependent — the COW timeline varies across restarts, though each step stays correct under the traced semantics. **The fork gate (length < 1024) has no trigger surface on the production chat path**: COW spans are 4096 ≥ 1024; non-COW spans have `at_fork` false. It fires only if a pin lands immediately before the final 622-token chunk or first decode step — schedule-dependent. (W15-A's sequence receipts `diff_slot 0/207` were the no-trigger limit; W15-A's *chat* rounds ran `prefill_capacity 512` — `deploy-w15a-kl.json` read-back — where COW spans are 512 < 1024 and the gate *would* fire. The two chat regimes have opposite gate behavior.)

**Is `cov` the right fix for chat? Per the source: no — a prediction the receipts must test.** `cov` witnesses "the host rotated/invalidated at this step" (W11-A `CONTRACT-RECORDS2.md`; W14-B patch `w14b-cov-rebuild/w14b-cov-host.patch`). The traced host *already* publishes the fork word atomically with every COW, so `at_fork` is an exact witness and `cov` adds nothing — a chat NO-OP like the sequence NO-OP. `cov` helps **only if the deployed binary violates the traced invariant**. Also: any gate relaxation including `diff_slot` without `at_fork`/`covers` (ungated (b), W8-B SOUNDNESS §3 Model F) fires on every decode step with a **stale, possibly recycled** `[0]` under sticky `diff_slot` — an active regression, not a fix.

## 2. Program-only options (Q2)

**Always-writer on ambiguous steps**: shipped behavior (`at_fork` false → writer); per the trace the writer is correct there — no-op. **Always-copy / ungated (b)**: refuted — W8-B SOUNDNESS §3 Model F: sticky `diff_slot` makes it re-copy the stale parent ring over accumulated writer state every step. **Widen gate (W11-A (b') `at_fork | covers`)**: `covers` never fires on today's host (host never writes `[2]`) → ≡ legacy; program-side cov stores make `covers ≡ at_fork` → still ≡ legacy. **Derive coverage from `[0]/[1]/[3]`**: not derivable — W14-B Q1: no timestamp, rotation between publishes undecidable (W7-D: "a legal, plausible, wrong state"); `[0]` is additionally untrusted outside a publish step because trim releases without republishing. **Program-side fixable: the H-B class.** The deployed base still has the relaxed-atomic fallback-list builder (`:17979/:17991`; W11-A census); W11-A's dense-list port (`casper-deployed.w11a-det.loom`, sha above) removes it IR-provable. H-B is schedule-dependent and shared by all four same-lineage programs — consistent with W6-B's program-invariance observation; whether it *is* the mechanism is unproven (W6-B: value-neutral audit; W7-D: the count case is the counter). **Verdict: no program-only change closes the H-A record-protocol class on chat** (consistent with W14-B). Sound program-side moves: dense list (c); cov stores as detector/audit only.

## 3. Receipt design (Q3)

**Can the W15-B tap coexist with chat? It can run, but not be read.** The tap's dump kernel is
path-agnostic and its llm base *is* the deployed base, so it installs and runs in a chat service — but readback rides `@capture_epoch` residuals, bound **only in ENCODE mode** (`control.c:244-250` binds only `step` when GENERATE; `:258-272` binds `capture_epoch`+`prepare_request` otherwise; W15-A read via `/v1/sequences` SSE). Host telemetry is no substitute: `loom_serve_text_observe` carries phase/pool counts only (`service_owner.c:43`); response `cached_tokens` marks request-start hits, not mid-prefill pins. Standalone replay of the host C is circular. A chat-readable tap needs a service.loom readback patch — a separate build, not the minimum window.

**Minimum window — two arms on casper GPU 1** (AGENTS §1 conditions; stop/serve/measure/restore/verify):

- **Arm A — production-deck prefix-cache ablation (zero program change; decides mechanism locality).** Production deck (`prefix_cache_capacity 2`, `draft_depth 2`, prefill 4096) vs the same deck with `prefix_cache_capacity 0` (definition-field drop-in; SDK auto-cap `iree_min(2,…)` bypassed by the explicit field — `prod-deck.json` notes). W15-A fingerprint gate (32 rounds × 4 sessions × 256 tokens at 33K, temp 0 seed 7, `w15a_ha.py`) + depth scan (4090/4096/4097/4100, 8183/15990/33390) on both arms. **Acceptance**: (i) cap=2 reproduces the defect (≥ W15-A's 14-fingerprint / 5.9% level) else the deck delta invalidates comparison; (ii) cap=0 clean (agreement → 100%/32) ⇒ pin/COW path causally implicated; (iii) cap=0 still diverges ⇒ slot/record path exonerated — defect is paged-KV/H-B/drafter-side. Both outcomes are verdicts. Cost ≈ 2×32 rounds (33K ≈ 106 s per `apu-test-tiers-20261206/NOTES.md` tier scaling; casper differs — measure the first round). The defect reproduces at draft0 (W15-A) and draft2-acceptance-0 (facts), so the drafter is excluded as necessary cause; cap=0 touches numerics only via the COW path.
- **Arm B — records on the one COW shape the sequence service can produce (checkpoint restore ≡ cold COW).** W15-B tap on the sequence service: publish prefix to P, detach→checkpoint, restore-continue with a short (<1024) and a long (≥1024) span, dump records per span. **Acceptance**: restore-continue span shows `diff_slot ≠ 0 ∧ start == fork` (deployed binary publishes the fork word atomically with COW — closes W12-B's host-first/fork-first question on the binary); following in-place spans show stale fork word ∧ writer = row's own slot. **Gap**: mid-prefill pin COW needs the chat service, which has no readback channel; Arm A closes that gap by logic, not by records.
- **Optional Arm C — tap/chat inertness parity**: W15-B tap on a chat scratch package, one round; acceptance = service comes up, completions bit-identical to production on the same rounds (dump kernel fires, behaviorally inert). De-risks a future chat-readable tap build; yields no records.

**What decides the cov question**: Arm A(ii) + Arm B consistent records ⇒ `cov` is the wrong fix (records already consistent; defect is in COW-step computation or paged KV) — next receipt is an L1 fixture of `@g_gdn_slots`/fork-copy at the COW record shape. Arm A(iii) ⇒ `cov` doubly wrong.

## 4. Could not determine

Whether the deployed binary (`17.11.7718286333-1`) matches the traced source (`17.11.7688725750-1`) — no matching source here; §1 is `unsupported` as to the binary, `tested` only as to source. The exact pin timeline under 4-session contention (schedule-dependent by construction; Arm A measures it behaviorally). Whether a chat-readable tap channel is worth building (service.loom endpoint surface; kl-patch-seq.py's service/model hunks show the sequence ABI was added that way — larger than this window needs).

## Friction

Unclear directions: the task's premise ("is cov the right fix for chat") presumes chat records diverge
from the traced invariant; the trace says they should not, so the honest answer is "cov is a NO-OP on chat unless the receipt shows the binary violates the invariant" — flagged, not silently accepted.
Surprising defaults: W15-A's chat rounds ran `prefill_capacity 512` (gate fires on COW spans) while
production runs 4096 (gate never fires) — opposite gate behavior between the two chat regimes, and no record distinguishes them.
Missing tooling: no GENERATE-mode device→host readback channel exists at all; every record-level
receipt on the chat path is blocked on building one.
