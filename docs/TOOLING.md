# Testing it the way we tested it

The measurement discipline is the research contribution, not the numbers. This file says where each
piece of it lives, so a reader can audit the method and, with the same hardware, re-run it.

**What runs on any machine:** the reconstruction chain (`tools/reproduce_program.sh`), the fixture
provenance gate, and every analysis script that consumes recorded JSON. **What needs the card, the
model package and the SDK:** all timing and equivalence windows. Both are published. The difference is
stated per family below so nobody clones this expecting a three-command benchmark.

## The rules the harnesses implement

These are not conventions; each one exists because it was violated first and the violation is in
`docs/METHODOLOGY.md` or `docs/RESULTS.md` with a numbered entry.

1. **Temperature is 0 only for the greedy four-session campaign, and 1.0 for deployment comparisons.**
   Never compare across the two. `tools/c2/ablation/../c4_ladder.py` refuses `temperature: 0` and salts
   every prompt; `docs/BENCHMARK-METHOD.md` says why.
2. **Only interleaved A/B ratios are trustworthy.** Cross-day absolute throughput drifts up to ~20 %
   on this card. Same-session endpoints are acceptable; last week's number is not.
3. **1–3 % needs ≥16 adjacent pairs.** Four pairs at 50 % power cannot exclude a 1.6 % regression —
   which is why the normquant gate returns `measurably_faster: false` and ships on bit-exactness instead.
4. **Pre-registration.** Every card window ships a `rules.json` written before the first card
   invocation, and the decision is computed by the window's own analyzer. A window whose statistics
   were chosen after seeing the data is void.
5. **Fixtures carry the program they were built for.** `PROGRAM.sha256` inside the fixture directory;
   `tools/fixture_program.py` refuses a missing, `UNKNOWN` or mismatched stamp before the card is
   touched. An unstamped fixture directory is a bug, not a shortcut.
6. **Data-contract preflight.** A fixture a kernel walks as an index table is checked for layout,
   bounds and maximum computed offset before dispatch. A self-equality check cannot catch bad data;
   the GPU catches it as a page fault.
7. **Instrument microseconds are not service microseconds.** The benchmark folds different buffer base
   addresses into immediates than the service does; some kernels are byte-identical across the two and
   some are different code. Absolute per-launch times describe an instrument specialisation.
   `tools/c2/results-fulladv-t4-20261127/CODEID.md` is the reference record.
8. **Every card invocation is bounded, and every window restores production from a trap.** A window
   that can leave the service down is not a window.

## Where the harnesses live

| family | path | runs where | purpose |
|---|---|---|---|
| reconstruction | `tools/reproduce_program.sh` | any CPU | rebuild the deployed program from published inputs |
| fixture provenance | `tools/fixture_program.py` | any CPU | refuse fixtures built for a different program |
| variant deployment | `tools/serve-variant.sh` | card host | swap a variant with a backup, verify, restore |
| card windows | `tools/c2/<family>-win-*/`, `tools/c2/<family>-card-*/` | card | one directory per window: driver, analyzer, `rules.json`, results |
| equivalence gates | `tools/c2/*/gate*.py`, `check_*.py` | CPU + card | KL, top-1, bit-exactness, ulp budget |
| kernel ablation patchers | `tools/c2/ablation/make_*.py` | any CPU | the transformations themselves |
| emulator bridge | `tools/c2/ablation/*/run_*bridge*.sh`, `gen_*_inputs.py` | emulator host | feeds a kernel to the emulator and reads counters |
| engine probes | `tools/c2/engine-probes/` | card | questions about the engine, not the program |

Each window directory is self-describing: `README.md` or `NOTES.md` states the question, the
pre-registered rule, and the verdict; `results/` holds the JSON the verdict was computed from. If a
number appears in `docs/RESULTS.md` without a window directory behind it, treat that as a defect and
open an issue.

## The honest gaps

- **No single entry point.** There is no `make bench`. Every window was driven by hand, on one card,
  under a maintenance discipline that lives in prose. That is a weakness and it is visible in the
  directory names.
- **Some scripts assume the original host layout.** Paths are redacted to `[home]`, `[gpu-host]`,
  `[emulator-host]`; a few also assume services and package locations that only existed there. They are
  published as the record of what ran, not as a turnkey suite. Read them before running them.
- **Fixtures are not shipped** (95 MB of `.npy` and captured arenas, regenerable). Every generator that
  produced them is here, and every fixture directory name in the results matches a generator.
- **Implementation gaps are recorded, never patched quietly.** See `docs/CORRECTIONS-LOG.md`.

## What a re-run should check first

If you are going to test one thing, make it rule 2: take the current deployed program and a candidate,
interleave them in one session, and see whether the ratio survives. The absolute numbers will not
reproduce — the card, the driver version and the host load have all moved — and that is the point.
