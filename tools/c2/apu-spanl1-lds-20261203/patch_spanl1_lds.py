#!/usr/bin/env python3
"""Stage KV through LDS in `g_ink_attn_split_span_l1` so a workgroup fetches each
KV line once instead of three times (shape (a): port the sibling `g_ink_attn_split`
staging onto the kernel a four-row decode actually runs).

Why this shape
--------------
`g_ink_attn_split_span_l1` (llm.loom:24541) is launched with `workgroup_size(96)`,
i.e. 3 wavefronts, and every one of them executes
`vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3>` — an address with no `%wave`
term, because `%hd = kh*3 + wave` feeds only q/r.  So all three waves ask for the
byte-identical 128 B line and 2 of the 3 requests (and 2 of the 3 `vmcnt(0)` stalls
that follow it) fetch nothing new.  `g_ink_attn_split` (:23419, the `t == 1` path)
already fixes exactly this in the other direction: it allocates a 4 KiB workgroup
page `view<2x16x32x4xf8E4M3>` (2 planes x 16 positions x 32 lanes x 4 B), lets one
wave fill it (`index.cmp eq, %wave, %c0` + `scf.for ... pipeline(%c16)`), barriers,
and then all waves consume it from LDS.

This patch grafts that staging onto span_l1's hot arm only:

  * `%lds`/`%ldsv` — 4,096 B workgroup buffer, allocated once at kernel scope;
  * inside `scf.if %full_pg` (the arm that serves 99.4 % of pages at 192K) a
    wave-0-only write loop over the 16 positions of the page, `pipeline(%c16)`;
  * `kernel.barrier<workgroup>` after the write, and a second one after the consumer
    loop so wave 0 cannot overwrite the single buffer while the other two waves are
    still reading it (the deployed sibling has no trailing barrier — see REPORT.md);
  * the arm's eight `vector.load %kc0..%vc3[...] : view<8x32x4xf8E4M3>` become eight
    `vector.load %ldsv[plane, j, %lane, %c0] : view<2x16x32x4xf8E4M3>`.

The consumer's math text is carried over from the source verbatim (the four unrolled
softmax blocks are not touched), so the fp8 -> f32 conversions and every f32
operation are the same instructions on the same bytes.  The `near` and `boundary`
arms keep their direct global loads, exactly as the sibling leaves its partial pages
direct: a partial page cannot fill the 16-position buffer.

Usage:
    patch_spanl1_lds.py SRC.loom DST.loom [--expect-sha256 SHA] [--dry-run]

Fails closed (exit 2, writes nothing) unless every named site matches the expected
count, the source sha matches --expect-sha256 when given, the source is not already
patched, and the only lines that differ in DST are the ones the script rewrote.
"""
import argparse
import hashlib
import sys

KERNEL = 'kernel.def export("g_ink_attn_split_span_l1") @g_ink_attn_split_span_l1(%spans: index) {'

MARKER = '  // apu-spanl1-lds-20261203: 4 KiB workgroup KV page (2 planes x 16 positions x 32 lanes x 4B f8E4M3)'

SCAL4 = '  %scale4 = vector.splat %scale : vector<4xf32>'
LDS_LINES = [
    MARKER,
    '  %cLDS = index.constant 4096 : offset',
    '  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer',
    '  %ldsv = buffer.view %lds[%zero] : buffer -> view<2x16x32x4xf8E4M3>',
]

IF_FULL = '            %fm0, %fl0, %fa0 = scf.if %full_pg -> (f32, f32, vector<4xf32>) {'
BARRIER = '              kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)'

# wave-0-only staging of the whole 16-position page (both planes) into %ldsv
STAGE = [
    '              %w0f = index.cmp eq, %wave, %c0 : index',
    '              scf.if %w0f {',
    '                scf.for %i = [%c0 to %c16 step %c1] pipeline(%c16) {',
    '                  %i_off = index.scale %i, %pos_bytes : index, offset -> offset',
    '                  %ko_i = index.add %ko_base, %i_off : offset',
    '                  %kc_i = buffer.view %arena[%ko_i] : buffer -> view<8x32x4xf8E4M3>',
    '                  %k8_i = vector.load %kc_i[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                  vector.store %k8_i, %ldsv[%c0, %i, %lane, %c0] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>',
    '                  %vo_i = index.add %ko_i, %plane_stride : offset',
    '                  %vc_i = buffer.view %arena[%vo_i] : buffer -> view<8x32x4xf8E4M3>',
    '                  %v8_i = vector.load %vc_i[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                  vector.store %v8_i, %ldsv[%c1, %i, %lane, %c0] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>',
    '                  scf.yield',
    '                }',
    '              }',
    BARRIER,
]

