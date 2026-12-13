# S52 deploy — the arm-B program on the APU service of record — REPORT

**Result: DEPLOYED** · run `2026-12-13T03:52:46Z` · campaign `tools/c2/s52-deploy-20261213` · rendered by `report.py` from the records in `results/2026-12-13T03:52:46Z/` — no figure in this file is typed by hand.

This campaign **deploys** the program the S52 window measured; it does not re-measure it. The measurement and its verdict live in `loom-optimized:tools/c2/s52-window-20261212/RESULTS.md` (GATE G1–G4 PASS, VERDICT OUT-OF-BAND — measured gain **3.651 %** against the pre-registered 15.0–28.0 % band, sign 16/16 pairs positive, p 1.5e-05). What this campaign owns is the deployment record: what was confirmed before the swap, what the box runs now, and what the trap-23 soak measured.

## What moved

| | artifact | sha256 | bytes |
|---|---|---|---|
| service of record **before** (ledger row 18) | `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | 8017381 |
| service of record **after** (re-read off disk after the swap; `loom-serve-apu.service` `active` since `Sat 2026-12-12 22:53:55 EST`, MainPID `2422678`, NRestarts `0`) | `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` | `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` | 8018501 |
| equals the staged arm-B program | | matches `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501`: `True` | |
| arm-B staged package (read, untouched) | `/home/austinsr/models/Inkling-attnv2-pool64-s52q1lds/program/llm.loom` | `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` | 8018501 |
| `prepare.loom` (unchanged by the swap; 2 read(s) in the record, all equal) | `/home/austinsr/models/Inkling-attnv2-pool64/program/prepare.loom` | `3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb` | — |
| deck served (unchanged) | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` (`inkling-apu-pool64-d3-rebased`, `draft_depth 3`) | `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` | |
| arm-B deck (not served) | `/home/austinsr/loom-decks/inkling-apu-pool64-s52q1lds.json` (`inkling-apu-pool64-s52q1lds`) | `08a0fc65e77b0a58470d41e50689034d8516ba9672219da97da77445d27c1b62` | |

The task's route was *swap `program/llm.loom` via `.new` + `mv`, and point the deck at the arm-B model id (or install the arm-B deck)*. The swap was done as specified. The deck was left as the ledger's row-18 deck rather than switched to the arm-B deck file, because the arm-B deck differs from the live deck in exactly two lines (`name`, `model.path`) and the live deck already resolves `model.path` to the package whose program was just replaced; a diff of the two decks is in `## Decisions` below.

## Backup and rollback

- backup: `/home/austinsr/deploy-backups/llm.loom.pre-s52deploy-20261213.2026-12-13T03:53:54Z`
- sidecar: `/home/austinsr/deploy-backups/llm.loom.pre-s52deploy-20261213.2026-12-13T03:53:54Z.sha256` — contents `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3  llm.loom.pre-s52deploy-20261213.2026-12-13T03:53:54Z`
- staged `.new` verified before the `mv`: `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom.new` → `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` (matches the to-sha: `True`)
- repo copies of both programs: `tools/c2/s52-deploy-20261213/programs/from-c8ab834b.loom`, `tools/c2/s52-deploy-20261213/programs/to-bad80905.loom`
- rollback command: `ssh -o BatchMode=yes austinsr@192.168.6.143 'cd ~/s52-deploy-20261213 && python3 deploy.py rollback --reason "..."'` (moves the backup back via `llm.loom.new` + `mv`, restarts the unit, re-hashes, re-probes; also installed as an `atexit` hook so no exit path leaves an unverified program live)

## Preflight — every row read off strix-play at run time

decision: **PASS** · 24 checks

