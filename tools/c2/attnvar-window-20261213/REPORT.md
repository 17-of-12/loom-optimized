# REPORT — attnvar paired window 2026-12-13 (casper R9700, measure only)

Window: **attnvar-window-20261213** · host: casper `192.168.4.15`, GPU 1
(`amdgpu://GPU-df296ae94fa9916a`, R9700) · unit `loom-serve-gfx12` · port 8402.
Measure only — **no deployment**. Production restored and verified at window end.

## 1. Question

Do the two `g_ink_attn_split` variants change throughput of the live
`inkling-4x192k` workload (4 concurrent sessions × ~32k prompt tokens,
256 decode tokens), relative to the stock program?

| arm | file | sha256 | change vs stock |
|---|---|---|---|
| A (stock) | `stock.loom` | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | = live program (byte-identical) |
| B (v1) | `v1.loom` | `eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5` | one def: `vector<16xf32>` subgroup reduce per 16-token page |
| C (v2) | `v2.loom` | `9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343` | one def: wave-0 LDS staging of a 16-token K/V page, `pipeline(16)` |

Correctness was already established upstream (`attnvar-20261202/check_result.json`:
A/B/C stock·v1·v2 PASS on cases A/B/C; negative controls v1bad/v2bad FAIL) and
was not redone.

## 2. Design (pre-registered in PLAN.md, frozen analyzer, both committed
before the first measurement)

- 17 interleaved cycles, each `(A, B, C)`; **every slot** starts from a fresh
  service: pinned drop-in install (sha-pinned, byte-verified) + `systemctl
  restart`, so every measured run is on an empty pool with a cold start.
- Cycle 1 = warm-up, discarded. Cycles 2..17 = 16 measured pairs per arm.
- Undrafted deck (`deploy-fp8-4x192k-big.draft0.json`, sha
  `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516`,
  `draft_depth 0`, `context_capacity 196608`, `max_tokens 8192`), so every arm
  serves the same model id `inkling-fp8-4x192k` — the only thing that changes
  between arms is the program file.
- Workload: 4 fixed prompts (calibrated to **33,390 prompt tokens**, inside the
  shape gate [30000, 34000]), one 4-concurrent-session round of 256 decode
  tokens, `temperature 0.0`, `seed 7`. Metric: aggregate decode tok/s
  (sum of per-session tok_s).
- Decision (frozen in `analyze.py`, `--selftest` PASS 11 checks): per-pair
  ratios `r = arm/A` within each cycle; **SHIP** iff median(r) ≥ 1.025 and
  count(r>1) ≥ 13/16; **REJECT** iff median(r) ≤ 0.975 and count(r<1) ≥ 13/16;
  else **INCONCLUSIVE**. Falsifiers: CARD_FAULT (GPU-1 page-fault delta > 0 in
  any slot → halt, restore once, no retry), DRIFT (|median ratio of the A-arm
  early/late halves| > 0.02 → void), UNDERPOWERED (< 12 pairs).
- Cap: hard 240 min; projected-completion guard after each cycle.
- Safety: every exit path (normal, slot failure, cap stop, ERR, INT/TERM) runs
  the same final restore: saved production drop-in installed byte-verified,
  restart, program sha, prepare sha, unit, model id, real completion, VRAM and
  page-fault state — the same verification the smoke gate used.

Pre-measurement commits (all before any number was taken):
`9ee47ed` (plan + tools), `62123c7` (pin() nested-key fix), `823ec39`
(run_slot must swap first; `set -u` local fix; wait_ready requires a
registered model), `754ecb1` (verify_arm resolves the program from
`dirname(model.path)`). Each fix was caught by the pre-window smoke gate,
committed, re-scp'd sha-verified, and the smoke re-run — see §5.

## 3. Result (frozen analyzer output, `GATE.txt`)

Window **CLEAN**: CARD_FAULT=False, DRIFT=0.0011 (early med 164.07, late med
164.26), pairs B=(16,16) C=(16,16). All 51 slots rc=0.

| arm | median tok/s | min | max | median ratio vs A | wins (r>1) |
|---|---|---|---|---|---|
| A (stock) | 164.36 | 160.80 | 166.28 | 1.0000 | — |
| B (v1) | 163.79 | 160.38 | 165.41 | 0.9983 | 7/16 |
| C (v2) | 163.51 | 160.65 | 165.85 | 0.9945 | 6/16 |

Warm-up cycle 1 (excluded from the decision): A=161.58, B=163.99, C=166.84.

**FINAL VERDICT B (v1, `eecaa2dd…`): INCONCLUSIVE** — median(r)=0.9983,
count(r>1)=7/16, count(r<1)=9/16.
**FINAL VERDICT C (v2, `9f9f0426…`): INCONCLUSIVE** — median(r)=0.9945,
count(r>1)=6/16, count(r<1)=10/16.

Neither variant moved the 4×32k aggregate decode throughput by more than the
~1.5 % within-window spread (A-arm range 160.80–166.28 over 16 cold-start
slots). The per-pair table shows no directionality: B is above A in 7 of 16
cycles and below in 9; C in 6 of 16 and below in 10. At this workload's scale
(4 concurrent streams, 32k context, 256 decode tokens) the `g_ink_attn_split`
change is below the noise floor — the window cannot SHIP or REJECT either
variant, and by the pre-registered rule the honest verdict is INCONCLUSIVE.

## 4. Evidence chain (all on casper under `/home/austinsr/wt/attnwin/work/`)

