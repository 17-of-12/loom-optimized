# REPORT — apu-ref-vs-fp8kv-20261207 (the mainline reference vs the deployed fp8-KV program, strix-play)

| | |
|---|---|
| **question** | is the deployed APU program (arm B) faster than the mainline reference package (arm A), same box, same protocol |
| **protocol** | `PROTOCOL.md` committed **before measurement** at `fd3570be6abdeacb917f8dddbf1c01984960bfa2`; depths/thresholds/statistic carried over unchanged from `../apu-rebase-batch-20261206/PROTOCOL.md` (its §3 incl. amendment 1, amendment 2 record-before-enforce, §5 MDE, §6 rules) |
| **window** | run `20261207T155547Z`, 15:55:47Z → 16:04:52Z (545 s), 4/4 blocks, **16/16 records, zero voids**; blocks executed `1=B 2=A 3=A 4=B`, pairs `(B1,A2)` `(B4,A3)` |
| **arms** | A `Inkling-2-Mini-Swift-loom` llm.loom `a0c2d09a…` (f16 KV, 2,048 B/plane → 32,768 B/token, deck `6859f225…`, **`draft_depth 3`**); B `Inkling-attnv2-pool64` llm.loom `c8ab834b…` (fp8 KV, 1,024 B/plane → 16,384 B/token, deck `890fbb84…`, **`draft_depth 0`**) — both shas and both deck shas verified on the box in `results/…/preflight.json` |
| **verdict** | **`REGRESS`** (rule 1: D32 and D132 are a LOSS beyond MDE) — **but the prefill half is `IND` at both depths and `ts2_signal: no prefill regression visible`**; the two LOSS depths are the ones the protocol itself declares confounded (§2 deck-deviation table: the reference decodes with the drafter at depth 3, arm B at depth 0) |
| **restore** | arm B restored and verified (sha `c8ab834b…`, `/v1/models` `["inkling-apu-pool64"]`, completion `391`) — §5 |

## 1. Analyzer output (pasted; `analyze.py` at the registered commit, run over `results/20261207T155547Z/runs.jsonl`)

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

Raw per-run values (every record; `results/20261207T155547Z/runs.jsonl`, none voided):

| arm.block | P12 (pt 12,053, cached 0) | P78 (pt 78,053, cached 0) | D32 (pt 38,450, cached 36,864) | D132 (pt 132,050, cached 131,072) |
|---|---|---|---|---|
| B b1 | 2,344.9 tps / 5.14 s | 1,838.7 tps / 42.45 s | 35.84 tps / 119 tok in 3.32 s (pair walls 1.23→4.55) | 25.09 tps / 144 tok in 5.74 s (1.54→7.28) |
| A b2 | 2,223.8 tps / 5.42 s | 1,829.2 tps / 42.67 s | 44.37 tps / 63 tok in 1.42 s (1.17→2.59) | 30.86 tps / 100 tok in 3.24 s (1.36→4.60) |
| A b3 | 2,340.4 tps / 5.15 s | 1,851.8 tps / 42.15 s | 41.55 tps / 91 tok in 2.19 s (1.15→3.34) | 29.19 tps / 94 tok in 3.22 s (1.35→4.57) |
| B b4 | 2,335.9 tps / 5.16 s | 1,815.6 tps / 42.99 s | 35.95 tps / 119 tok in 3.31 s (1.24→4.55) | 25.99 tps / 144 tok in 5.54 s (1.53→7.07) |

## 2. The answer, plainly

