# opt4 records — per-arm program pins (added 2026-12-18)

Disambiguates the `compare_*.json` records after the independent verification lane
(`work/verify-scaleout/REPORT.md` §4.1) found that `compare_base.json` reports opt2's
**scale-out** deltas while the report prose said "opt2 base". This file pins each record
to exactly one program so "base" cannot mean two different programs across lanes.

This lane's "base" arm is opt2's scale-out program, not opt2's unoptimised base.

| record | arm | source `.loom` sha (12) | `runs/<arm>/kernel.hsaco` sha (16) | pm/pl/po.raw shas (16) |
|---|---|---|---|---|
| `compare_base.json` | base | `7f5aefe6f9d1` (= `out/llm.int8so.loom`, deployed) | `5a417466b92fb5ea` | `076e47e1b935814c` / `b7d14e3f7ec2a963` / `070dbc718158168e` |
| `compare_p1.json` | p1 | `71703037531c` | `0e9142c2779a9e1d` | same three (outputs bit-identical) |
| `compare_s.json` | s | `97881376fe13` | `4dea9f97b98604fc` | same three (outputs bit-identical) |
| `compare_v_all.json` | v_all | `b627af7ac941` | `6a6cc70cc76d860b` | same three (outputs bit-identical) |
| (none — not run) | c | `fbbc527e31e2` | `5a417466b92fb5ea` (= base, byte-identical) | — |

`compare_base.json`'s `pm/pl/po.raw` are byte-identical to `work/opt2/runs/q1/scaleout/`, and
its oracle deltas (pm `1.7493815118729827e-08` / pl `4.518676004039435e-06` /
po `1.665416380358664e-07`) equal `work/opt2/runs/q1/scaleout/compare.json`.

opt2's unoptimised **base** (source `5ade575ff7f7` / hsaco `42cad52048ce`,
`work/opt2/runs/q1/base/`) reports different deltas: pm `1.7671073784808478e-08` /
pl `4.518676004039435e-06` / po `1.8614246788395405e-07`
(`work/opt2/runs/q1/base/compare.json`).

Each `compare_*.json` records the compare of exactly one arm's program: the four arms all
derive from `7f5aefe6…` and produce bit-identical outputs, hence one identical
`oracle_cmp` block in all four records (corroborated by `work/verify-scaleout/REPORT.md` §3).
