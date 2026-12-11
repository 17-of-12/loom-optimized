# L1 bench4 — C1 window (apu-c1-relbias-20261210) run 2026-12-11, and C2 status

Worktree `bench4/apu-c1-20261211` (HEAD `fa1be50`). Device strix-play (192.168.6.143), unit
`loom-serve-apu` + `loom-pool-guard-apu`, :8402, `--memory_bytes=64gib`.
Window executed: 2026-12-11 **22:30:20Z → 23:04:39Z** (34 min of the 240 min budget).
C1 verdict: **FAIL — arm B never served (the plan's DEPLOY-FAILED case). C1 closes.** No B data exists.
Production restored and verified. C2 **stayed gated** (see §5).

Window artefacts: `../c1-relbias-20261210/work/results-window/` (pulled from the box:
`window.log`, `rounds.jsonl`, `rounds/`, `prompts-A.json`, `bar-decision.json`, `state.json`,
`restore/`, `GATE.txt`); gate outputs mirrored here in `gates/` (`run-l1-rc-20261211b.txt`,
`l1-matrix-20261211b.txt`, `gate-c1-selftest-20261211b.txt`, `sha-checks-20261211b.txt`,
`GATE-window-20261211.txt`).

## 1. The three fixes — verified on the tree and on the live box (not taken on trust)

| claim | live evidence |
|---|---|
| `plan_version` is 2 | `work/window/plan.json` sha256 `23b23ce2353b…` — identical in the worktree, in HEAD, and staged on the box (`/home/austinsr/apu-c1-relbias-20261210/plan.json`); `"plan_version": 2` with the `reregister_note` (fix commit `742c64f`) |
| `arms.A.model` == live `/v1/status` id | plan `arms.A.model = inkling-apu-pool64-d3-rebased`; live `/v1/status` → exactly one model `inkling-apu-pool64-d3-rebased`, `registration: ready`, `compilation.errors: 0`, ctx 196608 |
| `service.production_deck` is the d3-rebased deck | plan `$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json`; live unit `ExecStart=… --model=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json … --memory_bytes=64gib`; deck sha256 `6db07d0a50da…`; `restore_command` names the same deck |
| stage script remote path absolute | `work/stage_c1.sh:20 REMOTE_HOME=/home/austinsr` → `HOSTDIR=/home/austinsr/apu-c1-relbias-20261210`, `SRC=/home/austinsr/apu-spanl1-lds-20261203`; every scp target uses `$REMOTE_HOME` (fix commit `c797c2e`). Staging ran end-to-end this session and printed `STAGE OK` |
| live package still hashes `c8ab834b` | `sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` = `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (also read back by stage step 1, by both preflights, by the arm-A swap records and by restore-check). Local `programs/base.loom` matches; `programs/variant.loom` = `bbdd8e01a197…` = registered arm B |

The three bench3 investigations are all **resolved** (`7df8b2e1` plan/live drift, `4596484e` scp
`$HOME`, `b5bc8fb1` C2 card-scope) — consistent with the fixes being in the tree.

## 2. Local gates (re-run from this worktree before the card was touched)

* `work/run_l1.sh` — 12 pre-registered shapes × 3 specs = **36 emulator runs, every one `rc=0`**,
  `runner overall rc=0` (`gates/run-l1-rc-20261211b.txt`).
* `work/check_l1.py` — **`OVERALL: PASS`**, all 12 shapes `PASS=True`, every output
  `pl=EXACT,pm=EXACT,po=EXACT`, slab NEAR(stable 1.064e-07…2.697e-07, bound 4e-6)
  (`gates/l1-matrix-20261211b.txt`).
* `work/window/gate_c1.py --selftest` — **`ALL EXPECTATIONS MET (12 cases)`**
  (`gates/gate-c1-selftest-20261211b.txt`).
* Staging (`work/stage_c1.sh`) → `STAGE OK`: arm-B package `bbdd8e01a197…` and arm-B deck
  `b975eddc816b…` created; arm B differs from arm A only in `program/llm.loom`.
* `python3 spanwin_c1.py --phase preflight` → **PASS** (v1 could not pass; this is the fix proving it).

## 3. The window (protocol order, from `data/window.log`)

```
22:30:20 preflight PASS → snapshot (data/restore/, sha sidecar) → serve A
22:30:34 serve A rc=0 ok=True (14.5 s)  ready t=12s registration=ready, probe 17x23 -> '391'
22:30:35 arm A fitted 4 prompts, tokens [191996 ×4], shas 6e1307931d 155b171156 87c5f0354d 9a540a02d3
22:44:57 arm A warm done wall=862.1s ttft=[827.5 817.0 827.8 823.5] cached=[0,0,0,0]  (the prefill, not counted)
23:03:11 block A: 16/16 valid rounds
23:03:11 bar decision: arm A n=16 median 143.801 ms mad 0.472 mad_ratio 0.0033 (bar fixed 0.025)
23:03:11 serve B (deck inkling-apu-pool64-c1relbias, rc=4 ok=False, 73.3 s)
23:04:24 serve B FAILED (deployment failure recorded)
23:04:24 RESTORE PATH (window exit=1) → 23:04:39 restore verified (serve_deck.sh path) → GATE
```

Arm B serve output: `ready t=12s registration=ready` · `status ctx/commands/kernels/errors/pool_limit_bytes:
196608 289 4644 0 68719476736` · **`FAIL: completion probe errored`** (urllib `RemoteDisconnected`) ·
`FAILED: reverted to the pre-c1-B units`. Kernel journal: `IREE HAL device event: type=driver_failure
severity=error … status=DATA_LOSS(15) backend_result=0x…9 message="gpu.event_wait"`,
`amdgpu: [drm] AMDGPU device coredump file has been created`, `amdgpu: GPU reset(11) succeeded!`,
`[drm] device wedged, but recovered through reset`. That is the trap-46 class; per the campaign rule
the GPU fault was **not** retried.

## 4. Pair table and analyzer verdict

| pair | A round (UTC) | A wall s | A decode ms/tok | B round | B decode ms/tok | d_i |
|---|---|---|---|---|---|---|
| P01 | A01 22:45:55 | 58.26 | 143.649 | B01 absent | n/a | n/a |
| P02 | A02 22:47:04 | 59.21 | 142.901 | B02 absent | n/a | n/a |
| P03 | A03 22:48:13 | 58.68 | 143.879 | B03 absent | n/a | n/a |
| P04 | A04 22:49:21 | 58.03 | 143.454 | B04 absent | n/a | n/a |
| P05 | A05 22:50:28 | 56.85 | 144.454 | B05 absent | n/a | n/a |
| P06 | A06 22:51:38 | 59.64 | 144.571 | B06 absent | n/a | n/a |
| P07 | A07 22:52:45 | 57.13 | 144.305 | B07 absent | n/a | n/a |
| P08 | A08 22:53:53 | 58.12 | 143.084 | B08 absent | n/a | n/a |
| P09 | A09 22:55:04 | 59.97 | 143.724 | B09 absent | n/a | n/a |
| P10 | A10 22:56:13 | 59.01 | 144.638 | B10 absent | n/a | n/a |
| P11 | A11 22:57:20 | 57.09 | 144.400 | B11 absent | n/a | n/a |
| P12 | A12 22:58:27 | 57.11 | 143.932 | B12 absent | n/a | n/a |
| P13 | A13 22:59:37 | 59.40 | 143.474 | B13 absent | n/a | n/a |
| P14 | A14 23:00:45 | 57.99 | 143.402 | B14 absent | n/a | n/a |
| P15 | A15 23:01:51 | 56.29 | 142.351 | B15 absent | n/a | n/a |
| P16 | A16 23:03:01 | 59.27 | 144.242 | B16 absent | n/a | n/a |

Every A row read back `program_sha256 c8ab834bde52…`; `bar-decision.json` arm A n=16, median
143.801 ms, mad 0.472, mad_ratio 0.0033.

`data/GATE.txt` (full copy in `gates/GATE-window-20261211.txt`):

```
gate_c1.py apu-c1-relbias-20261210 (plan_version 2)
verdict: FAIL
[FAIL] G1_PLAN   [FAIL] G2_VALIDITY   [PASS] G3_PAIRING   [FAIL] G4_BAR
  arm A: 16 valid rounds, median decode 143.80 ms/tok, suspect none
  arm B: 0 valid rounds, median decode n/a ms/tok, suspect none
  pairs after suspect exclusion: 0
  RESULT {"verdict": "FAIL", "reason": "G1: round B01 absent (no record at all); … B04 absent"}
```

The rule was not adapted (n≥16, median(d)>0, median(d)/median(A) ≥ 2.5 %, ≥13/16 positive). With
zero B pairs the fixed rule cannot be met: **C1 closes as FAIL / (by the plan's vocabulary)
DEPLOY-FAILED — arm B never produced a valid round.** The C1 wave-instruction claims (−13.05 % at
4 tokens, −5.29 % at 2048 positions, bit-identical 12/12) remain unmeasured at wall time, exactly
like the loop_ctrl precedent. Filed `376de3c1-4210-48b8-ade8-f5f1e1de737d` (arm-B GPU DATA_LOSS) and
`f9652af8-34ae-41a4-aeb4-7c3cf9e38f4e` (gate cannot render DEPLOY-FAILED on a serve-stage failure;
`check_g2_validity` returns the shared failure list, so G2 reads FAIL with no G2 findings).

## 5. Restore verification (step 4) — clean

Recorded at 23:04:39Z (`data/rounds.jsonl` rec=restore, `pass: true`) and re-checked live at 23:06–23:08Z:

* program sha `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (= registered arm A)
* `systemctl is-active loom-serve-apu` → **active**, `loom-pool-guard-apu` → **active**
* `/v1/models` → `['inkling-apu-pool64-d3-rebased']`; `/readyz` → **200**; `registration ready`, `compilation.errors 0`
* one real completion: restore-check `probe_17x23: "391"`, `probe_391: true`; a fresh live call at
  23:08:55Z returned `finish_reason=length`, `model=inkling-apu-pool64-d3-rebased`
* device held only by the unit: `fuser /dev/kfd` → pid 1854094 `loom-serve` uid 1001 == `MainPID 1854094`
* **unit file identical to the snapshot**: `/etc/systemd/system/loom-serve-apu.service` and
  `data/restore/loom-serve-apu.service` both `sha256 7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5`
  (`diff` → IDENTICAL); guard unit also IDENTICAL
* journal: 73 kernel `amdgpu` lines since window start, **all** from the arm-B fault (coredump + `GPU
  reset(11) succeeded` at 18:03:37–18:04:04 EST); **1** kernel line and **0** error/failed/DATA_LOSS
  unit-log lines after the restore (23:04:39Z → 23:08:35Z)
* `serve_deck.sh` backups present and never overwritten: `…pre-c1-A.20261211T223020Z`,
  `…pre-c1-B.20261211T230311Z`, `…pre-c1-restore.20261211T230424Z` (+ `shas.*` sidecars)

## 6. C2 — stayed gated (step 5)

The task names `tools/c2/c2-route-20261210/CARD-WINDOW-PREREG.md`. That window is **card-scoped**:
it stops `loom-serve-gfx12` on the casper R9700 card, holds GPU 0 / `loom-serve-qwen35` /
`casper-gpu-api` untouched, sets arm A = card program `113c95b7…`, L1 on `gfx1201_r9700`, and its own
Stop rule states that "a card window is never dispatched to a lane whose boundary forbids the machines
this file names". This dispatch's boundary is strix-play only / no casper, so G1–G4 cannot be honoured
as written — and the rule is to stop rather than adapt. (Same conclusion as bench3; that investigation
`b5bc8fb1` is resolved, and the lane's answer — `APU-WINDOW-PREREG.md`, pre-registered 2026-12-11 for
an APU-only boundary — still requires an arm-B program built on the repo host whose sha256 must be
recorded in the file before the first serve; no such sha is recorded, so the APU-side C2 window has no
pre-registered arm B to serve either.) **No C2 gates were run; C2 stays gated.**

## Friction

* The task's `D=…/tools/c2/apu-c1-20261211` does not exist in the tree (the C1 campaign dir is
  `tools/c2/c1-relbias-20261210`). I created `apu-c1-20261211/` as this session's report dir and left
  the window data in the pre-registered `…/c1-relbias-20261210/work/results-window/`, where `handoff.sh`
  step 3 pulls it.
