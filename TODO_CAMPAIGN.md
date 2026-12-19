# TODO_CAMPAIGN — Loom optimization campaign

## Verbose: [OFF]
Set to [ON] to append running commentary to the Session Log after each sub-task. Off by default.

## Operating Rules

0. **Read the rules first.** Before doing anything else in a session, read `/home/user/projects/lean-kernel/AGENTS.md` (§8b and §8c) and this file. Every optimization lane starts from the rules here, not from a remembered plan.
1. **One bundle per lane/session.** Pick exactly one bundle from Active Work Bundles and complete its tasks before starting another. Do not open a second optimization bundle while a CARD bundle is active.
2. **Pins are mandatory.** Every bundle header carries `**Pin:** <package>@<revision>` and `**Bucket:** <bucket-id> — <ms over budget at pin>`. A pin changes only after `upstream-parity-check.py` reports CURRENT for the new revision and the model.json/program hashes are read back.
3. **This file is the only active planning surface.** Findings go to `lean-kernel/docs/50-OPEN-ITEMS.md`; deployment truth stays in `lean-kernel/docs/34-DEPLOYMENT-LEDGER.md`; benchmark evidence stays in `tools/c2/`, `bench/roofline-*.json`, `bench/perf_log.jsonl`, and `bench/decisions.jsonl`. Reference rows; never copy them here.
4. **Close only with evidence.** A bundle closes with `**Kept:** <perf_log + decisions.jsonl paths>` or `**Stop reason:** <decisions.md §6 kind> — <evidence path>`. A ceiling or "marginal gains" claim needs a reviewed record in `bench/walls.jsonl` for the current pin; otherwise the bundle stays open.
5. **No stale baseline.** Run `python3 /home/user/projects/lean-kernel/scripts/upstream-parity-check.py --registry /home/user/projects/loom-optimized/bench/packages.json --json` before every lane and every window. STALE means fetch the latest revision and rebase; UNKNOWN blocks the lane.
6. **Preflight before work.** Run `/home/user/projects/lean-kernel/scripts/opt-preflight.sh --package <name>` before a CPU lane and add `--card --owner <lane> --deck-sha <sha>` before a card window. A refusal is a stop, not a suggestion.
7. **Canonical harnesses for verdicts.** Use `/home/austinsr/.agents/skills/loom-benchmark/scripts/{perf.py,gates.sh,profile_stats.py}`, `/home/austinsr/.agents/skills/loom-optimize/ab_perf.py`, and `/home/austinsr/.agents/skills/loom-roofline/roofline.py` from a fresh skill tree. A custom quick bench is a smoke test only.
8. **Top-down loop, not low-hanging fruit.** Rank buckets by milliseconds over budget; write the dataflow before kernel boundaries; fuse by default; price the premise with a cheap ablation; kernel test -> single-kernel A/B -> end-to-end ABBA -> gates -> same-day integration.
9. **WIP caps.** At most 4 IN PROGRESS bundles, at most 2 per bucket, at most 1 requiring CARD. A bundle with no Session Log update for 2 days is STALLED.
10. **50-step save rule.** Write discoveries to disk as they happen; before context runs out, update this file, the Session Log, and the workdir so the next lane resumes without re-deriving.
11. **Unit tests and gates before keeping.** Kernel tests and `LEVEL=dev gates.sh` pass for every kept build; a numerics-moving change needs the golden/compare/KL/spec gates in `decisions.md` §5. Never weaken a gate or relabel a failure.
12. **Integration is orchestrator-owned.** Lanes return a recorded measurement and a generator patch in their workdir; the orchestrator regenerates the candidate, gates it, records `perf.py` + `decisions.jsonl`, re-profiles the winner, and updates this tracker the same day.
13. **Commit the evidence.** A kept win or closed bundle is committed with hashes and paths; no claim without a read-back.

## Completed Tasks

### Bundle W — Workflow enforcement scaffolding (COMPLETED 2026-12-19)
**Project directory:** `/home/user/projects/loom-optimized` and `/home/user/projects/lean-kernel`
**Pin:** campaign-tooling@2026-12-19
**Bucket:** workflow — planning and enforcement scaffolding (non-card)
**Kept:** `docs/OPTIMIZATION-PLAYBOOK.md`, `TODO_CAMPAIGN.md`, `/home/user/projects/lean-kernel/scripts/todo-campaign-check.py`, `/home/user/projects/lean-kernel/scripts/opt-preflight.sh`

Created the TODO-format plan, package registry, wall-record schema, optimization playbook (including gfx1151 int8 and gfx1201 fp8 defaults), freshness registry check, tracker validator, preflight refusal chain, and morning report with selftests. Installed `loom-skills` synced from upstream main (all checked files CURRENT).

