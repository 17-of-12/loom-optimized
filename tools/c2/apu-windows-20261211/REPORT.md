# APU windows 2026-12-11 (bench3) — C1 and C2: STOP per pre-registration rule

Session on worktree `bench3/apu-windows-20261211` (HEAD 0d1eaf9), 2026-12-11 ~06:29 UTC.
Dispatch: two pre-registered windows in order, C1 (rel-bias hoist) then C2 (merged route),
"restore discipline over speed". Outcome: **window 1 STOPped before the A/B swap; window 2
follows its gating condition.** No service action was taken; production is exactly as found.

## Window 1 (C1) — local gates, all PASS (gates/ committed here)

* `work/run_l1.sh` full matrix, 36 emulator runs: all 12 registered shapes `rc=0` on
  `base/spec.json`, `variant/spec_producer.json`, `variant/spec.json` (the two unregistered
  debug fixture dirs `span-far-dbg`, `span-far-x` exist in the c1 worktree and are not part
  of the pre-registered matrix; handoff names exactly the 12).
* `work/check_l1.py` on the 12 shapes (`gates/l1-matrix-20261211.txt`): **OVERALL: PASS**,
  every output `pl=EXACT, pm=EXACT, po=EXACT` (n_diff = 0 at every shape); slab vs golden
  NEAR(stable <= 2.7e-7, bound 4e-6). E.g. span-4tok: `pl=EXACT,pm=EXACT,po=EXACT
  PASS=True`; swa-span-long identical form.
* sha checks vs `work/window/plan.json` (`gates/sha-checks-20261211.txt`):
  arm A `c8ab834bde52` OK, arm B `bbdd8e01a197` OK.
* `work/window/gate_c1.py --selftest` (`gates/gate-c1-selftest-20261211.txt`, byte-identical
  to the committed selftest): `ALL EXPECTATIONS MET (12 cases)`.

## Window 1 — why it STOPped instead of running (verified, not inferred)

1. **The pre-registration names a production that is not the live one.** plan.json (7dc06d5,
   and byte-identical in the c1 worktree) registers arms.A as deck `inkling-apu-pool64.json`
   / model **`inkling-apu-pool64`**. The live unit (mtime 2026-12-08) serves
   `--model=.../inkling-apu-pool64-d3-rebased.json`; `/v1/status` and `/v1/models` list
   exactly one model, **`inkling-apu-pool64-d3-rebased`** (registration `ready`, 0 compile
   errors, `/readyz` 200). `spanwin_c1.py` preflight requires a `/v1/status` model whose id
   equals arms.A.model → `mm=None` → registration != "ready" → **preflight FAILS as written**
   (every other preflight input verified green live: units active/active, no
   `--device_profiling` flag, program sha `c8ab834b…` == registered arm A,
   `--memory_bytes=64gib`, single /dev/kfd holder == MainPID, MemAvailable 98 GiB > 40).
   The two prior rounds (apu-bench-20261210 partB, apu-night-20261210 jobB) both registered
   the correct d3-rebased deck — the C1 plan was templated from the older window. The
   **package itself did not move**: both decks point at `~/models/Inkling-attnv2-pool64`,
   whose `program/llm.loom` hashes `c8ab834bde52…` — the task's program of record.
2. **Running handoff anyway would move production.** `phase_serve --what restore` uses
   `plan.service.production_deck` (the d0 deck): any exit path of the window — including a
   preflight-failure abort — rewrites `/etc/systemd/system/loom-serve-apu.service` to the d0
   deck and restarts, changing the live config (draft_depth 3 → 0). The dispatch boundary
   says *no production deploy*; its rule is *stop rather than adapting*.
3. **Staging itself is also broken as written** (executed live, 01:28 EST):
   `stage_c1.sh` `scp ... 192.168.6.143:$HOSTDIR/` passes the literal `$HOME` — OpenSSH
   10.2 sftp backend does not expand it → `scp: remote mkdir "$HOME/apu-c1-relbias-20261210/":
   No such file or directory`. The pre-registered handoff has never completed staging on this
   box (the only artifact is the empty dir its own mkdir created; arm-B package absent,
   confirmed). A script bug-fix is still a change to the shipped protocol files; not applied.