* `work/run_l1.sh` and `work/check_l1.py` hardcode `D=/home/austinsr/wt/c1/…`, so running them "from
  the worktree" still reads/writes the c1 worktree's fixtures and `results-l1`; the worktree's own
  `fixtures/` holds only the 39 `spec.json` files (the generated inputs/outputs/golden live in wt/c1).
* `run_l1.sh` is not executable in the worktree (`-rw-rw-r--`), so `./run_l1.sh` fails; `bash run_l1.sh`
  works. Called with no arguments it also sweeps the two unregistered debug fixtures (`span-far-dbg`,
  `span-far-x`, both `rc=1`); the pre-registered/handoff matrix is the 12 named shapes — that is what I ran.
* **The abort test was not run as a separate pre-window step.** The launch ran the real protocol
  (the driver has no abort mode — the abort lives in `run_window_c1.sh`'s EXIT/INT/TERM trap). The trap
  then fired for real (`serve B FAILED → RESTORE PATH (window exit=1) → restore verified`), so the
  restore-on-every-exit-path contract was proven by the window itself rather than by a simulated abort.
* Timezone trap while verifying journal lines: `journalctl --since '2026-12-11 22:30:00'` is read in
  box-local (EST), not UTC; the first check silently returned 0 lines until re-run with `--since @<epoch>`.
* `c8ab834b` is registered in `plan.json` as `$HOME/…` strings; `spanwin_c1.py` expands `$HOME` itself,
  so this works, but the plan still mixes `$HOME` (plan) with absolute paths (stage script).

## Pre-existing findings

Filed this session (all category `loom-optimized`, all read-backs):
* `376de3c1-4210-48b8-ade8-f5f1e1de737d` — C1 arm-B program `bbdd8e01` wedges the iGPU on the first
  completion (`DATA_LOSS(15)` / `gpu.event_wait` → `GPU reset(11)`), which is what ended the window.
* `f9652af8-34ae-41a4-aeb4-7c3cf9e38f4e` — `gate_c1.py` cannot report DEPLOY-FAILED when serve B fails
  before block B (no per-index B records; `verdict()` returns FAIL first) and `check_g2_validity`
  returns the shared failure list so G2 renders FAIL with zero G2 findings.

Referenced, already resolved by the fixes this task verified: `7df8b2e1` (plan/live arm-A drift),
`4596484e` (stage `scp $HOME`), `b5bc8fb1` (C2 card-window scope vs an APU-only dispatch).
Carried over from `apu-night-20261210`: `58e4d8f5-91cd-4548-8b51-97613e1e5dec` (loop_ctrl-par records).
