#!/usr/bin/env python3
"""score.py — execution-based scorer for instrument tasks (docs/INSTRUMENT.md).

Families:
    repair    copy the task's buggy source_code + test_code into a temp dir,
              overwrite the source with the candidate's solution.py, run
              `python3 test_solution.py` with timeout=task['timeout_s'];
              exit 0 -> PASS.
    lean      needs a `lean` on PATH (absent -> SKIP: LEAN_BINARY_MISSING,
              exit 3). Present: assemble header + goal + ' :=' + proof +
              '#print axioms <name>', run `lean --no-sorry --error-if-warnings`,
              parse the axiom footprint and compare to
              expected_axiom_footprint. Unparseable footprint -> FAIL
              (LEAN_FOOTPRINT_UNPARSED), never a silent pass.
    retrieval not built yet: explicit scoring -> exit 2 FAMILY_NOT_IMPLEMENTED;
              --selftest reports them as SKIP (FAMILY_NOT_IMPLEMENTED).

CLI:
    score.py <task_id> --output-dir DIR   score a candidate answer
    score.py --list                       list task ids (id, family, difficulty)
    score.py --selftest                   validate every task: reference must
                                          PASS (or SKIP for lean without a
                                          binary), and for repair the BUGGY
                                          source must FAIL; summary line
                                          'selftest: N pass, M skip, K fail'

Exit codes:
    0  PASS
    1  FAIL (includes SCORE_TIMEOUT)
    2  named input error
    3  environment skip

Named error codes (always prefix the diagnostic line; exit-2 diagnostics go
to stderr, PASS/FAIL/SKIP result lines go to stdout):
    TASK_NOT_FOUND  TASK_SCHEMA_INVALID  OUTPUT_DIR_MISSING  ANSWER_MISSING
    SCORE_TIMEOUT   REFERENCE_MISSING    FAMILY_NOT_IMPLEMENTED
    LEAN_BINARY_MISSING  LEAN_COMPILE_FAILED  LEAN_FOOTPRINT_UNPARSED
    AXIOM_FOOTPRINT_MISMATCH  TEST_EXIT_<n>  BUGGY_SOURCE_PASSES
    REFERENCE_TACTICS_INVALID
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_DIR = HERE / "tasks"
REFERENCES_DIR = HERE / "references"

EXIT_PASS, EXIT_FAIL, EXIT_INPUT, EXIT_SKIP = 0, 1, 2, 3

FAMILIES = ("repair", "lean", "retrieval")
IMPLEMENTED_FAMILIES = ("repair", "lean", "retrieval")
FAMILY_ANSWER_FILE = {"repair": "solution.py", "lean": "answer.lean",
                      "retrieval": "answer.txt"}
LEAN_TACTIC_WHITELIST = frozenset(
    "rfl simp omega decide exact apply intro cases induction constructor".split())

_THEOREM_RE = re.compile(r"\btheorem\s+([A-Za-z_][A-Za-z0-9_']*)\s*:")


class TaskError(Exception):
    """A refusal/skip. The message ALWAYS starts with the named error code."""

    def __init__(self, code, detail, exit_code=None):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.exit_code = exit_code if exit_code is not None else EXIT_INPUT


def is_nonempty_str(v):
    return isinstance(v, str) and v.strip() != ""


def validate_task(task):
    """Strict schema check for the families this scorer implements.

    Raises TaskError(TASK_SCHEMA_INVALID) with the offending field named."""
    if not isinstance(task, dict):
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"task root must be a JSON object, got {type(task).__name__}")
    for key in ("id", "family", "source", "prompt"):
        if not is_nonempty_str(task.get(key)):
            raise TaskError("TASK_SCHEMA_INVALID", f"field {key!r} must be a non-empty string")
    fam = task["family"]
    if fam not in FAMILIES:
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"field 'family' must be one of {FAMILIES}, got {fam!r}")
    diff = task.get("difficulty")
    if isinstance(diff, bool) or not isinstance(diff, int) or not 1 <= diff <= 3:
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"field 'difficulty' must be an integer 1-3, got {diff!r}")
    to = task.get("timeout_s")
    if isinstance(to, bool) or not isinstance(to, (int, float)) or to <= 0:
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"field 'timeout_s' must be a positive number, got {to!r}")
    exp = task.get("expected")
    if not isinstance(exp, dict):
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"field 'expected' must be an object, got {type(exp).__name__}")
    if fam == "repair":
        for key in ("source_code", "test_code"):
            if not is_nonempty_str(task.get(key)):
                raise TaskError("TASK_SCHEMA_INVALID",
                                f"repair field {key!r} must be a non-empty string")
    elif fam == "lean":
        if not is_nonempty_str(task.get("header")):
            raise TaskError("TASK_SCHEMA_INVALID",
                            "lean field 'header' must be a non-empty string")
        goal = task.get("goal")
        if not is_nonempty_str(goal):
            raise TaskError("TASK_SCHEMA_INVALID",
                            "lean field 'goal' must be a non-empty string")
        if "\n" in goal:
            raise TaskError("TASK_SCHEMA_INVALID", "lean field 'goal' must be a single line")
        if not _THEOREM_RE.search(goal):
            raise TaskError("TASK_SCHEMA_INVALID",
                            "lean field 'goal' must be a 'theorem <name> : <type>' statement")
        eaf = task.get("expected_axiom_footprint")
        # [] is valid (axiom-free); all() over [] is True, so this accepts it.
        if not isinstance(eaf, list) or not all(is_nonempty_str(x) for x in eaf):
            raise TaskError("TASK_SCHEMA_INVALID",
                            "lean field 'expected_axiom_footprint' must be a list of strings")


def load_task(task_id):
    """Load and validate instrument/tasks/<task_id>.json."""
    path = TASKS_DIR / f"{task_id}.json"
    if not path.is_file():
        raise TaskError("TASK_NOT_FOUND",
                        f"no task file {path} (expected instrument/tasks/{task_id}.json)")
    try:
        task = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise TaskError("TASK_SCHEMA_INVALID", f"{path.name}: unreadable JSON ({e})")
    validate_task(task)
    if task["id"] != task_id:
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"{path.name}: field 'id' is {task['id']!r}, does not match "
                        f"filename stem {task_id!r}")
    return task


def run_proc(cmd, cwd, timeout, what):
    """Run cmd with a hard timeout; SCORE_TIMEOUT on expiry."""
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise TaskError("SCORE_TIMEOUT",
                        f"{what} exceeded timeout_s={timeout}", EXIT_FAIL)
    return p.returncode, p.stdout, p.stderr


def tail(text, n=15):
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def score_repair(task, outdir):
    """Run the candidate's solution.py against the task's test_solution.py."""
    code = (outdir / FAMILY_ANSWER_FILE["repair"]).read_text()
    tmp = tempfile.mkdtemp(prefix="score_repair_")
    try:
        src_path = os.path.join(tmp, "solution.py")
        test_path = os.path.join(tmp, "test_solution.py")
        # The task's buggy source goes in first; the candidate overwrites it.
        with open(src_path, "w") as fh:
            fh.write(task["source_code"])
        with open(test_path, "w") as fh:
            fh.write(task["test_code"])
        with open(src_path, "w") as fh:
            fh.write(code)
        rc, out, err = run_proc([sys.executable, "test_solution.py"], tmp,
                                task["timeout_s"], "test_solution.py")
        if rc == 0:
            return EXIT_PASS, f"PASS {task['id']}", []
        return EXIT_FAIL, f"FAIL {task['id']}", \
            [f"TEST_EXIT_{rc}: test_solution.py exited {rc}", tail(out + "\n" + err)]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def parse_footprint(output, name):
    """Parse the axiom footprint from lean output.

    Accepts the Lean 4 `#print axioms` line (`<name>.axioms := []` /
    `<name>.axioms := ax1, ax2`) and the alternate `axioms used: <list>`
    harness format. Returns a list of axiom names, or None if unparseable
    (the caller then FAILs — never a silent pass)."""
    m = re.search(r"^[ \t]*['`]?[A-Za-z0-9_'.]+\s*\.axioms\s*:=\s*(.*?)\s*$",
                  output, re.M)
    if not m:
        m = re.search(r"axioms used:\s*(.*)", output)
    if not m:
        return None
    return _parse_axiom_list(m.group(1))


def _parse_axiom_list(s):
    s = (s or "").strip()
    if not s or s == "[]":
        return []
    s = s.strip("[]").strip()
    return [t for t in re.split(r"[,\s]+", s) if t]


def score_lean(task, outdir):
    """Compile the candidate proof with core Lean and check the axiom footprint."""
    lean = shutil.which("lean")
    if lean is None:
        return EXIT_SKIP, "SKIP: LEAN_BINARY_MISSING", \
            ["LEAN_BINARY_MISSING: no `lean` on PATH; this box cannot score lean tasks"]
    proof = (outdir / FAMILY_ANSWER_FILE["lean"]).read_text().strip()
    if not proof:
        return EXIT_FAIL, f"FAIL {task['id']}", \
            ["ANSWER_MISSING: answer.lean is empty"]
    m = _THEOREM_RE.search(task["goal"])
    name = m.group(1) if m else "candidate"
    body = (task["header"].rstrip("\n") + "\n"
            + task["goal"].strip() + " :=\n"
            + proof + "\n"
            + f"#print axioms {name}\n")
    tmp = tempfile.mkdtemp(prefix="score_lean_")
    try:
        f = os.path.join(tmp, "candidate.lean")
        with open(f, "w") as fh:
            fh.write(body)
        rc, out, err = run_proc([lean, "--no-sorry", "--error-if-warnings", f], tmp,
                                task["timeout_s"], "lean")
        if rc != 0:
            return EXIT_FAIL, f"FAIL {task['id']}", \
                [f"LEAN_COMPILE_FAILED: lean exited {rc}", tail(out + "\n" + err, 20)]
        footprint = parse_footprint(out + "\n" + err, name)
        if footprint is None:
            return EXIT_FAIL, f"FAIL {task['id']}", \
                ["LEAN_FOOTPRINT_UNPARSED: no '<name>.axioms :=' or 'axioms used:' "
                 "block found in lean output; refusing to pass an unmeasured proof",
                 tail(out + "\n" + err, 10)]
        expected = sorted(task.get("expected_axiom_footprint", []))
        if sorted(footprint) != expected:
            return EXIT_FAIL, f"FAIL {task['id']}", \
                [f"AXIOM_FOOTPRINT_MISMATCH: expected {expected}, got {sorted(footprint)}"]
        return EXIT_PASS, f"PASS {task['id']}", []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def score_task(task, outdir):
    """Score one candidate answer dir. Returns (exit_code, result_line, err_lines).

    Raises TaskError for named input errors (exit 2) and SCORE_TIMEOUT (exit 1)."""
    fam = task["family"]
    if fam not in IMPLEMENTED_FAMILIES:
        raise TaskError("FAMILY_NOT_IMPLEMENTED",
                        f"family {fam!r} (task {task['id']!r}) is not implemented in "
                        f"this scorer build; only {IMPLEMENTED_FAMILIES} are scored")
    answer = outdir / FAMILY_ANSWER_FILE[fam]
    if not answer.is_file():
        raise TaskError("ANSWER_MISSING",
                        f"no candidate answer {answer} (expected "
                        f"{FAMILY_ANSWER_FILE[fam]} in {outdir})")
    if fam == "repair":
        return score_repair(task, outdir)
    if fam == "retrieval":
        return score_retrieval(task, outdir)
    return score_lean(task, outdir)


def score_retrieval(task, outdir):
    """Exact-decimal match of the computed value. Any number in the answer may match, so
    formatting differences are tolerated; a wrong value never is."""
    import re as _re
    from decimal import Decimal, InvalidOperation

    text = (outdir / FAMILY_ANSWER_FILE["retrieval"]).read_text(encoding="utf-8", errors="replace")
    want_raw = str(task["expected"]["value"])
    try:
        want = Decimal(want_raw)
    except InvalidOperation:
        raise TaskError("TASK_SCHEMA_INVALID",
                        f"expected.value {want_raw!r} is not a decimal")
    found = []
    for tok in _re.findall(r"[-+]?\d+(?:\.\d+)?", text):
        try:
            found.append(Decimal(tok))
        except InvalidOperation:
            continue
    if not found:
        return EXIT_FAIL, f"FAIL {task['id']}", \
            [f"ANSWER_NO_NUMBER: answer file contained no numeric token (want {want_raw})"]
    if want in found:
        return EXIT_PASS, f"PASS {task['id']}", []
    return EXIT_FAIL, f"FAIL {task['id']}", \
        [f"ANSWER_MISMATCH: expected {want_raw}, answer file offered "
         f"{', '.join(str(v) for v in found[:5])}"]


def static_lean_check(proof):
    """Offline sanity check for a reference proof (used when no lean binary
    exists). Returns None if acceptable, else a reason string: no `sorry`,
    and every tactic step starts with a whitelisted core tactic."""
    if re.search(r"\bsorry\b", proof):
        return "reference proof contains 'sorry'"
    for step in re.split(r"[;\n]+", proof):
        step = step.strip()
        if not step:
            continue
        first = step.split(None, 1)[0]
        if first not in LEAN_TACTIC_WHITELIST:
            return (f"tactic {first!r} not in whitelist "
                    f"{sorted(LEAN_TACTIC_WHITELIST)}")
    return None


def iter_task_files():
    if not TASKS_DIR.is_dir():
        raise TaskError("TASK_NOT_FOUND", f"tasks directory {TASKS_DIR} does not exist")
    return sorted(TASKS_DIR.glob("*.json"))


def cmd_list():
    n = 0
    for p in iter_task_files():
        n += 1
        try:
            t = json.loads(p.read_text())
            print(f"{t.get('id', p.stem)}\t{t.get('family', '?')}\t"
                  f"{t.get('difficulty', '?')}")
        except json.JSONDecodeError as e:
            print(f"TASK_SCHEMA_INVALID: {p.name} unreadable ({e}); listed as ? "
                  f"(file present)", file=sys.stderr)
            print(f"{p.stem}\t?\t?")
    return EXIT_PASS


def _selftest_task(task, stem):
    """Score one task's reference (+ buggy source for repair).

    Returns (count, line) where count is 'pass' | 'skip' | 'fail'."""
    tid = task.get("id", stem)
    fam = task.get("family")
    if fam not in FAMILIES:
        return "fail", f"FAIL {stem}: TASK_SCHEMA_INVALID: family {fam!r} is not in {FAMILIES}"
    if fam not in IMPLEMENTED_FAMILIES:
        return "skip", f"SKIP {stem}: FAMILY_NOT_IMPLEMENTED (retrieval scoring is not built yet)"

    answer_key = FAMILY_ANSWER_FILE[fam]
    ref_path = REFERENCES_DIR / f"{stem}.json"
    if not ref_path.is_file():
        return "fail", f"FAIL {tid}: REFERENCE_MISSING: {ref_path}"
    try:
        ref = json.loads(ref_path.read_text())
    except json.JSONDecodeError as e:
        return "fail", f"FAIL {tid}: TASK_SCHEMA_INVALID: reference {ref_path.name} unreadable ({e})"
    if not isinstance(ref, dict) or not is_nonempty_str(ref.get(answer_key)):
        return "fail", f"FAIL {tid}: TASK_SCHEMA_INVALID: reference must be {answer_key!r}: <text>"
    ref_answer = ref[answer_key]

    if fam == "lean":
        problem = static_lean_check(ref_answer)
        if problem:
            return "fail", f"FAIL {tid}: REFERENCE_TACTICS_INVALID: {problem}"

    # (a) score the reference answer
    with tempfile.TemporaryDirectory(prefix=f"selftest_{stem}_") as td:
        (Path(td) / answer_key).write_text(ref_answer)
        try:
            rc, line, errs = score_task(task, Path(td))
        except TaskError as e:
            return "fail", f"FAIL {tid}: {e}"
    if rc == EXIT_FAIL:
        return "fail", f"FAIL {tid}: REFERENCE_NOT_PASSING: {errs[0] if errs else 'reference answer failed its own task'}"
    if rc == EXIT_SKIP:
        return "skip", f"SKIP {tid}: LEAN_BINARY_MISSING (static check ok)"

    # (b) repair only: the BUGGY source must FAIL — a repair task the buggy
    # code passes is not a measurement item.
    if fam == "repair":
        with tempfile.TemporaryDirectory(prefix=f"selftest_buggy_{stem}_") as td:
            (Path(td) / "solution.py").write_text(task["source_code"])
            try:
                rc2, line2, errs2 = score_task(task, Path(td))
            except TaskError as e:
                return "fail", f"FAIL {tid}: {e}"
        if rc2 == EXIT_FAIL:
            return "pass", line
        if rc2 == EXIT_PASS:
            return "fail", (f"FAIL {tid}: BUGGY_SOURCE_PASSES: {tid} is not a "
                            "measurement item — the buggy source passes its own test; "
                            "fix or discard the task")
        return "fail", f"FAIL {tid}: BUGGY_SOURCE_UNEXPECTED_{rc2}: buggy source scored {line2!r}"
    return "pass", line


def cmd_selftest():
    n_pass = n_skip = n_fail = 0
    for p in iter_task_files():
        try:
            task = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            print(f"FAIL {p.stem}: TASK_SCHEMA_INVALID: unreadable JSON ({e})")
            n_fail += 1
            continue
        if isinstance(task, dict) and is_nonempty_str(task.get("id")) \
                and task["id"] != p.stem:
            print(f"FAIL {p.stem}: TASK_SCHEMA_INVALID: field 'id' is "
                  f"{task['id']!r}, does not match filename stem {p.stem!r}")
            n_fail += 1
            continue
        if isinstance(task, dict) and task.get("family") in IMPLEMENTED_FAMILIES:
            try:
                validate_task(task)
            except TaskError as e:
                print(f"FAIL {p.stem}: {e}")
                n_fail += 1
                continue
        try:
            count, line = _selftest_task(task, p.stem)
        except TaskError as e:
            print(f"FAIL {p.stem}: {e}")
            n_fail += 1
            continue
        print(line)
        if count == "pass":
            n_pass += 1
        elif count == "skip":
            n_skip += 1
        else:
            n_fail += 1
    print(f"selftest: {n_pass} pass, {n_skip} skip, {n_fail} fail")
    return EXIT_PASS if n_fail == 0 else EXIT_FAIL


USAGE = ("usage: score.py <task_id> --output-dir DIR\n"
         "       score.py --list\n"
         "       score.py --selftest\n"
         "exit codes: 0 PASS, 1 FAIL, 2 named input error, 3 environment skip")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    task_id = None
    output_dir = None
    listing = selftest = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--list":
            listing = True
        elif a == "--selftest":
            selftest = True
        elif a == "--output-dir":
            i += 1
            if i >= len(argv):
                print("OUTPUT_DIR_MISSING: --output-dir requires a value",
                      file=sys.stderr)
                return EXIT_INPUT
            output_dir = argv[i]
        elif a.startswith("--output-dir="):
            output_dir = a.split("=", 1)[1]
        elif a in ("-h", "--help"):
            print(__doc__)
            return EXIT_PASS
        elif task_id is None:
            task_id = a
        else:
            print(USAGE, file=sys.stderr)
            return EXIT_INPUT
        i += 1

    try:
        if listing:
            return cmd_list()
        if selftest:
            return cmd_selftest()
        if task_id is None or output_dir is None:
            print(USAGE, file=sys.stderr)
            return EXIT_INPUT
        outdir = Path(output_dir)
        if not outdir.is_dir():
            print(f"OUTPUT_DIR_MISSING: {output_dir} does not exist "
                  "(or is not a directory)", file=sys.stderr)
            return EXIT_INPUT
        task = load_task(task_id)
        rc, line, errs = score_task(task, outdir)
    except TaskError as e:
        print(str(e), file=sys.stderr)
        return e.exit_code
    print(line)
    for e in errs:
        print(e, file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