## Window 2 (C2) — not run, two independent blocks

* Gated on "window 1 restored clean" — window 1 never ran.
* `c2-route-20261210/CARD-WINDOW-PREREG.md` registers the window **on the R9700 card**
  (stop `loom-serve-gfx12`, GPU 0 / `loom-serve-qwen35` / `casper-gpu-api` untouched, arm A
  = card program `113c95b7…`, L1 on `gfx1201_r9700`, arm B re-derived from the card's own
  route family — "the APU kernel is not ported blind"), and its Stop rule says the card
  window is dispatched only by a lane with card access. The dispatch bound the session to
  strix-play and forbids casper; the campaign dir holds L1 material only (no APU-side window
  script). G1–G4 are not executable from an APU-only scope.

## The one-line answer on the wave-instruction axis (this part)

Unchanged and still unbought: the 13 % bit-identical C1 cut and the −1-dispatch/2×-instruction
C2 trade are both **still pre-registered hypotheses** — this part's wave-instruction→wall-clock
mapping remains unmeasured (the loop_ctrl precedent shows a −13 % class can fail a 2.5 % bar),
so neither the instruction axis nor the spin-vs-dispatch question moves this round.

(Addendum below: the "13 %" figure was costed on `g_ink_attn_split_span`, which has 0 launch
sites in the deployed program; the launched family's measured cut is −12.7 % site-weighted.)

## Actions taken on the box (complete list)

Reads only: systemctl is-active, systemctl cat, /readyz, /v1/models, /v1/status,
sha256sum of the production program, fuser /dev/kfd, /proc/meminfo. Plus one
`mkdir -p ~/apu-c1-relbias-20261210` (empty, from executing the pre-registered
stage step). **No restart, no deck change, no arm-B package, no service unit touched.**

## Friction

* The C1 plan.json was templated from the apu-spanl1-lds-20261203 window and inherited its
  production deck + model id (d0) even though production had been d3-rebased since
  2026-12-08 — the lane verified the program sha (matches) but not the model id its own
  preflight queries. One grep against the live `/v1/status` at authoring time would have
  caught it; cost of the miss: a whole dispatch round (~8 h) consumed by STOP.
* `stage_c1.sh` had never actually been executed before this session — its scp `$HOME` bug
  proves the pre-registration shipped untested against the box it names. `handoff.sh`'s
  pull-side `$HOME` is only accidentally correct (local expansion happens to match).
* The task names its scratch dir `tools/c2/apu-windows-20261211` but the gates it asks to
  re-run live under `tools/c2/c1-relbias-20261210/work/` with worktree paths hardcoded to
  `/home/austinsr/wt/c1`; artifacts were mirrored into the task's D so the record survives.
* No fix to plan.json or stage_c1.sh was applied per the dispatch's stop rule; the fix
  belongs to the lane (re-register arm A, or move production back to d0) — both candidates
  are in the filed investigation, not silently chosen here.

## Pre-existing findings

Filed to pi-dispatch (all `loom-optimized`), each a read-back, not a remembered string:

* `7df8b2e1-05d1-4603-9c57-f0579a434100` — plan/live production registration drift
  (inkling-apu-pool64 vs inkling-apu-pool64-d3-rebased); preflight unpassable, restore path
  would move production to the d0 deck.
* `4596484e-b601-493b-b6a2-397738bcfe3b` — `stage_c1.sh` scp `$HOME` non-expansion
  (OpenSSH 10.2 sftp backend); the pre-registered staging has never run.
* `b5bc8fb1-d431-4718-bee4-123277840cb3` — C2 card-window PREREG targets the casper R9700
  card while dispatched from an APU-only, no-casper task; G1–G4 not executable in scope.

Carried over, still open from `apu-night-20261210/REPORT.md`: `58e4d8f5-91cd-4548-8b51-97613e1e5dec`
(loop_ctrl-par commits neither work/compile nor work/runs; records/compile.json hash swap).

## Addendum (2026-12-11, investigation b5cd434f-91dd-4a1f-a3c3-c84b172043b4) — launched-family cost; window spec ↔ arm A/B package pair

Filed from `docs/WALL-TIME-MODEL-20261211.md`: the "13 % bit-identical C1 cut" cited above was
computed on `g_ink_attn_split_span`, which has **0 launch sites** in the deployed program
(`tools/c2/c1-relbias-20261210/records/abi-wiring-20261211.json`). The actually-launched
C1-modified family is `g_ink_attn_split_swa` (80 sites), `g_ink_attn_split_swa_span` (80),
`g_ink_attn_split_span_q1/q2/q4` (32+16+16 = 64). It is now costed:

**`tools/c2/c1-relbias-20261210/records/emulator-cost-launched-20261211.json`** — 8 shapes × 3
bridge runs (gfx1151), all rc=0; HSACO sha256 re-verified against `work/hsaco-sums.json`
(the binaries the L1 matrix ran). `wave_instructions` delta per kernel:

| kernel | launch sites | short | long |
|---|---:|---:|---:|
| g_ink_attn_split_swa | 80 | −20.7 % | −22.3 % |
| g_ink_attn_split_swa_span | 80 | −11.9 % | −11.9 % |
| g_ink_attn_split_span_q1 | 32 | −4.3 % | −0.9 % |
| g_ink_attn_split_span_q2 | 16 | — | −1.5 % |
| g_ink_attn_split_span_q4 | 16 | — | −2.8 % |

Site-weighted (long shapes, 80/80/32/16/16): **−12.7 %** of the launched family's
instructions. Fixture context ≤ 2048 (the qN "long" shapes are pos 2000, not 192K); the true
192K per-kernel fraction is bracketed by the measured short→long trends (split_swa
increasing, swa_span stable, q1 decreasing). The old −13.05 % had the right order but the
wrong kernel.

**Window spec ↔ arm A/B package pair** (as pre-registered and as run):

* Window (`records/pre-registration-20261211.json`; plan v2 `work/window/plan.json`):
  4 rows × 192K decode (token band 191,500–192,000, max_tokens 256, T=1.0, context
  capacity 196,608), 16 rounds per arm, 16 adjacent A-B pairs; PASS iff n≥16,
  median(d)>0, median(d)/median(A) ≥ 2.5 % fixed floor, ≥13/16 pairs positive
  (one-sided exact p=0.0106); suspect rounds (>25 % from the arm median) excluded;
  gate `work/window/gate_c1.py` (sha `91223e5a…`), run via `work/handoff.sh`, which
  restores production on every exit path.
* Arm A (control): model `inkling-apu-pool64-d3-rebased`, deck
  `~/loom-decks/inkling-apu-pool64-d3-rebased.json`, package
  `~/models/Inkling-attnv2-pool64`, program sha `c8ab834bde52…` (== the deployed APU
  `llm.loom`).
* Arm B (treatment): model `inkling-apu-pool64-c1relbias`, deck
  `~/loom-decks/inkling-apu-pool64-c1relbias.json` (derived from the d3-rebased production
  deck so the treatment differs from arm A only in the program), package
  `~/models/Inkling-attnv2-pool64-c1relbias`, program sha `bbdd8e01a197…`
  (`variant.loom`).
* The stale d0 registration of plan v1 (7dc06d5) was re-registered on 2026-12-11
  (`records/pre-registration-20261211.json` reregistration block): the deck diff is name +
  `draft_depth` 0→3 only, the program sha is unchanged, and the restore path now matches
  live production. The dispatch-brief phrase "8K prefill + 128K decode 2x2" exists in no
  repo file or pi-dispatch table; the operative spec is the decode-only plan above.

**Effect on this report:** attribution changed, verdict did not. Under
`docs/WALL-TIME-MODEL-20261211.md` the wave-instruction axis is rank-5 (guard-only, never a
target) and the E45 deliverable-rate condition is unmet at 192K on gfx1151 (44 GB/s
measured, latency pole binds), so the −12.7 % family cut is still expected to buy
essentially no wall; the FAIL prediction (median(d)/median(A) ≈ +0.4 %, P(PASS) ≈ 0.15)
stands. A PASS with ≥13/16 pairs would still falsify the predictor ordering and would
still obligate the pre-committed qN-only attribution arm.
