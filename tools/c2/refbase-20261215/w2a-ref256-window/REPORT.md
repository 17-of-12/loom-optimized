---
status: reference
owner: engine (lane W2-A)
---

# Lane W2-A falsifier window — reference R9700 at 4x33K, max_new 256 (2026-12-15)

**Verdict (frozen rule, 16/16 measured rounds clean): REBASE-STANDS** — reference median
**201.97 tok/s** vs baseline **164.36 tok/s**, ratio **1.2288** (>= 1.05 band).
**But read the structure analysis before acting on it**: the edge comes from the reference
service serializing the 4th of 4 sessions (pool capacity), not from faster 4-concurrent
decode — per-stream concurrent rates are a tie (40.69 vs 40.97 tok/s, ratio 0.993) and the
reference's end-to-end wall for the 4-session batch is worse (55.3 s vs 37.3 s).

## What was asked

Falsifier window: does the reference R9700 package (programs `540ca170…`, Mainline
checkpoint `e6427665…`) beat our program `113c95b7…` at the attnvar 4x33K / max_new 256 shape
(baseline median 164.36 tok/s, `tools/c2/attnvar-window-20261213`), 16 rounds, casper GPU 1,
restore production at the end.

## Plan (pre-registered, quoted)

`PLAN.md` sha256 `92e8b4b3ef91919ec4b6b2ec90f7a18ba05db046c85967fa6531801bb1e802fd`, written
2026-12-14 21:15:33 -0500 (02:15:33Z), before the driver start (02:18:45Z). Decision rule as
pre-registered:

> ref_median = median(aggregate tok/s, rounds 2..17); ratio = ref_median / 164.36
> ratio < 0.95 → FALSIFIED-KEEP-OURS (falsifier fires: the base choice flips to keep-ours)
> ratio >= 1.05 → REBASE-STANDS (rebase premise stands)
> 0.95 <= ratio < 1.05 → INCONCLUSIVE (name it)

Window falsifiers: CARD_FAULT (page-fault delta > 0 → void, halt, no retry), DRIFT
(|late4/early4 − 1| > 0.05 → void), UNDERPOWERED (< 16 measured rounds → flagged; < 12 → WEAK).
17 rounds = 1 warm-up + 16 measured, fresh reference-service restart every round (wall-time
basis fixed before running: ≈ 70-100 s/round → 20-30 min; cap 120 min never approached —
actual total 17 min 51 s). Structure pre-registration: a staggered-TTFT round is a reported
property, never a refusal; refusals are cached>0 or prompt_tokens outside [30000, 34000] only.

## What was done

1. Verified baseline evidence on venus: attnvar arm A median 164.36 (min 160.80, max 166.28,
   cycles 2..17), prompts sha `9beebe04…`, harness sha `960dc56d…`
   (`evidence/ANALYZER-OUTPUT.txt`, `pins.json`).
2. Wrote `run_window.sh` (extends the staged `/home/austinsr/refwin-20261214/driver.sh`: same
   drop-in body, staging, restore trap; + 17-round loop, per-round records, cap guard,
   card-fault halt) and `analyze_w2a.py` (frozen rule; selftest 10 checks PASS — it caught two
   of my own bugs pre-window: a float boundary at ratio 0.95 and warm-up rounds leaking into
   the decision set).
3. Staged on casper `/home/austinsr/refw2a-20261215/`: workload.py + prompts.json copied from
   refwin-20261214, shas verified after copy; driver sha verified after scp.
4. Ran `nohup timeout -k 60 130m bash run_window.sh` (pid 2317677, 02:18:45Z → 02:36:36Z).
   Preflight passed: prod program `113c95b7…`, prompts/workload/model.json shas pinned,
   **GGUF `e6427665…` verified (17,629,760,736 B)**, page-fault baseline 89.
5. Restored, verified, pulled all 51 run records + logs back into this directory.

## Rounds table (17 rounds; rc=0, cached=0, 33,390 prompt tokens, 256 tokens every session,
## page-fault delta 0 in every round)

