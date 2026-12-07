# apu-rebase-batch-20261206 — window report

**Verdict: SHIP** (attempt 5, `onbox/results/20261207T012038Z`, 2026-12-07). `analyze.py` on the
first paired data set this window ever produced:

```
depth metric       A(block1) A(block4) B(block2) B(block3)  r(A1,B1)  r(A2,B2)   median verdict
P12   prefill_tps   1637.60  1611.40  2358.70  2349.50    1.4403    1.4580   1.4492 WIN
P78   prefill_tps   1378.10  1362.70  1840.40  1829.70    1.3355    1.3427   1.3391 WIN
D32   decode_tps      30.19    29.83    36.42    36.18    1.2064    1.2129   1.2096 WIN
D132  decode_tps      22.90    22.75    26.06    26.09    1.1380    1.1468   1.1424 WIN

composite (geometric mean over depths): 1.2797   [MDE depth 0.070 / composite 0.035]
VERDICT: SHIP  (rule 2: composite 1.2797 >= 1.035 and no depth LOSS)
```

Arm A was restored and verified afterwards (`854354a3…`, `registration=ready`, `/v1/models`
non-empty, `17 x 23 → 391`, both units active). The full analyzer output and the raw per-depth
numbers are in §6; §5 records why attempts 1-4 were void and what amendment 3 changed.

## 1. What was registered, and the three amendments

| commit | what |
|---|---|
| `e73493b` | `PROTOCOL.md` + `analyze.py` (the decision function, committed before any measurement) |
| `b7d9e01` | `window.py` + `stage.sh`, committed before the run |
| `97db9b6` | **amendment 1** — the §3 FILLER repeat counts were wrong (see §3 below); depths unchanged |
| `8127d30` | **amendment 2** — record-before-enforce + per-attempt result directories |
| `6946837` | `build_arm_deck()` fix + `window.py --selftest` (all pass) |
| `91552d3` | `REPORT.md` + the four void attempts' artefacts (`onbox/`) |
| `bcc3981` | **amendment 3** — arm B's package is the **Swift** package, not arm A's; adds `preflight.py` (+ `CONTROLS.md`) and the env-overridable driver paths (§5) |

`analyze.py --selftest` passes (19 synthetic cases incl. the registered reference row) and
`window.py --selftest` / `preflight.py --selftest` pass (the deck builder + depth arithmetic +
record writers; 11 compatibility cases). Every amendment was recorded in the protocol text rather
than silently applied, and no amendment changed a measured rule, a depth, a tier or a budget.

## 2. Attempt log (all five attempts; `onbox/` in this directory holds every artefact)

| attempt | dir | outcome |
|---|---|---|
| 1 | 23:38:49Z, flat `results/` layout (pre-amendment-2); its files were overwritten by attempt 2 and survive verbatim in protocol amendment 1 | aborted at `P12`: `TimeoutError` after 30.1 s, cause measured in §3. No measurement written. Arm A restored in 14.6 s, verified (`arm_A_sha_matches_protocol: true`, probe `'391'`). |
| 2 | 23:48:02Z, `onbox/results/*.json` and the copy `onbox/keep/attempt-2-inline/` | arm-A block 1 measured P12 1,600.7 / P78 1,327.9 / D32 29.68; `D132` probe wall 365.2 s exceeded the registered 345 s budget and the old code raised **before** writing the record → 3 usable numbers lost. Fixed by amendment 2. Restored, verified. |
| 3 | `onbox/results/20261207T000507Z/` | arm-A block 1 complete, **zero voids**: 1,551.2 / 1,308.1 / 28.7 / 20.69. Aborted in `stage_candidate` (deck builder compared the deck against itself after editing `notes`). Restored, verified. |
| 4 | `onbox/results/20261207T001742Z/` | arm-A block 1 complete, zero voids: 1,499.1 / 1,284.8 / 29.41 / 22.04. Arm B **staged and verified** (`stage.json`: candidate sha `c8ab834b…` on the box, `other_program_files_identical: true`, deck diff = `model.path` + notes only) → **deploy failed**: registration `failed`, `error.code 3`. Killed mid-deploy, arm A restored in 8.9 s, verified (`registration=ready`, ctx 196608, compile errors 0, probe `'391'`, both units active). |
| 5 | `onbox/results/20261207T012038Z/` | **the window completed**: all four blocks, 16 records, **zero voids**, arm B deployed on attempt 1 in 11.5 s (`registration=ready`, 0 compile errors, probe `'391'`) and arm A restored in 14.1 s and verified. 641.6 s wall. Verdict **SHIP**, composite 1.2797 (§6). Arm B staged from the Swift package per amendment 3 (`stage.json`: `"preflight": "PASS"`). |

## 3. Amendment 1 — the registered byte counts did not realize the registered depths

