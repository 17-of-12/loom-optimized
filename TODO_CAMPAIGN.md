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
- `bench/roofline-nemochonk.json` now exists (committed with A1-A3, GGUF identity corrected 2026-12-19); the first NemoChonk `perf_log`/`decisions` rows do not exist yet (A6).
- **STALE (2026-12-19 20:15 UTC):** upstream NemoChonk moved to `d7abdb56b95e6f542b46dfe6c354befefad24495` (Main #10c (386e74b): Incident #38 replay-mask fix + restores Main #10/#10b speed & Win mem fix); pin `0f0e1e17` is no longer CURRENT — `opt-preflight.sh --package nemochonk` REFUSES at the parity step (skills still CURRENT). All A1-A4 records are valid for the `0f0e1e17` artifact only; the next lane must fetch `d7abdb56`, read back model.json/program hashes, rebase the pin per rule 2, and re-measure A3 on the new revision before any card window (trap 47b).

## Active Work Bundles

### Bundle A — NemoChonk `0f0e1e17` bucket roofline + top-bucket design round (IN PROGRESS 2026-12-19)
**Project directory:** `/home/user/projects/loom-optimized/tools/c2/nemochonk-0f0e1e17-bucket-20261219` (earlier round: `nemochonk-20261218`)
**Pin:** nemochonk@0f0e1e17a6775a23f017228aa5f7d59e50ced9f1
**Bucket:** MoE FFN/shared+latent path — +0.500 ms/tok over budget @2k / +0.354 @32k (divisor 0.9; +0.722/+0.607 at 1.0; post t4_k1536 move to attn, 32k primary); MoE prefill pair 29.62% of 32k prefill at 32.22 vs 40.43 TFLOP/s (Q8_0 qkvg)

- [x] A1: Preflight CURRENT for `nemochonk@0f0e1e17`; paste parity output. (`tools/c2/nemochonk-0f0e1e17-bucket-20261219/REPORT.md` A1)
- [x] A2: Run roofline on the pinned package and commit `bench/roofline-nemochonk.json` with revision. (Corrected canonical gathered-embedding row bug; record pins model.json sha; gguf.source corrected 2026-12-19 to the real remote shards == model.json.lock, local stub was metadata-only.)
- [x] A3: Record the top millisecond-over-budget bucket in this header. (`records/buckets.json`, regenerated by committed `gen_buckets.py`, schema nemochonk-buckets/2; profile capture under `tools/c2/nemochonk-profile-0f0e1e17-20261219/` and analysis under `...-analysis-0f0e1e17-20261219/`.)
- [ ] A4: Write the bucket dataflow + two structurally different designs and price the premise with a cheap ablation. (v2 design + review done: PLAN-ARCHITECT-v2.md = D1 decode-side MXFP4 requant + D2' prefill LDS pre-decode; PLAN-REVIEW.md v1 NEEDS-FIX -> v2 + reviewer pass 2 recorded, fixes applied in place. CPU ablation prep complete under ab4/: static_d2p.sh (0.3.0, six roots rc=0) + records/d2p-static.json; ab1_quant_error.py (layout PASS rc 0 against pinned sources; quant-error `not_attempted` locally — real shards sha-pinned to strix-play, gate rel_rms<=0.05/GEMV<=0.03 pre-registered; router top-10 agreement not_run, no capture/calibration yet -> G2-G4 current gate set). REMAINING, all card-facing: ab1 quant-error on the real shards, ab2 GPU microbench (glue shapes, T=1/8), ab2p D2' arm A/B; recorded under ab4/ + records/.)
- [ ] A5: One leased CARD block: canonical `ab_perf.py` ABBA + whole `profile_stats.py`; restore Inkling and paste hashes/probe. (Blocked on parity rebase to d7abdb56 — pin STALE 2026-12-19 20:15 UTC — + A4 v2 + ab1/ab2 record. D1 = first card window; D2' a separately leased block. Preflight: window-lease + opt-preflight.sh --card --owner --deck-sha.)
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
| 2026-12-19 | Bundle A pre-A5 fixes | IN PROGRESS | A3 record corrected by committed generator gen_buckets.py (schema nemochonk-buckets/2): t4_k1536 -> attn, kv rows (0.0262 @2k / 0.7188 @32k ms/tok @0.9, measured null, full-KV vs DSA-sparse caveat), divisor 0.9 + 1.0 ref (ffn top under both: +0.500 @2k / +0.354 @32k; the A1-A3 row's +0.98/+0.91 and 31.8 TFLOP/s are pre-move v1), 32k primary (98.5% window coverage / 8.8% record drop), 2k lower bound (80.1% / 24.8%), short never published (phase leak), MTP inference documented not moved, prefill pair 29.62% @ 32.22 TFLOP/s, qkvg 40.43 TFLOP/s. Roofline GGUF identity fixed (real remote shards == model.json.lock acaa1922.../c874ab8b...; local stub metadata-only). A4 v2 + reviewer pass 2 recorded (D1 first card window, D2' separate; MXFP4 scale 24 B/row at K=768; D2' arm (ii) LDS UP 53,248 B -> 3->1 WG/CU, DN 67,584 B > 64 KB/CU -> 64-row slice or arm iii). ab4 CPU ablation prep complete: static_d2p.sh under 0.3.0 loom-compile (six roots rc=0: pfup 192/40/50%/20,480 B, pfdn 160/48/56%/34,816 B, upact 70/20/100%/0 B, dnkm 64/32/100%/8,192 B, t8e 116/30/75%/16,384 B, t8d 120/18/75%/8,448 B; 0.2.0/0.3.0 agree on the four shared roots), ab1_quant_error.py layout verification PASS (pinned-source anchors + closing arithmetic, rc 0) with quant-error `not_attempted` locally (sha-pinned shards on strix-play) and router agreement not_run; ab2/ab2p are GPU microbench/arms (card-only). Next: D1 card window after the parity rebase. |
| 2026-12-19 | Bundle A parity | REFUSED | Upstream NemoChonk moved to d7abdb56 (Main #10c, 2026-12-19T20:15Z: Incident #38 replay-mask fix + restores Main #10/#10b speed & Win mem fix); pin 0f0e1e17 now STALE, opt-preflight REFUSE at the parity step (skills CURRENT). A1-A4 records valid for 0f0e1e17 only; next lane fetches d7abdb56 + rebases before any card window (trap 47b). |

## Session Summary

Bundle W completed: optimization work now has one TODO-format plan (`TODO_CAMPAIGN.md`), a tracked-package registry with current NemoChonk pin `0f0e1e17`, reviewed-wall schema, an optimization playbook with gfx1151 int8 / gfx1201 fp8 defaults, a freshness checker that validates both skill trees and HF revisions, a tracker validator wired into `cpu-only-check.sh`, a preflight refusal chain, and a generated morning report. Installed `loom-skills` was synced to upstream main (all sampled files CURRENT). Bundle A is past A1-A3 (roofline committed with the gathered-embedding row fix; 0f0e1e17 profile captured and buckets regenerated by gen_buckets.py with 32k primary / 2k lower bound / divisor 0.9), past A4 design + review (PLAN-ARCHITECT-v2.md, reviewer pass 2 recorded), and past A4 CPU ablation prep (ab4/static_d2p.sh 0.3.0 six-root static pre-check + records/d2p-static.json, ab4/ab1_quant_error.py layout PASS with quant-error `not_attempted` locally by design). Next: parity rebase to d7abdb56, then the D1 card window (D2' a separately leased block; ab1 quant-error / ab2 / ab2p run card-side).
