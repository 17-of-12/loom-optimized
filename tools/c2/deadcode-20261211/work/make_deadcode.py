#!/usr/bin/env python3
"""deadcode-20261211: retire the 49 dead kernel defs from the APU program.

Fail-closed patcher, c4-residual-add-20261211 method. Input is sha256-pinned
to the served APU program; refuses to run on any other input.

Deletion rule (mechanical, per def):
  - the def span: `kernel.def` line .. closing `}` (loom-kernel-diff span);
  - one trailing blank line, if the line after the span is blank;
  - a contiguous comment block immediately above the def, but ONLY if every
    line of that block mentions the def name (word boundary). Comments that
    do not name the def are left in place (conservative).
Nothing else is touched. The output must be the input minus exactly the
deleted line ranges (asserted at the end by full line-set comparison).

Pre-deletion checks (hard errors on any failure):
  - input sha256 == PIN
  - exactly 248 kernel defs, 49 of them dead (0 launch sites), per the
    census (both launch spellings: `[grid]` and `(grid, ...)`);
  - every dead def: 0 identifier references outside its own span, and its
    span contains no `kernel.launch` line;
  - def spans are disjoint;
  - closing line of each span is exactly `}`.

Usage: make_deadcode.py <in.loom> <out.loom>
"""
import hashlib, json, re, sys
from pathlib import Path

import importlib.util
spec = importlib.util.spec_from_file_location(
    "lkd", "/home/user/projects/lean-kernel/scripts/loom-kernel-diff.py")
lkd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lkd)

PIN = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
LAUNCH_RX = re.compile(r"^\s*kernel\.launch @([\w.]+)\s*[\[(]")

def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    h.update(Path(path).read_bytes())
    return h.hexdigest()

def main(inp: str, outp: str) -> None:
    sha = sha256_of(inp)
    if sha != PIN:
        sys.exit(f"input pin mismatch: got {sha}, want {PIN}")
    lines = Path(inp).read_text().splitlines()
    inv = lkd.parse(Path(inp))
    assert len(lines) == inv["lines"]
    defs = inv["defs"]
    kernels = [n for n, d in defs.items() if d["kind"] == "kernel"]
    if len(kernels) != 248:
        sys.exit(f"expected 248 kernel defs, got {len(kernels)}")

    launched = set()
    for ln in lines:
        m = LAUNCH_RX.match(ln)
        if m and ".config " not in ln.split("@", 1)[0]:
            launched.add(m.group(1))
    dead = [n for n in kernels if n not in launched]
    if len(dead) != 49:
        sys.exit(f"expected 49 dead defs, got {len(dead)}")

    hunks = []  # (start, end, name, comment_lines_included) 1-indexed inclusive
    for name in dead:
        d = defs[name]
        s0, s1 = d["line"], d["line"] + d["span"] - 1
        body = lines[s0 - 1:s1]
        if body[-1].strip() != "}":
            sys.exit(f"{name}: span does not end with '}}' (line {s1}: {body[-1]!r})")
        for i, ln in enumerate(body):
            if LAUNCH_RX.match(ln) and ".config " not in ln.split("@", 1)[0]:
                sys.exit(f"{name}: launch site inside dead def span (line {s0 + i})")
        rx = re.compile(r"\b" + re.escape(name) + r"\b")
        for i, ln in enumerate(lines):
            if s0 <= i + 1 <= s1:
                continue
            if rx.search(ln):
                sys.exit(f"{name}: reference outside span at line {i + 1}: {ln.strip()[:100]}")
        end = s1
        if end + 1 <= len(lines) and lines[end].strip() == "":
            end += 1  # trailing blank
        start = s0
        i = s0 - 2  # line above the def (0-indexed)
        comment = 0
        while i >= 0 and lines[i].lstrip().startswith("//"):
            if not rx.search(lines[i]):
                break
            i -= 1
            comment += 1
        start = s0 - comment
        hunks.append((start, end, name, comment))

    # disjointness
    hunks.sort()
    for a, b in zip(hunks, hunks[1:]):
        if a[1] >= b[0]:
            sys.exit(f"overlapping hunks: {a[2]} and {b[2]}")

    dead_lines = set()
    for s, e, n, c in hunks:
        dead_lines.update(range(s, e + 1))
    kept = [ln for i, ln in enumerate(lines, 1) if i not in dead_lines]

    # output must be the input minus exactly the hunk lines
    out_lines = lines[:]
    for s, e, n, c in sorted(hunks, reverse=True):
        del out_lines[s - 1:e]
    assert out_lines == kept
    removed = len(lines) - len(out_lines)

    # survivors: every non-deleted line is verbatim
    tail = b"\n" if Path(inp).read_bytes().endswith(b"\n") else b""
    Path(outp).write_bytes(b"\n".join(l.encode() for l in out_lines) + tail)

    # post-parse: live set intact
    inv2 = lkd.parse(Path(outp))
    defs2 = inv2["defs"]
    gone = [n for n in dead if n in defs2]
    if gone:
        sys.exit(f"defs still present after deletion: {gone}")
    for n, d in defs.items():
        if n in dead:
            continue
        if n not in defs2 or defs2[n]["body"] != d["body"]:
            sys.exit(f"survivor def changed: {n}")

    rec = {
        "input": {"file": inp, "sha256": PIN, "lines": len(lines),
                  "bytes": Path(inp).stat().st_size},
        "output": {"file": outp, "sha256": sha256_of(outp), "lines": len(out_lines),
                   "bytes": Path(outp).stat().st_size},
        "deleted_defs": len(hunks), "deleted_lines": removed,
        "hunks": [{"name": n, "start": s, "end": e, "comment_lines": c}
                  for s, e, n, c in sorted(hunks)],
        "survivors_verified": sum(1 for n in defs if n not in dead),
    }
    print(json.dumps(rec, indent=1))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