1. **Pins** (independent of the window): live program `113c95b7…` /
   5,849,037 B; prepare `3a111c8a…`; production drop-in `7c5804bf…`; draft0
   deck `50b7453c…`; candidates `113c95b7…`/`eecaa2dd…`/`9f9f0426…`
   (5,849,037 / 5,894,310 / 5,855,509 B).
2. **setup_casper.sh PASS** (2026-12-13T19:52:52Z): scratch packages B/C
   (hardlink copies of the production package, only `program/llm.loom`
   swapped — `cp -al`), arm docs (deck with only `model.path` re-targeted,
   `draft_depth 0` verified), **fresh** production drop-in backup
   (`7c5804bf…` + sidecar; the stale Nov-25 `serve-variant-backup` was not
   used), four sha-pinned drop-ins (each = production drop-in with exactly one
   `--model=` re-targeted; device/pool flags preserved), `pins.json`.
3. **Calibration** (pre-registered exception, one request, no arm):
   `reps=1390 → prompt_tokens=33390` on production, inside the interior gate
   → `prompts.json` written, sha `9beebe04…` pinned.
4. **preflight.sh PASS** (2026-12-13T19:53:39Z): every pin re-verified
   (committed tooling shas, unit, production drop-in, backup, live/prepare
   shas, arm packages, docs, all four drop-ins, model id, prompts),
   selftests PASS (workload, analyze, serve-variant), card baseline
   (mclk 96 MHz idle, junction 34 C, VRAM 25.3 GB, **page faults cum 93**,
   PID 2024147), one production completion.
5. **Smoke gate** (§5): full swap→B→workload→restore cycle, PASS.
6. **Window** (2026-12-13 19:57:38Z → 20:44:34Z, ~47 min): 51 slots, all
   rc=0, every swap verified in-slot (program sha read from the running
   service's own deck, prepare sha, unit, model id, completion). Cap guard
   projected ≤ 4115 s of the 14400 s cap after every cycle. No slot failures,
   no retries.
7. **Final restore** (2026-12-13T20:44:34Z): production drop-in installed
   byte-verified, service restarted (PID 2097588), VERIFY PROD OK
   (program `113c95b7…`, prepare ok, unit active, model
   `inkling-4x192k-agent`, completion ok); evidence in `evidence/restore_final.json`.

## 5. Smoke-gate catches (the point of the gate)

Two pre-window smoke runs failed before any measurement, each caught and
fixed without touching production:

- **Smoke 1** (19:53Z): `run_slot` executed the workload without the pinned
  drop-in swap the design requires — the workload correctly 404'd (window
  model not registered) and the restore path then hit a `set -u` bug
  (multi-word `local` with interdependent expansion). Fix committed `823ec39`
  (swap first; `local` split; `wait_ready` requires a non-empty model list —
  trap 50: the ready line precedes registration).
- **Smoke 2** (19:55Z): swap B worked (ready in 20 s, model registered, v1
  program verified live) but `verify_arm` computed
  `model.json/program/llm.loom` (NotADirectoryError) — `model.path` is the
  model.json *file*; the program is at `dirname(model.path)/program/llm.loom`.
  Fix committed `754ecb1`.
- **Smoke 3** (19:56Z): **PASS** — SWAP B verified (program `eecaa2dd…` from
  the running deck), workload rc=0 (37 s wall, 4×33,390-token prompts, 256
  decode, `cached_tokens` all zero), FINAL RESTORE verified
  (program `113c95b7…`, model `inkling-4x192k-agent`, completion ok).

## 6. Post-window state (verified on the host)

- unit `loom-serve-gfx12`: **active**, PID 2097588
- drop-in: `7c5804bf…` (production, byte-identical to the saved backup)
- program: `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`
- prepare: `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`
- model id: `inkling-4x192k-agent`
- **GPU-1 page faults: 93 — identical to the pre-window baseline (93):** zero
  new faults across all 56 service restarts of the three smoke gates and the
  window (54 fully verified swaps + the 2 smoke-2 restarts whose restore
  completed before the verify-path fix)
- VRAM: 20.97 GB used (service-resident level), no co-tenants on the card
- scratch left on the host for provenance (nothing running, nothing
  registered): `pkgs/{B,C}` (hardlink copies, 0 extra disk), `backup/`,
  `docs/`, `dropins/`, `runs/`, `results/`, `prompts.json`, `pins.json`

## 7. Artifacts in this directory

- `PLAN.md` — pre-registered design (committed before the first measurement)
- `analyze.py` — frozen decision engine (`--selftest` PASS, 11 checks)
- `GATE.txt` — verbatim frozen-analyzer output (the decision)
- `per_pair.json` (in `evidence/`) — 32 analyzer rows: per-cycle A/B/C values,
  ratios, falsifier flags, verdicts
- `runs/` — 51 slots × (`summary.json`, `context.json` incl. per-slot
  pre/post GPU state and program sha, `stdout`)
- `evidence/` — driver.log, driver.stdout.log, window_meta.json,
  restore_final.json, pins.json, prompts.json, setup.log, preflight.log
- window tooling: `run_window.sh`, `workload.py`, `calibrate.py`,
  `setup_casper.sh`, `preflight.sh` (committed in the pre-measurement chain)

## 8. Numbers that must not be quoted from this window

- The smoke run's 163.91 tok/s on arm B is a single uninterleaved cycle on a
  cold service — discarded by the pre-registered design, not a window number.
- Per-slot A/B/C tok/s are instrument-specialization times of a fresh service
  each time; only the within-cycle ratios are decision-relevant (trap 32/33
  discipline).
- Nothing here justifies "v1 is 1.5 % faster/slower" — the per-pair ratios
  straddle 1.0 with 7 and 9 on either side; the verdict stands as written.