FOR_FULL = ('              %fu0, %fu1, %fu2 = scf.for %j = [%c0 to %c16 step %c4]'
            '(%mi_0 = %m0 : f32, %li_0 = %l0 : f32, %ai_0 = %a0 : vector<4xf32>) -> (f32, f32, vector<4xf32>) {')

# the load half of the unrolled body: 3 lines of index math, then the 8 KV loads with
# their buffer.view / offset scaffolding (24 lines), then the 8 fp8 -> f32 conversions.
LOAD_BLOCK = [
    FOR_FULL,
    '                %j1 = index.add %j, %c1 : index',
    '                %j2 = index.add %j, %c2 : index',
    '                %j3 = index.add %j, %c3 : index',
    '                %j_off0 = index.scale %j, %pos_bytes : index, offset -> offset',
    '                %j_off1 = index.scale %j1, %pos_bytes : index, offset -> offset',
    '                %j_off2 = index.scale %j2, %pos_bytes : index, offset -> offset',
    '                %j_off3 = index.scale %j3, %pos_bytes : index, offset -> offset',
    '                %ko0 = index.add %ko_base, %j_off0 : offset',
    '                %ko1 = index.add %ko_base, %j_off1 : offset',
    '                %ko2 = index.add %ko_base, %j_off2 : offset',
    '                %ko3 = index.add %ko_base, %j_off3 : offset',
    '                %kc0 = buffer.view %arena[%ko0] : buffer -> view<8x32x4xf8E4M3>',
    '                %kh8_0 = vector.load %kc0[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kc1 = buffer.view %arena[%ko1] : buffer -> view<8x32x4xf8E4M3>',
    '                %kh8_1 = vector.load %kc1[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kc2 = buffer.view %arena[%ko2] : buffer -> view<8x32x4xf8E4M3>',
    '                %kh8_2 = vector.load %kc2[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kc3 = buffer.view %arena[%ko3] : buffer -> view<8x32x4xf8E4M3>',
    '                %kh8_3 = vector.load %kc3[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vo0 = index.add %ko0, %plane_stride : offset',
    '                %vc0 = buffer.view %arena[%vo0] : buffer -> view<8x32x4xf8E4M3>',
    '                %vh8_0 = vector.load %vc0[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vo1 = index.add %ko1, %plane_stride : offset',
    '                %vc1 = buffer.view %arena[%vo1] : buffer -> view<8x32x4xf8E4M3>',
    '                %vh8_1 = vector.load %vc1[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vo2 = index.add %ko2, %plane_stride : offset',
    '                %vc2 = buffer.view %arena[%vo2] : buffer -> view<8x32x4xf8E4M3>',
    '                %vh8_2 = vector.load %vc2[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vo3 = index.add %ko3, %plane_stride : offset',
    '                %vc3 = buffer.view %arena[%vo3] : buffer -> view<8x32x4xf8E4M3>',
    '                %vh8_3 = vector.load %vc3[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %k4_0 = vector.extf %kh8_0 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_1 = vector.extf %kh8_1 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_2 = vector.extf %kh8_2 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_3 = vector.extf %kh8_3 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_0 = vector.extf %vh8_0 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_1 = vector.extf %vh8_1 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_2 = vector.extf %vh8_2 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_3 = vector.extf %vh8_3 : vector<4xf8E4M3> to vector<4xf32>',
]

# after staging the byte-identical values are in LDS; the K/V row for (position, plane)
# is 32 lanes x 4 B and every wave reads back the lane slice it would have loaded.
LOAD_BLOCK_NEW = [
    FOR_FULL,
    '                %j1 = index.add %j, %c1 : index',
    '                %j2 = index.add %j, %c2 : index',
    '                %j3 = index.add %j, %c3 : index',
    '                %kh8_0 = vector.load %ldsv[%c0, %j, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kh8_1 = vector.load %ldsv[%c0, %j1, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kh8_2 = vector.load %ldsv[%c0, %j2, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kh8_3 = vector.load %ldsv[%c0, %j3, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_0 = vector.load %ldsv[%c1, %j, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_1 = vector.load %ldsv[%c1, %j1, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_2 = vector.load %ldsv[%c1, %j2, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_3 = vector.load %ldsv[%c1, %j3, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %k4_0 = vector.extf %kh8_0 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_1 = vector.extf %kh8_1 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_2 = vector.extf %kh8_2 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_3 = vector.extf %kh8_3 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_0 = vector.extf %vh8_0 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_1 = vector.extf %vh8_1 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_2 = vector.extf %vh8_2 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_3 = vector.extf %vh8_3 : vector<4xf8E4M3> to vector<4xf32>',
]

