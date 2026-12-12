#!/usr/bin/env python3
"""Reconstruct the S52 LDS staging on the DEPLOYED q1 kernel (c8ab834b).

What this does
--------------
The S52 arm (row 15, 2026-12-05, 4632583b -> bbd1589a; -24.2 % wall) staged the decode
attention KV page through a 4 KiB workgroup buffer so the 3 subgroups of the 96-lane
workgroup fetch each KV line ONCE (wave 0 fills LDS) instead of three times. Row 17
(2026-12-07, 854354a3 -> c8ab834b) dropped it: the rebase rebuilt the attention family
from a lineage that never carried the staging, and the deployed decode kernel is
`g_ink_attn_split_span_q1` (span_l1 does not exist in c8ab834b).

This is NOT a textual transplant of the span_l1 hunk. The deployed q1 is a rewrite with a
different KV view (`view<8x2x8x16x8xf8E4M3>`, 8 row-blocks x 2 hf x 16 c x 8 B) and a split
FAR/NEAR loop, so the staging is RE-DERIVED for q1's layout while keeping the S52 shape
identical:

  * `%lds`/`%ldsv`  -- 4,096 B workgroup buffer, allocated once at kernel scope
                       (view `2x8x2x16x8xf8E4M3` = 2 planes x 8 rb x 2 hf x 16 c x 8 B).
  * inside Loop 1 (the pure-FAR page loop, the hot arm) a wave-0-only write loop over the
    8 row-blocks of the page stores K and V into %ldsv;
  * `kernel.barrier<workgroup>` after the write, and a second one after the consumer loop
    so wave 0 cannot overwrite the single buffer while the other subgroups are still reading;
  * the consumer loop's two global KV loads
        `%kh_r_8 = vector.load %kpg_far[%rb_i, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3>`
        `%vh_r_8 = vector.load %vpg_far[%rb_i, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3>`
    become two LDS loads
        `%kh_r_8 = vector.load %ldsv[%c0, %rb_i, %hf, %c, %c0] : view<2x8x2x16x8xf8E4M3>`
        `%vh_r_8 = vector.load %ldsv[%c1, %rb_i, %hf, %c, %c0] : view<2x8x2x16x8xf8E4M3>`.

Why it is bit-identical (L1): the consumer loop's load address has no `%wave` term, so every
subgroup loads the byte-identical 8 B slice for (rb, hf, c). Wave 0 stores exactly those
bytes at (plane, rb, hf, c) and every subgroup reads back the same (plane, rb, hf, c) slot it
would have loaded. Same bytes, same f8E4M3 -> f16 -> f32 conversions, every f32 op unchanged.
The NEAR loop (Loop 2) keeps its direct global loads, exactly as the original span_l1 left its
partial/near arm direct.

Fail-closed: exit 2, writes nothing, unless every named anchor matches the expected count in
the brace-matched q1 body, the source sha matches --expect-sha256 when given, the source is not
already patched, and the only lines that change are the ones this script rewrites.

Usage:
    patch_q1_lds.py SRC.loom DST.loom [--expect-sha256 SHA] [--dry-run]
"""
import argparse
import hashlib
import sys

KERNEL = 'kernel.def export("g_ink_attn_split_span_q1") @g_ink_attn_split_span_q1(%spans: index) {'
MARKER = '  // s52-restore-20261212: 4 KiB workgroup KV page (2 planes x 8 rb x 2 hf x 16 c x 8 B f8E4M3)'

# --- kernel-scope anchors -------------------------------------------------------
SCAL8 = '  %scale8 = vector.splat %scale : vector<8xf32>'
LDS_LINES = [
    MARKER,
    '  %cLDS = index.constant 4096 : offset',
    '  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer',
    '  %ldsv = buffer.view %lds[%zero] : buffer -> view<2x8x2x16x8xf8E4M3>',
]

# --- FAR-loop anchors (10-space indent = body of the pure-FAR page loop) --------
SP_TAU = '          %sp_tau = scalar.constant 8.0 : f32'
CONSUMER = ('          %nm_far_0, %l_far_0_7, %o_far_0_7 = scf.for %ri = [%c0 to %c8 step %c1]'
            '(%pm0 = %m0_far_in : f32, %pl0 = %l0_far_in : f32, %po0 = %o0_far_in : vector<8xf32>)'
            ' -> (f32, f32, vector<8xf32>) pipeline(%sp_pdepth) unroll(%sp_punroll) schedule(recurrence) {')