| rnd | status | rc | agg tok/s | wall s | conc tok/s (3 sess) | conc TTFT s | late sess | late tok/s | late TTFT s | pf delta |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | warm-up | 0 | 202.30 | 55.0 | 40.73/40.73/40.73 | 35.59 | 2 | 80.11 | 51.77 | 0 |
| 2 | measured | 0 | 202.00 | 55.3 | 40.70/40.70/40.70 | 35.89 | 0 | 79.90 | 52.12 | 0 |
| 3 | measured | 0 | 202.31 | 55.3 | 40.68/40.68/40.68 | 35.93 | 2 | 80.28 | 52.16 | 0 |
| 4 | measured | 0 | 200.41 | 55.5 | 39.99/39.99/39.99 | 35.93 | 3 | 80.45 | 52.29 | 0 |
| 5 | measured | 0 | 201.23 | 55.4 | 40.33/40.33/40.33 | 35.93 | 3 | 80.24 | 52.23 | 0 |
| 6 | measured | 0 | 201.94 | 55.4 | 40.60/40.60/40.60 | 35.93 | 2 | 80.14 | 52.19 | 0 |
| 7 | measured | 0 | 201.82 | 55.4 | 40.63/40.63/40.63 | 35.95 | 0 | 79.93 | 52.20 | 0 |
| 8 | measured | 0 | 199.66 | 55.5 | 40.69/40.69/40.69 | 35.94 | 3 | 77.58 | 52.19 | 0 |
| 9 | measured | 0 | 197.72 | 55.6 | 40.04/40.04/40.04 | 35.93 | 2 | 77.61 | 52.28 | 0 |
| 10 | measured | 0 | 197.34 | 55.6 | 39.97/39.97/39.97 | 35.94 | 3 | 77.43 | 52.30 | 0 |
| 11 | measured | 0 | 199.81 | 55.5 | 40.78/40.77/40.78 | 35.94 | 1 | 77.48 | 52.18 | 0 |
| 12 | measured | 0 | 204.32 | 55.3 | 41.36/41.36/41.36 | 35.93 | 3 | 80.23 | 52.08 | 0 |
| 13 | measured | 0 | 203.75 | 55.3 | 41.24/41.24/41.24 | 35.93 | 3 | 80.03 | 52.09 | 0 |
| 14 | measured | 0 | 204.63 | 55.2 | 41.38/41.38/41.38 | 35.92 | 1 | 80.50 | 52.06 | 0 |
| 15 | measured | 0 | 202.26 | 55.3 | 40.62/40.62/40.62 | 35.92 | 2 | 80.39 | 52.17 | 0 |
| 16 | measured | 0 | 204.14 | 55.3 | 41.36/41.35/41.35 | 35.93 | 3 | 80.08 | 52.08 | 0 |
| 17 | measured | 0 | 203.47 | 55.3 | 41.17/41.17/41.17 | 35.94 | 3 | 79.97 | 52.11 | 0 |

## Per-stream table (all 17 rounds x 4 sessions)