IF_YIELD = '              scf.yield %fu0, %fu1, %fu2 : f32, f32, vector<4xf32>'
FOR_CLOSE = '              }'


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


def patched_region(region, base=0):
    """Return (new_region_lines, [descriptions]) or raise ValueError."""
    out, done = [], []

    def emit(line):
        out.append(line)

    i = 0
    while i < len(region):
        line = region[i]
        if line == SCAL4:
            out.extend([line] + LDS_LINES)
            done.append(f"L{base+i+1}: insert LDS buffer after `%scale4` ({len(LDS_LINES)} lines)")
            i += 1
            continue
        if line == IF_FULL:
            out.extend([line] + STAGE)
            done.append(f"L{base+i+1}: insert wave-0 KV staging + barrier in `scf.if %full_pg` ({len(STAGE)} lines)")
            i += 1
            continue
        if line == FOR_FULL:
            n = len(LOAD_BLOCK)
            if region[i:i + n] != LOAD_BLOCK:
                raise ValueError(f"L{base+i+1}: `{FOR_FULL.strip()[:60]}...` body does not match the "
                                 f"{n} load lines the patch names (first divergence at "
                                 f"L{base + next(i + k for k in range(n) if region[i + k] != LOAD_BLOCK[k]) + 1})")
            out.extend(LOAD_BLOCK_NEW)
            done.append(f"L{base+i+1}..{base+i+n}: {n} load lines -> {len(LOAD_BLOCK_NEW)} "
                        f"(8 global KV loads retargeted to %ldsv, 16 offset/view lines dropped)")
            i += n
            continue
        if line == FOR_CLOSE and i + 1 < len(region) and region[i + 1] == IF_YIELD:
            out.extend([line, BARRIER, region[i + 1]])
            done.append(f"L{base+i+1}: insert trailing barrier before `scf.yield %fu0, %fu1, %fu2`")
            i += 2
            continue
        emit(line)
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
        return refuse(f"{args.src} has {len(k)} lines matching the kernel definition, expected 1")
    k0 = k[0]
    closes = [n for n in range(k0 + 1, len(lines)) if lines[n] == "}"]
    if not closes:
        return refuse(f"no closing `}}` found for {KERNEL}")
    k1 = closes[0]
    region = lines[k0:k1 + 1]

    if MARKER in region:
        return refuse(f"{args.src} already carries the apu-spanl1-lds-20261203 marker "
                      f"(line {k0 + 1 + region.index(MARKER)}); refusing to patch twice")

    before_lds = count(region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer")
    before_bar = sum(1 for line in region if line.strip() == "kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)")
    before_arena = sum(1 for line in region
                       if "buffer.view %arena[" in line and "view<8x32x4xf8E4M3>" in line)

    try:
        new_region, done = patched_region(region, k0)
    except ValueError as exc:
        return refuse(str(exc))

    after_lds = count(new_region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer")
    after_bar = sum(1 for line in new_region if line.strip() == "kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)")
    after_arena = sum(1 for line in new_region
                      if "buffer.view %arena[" in line and "view<8x32x4xf8E4M3>" in line)
    checks = [
        (f"workgroup LDS buffers", before_lds, 0, after_lds, 1),
        ("workgroup barriers", before_bar, 0, after_bar, 2),
        ("arena KV views (8x32x4)", before_arena, 12, after_arena, 6),
        ("LDS-sourced KV loads", 0, 0,
         sum(1 for line in new_region if "vector.load %ldsv[" in line), 8),
    ]
    for name, exp_before, want_before, got_after, want_after in checks:
        if exp_before != want_before:
            return refuse(f"{name}: found {exp_before} in the unpatched kernel, expected {want_before}")
        if got_after != want_after:
            return refuse(f"{name}: {got_after} after patching, expected {want_after}")

    out_lines = lines[:k0] + new_region + lines[k1 + 1:]
    outside_ok = out_lines[:k0] == lines[:k0] and out_lines[k0 + len(new_region):] == lines[k1 + 1:]
    if not outside_ok:
        return refuse("lines outside the g_ink_attn_split_span_l1 kernel would change")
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
