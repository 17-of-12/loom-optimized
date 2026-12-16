#!/usr/bin/env python3
"""parity.py — W14-B gfx1201 compile parity.

    base    = ../w11a-determinism-a/casper-deployed.w11a-det.loom      (the file W14-B patches)
    patched = ./casper-deployed.w14b-cov.loom                           (this lane's artifact)

Strict rules (any violation => exit 1):
  1. every root in build/roots.txt has exactly one recorded exit code per side;
  2. exit codes match base vs patched for every root (a patched-only failure is patch-induced);
  3. for roots that compile on both sides: status.code == 0 on both, target_legalization present
     on both sides or absent on both (presence drift = fail), invalid_ir_op_count == 0 on both;
  4. BYTE PARITY, in two directions:
       4a. every root that differs must be inside the affected set, i.e. the edited kernel or a
           kernel that transitively calls an edited func.def (derived by bin/mkw14b.py from the
           two source files, cross-checked against build/expected_changed_roots.json). This is
           the direction that catches a patch changing codegen somewhere it never touched;
       4b. an edited kernel that compiles on both sides MUST differ - an edit that vanishes in
           codegen is a failed patch, not a lucky one.
     A derived caller that compiles on both sides and still reproduces the base .hsaco byte-for-
     byte is recorded in build/root_outcomes.json as `derived_but_identical` instead of failed:
     this patch is algebraically equal to its base wherever at_fork is false, so the compiler
     folds the added select away in some callers and not in others (see REPORT.md "Codegen
     blast radius"). Roots that fail to compile on both sides produce no .hsaco on either side
     and are compared by report status instead (rule 3).
  5. the file compiled as `patched` must be the artifact published in ../artifacts.sha256.
"""

import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "bin"))
import mkw14b                                                   # noqa: E402  (the patcher)