| rnd | sess | prompt_tok | cached | TTFT s | decode_s | tokens | tok/s |
|---|---|---|---|---|---|---|---|
| 1 | 0 | 33390 | 0 | 35.597 | 6.261 | 256 | 40.73 |
| 1 | 1 | 33390 | 0 | 35.596 | 6.261 | 256 | 40.73 |
| 1 | 2 | 33390 | 0 | 51.772 | 3.183 | 256 | 80.11 |
| 1 | 3 | 33390 | 0 | 35.594 | 6.261 | 256 | 40.73 |
| 2 | 0 | 33390 | 0 | 52.116 | 3.192 | 256 | 79.90 |
| 2 | 1 | 33390 | 0 | 35.890 | 6.265 | 256 | 40.70 |
| 2 | 2 | 33390 | 0 | 35.889 | 6.265 | 256 | 40.70 |
| 2 | 3 | 33390 | 0 | 35.888 | 6.265 | 256 | 40.70 |
| 3 | 0 | 33390 | 0 | 35.930 | 6.269 | 256 | 40.68 |
| 3 | 1 | 33390 | 0 | 35.928 | 6.269 | 256 | 40.68 |
| 3 | 2 | 33390 | 0 | 52.165 | 3.176 | 256 | 80.28 |
| 3 | 3 | 33390 | 0 | 35.927 | 6.269 | 256 | 40.68 |
| 4 | 0 | 33390 | 0 | 35.936 | 6.377 | 256 | 39.99 |
| 4 | 1 | 33390 | 0 | 35.934 | 6.377 | 256 | 39.99 |
| 4 | 2 | 33390 | 0 | 35.933 | 6.377 | 256 | 39.99 |
| 4 | 3 | 33390 | 0 | 52.288 | 3.170 | 256 | 80.45 |
| 5 | 0 | 33390 | 0 | 35.929 | 6.323 | 256 | 40.33 |
| 5 | 1 | 33390 | 0 | 35.928 | 6.323 | 256 | 40.33 |
| 5 | 2 | 33390 | 0 | 35.926 | 6.323 | 256 | 40.33 |
| 5 | 3 | 33390 | 0 | 52.227 | 3.178 | 256 | 80.24 |
| 6 | 0 | 33390 | 0 | 35.935 | 6.280 | 256 | 40.60 |
| 6 | 1 | 33390 | 0 | 35.934 | 6.281 | 256 | 40.60 |
| 6 | 2 | 33390 | 0 | 52.189 | 3.182 | 256 | 80.14 |
| 6 | 3 | 33390 | 0 | 35.932 | 6.281 | 256 | 40.60 |
| 7 | 0 | 33390 | 0 | 52.199 | 3.190 | 256 | 79.93 |
| 7 | 1 | 33390 | 0 | 35.946 | 6.276 | 256 | 40.63 |
| 7 | 2 | 33390 | 0 | 35.946 | 6.277 | 256 | 40.63 |
| 7 | 3 | 33390 | 0 | 35.945 | 6.276 | 256 | 40.63 |
| 8 | 0 | 33390 | 0 | 35.942 | 6.266 | 256 | 40.69 |
| 8 | 1 | 33390 | 0 | 35.941 | 6.267 | 256 | 40.69 |
| 8 | 2 | 33390 | 0 | 35.940 | 6.267 | 256 | 40.69 |
| 8 | 3 | 33390 | 0 | 52.190 | 3.287 | 256 | 77.58 |
| 9 | 0 | 33390 | 0 | 35.936 | 6.369 | 256 | 40.04 |
| 9 | 1 | 33390 | 0 | 35.935 | 6.369 | 256 | 40.04 |
| 9 | 2 | 33390 | 0 | 52.284 | 3.286 | 256 | 77.61 |
| 9 | 3 | 33390 | 0 | 35.933 | 6.369 | 256 | 40.04 |
| 10 | 0 | 33390 | 0 | 35.943 | 6.379 | 256 | 39.97 |
| 10 | 1 | 33390 | 0 | 35.942 | 6.380 | 256 | 39.97 |
| 10 | 2 | 33390 | 0 | 35.941 | 6.379 | 256 | 39.97 |
| 10 | 3 | 33390 | 0 | 52.305 | 3.293 | 256 | 77.43 |
| 11 | 0 | 33390 | 0 | 35.944 | 6.254 | 256 | 40.78 |
| 11 | 1 | 33390 | 0 | 52.178 | 3.291 | 256 | 77.48 |
| 11 | 2 | 33390 | 0 | 35.942 | 6.254 | 256 | 40.77 |
| 11 | 3 | 33390 | 0 | 35.941 | 6.254 | 256 | 40.78 |
| 12 | 0 | 33390 | 0 | 35.936 | 6.165 | 256 | 41.36 |
| 12 | 1 | 33390 | 0 | 35.934 | 6.165 | 256 | 41.36 |
| 12 | 2 | 33390 | 0 | 35.933 | 6.165 | 256 | 41.36 |
| 12 | 3 | 33390 | 0 | 52.079 | 3.178 | 256 | 80.23 |
| 13 | 0 | 33390 | 0 | 35.928 | 6.183 | 256 | 41.24 |
| 13 | 1 | 33390 | 0 | 35.927 | 6.183 | 256 | 41.24 |
| 13 | 2 | 33390 | 0 | 35.926 | 6.184 | 256 | 41.24 |
| 13 | 3 | 33390 | 0 | 52.090 | 3.186 | 256 | 80.03 |
| 14 | 0 | 33390 | 0 | 35.928 | 6.163 | 256 | 41.38 |
| 14 | 1 | 33390 | 0 | 52.059 | 3.168 | 256 | 80.50 |
| 14 | 2 | 33390 | 0 | 35.925 | 6.163 | 256 | 41.38 |
| 14 | 3 | 33390 | 0 | 35.925 | 6.163 | 256 | 41.38 |
| 15 | 0 | 33390 | 0 | 35.922 | 6.278 | 256 | 40.62 |
| 15 | 1 | 33390 | 0 | 35.921 | 6.277 | 256 | 40.62 |
| 15 | 2 | 33390 | 0 | 52.168 | 3.172 | 256 | 80.39 |
| 15 | 3 | 33390 | 0 | 35.919 | 6.277 | 256 | 40.62 |
| 16 | 0 | 33390 | 0 | 35.937 | 6.166 | 256 | 41.36 |
| 16 | 1 | 33390 | 0 | 35.935 | 6.166 | 256 | 41.35 |
| 16 | 2 | 33390 | 0 | 35.934 | 6.166 | 256 | 41.35 |
| 16 | 3 | 33390 | 0 | 52.081 | 3.184 | 256 | 80.08 |
| 17 | 0 | 33390 | 0 | 35.940 | 6.194 | 256 | 41.17 |
| 17 | 1 | 33390 | 0 | 35.939 | 6.194 | 256 | 41.17 |
| 17 | 2 | 33390 | 0 | 35.938 | 6.194 | 256 | 41.17 |
| 17 | 3 | 33390 | 0 | 52.111 | 3.189 | 256 | 79.97 |

