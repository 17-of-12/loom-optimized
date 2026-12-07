# REPORT — apu-ref-vs-fp8kv-20261207 · mainline reference (arm A) vs deployed fp8-KV (arm B), strix-play
| | |
|---|---|
| question · protocol | is the deployed APU program faster than the mainline reference, same box, same protocol. `PROTOCOL.md` committed **before measurement** at `fd3570be6abdeacb917f8dddbf1c01984960bfa2`; depths, statistic, MDE and rules carried over **unchanged** from `../apu-rebase-batch-20261206/PROTOCOL.md` (its §3 incl. amendment 1, amendment 2 record-before-enforce, §5, §6) |
| window · arms | run `20261207T155547Z`, 15:55:47Z→16:04:52Z (545 s), 4/4 blocks, **16/16 records, 0 voids**, executed `1=B 2=A 3=A 4=B`, pairs `(B1,A2)` `(B4,A3)`. A = `Inkling-2-Mini-Swift-loom` llm.loom `a0c2d09a…` (f16 KV, 2,048 B/plane = 32,768 B/token, deck `6859f225…`, **`draft_depth 3`**); B = `Inkling-attnv2-pool64` llm.loom `c8ab834b…` (fp8 KV, 1,024 B/plane = 16,384 B/token, deck `890fbb84…`, **`draft_depth 0`**) — both program shas and both deck shas verified on the box in `results/…/preflight.json` |
| verdict · restore | **`REGRESS`** (rule 1: D32, D132 LOSS beyond MDE) — **prefill is `IND` at both depths**, `ts2_signal: no prefill regression visible`; the two LOSS depths are the pair the protocol itself declares confounded (§2 deck-deviation table: the reference decodes at `draft_depth 3`, arm B at 0). Arm B restored and verified (§4); only `loom-serve-apu` / `loom-pool-guard-apu` touched |
| git | `git log --oneline tools/c2/apu-ref-vs-fp8kv-20261207`: protocol `fd3570b` (pre-registration) → driver argv fix `1d131fe` (attempt `20261207T155443Z` aborted on it) → window results + report `ac021d2` → this file's later report commits |

## 1. Analyzer output (pasted; `analyze.py` @ `fd3570b` over `results/20261207T155547Z/runs.jsonl`)
```
depth metric          A(b2)    A(b3)    B(b1)    B(b4)  r(B1,A2)  r(B4,A3)   median verdict
-------------------------------------------------------------------------------------------
P12   prefill_tps   2223.80  2340.40  2344.90  2335.90    1.0545    0.9981   1.0263 IND
P78   prefill_tps   1829.20  1851.80  1838.70  1815.60    1.0052    0.9805   0.9928 IND
D32   decode_tps      44.37    41.55    35.84    35.95    0.8078    0.8652   0.8365 LOSS
D132  decode_tps      30.86    29.19    25.09    25.99    0.8130    0.8904   0.8517 LOSS

per-pair spread (raw repeatability, %): P12=5.649, P78=2.524, D32=6.642, D132=8.687
composite (geometric mean over depths): 0.9230   [MDE depth 0.070 / composite 0.035]
VERDICT: REGRESS  (rule 1: depth(s) D32,D132 are a LOSS beyond the per-depth MDE)
ts2_signal: no prefill regression visible
```
Raw values, all 16 records (`run-20261207T155547Z.log`, `results/…/runs.jsonl`; prefill = tps / wall_s, decode = tps / new_tokens / wall₈→wall₂₅₆):

| block | P12 (pt 12,053) | P78 (pt 78,053) | D32 (pt 38,450, cached 36,864) | D132 (pt 132,050, cached 131,072) |
|---|---|---|---|---|
| B b1 | 2,344.9 / 5.14 s | 1,838.7 / 42.45 s | 35.84 / 119 tok / 1.23→4.55 | 25.09 / 144 tok / 1.54→7.28 |
| A b2 | 2,223.8 / 5.42 s | 1,829.2 / 42.67 s | 44.37 / 63 tok / 1.17→2.59 | 30.86 / 100 tok / 1.36→4.60 |
| A b3 | 2,340.4 / 5.15 s | 1,851.8 / 42.15 s | 41.55 / 91 tok / 1.15→3.34 | 29.19 / 94 tok / 1.35→4.57 |
| B b4 | 2,335.9 / 5.16 s | 1,815.6 / 42.99 s | 35.95 / 119 tok / 1.24→4.55 | 25.99 / 144 tok / 1.53→7.07 |

## 2. Answer per depth (registered MDE and measured spreads)
* **P12 neutral** — r = 1.0263 (+2.6 %, `IND`); pair spread 5.6 %, i.e. arm A's own two blocks differ 5.2 %, so the delta is smaller than its own noise. **P78 neutral** — r = 0.9928 (−0.7 %, `IND`, spread 2.5 %).
* **D32 arm B 16.4 % slower**, **D132 arm B 14.8 % slower** (`LOSS`; ratios 0.8078/0.8652 and 0.8130/0.8904, spreads 6.6 % / 8.7 %). **Composite 0.9230 → `REGRESS`**, 7.7 % below 1 against the 3.5 % composite MDE.
* **MDE** as registered and unchanged: 7.0 % per depth (σ = 2.5 % per trap 21 → paired sd 3.54 %, n = 2 ⇒ SE 2.5 %, 2.8 × SE), 3.5 % composite — so the prefill verdicts are *indeterminate*, not "equal", while both decode verdicts are beyond MDE.
* **The decode half is not attributable to the fp8 conversion as measured.** The arms cannot be compared on decode with their own decks: the reference runs the drafter at depth 3, arm B at 0, and the protocol forbids a new render (DAB refused the cap0/d0 render, `DAB-PREREG-20261207.md` §3). The reference also emits fewer completion tokens for the identical prompt (63/91 vs 119 at D32), so `decode_tps` is not the same work per second on both arms; and our own drafter record (`../apu-test-tiers-20261206/records/d2_fixed.json`, same 32K shape: d0 29.45, d2 26.79, restored 30.05) says drafting **costs** arm B 9 % rather than buying 16 %, so the gap is not the drafter alone either. The unmeasured cell is the reference at `draft_depth 0`; until it is measured the honest read is "arm B is slower than the reference *as configured*", with the KV conversion and the drafter both in the frame.

