# Optimization playbook — model and kernel work

This is the working checklist for any Loom model/kernel optimization round. It is subordinate to
`/home/austinsr/.agents/skills/loom-optimize/SKILL.md` and
`/home/austinsr/.agents/skills/loom-kb/method/decisions.md`; those files hold the full decision
rules. `lean-kernel/AGENTS.md` §8b/§8c holds the project-specific enforcement rules.

## 1. Before any work

1. Run `python3 /home/user/projects/lean-kernel/scripts/upstream-parity-check.py --registry
   /home/user/projects/loom-optimized/bench/packages.json --json`.
   - `STALE`: fetch the latest revision into a new package directory with `loom-fetch`, read back
     `model.json` and program hashes, update `bench/packages.json` and every affected tracker pin.
   - `UNKNOWN`: do not start a measured lane.
   - Refresh the installed `loom-skills` tree from `origin/main`; report `DIVERGENT` skill trees.
2. Read the active bundle in `/home/user/projects/loom-optimized/TODO_CAMPAIGN.md`; one bundle per
   lane, one CARD lane at a time.
3. Run `/home/user/projects/lean-kernel/scripts/opt-preflight.sh --package <name>` (add `--card`
   for a card window). Any refusal means stop; do not work around it.
4. Use the canonical tools for verdicts, not a custom quick bench:
   - `/home/austinsr/.agents/skills/loom-benchmark/scripts/perf.py`
   - `/home/austinsr/.agents/skills/loom-benchmark/scripts/c4_steady.py` (if present in the tree)
   - `/home/austinsr/.agents/skills/loom-benchmark/scripts/gates.sh`
   - `/home/austinsr/.agents/skills/loom-benchmark/scripts/profile_stats.py`
   - `/home/austinsr/.agents/skills/loom-optimize/ab_perf.py`
   - `/home/austinsr/.agents/skills/loom-roofline/roofline.py`
   A custom client script is a smoke test or diagnostic only.

## 2. The loop, in order

1. **Whole profile** — one HAL dispatch profile per scenario (`pf2k`, `pf8k`, drafted decode);
   complete, zero `dropped_records`; device busy vs wall; tokens per verify step.
2. **Buckets** — group kernel families by what they compute (MoE, GDP, linear, DSA, residual,
   head, MTP, ...). Compute each bucket's floor from bytes and FLOPs using the measured bandwidth
   and instruction rates; budget = floor / 0.9.
3. **Rank by ms over budget**, not by percent and not by how easy the patch is.
4. **Top-down design** — for the largest bucket, write the dataflow first (what stays in
   registers/LDS/L2, what crosses DRAM), fuse by default, split only where a measured necessity
   forces it. Produce two or three structurally different designs.
5. **Price the premise** before building: a cheap ablation (zeroed operand, skipped stage,
   constant decoder) that bounds what the design can remove.
6. **Kernel work first**: CPU compile + `loom-opt` + ISA inspection; kernel test / `ab_kernel.py`
   against an f32 reference or the old path; single-kernel interleaved A/B. No full-model loop
   until the kernel test passes.
7. **End-to-end A/B**: interleaved ABBA on one loom-serve, one revision, one power mode;
   `perf.py` for rows, `decisions.jsonl` for every kept/rejected technique.
8. **Gate before keeping**: kernel tests, then `LEVEL=dev gates.sh`; numerics-moving changes need
   the golden/compare/KL/spec rules in `decisions.md` §5. A failure is debugged, not parked.
9. **Integrate the same day** (orchestrator-owned): regenerate the candidate package from the
   patch/generator, run the gates, record `perf.py`, re-profile the winner, update the tracker
   and Session Summary. Do not leave a winning patch in a lane report.
10. **Stop only with a §6 record**: at roof, ceiling below 1%, diminishing returns after
    structurally different designs, leader net zero, costs another row, or root-caused
    correctness. Write it to `bench/walls.jsonl` with evidence and a reviewer; otherwise the
    bundle stays open.

## 3. Hardware default checklist

Always confirm the target with `python3 /home/user/projects/lean-kernel/scripts/isa-probe.py
--formats --target <target>` before designing a format-specific kernel.

### Strix Halo — gfx1151 (strix-play, our APU)

