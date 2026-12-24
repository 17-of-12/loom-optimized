# Loom Optimized

**Long-context, multi-session LLM inference on AMD RDNA4 — optimized at the kernel level, measured on real hardware, and qualified for deployment.**

A research project by **[17 of 12](https://github.com/17-of-12)**.

![Status](https://img.shields.io/badge/status-experimental%20research-blue)
![GPU](https://img.shields.io/badge/GPU-Radeon%20AI%20PRO%20R9700-ED1C24)
![Architecture](https://img.shields.io/badge/architecture-RDNA4%20%7C%20gfx1201-ED1C24)
![Loom](https://img.shields.io/badge/hrx__loom-0.3.0-555)
![Code license](https://img.shields.io/badge/code-MITNC--1.0-red)

Loom Optimized explores how much useful inference performance can be extracted from a single 32 GB AMD Radeon AI PRO R9700. Its first target is [Thinking Machines Inkling 2 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini), a looped mixture-of-experts language model with 26.4 billion total parameters and approximately 3.4 billion active per token.

The project combines FP8 KV caching, RDNA4-specific attention optimizations, kernel fusion, memory-traffic reduction and numerical qualification to support multiple independent, long-running inference sessions on one GPU. It works at the Loom program and kernel layers; the upstream `hrx_loom` engine itself was not modified.

The goal is not just faster inference. It is to understand **where performance comes from, where optimization stops paying off, and how to establish confidence in changes before deployment.**

## Results at a glance

| Metric | Observed result |
| :--- | ---: |
| Aggregate decode, four streams at ~124K context each | **129.20–134.84 tokens/s** |
| Aggregate decode, four streams at ~32K context each | 131.73 tokens/s |
| Individual stream decode at ~124K | 31.3–36.1 tokens/s |
| Configured concurrent session capacity | **4 × 196,608 tokens** |
| Measured resident context, one GPU | **772,560 tokens across four sessions** (4 × 193,140, earlier FP8 capacity run) |
| Full-attention KV storage | **16 KiB/token (FP8)** |
| Full-attention effective memory bandwidth | 575 GB/s |
| Fraction of measured bandwidth reference | **89.4%** |
| GPU | 1 × Radeon AI PRO R9700 (32 GB) |

Throughput figures are from internal hardware tests on the November 28, 2026 deployment. The ~124K results are two post-deployment runs, not a confidence interval or a guaranteed sustained rate. The 196,608-token figure describes session capacity, not the depth at which these throughput figures were measured.

See the [deployment results](evidence/normquant3-card-20261128/RESULTS.md), [machine-readable verdict](evidence/normquant3-card-20261128/results/deploy_verdict.json) and [model geometry](docs/MODEL-GEOMETRY.md).

## Why this matters

Long-context inference becomes increasingly expensive as each generated token requires access to a growing KV cache. Running several agents at once makes both memory capacity and bandwidth critical. A system that fits model weights into VRAM may still be unable to serve useful concurrent contexts.

This work targets that problem directly: maintaining independent sessions, reducing KV memory consumption, improving attention throughput and eliminating avoidable GPU work. The results are relevant to local coding agents, parallel research workloads, and other applications where context capacity and aggregate throughput matter more than a short single-user benchmark.

### FP8 KV caching

The deployed model uses E4M3 FP8 storage for its long-context attention cache. Compared with the earlier FP16 program, the full-attention KV footprint is halved:

| KV format | Bytes per token | Full-attention KV for 4 × 196,608 tokens |
| :--- | ---: | ---: |
| FP16 | 32 KiB | 24 GiB |
| FP8 E4M3 | 16 KiB | 12 GiB |

These values describe the long-context KV allocation, not total VRAM consumption; model weights, sliding-window state and workspace also consume memory. The engine uses an elastic memory pool.

Numerical testing of the FP8 KV implementation reported KL divergence of 0.00304 against FP16 and 99.72% top-1 agreement on the tested inputs. These are distribution-level checks, not a general guarantee of unchanged model capability.

### What that buys in practice: four sessions actually resident

The allocation table above is arithmetic. The capacity experiment is a measurement, and it is the more useful number: four sessions reached **193,140 resident tokens each — 772,560 tokens in total — on one 32 GB card**, all four admitted, with 27.16 GiB accounted against a 28.0 GiB pool budget and 25.04 GiB of VRAM in use.

![Capacity comparison](docs/figs/fig2-capacity.svg)

*From `docs/FP8-RESULTS.md`: the earlier FP8 capacity run (4 rows to 193,140 tokens), not the November 28 throughput runs, which were measured at roughly 124K depth. Capacity and measured throughput are different facts and this repository keeps them apart.*

Further reading: [FP8 results](docs/FP8-RESULTS.md) and [memory accounting](docs/MODEL-GEOMETRY.md).

**The running ledger is [FINDINGS.md](FINDINGS.md)** — append-only, newest first, every entry tagged `measured` / `documented` / `assumed` / `open` and pointing at the document that carries the detail. It is written as findings are made rather than at the end, because two findings in this project were lost to a compaction in between.

## Kernel optimization

Loom Optimized studies program transformations individually and in combination, using hardware measurements and numerical checks to qualify the resulting artifacts.

| Optimization | Observed effect |
| :--- | :--- |
| Specialized multi-session attention and split geometry | 90.67 → 121.12 aggregate tokens/s in an early four-session test |
| Four-key attention unrolling | 96.97 → 121.12 tokens/s against a guard-disabled control at the same split geometry |
| Attention, quantization and convolution optimization bundle | 5.7% drift-adjusted aggregate gain; individual contributions not isolated |
| Attention partial-result reduction | 54.04 → 20.72 µs in the measured kernel case |
| Convolution-chain fusion | 112 dispatches removed from the reported decode path |
| MoE padding elimination | Avoids computations and stores for unused expert rows |
| Four-bit output projection | 42.7% reduction in measured head dispatch time |
| Sliding-window attention repartitioning | 5.7% improvement in the measured kernel chain |
| Normalization and quantization fusion | 304 static launch sites eliminated across advance and verify paths; no resolved end-to-end speedup |

The first attention campaign improved aggregate throughput by 33.6% in a four-stream greedy-decoding test at 121,709 prompt tokens per stream. A guard-disabled control supports attribution of the unrolling improvement to the specialized kernel.

![Controlled four-session comparison](docs/figs/fig1-throughput.svg)

*Base, guard-disabled control and the deployed guarded kernel, same session, temperature 0 throughout (`docs/RESULTS.md` §28). The control isolates the unrolled body: it is indistinguishable from base, so the gain is the kernel and not the harness.*
 That early benchmark used different sampling settings from the November 28 deployment tests, so their absolute results are not directly comparable.

Kernel-level timing improvements and reductions in launch count should not be read as equivalent percentage improvements in end-to-end generation speed.

See [Results §28 and subsequent experiments](docs/RESULTS.md#28-end-to-end-the-u4-body-in-production-four-sessions-2026-11-24), the [kernel specification](docs/KERNEL-SPEC.md) and [ablation notes](tools/c2/ablation/).

## Understanding the memory-bandwidth limit

The project investigates why individual optimizations succeed or fail, not merely whether a benchmark becomes faster.

At the measured long-context operating point, a decode iteration takes approximately 32.1 ms. The eight full-attention layer visits account for 14.18 ms, or about 44% of that interval. Effective bandwidth reaches 575 GB/s against an empirical 643 GB/s reference, which is 89.4% of that ceiling.

![Achieved versus measured bandwidth reference](docs/figs/fig3-bandwidth.svg)

These measurements suggest that further arithmetic optimizations to the measured attention kernels have limited headroom unless they also reduce memory traffic. They do not establish a universal ceiling for the engine, GPU or model.

- [Attention bandwidth analysis](docs/ATTN-153-EXPLAINED.md)
- [Decode bottleneck investigation](docs/DECODE-ATTN-BOTTLENECK.md)

## Qualification and numerical correctness

A faster kernel is useful only when it preserves the required behavior. The engineering workflow combines:

- Numerical reference implementations, differential testing and exact comparisons where the transform requires exactness.
- KL divergence and token-agreement checks for changes that intentionally alter numerical representation.
- Artifact and fixture identity checks using SHA-256.
- Paired A/B measurements, clock-state controls, and explicit handling of sampling and prefix-cache effects.
- Recorded acceptance criteria, deployment health checks, and rollback verification.

The accompanying research also uses Lean and the LARK verifier to establish selected kernel properties, such as bounds on sliding-window partitioning. The formal verification toolchain and proof artifacts are maintained separately; this repository does not establish formal correctness of the complete model or engine.

The project documents measurement errors and changes to its qualification process so that others can understand both the evidence and its limitations. For example, the final normalization fusion passed its deployment checks, but its measured +0.45% median throughput difference was below the experiment's stated 1.62% resolution. It is not claimed as a demonstrated service speedup.

Read the [benchmark methodology](docs/BENCHMARK-METHOD.md), [measurement audit and safeguards](docs/METHODOLOGY.md) and [published evidence](evidence/).

## Negative results are research results

Not every promising optimization survives testing. The release preserves rejected experiments so future work can build on the evidence instead of repeating the same investigations.

| Approach | Finding |
| :--- | :--- |
| Four-bit KV cache | Failed the numerical quality threshold in all 30 tested cells; the measured divergences exceeded the limit by 3–300×. This rejects the evaluated implementation, not every possible 4-bit KV method. |
| Packed Q·K dot-product operations | Passed exactness checks but did not deliver a qualified performance improvement in the tested bandwidth-bound kernel. |
| Alternative MoE row tiling | Hardware improvement was below the experiment's acceptance threshold. |
| Prefill MoE rewrite | The original estimate of available headroom was incorrect; the proposed optimization path was closed after re-analysis. |
| Larger prefix-cache residency | Dramatically improved shared-prefix TTFT in one test, but was reverted when it interfered with model residency on a shared host. |

See the [full experimental record](docs/RESULTS.md) and [prefix-cache investigation](evidence/cap8-deploy-20261128/RESULTS.md).

## Explore the repository

| Start here | Purpose |
| :--- | :--- |
| [Research results](docs/RESULTS.md) | Detailed performance and correctness findings |
| [FP8 results](docs/FP8-RESULTS.md) | Cache representation, capacity and quality experiments |
| [Benchmark methodology](docs/BENCHMARK-METHOD.md) | Measurement procedures, controls and limitations |
| [Methodology audit](docs/METHODOLOGY.md) | Lessons from measurement errors and automated safeguards |
| [Model geometry](docs/MODEL-GEOMETRY.md) | Architecture, tensor shapes and KV memory accounting |
| [Ablation tools and notes](tools/c2/ablation/) | Selected program transformations and investigation notes |
| [Evidence](evidence/) | Selected measurements, verdicts, rules and deployment records |
| [Program manifest](programs/MANIFEST.md) | Identities of the deployed and historical artifacts |
| [Reproduction notes](docs/REPRODUCE.md) | Original deployment environment and reconstruction procedure |

## Getting started

This is an experimental research snapshot (v0.1.0), not a standalone inference engine or ready-to-install model package. You can inspect the published research without owning an AMD GPU.

Clone the repository and check the distributed artifacts:

```bash
git clone https://github.com/17-of-12/loom-optimized.git
cd loom-optimized
sha256sum -c SHA256SUMS
python3 tools/fixture_program.py --selftest
```

The fixture-provenance self-test does not require the model, GPU or Loom SDK.

### Hardware reproduction

The reference environment is Linux, an AMD Radeon AI PRO R9700 (`gfx1201`), `hrx_loom` 0.3.0 and the matching upstream Inkling 2 Mini model package. The published [reproduction script](tools/reproduce_program.sh) and [deployment notes](docs/REPRODUCE.md) record the original transformation sequence and expected artifacts.

**Reconstruction works from a clone.** The pinned FP8 base program, the specialised attention body and
every patcher the chain calls are published here, so the deployed program can be rebuilt from the
repository and a CPU:

```bash
git clone https://github.com/17-of-12/loom-optimized.git
cd loom-optimized
./tools/reproduce_program.sh /tmp/out normquant     # ~2 minutes, no GPU, no SDK
# sha256 113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
# bytes  5849037   == the program this project deployed on 2026-11-28
```

Omitting the `normquant` argument stops earlier in the chain, at the guarded kernel
(`3037bff8d13c…`, 6,054,850 B). Every intermediate artifact hash is pinned, so a mismatch aborts
rather than producing something plausible-looking from the wrong input.

Two caveats, both deliberate. The chain pins `tools/c2/make_splits.py` to its pre-2026-11-27 revision,
because a later change to how chunk-1 assume bounds are derived alters the emitted bytes; a byte-exact
replay needs the patcher of the day, not the newest one. And one optional stage needs
`reference/inkling-package/prepare.loom`, which is published — the prepare stage is what retargets the
head to `head_weights.loom`.

The 5.8 MB built program is also in `evidence/programs/` if you would rather serve it than build it.

Model weights and the SDK are not distributed here; the derived Loom programs are, under the upstream Apache-2.0 terms recorded in NOTICE.md. Large binary test fixtures are not: they are regenerable and carry a program stamp. See [NOTICE.md](NOTICE.md) for provenance and redistribution boundaries. Inspect deployment tooling and adapt it to a dedicated test environment before running service-changing commands.

## Testing it the way it was tested

`docs/TOOLING.md` is the methodology, and the harnesses ship with it. The rule that shapes every
measurement is that **only interleaved A/B ratios are trustworthy** — absolute throughput drifts up to
20% across sessions on this card — followed by pre-registered decision rules, fixture provenance stamps,
and bounded windows that restore production from a trap.

Every window directory under `tools/c2/` carries its own question, its pre-registered `rules.json`, its
analyzer and the JSON its verdict was computed from. If a number in `docs/RESULTS.md` has no window
behind it, that is a defect worth reporting.

What is not here is listed in `docs/NOT-PUBLISHED.md` — third-party material, other people's private
data, and 95 MB of regenerable fixtures. Nothing is withheld for advantage.

## Where this work sits

Two repositories, one research programme:

- **[report-001](https://github.com/17-of-12/report-001)** — the technical report on the autonomous
  engineering methodology that produced this optimisation work, including the measurements that failed.
- **this repository** — the kernels, the harness and the evidence.

Nothing here is for sale. `PUBLISHING.md` states the rule that governs what ships: publish by default,
withhold only for third-party rights, third-party privacy, or regenerable bulk data — never
for competitive advantage, because there is none to protect.

## What is next

`TODO.md` is the ordered list, with the evidence for each item; `docs/INSTRUMENT.md` specifies the
outcome instrument that gates the behaviour-change candidates (int8 KV, LoopCD, table swaps). Short
version: the measurement comes first, because nothing else can be judged without it.

## Scope, roadmap and how to cite this

`ROADMAP.md` lists what is next (independent reconstruction, a same-regime baseline comparison), what
would extend the work (other RDNA4 parts, Strix Halo) and what is deliberately not planned. `CITATION.cff`
is at the root, so GitHub offers **Cite this repository** if you reference these measurements.

## Scope and future work

The demonstrated target is one R9700 running Inkling 2 Mini with Loom 0.3.0. Other models, RDNA architectures, driver versions and SDK releases are not yet qualified by this release. The reported results are internal measurements, not independent benchmarks or a comparative ranking against other inference engines.

Useful next steps include packaging a clean reconstruction workflow, repeating the baseline-to-current comparison under identical sampling and clock conditions, expanding correctness coverage for the attention producer-to-combine interface, and evaluating portability of the transformations and qualification methods.

## Contributing

Independent reproductions, benchmark corrections, alternative kernel implementations and portability experiments are welcome. When reporting performance, please include GPU and software versions, program identity, model and cache formats, sampling settings, actual context depth, concurrency and whether the prefix cache was active.

Open an [issue](https://github.com/17-of-12/loom-optimized/issues) or submit a pull request. Measurements that challenge the existing findings are as valuable as measurements that confirm them.

## License and acknowledgments

Project-authored code and tools are released under the MIT + NO CLAUDE License (MITNC-1.0); documentation and evidence are designated CC BY 4.0. Third-party components retain their respective terms. See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) for details.

This independent project builds on the work of the AMD Loom ecosystem, the Inkling 2 Mini model developers, and the Lean and LARK verification communities. It is not an official AMD or Thinking Machines release.

Developed by **[17 of 12](https://github.com/17-of-12)**.
