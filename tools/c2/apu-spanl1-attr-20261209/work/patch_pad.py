#!/usr/bin/env python3
"""patch_pad.py — V1 of this campaign: pad the LDS KV row of g_ink_attn_split_span_l1.

The kernel stages a KV page through LDS with

    %cLDS = index.constant 4096 : offset
    %lds  = buffer.alloca<workgroup> align(16) %cLDS : buffer
    %ldsv = buffer.view %lds[%zero] : buffer -> view<2x16x32x4xf8E4M3>

i.e. 2 planes x 16 positions x 32 lanes x 4 B, so the row of one (plane, position) is
exactly 32 x 4 B = 128 B, and every access the kernel makes —
`vector.store %k8_i, %ldsv[%c0, %i, %lane, %c0]` and `vector.load %ldsv[%c0, %j, %lane, %c0]`
— is a `ds_store_b32` / `ds_load_b32` whose 32 lanes touch 32 *consecutive* words.

That is exactly the question the gu kernel's four refutations were about (padding removal,
W=68, XOR swizzle, hoisted index defs — docs/50 rows 63-66). There the LDS row was 128 B
wide and read with `ds_load_b128`, so the row width *is* the lever. Here the row is 128 B
and the access width is 4 B, which is already the conflict-free shape: with a 33-word row
the banks are (33*lane + k) mod 32 = lane + k (all distinct), and with the unpadded
32-word row they are (32*lane + k) mod 32 = k — for one instruction the 32 lanes still land
on 32 distinct banks. V1 measures that instead of asserting it: it is pure padding, the
instruction mix cannot change, and the outputs must stay byte-identical.

Patch (inside the kernel body only, declaration + every in-body view annotation together):
    %cLDS = index.constant 4096 : offset     -> index.constant 4224 : offset
    view<2x16x32x4xf8E4M3>                   -> view<2x16x33x4xf8E4M3>

Fail-closed in the style of the ggu patch scripts: the kernel body is delimited by the next
`kernel.def`, every anchor count is verified, the sizes are recomputed from the row count,
and anything unexpected raises without writing.

Usage: patch_pad.py <in.llm> <out.llm> [--kernel NAME] [--rows 33]
"""
import hashlib
import sys

KERNEL_DEFAULT = "g_ink_attn_split_span_l1"
VIEW_OLD = "view<2x16x32x4xf8E4M3>"
SIZE_OLD = "%cLDS = index.constant 4096 : offset"
PLANES, POSITIONS, OLD_ROWS, ROW_BYTES = 2, 16, 32, 4


def body(lines, kernel):
    """(start, end) 0-based line indices: `kernel.def export("<kernel>")` .. next def."""
    start = next((i for i, ln in enumerate(lines)
                  if ln.startswith("kernel.def") and '"%s"' % kernel in ln), None)
    if start is None:
        raise SystemExit("error=kernel_not_found kernel=%s" % kernel)
    end = next((j for j in range(start + 1, len(lines))
                if lines[j].startswith("kernel.def")), len(lines))
    return start, end


def main() -> int:
    src, dst = sys.argv[1], sys.argv[2]
    kernel, rows = KERNEL_DEFAULT, 33
    args = sys.argv[3:]
    while args:
        if args[0] == "--kernel":
            kernel, args = args[1], args[2:]
        elif args[0] == "--rows":
            rows, args = int(args[1]), args[2:]
        else:
            raise SystemExit("error=unknown_arg %s" % args[0])

    lines = open(src).read().split("\n")
    s, e = body(lines, kernel)
    body_txt = lines[s:e]

    view_new = "view<%dx%dx%dx%dxf8E4M3>" % (PLANES, POSITIONS, rows, ROW_BYTES)
    nbytes = PLANES * POSITIONS * rows * ROW_BYTES
    size_new = "%%cLDS = index.constant %d : offset" % (nbytes,)

    n_view = sum(ln.count(VIEW_OLD) for ln in body_txt)
    n_size = sum(ln.count(SIZE_OLD) for ln in body_txt)
    if n_view < 1 or n_size != 1:
        raise SystemExit("error=anchor_count view_sites=%d(expected>=1) size_defs=%d"
                         " (expected 1) kernel=%s" % (n_view, n_size, kernel))

    out, changed = [], 0
    for ln in body_txt:
        new = ln.replace(VIEW_OLD, view_new).replace(SIZE_OLD, size_new)
        changed += new != ln
        out.append(new)
    if changed < 2 or VIEW_OLD in "\n".join(out):
        raise SystemExit("error=unexpected_change changed=%d stale_view=1" % changed)

    text = "\n".join(lines[:s] + out + lines[e:])
    open(dst, "w").write(text)
    print("kernel=%s body=%d..%d (%d lines) view_sites=%d bytes 4096->%d "
          "changed_lines=%d out=%s sha256=%s"
          % (kernel, s + 1, e, e - s, n_view, nbytes, changed, dst,
             hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
