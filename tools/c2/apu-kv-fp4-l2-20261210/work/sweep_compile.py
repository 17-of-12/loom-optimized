#!/usr/bin/env python3
"""Step 4 compile gate, one sweep (run two in parallel: arm-fp8, arm-fp4).

Full-module parse (loom-format --check) of the arm's five program files, then a
per-root gfx1151 loom-compile of every exported kernel of the arm's llm.loom
AND the identical sweep of its source package -- the capture patch must change
no root's codegen verdict (identity was proven in step 3; this proves it for
codegen too). Root-only compilation is stricter than serve-time full-module
compilation for this program (the live baseline's own g_ink_concat_rms is
rejected root-only: SUBRANGE/009), so the gate is arm-vs-source equivalence,
not absolute pass -- a divergence where the arm fails but its source passes is
a stop; a shared failure is a documented root-only artifact.

Output: <outdir>/sweep-<tag>.json + per-root hsaco of passing arm roots.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

LCC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
LFMT = "/home/austinsr/loom-0.3.0/.venv/bin/loom-format"


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def roots_of(path):
    text = open(path).read()
    names = set()
    for m in re.finditer(
            r"kernel\.def(?:\s+target\([^)]*\))?(?:\s+export\(\"[^\"]*\"\))?\s+@(\w+)",
            text):
        names.add(m.group(1))
    return sorted(names)


def compile_root(prog, root, out, report=None):
    cmd = [LCC, prog, "--root=@" + root, "--target=amdgpu:gfx1151",
           "--format=amdgpu-hsaco", "--output=" + out]
    if report:
        cmd += ["--compile-report=details",
                "--compile-report-output=" + report]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        lines = (p.stderr + p.stdout).splitlines()
        err = ""
        for ln in lines:
            if "error [" in ln:
                err = ln.strip()[:300]
                break
        if not err:
            for ln in lines:
                if ln.strip():
                    err = "(no 'error [' line) " + ln.strip()[:280]
                    break
        return p.returncode, err
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def main():
    tag, arm_dir, pkg_dir, outdir = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    os.makedirs(outdir, exist_ok=True)
    for sub in ("arm", "src"):
        os.makedirs(os.path.join(outdir, sub), exist_ok=True)
    arm_llm = os.path.join(arm_dir, "program", "llm.loom")
    pkg_llm = os.path.join(pkg_dir, "program", "llm.loom")

    # A. full-module verify of the arm's five program files:
    # text -> bytecode conversion "verifies the complete module before output
    # is written". (loom-format --check is a canonical-FORMATTING check: the
    # production program files are not canonical, so it is recorded as info
    # only, not part of the gate.)
    parse = {}
    for f in ["llm.loom", "storage.loom", "prepare.loom", "control.loom",
              "service.loom"]:
        bc = os.path.join(outdir, "verify", f + ".loombc")
        os.makedirs(os.path.dirname(bc), exist_ok=True)
        p = subprocess.run([LFMT, "--from=text", "--to=bc",
                            os.path.join(arm_dir, "program", f),
                            "--output=" + bc],
                           capture_output=True, text=True, timeout=300)
        pc = subprocess.run([LFMT, "--from=text", "--check",
                             os.path.join(arm_dir, "program", f)],
                            capture_output=True, text=True, timeout=300)
        parse[f] = {"verify_rc": p.returncode,
                    "verify_output": (p.stderr + p.stdout).strip()[:200],
                    "canonical_rc": pc.returncode,
                    "canonical_output": (pc.stderr + pc.stdout).strip()[:120]}
    # model.json JSON-parse
    try:
        json.load(open(os.path.join(arm_dir, "model.json")))
        mjson = {"rc": 0, "output": "json parse ok"}
    except Exception as e:
        mjson = {"rc": 1, "output": str(e)[:200]}

    # B. per-root sweep, arm and source
    r_arm, r_pkg = roots_of(arm_llm), roots_of(pkg_llm)
    rows = []
    for i, root in enumerate(r_arm):
        a_rc, a_err = compile_root(arm_llm, root,
                                   os.path.join(outdir, "arm", root + ".hsa"))
        p_rc, p_err = compile_root(pkg_llm, root,
                                   os.path.join(outdir, "src", root + ".hsa"))
        rows.append({"root": root,
                     "arm": {"rc": a_rc, "err": a_err},
                     "source": {"rc": p_rc, "err": p_err},
                     "same_verdict": a_rc == p_rc})
        if (i + 1) % 25 == 0:
            print("  ...%d/%d" % (i + 1, len(r_arm)), flush=True)
    only_arm = [r for r in r_arm if r not in r_pkg]
    only_pkg = [r for r in r_pkg if r not in r_arm]
    regressions = [r for r in rows if r["arm"]["rc"] != 0
                   and r["source"]["rc"] == 0]
    improvements = [r for r in rows if r["arm"]["rc"] == 0
                    and r["source"]["rc"] != 0]
    shared_fail = [r["root"] for r in rows
                   if r["arm"]["rc"] != 0 and r["source"]["rc"] != 0]
    out = {
        "schema": "fp4l2-compile-sweep/1",
        "tag": tag,
        "arm_llm_sha256": sha256(arm_llm),
        "source_llm_sha256": sha256(pkg_llm),
        "target": "amdgpu:gfx1151",
        "parse": parse,
        "model_json": mjson,
        "roots": {"arm": len(r_arm), "source": len(r_pkg),
                  "only_arm": only_arm, "only_source": only_pkg},
        "pass_counts": {"arm": sum(1 for r in rows if r["arm"]["rc"] == 0),
                        "source": sum(1 for r in rows if r["source"]["rc"] == 0),
                        "shared_failures": shared_fail},
        "regressions": regressions,
        "improvements": improvements,
        "rows": rows,
    }
    out["verdict"] = ("pass" if not regressions
                      and all(p["verify_rc"] == 0 for p in parse.values())
                      and mjson["rc"] == 0 and not only_pkg
                      else "FAIL")
    dest = os.path.join(outdir, "sweep-%s.json" % tag)
    with open(dest, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(json.dumps({k: out[k] for k in
                      ("tag", "verdict", "parse", "model_json", "roots",
                       "pass_counts", "regressions", "improvements")},
                     indent=1)[:2500])
    print("record:", dest)
    sys.exit(0 if out["verdict"] == "pass" else 1)


if __name__ == "__main__":
    main()
