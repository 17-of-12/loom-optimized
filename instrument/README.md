# instrument/

Execution-based scorer for the outcome instrument designed in
`docs/INSTRUMENT.md` ("What our version measures": task completion scored by
execution — no rubric, no model judging). The corpus holds **60 tasks: 26
repair, 22 lean, 12 retrieval**, each with a known-good reference answer.
Retrieval tasks are generated from a spec (`docgen.py`), deep-context prompts
are built by `depth.py`, and `run.py` drives an OpenAI-compatible endpoint
end-to-end.

## Layout

- `tasks/` — one JSON per task + `SCHEMA.md` (the schema, read it first).
- `references/` — one known-good answer per task (`{"solution.py": …}` / `{"answer.lean": …}` / `{"value": …}` + distractor metadata for retrieval). Never embedded in the task JSON, so the prompt cannot leak the answer.
- `score.py` — the scorer (CLI below).
- `docgen.py` — generates the 12 retrieval tasks + references from an embedded spec (fixed ~62k-char synthetic documents; facts exactly once, distractors, one arithmetic step; deterministic — two `--build`s are byte-identical, verified with `cmp`).
- `depth.py` — deterministic deep-context prompt builder (token estimate = chars/4, documented as an estimate, not a tokenizer count).
- `run.py` — endpoint runner: residency check → deep prompt → chat → row persisted BEFORE scoring → `score.py`.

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
- **retrieval**: scores `answer.txt` against `references/<id>.json["value"]`:
  whitespace-normalized comparison, tolerant of a trailing period and a
  `VALUE`/`value:` prefix line (exact `VALUE` is also accepted), but a
  wrong-but-plausible distractor value is FAIL. Distractor values are
  verified against the reference by the selftest.

Also: `python3 instrument/score.py --list` (ids, families, difficulties) and
`python3 instrument/score.py --selftest`.

## Exit codes

| code | meaning |
|------|---------|
| 0 | PASS |
| 1 | FAIL (includes `SCORE_TIMEOUT`) |
| 2 | named input error (includes `FAMILY_NOT_IMPLEMENTED`) |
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
FAIL; (c) for retrieval, verify the distractor values are distinct from the
reference. Lean tasks without a binary are SKIP (`LEAN_BINARY_MISSING`) plus a
static check that the reference proof contains no `sorry` and uses only the
whitelisted tactics (`rfl simp omega decide exact apply intro cases induction
constructor`). Summary line: `selftest: N pass, M skip, K fail`; exit 0 iff
`K == 0`.

## Deep context (`depth.py`)

Depth is the context length the model must carry to find and complete the
task. `depth.py` writes a ready-to-send prompt at a requested estimated depth
(chars/4 — an estimate, printed as such in every report):

```
python3 instrument/depth.py --task repair_07 --depth 32000 --out /tmp/p
python3 instrument/depth.py --task lean_15 --depth 124000 --variant middle --out /tmp/p124
python3 instrument/depth.py --selftest
```

The fill is traversal content, not repetition: a deterministic corpus of
distinct function stubs and log windows seeded by `random.Random(seed)`
(default 1337). For repair tasks the buggy module is embedded in the corpus as
a labeled `SNAPSHOT SNAP-0001` block (~40% down) and the task block — placed
`--variant tail` (default), `middle`, or `head` — names the snapshot and its
line number. Same seed + args → byte-identical output (verified by the
selftest with two CLI runs and `cmp`). The selftest also checks depth accuracy
(±2% at the 8K/32K/124K tiers), exact-once task text, placement, and that a
head-placed prompt trimmed to half its length still contains the task.

## Running tasks (`run.py`)

```
python3 instrument/run.py --base-url URL --model ID --tasks repair_01,lean_02 \
    --depth 32000 --out results.jsonl [--variant tail] [--session-id SID] \
    [--timeout 300] [--seed 1337]
python3 instrument/run.py --selftest
```

- Residency is checked ONCE against `GET /v1/models` before any task runs:
  empty `data` (the capwin-20261129 trap) or an unlisted model id → every row
  is `MODEL_NOT_RESIDENT` and no chat call is made.
- One JSONL row per task: `task_id, family, depth, placement, wall_time_s,
  completion_tokens, finish_reason, score_exit, pass_fail, error, content`.
  The row is written **before** scoring, so a scoring crash never loses the
  completion (covered by the selftest).
- Artifact extraction: the row's `content` is the model's final content
  verbatim (the endpoint keeps reasoning in `message.reasoning_content`, a
  separate field, so reasoning never enters the row or the scorer). Before
  scoring, `extract_artifact` unwraps the final content: the LAST fenced
  block whose language tag matches the family (repair: python/py; lean:
  lean/lean4), else the last fenced block, else the whole content — a
  markdown wrapper (preamble prose + fence) must not mask a correct answer,
  and an unterminated trailing fence (a completion cut off by the
  `max_tokens` cap) still yields its block. Covered by the selftest.
- Named row errors: `ENDPOINT_UNREACHABLE`, `MODEL_NOT_RESIDENT`,
  `RUN_TIMEOUT`, `SCORE_FAILED`. Scoring FAIL/SKIP is a measurement result,
  not a runner error. Exit 0 iff no row carries a named error.
- `--session-id` is sent as the `X-Loom-Session` header.
- `--selftest` exercises the whole flow offline with a stub transport (no
  network): reference answers score PASS/SKIP as expected, and each named
  error path is covered.

## The sentence

A task the base already passes is calibration, not measurement.
