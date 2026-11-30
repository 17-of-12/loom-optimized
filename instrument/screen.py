#!/usr/bin/env python3
"""Base-ignorance screening for the outcome instrument (docs/INSTRUMENT.md).

Replays recorded attempts for each task through the scorer and partitions
the suite:

  KEEP         -- tasks the base fails at least once (pass rate < 1.0);
                  these are the measurement items.
  CALIBRATION  -- tasks the base passes every attempt:
                  "calibration, not measurement".
  SKIPPED      -- scorer exit code 3 (environment skip). Counted
                  separately; a skip is never counted as a keep or a
                  calibration.

Stop rule: if fewer than --keep-min tasks survive, print
  SCREEN_STOP: N tasks survive (< keep_min) ...
with the real count and exit 2. The suite is not weakened to reach a number.

Usage:
  python3 instrument/screen.py --responses R.jsonl [--tasks-dir DIR] [--keep-min 50]
  python3 instrument/screen.py --selftest

R.jsonl: one line per attempt: {"task_id": "repair_01", "response": "<raw artifact content>"}.
Each response is written verbatim to the family's artifact filename in a fresh
temp dir and graded by executing instrument/score.py. The artifact filename is
the task definition's "artifact" field, or (for the sibling repair/lean
convention) the single key of references/<task_id>.json, defaulting to
"answer.txt".

Scoring contract with instrument/score.py (owned by another agent): its CLI
is `score.py <task_id> --output-dir DIR`, where DIR already contains the
candidate answer file (the family answer file, e.g. answer.txt); score.py
loads task definitions from its own instrument/tasks directory. Exit 0 =
pass, exit 1 = fail, exit 2 = named input error, exit 3 = environment skip.
Note: the current score.py build does not implement retrieval scoring yet
(FAMILY_NOT_IMPLEMENTED, exit 2); screen.py surfaces that as FAIL for
retrieval tasks until the scorer lands it.
If instrument/score.py is not present, a task definition carrying its own
"test"/"test_code" script is graded by the built-in harness (this is what
--selftest uses); a task with neither scorer available aborts the run with
SCORER_MISSING instead of crashing.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections import OrderedDict
from pathlib import Path

INSTRUMENT_DIR = Path(__file__).resolve().parent
SCORE_PY = INSTRUMENT_DIR / "score.py"
DEFAULT_TASKS_DIR = INSTRUMENT_DIR / "tasks"
DEFAULT_KEEP_MIN = 50
ATTEMPT_TIMEOUT = 300  # seconds per scored attempt

SCORER_MISSING = "SCORER_MISSING"


class ScorerMissing(Exception):
    """No usable scorer: score.py absent and the task def has no embedded test."""


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------

def load_responses(path: str) -> list[tuple[str, str]]:
    """Read the responses JSONL -> [(task_id, response), ...] in file order."""
    out: list[tuple[str, str]] = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{lineno}: bad JSON: {e}") from e
            if not isinstance(obj, dict) or "task_id" not in obj or "response" not in obj:
                raise ValueError(f"{path}:{lineno}: expected object with task_id and response")
            out.append((str(obj["task_id"]), obj["response"]))
    if not out:
        raise ValueError(f"{path}: no attempts found")
    return out


def load_task_def(task_id: str, tasks_dir: Path) -> dict:
    p = Path(tasks_dir) / f"{task_id}.json"
    if not p.is_file():
        raise ValueError(f"task definition not found: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def resolve_artifact(task_id: str, task_def: dict, tasks_dir: Path) -> str:
    """Family's artifact filename: explicit 'artifact' field, else the single
    key of references/<task_id>.json (repair/lean convention), else answer.txt."""
    if task_def.get("artifact"):
        return task_def["artifact"]
    ref_path = Path(tasks_dir).parent / "references" / f"{task_id}.json"
    if ref_path.is_file():
        keys = list(json.loads(ref_path.read_text(encoding="utf-8")).keys())
        if len(keys) == 1:
            return keys[0]
    return "answer.txt"


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------

def _classify(rc: int) -> str:
    if rc == 0:
        return "PASS"
    if rc == 3:
        return "SKIP"
    return "FAIL"


def _write_artifact(workdir: Path, task_id: str, task_def: dict,
                    response: str, tasks_dir: Path | None) -> None:
    artifact = resolve_artifact(task_id, task_def, tasks_dir) if tasks_dir is not None \
        else task_def.get("artifact", "answer.txt")
    (workdir / artifact).write_text(response, encoding="utf-8")


def _score_via_score_py(task_id: str, workdir: Path, tasks_dir: Path | None) -> str:
    # score.py contract: `score.py <task_id> --output-dir DIR`; the answer
    # file must already sit in DIR (written by _write_artifact).
    cmd = [sys.executable, str(SCORE_PY), task_id, "--output-dir", str(workdir)]
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=ATTEMPT_TIMEOUT)
    return _classify(cp.returncode)


def _score_via_test_script(workdir: Path, task_def: dict) -> str:
    """Built-in harness: run the task's embedded assert test in the workdir."""
    test = task_def.get("test") or task_def.get("test_code")
    if test is None:
        raise ScorerMissing("task definition has no embedded 'test'/'test_code' to grade with")
    (workdir / "_test.py").write_text(test, encoding="utf-8")
    cp = subprocess.run(
        [sys.executable, "_test.py"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=ATTEMPT_TIMEOUT,
    )
    return _classify(cp.returncode)


def score_attempt(task_def: dict, workdir: Path, response: str,
                  task_id: str, tasks_dir: Path | None = None,
                  force_builtin: bool = False) -> str:
    """Grade one attempt: write the response to the artifact, run the scorer.

    Returns "PASS", "FAIL", or "SKIP" (exit code 3 = environment skip).
    Raises ScorerMissing when score.py is absent and the task def has no
    embedded test script.
    """
    _write_artifact(workdir, task_id, task_def, response, tasks_dir)
    if not force_builtin and SCORE_PY.is_file():
        return _score_via_score_py(task_id, workdir, tasks_dir)
    if "test" in task_def or "test_code" in task_def:
        return _score_via_test_script(workdir, task_def)
    raise ScorerMissing(
        f"{SCORER_MISSING}: instrument/score.py is not present and task "
        f"{task_id!r} has no embedded 'test' to grade with"
    )


# ---------------------------------------------------------------------------
# screening
# ---------------------------------------------------------------------------

def run_screen(responses: list[tuple[str, str]], tasks_dir: Path,
               keep_min: int = DEFAULT_KEEP_MIN, force_builtin: bool = False) -> dict:
    """Replay attempts per task and partition into keep / calibration / skipped.

    Returns {"keep": [...], "calibration": [...], "skipped": [...],
             "rows": [...], "stop_line": str | None}.
    A task is KEEP if it fails at least once; CALIBRATION if it passes every
    non-skipped attempt and never fails; SKIPPED (task level) if every
    attempt was an environment skip.
    """
    by_task: "OrderedDict[str, list[str]]" = OrderedDict()
    for task_id, response in responses:
        by_task.setdefault(task_id, []).append(response)

    rows = []
    keep: list[str] = []
    calibration: list[str] = []
    skipped: list[str] = []
    skip_attempts = 0

    for task_id in sorted(by_task):
        attempts = by_task[task_id]
        task_def = load_task_def(task_id, Path(tasks_dir))
        passes = 0
        fails = 0
        for response in attempts:
            with tempfile.TemporaryDirectory(prefix="screen_") as wd:
                status = score_attempt(
                    task_def, Path(wd), response,
                    task_id=task_id,
                    tasks_dir=Path(tasks_dir) if not force_builtin else None,
                    force_builtin=force_builtin,
                )
            if status == "PASS":
                passes += 1
            elif status == "SKIP":
                skip_attempts += 1
            else:
                fails += 1
        rate = passes / len(attempts)
        if fails >= 1:
            status = "KEEP"
            keep.append(task_id)
        elif passes >= 1:
            status = "CALIBRATION"
            calibration.append(task_id)
        else:
            status = "SKIPPED"
            skipped.append(task_id)
        rows.append({
            "task_id": task_id,
            "attempts": len(attempts),
            "passes": passes,
            "fails": fails,
            "skips": len(attempts) - passes - fails,
            "rate": round(rate, 4),
            "status": status,
        })

    stop_line = None
    if len(keep) < keep_min:
        stop_line = (
            f"SCREEN_STOP: {len(keep)} tasks survive (< keep_min {keep_min}). "
            "Stopping: do not weaken the suite to reach a number."
        )
    return {
        "keep": keep,
        "calibration": calibration,
        "skipped": skipped,
        "skip_attempts": skip_attempts,
        "rows": rows,
        "stop_line": stop_line,
    }


def print_table(result: dict) -> None:
    print("task_id          attempts  passes  rate    status")
    for row in result["rows"]:
        print(
            f"{row['task_id']:<16} {row['attempts']:>8} {row['passes']:>7} "
            f"{row['rate']:>7.3f}  {row['status']}"
        )
    for tid in result["calibration"]:
        print(f"  {tid}: calibration, not measurement")
    skipped = ", ".join(result["skipped"]) if result["skipped"] else "none"
    print(
        f"keep={len(result['keep'])} calibration={len(result['calibration'])} "
        f"skipped_tasks={len(result['skipped'])} skipped_attempts={result['skip_attempts']} "
        f"(skipped: {skipped})"
    )


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------

def _selftest() -> int:
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
        line = f"{'PASS' if ok else 'FAIL'} {name}"
        if detail and not ok:
            line += f" ({detail})"
        print(line)

    buggy = "def add(a, b):\n    return a + b - 1\n"
    fixed = "def add(a, b):\n    return a + b\n"
    test = "from calc import add\nassert add(2, 3) == 5\n"

    with tempfile.TemporaryDirectory(prefix="screen_selftest_") as td:
        tasks_dir = Path(td) / "tasks"
        tasks_dir.mkdir()
        task_ids = [f"repair_s{i:02d}" for i in range(1, 13)]
        for tid in task_ids:
            task_def = {
                "task_id": tid,
                "family": "repair",
                "description": "Fix add() so the assert test passes.",
                "artifact": "calc.py",
                "test": test,
            }
            (tasks_dir / f"{tid}.json").write_text(json.dumps(task_def), encoding="utf-8")

        # Known pattern: first 9 tasks -> attempt 1 buggy, attempts 2-5 fixed
        # (KEEP); last 3 tasks -> all 5 attempts fixed (CALIBRATION).
        lines = []
        for i, tid in enumerate(task_ids):
            for attempt in range(5):
                buggy_first = i < 9
                content = buggy if (buggy_first and attempt == 0) else fixed
                lines.append(json.dumps({"task_id": tid, "response": content}))
        responses_path = Path(td) / "responses.jsonl"
        responses_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        responses = load_responses(str(responses_path))
        result = run_screen(responses, tasks_dir, keep_min=DEFAULT_KEEP_MIN,
                            force_builtin=True)
        print_table(result)

        expected_keep = sorted(task_ids[:9])
        expected_cal = sorted(task_ids[9:])
        check(
            "keep set is exactly the 9 failing-first tasks",
            sorted(result["keep"]) == expected_keep,
            f"got {sorted(result['keep'])}",
        )
        check(
            "calibration set is exactly the 3 all-pass tasks",
            sorted(result["calibration"]) == expected_cal,
            f"got {sorted(result['calibration'])}",
        )
        check(
            "rates: keep tasks 4/5, calibration 5/5",
            all(r["passes"] == 4 and r["rate"] == 0.8 for r in result["rows"]
                if r["status"] == "KEEP")
            and all(r["passes"] == 5 and r["rate"] == 1.0 for r in result["rows"]
                    if r["status"] == "CALIBRATION"),
            f"rows={[(r['task_id'], r['passes']) for r in result['rows']]}",
        )
        stop = result["stop_line"]
        check(
            "stop rule reports 9 survivors",
            stop is not None and "SCREEN_STOP: 9 tasks survive" in stop,
            f"stop_line={stop!r}",
        )
        if stop:
            print(stop)

    print(f"selftest: {0 if failures == 0 else failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Base-ignorance screening of the instrument suite.")
    ap.add_argument("--responses", help="responses JSONL, one line per attempt")
    ap.add_argument("--tasks-dir", default=str(DEFAULT_TASKS_DIR),
                    help="directory of <task_id>.json task definitions")
    ap.add_argument("--keep-min", type=int, default=DEFAULT_KEEP_MIN,
                    help="minimum surviving tasks before the screen must stop (default 50)")
    ap.add_argument("--selftest", action="store_true", help="run built-in checks and exit")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()
    if not args.responses:
        ap.error("--responses is required (or use --selftest)")

    try:
        responses = load_responses(args.responses)
        result = run_screen(responses, Path(args.tasks_dir), keep_min=args.keep_min)
    except ScorerMissing as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except (ValueError, json.JSONDecodeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    print_table(result)
    if result["stop_line"]:
        print(result["stop_line"])
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