## Comparison to 164.36 (frozen metric: aggregate decode tok/s, sum of per-session tok_s)

| quantity | reference (this window) | baseline (attnvar arm A) |
|---|---|---|
| median aggregate tok/s | **201.97** | **164.36** |
| min / max | 197.34 / 204.63 | 160.80 / 166.28 |
| n measured rounds | 16 (17 total, warm-up excluded) | 16 (17 total, warm-up excluded) |
| ratio | **1.2288** (bands: < 0.95 falsify, >= 1.05 rebase) | — |
| decode structure | 3 concurrent + 1 serialized-then-solo | 4 truly concurrent (TTFT spread 0.003 s) |
| per-stream concurrent tok/s | 40.69 median (39.97–41.38, n=51) | ~40.97 |
| per-stream solo tok/s | 80.08 median (77.43–80.50, n=17) | n/a (never solo) |
| TTFT (concurrent / late session) | 35.9 s / 52.1 s (+16.2 s) | 31.1 s all four |
| wall, all 4 sessions done | 55.3 s median (55.0–55.6) | 37.3 s |
| window falsifiers | CARD_FAULT=False, DRIFT=0.0109, n=16/16 — CLEAN | — |

**Decision (frozen rule output, pasted verbatim from `analyze_w2a.py`):**

> FINAL VERDICT: REBASE-STANDS — ref median 201.97 >= 1.05x baseline 164.36 = 172.58 tok/s —
> rebase premise stands

**Pushback the decision-maker must see (quantified, pre-registered as report-only):**

- The reference's 1.23x aggregate edge is **not** a faster 4-concurrent decode. Its fixed pool
  (`--pool_backing=fixed`, SDK default size) holds only 3 of the 4 sessions' 33K KV caches: the
  4th session's prefill starts only when the first session's request completes (+16.2 s TTFT,
  rotating session index across rounds — scheduling, not a broken slot), then it prefills alone
  (~33.4K tok in ~9.9 s ≈ 3,370 tok/s) and decodes alone at ~80 tok/s. The aggregate counts
  that solo stream at face value.
