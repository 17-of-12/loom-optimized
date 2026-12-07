# apu-rebase-batch-20261206 — window report

**Verdict: the window is VOID.** Arm A (the deployed program) was measured — three arm-A blocks
across three attempts, all usable numbers recorded — and arm B (the rebased honest candidate)
**could not be served**: it stages and hashes correctly but the service refuses it at
registration. Production was restored and verified after every attempt; the box is currently on
arm A (`854354a3…`, `registration=ready`, `/v1/models` non-empty, the `17 x 23 → 391` probe
answers). No A/B comparison exists, so no SHIP/NO-GO was computed and `analyze.py` was never run
on a paired data set.

## 1. What was registered, and the two amendments

| commit | what |
|---|---|
| `e73493b` | `PROTOCOL.md` + `analyze.py` (the decision function, committed before any measurement) |
| `b7d9e01` | `window.py` + `stage.sh`, committed before the run |
| `97db9b6` | **amendment 1** — the §3 FILLER repeat counts were wrong (see §3 below); depths unchanged |
| `8127d30` | **amendment 2** — record-before-enforce + per-attempt result directories |
| `6946837` | `build_arm_deck()` fix + `window.py --selftest` (all pass) |

`analyze.py --selftest` passes (19 synthetic cases incl. the registered reference row). The
protocol was amended twice, both times **before a paired result existed**, and both amendments are
recorded in the protocol text rather than silently applied.

## 2. Attempt log (all four attempts; `onbox/` in this directory holds every artefact)

| attempt | dir | outcome |
|---|---|---|
| 1 | 23:38:49Z, flat `results/` layout (pre-amendment-2); its files were overwritten by attempt 2 and survive verbatim in protocol amendment 1 | aborted at `P12`: `TimeoutError` after 30.1 s, cause measured in §3. No measurement written. Arm A restored in 14.6 s, verified (`arm_A_sha_matches_protocol: true`, probe `'391'`). |
| 2 | 23:48:02Z, `onbox/results/*.json` and the copy `onbox/keep/attempt-2-inline/` | arm-A block 1 measured P12 1,600.7 / P78 1,327.9 / D32 29.68; `D132` probe wall 365.2 s exceeded the registered 345 s budget and the old code raised **before** writing the record → 3 usable numbers lost. Fixed by amendment 2. Restored, verified. |
| 3 | `onbox/results/20261207T000507Z/` | arm-A block 1 complete, **zero voids**: 1,551.2 / 1,308.1 / 28.7 / 20.69. Aborted in `stage_candidate` (deck builder compared the deck against itself after editing `notes`). Restored, verified. |
| 4 | `onbox/results/20261207T001742Z/` | arm-A block 1 complete, zero voids: 1,499.1 / 1,284.8 / 29.41 / 22.04. Arm B **staged and verified** (`stage.json`: candidate sha `c8ab834b…` on the box, `other_program_files_identical: true`, deck diff = `model.path` + notes only) → **deploy failed**: registration `failed`, `error.code 3`. Killed mid-deploy, arm A restored in 8.9 s, verified (`registration=ready`, ctx 196608, compile errors 0, probe `'391'`, both units active). |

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

| depth | attempt 2 | attempt 3 | attempt 4 | reference record (`records/apu-matched-20261206.json`, arm A) |
|---|---|---|---|---|
| P12 prefill tps | 1,600.7 | 1,551.2 | 1,499.1 | 1,307 (12,023 tok) |
| P78 prefill tps | 1,327.9 | 1,308.1 | 1,284.8 | 1,347 / 1,355 (78,020 / 84,020 tok) |
| D32 decode tps | 29.68 | 28.7 | 29.41 | 29.45 (38,426 tok) |
| D132 decode tps | — (void) | 20.69 | 22.04 | 25.39 (132,026 tok) |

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

## 6. Friction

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

Missing tooling:
- No pre-deploy **package-compatibility** check exists for a candidate program: a
  `loom-serve --dry-run`/`prepare`-only invocation, or even a script that diffs the candidate
  program's `command.parameter` weight extents against the package's declared policy, would have
  refused arm B in one second instead of a 20-minute deploy-and-revert cycle on the only GPU.

## 7. Pre-existing findings (max 5, not fixed here)

- `tools/c2/apu-rebase-20261206/out/llm.rebase-fp8.honest.loom` — usable for compilation but not
  servable with the p40 head policy every package on strix-play carries (0 × 259275168 vs 17 ×
  492106752); the lane ships no `weights.loom`/`head_weights.loom`/`prepare.loom` partner.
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
