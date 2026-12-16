# REPORT — Lane W21-A (implement-qwen4): fp8-twin KL closure + determinism depth bisect

casper GPU 1, 2026-12-16 21:57→22:23 UTC. Two serialized card windows on production
`534f6e73…` + live deck `7581042b…` (draft0); no git commit in loom-optimized; no lean-kernel
ledger commit (Window 1 verdict FAIL → no closure row, per task rule). Card time: window 1 = 56 s,
window 2 = 1008 s (16.8 min); budgets 90 / 30 min.

## Twin KL window (W20-D runner, w18c-fp8-twin PLAN §4)

Staged per RUN-SHEET §2 (audit PASS + STAGE-CHECK PASS re-run on venus first); driver
`window_w20d-twin.sh` `93bef40e…` identical on both hosts. Phases preflight → arm-b → arm-c →
restore all PASS; B1 row **matched the W19-A cross-window expectation exactly** (`588ca82f…`,
measured 3× before for arm B's package — environment did not move). C1 floor: C1.bin == C2.bin
byte-identical (`7f81b1b9…`) + KL 0.000000 — instrument valid.

Scorer both directions (`kl-stats.py` `60448f59…`; verdict quantity KL(B-fp8‖C-f16) per RUN-SHEET §5):

```
kl-stats B1.npz C1.npz (B-fp8 || C-f16):  full-vocab KL mean 0.004956  top-1 0.000% (0/1)
kl-stats C1.npz B1.npz (reverse):         full-vocab KL mean 0.005522  top-1 0.000% (0/1)
floor C1 vs C2:                           full-vocab KL mean 0.000000  top-1 100.0% (1/1)
```

**Verdict: FAIL** (PLAN §4 rule 4, triggered twice): KL 0.004956 > 0.00304 band (+63 %) AND
top-1 0/1 < 99 %. Direction-robust: the reverse reading 0.005522 also exceeds the band. Probe
non-finite: 0/0 both arms (finite 200058/200058). The docs/34 row-20 deviation stays OPEN at this
scope; **no ledger row added**. Pre-registered next step (not run here): bisect the two no-oracle
post-fork defs (`g_ink_sconvt_dyn_kv_prep_store`, `g_ink_attn_split_span_l1`), writer-only vs
reader-only twin; note the band-transfer caveat — 0.00304 was measured against the older C=64 f16
arm, the twin carries C=256-era span constants, so part of the excess may be program drift.
Records: `../w20d-twin-kl-window/records/` — verdict
`w20d-kl-verdict-20261216.json` (`647e8c72…`), three kl-stats txt, `kl-rep-shas-venus.txt`,
`casper-window/` (driver log, preflight, restore-completion, polls); rows `work/{B1,C1,C2}.bin`
(800,256 B, position 102; shas in verdict).

## Depth bisect (pre-registered `../w21a-depth-bisect/PLAN.md` `be7f8ebc…`, frozen before rounds)

Production config as-is (no drop-in/swap); 30/30 rounds valid, 0 refusals; T=0 seed 7, 4 sessions
× 256 tok, fresh cold restart per round; probes + prompts sha-pinned per depth
(`scan-prompt-shas.txt`). **Achieved depths missed the nominal 1024/1025 pair**: the ±2 probe
tolerance (W20-A pattern, pre-registered) accepted the tolerance edge at every cut depth.

| depth (target→achieved) | N | distinct FP | repertoire | pairwise | verdict |
|---|---|---|---|---|---|
| 512→510 | 4 | **1** | [4] | 6/6 = 100 % | none-observed (per-session identical 4/4) |
| 1024→1026 | 4 | 4 | [1,1,1,1] | 0/6 | nondeterministic-observed |
| 1025→1027 | 4 | 3 | [2,1,1] | 1/6 | nondeterministic-observed |
| 2048→2050 | 4 | 4 | [1,1,1,1] | 0/6 | nondeterministic-observed |
| 4096→4097 | 4 | 4 | [1,1,1,1] | 0/6 | nondeterministic-observed |
| 8192→8193 | 4 | 3 | [2,1,1] | 1/6 | nondeterministic-observed |
| 33390→33390 | 6 | 5 | [2,1,1,1,1] | 1/15 | nondeterministic-observed |

33,390 positive control: session-0 texts are 3 of the 4 W15-A/W20-A attractor families
(`6cf3969e1585`, `861089a4cfa9`, `97381798abdd`); `fingerprint_gate.py` exit 1 (FAIL, defect
persists). scan_score ↔ companion-table crosscheck agree at every depth
(`w21a-depth-fingerprints.json` `cf377792…`, table `de132009…`; per-session structure in verdict).

**Boundary verdict: bracket (510, 1026]. H (≤1024 deterministic / >1024 not) is NOT CONFIRMED,
NOT REFUTED at the exact pair** — the 1024/1025 blocks ran at 1026/1027, where H predicts
nondeterminism anyway; the PLAN's rule branches were written for nominal-depth landings and do not
fire on tolerance edges (literal mapping would state more than measured — see verdict
`boundary_verdict`). Follow-up recommended: bisect (510, 1026] at exact depths (640, 768, 896,
1020, 1024) with `|prompt_tokens − D| == 0` acceptance; if the boundary ≠ 1024/1025 the 4×1024
epoch locus is wrong. Claim class `tested`, scope as listed; 512 `none-observed` carries the
pre-registered N=4 power note (~0.15 % miss risk under the W20-A distribution).
Records: `../w21a-depth-bisect/records/` — verdict `w21a-depth-verdict-20261216.json`
(`3125e34e…`), `casper-scan/` (30 round JSONs + pin/offsets), `casper-records/` (scan-*.json/txt,
fp-gate, prompt shas, preflight, pins-after, restore-verify), `casper-log/`, attempt-1 receipts.

## Restore

Window 1: driver restore verified (8-token completion) + independent `w20d-restore-verify.sh`
(`b8a4e2a2…`) **VERIFY_FAILS=0** — six pins `534f6e73/3a111c8a/ebe653e0/a390abcf/5133094f/00c66e64`,
live deck `7581042b…`, ddir exactly `10-variant.conf`+`20-stop-timeout.conf`, no stray `.new`,
unit active, needle `17 x 23` → `391`. Window 2: verify-only (nothing swapped); same script
VERIFY_FAILS=0. Final independent read-back from venus after both windows:

```
534f6e7353c0544f… llm.loom | 7581042bd1cfc139… live deck | active | "registration":"ready"
```

qwen35 (GPU 0) untouched: inactive/disabled before and after; `casper-gpu-api` never touched.

## Ledger

No row added — Window 1 verdict FAIL (task rule: closure row only on PASS/DIAGNOSTIC). The
docs/34 row-20 "L2 KL NOT run" deviation remains open, now with a measured FAIL at depth 102
(n=1) bound to `w20d-kl-verdict-20261216.json`. No lean-kernel changes ⇒ no gates run, no commit.

## Friction
Unclear directions: dispatch depth list said "33000" — ran 33,390 (pinned prompts, token-exact,
comparable to the 32-round baselines); deviation pre-registered in PLAN §2 with reasons.
Surprising defaults: the never-executed `w20a-scan.sh` probe parser reads `data:` lines, but this
service's non-streaming chat response is a bare JSON object — W20-A's one-sided canary could not
catch it (None-usage → 0); cost one dead launch, measured live before fixing. The ±2 probe
tolerance systematically lands on the tolerance edge (target±2 at every cut depth) — an exact-depth
question needs `== 0` acceptance.
Missing tooling: no exact-depth prompt cutter without the service's token count (no local
tokenizer path found in the trees; probe search is the only route — fine, but its acceptance rule
is load-bearing and was tuned for ±2, not exactness).

## Pre-existing findings
- `w20a-scan.sh` (`8ebcdfb3…`, staged, never run) probe parser incompatible with this service's
  non-streaming response — `tools/c2/refbase-20261215/w20a-ablation-window/bin/` — defect now
  documented; any future use must stream (same defect in `canary.py`, masked by its one-sided 0).
- W20-A REPORT lists round summaries carrying `content == ""` with text in `reason` — still true
  in this window's 30 round JSONs (fingerprints reason-driven) — state: benign for gates.
- Live `/v1/models` reports `reasoning: true, default_reasoning_level: high` while rounds pass no
  reasoning_level — 256-token budget goes to reasoning+content jointly; cross-window comparisons
  must pin the same absence (this window did) — state: unchanged.
- 85 pre-window amdgpu gfxhub page faults on 0000:64:00.0 in casper dmesg (newest 2026-11-28) —
  state: pre-existing, none added during either window (restore-verify `page_faults_cum=85` both).
- `fingerprint_gate.py` PASS branch needs ≥16 rounds — at N<16 a 1-distinct outcome reads
  INCONCLUSIVE even when it is the strongest determinism signal in the window — state: unchanged,
  worked around via scan_score + companion table.