B = os.path.join(HERE, "build", "base")
P = os.path.join(HERE, "build", "patched")
LOG = os.path.join(HERE, "build", "sweep.log")
ROOTS = os.path.join(HERE, "build", "roots.txt")
EDITED = os.path.join(HERE, "build", "edited.json")
EXPECTED = os.path.join(HERE, "build", "expected_changed_roots.json")
ARTIFACTS = os.path.join(HERE, "artifacts.sha256")


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def fail(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def report(d, k):
    p = os.path.join(d, f"{k}.report.json")
    return json.load(open(p)) if os.path.exists(p) else None


for path in (LOG, ROOTS, EDITED, EXPECTED, ARTIFACTS, mkw14b.BASE_W11A, mkw14b.OUT):
    if not os.path.exists(path):
        fail(f"missing {path} (run bin/mkw14b.py and bin/compile-all.sh first)")

# ---- rule 5: the compiled artifact is the published one -------------------------------------
pub = {}
for line in open(ARTIFACTS):
    parts = line.split()
    if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
        pub[parts[1]] = parts[0]
if pub.get("casper-deployed.w14b-cov.loom") != sha(mkw14b.OUT):
    fail("casper-deployed.w14b-cov.loom does not match ../artifacts.sha256")

# ---- the expected changed set, derived from source, not hand-written ------------------------
edited = json.load(open(EDITED))
base_lines = open(mkw14b.BASE_W11A).read().splitlines()
patched_lines = open(mkw14b.OUT).read().splitlines()
changed_blocks, derived = mkw14b.expected_roots(base_lines, patched_lines, edited)
recorded = json.load(open(EXPECTED))
if recorded.get("expected_changed_roots") != derived:
    fail(f"build/expected_changed_roots.json {recorded.get('expected_changed_roots')} "
         f"!= recomputed {derived}")
if recorded.get("changed_blocks") != changed_blocks:
    fail(f"recorded changed_blocks {recorded.get('changed_blocks')} != {changed_blocks}")
EXPECTED_CHANGED = set(derived)
edited_kernels = {b.split(":", 1)[1] for b in changed_blocks if b.startswith("kernel:")}

# ---- rules 1-3: the sweep --------------------------------------------------------------------
roots = [r.strip() for r in open(ROOTS) if r.strip()]
if not roots:
    fail("build/roots.txt is empty")
if len(roots) != len(set(roots)):
    fail("duplicate roots in build/roots.txt")
if len(roots) != 166:
    # 166 = 136 unqualified `kernel.def export("k")` + 30 target-qualified
    # `kernel.def target(@rdna3|@rdna4) export("k")` roots (see bin/compile-all.sh).
    fail(f"{len(roots)} roots, want 166 (the deployed monolith's exported kernel count)")
base_txt = open(mkw14b.BASE_W11A).read()
patched_txt = open(mkw14b.OUT).read()
for k in roots:
    if f'export("{k}")' not in base_txt or f'export("{k}")' not in patched_txt:
        fail(f"root {k} from build/roots.txt is not exported by both files")

exits = {"base": {}, "patched": {}}
for line in open(LOG):
    parts = line.split()
    if len(parts) == 3 and parts[0] in exits and parts[2].startswith("exit="):
        if parts[1] in exits[parts[0]]:
            fail(f"duplicate sweep entry for {parts[0]} {parts[1]}")
        exits[parts[0]][parts[1]] = int(parts[2].split("=")[1])

n_ok = n_pre = 0
changed = set()
outcomes = {}
for k in roots:
    if k not in exits["base"] or k not in exits["patched"]:
        fail(f"{k}: missing sweep exit code "
             f"(base={'yes' if k in exits['base'] else 'no'} "
             f"patched={'yes' if k in exits['patched'] else 'no'})")
    eb, ep = exits["base"][k], exits["patched"][k]
    if eb != ep:
        fail(f"{k}: exit mismatch base={eb} patched={ep}")
    rb, rp = report(B, k), report(P, k)
    if eb == 0 and ep == 0:
        for side, r in (("base", rb), ("patched", rp)):
            if r is None:
                fail(f"{k}: missing {side} report.json despite exit 0")
            if r.get("status", {}).get("code") != 0:
                fail(f"{k}: {side} status.code != 0 on exit 0 ({r.get('status')})")
        hb, hp = "target_legalization" in rb, "target_legalization" in rp
        if hb != hp:
            fail(f"{k}: target_legalization presence drift base={hb} patched={hp}")
        for side, r in (("base", rb), ("patched", rp)):
            n = r.get("target_legalization", {}).get("invalid_ir_op_count", 0)
            if n != 0:
                fail(f"{k}: {side} invalid_ir_op_count={n}, want 0")
        n_ok += 1
        hb_file, hp_file = os.path.join(B, f"{k}.hsaco"), os.path.join(P, f"{k}.hsaco")
        if os.path.exists(hb_file) != os.path.exists(hp_file):
            fail(f"{k}: hsaco exists on one side only")
        same = sha(hb_file) == sha(hp_file)
        if not same:
            changed.add(k)
        outcomes[k] = {"base_exit": eb, "patched_exit": ep, "hsaco_identical": same,
                       "affected": k in EXPECTED_CHANGED}
    elif eb != 0:
        if rb is None or rp is None:
            fail(f"{k}: pre-existing failure but a report.json is missing")
        sb, sp = rb.get("status", {}), rp.get("status", {})
        if (sb.get("code"), sb.get("name")) != (sp.get("code"), sp.get("name")):
            fail(f"{k}: status drift on both-fail base={sb} patched={sp}")
        n_pre += 1
        outcomes[k] = {"base_exit": eb, "patched_exit": ep, "hsaco_identical": None,
                       "affected": k in EXPECTED_CHANGED}
        print(f"  PRE-EXISTING {k}: exit {eb} ({sb.get('name')}) on base AND patched")

# ---- rule 4a: nothing outside the affected set may differ ------------------------------------
extra = sorted(changed - EXPECTED_CHANGED)
if extra:
    fail(f"hsaco changed in roots the patch never touches: {extra}")

# ---- rule 4b: an edited kernel that compiles must differ -------------------------------------
edited_compiled = sorted(k for k in edited_kernels if k in exits["base"]
                         and exits["base"][k] == 0)
for k in edited_compiled:
    if k not in changed:
        fail(f"edited kernel {k} compiled on both sides but its .hsaco is unchanged")

derived_but_identical = sorted(k for k in EXPECTED_CHANGED
                              if k not in changed and outcomes[k]["hsaco_identical"] is True)
with open(os.path.join(HERE, "build", "root_outcomes.json"), "w") as fh:
    json.dump({"affected_roots": sorted(EXPECTED_CHANGED),
               "changed": sorted(changed),
               "derived_but_identical": derived_but_identical,
               "roots": outcomes}, fh, indent=2, sort_keys=True)
    fh.write("\n")

print(f"roots {len(roots)}  compiled-both {n_ok}  pre-existing-parity {n_pre}")
print(f"affected set {len(EXPECTED_CHANGED)} = 1 edited kernel + "
      f"{len(EXPECTED_CHANGED) - 1} transitive callers of the edited func.def")
print(f"changed {len(changed)}  derived_but_identical {len(derived_but_identical)}  "
      f"no .hsaco (both-fail) {len([k for k in EXPECTED_CHANGED if outcomes[k]['hsaco_identical'] is None])}")
print(f"extra (outside affected set) 0")
print("PARITY: OK")
