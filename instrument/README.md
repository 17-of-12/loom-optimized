# instrument/

Execution-based scorer for the outcome instrument designed in
`docs/INSTRUMENT.md` ("What our version measures": task completion scored by
execution — no rubric, no model judging). This build contains the scorer and
the 12 seed tasks (6 repair, 6 lean). Retrieval tasks and their scorer are a
separate workstream.

## Layout

- `tasks/` — one JSON per task + `SCHEMA.md` (the schema, read it first).
- `references/` — one known-good answer per task (`{"solution.py": …}` / `{"answer.lean": …}`). Never embedded in the task JSON, so the prompt cannot leak the answer.
- `score.py` — the scorer (CLI below).

## How to add a task

1. Read `tasks/SCHEMA.md`.
2. Write `tasks/<id>.json` (`id` must equal the filename stem).
   - **repair**: a buggy `source_code` plus a plain-python `test_code` (asserts,
     `print("PASS <id>")`, `sys.exit(0)` at the end; stdlib only). The test
     must fail on the buggy code and pass on a correct fix — `--selftest`
     enforces both; a repair task the buggy code passes is a task bug
     (`BUGGY_SOURCE_PASSES`), not a measurement item.
   - **lean**: core tactics only (no Mathlib), safe goals, single-line `goal`,
     `expected_axiom_footprint: []`.
3. Write the known-good answer to `references/<id>.json`.
4. Run `python3 instrument/score.py --selftest` — it must end `… 0 fail`
   (exit 0).
5. Screen before counting: run the task against the current deployed program;
   a task the base already passes is calibration, not measurement.

## How to score

```
python3 instrument/score.py <task_id> --output-dir DIR
```

- **repair**: copies the task's `source_code` and `test_code` into a temp dir,
  overwrites the source with the candidate's `solution.py`, runs
  `python3 test_solution.py` with `timeout=task['timeout_s']`; exit 0 → PASS.
- **lean**: `shutil.which('lean')` — absent → prints `SKIP: LEAN_BINARY_MISSING`
  and exits 3 (expected on this box: there is no lean binary here). Present →
  assembles `header + goal + " :=" + proof + "#print axioms <name>"`, runs
  `lean --no-sorry --error-if-warnings file.lean`, parses the
  `axioms used:` / `<name>.axioms :=` block and compares it to
  `expected_axiom_footprint`; an unparseable footprint FAILs as
  `LEAN_FOOTPRINT_UNPARSED` (never a silent pass).
- **retrieval**: not built yet — explicit scoring exits 2 `FAMILY_NOT_IMPLEMENTED`.

Also: `python3 instrument/score.py --list` (ids, families, difficulties) and
`python3 instrument/score.py --selftest`.

## Exit codes

| code | meaning |
|------|---------|
| 0 | PASS |
| 1 | FAIL (includes `SCORE_TIMEOUT`) |
| 2 | named input error (also `FAMILY_NOT_IMPLEMENTED` on an explicit retrieval request) |
| 3 | environment skip (`LEAN_BINARY_MISSING`) |

Named error codes: `TASK_NOT_FOUND`, `TASK_SCHEMA_INVALID`,
`OUTPUT_DIR_MISSING`, `ANSWER_MISSING`, `SCORE_TIMEOUT`, `REFERENCE_MISSING`,
`FAMILY_NOT_IMPLEMENTED`, `LEAN_BINARY_MISSING`, `LEAN_COMPILE_FAILED`,
`LEAN_FOOTPRINT_UNPARSED`, `AXIOM_FOOTPRINT_MISMATCH`, `TEST_EXIT_<n>`,
`BUGGY_SOURCE_PASSES`, `BUGGY_SOURCE_UNEXPECTED_<n>`,
`REFERENCE_TACTICS_INVALID`, `REFERENCE_NOT_PASSING`. Exit-2 diagnostics go to
stderr; PASS/FAIL/SKIP result lines go to stdout.

## Selftest

```
python3 instrument/score.py --selftest
```

For every task present: (a) score the reference answer — must PASS, or SKIP
for lean without a binary; (b) for repair, score the BUGGY source and require
FAIL. Lean tasks without a binary are SKIP (`LEAN_BINARY_MISSING`) plus a
static check that the reference proof contains no `sorry` and uses only the
whitelisted tactics (`rfl simp omega decide exact apply intro cases induction
constructor`). Summary line: `selftest: N pass, M skip, K fail`; exit 0 iff
`K == 0`.

## The sentence

A task the base already passes is calibration, not measurement.