- Like-for-like per-stream concurrent decode is a **tie**: 40.69 (ref) vs 40.97 (ours),
  ratio 0.993 — inside the ~2.5% noise floor.
- End-to-end, the reference is **slower** at this shape: 55.3 s vs 37.3 s to finish all four
  sessions (the serialized session finishes ~18 s after the others).
- Config confounds pre-registered in PLAN.md: spin `4294967295` favors the reference,
  dispatch-events profiling penalizes it; the baseline ran elastic 32 GiB pool, no spin
  override, no profiling. Neither plausibly explains a 23% gap, but neither was A/B'd here.
- If the rebase decision is about 4-session decode throughput at 33K context, the reference
  would first need pool sizing for 4x33K KV; as staged, its 4-session batch wall is worse.
- Reference context: the same package undrafted at short prompt measures 229.8 tok/s
  (c4_steady, refwin-20261214) vs our 220.6 there — the reference's short-prompt edge (~1.04x)
  is much smaller than the 1.23x this window's aggregate shows, consistent with the
  serialization-artifact reading.

## Restore receipt

- Driver final restore (driver.log, 02:36:20Z → 02:36:36Z):
  `restore: model=inkling-4x192k-agent active=active
  program=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` +
  `completion ok (inkling-4x192k-agent): 'The user asks: "Reply with the single wo'`.
  Production downtime ≈ 9 s (stop 02:36:20Z → model listed 02:36:29Z).
- `evidence/restore_final.json` sha256 `a01ebd17ef695e78721b70618d8325f7be94b0499fe2ba2bf6e054e762a9cd33`:
  `dropin_99_refwin: absent`, `program_sha: 113c95b7…`, `unit_active: active`,
  `model_id: inkling-4x192k-agent`, `verify_ok: true`,
  `gpu_page_faults_cum: 89` (= baseline 89 → **zero page-fault delta across the whole window**).
- Drop-in dir now: `10-variant.conf`, `20-stop-timeout.conf` (no 99-refwin.conf);
  `/v1/models` → `inkling-4x192k-agent`.
- `bash /home/user/projects/lean-kernel/scripts/casper-serve-ready.sh` from venus:
  **`READY: models=1 probe=READY`**.
- Known cosmetic defect in the executed driver (does not affect the window or the restore):
  the post-restore `verify_ok` read-back one-liner was missing `import sys`, so it printed
  `verify_ok=?` and a false `CRITICAL: RESTORE VERIFY FAILED` line at 02:36:36Z while the
  actual verification (restore_final.json `verify_ok: true`, program sha, model, completion)
  passed. Fixed in the work-dir copy (`run_window.sh` sha `4d3244ef…`); the executed casper
  copy was sha `64c618948f0ae5928dd45a57430d14b225c788e64fc862d4ca338ac6891ebee9` and is left
  as-run.

## Artifacts (this directory)

| file | sha256 |
|---|---|
| PLAN.md (pre-registered) | `92e8b4b3ef91919ec4b6b2ec90f7a18ba05db046c85967fa6531801bb1e802fd` |
| analyze_w2a.py (frozen; selftest PASS) | `f52c1320d971762aec87ee4e6b1340b550c16d27714ce41da7993a1631919bbe` |
| run_window.sh (work-dir copy, post-fix) | `4d3244ef59482645ef0310def4f7642ab5a19068a0ac2fc608e997bf5b158d98` |
| evidence/driver.log | `f5bfff35c797590e398635eb4b024c709012d1d9584ac318fe96706c96f3e2e1` |
| evidence/analysis.json (analyzer output) | `2d78b58d308edf3dc455af9f3d799d8a43a2e39a39c7c2d47df13a9375d88b7f` |
| evidence/restore_final.json | `a01ebd17ef695e78721b70618d8325f7be94b0499fe2ba2bf6e054e762a9cd33` |
| evidence/window_meta.json | `24a97c65743d02c46d28870e73732cb34b1c09636c4c9c973efb66b84f6d981d` |
| summary.json | `7ae4cbb16a9d2f1bfc9d2600630cba00c51c715dd3ce3c390150f03260767f24` |
| runs/ | 51 files: 17x context.json + summary.json + stdout (pull read-back: `ls runs/ | wc -l` → 51) |