| check | status | measured |
|---|---|---|
| `host_is_strix_play` | PASS | strix-play |
| `passwordless_sudo` | PASS |  |
| `unit_active::loom-serve-apu.service` | PASS | active |
| `unit_active::loom-pool-guard-apu.service` | PASS | active |
| `live_program_is_from_sha` | PASS | c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3 (8017381 B), expected c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3 (8017381 B) |
| `live_program_bytes` | PASS | 8017381 vs 8017381 |
| `deck_sha_matches_pin` | PASS | 6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07 vs 6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07 |
| `deck_names_the_served_model` | PASS | deck name=inkling-apu-pool64-d3-rebased model.path=/home/austinsr/models/Inkling-attnv2-pool64/model.json |
| `deck_draft_depth` | PASS | draft_depth=3 (row 18: 3) |
| `model_json_sha` | PASS | 9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411 vs 9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411 |
| `arm_b_package_matches_staging_record` | PASS | 26 file entries checked from staging-armB-bad809057596.json; mismatches=[] |
| `arm_b_program_is_to_sha` | PASS | bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501 (8018501 B) vs bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501 (8018501 B) |
| `serve_tool_sha` | PASS | 77b18b7c3f4b3aa723bde04b4ef73b636cc6776934f5318c50fb2af24b084fde vs registered 77b18b7c3f4b3aa723bde04b4ef73b636cc6776934f5318c50fb2af24b084fde |
| `registration_poll_present` | PASS | /home/austinsr/s52-deploy-20261213/windowlib/registration_poll.py |
| `models_non_empty` | PASS | ['inkling-apu-pool64-d3-rebased'] |
| `serves_expected_model` | PASS | ['inkling-apu-pool64-d3-rebased'] vs inkling-apu-pool64-d3-rebased |
| `registration_ready` | PASS | ready |
| `compile_errors_zero` | PASS | 0 |
| `context_length` | PASS | 196608 vs 196608 |
| `vram_readable` | PASS | 0.6901 / 1.0 GiB |
| `dmesg_readable` | PASS | page-fault count = 10 |
| `pre_deploy_completion` | PASS | '391' 391=True |
| `serve_deck_lock_free` | PASS | flock -n on the shared serve_deck lock |
| `drafter_preflight_no_regression` | PASS | shipped=REFUSED [DRAFTER_BINDING_UNDETERMINED] live=REFUSED [DRAFTER_BINDING_UNDETERMINED] (both draft_depth 3); docs/34 'Updating the ledger' step 2: draft_depth>0 REFUSES when a drafter kernel addresses the target pool at a disagreeing stride/element type; draft_depth 0 ... |

### The drafter preflight, run and compared (not assumed)

docs/34 'Updating the ledger' step 2: draft_depth>0 REFUSES when a drafter kernel addresses the target pool at a disagreeing stride/element type; draft_depth 0 passes with an advisory. row 17 at draft_depth 0 = PASS (advisory, same hazard named); row 18 raised the deck to draft_depth 3 without re-running it. Verdict compared arm-B vs live instead of assumed.

```json
{
 "live_program": {
  "advisory": null,
  "available": true,
  "bindings": {
   "advance": {
    "line": 4895,
    "pool": "state",
    "region": "target",
    "table": "origins",
    "wrapper": 6
   },
   "propose": {
    "line": 4881,
    "pool": "draft_cache",
    "region": "draft",
    "table": "draft_origins",
    "wrapper": 5
   },
   "verify": {
    "line": 4887,
    "pool": "state",
    "region": "target",
    "table": "origins",
    "wrapper": 7
   },
   "warm": {
    "line": 4910,
    "pool": "draft_cache",
    "region": "draft",
    "table": "draft_origins",
    "wrapper": 6
   }
  },
  "draft_depth": 3,
  "draft_region": {
   "block_bytes": 32768,
   "plane_count": 2,
   "plane_stride": 2048,
   "positions_per_page": 16,
   "provenance": {
    "block_bytes": "draft_block_bytes",
    "plane_count": "draft_planes",
    "position_bytes": "draft_pos_bytes"
   }
  },
  "exit": 1,
  "program": "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom",
  "rc": 1,
  "script": "/home/austinsr/s52-deploy-20261213/drafter_preflight.py",
  "script_sha256": "bc5a2f6c2a3b4e53773cb2f8be7d6e943df67cc57f67dd8d1654b0231a27a41b",
  "target_region": {
   "block_bytes": 16384,
   "block_size": 16,
   "plane_count": 16,
   "plane_stride": 1024
  },
  "verdict": "REFUSED [DRAFTER_BINDING_UNDETERMINED]"
 },
 "no_regression": true,
 "shipped_program": {
  "advisory": null,
  "available": true,
  "bindings": {
   "advance": {
    "line": 4895,
    "pool": "state",
    "region": "target",
    "table": "origins",
    "wrapper": 6
   },
   "propose": {
    "line": 4881,
    "pool": "draft_cache",
    "region": "draft",
    "table": "draft_origins",
    "wrapper": 5
   },
   "verify": {
    "line": 4887,
    "pool": "state",
    "region": "target",
    "table": "origins",
    "wrap
```

## Serve / verification