## 3. What it says about fp8 KV specifically
* **Prefill: the conversion costs nothing and buys nothing measurably** (+2.6 % / −0.7 %, both inside noise). Writing 16,384 B/token instead of 32,768 B/token plus the attention dequant path is not on the prefill critical path at 12K or 78K — consistent with prefill at these depths being bound by the NVFP4/Q8 weight matmuls, not by KV traffic.
* **The half-size KV shows up as residency, not speed:** at the D132 shape arm A holds 132,026 × 32,768 B = **4.33 GiB** of KV, arm B **2.16 GiB**; the 2.16 GiB/sequence saved is a pool/capacity property that this protocol times only indirectly. **No claim is made that fp8 KV makes decode faster or slower** (confound above).
* Arm B's P12 here (2,335.9–2,344.9) reproduces its deploy-time 2,336.2 (`apu-armb-deploy-20261207` §5, +0.1 %) — the arm-B side repeats across windows, not only within one.

## 4. Restore proof (§5) and the :8402 lease record (`ss`, 6 captures)
```
# verify battery 16:02:18Z (results/…/verify-live.json), fresh read-back 16:10:26Z
$ ssh austinsr@192.168.6.143 'sha256sum …/Inkling-attnv2-pool64/program/llm.loom'   -> c8ab834bde52a74f…
  systemctl is-active loom-serve-apu loom-pool-guard-apu                             -> active / active
  pgrep -af "[l]oom-serve --device" -> 594540 … --model=/home/austinsr/loom-decks/inkling-apu-pool64.json …
$ curl -s http://192.168.6.143:8402/v1/models                -> ['inkling-apu-pool64']
$ curl -s -X POST …/v1/chat/completions (17 x 23, temp 0)    -> '391'
```
`restore.json`: `serve_deck.sh inkling-apu-pool64.json inkling-apu-pool64 64gib refvsfp8` rc 0 in 16.0 s, `ready t=12s registration=ready`, `ctx/commands/kernels/errors/pool_limit: 196608 93 2823 0 68719476736`, backup units `loom-serve-apu.service.pre-refvsfp8.*` + `loom-pool-guard-apu.service.pre-refvsfp8.*`, dmesg gpu events 0→0, `n_serve_processes: 1`. **`ss`:** before / all four blocks / after = **zero established connections at all six captures** (`ss-before.txt` is header-only) ⇒ no foreign traffic at any capture, so no depth was affected by a co-tenant; our own probes are per-request connections, and `serve_deck.sh`'s flock was held by both serves.

## Friction
**Unclear directions:** "at the same protocol" — the reused §4 fixes the order by arm name (`block 1 = A … 4 = A`, its note reads "arm A is already the live service — measured with no restart"), which cannot be copied into a window whose live arm is B. Registered `1=B 2=A 3=A 4=B` (live arm first, same ABBA counterbalancing, two arm switches, pairs `(B1,A2)`/`(B4,A3)`, block 4 doubling as the post-restore arm-B measurement) and made `BLOCK_PLAN` in `analyze.py` the single source for it.
**Surprising defaults:** `analyze.py`'s table header came from the reused file and labelled arm A's cells `A(block1) A(block4)`; fixed by deriving every column label from `BLOCK_PLAN` — two header lines change, all numbers identical, and both renderings are committed (`analysis-as-run-at-run-time.txt` vs `analysis.txt`). The first attempt (`20261207T155443Z`) also aborted pre-measurement on `FileNotFoundError: '-o'` (argv missing `ssh`) and wrote no `preflight.json`; both fixed in `1d131fe`, the preflight block recovered from `window.json`.
**Missing tooling:** no way to serve the reference at `draft_depth 0` without a new render (forbidden here), which is exactly why half the window is unanswerable — cost: one confounded half; fix: a future `inkling-2-mini-swift-loom-d0.json`. No pi-dispatch investigation filed: lean-kernel `AGENTS.md` §10 routes kernel-programme findings to this tree rather than the host tracker (only host defects go there), so all five rows below live in this file and in git.

## Pre-existing findings
1. `tools/c2/apu-rebase-batch-20261206/analyze.py` hardcodes arm labels and its block plan instead of rendering from `BLOCK_PLAN` — every port of it to a new arm pair inherits mislabelled columns (fixed only here).
2. The reference package has no `draft_depth 0` deck, so any reference-vs-ours *decode* comparison from its shipped deck is confounded (DAB refused the render; this window inherited it).
3. `usage.completion_tokens` differs per program for an identical prompt (63/91 vs 119 at D32), so the `(ct256−ct8)/(wall256−wall8)` formula is not arm-work-normalised and no protocol checks it.
4. `apu-test-tiers-20261206/records/d2_fixed.json` puts that program family's D32 decode at 29.45 tps (d0) against 35.84/35.95 measured here for `c8ab834b` — a ~21 % cross-window disagreement that neither document explains.
5. `apu-armb-deploy-20261207` §5 quotes a "registered band 2,350.0–2,360.0" for arm B P12 whose source is not in the repo; measured 2,336.2 there and 2,335.9–2,344.9 here — the band itself has no provenance.
