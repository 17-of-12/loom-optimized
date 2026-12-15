# W6-A (implement-qwen4) — gemv-fusion A/B window v2 — REPORT (2026-12-15)

## What I was asked
A/B window on casper GPU 1 (`loom-serve-gfx12`): production A `113c95b7…` vs W4-B fused B
`3c56d474…`, after W5-A aborted at its 33k full-text gate (service nondeterministic at 33k T=0).
Pre-register a gate that CAN pass ((i) ~102-tok A==B byte-identical at t=1/t=4, fresh, ≥2 repeats;
(ii) an independent check not relying on 33k determinism; (iii) 33k full-text equality NOT a
gate), then 16 adjacent A/B pairs (4×33K prompts `9beebe04…`, 256 tok, T=0 seed 7, draft0 deck,
fresh restart per slot); decide per frozen rule; restore + verify.

## What I did
1. Read the floor (`lean-kernel/AGENTS.md`, `docs/45`), W5-A/W4-B/attnvar precedents; verified
   pins; reconstructed W5-A's gate prompts byte-identically (`short4` `c6115425…`, t1
   `388acf4c…` = W5-A evidence ✓). **PLAN.md mtime 15:03:42Z; first casper write 15:08:36Z.**
2. The logprob check-(ii) example is unavailable: the loom-serve binary holds only
   `"logprobs":null` — **the service computes no logprobs** (PLAN §0); check (ii) substituted
   pre-run (t=2 band + same-restart repeats). Built `bin/` + local tests: selftest PASS;
   analyzer on 10 synthetic paths (all branches + fail-closed) — fixed one real bug found.
3. Staged to casper, setup (pins verified on-card; draft0 drop-in `bb3135a8…` = W5-A recipe),
   ran `run_window.sh` detached 15:08:45Z→15:45:19Z (36.5 min). 50 slots (16 gate + 34 timing),
   **all rc=0, zero refusals**; 180 session-rows all cached=0, tokens=256.
4. Analyzer on casper + byte-identical local re-run (`diff` clean); restore verified in-driver
   and independently from venus. Evidence here (205 files; `driver.log` sha `b3a27534…` = casper).

