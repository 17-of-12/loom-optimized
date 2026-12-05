#!/usr/bin/env python3
"""per_kernel_sha.py — per-kernel machine-code hashes from a combined HSACO.

    per_kernel_sha.py <hsaco> [<hsaco> ...] [--out FILE]

Parses the ELF .symtab for the function symbols in .text (one per kernel; the
`.kd` kernel-descriptor symbols in .rodata are excluded) and prints
sha256(code bytes) per kernel. With two files, a per-kernel comparison table
with an IDENTICAL/DIFFERENT verdict is emitted — the machine-level twin of the
source-level kernel-block comparison in work/verify_composition.py.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path


def readobj(path: Path) -> str:
    return subprocess.run(
        ["llvm-readobj", "-s", "--no-demangle", "--section-headers", str(path)],
        capture_output=True, text=True, check=True).stdout


def parse_sections(out: str) -> dict:
    secs = {}
    for block in re.findall(r'Section \{(.*?)\}', out, re.S):
        nm = re.search(r'Name:\s+(\S+)', block)
        ad = re.search(r'Address:\s+0x([0-9a-fA-F]+)', block)
        of = re.search(r'Offset:\s+0x([0-9a-fA-F]+)', block)
        sz = re.search(r'\n\s+Size:\s+(\d+)', block)
        if not (nm and ad and sz):
            continue
        secs[nm.group(1)] = {
            "addr": int(ad.group(1), 16),
            "off": int(of.group(1), 16) if of else 0,
            "size": int(sz.group(1))}
    return secs


def parse_symbols(out: str) -> list:
    syms = []
    for m in re.finditer(
            r'Symbol \{\s*Name:\s+(\S+) \(\d+\)\s*Value:\s+0x([0-9a-fA-F]+)\s*'
            r'Size:\s+(\d+)\s*Binding:\s+Global \(0x[0-9a-fA-F]+\)\s*Type:\s+Function \(0x[0-9a-fA-F]+\)', out):
        name, value, size = m.group(1), int(m.group(2), 16), int(m.group(3))
        syms.append((name, value, size))
    return syms


def kernel_hashes(path: Path) -> dict:
    out = readobj(path)
    secs = parse_sections(out)
    text = secs.get(".text")
    if not text:
        raise SystemExit("no .text in %s" % path)
    data = path.read_bytes()
    outd = {}
    for name, value, size in parse_symbols(out):
        if name.endswith(".kd"):
            continue
        if not (text["addr"] <= value < text["addr"] + text["size"]):
            continue
        start = text["off"] + (value - text["addr"])
        code = data[start:start + size]
        outd[name] = {"bytes": len(code), "sha": hashlib.sha256(code).hexdigest()}
    return outd


def main() -> int:
    args = [a for a in sys.argv[1:]]
    outfile = None
    if "--out" in args:
        i = args.index("--out")
        outfile = Path(args[i + 1])
        del args[i:i + 2]
    files = [Path(a) for a in args]
    if not files:
        raise SystemExit(__doc__)
    tables = {str(f): kernel_hashes(f) for f in files}
    if len(files) == 1:
        for name in sorted(tables[files[0]]):
            d = tables[files[0]][name]
            print("%-42s %6d  %s" % (name, d["bytes"], d["sha"][:16]))
        return 0
    a, b = files
    ta, tb = tables[str(a)], tables[str(b)]
    shared = sorted(set(ta) & set(tb))
    rows, diffs = [], []
    for name in shared:
        same = ta[name]["sha"] == tb[name]["sha"]
        if not same:
            diffs.append(name)
        rows.append("%-42s %6d %s   %6d %s   %s"
                    % (name, ta[name]["bytes"], ta[name]["sha"][:16],
                       tb[name]["bytes"], tb[name]["sha"][:16],
                       "identical" if same else "DIFFERENT"))
    hdr = ["# per-kernel machine-code compare (from combined hsaco)",
           "# a: %s sha256 %s (%d kernels)" % (a, __import__("hashlib").sha256(a.read_bytes()).hexdigest(), len(ta)),
           "# b: %s sha256 %s (%d kernels)" % (b, __import__("hashlib").sha256(b.read_bytes()).hexdigest(), len(tb)),
           "# shared %d  identical %d  different %d  a-only %s  b-only %s"
           % (len(shared), len(shared) - len(diffs), len(diffs),
              sorted(set(ta) - set(tb)), sorted(set(tb) - set(ta))),
           "# kernel                              a_bytes a_sha(16)     b_bytes b_sha(16)   same?"]
    body = hdr + rows + (["# DIFFERING: " + ", ".join(diffs)] if diffs else ["# RESULT: all shared kernels byte-identical"])
    text = "\n".join(body) + "\n"
    if outfile:
        outfile.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
