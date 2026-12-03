#!/usr/bin/env python3
"""Raise the declared `pool_arg` ceiling in a Loom program source.

Why this exists
---------------
`--memory_bytes` becomes the `llm.pool` config value: pool (positions) x 16,384 B
(16 planes x 1,024 B) exactly. 32 GiB -> 2,097,152 positions; 48 GiB -> 3,145,728.
loom-compile verifies every kernel's `index.assume` on pool_arg against the config
value the server materialises, and refuses the build when the assumed range does not
contain it (TARGET/059, "known facts prove range [3145728, 3145728]").  The shipped
program carries two different ceilings, so which one gates a build depends on the
kernel:

    range(%pool_arg, 16, 2097152)      2^21      == 32 GiB / 16 KiB
    range(%pool_arg, 1, 2147483584)    2^31 - 64  (index-width style bound)

This script rewrites only the upper bound of every `index.assume %pool_arg ...` that
sits below the requested ceiling; it never touches assumes on other values (rows,
positions, n_keys, ...) and never touches `config.decl`, `func.def`, or arithmetic.
It fails closed if the set of sites it rewrites is not the set the operator expected.

Usage:
    patch_pool_bound.py SRC.loom DST.loom [--ceiling 4194304] [--expect-sites N]

Prints the per-line diff to stdout and writes DST.loom.
"""
import argparse
import hashlib
import re
import sys

ASSUME = re.compile(r"(index\.assume\s+%pool_arg\s+\[range\(%pool_arg,\s*)(\d+)(,\s*)(\d+)(\)\])")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--ceiling", type=int, default=4194304,
                    help="new upper bound for pool_arg (default 4194304 = 2**22 = 64 GiB / 16 KiB)")
    ap.add_argument("--expect-sites", type=int, default=None,
                    help="fail unless exactly this many assumes are rewritten")
    args = ap.parse_args()

    if args.ceiling < 16:
        print(f"REFUSING ceiling {args.ceiling}: below the minimum pool of 16", file=sys.stderr)
        return 2

    with open(args.src, "r", errors="strict") as fh:
        lines = fh.read().split("\n")

    rewritten, untouched = [], []
    for idx, line in enumerate(lines, start=1):
        m = ASSUME.search(line)
        if m is None:
            continue
        prefix, lo, sep, hi, close = m.groups()
        if int(hi) >= args.ceiling:
            untouched.append((idx, int(hi)))
            continue
        new_line = line[:m.start()] + f"{prefix}{lo}{sep}{args.ceiling}{close}" + line[m.end():]
        rewritten.append((idx, line, new_line))
        lines[idx - 1] = new_line

    total = len(rewritten) + len(untouched)
    if args.expect_sites is not None and len(rewritten) != args.expect_sites:
        print(f"REFUSING: rewrote {len(rewritten)} assumes, expected {args.expect_sites} "
              f"({total} pool_arg assumes in {args.src})", file=sys.stderr)
        return 2
    if not rewritten:
        print(f"REFUSING: no pool_arg assume below {args.ceiling} in {args.src}", file=sys.stderr)
        return 2

    with open(args.dst, "w") as fh:
        fh.write("\n".join(lines))

    # Fail closed: the only bytes that may differ are the recorded assume lines.
    with open(args.dst) as fh:
        out_lines = fh.read().split("\n")
    with open(args.src) as fh:
        src_lines = fh.read().split("\n")
    if len(out_lines) != len(src_lines):
        print(f"REFUSING: line count changed {len(src_lines)} -> {len(out_lines)}", file=sys.stderr)
        return 2
    changed = [i + 1 for i, (a, b) in enumerate(zip(src_lines, out_lines)) if a != b]
    expected = [ln for ln, _, _ in rewritten]
    if changed != expected:
        print(f"REFUSING: {len(changed)} lines differ but {len(expected)} were rewritten "
              f"(first diff lines {changed[:6]} vs {expected[:6]})", file=sys.stderr)
        return 2

    print(f"# {args.src}  sha256 {sha256(args.src)}")
    print(f"# {args.dst}  sha256 {sha256(args.dst)}")
    print(f"# pool_arg assumes in source: {total}; rewritten to {args.ceiling}: {len(rewritten)}; "
          f"already >= ceiling: {len(untouched)}")
    for ln, before, after in rewritten:
        print(f"-  L{ln}: {before.strip()}")
        print(f"+  L{ln}: {after.strip()}")
    for ln, hi in untouched:
        print(f"   L{ln}: (unchanged, upper bound {hi} already >= {args.ceiling})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