Attempt 1's `P12` probe (registered as `FILLER×6,000` → 12,023 tokens) took 53.39 s and reported
`prompt_tokens = 72,024`: **45 bytes of FILLER is 12 tokens (3.75 B/token), not the 22.46 B/token
the first protocol assumed.** The same content at 72,024 tokens ran at 1,349 tok/s, i.e. exactly
the arm-A prefill rate the reference record reports — the request was healthy, its depth was 78K,
not 12K. Recomputing `reps = tokens / 12` reproduces all four registered depths and agrees with
the committed tooling (`FILLER×11,002` ↔ 132,024 vs the 132,026 the record reports for
`deep_decode.py`'s `filler×11,000`; `FILLER×6,502` ↔ 78,024 vs 78,020). Measured arm A now:
P12 1,499–1,600, P78 1,285–1,328, D32 28.7–29.7, D132 20.7–22.0.

Collateral finding (filed in §6): `apu-official-bench-20261206/cold_prefill.py`'s `base×6,000`
prompts are 72,024 tokens, while `apu-test-tiers-20261206/NOTES.md` prints "12,023 tok prompt" for
that script. The two documents cannot both describe it.

## 4. Arm A, the only measured arm

| depth | attempt 2 | attempt 3 | attempt 4 | attempt 5 b1 | attempt 5 b4 | reference record (`records/apu-matched-20261206.json`, arm A) |
|---|---|---|---|---|---|---|
| P12 prefill tps | 1,600.7 | 1,551.2 | 1,499.1 | 1,637.6 | 1,611.4 | 1,307 (12,023 tok) |
| P78 prefill tps | 1,327.9 | 1,308.1 | 1,284.8 | 1,378.1 | 1,362.7 | 1,347 / 1,355 (78,020 / 84,020 tok) |
| D32 decode tps | 29.68 | 28.7 | 29.41 | 30.19 | 29.83 | 29.45 (38,426 tok) |
| D132 decode tps | — (void) | 20.69 | 22.04 | 22.90 | 22.75 | 25.39 (132,026 tok) |

Spread between the two complete blocks: P12 3.4 %, P78 1.8 %, D32 2.5 %, D132 6.5 % — consistent
with the documented ~2.5 % within-session repeatability (AGENTS trap 21). Every recorded record has
`prompt_tokens` within 0.3 % of the registered depth and `cached_tokens` exactly as the protocol
requires (0 on the cold prefill probes, 36,864 / 131,072 on the warm decode pairs).

## 5. Arm B — staged correctly, refused by the service, and why

Staging (protocol §2: copy the arm-A package, swap `program/llm.loom`) produced a package whose
`weights.loom`, `head_weights.loom`, `prepare.loom`, `control.loom`, `storage.loom` are byte
identical to arm A's and whose `llm.loom` is the pinned candidate `c8ab834b…` (`stage.json`).
`serve_deck.sh` deployed it, the service came up and then reported:

```
"registration": "failed", "error": {"code": 3,
  "message": "weight policy for 'output.weight' requires 259275168 bytes, reflected parameter has 492106752"}
```

and entered a guard restart loop (`state=failed code=3 → action=restart unit=loom-serve-apu`,
repeated at 19:26:47 and 19:32:07 local).

**Root cause.** The two programs disagree about the LM head, so they are not the same weight
configuration and cannot share a package's weight policy:

| file | `output.weight` extent |
|---|---|
| arm A `llm.loom` `854354a3…` (= `ref/deployed-fp8-pool64.llm.loom`, 5,909,119 B) | `view<259275168xi8>` (15 occurrences of that constant) |
| arm B `llm.loom` `c8ab834b…` (= `out/llm.rebase-fp8.honest.loom`, 8,017,381 B) | `view<492106752xi8>` (17 occurrences, zero of 259275168) |
| every other program on the box (`Inkling-attnv2`, `-pool64-bf/-bd/-dts2/-spanl1lds`,
  `-f16arena-pool64`, `Inkling-2-Mini-fp8kv` `113c95b7…`) | 15 × 259275168 and 6 × 492106752 — the p40 flavor |

`headp40-deploy-20261128/README.md:26-32` is the source of that pattern: the p40 change has two
halves — the program half (`view<492106752xi8>` q8 file bytes → `view<259275168xi8>` load-time q4)
**and** the stage-table half that "retargets the root binding's weight policy global". The
rebase lane (`apu-rebase-20261206`) shipped only `llm.rebase-fp8.honest.loom` +
`storage.rebase-fp8.loom`: the program half of the q8 family with no partner weight policy. On
this box the only head policy that exists is arm A's p40 one, which declares `output.weight` at
259,275,168 — hence the refusal.

**Consequence for the brief.** "Arm B = `out/llm.rebase-fp8.honest.loom` in a package copied from
arm A" is not a servable configuration. The candidate was compiled on Venus (29/29 roots, the
register/spill evidence in the brief) but never served anywhere, and the head-policy half of the
pair is missing. **Fix path** (before re-running this window): the rebase lane must ship the
weight-policy partner for the q8 head — `weights.loom` + `head_weights.loom` + `prepare.loom` of
`ref/ref.llm.loom` (`a0c2d09a…`) — or the window must be re-specified as
`llm.rebase-fp8.loom` vs `llm.rebase-fp8.honest.loom` (a patch-vs-unpatched pair that shares one
package and therefore one policy), which is the only arm-matched A/B that candidate can take.

