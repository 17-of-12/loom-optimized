# Task schema — `instrument/tasks/`

Every file `instrument/tasks/<id>.json` is one task. `instrument/score.py`
loads exactly these files; a repair/lean file that does not validate is a task
bug (`TASK_SCHEMA_INVALID`). One JSON per task, UTF-8.

Retrieval tasks are owned by a separate workstream and are still in flight
under this directory; the scorer in this build does not implement that family
(`FAMILY_NOT_IMPLEMENTED`). Their field set below is reserved, not enforced.

## Common fields

| field          | type            | meaning |
|----------------|-----------------|---------|
| `id`           | string          | Must equal the filename stem (`repair_01`, `lean_01`, `retrieval_01`, …). |
| `family`       | string          | `repair` \| `lean` \| `retrieval`. |
| `difficulty`   | integer 1–3     | Difficulty tercile, used for stratification (the instrument stratifies by difficulty tercile, not corpus frequency). |
| `source`       | string          | Provenance. All seed tasks are `"authored for this repo"`. |
| `prompt`       | string          | What the candidate is told. Must never contain the answer or the location of the bug — the candidate sees `prompt` plus (for repair) `source_code`. |
| `timeout_s`    | number > 0      | Hard subprocess timeout for scoring the candidate. Expiry → `SCORE_TIMEOUT`, counted as FAIL. |
| `expected`     | object          | The scoring contract for the family (see below). |

## Family fields

### `repair`

- `source_code` (string) — the buggy module, exactly as the candidate receives it. It becomes the file `solution.py` in the scoring sandbox.
- `test_code` (string) — a plain-python test, run as `test_solution.py`: imports the `solution` module, asserts the documented behaviour, prints `PASS <id>`, ends with `sys.exit(0)`. Any non-zero exit (assertion failure, exception, syntax error) = task failed. Stdlib only; no network, no fixtures, no dependencies.
- `expected` = `{"exit_code": 0}`.

A repair task is a measurement item only if the buggy `source_code` FAILS
`test_code` and a correct fix PASSES it. `score.py --selftest` enforces both
and reports `BUGGY_SOURCE_PASSES` (task bug) when the buggy code passes.

### `lean`

- `header` (string) — lines placed verbatim above the theorem. Core only: no `import Mathlib`, no custom axioms.
- `goal` (string) — a single-line theorem statement with no proof, e.g. `theorem instr_01_two_plus_two : 2 + 2 = 4`. The scorer extracts the theorem name from this line for `#print axioms <name>`; the statement must match `theorem <name> : <type>`.
- `expected_axiom_footprint` (list of strings) — the exact set of axioms the proof may use. All seed goals are axiom-free: `[]`. The candidate fails on any mismatch (`AXIOM_FOOTPRINT_MISMATCH`); an unparseable footprint fails (`LEAN_FOOTPRINT_UNPARSED`) — never a silent pass.
- `expected` = `{"axiom_footprint": []}`.

Reference proofs must use only core tactics: `rfl simp omega decide exact apply
intro cases induction constructor`, and no `sorry` (checked statically by
`--selftest` when no `lean` binary is present).

### `retrieval` (reserved — separate workstream; scorer exits 2 `FAMILY_NOT_IMPLEMENTED`)

- `document_text` (string) — the long document with the target fact buried at depth.
- `question` (string) — the question whose answer requires the buried fact.
- `answer_chain` (list) — the fact → inference steps → final answer chain the response must contain.
- `generator_seed` (int or string) — seed for document regeneration (paired runs use the same seed).
- `expected` — family-defined (in flight; e.g. `{"type": "exact_number", "value": "…"}`).

## Candidate output format

The scorer reads exactly one file from `--output-dir`:

| family     | file          | content |
|------------|---------------|---------|
| `repair`   | `solution.py` | the complete fixed module (replaces the buggy `source_code`). |
| `lean`     | `answer.lean` | the proof only (tactic block). No header, no statement — the harness supplies both. |
| `retrieval`| `answer.txt`  | reserved. |

A missing answer file is `ANSWER_MISSING` (exit 2), not a silent fail.

## Known-good answers

`instrument/references/<id>.json` — one known-good answer per task, keyed by
the output filename:

- repair: `{"solution.py": "<full fixed module>"}`
- lean: `{"answer.lean": "intro n; rfl"}`

References live **outside** the task JSON on purpose: the prompt (and anything
the candidate sees) can never leak the answer. `score.py --selftest` scores
every reference and requires PASS.
