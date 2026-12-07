# apu-armb-deploy-20261207 — arm B (`c8ab834b…`) deployed to APU production

| | |
|---|---|
| **decision** | **KEEP** (21/21 checks; `results/20261207T105049Z/decision.json`) |
| **deployed** | 2026-12-07 **10:51:14 UTC** (files installed), service serving from **10:51:25 UTC** |
| **soak** | two consecutive 4×60K workload runs, `10:53:55Z` and `10:54:04Z` |
| **P12 probe** | 2,336.2 tok/s vs arm B's registered 2,350.0–2,360.0 (−0.59%, gate 5 %) at `10:54:09Z` |
| **host** | strix-play (192.168.6.143, gfx1151) — `loom-serve-apu.service` + `loom-pool-guard-apu.service`, no other unit touched |
| **ledger** | `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` **row 17** (commit `4404fb3`; `docs/INDEX.md` regeneration + the four strix-play `doc-staleness-allow.txt` entries in `4c42ba7`); APU anchor `program=c8ab834bde52a74f…` |
| **rollback** | still available: `ssh -o BatchMode=yes austinsr@192.168.6.143 'cd /home/austinsr/models && rm -rf Inkling-attnv2-pool64 && cp -a /home/austinsr/deploy-backups/Inkling-attnv2-pool64.pre-armb.20261207T105049Z Inkling-attnv2-pool64 && sudo -n systemctl restart loom-serve-apu'` |

Evidence directory: `tools/c2/apu-armb-deploy-20261207/results/20261207T105049Z/`
(`preflight.json`, `drafter-preflight.json`, `backup.json`, `install.json`, `restart.json`,
`soak-1.json`, `soak-2.json`, `probe-p12.json`, `decision.json`), run log
`tools/c2/apu-armb-deploy-20261207/run-20261207T105049Z.log`. Driver commits: plan `1a201fe`,
fixes `cefe942`, `20261207 drafter --control` (see Friction).

## Pins (all read from the box, not from a document)

| artifact | sha256 | where |
|---|---|---|
| arm B staged package | — | `/home/austinsr/apu-rebase-batch-20261206/armb-swift` (18 files, `onbox/stage.json`) |
| arm B `program/llm.loom` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | 8,017,381 B; the honest program the speed window and the L2 ladder graded |
| arm B `program/storage.loom` | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` | the geometry `arena-geometry-check` passed against (docs/50 row L) |
| arm B `program/prepare.loom` | `3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb` | Swift-package prepare (not the casper `3a111c8a…`) |
| deck (unchanged) | `890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d` | `/home/austinsr/loom-decks/inkling-apu-pool64.json`; rows 4, context 196,608, `draft_depth 0`, `--memory_bytes=64gib`; `sha256sum` matches the `sha=` field of the APU anchor |
| **arm A** (rollback target) | `854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360` | 5,909,119 B, row 16's program; **verified by readback before the swap** (`preflight.json`) |

The task brief named `Inkling-attnv2-pool64-bf` as arm A's package; that directory is a staging
directory (no `model.json`, only a `program/` tree plus `model.json.bak`) and no deck references it.
The live package for model `inkling-apu-pool64` is `/home/austinsr/models/Inkling-attnv2-pool64`
(rows 15/16 and the APU anchor all agree), so the driver installed into that path — filed as
docs/50 row 17.

## Step 1 — preflight (all green)

```
2026-12-07T10:50:52Z preflight ok=True program=854354a3… reg=ready vram_gib=0.29 gtt_gib=19.15 dmesg=0
2026-12-07T10:50:53Z drafter preflight rc=0 ['drafter-preflight: PASS (advisory)']
```

`preflight.json` also records: `hostname = strix-play`, the **only** two loom units
(`loom-serve-apu.service`, `loom-pool-guard-apu.service`), the live deck sha equal to the anchor,
the deck→`model.path`→`program/llm.loom` sha equal to arm A, `/v1/status` registration
`ready` / context 196,608, the live `ExecStart`, and no other driver/window process running.

The vram reading on gfx1151 is the 1 GiB BAR aperture (0.29 GiB); the model's real residency is the
GTT (19.15 GiB at idle → 23.31 GiB while serving). The driver now reports both plus the resolved
PCI path (`0000:c5:00.0`) — the `000000e2…` string in the loom device URI is a device *id*, not a
PCI BDF (the sibling of AGENTS trap 43).

Drafter preflight (docs/34 "Updating the ledger" step 2, run on the exact bytes being installed):

```
drafter-preflight: PASS (advisory)
  target region : 16 planes, 1,024 B/position, block 16,384 (16 positions/page)  [storage.loom]
  draft region  : 2 planes, 2,048 B/position, block 32,768 (16 positions/page, own page-table copy)
  program       : llm.loom (sha256 c8ab834bde52a74f…)
  draft_depth   : 0
  drafter kernels: 26 total, 2 address a pool
  WARNING: the drafter DISAGREES with the region its stages are bound to — 2 finding(s):
    g_dsp_attn_split_full (line 59614) addresses the pool but its dispatching stage cannot be determined
    g_dsp_attn_split_full_v2 (line 59836) takes a pool launch parameter (%pool_arg) but makes no
                                       @g_kv_offset / @g_kv_offset8 call: its pool addressing is unverifiable
  Do NOT raise draft_depth on this package: its drafter would write the wrong region
  at the wrong pitch and corrupt attention silently.
