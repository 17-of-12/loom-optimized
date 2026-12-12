# bench8/apu-two-20261212 — the APU bench, two pre-registered windows (C2 arm-B v2, then C1 repaired)

**Dispatch:** L1 — "you own the APU bench. Two windows that are both ready and pre-registered: C2
(now loadable) then C1 (fixtures rebuilt). Rehearse each arm before measuring — the mechanism exists
now."
**Worktree:** `bench8/apu-two-20261212` at `/home/austinsr/wt/bench8` (branched from `master`
`3b62878`)
**Box:** `austinsr@192.168.6.143` (strix-play), the Inkling card; units `loom-serve-apu` +
`loom-pool-guard-apu`, :8402. GPU 0 (someone else's workload) never touched.

| window | plan | status | verdict |
|---|---|---|---|
| **C2** — arm B re-pinned to v2 `3e9165f7…` | `tools/c2/c2-counter-20261212` (plan v2) via `c2/window/plan.json` | **run complete** 06:14:00Z → 07:26:00Z (72 min) | **FAIL** — G1 content: the race falsifier fired; G2 speed **PASS** (ratio 0.99905), G3 pool **PASS** (Δ 0.0000 GiB), G4 program **PASS** |
| **C1** — arm B `e47eac5e` (repaired merged layout) | `tools/c2/c1-fixtures-20261212/work/window/plan.json` v3 | **attempted** 07:31:13Z → 07:37:57Z, stopped by the rehearsal | **STOPPED, 0 measured rounds** — the probe-only rehearsal failed: arm B registers (`ready` 12.1 s, 289 commands, 4642 kernels, 0 errors) but answers `17 x 23` as `" User: 23 level: 23 …"` instead of `391`. Production restored and verified. The pre-registered wall-time prediction stays untested. |

---

# Window 1 — C2, arm B v2

**Artifacts (all committed in this directory):**

| artifact | path |
|---|---|
| pin verification (live re-hash of every pre-registered pin) | `c2/records/pin-verification-20261212.md` |
| pre-window g4-audit of the plan-deck arm-B program | `c2/records/g4-audit-armB-plan-deck-prewindow-20261212.json` |
| live abort test (run #1) — driver output, window.log, GATE.txt, rounds.jsonl | `c2/records/abort-window/`, script `c2/abort_test.sh` |
| live-unit fix (the preflight refusal and its repair) | `c2/records/live-unit-fix-20261212.md` |
| the window's own arm-B **probe-only rehearsal** (round-0 snapshot of `data/rounds.jsonl`) | `c2/records/rehearsal-rounds-20261212T0614Z.jsonl` |
| claim + launch script | `c2/take_box_and_run.sh` |
| the measured window's full pull (window.log, window-run.out, rounds.jsonl, `rounds/`, prompts-A/B, content-B-temp-1, content-B-temp-greedy, bar-decision, state, restore/, GATE.txt) | `c2/results-window/` |
| gate transcript | `c2/gates/gate-c2-20261212.txt` |
| staging script (files only, no service touched) | `c2/stage_windows.sh` |

## 1. Result

```
verdict: FAIL
[FAIL] G1_CONTENT   [PASS] G2_SPEED   [PASS] G3_POOL   [PASS] G4_PROGRAM
  arm A: 16 valid rounds, median decode 145.173 ms/tok, suspect none
  arm B: 16 valid rounds, median decode 145.088 ms/tok, suspect none
  pairs after suspect exclusion: 16 (rule needs 16)
  statistic: n=16 median(A)=145.173 median(B)=145.088 median(ratio B/A)=0.99905 bar<=1.00 -> meets; 9/16 pairs faster on B
  pool committed GiB: arm A max 39.9096 (n=48 samples), arm B max 39.9096 (n=48), |delta| 0.0000 GiB (tolerance 0.05)
  arm B program 3e9165f75fe2 (107477 lines): 8 count checks, 14 dead-def checks, merged kernel embedded verbatim=True
  note: the greedy pair also diverges -> the served bytes depend on the run, which is the pre-registration's pre-committed falsifier
  G1 content pair (arm B, temperature 1.0, 2 rounds x 4 rows): cached identical=False, 391 probe=True, race_falsifier=fired
```

**The question the dispatch asked was answered "no" by the falsifier it pre-committed.** The plan's
race falsifier says: if arm-B outputs vary run to run, the answer is no — stop and say so. They do
vary, and the *greedy* pair (temperature 0.0, the evidence-only pair) diverges too, which is the
strong form of the finding: at temperature 0 the same program and the same prompts served different
bytes on two rounds of the same window, and the `cached_tokens` for the four sessions differ between
the rounds (188413…188416 vs 188413…188416 in a different per-session arrangement).

| | arm A (production, `c8ab834b…`) | arm B (c2route v2, `3e9165f7…`) |
|---|---|---|
| valid rounds | 16 / 16 | 16 / 16 |
| decode median | 145.173 ms/tok | 145.088 ms/tok |
| per-pair ratio B/A | — | median **0.999048**, mean 1.000954, 9/16 pairs faster |
| pool committed max | 39.909561 GiB (48 samples) | 39.909561 GiB (48 samples), Δ 0.0000 |
| serve | rc 0, ok, 14 s, `registration=ready … commands=289 kernels=4642 errors=0`, probe `391` | probe-only 36 s + serve: `registration=ready after 12.1s … commands=289 kernels=4629 errors=0`, probe `391` |
| deck | `6db07d0a50da…` | `20dab588f4be…` |

The wall-time model priced the dispatch 2→1 change at 5-11 % and the emulator priced it at ~2.1×
wave-instructions. **Measured: 0.095 % (median), 9/16 pairs.** The arm is correct (G4 program
passes, the merged kernel is embedded verbatim, the pool is byte-identical) and it is not slower
(G2 passes its `≤ 1.00` bar), but the predicted win did not appear — and G1 says why the change
cannot be accepted at all: its outputs are not reproducible.

## 2. Pair table (16 adjacent pairs, from `results-window/rounds.jsonl`)

| pair | A ms/tok | B ms/tok | ratio B/A |
|---|---|---|---|
| 01 | 145.694 | 145.149 | 0.996259 |
| 02 | 144.034 | 144.091 | 1.000396 |
| 03 | 147.123 | 143.862 | 0.977835 |
| 04 | 144.947 | 144.754 | 0.998668 |
| 05 | 145.984 | 145.572 | 0.997178 |
| 06 | 144.517 | 144.912 | 1.002733 |
| 07 | 143.990 | 147.121 | 1.021745 |
| 08 | 145.213 | 145.026 | 0.998712 |
| 09 | 145.619 | 145.461 | 0.998915 |
| 10 | 144.309 | 144.810 | 1.003472 |
| 11 | 145.132 | 145.013 | 0.999180 |
| 12 | 146.582 | 144.281 | 0.984302 |
| 13 | 145.647 | 146.278 | 1.004332 |
| 14 | 144.641 | 147.787 | 1.021750 |
| 15 | 143.908 | 145.733 | 1.012682 |
| 16 | 145.702 | 145.281 | 0.997111 |

## 3. The rehearsal (the new contract), and what it cost

`docs/WINDOW-LOAD-REHEARSAL.md` — probe-only load of arm B before any measured round. The window
did it itself, and the artifacts are `rec=probe` in `c2/records/rehearsal-rounds-20261212T0614Z.jsonl`
(the pre-window snapshot) and the full log in `c2/results-window/window.log`:

```
[06:14:00Z] preflight: PASS
[06:14:00Z] snapshot: /home/austinsr/apu-two-20261212-c2/data/restore (sha sidecar written)
[06:14:00Z] probe B: serve_deck.sh --probe-only /home/austinsr/loom-decks/inkling-apu-pool64-c2route.json inkling-apu-pool64-c2route 64gib c2-probe-B
[06:14:36Z] probe B: rc=0 ok=True (36s)  … registration=ready after 12.1s (commands=289 kernels=4629 errors=0)
             completion probe: 17 x 23 -> '391'
             probe-only: arm served and verified; restoring the pre-c2-probe-B units
             OK-PROBE … REVERTING to the pre-c2-probe-B units
[06:14:36Z] serve A → [06:14:51Z] warm A (4 prompts, 191996 tokens each; budget epoch stamped)
[06:29:31Z] block A (16 rounds) → 06:48:00Z bar-decision A → [06:48:15Z] g4-audit B → [06:48:18Z] warm B
[07:03:03Z] block B (16 rounds) → [07:21:40Z] g4-audit B (post-block; the record the gate reads)
[07:21:42Z] G1 content pair on arm B (temperature 1.0) → [07:23:43Z] supplementary greedy pair
[07:25:44Z] final restore → [07:25:59Z] restore-check: PASS → [07:26:00Z] window end (exit=0)
```

The rehearsal cost 36 s and it is what told us the v2 program loads the way the counter campaign
recorded (`ready t=12s`, `391`) instead of discovering it after 40 minutes of arm A.

## 4. Restore verification

* snapshot at 06:14:00Z: `results-window/restore/shas.txt` → serve `7f0f25a92c63…`, guard `f874e066…`,
  production deck `6db07d0a…`;
* final restore 07:25:44Z → `serve_deck.sh … c2-restore rc=0 ok=True (15s)`, new `ExecStart` =
  `--model=…/inkling-apu-pool64-d3-rebased.json … --memory_bytes=64gib`, `registration=ready after
  12.0s`, `commands=289 kernels=4642 errors=0`, probe `17 x 23 -> '391'`;
* `restore-check: PASS  program_sha256=c8ab834b…  registration=ready 391=True readyz=200
  holders=[{'pid': 2040215, 'cmd': 'loom-serve'}] main_pid=2040215` — one holder, the unit's own
  process; the guard unit is `active` again (the window stops it while serving and restarts it after).

## 5. The live-unit fix (why the first abort run refused to start)

The abort test run at 05:27:13Z passed every preflight check except `serve_has_device_profiling:
true`: another lane's `f2-profile` cells had left `--device_profiling_*` flags in
`/etc/systemd/system/loom-serve-apu.service`, and `serve_deck.sh` copies them forward forever, so
*no* pre-registered APU window could have started. Documented with the sha chain and the fix in
`c2/records/live-unit-fix-20261212.md`; filed upstream as pi-dispatch investigations
`916f0114fee3…` (the flag leak), `d553d555d0e5…` (that lane's `serve_deck.sh` has no flock, so its
deck swaps do not serialize with ours) and `4bb2afc8f275…` (C1's L1 fixture payloads are not in
git — see Friction). `c2/take_box_and_run.sh` is the claim script that waited for the other lane's
cell to end, re-installed the pinned unit and launched the window.

# Window 2 — C1 repaired (attempted, stopped at the rehearsal)

**Artifacts:** `c1/records/rehearsal-20261212.md` (the full account), `c1/records/box-tree-pre-bench8-20261212.txt`
(byte-identity of the pre-existing box tree before archiving it), `c1/records/g4c1-handoff{,2,3}.out`
(all three handoff logs), and the campaign's own pull `tools/c2/c1-fixtures-20261212/work/results-window/`
(`GATE.txt`, `rounds.jsonl`, `window.log`, `restore/`).

The short form: local gates re-verified (L1 12/12 PASS, both arm shas match plan v3, `gate_c1.py`
selftest 13/13) → staging needed two of its own bugs fixed before it could run at all (both fixed and
committed in `tools/c2/c1-fixtures-20261212/work/stage_c1f.sh`) → the probe-only rehearsal served the
arm-B deck and **failed**: `registration=ready after 12.1s (commands=289 kernels=4642 errors=0)` but
`completion probe: 17 x 23 -> ' User: 23 level: 23 level: 23 …'`, `FAIL: model did not answer 391`,
`FAILED-PROBE: reverted to the pre-c1-probe-B units`. The window then stopped itself (`probe B FAILED
- the treatment arm cannot load; window stops before spending card time`) and its gate reported
`verdict: FAIL · [FAIL] G1_PLAN · [PASS] G2_VALIDITY · [PASS] G3_PAIRING · [PASS] G4_BAR`, arm A 0 /
arm B 0 valid rounds. The dispatch's rule — "if the rehearsal itself fails, stop before measuring" —
is exactly what happened, so the pre-registered prediction (FAIL, `median(d)/median(A) = +0.4 %`,
−0.7 %…+1.6 %, ~9/16 positive) is **untested**, not contradicted. Production verified after the
revert: both units active, `ExecStart` → `inkling-apu-pool64-d3-rebased.json`, program
`c8ab834bde52…`, `/v1/models` serves it, and one real completion answers `391`.

---

## Friction

1. **No exclusivity mechanism for a single-APU box.** The lock lives inside `serve_deck.sh`, so it
   serializes *serve operations*, not *windows*. While `apu-swa1p-20261212` ran f2-profile cells
   (05:18:12, 05:32:17, 05:41:10 ok, 05:53:34 `ok=False`, 05:55:28→06:13 ok) my abort-test run #2
   took its unit backup at 05:53:47 — 13 s after their 05:53:34 attempt, which then reported
   `ok=False`; their next cell's serve at 06:13:20 and my claim backup at 06:13:48 are 28 s apart.
   Two orchestrators restarting the same unit seconds apart is exactly the pattern the v1 GPU-reset
   incident was filed for. A window should be able to declare the box
   busy for its duration in a way a second orchestrator can see (the pi-dispatch hub shows `total 0`
   active runs even when a lane is on the box — this session had to `pgrep` the box to find out).
2. **`npm`-less test invocation for C1's L1 from a fresh worktree** — `check_l1.py` defaults its
   fixture dir to a hard-coded worktree path (`/home/austinsr/wt/c1f/…`), so a check run from any
   other worktree silently checks *that* tree's fixtures (filed `4bb2afc8f275…`).
3. **`gate/derive.py --check` covers the v1 lanes but not `tools/c2/apu-two-20261212/`** — the
   check passes here (rc=0) but my lane's records produce no registry entries, so nothing in the
   rendered document binds the C2 numbers this session committed. Worth confirming whether the lane
   dir is meant to be added to the registry.
4. **`handoff.sh` hides the window's exit code.** Step 3 runs `timeout … ssh "…" | tail -40` and then
   reads `rc` from the pipeline, which is `tail`'s status — the log printed `window rc=0` while the
   window itself had exited 1 (`RESTORE PATH (window exit=1)`). A failed window is indistinguishable
   from a clean one in the handoff's own report. (Fix: `rc=${PIPESTATUS[0]}` / `set -o pipefail`.)
5. **C1's staging could not be re-run by its own author.** Two guards assumed a once-only run: the
   arm-B package guard accepted only the stale `bbdd8e01` pin or a missing package (so the shipped
   repair could never be re-staged), and the window-tree guard refused any existing tree even when it
   had no `data/`. Both fixed in `tools/c2/c1-fixtures-20261212/work/stage_c1f.sh`; the `data/`
   protection is kept in both cases.
6. **Nothing else.** The drivers, the poller and the gate behaved exactly as documented; no driver
   bug was found this session (the three v1-era driver defects were already fixed upstream).