* **P12 (prefill 12K): neutral.** r = 1.0263 (+2.6 %), verdict `IND` — inside the ±7 % per-depth MDE, and
  the pair spread is 5.6 % (arm A's own two blocks differ by 5.2 %), so the delta is smaller than its own noise.
* **P78 (prefill 78K): neutral.** r = 0.9928 (−0.7 %), `IND`, pair spread 2.5 %.
* **D32 (decode at 32K): arm B 16.4 % slower** (`LOSS`), pair ratios 0.8078 / 0.8652, spread 6.6 %.
* **D132 (decode at 132K): arm B 14.8 % slower** (`LOSS`), pair ratios 0.8130 / 0.8904, spread 8.7 %.
* **Composite 0.9230 → `REGRESS`** (rule 1 fires on the two decode depths; the composite is 7.7 % below 1,
  beyond the 3.5 % composite MDE). `ts2_signal: no prefill regression visible`.
* **MDE** as registered and unchanged: 7.0 % per depth (σ = 2.5 %, trap 21; paired sd 3.54 %; n = 2 ⇒ SE
  2.5 %; 2.8 × 2.5 %), 3.5 % composite. Every prefill answer is therefore *indeterminate*, not "equal";
  both decode answers are *beyond* MDE.
* **The decode half is not attributable to the fp8 conversion as measured.** The two arms cannot be compared
  on decode with their own decks: the reference serves at `draft_depth 3` (speculative decoding on) and arm B
  at `draft_depth 0`, and the protocol forbids changing the deck (the cap0/d0 render of the reference was
  already refused once, `DAB-PREREG-20261207.md` §3). The same window's reference legs also emit fewer
  completion tokens for the same prompt (63/91 at D32 vs arm B's 119), so `decode_tps` is not the same amount
  of work per second on both arms. And the committed drafter record for our own program
  (`../apu-test-tiers-20261206/records/d2_fixed.json`: same 32K shape, d0 = 29.45, d2 = 26.79 tps, restored
  30.05) shows drafting **costs** 9 % for arm B rather than buying 16 %, so a d3-vs-d0 gap of this size is not
  the drafter alone either. The unmeasured cell is **the reference program at `draft_depth 0`**; until it is
  measured, the honest read of the decode depths is "arm B is slower than the reference as configured", with
  the KV conversion and the drafter both in the frame.

## 3. What it says about fp8 KV specifically

* **Prefill: the conversion costs nothing, and buys nothing either.** At both registered prefill depths the
  arms are within noise of each other (+2.6 % / −0.7 %). The fp8 program writes 16,384 B/token instead of
  32,768 B/token and adds a dequant path in attention, and the net effect at 12K and 78K is **not measurable**
  at this protocol's resolution. That is consistent with prefill at these depths being bound by the NVFP4/Q8
  weight matmuls, not by KV traffic — so "half the KV" is not on the prefill critical path in either
  direction.
* **Where the half-size KV actually shows up is residency, not speed.** Per sequence at the D132 shape arm A
  holds 132,026 × 32,768 B = **4.33 GiB** of KV, arm B 132,026 × 16,384 B = **2.16 GiB**; the saved 2.16 GiB
  per sequence is a pool/capacity property (and the reason pool64/the 4×192K residency line exists), which this
  protocol times only indirectly. The decode depths would be where a bandwidth win shows up, and there the
  measurement is confounded (above) — **no claim is made that fp8 KV makes decode faster or slower.**
* For the record, arm B's own prefill numbers reproduce its deploy-time measurement (2,335.9–2,344.9 tps at
  P12 here vs 2,336.2 tps in `apu-armb-deploy-20261207` §5, +0.1 %), so the arm-B side of this window is
  repeatable across windows, not just within it.

## 4. Restore proof (verify battery at 16:02:18Z, fresh read-back 16:10Z; also `results/…/verify-live.json` + `restore.json`)

```
$ ssh austinsr@192.168.6.143 'sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom; systemctl is-active loom-serve-apu loom-pool-guard-apu; pgrep -af "[l]oom-serve --device"'
c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom
active
active
594540 /home/austinsr/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?… --model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402
$ curl -s http://192.168.6.143:8402/v1/models          -> ['inkling-apu-pool64']
$ curl -s -X POST …/v1/chat/completions (17 x 23)      -> '391'
```
`restore.json`: `serve_deck.sh inkling-apu-pool64.json inkling-apu-pool64 64gib refvsfp8` → rc 0, 16.0 s,
`ready t=12s registration=ready`, `ctx/commands/kernels/errors/pool_limit_bytes: 196608 93 2823 0 68719476736`,
`completion probe: 17 x 23 -> '391'`; unit backups `loom-serve-apu.service.pre-refvsfp8.*` +
`loom-pool-guard-apu.service.pre-refvsfp8.*`. dmesg gpu events 0 → 0. Only the two permitted units were touched.

## 5. `ss` — the :8402 lease check (before / every block / after)

```
ss-before.txt      "Recv-Q Send-Q Local Address:Port Peer Address:Port"   (header only → 0 established)
ss-block-1-B.txt   0     ss-block-2-A.txt   0     ss-block-3-A.txt   0     ss-block-4-B.txt   0
ss-after.txt       0
```
Zero established connections at all six captures, so **no foreign traffic could have affected any depth**.
(The window's own probes are short-lived per-request connections, which is why nothing of ours is listed either;
`serve_deck.sh`'s `flock` was taken by both serves.)

## Friction

Unclear directions: "the same protocol" — the reused protocol's §4 block plan names the live arm as block 1, which
  here is arm B, while its pairing text says "1=A 2=B 3=B 4=A". Registered `1=B 2=A 3=A 4=B` (same ABBA semantics,
  two arm switches, and block 4 doubles as the post-restore arm-B measurement) and added a selftest assertion that
  the block plan in `analyze.py` is the single source of it.
Surprising defaults: `analyze.py`'s table header came from the reused file and labelled arm A's cells `A(block1)
  A(block4)` — wrong under the new plan. Fixed by deriving all column labels from `BLOCK_PLAN`; the fix changes
  two header lines only (`results/…/analysis-as-run-at-run-time.txt` vs `analysis.txt`, diff attached in git).
Missing tooling: no way to serve the reference at `draft_depth 0` without rendering a deck (forbidden here), so
  the confounded half of the window cannot be decomposed; cost = one unanswerable half, fixed by a future
  `inkling-2-mini-swift-loom-d0.json` render. The first window attempt (20261207T155443Z) aborted pre-measurement
  on `FileNotFoundError: '-o'` (argv missing `ssh`), and the run-time `window.py` did not write `preflight.json`;
  both fixed in `1d131fe` / this commit, and the preflight block was extracted from `window.json` into
  `results/20261207T155547Z/preflight.json`.

## Pre-existing findings

- `tools/c2/apu-rebase-batch-20261206/analyze.py` hardcodes its arm labels and block plan instead of deriving the
  rendering from them — every port of that analyzer to a new arm pair inherits mislabelled columns (fixed here).
- The mainline reference package cannot be measured at `draft_depth 0` without a new deck render, so any
  reference-vs-ours *decode* comparison from its shipped deck is confounded (DAB refused the render; this window
  inherited the confound).
- `usage.completion_tokens` differs between programs for an identical prompt (63/91 vs 119 at D32), so the
  `(ct256−ct8)/(wall256−wall8)` decode formula is not arm-work-normalised; it is only valid arm-to-arm when the
  two programs emit the same length, which the protocol does not check.
- `apu-test-tiers-20261206/records/d2_fixed.json` puts arm-B-family decode at 32K at 29.45 tps (d0) while this
  window measures `c8ab834b` at 35.84/35.95 — a ~21 % cross-window disagreement for the same program and shape,
  unexplained by either document.
- `tools/c2/apu-armb-deploy-20261207` §5 records arm B's P12 as 2,336.2 tps against a "registered band
  2,350.0–2,360.0" whose source is not in the repo; this window measured 2,335.9–2,344.9 (band's own provenance
  still missing).
