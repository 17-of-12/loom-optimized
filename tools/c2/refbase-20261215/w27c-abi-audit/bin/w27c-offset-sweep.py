#!/usr/bin/env python3
"""W27-C audit: constant-offset sweep focused on the W25-C claim.

The patch writes control_state[1680..1700). The claim to verify: no other view
overlaps those bytes. Only views whose base buffer is %control_state (in
control.loom / prepare.loom — the two programs the host binds with control_state)
can collide. This tool lists, per program:

  1. every `index.constant N : offset` def,
  2. every `buffer.view BUF[NAME] : buffer -> view<SHAPE>` use, paired,
  3. for uses on %control_state: the static byte span when the shape is fully
     static, or a DYNAMIC flag when extents are runtime values,
  4. any use whose span intersects --lo/--hi (default 1680,1700) -> exit 1,
  5. unpaired defs/uses -> exit 2 (never silently dropped).

Exit 0 = window free among statically checkable views (dynamic ones listed).
"""
import re
import sys

DEF = re.compile(r"(%[\w.]+)\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
USE = re.compile(r"buffer\.view\s+(%[\w.]+)\[\s*(%[\w.]+)\s*\]\s*:\s*buffer\s*->\s*view<([^>]+)>")
SIZES = {"i8": 1, "u8": 1, "i16": 2, "f16": 2, "bf16": 2, "i32": 4, "u32": 4,
         "f32": 4, "i64": 8, "u64": 8, "f64": 8}


def span(shape):
    m = re.search(r"x(\w+)$", shape)
    if not m or m.group(1) not in SIZES:
        return None
    el = SIZES[m.group(1)]
    dims = shape[:m.start()]
    if dims.endswith("x"):
        dims = dims[:-1]
    n = 1
    for part in dims.split("x"):
        part = part.strip()
        if not part:
            continue
        if part.startswith("["):
            inner = part[1:-1]
            if not inner.isdigit():
                return None  # dynamic extent
            n *= int(inner)
        elif part.isdigit():
            n *= int(part)
        else:
            return None
    return n * el


def main():
    lo, hi = 1680, 1700
    args = sys.argv[1:]
    if args and args[0].startswith("--window="):
        lo, hi = (int(x) for x in args[0].split("=")[1].split(","))
        args = args[1:]
    rc = 0
    for path in args:
        lines = open(path).read().splitlines()
        defs = {}
        for i, ln in enumerate(lines, 1):
            m = DEF.search(ln)
            if m:
                defs[m.group(1)] = (int(m.group(2)), i)
        print(f"== {path}")
        print(f"   {len(defs)} offset defs; distinct values {sorted(set(v[0] for v in defs.values()))}")
        used = set()
        for i, ln in enumerate(lines, 1):
            m = USE.search(ln)
            if not m:
                continue
            buf, name, shape = m.groups()
            if name not in defs:
                print(f"   [UNPAIRED-USE] line {i}: {buf}[{name}] view<{shape}>")
                rc = 2
                continue
            used.add(name)
            off, dline = defs[name]
            if buf != "%control_state":
                continue  # not a control_state view; cannot overlap the window
            s = span(shape)
            if s is None:
                print(f"   [DYNAMIC control_state view] line {i}: {buf}[{off}] view<{shape}> — needs manual review")
                rc = max(rc, 2)
                continue
            end = off + s
            tag = "IN-WINDOW" if (off < hi and end > lo) else "ok"
            print(f"   control_state[{off}..{end}) view<{shape}>  line {i} (def {dline})  {tag}")
            if tag == "IN-WINDOW":
                rc = 1
        unused = sorted(defs[k][0] for k in defs if k not in used)
        print(f"   offset defs never used by any buffer.view: {unused}")
        print(f"   verdict for [{lo},{hi}): {'OVERLAP' if rc == 1 else ('NEEDS-REVIEW' if rc == 2 else 'FREE')}")
    sys.exit(rc)


if __name__ == "__main__":
    main()