RB_ASSUME = '            %rb_i = index.assume %ri [range(%ri, 0, 7)] : index'
LOAD_K = '            %kh_r_8 = vector.load %kpg_far[%rb_i, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3> -> vector<8xf8E4M3>'
LOAD_K_EXT = '            %kh_r = vector.extf %kh_r_8 : vector<8xf8E4M3> to vector<8xf16>'
LOAD_V = '            %vh_r_8 = vector.load %vpg_far[%rb_i, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3> -> vector<8xf8E4M3>'
LOAD_V_EXT = '            %vh_r = vector.extf %vh_r_8 : vector<8xf8E4M3> to vector<8xf16>'

# the consumer loop closes with a 10-space `}` immediately followed by the 10-space FAR-loop yield
CONSUMER_CLOSE = '          }'
FAR_YIELD = '          scf.yield %nm_far_0, %l_far_0_7, %o_far_0_7, %phys_nxt : f32, f32, vector<8xf32>, i32'

# --- inserted text ------------------------------------------------------------
# wave-0-only staging of the whole page (both planes, all 8 row-blocks) into %ldsv, then barrier
STAGE = [
    '          // s52-restore-20261212: wave 0 stages this page\'s KV (4096 B) into %ldsv; all subgroups read LDS',
    '          %w0f = index.cmp eq, %wave, %c0 : index',
    '          scf.if %w0f {',
    '            scf.for %si = [%c0 to %c8 step %c1] {',
    '              %s8k = vector.load %kpg_far[%si, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3> -> vector<8xf8E4M3>',
    '              vector.store %s8k, %ldsv[%c0, %si, %hf, %c, %c0] : vector<8xf8E4M3>, view<2x8x2x16x8xf8E4M3>',
    '              %s8v = vector.load %vpg_far[%si, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3> -> vector<8xf8E4M3>',
    '              vector.store %s8v, %ldsv[%c1, %si, %hf, %c, %c0] : vector<8xf8E4M3>, view<2x8x2x16x8xf8E4M3>',
    '              scf.yield',
    '            }',
    '          }',
    '          kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)',
]
BARRIER = '          kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)'
LOAD_K_NEW = '            %kh_r_8 = vector.load %ldsv[%c0, %rb_i, %hf, %c, %c0] : view<2x8x2x16x8xf8E4M3> -> vector<8xf8E4M3>'
LOAD_V_NEW = '            %vh_r_8 = vector.load %ldsv[%c1, %rb_i, %hf, %c, %c0] : view<2x8x2x16x8xf8E4M3> -> vector<8xf8E4M3>'


def refuse(msg: str) -> int:
    print(f"REFUSING: {msg}", file=sys.stderr)
    return 2


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count(lines, needle):
    return sum(1 for line in lines if line == needle)