- [x] W1: Create `loom-optimized/TODO_CAMPAIGN.md`, `bench/packages.json`, `bench/walls.jsonl`, and `docs/OPTIMIZATION-PLAYBOOK.md`.
- [x] W2: Extend `lean-kernel/scripts/upstream-parity-check.py` with JSON/state/registry and dual skill-tree freshness; sync the installed `loom-skills` tree from upstream main.
- [x] W3: Add `lean-kernel/scripts/todo-campaign-check.py` with selftest for sections, pins, WIP caps, stop-reason evidence, and stale walls.
- [x] W4: Add `lean-kernel/scripts/opt-preflight.sh` refusal chain (parity -> roofline revision -> tracker -> lease) with selftest.
- [x] W5: Add `loom-optimized/tools/morning_report.py` with selftest and one live read-only run.
- [x] W6: Add `AGENTS.md` §8c, wire the tracker validator into the CPU gate, and retire/supersede old planning surfaces with pointers.
- [x] W7: Prove the chain: run `todo-campaign-check.py --selftest`, `opt-preflight.sh --selftest`, `morning_report.py --selftest`, and one live parity check; record outputs and commit.

## Unresolved Issues

- `lean-kernel/docs/50-OPEN-ITEMS.md` row 16: test sessions must be salted per run; a second burst can hit the prefix cache and look cold.
- `lean-kernel/docs/50-OPEN-ITEMS.md` row 23: strix-play :8402 has no lease; `window-lease.py` must hold the lease before every card window.
- `bench/roofline-nemochonk.json` and the first NemoChonk `perf_log`/`decisions` rows do not exist yet; Bundle A must create them with the canonical tools.
- The table-playbook and TODO tracker are live; `opt-preflight.sh --package nemochonk` now correctly refuses until `bench/roofline-nemochonk.json` exists (Bundle A step A2).

## Active Work Bundles

### Bundle A — NemoChonk `0f0e1e17` bucket roofline + top-bucket design round (IN PROGRESS 2026-12-19)
**Project directory:** `/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218`
**Pin:** nemochonk@0f0e1e17a6775a23f017228aa5f7d59e50ced9f1
**Bucket:** MoE FFN/shared+latent path — ~+0.98 ms/tok decode over budget (2k; ffn bucket); MoE prefill pair 31.8 vs 40.9 TFLOP/s (29.7% of 32k prefill)

- [x] A1: Preflight CURRENT for `nemochonk@0f0e1e17`; paste parity output. (`tools/c2/nemochonk-0f0e1e17-bucket-20261219/REPORT.md` A1)
- [x] A2: Run roofline on the pinned package and commit `bench/roofline-nemochonk.json` with revision. (Corrected canonical gathered-embedding row bug; record pins shards + model.json sha.)
- [x] A3: Record the top millisecond-over-budget bucket in this header. (`records/buckets.json`; profile capture 0f0e1e17 committed under `tools/c2/nemochonk-profile-0f0e1e17-20261219/` and analysis under `...-analysis-0f0e1e17-20261219/`.)
- [ ] A4: Write the bucket dataflow + two structurally different designs and price the premise with a cheap ablation. (Architect lane dispatched with pinned sources + profile evidence.)
- [ ] A5: One leased CARD block: canonical `ab_perf.py` ABBA + whole `profile_stats.py`; restore Inkling and paste hashes/probe. (Blocked on A4 design + implement lane.)
- [ ] A6: Same-day integration: `perf.py` row, `decisions.jsonl`, `LEVEL=dev gates.sh`, `gate/derive.py --check`; close with Kept or Stop reason and update Session Summary.

## Remaining Tasks (for future runs)

- Bundle B — Strix Halo int8 KV checklist implementation/validation on the current NemoChonk package (f16 KV remains; candidate int8 + scales needs a kernel/L1/golden gate and A/B).
- Bundle C — R9700 fp8 layout/performance round on casper's Inkling card after APU parity work.
- Bundle D — spec decoding / MTP tuning on the current NemoChonk package using canonical perf.py.

## Session Log

| Date (Local) | Task | Status | Notes |
|---|---|---|---|
| 2026-12-19 | Bundle W | COMPLETED | Master-architect workflow plan implemented: TODO_CAMPAIGN, packages registry, walls schema, OPTIMIZATION-PLAYBOOK, parity registry/state/dual-skill check, tracker validator, preflight refusal chain, morning report; selftests PASS; full pytest 112 passed; CPU gate todo-campaign PASS. |
| 2026-12-19 | Bundle A A1-A3 | IN PROGRESS | Parity CURRENT 0f0e1e17; roofline generated after fixing gathered-embedding row bug (decode 40.9 tok/s); 0f0e1e17 profile captured (short/2k/32k) and Inkling restored; top over-budget bucket ffn/MoE (+0.98 ms/tok at 2k, +0.91 at 32k), MoE 37.6% of 32k prefill at 31.8 TFLOP/s; A4 design delegated to qwen-architect. |

## Session Summary

Bundle W completed: optimization work now has one TODO-format plan (`TODO_CAMPAIGN.md`), a tracked-package registry with current NemoChonk pin `0f0e1e17`, reviewed-wall schema, an optimization playbook with gfx1151 int8 / gfx1201 fp8 defaults, a freshness checker that validates both skill trees and HF revisions, a tracker validator wired into `cpu-only-check.sh`, a preflight refusal chain, and a generated morning report. Installed `loom-skills` was synced to upstream main (all sampled files CURRENT). Selftests and full pytest passed; the live preflight correctly refuses until Bundle A generates `bench/roofline-nemochonk.json`. Next: execute Bundle A on NemoChonk `0f0e1e17` with the canonical tools and paste each gate/refusal output.
