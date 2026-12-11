#!/usr/bin/env python3
"""loom-kernel-diff.py — inventory two Loom programs and diff them by definition.

Why this exists
---------------
Three separate lanes in one week rebuilt this by hand: "list the defs in both programs,
which names are shared, what arguments does each take, and is the body the same". Two of
them got the counts wrong in a dispatch brief (154 real shared names against a remembered
189) and one warned that a naive `kernel.def` line pattern silently misses 59 definitions
(23 kernels without `export(...)` and 36 `template.def`). A pattern that misses definitions
does not fail — it under-reports, which is worse.

What it lists
-------------
  kernel.def [target(@arch)] export("name") @sym(...)   exported kernels
  kernel.def [target(@arch)] @sym(...)                  non-exported kernels
  func.def [inline] @sym(...)                           functions
  template.def @sym<...>(...)                           templates
  command.def / config.def                              counted, not diffed by body

Bodies are matched by brace depth, not by the next `def` line, so a def with no body and a
def with a very long body both come out right.

Usage
-----
  loom-kernel-diff.py A.loom B.loom                    summary + shared/only lists
  loom-kernel-diff.py A.loom B.loom --args             add each shared def's argument list
  loom-kernel-diff.py A.loom B.loom --body g_embed     unified diff of one def's body
  loom-kernel-diff.py A.loom B.loom --json out.json    machine-readable inventory
  loom-kernel-diff.py --selftest

Exit codes: 0 success, 2 usage or parse error (fail closed: a file whose defs cannot be
matched is a named error, never a zero count).
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

DEF_RX = re.compile(
    r"^(?P<kind>kernel|func|template|command|config)\.def\s*"
    r"(?:target\((?P<target>@[\w]+)\)\s*)?"
    r"(?:inline\s+)?"
    r"(?:export\(\"(?P<export>[^\"]+)\"\)\s*)?"
    r"@(?P<sym>[\w.]+)"
)


def brace_body(lines: list[str], start: int) -> tuple[int, int]:
    """Return (first_line, last_line) of the body that opens on or after `start`, 0-indexed.

    Brace depth is counted over the text, because Loom bodies nest `scf.if`/`scf.for` and a
    line-oriented scan stops at the first closing brace it meets.
    """
    depth = 0
    opened = False
    for i in range(start, len(lines)):
        line = lines[i]
        # strip line comments so a brace in prose cannot move the depth
        code = line.split("//", 1)[0]
        depth += code.count("{")
        if "{" in code:
            opened = True
        depth -= code.count("}")
        if opened and depth <= 0:
            return start, i
    raise ValueError(f"unbalanced braces from line {start + 1}")


def parse(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="strict").splitlines()
    defs: dict[str, dict] = {}
    for i, line in enumerate(lines):
        m = DEF_RX.match(line)
        if not m:
            continue
        sym = m.group("sym")
        if sym in defs:
            raise ValueError(f"{path}:{i + 1}: duplicate definition @{sym}")
        first, last = brace_body(lines, i)
        defs[sym] = {
            "kind": m.group("kind"),
            "target": m.group("target") or "",
            "export": m.group("export") or "",
            "line": i + 1,
            "span": last - first + 1,
            "args": line.split("(", 1)[1].rsplit(")", 1)[0] if "(" in line else "",
            "body": "\n".join(lines[first:last + 1]),
        }
    kinds = {}
    for d in defs.values():
        kinds[d["kind"]] = kinds.get(d["kind"], 0) + 1
    return {"path": str(path), "defs": defs, "kinds": kinds, "lines": len(lines)}


def summary(a: dict, b: dict, show_args: bool) -> None:
    print(f"  A: {a['path']}\n     {a['lines']} lines, {len(a['defs'])} defs {a['kinds']}")
    print(f"  B: {b['path']}\n     {b['lines']} lines, {len(b['defs'])} defs {b['kinds']}")
    shared = sorted(set(a["defs"]) & set(b["defs"]))
    only_a = sorted(set(a["defs"]) - set(b["defs"]))
    only_b = sorted(set(b["defs"]) - set(a["defs"]))
    print(f"\n  shared {len(shared)}   only-A {len(only_a)}   only-B {len(only_b)}")
    same_body = sum(1 for k in shared if a["defs"][k]["body"] == b["defs"][k]["body"])
    print(f"  shared defs whose body is byte-identical: {same_body}   differing: {len(shared) - same_body}")
    if show_args:
        print("\n  shared defs (kind, span A/B, args equal?):")
        for k in shared:
            da, db = a["defs"][k], b["defs"][k]
            eq = "same" if da["args"] == db["args"] else "DIFFER"
            print(f"    {k:52s} {da['kind']:8s} {da['span']:6d}/{db['span']:6d}  args {eq}")
    print(f"\n  only in A ({len(only_a)}): " + (", ".join(only_a[:12]) + (" ..." if len(only_a) > 12 else "")))
    print(f"  only in B ({len(only_b)}): " + (", ".join(only_b[:12]) + (" ..." if len(only_b) > 12 else "")))


def body_diff(a: dict, b: dict, name: str) -> int:
    if name not in a["defs"] or name not in b["defs"]:
        where = "A" if name not in a["defs"] else "B"
        print(f"loom-kernel-diff: @{name} is not defined in {where}", file=sys.stderr)
        return 2
    da, db = a["defs"][name], b["defs"][name]
    diff = difflib.unified_diff(
        da["body"].splitlines(), db["body"].splitlines(),
        fromfile=f"A:{da['line']}", tofile=f"B:{db['line']}", lineterm="", n=3)
    n = 0
    for line in diff:
        print("  " + line)
        n += 1
    if n == 0:
        print(f"  @{name}: bodies are byte-identical")
    return 0


SELFTEST_A = """
kernel.def export("k_same") @k_same(%t: index) {
  %x = index.constant 1 : index
}
kernel.def @k_unexported(%t: index) {
  %y = index.constant 2 : index
}
func.def inline @f_shared(%a: index) -> (index) {
  %z = index.add %a, %a : index
}
template.def @tpl<@sel : index>(%a: index) {
  %w = index.constant 3 : index
}
"""
SELFTEST_B = """
kernel.def target(@rdna4) export("k_same") @k_same(%t: index) {
  %x = index.constant 9 : index
}
func.def inline @f_shared(%a: index) -> (index) {
  %z = index.add %a, %a : index
}
kernel.def export("k_only_b") @k_only_b(%t: index) {
  %q = index.constant 4 : index
}
"""


def selftest() -> int:
    import tempfile
    d = Path(tempfile.mkdtemp(prefix="lkd-selftest-"))
    (d / "a.loom").write_text(SELFTEST_A)
    (d / "b.loom").write_text(SELFTEST_B)
    a, b = parse(d / "a.loom"), parse(d / "b.loom")
    checks = []
    checks.append(("A defs = 4 (kernels+func+template)", len(a["defs"]) == 4, len(a["defs"])))
    checks.append(("B defs = 3", len(b["defs"]) == 3, len(b["defs"])))
    checks.append(("shared = 2 (k_same, f_shared)", len(set(a["defs"]) & set(b["defs"])) == 2,
                   sorted(set(a["defs"]) & set(b["defs"]))))
    checks.append(("A-only includes the non-exported kernel", "k_unexported" in set(a["defs"]) - set(b["defs"]), None))
    checks.append(("B-only includes k_only_b", "k_only_b" in set(b["defs"]) - set(a["defs"]), None))
    checks.append(("export name parsed", a["defs"]["k_same"]["export"] == "k_same", a["defs"]["k_same"]["export"]))
    checks.append(("target parsed", b["defs"]["k_same"]["target"] == "@rdna4", b["defs"]["k_same"]["target"]))
    checks.append(("bodies differ for k_same", a["defs"]["k_same"]["body"] != b["defs"]["k_same"]["body"], None))
    checks.append(("bodies equal for f_shared", a["defs"]["f_shared"]["body"] == b["defs"]["f_shared"]["body"], None))
    checks.append(("template counted", a["kinds"].get("template") == 1, a["kinds"]))
    bad = 0
    for name, ok, detail in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok or detail is None else f"  -> {detail}"))
        bad += 0 if ok else 1
    print("  selftest:", "PASS" if bad == 0 else f"FAIL ({bad})")
    return 0 if bad == 0 else 1


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("a", nargs="?")
    p.add_argument("b", nargs="?")
    p.add_argument("--args", action="store_true", help="print each shared def's argument list")
    p.add_argument("--body", metavar="NAME", help="unified diff of one def's body")
    p.add_argument("--json", metavar="OUT", help="write the inventory as JSON")
    p.add_argument("--selftest", action="store_true")
    args = p.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.a or not args.b:
        p.error("two programs are required (or --selftest)")
    for path in (args.a, args.b):
        if not Path(path).exists():
            print(f"loom-kernel-diff: {path} does not exist", file=sys.stderr)
            return 2
    try:
        a, b = parse(Path(args.a)), parse(Path(args.b))
    except ValueError as exc:
        print(f"loom-kernel-diff: {exc}", file=sys.stderr)
        return 2
    if not a["defs"] or not b["defs"]:
        print("loom-kernel-diff: a program with no parsed defs is a parse failure, not an empty diff",
              file=sys.stderr)
        return 2
    if args.body:
        return body_diff(a, b, args.body.lstrip("@"))
    summary(a, b, args.args)
    if args.json:
        out = {
            "a": {"path": a["path"], "lines": a["lines"], "kinds": a["kinds"]},
            "b": {"path": b["path"], "lines": b["lines"], "kinds": b["kinds"]},
            "shared": sorted(set(a["defs"]) & set(b["defs"])),
            "only_a": sorted(set(a["defs"]) - set(b["defs"])),
            "only_b": sorted(set(b["defs"]) - set(a["defs"])),
            "bodies_identical": sorted(k for k in set(a["defs"]) & set(b["defs"])
                                       if a["defs"][k]["body"] == b["defs"][k]["body"]),
            "defs": {k: {kk: v[kk] for kk in ("kind", "target", "export", "line", "span", "args")}
                     for k, v in a["defs"].items()},
        }
        Path(args.json).write_text(json.dumps(out, indent=1) + "\n")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
