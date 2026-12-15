# W7-A (implement-qwen4) — gemv-fusion A/B REPLICATION, pooled-32 decision — REPORT (2026-12-15)

## What I was asked
Replicate W6-A's gemv-fusion A/B result on casper GPU 1: W6-A passed at exactly 12/16 (knife-edge) —
16 fresh adjacent pairs under the identical protocol, same equivalence gate re-run, combined
W6-A+W7-A = 32 pairs as the pre-registered decision statistic; restore + verify production.

## Plan
Pre-registered in `PLAN.md` **sha `5469ae0ce042a0c65b2a7b9822ebe8729711fd5dfc07596a75c18dc21c718f85`,
mtime 2026-12-15T16:42:37Z**, before any casper write (first casper contact: read-only state
read-back 16:37:34Z; first write: staging 16:42:4xZ; driver start 16:42:53Z). Same arms
(A `113c95b7…` pristine, B `3c56d474…` W4-B fused), same deck (draft0 `50b7453c…`, model id
**inkling-fp8-4x192k**), same workload (4×33,390-tok prompts `9beebe04…`, 256 tok, T=0 seed 7,
fresh restart per slot), harness reused from W6-A: `w6a_workload.py` `6b142a96…` and
`compare_gates.py` `13a98dbb…` **byte-identical**; `setup_casper.sh`/`run_window.sh` adapted
(no extension phase — this window IS the replication); new frozen decision engine
`analyze_pooled.py` (sha `a32e7bab…`, selftest 11/11 PASS; `--check-w6a` on W6-A's real evidence
reproduces its committed summary_stats exactly: median 0.9858428886, fav 12/16, drift 0.008002).

**Decision rule (frozen, PLAN §3):** per pair rT = decode_time_sum(B)/decode_time_sum(A); favour
B ⇔ rT<1. **PASS-CONFIRMED iff pooled-32 median(rT) ≤ 0.995 AND pooled count(rT<1) ≥ 24/32**;
else FAIL. The 24/32 bar is the rule frozen in W6-A PLAN §3 **before any pair data existed**
("decide on the pooled 32: … >= 24/32 (the same 3/4 proportion)"). The dispatch's example bar
22/32 is weaker and was written after W6-A's 12/16 was known; adopting it would be post-hoc
rule-weakening, so it is **context only** (PLAN §3; the analyzer reports both). Arithmetic stated
pre-data: with W6-A at 12/16, PASS-CONFIRMED requires W7-A ≥ 12/16.

