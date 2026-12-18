# kvint8-apu-port-20261217 — window `kvint8apu-20261218`: card-free preparation report

Task #1 was **pre-registration + driver scripts only** — no card run, no measurement claim.
This file records what exists now, which command produced each artifact, and what was found
broken and fixed. Committed state: `9425dcdc` (+ `72120cba`), 2026-12-18.

## 1. Files in `work/window/` and how each was produced

| file | bytes | sha256 (12) | class | source |
|---|---|---|---|---|
| `driver.py` | 97,395 | `7d22e90614f7` | ported + adapted, and INVENTED parts flagged | `tools/c2/s52-window-20261212/driver.py` (`fe857fdd29e3`) + the additions in §3 |
| `plan.json` | 81,450 | `3eb61f143dd3` | the window plan (`c2-window-plan/1`, `plan_version: prereg-v2`) | derived: every section names the record it came from |
| `analyze.py` | 34,789 | `e8dfc4126573` | copied byte-for-byte | `tools/c2/s52-window-20261212/analyze.py` |
| `commonbd.py` | 8,747 | `d6a1a820118f` | copied byte-for-byte | `tools/c2/s52-window-20261212/commonbd.py` |
| `run.sh` | 4,813 | `8e98f6b9d4da` | copied byte-for-byte | `tools/c2/s52-window-20261212/run.sh` |
| `serve_deck.sh` | 11,244 | `77b18b7c3f4b` | copied byte-for-byte | `tools/c2/s52-window-20261212/serve_deck.sh` |
| `make_prompts.py` | 12,323 | `8f5e941c11ce` | INVENTED (flagged in `plan.json reuse.invented`) | builder for `prompts/` (see §2) |
| `windowlib/`, `prompts/`, `records/` | — | — | see §2 / §4 | |

`plan.json` is now the input, not a sibling document: every section is either read verbatim by
`driver.py` (`load_plan`) or **rendered by a builder function that the CLI and the dry-run
record both call**, so a number cannot exist in the plan without a command that produces it.

## 2. Prompts — every byte the window can send

`make_prompts.py --check` → `OK (8 files, 0 diffs)`. Six files are **rebuilt from recorded
rules** and hash-compared to the plan pins; two are **inherited verbatim** (hash-checked, never
rewritten) because no upstream copy exists. The split is recorded in
`plan.json prompt_set.classes`; the driver records the builder's answer inside
`records/dry-run-latest.json → prompt_builder`.

