# loom-optimized — AMD Loom inference optimisation and qualification (R9700 / gfx1201)

**Status: v0.1.0, experimental research release.** This is a reproducible snapshot of an optimisation
and qualification effort on one consumer-adjacent workstation card, not a supported product. It pins a
known-good hardware and engine configuration and makes no promise about other GPUs or future engine
releases.

What it is: a set of Loom IR program transformations, RDNA4 kernel ablations, deployment gates and
measurement evidence for running a 27 B-scale mixture-of-experts model at long context, four
concurrent sessions, on a single 32 GB Radeon AI PRO R9700.

What it is not: an inference engine, a fork of one, or a benchmark suite that competes on a single
number. Nothing here requires patching the upstream SDK — every shipped change is program-level or
kernel-level, and the engine (`hrx_loom 0.3.0`) was never modified.

## The interesting part is the floor, not the multiplier

The headline is a cumulative decode improvement of about **1.42×**, reached by two independent routes:
a chain of paired ratios (1.073 × 1.245 × 1.057 × 1.03 ≈ 1.42) and same-session endpoints
(90.67 → 127.59 tok/s = 1.41). It is reported that way rather than as a single number because
cross-day absolute timings on this card drift up to ~20 %, and only interleaved A/B ratios survive that.

The more useful result is why the gains stopped. A decode step at 124K depth is ~32.1 ms. The eight
full-attention layers are 14.18 ms — 44 % of the step — running at 575 GB/s, which is **89.4 % of the
measured 643 GB/s DRAM floor**. The 40 sliding-window layers are 1.63 ms at **89.3 %** of their floor.
The remaining lever on those families is halving KV bytes, and the 4-bit route to that is closed on
quality (see the negative results below). Someone else repeating that analysis saves a fortnight.

## What is here

| path | contents |
|---|---|
| `docs/` | the measurement record: `RESULTS.md` (all numbered results), `ATTN-153-EXPLAINED.md` and `DECODE-ATTN-BOTTLENECK.md` (the floor analysis), `BENCHMARK-METHOD.md` (the rules that make numbers honest), `KERNEL-SPEC.md`, `MODEL-GEOMETRY.md`, `METHODOLOGY.md`, plus the PaITON static-analysis notes |
| `tools/reproduce_program.sh` | the fail-closed patcher chain: every intermediate hash pinned, a mismatch aborts |
| `tools/ablation/` | the individual transforms, each with its `NOTES.md` and `manifest.json` |
| `tools/serve-variant.sh` | safe variant switching with refusal paths and a hermetic selftest |
| `tools/fixture_program.py` | the fixture-provenance gate: refuses a case whose fixtures were built for a different program |
| `evidence/` | pre-registered rules and verdict JSONs for ten windows (normquant, swas32, combl1, fullc2304, headp40, moe_pad, moe16, fuse, cap8) |

**Not included:** model weights, the upstream SDK, the Loom programs themselves, and fixture bytes.
Programs are identified by hash in `programs/MANIFEST.md`; they are derived artifacts of the upstream
model package and are not redistributed here. Fixtures are regenerable and are 900 MB.

## What was deployed

| change | class | measured | in production |
|---|---|---|---|
| U4 four-key body + C=256 geometry | decode attention | 96.97 → 121.12 tok/s (1.25×), guard-off control isolates the body | yes |
| bundle: SWA z-extent, single-pass combine, sconv 5→2, 32-lane quant grid, dead code | five changes | +5.7 % drift-corrected | yes, no per-change attribution |
| fullc2304 | conv-chain fusion | −112 dispatches per decode step | yes |
| T1 level-1 combine | combine | 54.04 → 20.72 µs at s_eff 256 | yes |
| moe_pad | MoE dead stores | 102.7 MB removed at t=64 | yes |
| head p40 | 4-bit head | −42.7 % head dispatch (≈1.1 % of step) | yes |
| SWA s32 | partial-store repartition | −5.7 % on that chain | yes |
| normquant | norm+quant fusion | −304 launches, bit-exact, `measurably_faster: false` | yes |
| prefix cache capacity 2 → 8 | residency | 15.8 s → 0.19 s TTFT on a shared head | **reverted** |

## Negative results, kept deliberately

- **4-bit KV fails the quality gate** — 3–300× over the calibrated KL limit across 30 of 30
  plausible-corpus cells. The 8→4 margin does not exist for this model.
- **E1 dot4** (packed Q·K): bit-exact, not perf-positive on the pre-registered rule; the kernel is
  DRAM-bound at 81–85 % of peak, so removing ALU work does not buy time.
- **M16 row tile**: emulator bit-exact, NEUTRAL on card (~2 % chain, below the −5 % bar); wave
  reduction does not translate to device time because `gu`/`dn` are not wave-issue-bound.
- **Prefill MoE**: the "63 ms vs 39 ms floor" premise was wrong twice; the lane closed by erratum,
  not by a win.

Publishing these is the point. Each one is a direction that now has a measured stop reason.

## Measured configuration

| item | value |
|---|---|
| card | Radeon AI PRO R9700, gfx1201, 64 CUs, 32,624 MB |
| engine | `hrx_loom` 0.3.0, `loom-serve`, elastic pool 28 GiB |
| sessions | 4 rows × 196,608 token capacity, 16 KiB/token fp8 KV |
| aggregate, 4 × ~124K depth | 134.84 / 129.20 tok/s (same session, post-soak 1 / 2) |
| aggregate, 4 × ~32K | 131.73 tok/s |
| per-stream at 124K | 31.3–36.1 tok/s |
| quality | KL 0.00304 vs f16, top-1 99.72 %; head p40 KL 0.00117 |

Throughput is measured at ~124K depth. Capacity is 196,608 per row. Those are different facts and this
project reports them separately on purpose.

## Reproducing

`docs/REPRODUCE.md` is the bring-up procedure, written from the deployment ledger rather than from
memory. It assumes you already have the upstream engine, the model package, and the card. If you do
not have the model package you can still read every measurement and run the gates against the
evidence JSONs; you cannot rebuild the programs.

The patcher chain is hash-pinned at every step. Its default invocation reproduces the **guarded U4**
program (`3037bff8…`), not the live one; `normquant` is the argument that reaches live
(`113c95b7…`). That asymmetry is documented here because it has already cost time.

## Licence and provenance

Code and tooling: MIT. Documents and evidence: CC BY 4.0. The Loom programs these transforms act on
are derived from the upstream model package and are not redistributed; the SDK is Apache-2.0 with LLVM
exceptions. See `NOTICE.md` for the three-way split between upstream material, derived artifacts and
work authored here.

## What this release is not claiming

- Not that 1.42× is a record, or comparable to any other package's number measured under different
  depth, concurrency, quantisation or engine revision.
- Not that the last three deployments improved performance. Their soaks demonstrate health; the
  normquant gate returns `measurably_faster: false`, and four pairs at 50 % power cannot exclude a
  1.6 % regression.
- Not that the sub-1 % changes are net positive. They are deployed because they are bit-exact and free,
  not because they are shown to be faster.