Commands: scp `bin/` + prompts + arm-B loom (hashes re-read on card), `setup_casper.sh` (rc=0;
draft0 drop-in `bb3135a8…` = W6-A's D0 pin; page-fault baseline 87), `setsid run_window.sh`
detached. Window 16:42:53Z→17:19:26Z = **36.5 min**, **50 slots (16 gate + 34 timing), all rc=0,
zero refusals**; 180 session-rows, invariants hold (timing: pt=33390, cached=0, tokens=256, 0
violations; gate: pt=102). Evidence copied back under a 517-file sha256 manifest, `-c` rc=0.

## Equivalence gate — GATE_PASS (16:48:12Z; W6-A suite re-run fresh, per dispatch)
`evidence/equivalence_gate.json` **GATE_PASS**; analyzer re-check from embedded summaries passes
all four groups. G1a (t=4, 4 sess) / G1b (t=1) / G2a (t=2, fused-band lower edge) / G2b
(same-restart repeats; r2 confirmed no-restart) — all four runs byte-identical per session on
(text_sha256, tokens, prompt_tokens) within each group. **Cross-window forensics: W7-A's gate
session-0 shas equal W6-A's in all four groups** (`037660081999 83f7e599c130 …`; W6-A's equalled
W5-A's earlier the same day). Claim: content-equivalence **tested** at t=1/t=2/t=4, ~102-tok,
≤4 sessions, T=0 seed 7, on `3c56d474…` vs `113c95b7…`; logprob-level `unsupported` (service
computes no logprobs, W6-A PLAN §0). 33k full-text equality NOT a gate (W5-A EQUIV_UNSTABLE).

## Pairs — 16 fresh measured adjacent pairs (cycles 2..17; cycle 1 warm-up discarded)
```
  cyc  A_dsum_s  B_dsum_s    rT      rS    status     cyc  A_dsum_s  B_dsum_s    rT      rS    status
    2     25.26     24.14  0.9553  1.0467  ok          10     24.92     24.18  0.9703  1.0306  ok
    3     25.38     24.12  0.9506  1.0520  ok          11     24.89     24.67  0.9910  1.0091  ok
    4     24.78     24.49  0.9882  1.0119  ok          12     24.89     24.51  0.9847  1.0156  ok
    5     24.39     24.71  1.0132  0.9870  ok          13     24.62     24.98  1.0145  0.9856  ok
    6     24.73     24.93  1.0081  0.9919  ok          14     24.91     24.21  0.9719  1.0289  ok
    7     24.56     24.47  0.9961  1.0039  ok          15     24.90     24.88  0.9990  1.0010  ok
    8     25.40     24.80  0.9762  1.0245  ok          16     24.81     24.58  0.9908  1.0093  ok
    9     24.70     24.53  0.9931  1.0070  ok          17     24.92     24.42  0.9797  1.0208  ok
```
W7-A subset: **median(rT)=0.9895, count(rT<1)=13/16**, rT 0.9506–1.0145; rS agrees in direction on
all 16 (median 1.0106). Falsifiers: card_fault=[] (page faults 87→87, delta 0 every slot);
drift=0.0048<0.05. 33k text forensics (NOT a gate): A/B text differed on 16/16 pairs (W6-A: 14/16)
— same restart-nondeterminism attractor set, no patch signal. Per-round: ttft 31.04–31.16 s,
tok_s 40.1–42.3/slot; full table `evidence/PER-ROUND.tsv` (180 rows), raw records `evidence/runs/`.

## Combined decision — PASS_CONFIRMED (analyzer verbatim)
W6-A's 16 pairs recomputed from its committed raw records, bound to its `ANALYZER-OUTPUT.json`
(median 0.9858, 12/16 — fail-closed match within 1e-9); pooled with W7-A's 16.
`evidence/ANALYZER-POOLED-OUTPUT.json` sha `26038ff7…`:

```
FINAL VERDICT: PASS_CONFIRMED — pooled median(rT)=0.9876, count(rT<1)=25/32
(W6-A 12/16 + W7-A 13/16; P(X>=24|Bin(32,1/2))=0.0035) — bar met: median<=0.995
and >=24/32 favour B
```
Pooled median(rT)=0.98764 (1.24% faster decode), 25/32 favour B, range 0.9506–1.0145. The bar was
cleared on **both** thresholds: the frozen 24/32 (decision) and the dispatch example 22/32
(context; analyzer prints "under it the verdict would be PASS_CONFIRMED"). W7-A replicated at
13/16 — one pair better than W6-A; the knife-edge 12/16 was noise on a real effect. Scope:
end-to-end only, no kernel attribution (docs/45: no profiler sees a Loom dispatch); no campaign
number claimed (T=0 paired comparison); t=1 no-regression remains `not_attempted` PREREG-grade
(G1b descriptive n=2/arm: A 2.7705 s, B 2.8005 s, ratio 1.0108 — same direction as W6-A's 1.0147,
within noise, NOT excluded). Could not determine: whether 33k-depth end-to-end behaviour differs
at all (no instrument: restart nondeterminism); the cause of the 33k nondeterminism.

## Restore — verified three ways
In-driver `evidence/restore_receipt.json` (17:19:26Z) + independent venus read-back:
```
113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224  .../program/llm.loom
3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54  .../program/prepare.loom
7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302  .../10-variant.conf
ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed  .../deploy-inkling-4x192k-agent.json
active | inkling-4x192k-agent | no stray .new | page faults 87 (delta 0)
```
`lean-kernel/scripts/casper-serve-ready.sh` from venus: `READY: models=1 probe=READY` (rc 0 —
registration + model + one real completion). GPU 0 / qwen untouched; no `find /`; every ssh /
scp / request timeout-bounded; no git commit (per dispatch).

## Friction
Unclear directions: (1) dispatch example bar "≥ 22/32" vs W6-A PLAN §3's frozen pooled bar 24/32 —
kept 24/32 as decision (frozen pre-data; 22/32 post-hoc and weaker), reported 22/32 as context;
the verdict passes both, so the divergence is moot here but the rule is stated for the record.
(2) W6-A's "cycles 18..33" numbering assumed one continuous window; W7-A is an independent window
with its own warm-up — labelled w7a-c01..c17, pooled by pair position, same per-position parity (PLAN §6).
Surprising defaults: (1) `setsid … </dev/null &` still held the ssh session to its timeout
(exit 124) — W6-A's nohup friction recurred in milder form; harmless, driver verified running on
a fresh connection. (2) rocm-smi parsing still yields dirty multi-line mclk/temp strings in
gpu_state records (cosmetic; the gating page-fault count parses correctly).
Missing tooling: (1) any deep-context equivalence instrument — no logprobs, free-text sha
unenforceable at ≥8k (unchanged from W6-A; gate stays at ~102 tok). (2) per-dispatch timing for
this dispatch class — the gain cannot be kernel-attributed from a service window (docs/45).

## Pre-existing findings (max 5)
1. W6-A PLAN §3's pooled-32 context tail "P(X≥24|Bin(32,½))=0.1432" is wrong — exact 0.0035;
   0.1432 matches no Bin(32,½) tail near 24. Context-only; the bar (count threshold) stands. — w6a PLAN §3.
2. loom-serve computes no logprobs (`"logprobs":null` always; W6-A binary inspection) — blocks
   logprob-level equivalence and eval tooling; unchanged.
3. 33k T=0 restart nondeterminism persists across windows/days with the same attractor set
   (W7-A: A/B text differs 16/16 pairs; W6-A 14/16; within-arm flips ≥ cross-arm, W5-A) — cause
   unidentified; needs kernel-level buffer capture.
4. No enforceable t=1 no-regression instrument on this service — G1b n=2 descriptive only, now
   two windows (ratios 1.0147, 1.0108, both >1, both unresolvable at this n).
5. `dmesg` needs `sudo -n` for the page-fault gate; GPU-1 cumulative count stable at 87 across
   both windows (delta 0) — safe, but the gate depends on a root-privileged read.