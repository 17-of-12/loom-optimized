#!/usr/bin/env python3
"""parity.py — W17-C gfx1201 compile parity.

    base    = ../w8a-combined/build/casper-deployed.w8a-combined.loom   (deployed 534f6e73, pristine)
    patched = ./casper-deployed.w17c-hb.loom                            (this lane's H-B candidate)

mkw17c.py is a linear script (mkw11a.py convention) and is NOT imported here: the affected-set
derivation below is an INDEPENDENT recomputation (verbatim copy of bin/mkw17c.py's blocks()/
callees()/expected_roots(), kept byte-identical by the cross-check against the recorded JSON),
so a bug in the patcher's own bookkeeping cannot hide from the checker.

Strict rules (any violation => exit 1):
  1. every root in build/roots.txt has exactly one recorded exit code per side;
  2. exit codes match base vs patched for every root (a patched-only failure is patch-induced);
  3. for roots that compile on both sides: status.code == 0 on both, target_legalization present
     on both sides or absent on both (presence drift = fail), invalid_ir_op_count == 0 on both;
  4. BYTE PARITY, in two directions:
       4a. every root that differs must be inside the affected set — the four edited kernels
           (build/expected_changed_roots.json). W17-C edits no func.def, so the affected set is
           the edited set itself; a root outside it changing means the patch touched codegen
           somewhere it never edited.
       4b. an edited kernel that compiles on both sides MUST differ — an edit that vanishes in
           codegen is a failed patch, not a lucky one.
     Roots that fail to compile on both sides produce no .hsaco on either side and are compared
     by report status instead (rule 3).
  5. the file compiled as `patched` must be the artifact published in ../artifacts.sha256.
"""

import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C2 = os.path.dirname(HERE)
BASE = os.path.join(C2, "w8a-combined", "build", "casper-deployed.w8a-combined.loom")
OUT = os.path.join(HERE, "casper-deployed.w17c-hb.loom")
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


# ---- affected-set derivation (verbatim copy of bin/mkw17c.py's machinery) -------------------
OPEN_RE = re.compile(r"^(?:kernel\.def (?:target\(@[A-Za-z0-9_+\-]+\) )?export\(\"(?P<k>[^\"]+)\"\)|"
                     r"func\.def (?:(?P<v>inline|public) )?@(?P<f>[A-Za-z0-9_]+))")


def blocks(ls):
    out, start, cur = [], None, None
    for i, line in enumerate(ls):
        if cur is not None and line == "}":
            out.append((cur[0], cur[1], "\n".join(ls[start:i + 1])))
            cur, start = None, None
            continue
        m = OPEN_RE.match(line)
        if m and not line.startswith((" ", "\t")):
            if cur is not None:
                raise SystemExit(f"ABORT: unterminated block {cur} starting line {start + 1}")
            cur = ("kernel" if m.group("k") else "func", m.group("k") or m.group("f"))
            start = i
    if cur is not None:
        raise SystemExit(f"ABORT: unterminated trailing block {cur}")
    return out


def index_blocks(ls):
    return {(kind, name): text for kind, name, text in blocks(ls)}


def callees(text):
    return set(re.findall(r"func\.call @([A-Za-z0-9_]+)", text))


def expected_roots(base_ls, patched_ls, edited_blocks):
    b, p = index_blocks(base_ls), index_blocks(patched_ls)
    changed = {(f"{kind}:{name}") for (kind, name) in b if b[(kind, name)] != p.get((kind, name))}
    if set(p) != set(b):
        raise SystemExit("ABORT: patched file declares a block the base does not")
    if changed != set(edited_blocks):
        raise SystemExit(f"ABORT: source diff touched {sorted(changed)}, "
                         f"patcher declared {sorted(edited_blocks)}")
    graph = {name: callees(text) for (kind, name), text in b.items() if kind == "func"}
    roots = {key.split(":")[1] for key in changed}
    frontier = [key.split(":")[1] for key in changed if key.startswith("func:")]
    seen = set(frontier)
    while frontier:
        cur = frontier.pop()
        for fname, calls in graph.items():
            if cur in calls and fname not in seen:
                seen.add(fname)
                frontier.append(fname)
    kgraph = {name: callees(text) for (kind, name), text in b.items() if kind == "kernel"}
    changed_funcs = {key.split(":")[1] for key in changed if key.startswith("func:")} | seen
    for kname, calls in kgraph.items():
        if calls & changed_funcs:
            roots.add(kname)
    return sorted(changed), sorted(roots)


for path in (LOG, ROOTS, EDITED, EXPECTED, ARTIFACTS, BASE, OUT):
    if not os.path.exists(path):
        fail(f"missing {path} (run bin/mkw17c.py and bin/compile-all.sh first)")

# ---- rule 5: the compiled artifact is the published one -------------------------------------
pub = {}
for line in open(ARTIFACTS):
    parts = line.split()
    if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
        # mkw17c.py writes absolute paths (mkw11a convention); key by basename so either
        # form resolves.
        pub[os.path.basename(parts[1])] = parts[0]
        pub[parts[1]] = parts[0]
if pub.get("casper-deployed.w17c-hb.loom") != sha(OUT):
    fail("casper-deployed.w17c-hb.loom does not match ../artifacts.sha256")
if pub.get(BASE) is None or pub[BASE] != sha(BASE):
    fail(f"base {BASE} does not match the published pin")

# ---- the expected changed set, derived from source, not hand-written ------------------------
edited = json.load(open(EDITED))
if os.path.relpath(BASE, C2) != edited["base"]["path"] or edited["base"]["sha256"] != sha(BASE):
    fail("build/edited.json base does not match the file on disk")
base_lines = open(BASE).read().splitlines()
patched_lines = open(OUT).read().splitlines()
changed_blocks, derived = expected_roots(base_lines, patched_lines, edited["blocks"])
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
base_txt = open(BASE).read()
patched_txt = open(OUT).read()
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
print(f"affected set {len(EXPECTED_CHANGED)} = the {len(EXPECTED_CHANGED)} edited kernels "
      f"(no func.def edited, so no transitive callers)")
print(f"changed {len(changed)}  derived_but_identical {len(derived_but_identical)}  "
      f"no .hsaco (both-fail) {len([k for k in EXPECTED_CHANGED if outcomes[k]['hsaco_identical'] is None])}")
print(f"extra (outside affected set) 0")
print("PARITY: OK")
