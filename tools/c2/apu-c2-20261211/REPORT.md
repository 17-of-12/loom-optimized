# C2 on the APU — the second card window (bench6)

**Dispatch:** L1 — "you own the APU bench. Run the C2 window (pre-registered, ready), then window the
SWA LDS staging if its build is ready."
**Worktree:** `bench6/apu-c2-20261211` (commits `502f3d6` → `f8f9a94` → `e6142a4` → `df988d8` → `a932739`)
**Window:** 2026-12-12 **01:45:31Z → 02:34:32Z** (49 min of the 240 min budget), box
`x8182@strix-play` 192.168.6.143, GPU 0, unit `loom-serve-apu` + `loom-pool-guard-apu`, :8402
**Plan:** `work/window/plan.json` v1 — the measurement protocol, the arm-B pin set and the gate contract
come from `tools/c2/c2-register-20261211`; nothing in this window was invented (the one transcription
defect found in the plan field is documented under *Register drift*)
**Gate:** `work/window/gate_c2.py`, plan_version 1, **21/21** selftest cases
(`gates/gate-c2-selftest-20261212.txt`)
**Verdict:** **DEPLOY-FAILED** — arm A measured 16/16 valid pairs, **arm B never served**. Production
restored and verified. C2 cannot close on speed; it closes on the arm-B deploy failure below.

| metric | arm A (c1 program) | arm B (c2 program) |
|---|---|---|
| valid rounds | 16 / 16 | 0 / 16 (all 16 recorded as refusals) |
| decode median (ms/tok) | **145.207** | n/a |
| arm-A spread (mad / mad_ratio) | 0.824 ms / 0.567 % | n/a |
| paired ratio B/A (n=16) | — | not computable |
| pool_min gib | 48 samples (see `work/results-window/rounds/`) | 0 samples |
| pool_limit_bytes | 68719476736 | 68719476736 (deck is pool64; never reached) |
| program sha256 | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | `b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36` |
| deck sha256 | `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` | `20dab588f4bebbaa9a245f096e537dd549e597c0adb66ef226a0315b66f8e856` |
| serve | rc 0, ok, 14.4 s | **rc 4, not ok, 921.7 s** (`registration: failed`) |
| G1 / G2 / G3 / G4 | G1 **FAIL** · G2 **PASS** · G3 **FAIL** · G4 **FAIL** (verdict `DEPLOY-FAILED`) | |

Artefacts: `work/results-window/` (pulled from the box: `window.out`, `window.log`, `rounds.jsonl`,
`rounds/`, `prompts-A.json`, `bar-decision.json`, `state.json`, `restore/`, `GATE.txt`), the first
(abort-path) run in `work/abort-window/`, gate transcripts in `gates/`.

## 1. What was verified live before touching the card