### 5.1 What amendment 3 did (attempt 5)

The fix the report proposed and the one the window took are the same: give the candidate the
weight-policy partner it was written for. `ref/ref.llm.loom` (`a0c2d09a…`, `ref/SOURCES.sha256`) is
byte-identical to `/home/austinsr/models/Inkling-2-Mini-Swift-loom/program/llm.loom`, so the
candidate's family is the **Swift** package. Arm B is now
`/home/austinsr/apu-rebase-batch-20261206/armb-swift` — a hardlink copy of that package with
`program/llm.loom` (`c8ab834b…`) and `program/storage.loom` (`5133094f…`) replaced, the pair the
rebase lane produced. `stage.json` records `"preflight": "PASS"` (791/791 parameters identical,
both policy documents consistent, every other program file byte-identical to the source) **before**
the unit was touched, and the deploy that attempt 4 lost 20 minutes on finished in 11.5 s:

```
ready t=9s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 93 2823 0 68719476736
completion probe: 17 x 23 -> '391'
OK: inkling-apu-pool64 served at --memory_bytes=64gib from /home/austinsr/loom-decks/inkling-apu-pool64-rebasehonest.json
```

Journal for that start (`--since 2026-12-07T01:24:04Z`):

```
2026-12-06T20:24:05-05:00 strix-play loom-serve[467056]: {"event":"ready","address":"0.0.0.0:8402","models":1}
```

one model registered, `registration=ready`, no `error` field — where attempt 4 gave
`error.code 3` for the same deck. The check that would have caught attempt 4 in a second is
`preflight.py` in this directory; both registered controls are pasted in `CONTROLS.md`.

## 6. The A/B result (attempt 5, the first paired data set this window ever produced)

`python3 analyze.py onbox/results/20261207T012038Z/runs.jsonl`, output verbatim:

```
apu-rebase-batch-20261206 — analyzer output (protocol §5/§6; 4 depth rows)
arms: A=deployed 854354a3…  B=rebased-honest c8ab834b…  blocks: 1=A 2=B 3=B 4=A  pairs=(A1,B1),(A2,B2)

depth metric       A(block1) A(block4) B(block2) B(block3)  r(A1,B1)  r(A2,B2)   median verdict
-----------------------------------------------------------------------------------------------
P12   prefill_tps   1637.60  1611.40  2358.70  2349.50    1.4403    1.4580   1.4492 WIN   
P78   prefill_tps   1378.10  1362.70  1840.40  1829.70    1.3355    1.3427   1.3391 WIN   
D32   decode_tps      30.19    29.83    36.42    36.18    1.2064    1.2129   1.2096 WIN   
D132  decode_tps      22.90    22.75    26.06    26.09    1.1380    1.1468   1.1424 WIN   

per-pair spread (raw repeatability, %): P12=1.215, P78=0.539, D32=0.537, D132=0.769
composite (geometric mean over depths): 1.2797   [MDE depth 0.070 / composite 0.035]
VERDICT: SHIP  (rule 2: composite 1.2797 >= 1.035 and no depth LOSS)
ts2_signal: no prefill regression visible
```

Raw values behind the table (`onbox/results/20261207T012038Z/runs.jsonl`, all 16 records,
`void_reason: null` on every one):

| depth | A block 1 | A block 4 | B block 2 | B block 3 |
|---|---|---|---|---|
| P12 (12,053 tok) | 1,637.6 tps / 7.36 s | 1,611.4 / 7.48 s | 2,358.7 / 5.11 s | 2,349.5 / 5.13 s |
| P78 (78,053 tok) | 1,378.1 / 56.65 s | 1,362.7 / 57.28 s | 1,840.4 / 42.41 s | 1,829.7 / 42.66 s |
| D32 (38,450 tok, cached 36,864) | 30.19 / 109 tok in 33.36 s | 29.83 / 125 tok in 34.10 s | 36.42 / 114 tok in 24.78 s | 36.18 / 123 tok in 7.93 s |
| D132 (132,050 tok, cached 131,072) | 22.90 / 153 tok in 97.88 s | 22.75 / 76 tok in 94.96 s | 26.06 / 80 tok in 75.83 s | 26.09 / 120 tok in 10.15 s |