| key | file | bytes | sha256 (12) | class |
|---|---|---|---|---|
| K127 / S1 | `prompts/k127.json` | 385,074 | `f26ff77110c0` | built: `prompt_for(385000)` extracted from `tools/c2/apu192k-20261203/driver.py.patched:13` |
| K127N | `prompts/k127-needle.json` | 385,100 | `d76a6ac1f5e2` | inherited (needle `GOLDEN-HERON-4471`; the builder's own rule yields `a957d6eaa425` — recorded, not silently applied) |
| K10 / S3 | `prompts/k10.json` | 30,089 | `84e9fec2c250` | built: `prompt_for(30000)` |
| DET32K / Q4 | `prompts/det32k.json` | 88,172 | `87a94251db59` | built: `depths["32k"].text` from `tools/c2/apu-determinism-20261203/results/prompts-fit.json`; cross-checked against `PROMPT_32K_SHA` in `tools/c2/apu-determinism-defect-20261206/dab_run.py:56` (asserted in code) |
| SMOKE12K | `prompts/smoke12k.json` | 33,113 | `3be058877428` | built: `log_lines(33063, seed 11)` |
| K4X192 / S2 | `prompts/prompts-4x192k.json` | 2,147,845 | `348e6536cc51` | built (byte-copy of the s52 file; equals the s52 plan pin) |
| NEEDLE4X192 | `prompts/needle-4x192k.json` | 2,147,779 | `c013f49f06de` | inherited (the plan previously claimed it was a byte-copy of `s52-window-20261212/needle-4x192k.json`, which does not exist — corrected) |
| — | `prompts/shortprompts.json` | 9,589 | `30b2a41c8534` | built (byte-copy of s52's; its declared `prompt_sha256` verified) |

All eight prompt files match the pins that name them (verified by `make_prompts.py --check`
and by `records/prompt-check.json`); the other 64-hex values in `plan.json` (48 more, across
prompt_set / arms / measurement.series / copied_records) are citations to files the plan names by
path, and the three copies this window holds itself are recorded with source + sha in
`plan.json copied_records` — each verified against the file it names. five of them were re-pinned this session
because the previous pins had been recorded in `/tmp` scratch and the shipped files end in a
trailing newline the pins did not account for (documented in
`plan.json prompt_set.previous_pins_kept_for_audit` + `amendment`).

## 3. Code fixes made this session (each was a silently wrong answer)

1. **`cmd_dump` returned the path it wrote.** `main` returned that value into `sys.exit(str)`,
   which prints the string and **exits 1** — so a *passing* `--plan-check` looked like a
   failure and every dump flag (`--seed`, `--budget`, …) exited non-zero. It returns an exit
   code now; all 15 invocations in §5 exit 0.
2. **`Box` parsed `host_info.ssh` by taking its first whitespace token** as the ssh target,
   turning `ssh -o BatchMode=yes austinsr@192.168.6.143` into the target `-o`. Every ssh read
   then failed with ssh's own `Bad configuration option: curl` and preflight reported the live
   unit and *both* arms' artifacts as "!= pin" — a hard failure that was pure plumbing.
   `host_info.ssh` is now `shlex`-parsed into the real argv (`Box.ssh_argv`), and the
   `verified_by` field names the exact command used.
3. **`serve`/`restore` ran the repo path of `serve_deck.sh` over ssh** (`bash
   /home/user/projects/…/serve_deck.sh` — not a path that exists on strix-play). `serve_exec`
   now uses the staged on-box copy when one exists, otherwise pipes the repo script's own bytes
   to a remote `bash -s`, so the bytes that ran are the bytes the repo pins.
4. **`_verify_production` did `dict(ok=ok, **body)`** while `body` already carried `ok`
   (TypeError on every `restore-check` / `--abort-test` in ssh mode).
5. **`--dump-insp` wrote `records/model-inspect.json` while the plan documented
   `records/model-inspect-status.json`.** The name was pinned from the old file, copied off by
   mistake; now one name, committed in both commits.
6. **Dry-run only wrote the timestamped record.** The plan cites three names
   (`dry-run-<UTCstamp>.json`, `dry-run-<YYYYMMDD>.json`, `dry-run-latest.json`); all three are
   now written from the same object, and `records/command-plan.json` — which the plan promised
   and no code produced — is written too.
7. **`frozen.live_unit` pin was stale** (pinned `99c5e6743d39`, live file `d0f8e82b635b`).
   Both values are now recorded in the regenerated `records/frozen-register.json` (the plan
   referenced that file but it had never existed); `readback` accepts a sha only if it appears
   in the register, so a frozen number always has a committed file behind it.

## 4. Records (`records/`, 31 files + `restore/`)

Written this session by the commands in §5: `plan-check.json`, `prompt-check.json`,
`order-source.json`, `provenance.json`, `request-manifest.json`, `round1-plan.json`,
`dab-recipe.json`, `seeded_expected.json`, `staged-schedule.json`, `budget.json`,
`rejection-rules.json`, `command-plan.json`, `abort-test.json`, `model-inspect-status.json`,
`model-inspect.json`, `dry-run-*` (6), `GATE.txt`, `baseline.json`, `records.jsonl` (76 lines),
`state.json` (79 lines in `records.jsonl`), `frozen-register.json`, `driver_s52.py.bak` (+ `s52-window-20261212.jsonl` and its
`.meta.json`, both byte-copies with their source sha recorded), `restore/loom-serve-apu.service`,
`restore/loom-pool-guard-apu.service`.

`records/s52-window-20261212.jsonl` (`3922c301ade2`) is the **seed source**: the s52 window's own
187 records, copied byte-for-byte and hashed into `plan.json copied_records`, which is what
`--seed` reads (its `seed_sha256` field records the source file's hash, so the expectation is
bound to the exact records it came from).

## 5. Verification (everything actually run)

| command | result |
|---|---|
| `python3 -m py_compile driver.py make_prompts.py` | OK |
| `python3 make_prompts.py --check` | `OK (8 files, 0 diffs)` |
| `driver.py --dry-run` | rc 0 — `plan_check=True (98 checks) order=['A','B']` |
| `driver.py --dry-run --json` | rc 0, stdout parses as JSON (it was truncated at 8,000 chars before) |
| `driver.py --plan-check` | rc 0, `pass: true`, 98 checks, 0 failures |
| `--check-prompts`, `--order-source`, `--provenance`, `--dump-mr`, `--dump-r1`, `--dump-dab`, `--seed`, `--staged`, `--budget`, `--reject` | rc 0 each, each writes its record |
| `--mode ssh --dump-insp` | rc 0 → `records/model-inspect-status.json` (arm A/B inspect read over ssh) |
| `--mode ssh preflight` | **PASS** (98 plan checks, both arms verified on the box) |
| `--mode ssh capture` | rc 0 → `records/restore/loom-serve-apu.service`, `loom-pool-guard-apu.service` |
| `--mode ssh --abort-test` | rc 0 → `records/abort-test.json`: `serve_rc: 1, measured_rounds_run: 0`. **The serve step itself fails** — `serve_deck.sh` aborts with `shared poller missing at /home/austinsr/windowlib/registration_poll.py`; the window is not staged on the box at `host_info.staged_dir` (`/home/austinsr/kvint8-apu-port-20261217/` does not exist there, only the NFS repo copy does). `serve_exec` now passes `WINDOW_REGISTRATION_POLL` when a staged poller exists, and otherwise records the tool's own error instead of inventing a pass. The exit path fired and `analyze.py` ran (`G4_RESTORE PASS — no measured round yet`) |
| `bash run.sh --dry-run` | rc 0 |
| `python3 analyze.py --records <s52 data/records.jsonl> --plan <s52 plan.json>` | rc 0 — `analyze.py s52-window-20261212 / records: … (187 records) / scheme: prereg-v2` (the copied records reproduce the reference window's analysis) |
| `bash run.sh --json` | rc 2 — **`run.sh` has no `--json` mode** (it is s52's orchestrator, copied byte-for-byte). The plan's `dry_run.how` claimed it; corrected to `run.sh --dry-run` and the difference documented in `plan.json dry_run.run_sh_note` |

Git: `9425dcdc` (window files) and `72120cba` (stale duplicate record removed). Nothing outside
`work/window/` was touched; other tasks' modified files in the campaign dir were left alone
(no `git add -A`).

## 6. What is *not* claimed

* No throughput or quality number is claimed for this window — no card ran (§5 of the task).
* The seeded expectation for the reference window is copied and hash-bound, not reproduced on
  this device; the S1 expectation (59.47 / 66.71 tok/s) stays a prediction in `plan.json`.
* Two prompt files are inherited without a reproducible builder rule (§2). Fixing that means
  recovering the previous session's recovery record, not re-pinning bytes.

## Friction

* **`/tmp` as an archive.** The previous session's pins and several records lived in `/tmp`
  scratch; when those bytes disappeared the plan's pins became unverifiable. Fixed only by
  rebuilding the files from their sources and by adding `prompt_set.classes` so "built" and
  "inherited" are distinguishable. Rule worth stating in `AGENTS.md`: a pin must name a
  committed file that a command regenerates, or name nothing.
* **No `--json` in the copied `run.sh`.** The plan advertised `run.sh --json` (inherited from
  the s52 window's contract). The fix was to correct the claim rather than edit the copy —
  editing it would have changed its class from `copied byte-for-byte` to `ported + adapted`.
* **`sys.exit(path)`** in the dump helpers is the kind of bug a test suite catches instantly
  (`sys.exit(str)` → prints and exits 1). All offline modes now have exactly one exit-code path
  (`cmd_dump`), which is what makes the §5 table possible to produce in one shell loop.
* The `model-inspect-status.json` file existed under two names after the rename; removing the
  stale one needed a second commit.
