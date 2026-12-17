#!/usr/bin/env python3
"""make_mixed_control.py — G2 mixed-format negative control for check_pairing_apu.py.

MASTER-PLAN G2 acceptance: the pairing checker must FAIL on "bad80905 with
readers-only patched" — every paged-code READER kernel's e4m3 code views/vectors
retyped to i8 (the writers keep e4m3), which is exactly the layout-split shape the
gate exists to refuse (K/V/X families mixed, int8 readers with no scales).

Mechanically: reads records/pairing-bad80905.json (the checker's own site table),
derives the set of kernels holding at least one READ site in regions K/V/X, and in
those kernels' bodies only replaces the e4m3 code tokens (xf8E4M3 -> xi8,
f8E4M3 -> i8). Writer kernels are untouched; the drafter/ring f16 tokens are
untouched (the replacement is e4m3-token-specific). The result is NOT expected to
compile (extf from i8 is type-invalid); it is a checker control, and the record
says so.

Exit 0 = control written; the checker is then run on it separately (expected: FAIL).
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
PROGRAM = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/s52-restore-20261212/programs/patched.loom")
SITES = HERE / "records" / "pairing-bad80905.json"
OUT = HERE / "tmp" / "bad80905-readers-int8.loom"
RECORD = HERE / "records" / "pairing-mixed-control-build.json"

RE_DEFSTART = re.compile(r"^(kernel|func|config|command)\.(def|decl) ")
RE_KERNEL = re.compile(r'^kernel\.def (?:target\([^)]*\)\s+)?export\("([^"]+)"\)')


def main():
    sites = json.loads(SITES.read_text())["sites"]
    readers = sorted({s["kernel"] for s in sites
                      if s["region"] in ("K", "V", "X") and "R" in s["role"]})
    writers = sorted({s["kernel"] for s in sites
                      if s["region"] in ("K", "V", "X") and "W" in s["role"]})
    overlap = sorted(set(readers) & set(writers))
    lines = PROGRAM.read_text().split("\n")

    # kernel body ranges
    bounds = []
    i, n = 0, len(lines)
    while i < n:
        m = RE_KERNEL.match(lines[i])
        if m:
            j = i + 1
            while j < n and not RE_DEFSTART.match(lines[j]):
                j += 1
            bounds.append((m.group(1), i, j))
            i = j
        else:
            i += 1

    out = list(lines)
    per_kernel = {}
    total = 0
    for name in readers:
        rng = [b for b in bounds if b[0] == name]
        if not rng:
            print("make_mixed_control: FATAL reader kernel not found: %s" % name, file=sys.stderr)
            return 2
        _, a, b = rng[0]
        cnt = 0
        for li in range(a, b):
            new = out[li].replace("xf8E4M3", "xi8").replace("f8E4M3", "i8")
            if new != out[li]:
                cnt += out[li].count("xf8E4M3") + out[li].count("f8E4M3")
                out[li] = new
        per_kernel[name] = cnt
        total += cnt

    # sanity: writer kernels must contain no int8 code tokens now
    leak = 0
    for name in writers:
        if name in readers:
            continue
        rng = [b for b in bounds if b[0] == name][0]
        _, a, b = rng
        for li in range(a, b):
            if "xi8" in out[li] and ("8x32x4xi8" in out[li] or "8x128xi8" in out[li]
                                     or "8x2x8x16x8xi8" in out[li] or "8xi8" in out[li]):
                leak += 1
    OUT.write_text("\n".join(out))
    import hashlib
    RECORD.write_text(json.dumps({
        "control": "bad80905 with readers-only e4m3->i8 retyped (mixed-format negative control)",
        "base_program": str(PROGRAM),
        "output": str(OUT),
        "output_sha256": hashlib.sha256(OUT.read_bytes()).hexdigest(),
        "reader_kernels": readers,
        "writer_kernels_untouched": writers,
        "read_write_overlap_kernels": overlap,
        "tokens_replaced_per_kernel": per_kernel,
        "tokens_replaced_total": total,
        "writer_token_leak_lines": leak,
        "note": ("not expected to compile (extf from i8 is type-invalid); this is a "
                 "check_pairing_apu.py control only"),
    }, indent=1) + "\n")
    print("readers patched: %d kernels, %d token replacements" % (len(readers), total))
    for k in readers:
        print("  %-40s %d" % (k, per_kernel[k]))
    print("writers untouched: %d (leak lines: %d)" % (len([w for w in writers if w not in readers]), leak))
    if overlap:
        print("NOTE read+write kernels patched whole-body (both roles int8): %s" % overlap)
    print("wrote %s" % OUT)
    return 0 if leak == 0 else 1


if __name__ == "__main__":
    sys.exit(main())