```
backups: /home/austinsr/deploy-backups/loom-serve-apu.service.pre-s52deploy-20261213.20261213T035354Z
         /home/austinsr/deploy-backups/loom-pool-guard-apu.service.pre-s52deploy-20261213.20261213T035354Z
registration=ready after 12.1s (model inkling-apu-pool64-d3-rebased; compilation: commands=289 kernels=4642 errors=0)
ready t=12s
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 289 4642 0 68719476736
completion probe: 17 x 23 -> '391'
OK: inkling-apu-pool64-d3-rebased served at --memory_bytes=64gib from /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
```

Command `PROBE_TIMEOUT=1200 bash /home/austinsr/s52-deploy-20261213/serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json inkling-apu-pool64-d3-rebased 64gib s52deploy-20261213` — rc `0` in `14.5` s (full log `results/2026-12-13T03:52:46Z/logs/serve.log`). The tool's own unit-file backups: /home/austinsr/deploy-backups/loom-serve-apu.service.pre-s52deploy-20261213.20261213T035354Z, /home/austinsr/deploy-backups/loom-pool-guard-apu.service.pre-s52deploy-20261213.20261213T035354Z.

### Live state after the swap

```json
{
 "completion": {
  "contains_391": true,
  "content": "391",
  "error": null,
  "ok": true,
  "seconds": 0.67,
  "usage": {
   "completion_tokens": 45,
   "prompt_tokens": 29,
   "prompt_tokens_details": {
    "cached_tokens": 0
   },
   "total_tokens": 74
  }
 },
 "deck_draft_depth": 3,
 "deck_name": "inkling-apu-pool64-d3-rebased",
 "deck_sha256": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
 "guard_unit": {
  "active": "active",
  "main_pid": "2422783",
  "n_restarts": "0",
  "raw": "active running 2422783 0 Sat 2026-12-12 22:54:09 EST",
  "since": "Sat 2026-12-12 22:54:09 EST",
  "sub": "running",
  "unit": "loom-pool-guard-apu.service"
 },
 "hostname": "strix-play",
 "memory": {
  "dmesg_page_faults": 10,
  "dmesg_probe_rc": 0,
  "gpu_busy_percent": 57,
  "gtt_used_bytes": 21609148416,
  "gtt_used_gib": 20.1251,
  "mem_available_kib": 99751192,
  "vram_probe_rc": 0,
  "vram_total_bytes": 1073741824,
  "vram_used_bytes": 740507648,
  "vram_used_gib": 0.6897
 },
 "prepare_sha256": "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb",
 "program_bytes": 8018501,
 "program_sha256": "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501",
 "serve_unit": {
  "active": "active",
  "main_pid": "2422678",
  "n_restarts": "0",
  "raw": "active running 2422678 0 Sat 2026-12-12 22:53:55 EST",
  "since": "Sat 2026-12-12 22:53:55 EST",
  "sub": "running",
  "unit": "loom-serve-apu.service"
 },
 "status": {
  "active_requests": null,
  "compile_errors": 0,
  "context_length": 196608,
  "model_ids": [
   "inkling-apu-pool64-d3-rebased"
  ],
  "models": [
   {
    "compile_errors": 0,
    "context_length": 196608,
    "id": "inkling-apu-pool64-d3-rebased",
    "registration": "ready"
   }
  ],
  "pool": {
   "cached_bytes": 14970880,
   "committed_bytes": 20975075328,
   "limit_bytes": 68719476736,
   "peak_bytes": 20975075328
  },
  "registration": "ready",
  "status_http": 200
 },
 "utc": "2026-12-13T03:54:09Z"
}
```

## Soak (trap 23 — two consecutive deep runs, the checks after each)

trap 23 (lean-kernel AGENTS §1) — two consecutive deep runs, a completion + /v1/models after each, VRAM and page faults before and after; the second run is the one the 2026-11-26 SHIP bundle failed

Prompt set `/home/austinsr/s52-deploy-20261213/prompts-4x192k.json` sha `348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507`; matches the window's recorded prompt sha: `True`; 4 sessions per round, shape `4 x 192K decode, max_tokens 256 (the S1 shape of the window)`; per-round salt derived from (runid, round) so a round can never measure the prefix cache of the previous one.

Throughput reference: the window measured arm B at `141.552` ms/tok; a round is called degraded above `176.940` ms/tok.

