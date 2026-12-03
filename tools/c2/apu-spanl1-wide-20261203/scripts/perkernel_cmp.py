#!/usr/bin/env python3
"""Per-kernel machine-code comparison of two combined HSACOs of the same Loom
program — the table arm B committed as `allcmp-per-kernel.txt`.

`compile_all_compare.sh` compiles every root of a program into one ELF code object
per side.  This reads each ELF's symbol table (FUNC symbols carry the address and
size of one kernel's `.text`), maps address -> file offset through the `.text`
section header, hashes each kernel's bytes, and reports per-kernel equality:

    perkernel_cmp.py BASE.hsaco PATCH.hsaco [--only NAME[,NAME]] [--out FILE]

Kernels are listed from both sides; a name present on one side only is reported as
BASE-MISSING / PATCH-MISSING.  Without `--only` every kernel is hashed; with it,
only the named kernels are hashed and the rest are compared by symbol presence
(keeps the artifact small when exactly one kernel is expected to change).
"""
import argparse
import hashlib
import re
import subprocess
import sys

READELF = "/usr/bin/llvm-readelf"
SYM = re.compile(r"^\s*(\d+):\s+([0-9a-fA-F]+)\s+(\d+)\s+(\w+)\s+\w+\s+\w+\s+(\S+)\s+(.+)$")
SEC = re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+\w+\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)")


def funcs(path):
    """{kernel_name: (vaddr, size)} for every FUNC symbol."""
    out = subprocess.run([READELF, "-s", path], capture_output=True, text=True,
                         check=True).stdout
    res = {}
    for line in out.splitlines():
        m = SYM.match(line)
        if not m or m.group(4) != "FUNC":
            continue
        res[m.group(6)] = (int(m.group(2), 16), int(m.group(3)))
    return res


def text_off(path):
    """(vaddr, file_offset) of .text."""
    out = subprocess.run([READELF, "-S", path], capture_output=True, text=True,
                         check=True).stdout
    for line in out.splitlines():
        m = SEC.match(line)
        if m and m.group(1) == ".text":
            return int(m.group(2), 16), int(m.group(3), 16)
    raise SystemExit(f"no .text section header in {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("base")
    ap.add_argument("patch")
    ap.add_argument("--only", default=None, help="comma-separated kernel names to hash")
    ap.add_argument("--out", default=None, help="write the table here as well as stdout")
    args = ap.parse_args()

    fb, fp = funcs(args.base), funcs(args.patch)
    va_b, off_b = text_off(args.base)
    va_p, off_p = text_off(args.patch)
    db, dp = open(args.base, "rb").read(), open(args.patch, "rb").read()

    only = None if not args.only else set(args.only.split(","))
    rows, same, n_hash = [], 0, 0
    for n in sorted(set(fb) | set(fp)):
        if n not in fb:
            rows.append((n, "-", "-", str(fp[n][1]), "-", "PATCH-ONLY"))
            continue
        if n not in fp:
            rows.append((n, str(fb[n][1]), "-", "-", "-", "BASE-ONLY"))
            continue
        v, sb = fb[n]          # (vaddr, size)
        w, sp = fp[n]
        if only and n not in only:
            continue
        n_hash += 1
        hb = hashlib.sha256(db[off_b - va_b + v: off_b - va_b + v + sb]).hexdigest()[:16]
        hp = hashlib.sha256(dp[off_p - va_p + w: off_p - va_p + w + sp]).hexdigest()[:16]
        ok = (sb == sp and hb == hp)
        same += ok
        rows.append((n, str(sb), hb, str(sp), hp, "same" if ok else "DIFFERENT"))

    w = max([len(r[0]) for r in rows] + [len("kernel")])
    lines = [
        "# per-kernel code comparison, base vs patched (gfx1151, from the combined hsaco)",
        f"# base    {args.base}  ({len(fb)} kernel symbols)",
        f"# patched {args.patch}  ({len(fp)} kernel symbols)",
        f"# kernels hashed: {n_hash}   identical: {same}/{n_hash}",
        f"# {'kernel'.ljust(w)}  {'base_bytes':>10} {'base_sha(16)':<16}  "
        f"{'patch_bytes':>11} {'patch_sha(16)':<16}  same?",
    ]
    for r in rows:
        lines.append(f"{r[0].ljust(w)}  {r[1]:>10} {r[2]:<16}  {r[3]:>11} {r[4]:<16}  {r[5]}")
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
