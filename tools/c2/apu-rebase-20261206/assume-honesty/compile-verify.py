#!/usr/bin/env python3
"""compile-verify.py - compile every touched root from both programs and compare the artifacts.

AGENTS.md 7 ("no fabricated receipts") and the task's step 3: every kernel whose source was touched
must still compile, on both targets the fleet ships for. The root list is read from the patch
record (`out/assumes-patch.json`), never from a remembered list, so the set of compiled roots is
exactly the set of changed kernels - and any root that compiles in one program and not the other is
a STOP, reported as such rather than explained away.

An `index.assume` is not always free: the compiler range-checks loads with it, so narrowing a
range can change the emitted addressing and the code object's bytes. The table therefore records,
per root and per target, both hashes *and* both register footprints from the compile report, so a
changed hash is characterised (same registers + different bytes = addressing) instead of argued.

Pre-existing failures are detected, not assumed: a root that fails in the *base* program is
labelled `pre-existing` (and cross-checked against records/compile-matrix.json when that file
exists) so it cannot be mistaken for damage from the patch.

Usage: compile-verify.py [PATCH_RECORD] [--source L] [--patched L] [--targets a,b]
                         [--out DIR] [--json FILE] [--matrix FILE]
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"   # AGENTS.md 2: production SDK
DEFAULT_RECORD = ("/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/"
                  "assumes-patch.json")
DEFAULT_MATRIX = ("/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/records/"
                  "compile-matrix.json")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def compile_one(program, root, target, outdir):
    """Compile `@root` of `program` for `target`; return (status, sha256|None, error|None)."""
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, "%s.%s.hsaco" % (root, target))
    report = os.path.join(outdir, "%s.%s.report.json" % (root, target))
    try:
        proc = subprocess.run([LOOM_COMPILE, program, "--target=amdgpu:%s" % target,
                               "--format=amdgpu-hsaco", "--root=@%s" % root, "--output=%s" % out,
                               "--compile-report=details", "--compile-report-output=%s" % report],
                              capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return "timeout", None, "loom-compile exceeded 600 s"
    if proc.returncode != 0 or not os.path.exists(out):
        return "fail", None, (proc.stderr or proc.stdout).strip().replace("\n", " ")[:300]
    return "ok", sha(out), None


def registers(report_path):
    """`(sgpr, vgpr)` from a compile report, or `(None, None)`."""
    try:
        rep = json.load(open(report_path))
    except (OSError, ValueError):
        return None, None
    out = {}
    for row in rep.get("residency_constraints", {}).get("rows", []):
        key = str(row.get("name", "")).split(".")[-1]
        if key in ("sgpr", "vgpr") and out.get(key) is None:
            out[key] = row.get("units")
    return out.get("sgpr"), out.get("vgpr")


def arm_of(program):
    """Which arm of records/compile-matrix.json a program path is the record of."""
    if "ref.llm" in program or program.endswith("ref.llm.loom"):
        return "base"
    if "rebase-fp8" in program:
        return "converted"
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record", nargs="?", default=DEFAULT_RECORD)
    ap.add_argument("--source", default="")
    ap.add_argument("--patched", default="")
    ap.add_argument("--targets", default="gfx1151,gfx1201")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--matrix", default=DEFAULT_MATRIX)
    args = ap.parse_args()

    rec = json.load(open(args.record))
    source = args.source or rec["source"]
    patched = args.patched or rec["out"]
    targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    roots = sorted({p["kernel"].split(":")[0] for p in rec["patches"]})
    outdir = args.out or os.path.join(os.path.dirname(os.path.abspath(args.record)),
                                      "compile-honest")
    json_path = args.json or os.path.join(outdir + ".json")
    matrix = {}
    if args.matrix and os.path.exists(args.matrix):
        matrix = json.load(open(args.matrix))

    rows, failures = [], []
    for root in roots:
        for target in targets:
            s_status, s_sha, s_err = compile_one(source, root, target,
                                                 os.path.join(outdir, "base"))
            p_status, p_sha, p_err = compile_one(patched, root, target,
                                                 os.path.join(outdir, "patched"))
            s_sgpr, s_vgpr = registers(os.path.join(outdir, "base",
                                                    "%s.%s.report.json" % (root, target)))
            p_sgpr, p_vgpr = registers(os.path.join(outdir, "patched",
                                                    "%s.%s.report.json" % (root, target)))
            identical = bool(s_sha) and s_sha == p_sha
            arm = arm_of(source)
            entry = matrix.get("%s/%s/%s" % (root, arm, target)) if (matrix and arm) else None
            known = "%s arm" % arm if isinstance(entry, dict) else None
            regression = (s_status == "ok") != (p_status == "ok")
            row = {"kernel": root, "target": target,
                   "base_status": s_status, "base_sha256": s_sha, "base_error": s_err,
                   "base_sgpr": s_sgpr, "base_vgpr": s_vgpr,
                   "patched_status": p_status, "patched_sha256": p_sha, "patched_error": p_err,
                   "patched_sgpr": p_sgpr, "patched_vgpr": p_vgpr,
                   "identical": identical,
                   "pre_existing_failure": known if (s_status != "ok") else None,
                   "regression": regression}
            rows.append(row)
            if regression:
                failures.append("%s/%s: status changed %s -> %s"
                                % (root, target, s_status, p_status))
            elif s_status != "ok" and not known:
                failures.append("%s/%s: base fails and no prior record explains it: %s"
                                % (root, target, s_err))
    ok_both = sum(1 for r in rows if r["base_status"] == "ok" and r["patched_status"] == "ok")
    summary = {"schema": "assume-honesty-compile/1", "compiler": LOOM_COMPILE,
               "source": source, "source_sha256": rec["source_sha256"],
               "patched": patched, "patched_sha256": rec["out_sha256"],
               "targets": targets, "roots": roots, "rows": rows,
               "compiles": len(rows),
               "compiled_both": ok_both,
               "byte_identical": sum(1 for r in rows if r["identical"]),
               "pre_existing_failures": sum(1 for r in rows if r["pre_existing_failure"]),
               "regressions": sum(1 for r in rows if r["regression"]),
               "failures": failures,
               "verdict": "pass" if not failures else "fail"}
    os.makedirs(os.path.dirname(os.path.abspath(json_path)), exist_ok=True)
    with open(json_path, "w") as fh:
        json.dump(summary, fh, indent=2, sort_keys=True)
        fh.write("\n")

    print("compiler %s" % LOOM_COMPILE)
    print("base     %s  %s" % (source, rec["source_sha256"]))
    print("patched  %s  %s" % (patched, rec["out_sha256"]))
    print("\n%-32s %-8s %-6s %-6s %-13s %-13s %-5s %-9s %s"
          % ("kernel", "target", "base", "ptch", "base sha", "ptch sha", "same",
             "s/v reg", "ptch s/v"))
    for r in rows:
        print("%-32s %-8s %-6s %-6s %-13s %-13s %-5s %-9s %s%s"
              % (r["kernel"], r["target"], r["base_status"], r["patched_status"],
                 (r["base_sha256"] or "-")[:12], (r["patched_sha256"] or "-")[:12],
                 "yes" if r["identical"] else "no",
                 "%s/%s" % (r["base_sgpr"], r["base_vgpr"]),
                 "%s/%s" % (r["patched_sgpr"], r["patched_vgpr"]),
                 "  [pre-existing: %s]" % r["pre_existing_failure"]
                 if r["pre_existing_failure"] else ""))
    print("\n%d roots x %d targets = %d compiles | ok in both: %d | byte-identical: %d | "
          "pre-existing failures: %d | regressions: %d -> %s"
          % (len(roots), len(targets), len(rows), ok_both, summary["byte_identical"],
             summary["pre_existing_failures"], summary["regressions"],
             summary["verdict"].upper()))
    for f in failures:
        print("  FAILURE %s" % f)
    print("json %s" % json_path)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