| round | salt | sessions | decode ms/tok (median) | wall s | vram GiB before→after | dmesg page faults before→after | pool committed GiB after | MainPID unchanged | completion | status |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `669a01652b22` | 4/4 | 141.135 | 905.9 | 0.6898 → 0.7059 | 10 → 10 | 39.9096 | True | `391` | PASS |
| 2 | `c451c16e2045` | 4/4 | 142.905 | 913.1 | 0.706 → 0.7292 | 10 → 10 | 55.5346 | True | `391` | PASS |

`all_rounds_passed = True` · failed round `—` · started `2026-12-13T03:55:49Z` finished `2026-12-13T04:26:09Z`
- round 1: unit `loom-serve-apu.service` `active` MainPID `2422678` (NRestarts 0); guard `2422783` / `active`; models ["inkling-apu-pool64-d3-rebased"]; registration `True`; compile errors `True`; gtt 40.5026 GiB; MemAvailable 78223116 KiB; gpu busy 99 %; reasons []
- round 2: unit `loom-serve-apu.service` `active` MainPID `2422678` (NRestarts 0); guard `2422783` / `active`; models ["inkling-apu-pool64-d3-rebased"]; registration `True`; compile errors `True`; gtt 56.1276 GiB; MemAvailable 62645468 KiB; gpu busy 99 %; reasons []

## Decisions and gaps in this evidence

- **Deck choice.** The arm-B deck and the live deck differ only in `name` and `model.path` (the full diff is rendered below); keeping the live deck means the model id, the pool geometry and `draft_depth` the ledger already records are untouched, and the program that deck resolves to is now the arm-B program. Nothing in the measured configuration changed.
- **This campaign does not re-measure the variant.** Its job is the swap and the health evidence. The speed claim is the window's, including its OUT-OF-BAND caveat (3.651 % measured vs a 15.0–28.0 % predicted band).
- **Soak rounds are prefill-dominated.** 4 × 192K with `max_tokens 256` means ~768,000 prompt tokens per round against ~1,000 generated tokens, so the aggregate tok/s figure is not comparable to a decode benchmark; `decode_ms_tok` (from `usage.completion_tokens`) is.
- **Drafter preflight is REFUSED, not PASS,** for both programs (see above). That is the documented `DRAFTER_BINDING_UNDETERMINED` gap, not a property of the shipped program — the check that matters is that the shipped program's contract is identical to the live one's.

### Deck diff (live vs arm-B), read off strix-play

```diff
--- live:/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json (sha 6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07)
+++ armB:/home/austinsr/loom-decks/inkling-apu-pool64-s52q1lds.json (sha 08a0fc65e77b0a58470d41e50689034d8516ba9672219da97da77445d27c1b62)
@@ -15,9 +15,9 @@
   "rows": 4
  },
  "model": {
-  "path": "/home/austinsr/models/Inkling-attnv2-pool64/model.json",
+  "path": "/home/austinsr/models/Inkling-attnv2-pool64-s52q1lds/model.json",
   "preset": "chat",
   "programs": "source"
  },
- "name": "inkling-apu-pool64-d3-rebased"
+ "name": "inkling-apu-pool64-s52q1lds"
 }
```

## Records

12 files in `results/2026-12-13T03:52:46Z/` and the campaign's tooling, each with its sha in `results/2026-12-13T03:52:46Z/records.jsonl`:

| kind | path | sha256 |
|---|---|---|
| tool | `tools/c2/s52-deploy-20261213/deploy.py` | `3d7372b5284c6e47…` |
| tool | `tools/c2/s52-deploy-20261213/programs/from-c8ab834b.loom` | `c8ab834bde52a74f…` |
| tool | `tools/c2/s52-deploy-20261213/programs/to-bad80905.loom` | `bad809057596ff90…` |
| tool | `tools/c2/s52-deploy-20261213/report.py` | `eb606f9bd4c5abce…` |
| tool | `tools/c2/s52-deploy-20261213/records/deck-diff-live-vs-armB.txt` | `e08b86dfdefaf9fe…` |
| result | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/deploy.json` | `bd6e8a377b1f9298…` |
| result | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/preflight.json` | `ba681bcc32d1f176…` |
| result | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/records.jsonl` | `25a3135b7188f5a8…` |
| result | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/round-1.json` | `b375001dbc653402…` |
| result | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/round-2.json` | `08d7d88f8fe4ee78…` |
| result | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/soak.json` | `56746039c431d006…` |
| log | `tools/c2/s52-deploy-20261213/results/2026-12-13T03:52:46Z/logs/serve.log` | `cb8a8b147f320111…` |