Every pin was re-hashed against its producing record *and* against the live box before the card was
touched (the c1 campaign's own discipline — `apu-c1-20261211/REPORT.md` §1):

| pin | sources | value | result |
|---|---|---|---|
| `arms.A.program_sha256` | c2-register `work/armA/base.loom`, c1 `programs/base.loom`, the live `--model=` deck chain on the box | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | three sources + the live swap/restore readback agree |
| `arms.B.program_sha256` | c2-register `work/armB/armB-build.json`, `build_armb.py`, c1's `spanwin_c1.py` + `stage_c1.sh`, and the live `/home/austinsr/models/Inkling-attnv2-pool64-c2route/program/llm.loom` | `b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36` | four sources + the live file agree (7,869,466 B, 107,461 lines) |
| `arms.A.deck` / `arms.B.deck` | live `~/loom-decks/…d3-rebased.json`, live `~/loom-decks/…c2route.json` | `6db07d0a50da…`, `20dab588f4be…` | re-hashed by the snapshot at 01:45:31Z, then by restore-check |
| `arms.B.merged_kernel_file` | `c2-route-20261210/work/g_moe_route_bucket_split128i.loom` | `8b9a7cbaaa1e…` | staged into the window dir; embedded verbatim in the arm-B program (`gates/armB-program-audit-20261212.txt`) |
| pool arithmetic | `c2-register-20261211/records/pool-arithmetic.json`, `apu-bench-20261210/records/partA-divisor.json`, live `pool_limit_bytes` | `68719476736` | the register's `64 GiB / (plane + draft)` formula gives **3,355,440**; the live pool and both c1 records use the hybrid-attention divisor → **196,608**. The window used the live number (the one the gate compares against); the formula row is already a c2-register panel item. |
| arm-A round provenance | `work/results-window/prompts-A.json` | session shas `6e1307931d 155b171156 87c5f0354d 9a540a02d3`, 191,996 tokens each | byte-identical to the shas the c1 window fitted — the prompt generator is deterministic across campaigns |

`--phase preflight` returned **PASS** (hostname, both units active, the unit's `ExecStart` deck,
`pool_base_ctx_bytes == pool_limit_bytes == 68719476736`, device held only by the unit).

## 2. Register drift and driver defects (all found, all fixed, none invented)

| defect | how it was found | fix |
|---|---|---|
| `arms.A.program_sha256` in the plan was 160 hex chars (`…c04d46c9f02…`) — a duplicated `c`; no such program exists on the box | read the live package: `ls ~/models \| grep -c c8ab834b…c04d46c9f02…` → 0; the register, c1's plan and c1's `programs/base.loom` all say `…c04d46d9f02…` | `f8f9a94` — corrected the staged plan to the sha all four sources agree on, rather than normalising `program_path` from the bad sha |
| `--phase bar-decision` raised `KeyError: 'default'` **after** the 18-minute arm-A block (the C1-era code read `statistic.bar.default`; C2's plan carries `max_ratio`) | the first live run on the box (`work/abort-window/`) crashed on it and its trap restored production | `e6142a4` — reads `max_ratio` (falling back to `default`), and the docstring now states the file is arm A's variance record, not a second source of truth for the bar |
| `g4-audit` let a prefix match, so `kernel.launch @g_ink_moe_topk` also counted every `@g_ink_moe_topk_lv` site (reported 240 instead of 144 on the base program) | ran the audit's own counting logic against both committed programs | `df988d8` — word boundary added; re-verified: arm B → 96 / 48 / 0 / 96 + 1 / 1 defs + 14 dead defs with 0 live references (matches `armB-build.json` "36/36 PASS"), base → 144 / 96 / 96 / 0 |
| `--phase content` fired 4 requests at whichever model happened to be served and recorded four 404s | smoke-run in a scratch dir while arm A was served (`content B/smoke: 0/4 ok`, `error: HTTPError 404`) | `df988d8` — `readback()` now returns the served model name and `--phase content` refuses to fire if it is not the arm being measured |
| a content row that was never served was reported as a *content divergence* (race "fired") | the same smoke record | `df988d8` — unserved rows are excluded from the race verdict (the per-round "served N/M" check owns that failure); +1 selftest case → **21/21** |

## 3. Window 2 (the SWA LDS staging) — not windowed, and why

`tools/c2/apu-swastage-20261211/REPORT.md` Job 2 is **designed but not built**: its remaining-work list
starts at "build the staged program (patcher + `--expect-sha256`), compile both targets and paste
resources + occupancy, L1 byte-identity at short and long shapes, emulator wave-instructions/mix
before-after, then pre-register and run one 16-pair card window". No program sha, no L1 result, no
pre-registration exists — there is nothing to window against, and window 1 also has to close clean before
a second window may take the card. The `c2-rebase` `parameter_idle_ms=0` gate and the boundary rule
("the second variant is c2-register's arm B, not c2-route's arm B") were respected: this window served
exactly c2-register's arm B, whose program file on the box hashes `b3690433…` — verified, see §1.

## 4. The window, phase by phase (`work/results-window/window.out`)

| phase | start (UTC) | outcome |
|---|---|---|
| window start / preflight / snapshot | 01:45:31 | preflight PASS; `data/restore/` snapshot + sha sidecar written |
| serve A | 01:45:32 | `serve_deck.sh … d3-rebased.json … c2-A` rc=0 ok=True in 14.4 s (backups under `~/deploy-backups/…pre-c2-A…`) |
| warm A | 01:45:46 | 4 fitted prompts, 191,996 tokens each; warm round wall=874.0 s, ttft ≈ 829–840 s, `cached=[0,0,0,0]` (the prefill, not counted); budget epoch stamped |
| block A | 02:00:20 | **16/16 valid rounds**, one attempt each, ~69 s per round; decode 144.037 … 147.233 ms/tok |
| bar decision | 02:18:55 | written **before any arm-B round**: `bar 1.0`, `a_median_ms 145.207`, `mad_ms 0.824`, `mad_ratio 0.00567` |
| serve B | 02:18:55 | `serve_deck.sh … inkling-apu-pool64-c2route.json … c2-B` → **rc 4, not ok, 921.7 s** |
| deploy failure path | 02:34:17 | `deploy_failed` record + **B01…B16 refusals** backfilled (the c1-window fix, now proven on a real arm-B failure) |
| restore | 02:34:32 | `serve_deck.sh … d3-rebased.json … c2-restore` rc=0 in 14.3 s; **restore-check PASS**: program `c8ab834b…`, deck `6db07d0a…`, 64gib, both units active, readyz 200, `registration: ready`, `compilation_errors: 0`, `probe_17x23: "391"`, device held only by the unit |
| GATE | 02:34:32 | `verdict: DEPLOY-FAILED` (see §6) |

Re-verified after the fact (independent of the driver): `/v1/models` → `[('inkling-apu-pool64-d3-rebased','ready')]`,
`systemctl is-active loom-serve-apu loom-pool-guard-apu` → `active`, `active`. The **restore-on-every-exit-path
contract was proven twice**: once by the first run crashing on the bar-decision KeyError (`work/abort-window/`),
once by this window's arm-B deploy failure.

The 16 arm-A decode values (ms/tok, A01…A16), verbatim from `rounds.jsonl`:

```
146.142  147.010  144.453  144.379  144.388  145.382  145.811  146.565
145.651  145.425  147.233  144.037  145.033  144.065  144.815  144.359
```

## 5. Why arm B failed — the load error, not a scripting problem

`serve_deck.sh` polls `/v1/status` for `registration == "ready"` (900 s) and refused the model. The
captured status (stored in the `swap/B` record, `results-window/rounds.jsonl`) is:

```json
{"id": "inkling-apu-pool64-c2route",
 "loom": {"registration": "failed",
          "error": {"code": 12,
                    "message": "source operation `buffer.alloca.init` is not representable in a portable command schedule"},
          "preparation_duration_ns": 4600189689,
          "compilation": {"commands": 286, "kernels": 948, "reused_kernels": 2406, "entries": 3354,
                          "workers": 8, "errors": 0, "warnings": 0},
          "parameters": {"primary": {"phase": "failed", "pinned": false},
                         "image":   {"phase": "failed", "pinned": false}}}}
```

So the program **compiles** (`errors: 0`, 948 kernels) and **fails to prepare**: `buffer.alloca.init`
cannot be placed in a portable command schedule. The arm-B source has exactly **2 `alloca.init`
operations** (`armB-build.json`: "2 alloca.init", `workgroup_scratch_bytes: 5120`; counted in
`gates/armB-program-audit-20261212.txt`), and the merged `g_moe_route_bucket_split128i` kernel is what
introduced the workgroup scratch the pool64/base program does not have in that position. Arm A served the
same deck family in 14.4 s with `parameters.pinned` satisfied, so this is specific to the arm-B program,
not to the host, the deck, or the window.

This also settles what the c1 window left open: **c1 never measured an arm B either** —
`apu-c1-20261211/gates/GATE-window-20261211.txt` reads `verdict: FAIL`, `arm B: 0 valid rounds`, with
arm B's program there being `bbdd8e01a197…` (c1's own registered variant). The register's arm B for C2
(`b3690433`) has now been served once and the failure is diagnosable rather than mysterious. Filed as an
investigation (§7) so the fix lands in the register rather than in a re-run.

## 6. Gate output (`work/results-window/GATE.txt`)

```
gate_c2.py apu-c2-20261211 (plan_version 1)
verdict: DEPLOY-FAILED
[FAIL] G1_CONTENT
[PASS] G2_SPEED
[FAIL] G3_POOL
[FAIL] G4_PROGRAM
    arm A: 16 valid rounds, median decode 145.207 ms/tok, suspect none
    arm B: 0 valid rounds, median decode n/a ms/tok, suspect none
    pairs after suspect exclusion: 0 (rule needs 16)
    statistic: not computable (arm B produced no valid rounds; deploy_failed=True swap_B_failed=True)
  FAIL G4_PROGRAM: no g4_audit record: the live arm-B program was never audited during the window
  FAIL G1_CONTENT: no arm-B content record at the pre-registered temperature 1.0: the content pair was never taken
  FAIL G3_POOL: missing pool data (arm A samples 48, arm B samples 0)
  RESULT {"g2": "DEPLOY-FAILED", "gates": {"G1_CONTENT": "FAIL", "G2_SPEED": "PASS",
          "G3_POOL": "FAIL", "G4_PROGRAM": "FAIL"}, "verdict": "DEPLOY-FAILED"}
```

`G2_SPEED` passes because it audits the *record set* (16 A rounds, all recomputing valid, 16 B refusals,
3 swaps) — it found no record defect; the unusable statistic and the verdict are `DEPLOY-FAILED`, which is
what `statistic.bar` + the arms contract prescribe when arm B cannot be deployed.

## 7. Friction

* **The arm-B program's `alloca.init` never had an on-device readiness gate.** `armB-build.json` records a
  clean compile and the emulator counts, and the register pre-registered the window on top of that — the
  first time the program was actually loaded by `loom-serve` was inside a measured window, and the window
  burned its card time on it (arm A was still measured, so the run was not wasted, but no C2 pair ever can
  be). A 5-minute `--phase serve --what B --probe-only` rehearsal (serve the treatment deck, read
  `/v1/status`, restore) *before* pre-registering would have caught code 12 without a card window. Filed
  in §7.1.
* **`g4-audit` is only reachable on the success path.** `run_window_c2.sh` audits the live program after
  `serve` succeeds, so a failed arm-B serve leaves `G4_PROGRAM` unverifiable even though the program file
  is on disk and audit-ready. I ran the audit's exact checks offline instead
  (`gates/armB-program-audit-20261212.txt`, OVERALL PASS) rather than append a post-hoc record to a closed
  window's `rounds.jsonl`. The driver should audit the deck's program file on the failure path too.
* **The abort test was launched wrong and that cost a full arm-A block.** The first run went out as
  `cd DIR && setsid nohup bash run_window_c2.sh &`, which backgrounds the whole `&&` list — the follow-up
  `head window.out` ran in `$HOME`, so the intended `SIGTERM` was never sent and the run continued into the
  arm-A block, where it died on the bar-decision KeyError. Value-wise the trap was proven for real (that is
  what the abort test exists to prove); process-wise it was an accident. The lesson (use
  `cd DIR; cmd & echo $!`, never `cd DIR && cmd &`) is now how the second run was launched.
* **`serve_deck.sh`'s 900 s probe timeout is the wrong shape for a failing arm.** It burns the full 900 s
  before printing the reason, because it treats `registration: failed` as "not yet ready". The status
  object already says `failed` after ~4.6 s (`preparation_duration_ns`); an early exit on
  `registration == "failed"` would turn a 15-minute failure into a 15-second one.
* **Pool data is thin.** 48 poller samples for the warm round and 13 lines per measured round; `G3_POOL`
  compares minima, so an arm with 0 samples can only fail. See the c2-register panel row
  `plan_field_hygiene` and the divisor row already on file.

### 7.1 Investigations filed

| id | category | title |
|---|---|---|
| `fafa7fcc-8f4a-4981-80e0-9968f6806f95` | compile | arm-B program `b3690433` (c2-register) compiles but never loads: `buffer.alloca.init is not representable in a portable command schedule` (code 12) |
| `29bf04d1-d5a4-4a91-8d25-af08a5105411` | tooling | c2 window driver: `g4-audit` runs only when `serve` succeeds; audit the deck's program file on the failure path too |

Two notes on the filings themselves, stated rather than hidden: the first row shows `count: 2` because the
POST was replayed once after a response-parsing error (the endpoint upserts on `pattern_key` and increments
the count — it is one investigation seen twice, not two investigations). And verifying the create endpoint
left a throwaway `probe` row (`d04f187b-5b20-4576-90a1-a6db282b3f91`, title `probe-delete-me`): `DELETE`
needs the live admin key and the copy in `/home/user/projects/pi-dispatch/.env` is rejected (401), so it
could not be removed from here.
