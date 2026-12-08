#!/usr/bin/env python3
"""patch_fp4_addr.py — synthesize the f4e2m1-stride program for the gate's coherent pair.

The proposal changes ONE number per addressing site: the per-position byte stride of the
1,024 B/plane (e4m3) KV region becomes 544 B/plane (512 B f4e2m1 payload + 32 B e8m0 scales,
the SDK's f4e2m1 encoding at expressions.py:33-46). Everything else — the page map, the
`slot = physical_page*16 + position%16` arithmetic, the `plane*pool + slot` plane addressing,
every `index.assume` range, and the 2,048 B/plane drafter region — is unchanged, because none of
it depends on the element type. This is the same move the f16 lane made for the same purpose
(`apu-f16-wconv-20261206/work/patch_f16_writers.py`) and the same move the fp8 fork made
(`inkling:tools/gen_fp8.py`: "in every one of the 11 kernels: %pos_bytes 2048 -> 1024").

Fail-closed the gen_fp8 way: the expected number of substitutions per definition is READ FROM
records/kv-sites-apu-c8ab834b.json (the artifact-derived site inventory), not hardcoded, and the
program sha the inventory was built from is re-verified; a mismatch exits non-zero and writes
nothing. Only lines the inventory attributes to a definition are touched, and the set of changed
line numbers is printed so the diff is auditable.

Usage: patch_fp4_addr.py PROGRAM SITES_JSON OUT [--to 544] [--from 1024]
"""
import argparse
import hashlib
import json
import pathlib
import re
import sys

DEF_RE = re.compile(r"^(kernel\.def|func\.def|command\.def|template\.def)\b(.*)$")
EXPORT_RE = re.compile(r"export\(\"([^\"]+)\"\)")
AT_NAME_RE = re.compile(r"@([A-Za-z0-9_.]+)")
# `%pos_bytes = index.constant 1024 : offset` / `%kv_position_bytes = scalar.constant 1024 : i64`
ASSIGN_TMPL = r"^(?P<indent>\s*)%%(?P<name>%s)\s*=\s*(?P<kind>index|scalar)\.constant\s+%s\s*:\s*(?P<type>\w+)\s*$"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("program")
    ap.add_argument("sites_json")
    ap.add_argument("out")
    ap.add_argument("--to", type=int, default=544)
    ap.add_argument("--from", dest="frm", type=int, default=1024)
    args = ap.parse_args()

    raw = pathlib.Path(args.program).read_bytes()
    if hashlib.sha256(raw).hexdigest() != json.load(open(args.sites_json))["sha256"]:
        sys.exit("patch_fp4_addr: %s moved since the site inventory was built" % args.program)
    lines = raw.decode().splitlines(keepends=True)
    defs = []
    for i, line in enumerate(lines, 1):
        m = DEF_RE.match(line)
        if m:
            nm = EXPORT_RE.search(line) or AT_NAME_RE.search(line)
            defs.append((m.group(1), nm.group(1) if nm else "<anonymous>", i))

    inv = json.load(open(args.sites_json))
    expect = {}
    for site in inv["sites"]:
        names = sorted({s["name"] for s in site["inline_strides"] if s["bytes"] == args.frm})
        if names:
            expect[site["name"]] = names
    if not expect:
        sys.exit("patch_fp4_addr: the inventory lists no %d-byte stride" % args.frm)

    out, got = list(lines), {}
    for idx, (kind, name, lineno) in enumerate(defs):
        want = expect.get(name)
        if not want:
            continue
        end = defs[idx + 1][2] - 1 if idx + 1 < len(defs) else len(lines)
        rx = re.compile(ASSIGN_TMPL % ("|".join(want), args.frm))
        hits = []
        for ln in range(lineno - 1, end):
            m = rx.match(lines[ln])
            if m:
                hits.append(ln)
                out[ln] = "%s%%%s = %s.constant %d : %s\n" % (
                    m.group("indent"), m.group("name"), m.group("kind"), args.to, m.group("type"))
        if len(hits) != len(want):
            sys.exit("patch_fp4_addr: %s (%s): patched %d assignment(s) %s, inventory says %s"
                     % (name, kind, len(hits), hits, want))
        got[name] = hits

    new_text = "".join(out)
    pathlib.Path(args.out).write_text(new_text)
    moved = [i for i, (a, b) in enumerate(zip(lines, out), 1) if a != b]
    print("wrote   %s" % args.out)
    print("sha256  %s" % hashlib.sha256(new_text.encode()).hexdigest())
    print("base    %s (%s)" % (args.program, hashlib.sha256(raw).hexdigest()[:12]))
    print("stride  %d -> %d bytes per position per plane" % (args.frm, args.to))
    print("edited  %d line(s) across %d definition(s):" % (len(moved), len(got)))
    for name in sorted(got, key=lambda n: got[n][0]):
        print("  line %-8s %-44s %s" % (",".join(str(x) for x in got[name]), name,
                                        "addresser" if name.startswith("g_kv_offset") else "caller"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
