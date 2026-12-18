# q2/q4 fixture + oracle adoption (2026-12-18)

Investigation 7fdd3cb1-497f-4e11-905b-db80aeb83ab2, lane `work/l1-reader`.

This lane had q1 fixtures and the q1 f64 oracle only. The q2/q4 kernels of the
q1 family (`g_ink_attn_split_span_q2`, `_q4` in `out/llm.int8.loom 5ade575f`)
had compiled hsacos but no L1 fixtures or oracle anywhere in the campaign.
The verify-scaleout lane built the missing fixtures and ran the kernels on the
emulator bridge; this lane adopted them into `runs/q2/int8` and `runs/q4/int8`
and replaced the structural-only check of rows 1..3 with a real full-row f64
oracle.

## What was adopted

From `work/verify-scaleout/` (its commit `7b9de5d4`; source generator
`work/verify-scaleout/gen_q2q4_fixtures.py`, source comparator
`work/verify-scaleout/compare_q2q4.py`):

| file (in runs/q{2,4}/int8) | q2 sha256 | q4 sha256 |
|---|---|---|
| arena.raw | 9a057f7cd97661a9 | 9a057f7cd97661a9 (q1 arena, reused) |
| metadata.raw | 1bd55f667f3ef4fd | 434766a1e27d7697 |
| origins.raw | ae618b17220d9494 | ae618b17220d9494 (q1 origins, reused) |
| q_in.raw | 520f19142c588b1f | a1886a40fc1c8dcf |
| r_in.raw | f0922445d0fa7147 | 5fcd3d605120adfb |
| rel_bias.raw | 579587013b7c3bc0 | 579587013b7c3bc0 (q1 rel_bias, reused) |
| kernel.hsaco | 1490134244ccefad | 5fac84740f1d1ce5 |
| pm/pl/po.raw (emulator outputs) | 0c9760e5608de2b8 (pm) | 8dc50c9b291c7d18 (pm) |

Full shas are in the `runs/q{2,4}/manifest.json` files (written by
`gen_fixture_q2q4.py`), the verify-scaleout lane's
`work/verify-scaleout/FIXTURES-q2q4.txt`, and its REPORT.md.

Kernel derivation (out/llm.int8.loom 5ade575f; bodies in
`work/opt2/q{1,2,4}_body.txt`):

- q1 L45640 `%len_ok = index.cmp eq, %length, %c1` (1 row)
- q2 L46453 `%len_ok = index.cmp eq, %length, %c2` (2 rows)
- q4 L47663 `%len_ok = index.cmp uge, %length, %c3` (4 rows, cb step 4)

All three share `workgroups(%spans, 8, 64) workgroup_size(96, 1, 1)` and the
identical launch signature. With start=1040 the rows sit at pool positions
1040..1043, so every row gets n_pages = 66 = the q1 arena size (same 66 pages,
same page walk). Row 0's q/r are the reference q1 row, so row 0 of a q2/q4 run
is byte-identical to the q1 base run (verified: pm row0 sha 7f1031dbb2379ccf =
opt2 q1 base pm.raw). Rows 1..3 are seeded draws (rng seeds 20261217+1000*row,
+7 for r — preserved in the adopted generator, so regeneration is
byte-for-byte reproducible).

## Emulator evidence (verify-scaleout lane)

Bridge runs of the adopted fixtures: plugin wave_instructions 3,763,920 (q2)
and 6,537,408 (q4) — same wave count as the opt2 q1 base run, confirming the
same arena coverage per kernel launch.

## Lane tools (tracked)

- `gen_fixture_q2q4.py` — builds `runs/q2/int8` + `runs/q4/int8`
  idempotently; pins kernel.hsaco to `work/opt2/compile/compile-table.json`
  `results["base:q2"]/["base:q4"]`; fail-closed reproducibility guard (a
  re-generation that changes any payload sha aborts before touching disk).
- `oracle_q2q4.py` — f64 oracle for ALL rows (generalizes `oracle_q1.py`;
  per-row FAR tau-hysteresis + NEAR causal-masked online softmax in the exp2
  domain, per-chunk geometry read from the q2/q4 IR). Writes
  `expected.npz` (f64) + `expected_f32/expected.npz`, shapes
  `(tokens, 24, 64)` / `(tokens, 24, 64, 16, 8)`.
- `compare_q2q4.py` — fail-closed comparator: sentinel + finiteness on all
  rows, exact (NEG, 0, 0) on inactive splits (33 active / 31 inactive per row
  at start=1040), full-row oracle comparison with the q1 arm tolerances
  (pm abs 1e-3; pl/po abs 1e-2 + rel 1e-3), and the row-0 cross-kernel
  q2==q4 bit-identity check. Writes per-arm `compare.json` +
  `COMPARE-q2q4.txt` (this directory).
- `runs/q1/manifest.json` — `kernel_family` line added (q1 only; q2/q4 live
  in `runs/q2`, `runs/q4`) so future tooling cannot mistake the q1 fixtures
  for a generic "the q1-family fixture".

## Result (2026-12-18, this lane)

`COMPARE-q2q4.txt`: PASS on every row of both arms, max|d| at f32 rounding:

- q2 row0: pm 1.767107e-08, pl 4.518676e-06, po 1.861425e-07 (== recorded q1
  arm deltas; row0 vs the q1 expected.npz gives the same numbers)
- q2 row1: pm 1.795136e-08, pl 4.355903e-06, po 2.002849e-07
- q4 row2: pm 1.784720e-08, pl 4.405157e-06, po 1.818376e-07
- q4 row3: pm 1.979338e-08, pl 3.801141e-06, po 2.173282e-07
- q2 row0 == q4 row0 bit-identical (pm sha 7f1031dbb2379ccf...)

Note: `runs/` is gitignored in this lane, so the fixture payloads and the
per-arm `compare.json` are on-disk artifacts; what is tracked in git is the
tooling, this document, and `COMPARE-q2q4.txt`. Rebuilding the payloads from
git + `work/opt2` alone is possible via `gen_fixture_q2q4.py` (needs the q1
int8 payload as the row-0/arena source — keep one copy out of git somewhere
durable, e.g. the verify-scaleout lane where the payloads ARE tracked).
