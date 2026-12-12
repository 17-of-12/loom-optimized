#!/usr/bin/env python3
"""verify_pre_registration.py — the C0 gate: serve-correctness BEFORE pre-registration (L4).

Third failure class, 2026-12-12 (docs/50 row 116 family, see
docs/WINDOW-LOAD-REHEARSAL.md §1.3): the C1 treatment program e47eac5e
(rel-bias slab merged into %rel_bias at offset 65536) compiled clean
(errors=0), passed allocation-check (0 findings) and the L1 matrix (12/12,
pm/pl/po EXACT), and was PRE-REGISTERED as the card window's treatment arm —
and only then, at the handoff's probe-only rehearsal, turned out to answer
the 17 x 23 completion probe as ' User: 23 level: 23 ...' instead of 391.
The window correctly stopped with 0 measured rounds, but the lane had
already committed a pre-registration for a program that is not servable.
Compile and L1 demonstrably do not detect this class; only a served
completion does.

The C0 rule this enforces:

  A pre-registration record that pins a treatment program for a card window
  is not usable unless a serve-correctness record EXISTS for that exact
  program sha: a probe-only serve on the NPU (serve_deck.sh --probe-only:
  registration ready + the 17 x 23 completion answers 391 + production
  restored and verified) recorded BEFORE the measurement window runs.
  The lane stages files, runs the probe-only serve (~5 min, no measured
  rounds), and writes the pre-registration only after the probe passes.
  The handoff's rehearsal (re-probe right before the window) stays as the
  second gate; this verifier is the fail-closed first one.

Record shapes (JSON):

  pre-registration (written by the lane):
    { "arms": { "B_treatment"|"B": { "program_sha256": "<64 hex>" } }, ... }

  serve-correctness (written by the lane after the probe-only serve):
    {
      "record_type": "serve-correctness",
      "arm": "B",
      "program_sha256": "<the exact pre-registered sha>",
      "status": "PASS" | "FAILED",
      "utc": "<ISO-8601 Z>",
      "probe": { "rc": 0, "ok": true, "tail": "... OK-PROBE: ..." },
      "evidence": [ ... ]
    }

Usage:
  verify_pre_registration.py --pre-registration PATH
                             [--serve-correctness PATH]... [--serve-correctness-dir DIR]
                             [--arm B]

  --serve-correctness    a serve-correctness record file (repeatable)
  --serve-correctness-dir a directory to scan for *.json records; a file
                         counts only if it carries "record_type":
                         "serve-correctness" (other records in the dir are
                         ignored)
  --arm                  which arm to gate (default B)

Exit codes:
  0   SERVE-CORRECT  — the newest serve-correctness record for the pinned
                       program sha is a passing probe
  1   NEVER-PROBED   — no serve-correctness record for the pinned sha: the
                       program was never probed on the NPU; stage it and run
                       serve_deck.sh --probe-only before pre-registering
  2   KNOWN-NOT-SERVABLE — the newest record for the pinned sha is a FAILED
                       probe; the program is not servable; fix the program
                       and re-probe (or re-pin a new sha with a passing probe)
  3   UNDETERMINED   — malformed records, a missing/undecodable program pin,
                       a passing record missing its probe fields, or
                       contradictory records that cannot be ordered
  4   usage error

Stdlib-only, dependency-free (system python3 on the repo host or a worktree).
The verifier never serves anything itself; it only audits records.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

ARM_KEYS_B = ("B_treatment", "B", "armB", "treatment")
ARM_KEYS_A = ("A_control", "A", "armA", "control")
HEX64 = set("0123456789abcdef")


def die(code, msg):
    sys.stderr.write("verify_pre_registration: %s\n" % msg)
    sys.exit(code)


def load_json(path, what):
    try:
        with open(path, "r") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        die(3, "cannot read %s %s: %s" % (what, path, e))


def norm_arm(v):
    v = str(v)
    return "B" if v in ("B", "B_treatment", "armB", "treatment") else (
        "A" if v in ("A", "A_control", "armA", "control") else v)


def arm_pin(pre_reg, arm):
    """The pinned program sha for the requested arm, or None."""
    arms = pre_reg.get("arms")
    if not isinstance(arms, dict):
        die(3, "pre-registration has no 'arms' object")
    keys = ARM_KEYS_B if arm == "B" else ARM_KEYS_A  # noqa: defined above
    for k in keys:
        a = arms.get(k)
        if isinstance(a, dict):
            sha = a.get("program_sha256") or a.get("program_sha")
            if isinstance(sha, str) and len(sha) == 64 and set(sha.lower()) <= HEX64:
                return sha.lower()
            if sha is not None:
                die(3, "arm %s program pin is not a 64-hex sha256: %r" % (arm, sha))
    die(3, "pre-registration arms object has no %s pin (tried %s)"
        % (arm, "/".join(keys)))


def parse_utc(s):
    if not isinstance(s, str) or not s:
        return None
    t = s.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(t)
    except ValueError:
        return None


def collect_records(paths, dirs):
    recs = []
    seen = set()
    for p in paths:
        seen.add(os.path.abspath(p))
        recs.append((p, load_json(p, "serve-correctness record")))
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, "*.json"))):
            if os.path.abspath(p) in seen:
                continue
            seen.add(os.path.abspath(p))
            try:
                with open(p, "r") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                continue  # a non-record file in the dir is not this gate's concern
            if isinstance(doc, dict) and doc.get("record_type") == "serve-correctness":
                recs.append((p, doc))
    return recs


def valid_pass(doc, pin, arm):
    """True iff this record counts as a PASSING serve-correctness probe for
    the pinned program of the requested arm. Any structural problem in a
    record that claims PASS exits 3 (a half-evidenced pass is worse than no
    record: the lane must re-run the probe and rewrite the record)."""
    if doc.get("program_sha256", "").lower() != pin:
        return False
    if norm_arm(doc.get("arm", "")) != arm:
        return False
    if doc.get("status") != "PASS":
        return False
    probe = doc.get("probe")
    if not isinstance(probe, dict) or probe.get("rc") != 0 or probe.get("ok") is not True:
        die(3, "PASS record %s lacks a passing probe (need probe.rc==0 and probe.ok==true): %r"
            % (doc.get("record", "unknown"), probe))
    if parse_utc(doc.get("utc")) is None:
        die(3, "PASS record %s lacks a parseable 'utc' timestamp" % doc.get("record", "unknown"))
    return True


def selftest():
    def mk_pre(sha):
        return {"arms": {"A_control": {"program_sha256": "c" * 64},
                         "B_treatment": {"program_sha256": sha}}}

    def mk_rec(sha, status, utc, rc=0, ok=True):
        return {"record_type": "serve-correctness", "arm": "B",
                "program_sha256": sha, "status": status, "utc": utc,
                "probe": {"rc": rc, "ok": ok, "tail": "OK-PROBE: loaded, verified"},
                "evidence": ["selftest"]}

    good = "e" * 64
    other = "f" * 64
    tmp = tempfile.mkdtemp(prefix="verify_pre_reg_selftest.")
    pre_path = os.path.join(tmp, "pre-registration.json")
    json.dump(mk_pre(good), open(pre_path, "w"))

    arm_a_rec = {**mk_rec(good, "PASS", "2026-12-12T07:00:00Z"), "arm": "A"}
    cases = [
        # (name, records written, expected exit)
        ("pass", [mk_rec(good, "PASS", "2026-12-12T07:00:00Z")], 0),
        ("none", [], 1),
        ("other-sha", [mk_rec(other, "PASS", "2026-12-12T07:00:00Z")], 1),
        ("failed", [mk_rec(good, "FAILED", "2026-12-12T07:36:31Z", rc=4, ok=False)], 2),
        ("pass-then-failed", [mk_rec(good, "PASS", "2026-12-12T06:00:00Z"),
                              mk_rec(good, "FAILED", "2026-12-12T07:36:31Z", rc=4, ok=False)], 2),
        ("failed-then-pass", [mk_rec(good, "FAILED", "2026-12-12T06:00:00Z", rc=4, ok=False),
                              mk_rec(good, "PASS", "2026-12-12T08:00:00Z")], 0),
        # same passing shape but arm "A": must not count for arm B
        ("arm-A-record", [arm_a_rec], 1),
    ]

    def run(records, extra_args=()):
        # directory mode, exactly like the handoff invokes it: the records live as
        # *.json files in a dir that is scanned for record_type serve-correctness
        case_dir = os.path.join(tmp, "case")
        shutil.rmtree(case_dir, ignore_errors=True)
        os.makedirs(case_dir)
        for i, r in enumerate(records):
            json.dump(r, open(os.path.join(case_dir, "sc-%d.json" % i), "w"))
        cmd = [sys.executable, os.path.abspath(__file__),
               "--pre-registration", pre_path, "--serve-correctness-dir", case_dir]
        cmd += list(extra_args)
        p = subprocess.run(cmd, capture_output=True, text=True)
        return p.returncode

    failures = []
    for name, records, want in cases:
        got = run(records)
        if got != want:
            failures.append("%s: want %d got %d" % (name, want, got))

    # malformed JSON -> 3
    bad = os.path.join(tmp, "bad.json")
    open(bad, "w").write("{ not json")
    got = run([], extra_args=("--serve-correctness", bad))
    if got != 3:
        failures.append("malformed: want 3 got %d" % got)

    # PASS record missing probe.ok -> 3
    weak = {**mk_rec(good, "PASS", "2026-12-12T07:00:00Z")}
    weak["probe"] = {"rc": 0}
    p = os.path.join(tmp, "weak.json")
    json.dump(weak, open(p, "w"))
    got = run([], extra_args=("--serve-correctness", p))
    if got != 3:
        failures.append("weak-pass: want 3 got %d" % got)

    # pre-registration without a B pin -> 3
    pre2 = os.path.join(tmp, "pre2.json")
    json.dump({"arms": {"A_control": {"program_sha256": "c" * 64}}}, open(pre2, "w"))
    got = subprocess.run([sys.executable, os.path.abspath(__file__),
                          "--pre-registration", pre2, "--serve-correctness-dir", tmp],
                         capture_output=True, text=True).returncode
    if got != 3:
        failures.append("no-pin: want 3 got %d" % got)

    shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        for f in failures:
            sys.stderr.write("selftest FAIL: %s\n" % f)
        sys.exit(1)
    print("ALL EXPECTATIONS MET (%d cases)" % (len(cases) + 3))
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="C0 gate: the pre-registration's treatment program must have a "
                    "passing serve-correctness (probe-only) record. See the module "
                    "docstring and docs/WINDOW-LOAD-REHEARSAL.md.")
    ap.add_argument("--pre-registration", default=None)
    ap.add_argument("--serve-correctness", action="append", default=[])
    ap.add_argument("--serve-correctness-dir", action="append", default=[])
    ap.add_argument("--arm", default="B", choices=["A", "B"])
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(selftest())
    if not args.pre_registration:
        die(4, "--pre-registration is required (unless --selftest)")
    if not args.serve_correctness and not args.serve_correctness_dir:
        die(4, "give at least one --serve-correctness record or --serve-correctness-dir")
    pre_reg = load_json(args.pre_registration, "pre-registration record")
    if not isinstance(pre_reg, dict):
        die(3, "pre-registration record is not a JSON object")
    pin = arm_pin(pre_reg, args.arm)
    recs = collect_records(args.serve_correctness, args.serve_correctness_dir)
    matching = [(p, d) for (p, d) in recs
                if isinstance(d, dict)
                and norm_arm(d.get("arm", "")) == args.arm
                and isinstance(d.get("program_sha256"), str)
                and d["program_sha256"].lower() == pin]
    if not matching:
        for (p, d) in recs:
            if isinstance(d, dict) and norm_arm(d.get("arm", "")) == args.arm:
                print("note: serve-correctness record for arm %s covers a DIFFERENT program "
                      "(%s), not the pinned %s" % (args.arm,
                                                   str(d.get("program_sha256"))[:12], pin[:12]))
        die(1, "NEVER-PROBED: no serve-correctness record for the pinned arm-%s program %s... "
               "(stage the package and run serve_deck.sh --probe-only BEFORE pre-registering; "
               "then write the record)" % (args.arm, pin[:12]))
    latest = None
    for (p, d) in matching:
        ts = parse_utc(d.get("utc"))
        if ts is None:
            die(3, "serve-correctness record %s has no parseable 'utc' (cannot order it)" % p)
        if latest is None or ts >= latest[0]:
            latest = (ts, p, d)
    _, lp, ld = latest
    if ld.get("status") == "PASS" and valid_pass(ld, pin, args.arm):
        print("SERVE-CORRECT: arm %s program %s... newest probe %s PASSED at %s (%s)"
              % (args.arm, pin[:12], ld.get("utc"), ld.get("utc"), lp))
        sys.exit(0)
    if ld.get("status") == "FAILED":
        probe = ld.get("probe") or {}
        print("KNOWN-NOT-SERVABLE: arm %s program %s... newest probe %s FAILED "
              "(rc=%s, ok=%s) — %s"
              % (args.arm, pin[:12], ld.get("utc"), probe.get("rc"), probe.get("ok"), lp))
        die(2, "the pinned program is known not to be servable; fix the program and "
               "re-probe, or re-pin a new program sha with a passing probe record")
    die(3, "UNDETERMINED: newest record %s has status %r (need PASS or FAILED)"
          % (lp, ld.get("status")))


if __name__ == "__main__":
    main()
