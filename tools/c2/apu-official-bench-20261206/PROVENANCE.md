# Provenance for the official Inkling-2-Mini benchmark numbers

Source repository: `loom-fun/loom-bench`, directory `inkling/2026-12-02-91ce55f0/`, status FINAL.
Fetched 2026-12-06 from `https://raw.githubusercontent.com/loom-fun/loom-bench/main/inkling/2026-12-02-91ce55f0/`.
Model revision pinned by that export: `91ce55f03d890a39896787e714807c0610d0d8fd`.
Hardware (from `environment.json`): AMD Ryzen AI Max+ 395 / Radeon 8060S, 131 GB, 32 threads --
the same machine class as strix-play.

Files kept here are unmodified copies, so a claim in
`docs/OFFICIAL-BENCH-COMPARISON-20261206.md` can be recomputed rather than trusted:

| file | what it holds |
|---|---|
| `records/summary.csv` | per-configuration prefill / decode / acceptance by input length |
| `records/concurrency.csv` | four-stream aggregate, drafted and undrafted |
| `records/environment.json` | SDK version and wheel sha, hardware, sampling, scope |

Re-fetch command is the URL above; a byte difference means upstream revised the export, in which
case the numbers in our docs must be re-derived, not edited.