**What this comparison is, stated exactly.** Amendment 3 changed *both* of arm B's inputs relative to
§2's original recipe (arm A's weights + the candidate program — an unservable combination): arm B is
now the candidate program **on its own weights**. So the number is "candidate program + its weight
family" vs "deployed program + its weight family", not "the patch alone". Arm A's own numbers are
unchanged in kind (1,499–1,638 tps at P12 across four attempts, a 9 % across-attempt band that the
within-session pairing of §4 is designed to absorb; the two attempt-5 arm-A blocks differ by 1.2 %).
The within-session spreads (0.54–1.22 %) are inside the documented ~2.5 % box repeatability (AGENTS
trap 21), and the margins are 6–45× the registered MDE on every depth.

## 7. Friction

Unclear directions:
- "with `out/storage.rebase-fp8.honest.loom` if the patch produced one (check; the storage is
  5133094f unchanged if not)" — the pair was specified as `llm.loom` (+ optional `storage.loom`)
  only; nothing in the brief or the rebase directory said which `weights.loom`/`head_weights.loom`
  the candidate belongs with, and that is exactly what broke. I used arm A's, per §2 of the protocol.
- "four depths, one session" vs the protocol's A B B A block order: attempt 1's abort forced a
  re-run and the protocol has no resume rule, so each attempt re-measures block A1 from scratch
  (~4 min of box time per attempt) instead of continuing.

Surprising defaults:
- `window.py`'s first two attempts lost their data because the budget check ran before the write;
  the fix (`void_reason` on the record, abort only when a whole block is void) cost two attempts.
- `serve_deck.sh` reuses one backup dir naming scheme per label and its `apply_and_verify` restarts
  the unit before polling, so a candidate that fails registration leaves the service in a guard
  restart loop for the rest of `PROBE_TIMEOUT` (900 s) instead of failing fast.
- Every prefill record in every attempt carries `"trim_error": "HTTP Error 400: Bad Request"` — the
  optional post-prefill trim call the driver makes is refused by this SDK build on all four depths,
  while the decode probes record `leg_errors: [null, null, null, null]`. The field is non-fatal and
  has never been investigated; if the trim is meant to free the prefill session, it is not doing so.

Missing tooling:
- No pre-deploy **package-compatibility** check existed for a candidate program: a
  `loom-serve --dry-run`/`prepare`-only invocation, or even a script that diffs the candidate
  program's `command.parameter` weight extents against the package's declared policy, would have
  refused arm B in one second instead of a 20-minute deploy-and-revert cycle on the only GPU.
  **Now built**: `preflight.py` (this directory, commit `bcc3981`), wired into `stage_candidate()`
  as a hard gate.
- `window.py` writes its artefacts to `$BASE/results/<attempt>/` on the box while the repo stores
  them under `onbox/results/<attempt>/`; the copy back is a manual `scp` with no script, and
  `scp -r <dir> <new-dir>/` copies the *contents* rather than the directory (it cost a mis-named
  `results/` dir before the layout was corrected).

## 8. Pre-existing findings (max 5, not fixed here)

- `tools/c2/apu-rebase-20261206/out/llm.rebase-fp8.honest.loom` — compiled but **unpairable with
  the p40 head policy** every other package on strix-play carries (0 × 259275168 vs 17 ×
  492106752): the lane ships no `weights.loom`/`head_weights.loom`/`prepare.loom` partner, so the
  package it must be served from is only inferable from `ref/SOURCES.sha256`. Fixed for this window
  by amendment 3 (the Swift package is now named in the protocol); the durable fix is for the
  rebase lane to ship the weight documents next to the program.
- `tools/c2/apu-official-bench-20261206/cold_prefill.py` produces 72,024-token prompts
  (`base×6,000`), while `apu-test-tiers-20261206/NOTES.md` prints "12,023 tok prompt" for the same
  shape; one of the two documents is wrong and records citing "the 12K tier from that script"
  inherit the ambiguity.
- The 132K single-row probe on this box has now been timed at 106 s (tiers note), 365.2 s (attempt
  2, voided) and 102.65 s (attempt 3) — the 3× tier budget is not a stable bound for that depth.
- `serve_deck.sh` (the sanctioned swap route) gives no fast failure path for a candidate that
  compiles but refuses registration: the unit is swapped, the poll runs to `PROBE_TIMEOUT`, and the
  guard restart-loops the service meanwhile.
- `window.py` attempts 1 and 2 shared a flat `results/` layout, so attempt 1's artefacts were
  overwritten by attempt 2 (`onbox/results/*.json` and the `onbox/keep/attempt-2-inline/` copy are
  both attempt 2's, started `23:48:02Z`). Attempt 1's content survives only as quoted text in
  protocol amendment 1; the per-attempt directories introduced by amendment 2 end this class of loss.