- **FP8:** no hardware fp8 conversion instructions on gfx1151; e4m3 conversion is a software
  sequence (trap 51 in `AGENTS.md`). Do not make an fp8 KV/weight path the default candidate on
  this target; only test it if a measured gate says the conversion cost is worth it.
- **INT8:** the accelerated 8-bit choice on gfx1151. Use hardware int8 conversion/dot
  instructions (`v_cvt_f16_i16`, `v_cvt_f32_i32`, `v_dot4_i32_i8`); check the exact kernel with
  `isa-probe.py` and the emulator instruction mix. For KV, the default candidate is int8 K/V plus
  the model's per-block f16 scales (the `kvint8` contract), with a golden/KL gate and an A/B;
  do not assume it wins — kvint8 must beat the current f16/other-KV arm on the target shapes.
- **Weights:** keep stored MXFP4 experts when the model ships that format; evaluate Q8_0 trunk
  and exact zero-skipping only with kernel/L1/golden gates. ReLU² zero-skipping and load-time
  repacking are measured techniques worth checking in the source before inventing a new one.
- **Speculative decoding:** test the in-model MTP head depth (and adaptive/long-context cap) on
  the current program; do not inherit a depth verdict from another model or revision.
- **Memory/serving:** the production Inkling service shares the device; every window uses
  `window-lease.py`, restores production in an EXIT trap, and checks model hashes and probe.
- **Profiling:** hardware counters are not available on gfx11/gfx12 in the official workflow;
  use HAL dispatch profiles, whole profiles and ablation rather than trying to attach metrix.

### R9700 — gfx1201 (casper, GPU 1 card only)

- **FP8 e4m3:** hardware-supported on gfx1201 (`v_cvt_f32_fp8`, `v_cvt_pk_fp8_f32`,
  `v_cvt_pk_bf8_f32` assemble there); fp8 KV is the established Inkling production format on our
  R9700 card. Keep fp8 KV as the default candidate; check the row geometry and arena bound before
  changing any layout.
- **INT8:** check whether the target instruction exists and whether the model's arithmetic uses
  int8 dot/WMMA; do not assume int8 is faster just because it is narrower. Use fp8 for e4m3
  layouts and test int8 only as a measured candidate.
- **Deployment facts:** R9700 cards are not pooled; every model is tp=1 on one card. GPU 0 is
  not ours; only the Inkling card (GPU 1) is a test target. Respect the `rows`/draft gate
  (4-row service uses `draft_depth 0` per the deployment ledger) and the 28 GiB pool ceiling.
- **Serving:** read-only inspection is allowed; card work only through the paired measurement or
  deploy rules in `AGENTS.md` §1, with backup/hash restore and `scripts/casper-serve-ready.sh`.

### All targets

- Check the model card/package revision and the target's supported quant formats before
  designing; check `loom-kb route` for the model/device/topic.
- Keep a record of the target format, byte geometry, occupancy/limiter, and the gate that decides
  the change in the tracker bundle.
- Prefer architecture/dataflow changes (fusion, zero-skipping, layout, scheduling, speculative
  gain) over a single micro-optimization; stack independent measured wins, but recheck upstream
  before every window.

## 4. Anti-patterns that have actually cost us

- Profiling a stale package revision and calling its numbers current.
- Using a custom quick bench as a verdict; it is only a smoke check.
- Taking a +3% config win while the top bucket is over budget by hundreds of ms.
- Declaring "near theoretical speed" without a `bench/walls.jsonl` record for the current pin.
- Producing several lane reports and no integrated, gated candidate package.
- Chasing hardware-counter tooling when the upstream workflow says use HAL profiles/ablation.
- Treating capacity savings alone as speed; check per-turn bytes and time separately.

## 5. Enforcement map

| Rule | Enforced by |
|---|---|
| package/skill freshness | `scripts/upstream-parity-check.py`, `scripts/opt-preflight.sh` |
| one active plan, pinned bundles, WIP caps | `loom-optimized/TODO_CAMPAIGN.md`, `scripts/todo-campaign-check.py` |
| no stale ceiling claims | `bench/walls.jsonl` + tracker validator + morning report |
| current status and next action | `loom-optimized/tools/morning_report.py` |
| canonical perf/gate tools | `AGENTS.md` §8c, preflight/brief templates |
| same-day integration | morning/evening Session Log + tracker completion rules |
| hardware defaults | this checklist + `isa-probe.py` + model/device card |