def patched_region(region, base):
    out, done = [], []
    i = 0
    while i < len(region):
        line = region[i]
        if line == SCAL8:
            out.extend([line] + LDS_LINES)
            done.append(f"L{base+i+1}: insert 4 KiB workgroup LDS buffer after `%scale4`-equivalent "
                        f"`%scale8` ({len(LDS_LINES)} lines)")
            i += 1
            continue
        if line == SP_TAU:
            # confirm the very next line is the consumer loop (guards against the anchor drifting)
            if i + 1 >= len(region) or region[i + 1] != CONSUMER:
                raise ValueError(f"L{base+i+2}: expected the %ri consumer loop immediately after "
                                 f"`%sp_tau`, found `{region[i + 1][:60] if i + 1 < len(region) else 'EOF'}`")
            out.extend([line] + STAGE)
            done.append(f"L{base+i+1}: insert wave-0 KV staging + barrier before the %ri consumer loop "
                        f"({len(STAGE)} lines)")
            i += 1
            continue
        if line == LOAD_K and i + 1 < len(region) and region[i + 1] == LOAD_K_EXT:
            out.extend([LOAD_K_NEW, region[i + 1]])
            done.append(f"L{base+i+1}: K global load -> %ldsv[0, rb, hf, c]")
            i += 2
            continue
        if line == LOAD_V and i + 1 < len(region) and region[i + 1] == LOAD_V_EXT:
            out.extend([LOAD_V_NEW, region[i + 1]])
            done.append(f"L{base+i+1}: V global load -> %ldsv[1, rb, hf, c]")
            i += 2
            continue
        if line == CONSUMER_CLOSE and i + 1 < len(region) and region[i + 1] == FAR_YIELD:
            out.extend([line, BARRIER, region[i + 1]])
            done.append(f"L{base+i+1}: insert trailing barrier before the FAR-loop yield")
            i += 2
            continue
        out.append(line)
        i += 1
    return out, done


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--expect-sha256", default=None, help="refuse unless SRC hashes to this")
    ap.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    args = ap.parse_args()

    src_sha = sha256(args.src)
    if args.expect_sha256 and src_sha != args.expect_sha256:
        return refuse(f"{args.src} sha256 {src_sha} != expected {args.expect_sha256}")

    with open(args.src, "r", errors="strict") as fh:
        lines = fh.read().split("\n")

    k = [n for n, line in enumerate(lines) if line == KERNEL]
    if len(k) != 1:
        return refuse(f"{args.src} has {len(k)} lines matching the q1 kernel definition, expected 1")
    k0 = k[0]
    # brace-match: the kernel body closes at the first column-0 `}` after the def
    k1 = None
    for n in range(k0 + 1, len(lines)):
        if lines[n] == "}":
            k1 = n
            break
    if k1 is None:
        return refuse("no closing `}` found for the q1 kernel")
    region = lines[k0:k1 + 1]

    if MARKER in region:
        return refuse(f"already carries the s52-restore-20261212 marker "
                      f"(line {k0 + 1 + region.index(MARKER)}); refusing to patch twice")

    # pre-conditions: every anchor present exactly once, none of the targets already present
    pre = [
        ("kernel-scope `%scale8`", count(region, SCAL8), 1),
        ("FAR-loop `%sp_tau`", count(region, SP_TAU), 1),
        ("%ri consumer loop", count(region, CONSUMER), 1),
        ("K global load", count(region, LOAD_K), 1),
        ("V global load", count(region, LOAD_V), 1),
        ("FAR-loop yield", count(region, FAR_YIELD), 1),
        ("existing workgroup alloca", count(region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer"), 0),
        ("existing %ldsv LDS load", sum(1 for l in region if "vector.load %ldsv[" in l), 0),
    ]
    for name, got, want in pre:
        if got != want:
            return refuse(f"pre-condition failed: {name}: found {got}, expected {want}")

    # the consumer-close + FAR-yield pair must occur exactly once
    pairs = sum(1 for i in range(len(region) - 1)
                if region[i] == CONSUMER_CLOSE and region[i + 1] == FAR_YIELD)
    if pairs != 1:
        return refuse(f"pre-condition failed: consumer-close + FAR-yield pair: found {pairs}, expected 1")

    try:
        new_region, done = patched_region(region, k0)
    except ValueError as exc:
        return refuse(str(exc))

    post = [
        ("workgroup LDS buffers", count(new_region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer"), 1),
        ("workgroup barriers", sum(1 for l in new_region if l == BARRIER), 2),
        ("LDS-sourced KV loads", sum(1 for l in new_region if "vector.load %ldsv[" in l), 2),
        ("remaining kpg_far KV loads (consumer)", sum(1 for l in new_region
         if l == LOAD_K or l == LOAD_V), 0),
    ]
    for name, got, want in post:
        if got != want:
            return refuse(f"post-condition failed: {name}: {got} after patching, expected {want}")

    out_lines = lines[:k0] + new_region + lines[k1 + 1:]
    if not (out_lines[:k0] == lines[:k0] and out_lines[k0 + len(new_region):] == lines[k1 + 1:]):
        return refuse("lines outside the q1 kernel would change")
    if len(out_lines) != len(lines) + (len(new_region) - len(region)):
        return refuse(f"line count {len(lines)} -> {len(out_lines)} does not match the "
                      f"{len(new_region) - len(region)} inserted lines")

    text = "\n".join(out_lines)
    if not args.dry_run:
        with open(args.dst, "w") as fh:
            fh.write(text)

    print(f"# {args.src}  sha256 {src_sha}  ({len(lines)} lines)")
    print(f"# kernel: {KERNEL}")
    print(f"# region  L{k0 + 1}..L{k1 + 1} ({len(region)} lines) -> {len(new_region)} lines")
    if not args.dry_run:
        print(f"# {args.dst}  sha256 {sha256(args.dst)}  ({len(out_lines)} lines)")
    else:
        print(f"# {args.dst}  (dry run, not written)")
    for d in done:
        print(f"  {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
