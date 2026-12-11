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