```

`draft_depth 0` matches the deck (unchanged), so the advisory — not a refusal — is the correct
verdict, and it is the same F16-draster-vs-FP8-pool hazard AGENTS trap 42 records. **Do not raise
`draft_depth` on this package.**

## Step 2 — backup, then an atomic install of all 18 files

```
2026-12-07T10:50:53Z backup dir   /home/austinsr/deploy-backups/Inkling-attnv2-pool64.pre-armb.20261207T105049Z
2026-12-07T10:50:53Z backup file  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom.pre-armb.20261207T105049Z -> 9d0bbc3acce424ef6cf3990e267c60c14f1eeabccbd330e509aa5efc23123f14
2026-12-07T10:50:53Z rollback now: ssh -o BatchMode=yes austinsr@192.168.6.143 'cd /home/austinsr/models && rm -rf Inkling-attnv2-pool64 && cp -a /home/austinsr/deploy-backups/Inkling-attnv2-pool64.pre-armb.20261207T105049Z Inkling-attnv2-pool64 && sudo -n systemctl restart loom-serve-apu'
2026-12-07T10:51:05Z installed 18 files in 11.9s
2026-12-07T10:51:14Z verified: program c8ab834b… storage 5133094f… prepare 3450779e… all 18 files match the stage record
```

Backup: full `cp -a` snapshot of arm A's package (35 MB — arm A carried no `weights/*.gguf`; its
weights came through `weights.loom` + the `parameter` symlink, both preserved in the snapshot),
**plus** the in-package `llm.loom.pre-armb.<ts>` copy with a sha256 sidecar
(`9d0bbc3a…`), following the row-15/16 precedent. Both paths and the exact rollback command were
printed **before** the install and are re-printed in `decision.json`.

Install (`install.json`, `mismatches: []`): every file `cp -p` → `<file>.new` → `sha256sum`
compared with the stage record → `mv -f`. A file whose sha does not match aborts before the `mv`.
Verified a second time from the package side:

```
c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3  program/llm.loom
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  program/storage.loom
3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb  program/prepare.loom
ce2133116d7b9d18f9af5e620522cc310ab327d316a59e88ba1639935b3d9ebd  program/control.loom
746132fc59c158cd5d6b43a57275b023280675d97c1c477e1ec3b41ed7f66ded  head_weights.loom
9f1aa250572ffb5dd047e0d3b3209d008c2c85d2aec9f9fc394f758b2fb215e0  weights.loom
27085820413caa77715c5bc87a2e43850ea9dd785e8b8e038e00d25e729160fb  weights/Inkling-2-Mini-Swift-nvfp4-q8.gguf
24a82d722846cea1ff5058d88b146752c54769f71fbfdd6e321a4c20f1c4b355  weights/dspark-Inkling-2-Mini-Swift-q8.gguf
17bb58b57f7584516ba1412316339ec7af3cda58fab53bba8fdda665bdf39df1  weights/mmproj-Inkling-2-Mini-Swift-f16.gguf
+ model.json, model.json.lock, llm_config.json, program/service.loom, program/vision_{control,encoder,prepare,stages}.loom, tokenizer.json
```

## Step 3 — restart through the sanctioned route (`serve_deck.sh`)

`bash /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64.json inkling-apu-pool64 64gib armb` → `rc=0`

```
backups: /home/austinsr/deploy-backups/loom-serve-apu.service.pre-armb.20261207T105114Z
         /home/austinsr/deploy-backups/loom-pool-guard-apu.service.pre-armb.20261207T105114Z
--- new serve ExecStart:
ExecStart=/home/austinsr/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402
--- new guard ExecStart:
ExecStart=/usr/bin/python3 /home/austinsr/loom03/tools/loom-pool-guard.py --base http://127.0.0.1:8402 --unit loom-serve-apu --model inkling-apu-pool64 --interval 20 --min-mem-available-gib 10
ready t=9s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 93 2823 0 68719476736
completion probe: 17 x 23 -> '391'
OK: inkling-apu-pool64 served at --memory_bytes=64gib from /home/austinsr/loom-decks/inkling-apu-pool64.json
```

The script re-rendered both units from the production deck (deck sha unchanged, `--memory_bytes=64gib`
and `--pool_backing=elastic` preserved; it backed both unit files up itself — the two
`.pre-armb.20261207T105114Z` files above) and reverted them itself if any gate had failed.
Compile block `0` errors, context 196,608, pool limit 68,719,476,736 B = 64 GiB exactly as the deck
says, `391` correct at t=9 s — well past the "empty `/v1/models` at ~6 s" readiness trap, and
identical to the 93 commands / 2,823 kernels the L2 window's own arm-B deploy reported.

## Step 4 — soak (AGENTS trap 23: two consecutive runs, models + completion after each)

| run | sessions | wall | agg tok/s | per-session tok/s | `/v1/models` | completion | GTT before→after | MemAvailable | dmesg faults | journal error lines |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 4/4 | 147.7 s | 77.61 | 18.89 / 18.89 / 21.05 / 18.78 (TTFT 147.2–147.3 s) | `["inkling-apu-pool64"]` | `391` ✓ (45 tok) | 16.90 → 23.31 GiB | 96.30 GiB | 0 → 0 | 0 |
| 2 | 4/4 | 7.3 s | 78.20 | 19.04 / 19.05 / 18.88 / 21.23 (TTFT 6.7–6.8 s) | `["inkling-apu-pool64"]` | `391` ✓ (45 tok) | 23.31 → 23.31 GiB | 96.12 GiB | 0 → 0 | 0 |

Two things stated plainly rather than smoothed over:

* **r1 is a cold 4×60K prefill** (TTFT 147.2 s per session — consistent with the task's ~2 min
  figure for this shape). **r2's TTFT is 6.8 s** because `concbench.py` regenerates the same four
  deterministic sessions each call and `prefix_cache_capacity` is 16, so r2 was served from the
  warm prefixes r1 had just installed (4 rows cached again after the restart — the same fact row 16
  measured at cap 16). r2 therefore proves the served-from-cache path and the pool state, not a
  second cold workload; row 16's own 192K harness salts its prompts, this driver does not. Filed
  as docs/50 row 16.
* The decision gate is 4/4 sessions, non-empty `/v1/models`, a real arithmetic completion,
  MemAvailable ≥ the guard's own 10 GiB floor, and dmesg not worse — all true for **both** runs, so
  the warm r2 does not weaken the KEEP.

`MemAvailable` never fell below 96 GiB (of 124 GiB), GTT peaked at 23.31 GiB (arm B's 16.8 GiB of
Swift weights + the four 60K row slabs), zero dmesg page faults before or after both runs, and zero
journal error-class lines since the run started. No 503s, no re-registration.

## Step 5 — P12 prefill probe against the registered number

`probe-p12.json`: nonce `armb-deploy-1796640844`, `FILLER*1002`, `max_tokens 1`,
`prompt_tokens = 12,055` (registered 12,023; +0.27 %, inside the 1 % trap-44 gate),
`prompt_tokens_details.cached_tokens = 0` (the nonce proves it is cold), `wall 5.16 s` →
**2,336.2 tok/s** against arm B's registered band **2,350.0–2,360.0** (−0.59 %, gate 5 %) →
`within_tolerance_of_band: true`.

## Step 6 — decision

```json
"decision": "KEEP"
"checks": { "preflight_ok": true, "arm_A_sha_verified_before_swap": true,
  "drafter_preflight_pass": true, "every_installed_file_matches_stage_record": true,
  "live_program_sha_is_arm_B": true, "restart_registration_ready": true,
  "restart_zero_compile_errors": true, "restart_live_program_sha_is_arm_B": true,
  "restart_completion_391": true, "soak1_4_of_4_sessions": true, "soak1_models_non_empty": true,
  "soak1_completion_391": true, "soak1_mem_available_ge_10gib": true, "soak1_dmesg_not_worse": true,
  "soak2_4_of_4_sessions": true, "soak2_models_non_empty": true, "soak2_completion_391": true,
  "soak2_mem_available_ge_10gib": true, "soak2_dmesg_not_worse": true,
  "p12_token_count_correct": true, "p12_throughput_within_5pct_of_registered": true }
```

Arm B is kept. Ledger row 17 written in `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` (row 16's
program hash moved into row 17's rollback column; APU anchor `program=` advanced to `c8ab834b…`;
`prepare.loom` history `3a111c8a…` → `3450779e…`). Rollback stays available for the whole retained
history: the exact command above restores arm A bit-for-bit and the `llm.loom.pre-armb.*` chain in
the package keeps every past program restorable.

## Reproduce

```bash
cd /home/user/projects/loom-optimized
python3 tools/c2/apu-armb-deploy-20261207/driver.py --dry-run          # prints the plan, touches nothing
python3 tools/c2/apu-armb-deploy-20261207/driver.py                     # full run: preflight → … → decision
python3 tools/c2/apu-armb-deploy-20261207/driver.py --force-rollback    # rehearse: soak + probe, then roll back
```

## Friction

* **`serve_deck.sh`'s and docs/34's drafter-preflight invocation is incomplete.** docs/34:157
  documents `--storage … --program … --config …`; `inkling:bin/drafter_preflight.py` (since
  `5882f63` "model buffer bindings, not just strides") requires `--control` too and exits **rc 2**
  without it. The first run of this driver died there (`results/20261207T104921Z`). Fixed in the
  driver; the doc line is still wrong → docs/50 row 15.
* **`Inkling-attnv2-pool64-bf` is not a servable package** (no `model.json`), while the brief named
  it as arm A's install target. Followed the deck + anchor + rows 15/16 instead → docs/50 row 17.
* **A vram-only health check on gfx1151 measures the 1 GiB BAR aperture.** The model's residency is
  in the GTT; reading only `mem_info_vram_used` would have reported "0.29 GiB used" through a
  deploy that moved 16.8 GiB of weights. Driver now records vram + GTT + the resolved PCI path →
  docs/50 row 18.
* **`concbench.py` has no per-run salt**, so a second burst in the same session is a prefix-cache
  hit rather than a second cold workload (r2 TTFT 6.8 s vs r1 147.2 s) → docs/50 row 16.
* One line of the first driver version read the APU card at `0000:e2:00.0` (from the loom device
  *uri*, which is not a PCI BDF) and produced an empty health block; and `unit_backups` parsed
  nothing because `serve_deck.sh` prints the paths on `backups:`-prefixed lines rather than bare
  paths. Both fixed in `cefe942`; the raw `restart.json` stdout (quoted above) was never at risk.