Workload pins (verified on casper before the run): prompts `9beebe04…`, workload.py
`960dc56d…`, reference model.json `81c47371…`, reference GGUF `e6427665…` (17,629,760,736 B,
hashed in preflight), prod program `113c95b7…`.

## What did not work / killed numbers

- The max_new-16 reference numbers are NOT reusable at this shape: concurrent per-stream was
  49.09 there vs 40.69 measured here over 6.3 s windows (16-token windows are 0.16-0.31 s and
  overstate); solo 91.45 vs 80.08. The 238.72 aggregate was a 3-concurrent + 1-solo mixture.
- Reference 3-way prefill TTFT: 35.6-35.9 s in this window vs 29.84 s in the max_new-16 refwin
  run (~20% run-to-run variance with different prior state; unexplained, recorded).
- Analyzer selftest failures caught pre-window (not in the window data): ratio-0.95 float
  boundary (0.9499999… fired the falsifier) and warm-up leak (n=12 instead of 11).
- Driver `verify_ok` read-back bug (missing `import sys`) — false CRITICAL line; see Restore
  receipt. No measurement impact.

## Friction

Unclear directions:
- The dispatch's decision rule was given as an example ("e.g."); I adopted the stated bands
  (0.95 / 1.05) verbatim as the frozen rule. If the controller intended different bands, the
  window data supports any median-threshold recomputation without re-running.
- "16 rounds" vs the baseline's 17-cycle structure: I pre-registered 1 warm-up + 16 measured
  (mirroring attnvar, so the comparison is structurally like-for-like); the measured-round
  count is 16 either way.

Surprising defaults:
- `--pool_backing=fixed` without a size silently under-provisions for 4x33K: the 4th session
  is serialized with no error, no log line, no status field — observable only as a +16.2 s
  TTFT stagger. A pool that cannot hold the offered sessions should fail the request, not
  queue it invisibly.
- loom-serve "ready" for the reference came ~3 s after start (page-cache-warm); trap 50
  ("ready fires at bind") still counsels real-completion probes — casper-serve-ready.sh does
  that, correctly.

Missing tooling:
- No endpoint or status field reports fixed-pool capacity or KV-slot occupancy; slot starvation
  is invisible except through client-side TTFT.
- No bash-side lint for `python3 -c` one-liners (the vok bug would have been caught by any
  shellcheck-with-python-check or a selftest of the restore path).

## Pre-existing findings (max 5)

1. Reference fixed pool serializes the 4th of 4x33K sessions (TTFT +16.2 s, rotating session);
   any rebase must re-size the pool for 4x33K KV or the 4-session batch wall regresses
   (55.3 s vs our 37.3 s).
2. Per-stream concurrent decode at 33K context is a tie between the two engines (40.69 ref vs
   40.97 ours, −0.7%, inside noise): the reference package's aggregate edge at this shape is
   structural, not computational.
3. Reference solo-decode rate (~80 tok/s) is ~2x its 3-concurrent per-stream rate (~40.7):
   4-stream decode at 33K context is heavily per-stream-bandwidth-bound on this card; a pool
   fix that makes the reference 4-concurrent would likely land near 4x~40 = ~160, i.e. near
   our number, not above it (prediction, not measured).
4. 16-token decode windows overstate rates by ~20% vs 256-token windows on this service
   (49.09→40.69 concurrent; 91.45→80.08 solo); short-window aggregates from refwin-20261214
   should not be quoted as decode rates.
5. Reference 3-way prefill TTFT varies ~20% between runs with different prior state
   (29.84 s refwin vs 35.6-35.9 s here); prefill timing comparisons across windows need the
   prior-state recorded.