## Plan (rule quoted)
Dispatch verbatim: **"PASS iff median(B)/median(A) <= 0.995 AND >=12/16 pairs favor B;
10-11 -> extend to 32; decide and report."** + **"metric aggregate as attnvar analyze"**.
PLAN §3 froze: decision metric **rT = decode_time_sum(B)/decode_time_sum(A)** ("≤0.995" is a
time ratio — W5-A/PREREG reading of the identical rule text); favor B = rT<1; secondary attnvar
aggregate **rS = agg_tok_s(B)/agg_tok_s(A)**. Extension iff median ≤0.995 AND count ∈ {10,11}.
Falsifiers: CARD_FAULT, DRIFT>0.05, UNDERPOWERED, gate failure. **33k cross-arm text diffs are
NOT a falsifier** (PLAN §1.5; W5-A EQUIV_UNSTABLE; arm A reproduced arm B's sess0 text).

## Equivalence gate — GATE_PASS (15:08:56–15:14:04Z; fresh restarts; draft0 deck)
`equivalence_gate.json` **GATE_PASS**; analyzer re-check `{'G1a': True, 'G1b': True, 'G2a': True,
'G2b': True}`. All runs ~102 prompt tokens, 256 completion tokens, cached=0.

| group | regime | runs | within-A | within-B | cross | text shas (12 ch) |
|---|---|---|---|---|---|---|
| G1a | t=4, 4 sess | g1a_a1/a2/b1/b2 | ✓ | ✓ | ✓ | all 4 runs `037660081999 83f7e599c130 5fdf2293a6a1 f3e57db63777` |
| G1b | t=1, 1 sess | g1b_a1/a2/b1/b2 | ✓ | ✓ | ✓ | all 4 `037660081999` |
| G2a | t=2, 2 sess (fused-band lower edge; W5-A left "argument, not measurement") | g2a_a1/a2/b1/b2 | ✓ | ✓ | ✓ | all 4 `037660081999 83f7e599c130` |
| G2b | same-restart repeats (r2 no restart) | g2b_a_r1/r2, g2b_b_r1/r2 | ✓ | ✓ | ✓ | identical to G1a per arm |

Gate shas equal W5-A's diag/t1_diag shas from earlier the same day (cross-window). Claim:
content-equivalence **tested** at t=1/t=2/t=4, ~102-tok, ≤4 sessions, T=0 seed 7; logprob-level
`unsupported`; t=3 only a transient in G1a's stagger.

## Pairs — 16 measured adjacent pairs (cycles 2..17; cycle 1 warm-up discarded)
```
  cyc  A_dsum_s  B_dsum_s    rT      A_agg   B_agg     rS    status  text_diff
    2     24.78     24.54  0.9906  164.68  166.25  1.0095  ok        True
    3     24.96     24.51  0.9817  163.44  166.49  1.0186  ok        False
    4     24.75     25.08  1.0135  164.85  162.66  0.9867  ok        True
    5     24.96     24.55  0.9834  163.46  166.22  1.0169  ok        False
    6     25.19     24.51  0.9730  161.94  166.43  1.0277  ok        True
    7     24.92     24.86  0.9977  163.75  164.14  1.0024  ok        True
    8     24.68     24.87  1.0077  165.33  164.07  0.9924  ok        True
    9     24.94     25.03  1.0034  163.57  163.01  0.9966  ok        True
   10     24.91     24.52  0.9842  163.76  166.38  1.0160  ok        True
   11     24.95     24.48  0.9809  163.50  166.69  1.0195  ok        True
   12     24.73     24.35  0.9846  165.00  167.58  1.0156  ok        True
   13     24.74     24.57  0.9932  164.90  166.04  1.0069  ok        True
   14     24.62     24.74  1.0048  165.71  164.93  0.9953  ok        True
   15     25.13     24.62  0.9799  162.36  165.70  1.0206  ok        True
   16     25.00     24.30  0.9720  163.17  167.88  1.0289  ok        True
   17     25.33     25.01  0.9871  161.05  163.17  1.0131  ok        True
```
**median(rT)=0.9858** (improvement 1.42 %); **count(rT<1)=12/16**; rT 0.9720–1.0135; rS agrees
in direction on all 16 (median 1.0144). Falsifiers: card_fault=[] (page faults 87→87, delta 0);
drift=0.0080<0.05. 33k text forensics (NOT a gate): A/B text differed on 14/16 pairs (3, 5
coincidentally matched), same attractor set as W5-A — restart nondeterminism, no patch signal.
Per-round: prompt_tokens=33390, cached=0, tokens=256, ttft 31.1 s, tok_s 40.3–42.0/slot;
full table `evidence/PER-ROUND.tsv` (180 rows).

## Decision
**FINAL VERDICT: PASS** — analyzer verbatim: `FINAL VERDICT: PASS — median(rT)=0.9858,
count(rT<1)=12/16 (P(X>=12|Bin(16,1/2))=0.0384) — bar met: median<=0.995 and 12/16 favour B`.
Extension trigger (driver): `not fired (STOP median(rT)=0.9858 fav=12/16)` — decided on 16.
Scope: (1) the count sits **exactly at the 12/16 minimum** — one pair fewer = EXTEND/FAIL; the
median clears with margin but the count is knife-edge (P=0.0384 not strong standalone); the 4
non-favouring pairs regress 0.34–1.35 %. (2) t=1 no-regression descriptive only (PLAN §3): G1b
median decode_s A=2.682 B=2.721, ratio 1.0147 (n=2/arm, no noise-floor estimate; fused kernel
inert at t=1 — plausibly clock/noise, NOT excluded); PREREG-grade t=1 block `not_attempted`.
(3) No campaign number claimed. (4) Per `docs/45`, external profilers cannot see a Loom dispatch
— the gain is not kernel-attributed from here.

## Restore (verified two ways)
`evidence/restore_receipt.json` (15:45:19Z) + independent venus read-back:
```
113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224  .../program/llm.loom
3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54  .../program/prepare.loom
7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302  .../10-variant.conf
ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed  .../deploy-inkling-4x192k-agent.json
active | --model=.../deploy-inkling-4x192k-agent.json | inkling-4x192k-agent | 0 stray .new files
```
`casper-serve-ready.sh` from venus: `READY: models=1 probe=READY` (rc 0 — registration + model
+ one real completion). GPU 0 / qwen untouched; no `find /`; all ssh/scp/request timeout-bounded.

## What I could not determine
- Whether 33k-depth end-to-end behaviour differs at all: instrument does not exist (restart
  nondeterminism; within-arm flips ≥ cross-arm, W5-A). The 1.42 % is end-to-end, not
  kernel-attributed from text (gate proves content-identity where the instrument works; launches
  1,982→1,726/step is compile-time fact).
- Cause of the 33k nondeterminism; t=1 regression direction (n=2); the −2 dmesg page-fault drift
  W5-A saw (89→87, stable at 87 here).

## Pre-existing findings (max 5)
1. loom-serve never computes logprobs (`"logprobs":null` always) — service-doc gap; blocks
   perplexity/logprob equivalence and eval tooling.
2. 33k T=0 restart nondeterminism reproduces across windows/days with the same attractor set —
   cause unidentified; needs kernel-level buffer capture.
3. dmesg GPU page-fault cumulative count drifted −2 during W5-A (89→87), buffer head unchanged;
   safe, unexplained; stable at 87 since.
4. No enforceable t=1 no-regression instrument exists on this service (n=2 descriptive only).
5. 4×33k concurrent prefill TTFT constant 31.1 s across all 34 timing slots (cached=0 enforced)
   — stable unoptimized prefill cost; future-window candidate.

## Friction
Unclear directions: (1) check-(ii)'s logprob example assumed a capability the service lacks
(PLAN §0) — substituted t=2-band + same-restart check, pre-registered before running. (2)
"metric aggregate as attnvar analyze" (tok/s) next to "median(B)/median(A) <= 0.995" (time
ratio) — resolved per W5-A/PREREG reading, stated in PLAN §3 pre-data.
Surprising defaults: (1) `nohup … &` over ssh kept the session open (timeout 124) — harmless;
use `setsid`/`</dev/null` next time. (2) Driver rocm-smi parsing yields dirty multi-line mclk/
temp strings (cosmetic; gating page-fault count parses correctly).
Missing tooling: (1) any token/logprob-level deep-context equivalence instrument — service
exposes no logprobs; free-text sha unenforceable at ≥8k here. (2) `dmesg` needs `sudo -n`.
