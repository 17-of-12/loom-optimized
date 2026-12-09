#!/usr/bin/env python3
"""Apply the settled bank-model swizzle phys_block = k ^ (r & 7) to every LDS
tile access in g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i (W=64 program).

Design: apu-ggu-lds-20261209/DESIGN-SWIZZLE.md (calibrated bank model; do not
re-derive). The kernel's three stage tiles (x_stage 128x64, w_stage 64x64,
w2_stage 64x64 f16, W=64 -> 8 16-B blocks per row) are accessed only at
16-byte block granularity in the K loop:

  S1 x  store  vector<32xf16>  row %x_stage_row  blocks j..j+3   (j = col/8 in {0,4})
  S2 w  store  vector<16xf16>  row %stage_row    blocks j..j+1   (j = col/8 in {0,2,4,6})
  S3 w2 store  vector<16xf16>  row %stage_row    blocks j..j+1
  L1 x  8 fragment.load<lhs> [16,16]  rows wave_row{,1}+lane%16  blocks 2b,2b+1
  L2 w/w2 16 vector.load vector<16xf16> rows %wrXX (= wave_col+C+lane%16) blocks 2b,2b+1

Every multi-block vector access is split into per-16B-block loads/stores with
the block index XORed by (row & 7); halves are recombined with vector.concat
(loads) / vector.slice (stores), so the fragment payload handed to vector.mma
is the same per-lane vector as the unswizzled one (a permutation of 16-B
blocks within a row, applied identically on the store and the load side).

OUT OF SCOPE (enumerated, deliberate): the %inv_view epilogue round-trip
(vector.store %inverse16 -> inv_view; 2 x vector.fragment.load<result> from
inv_view). Self-contained writer/reader pair over x_stage reinterpreted as
view<128x16xf32>, once per workgroup (vs 56 accesses x 36 K steps); its f32
rows hold 4 blocks (a mod-8 XOR would leave the 4-block window); both sides
keep linear addressing, so values are preserved. The bank model never
classified this class.

Fail-closed: input sha, boundary defs, exact match counts for every replaced
line, post-assertions (no leftover tile-view access, inv sites intact, 8
fragment<lhs>, 56 xori, 27 andi). Any mismatch raises and writes nothing.

Usage: patch_ggu_swizzle.py <in.loom> <out.loom>
"""
import hashlib
import re
import sys

IN_SHA = "80c25b2f07769a391a18a25040c4ada5f2efbc8e144ef8fb75ec07f320c0d686"  # W=64 variant
DEF_LINE = 4911          # 1-indexed: kernel.def export("..._m128i")
END_LINE = 5477          # 1-indexed inclusive: closing brace of the kernel
S64I_LINE = 5478         # 1-indexed: kernel.def export("..._s64i") (boundary guard)

FK_BLOCK = {"0": 0, "1": 2, "2": 4, "3": 6}     # fkY SSA name -> first 16-B block (fk/8)
CONST = {"0": "%c0", "1": "%c1", "2": "%c2", "3": "%swz_c3",
         "4": "%c4", "5": "%swz_c5", "6": "%swz_c6", "7": "%swz_c7"}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def die(msg):
    raise SystemExit("FAIL-CLOSED: " + msg)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    got = sha256_file(src)
    if got != IN_SHA:
        die("input sha %s != W=64 variant pin %s" % (got, IN_SHA))
    lines = open(src).read().split("\n")

    # ---- boundary guards ----
    if 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i")' not in lines[DEF_LINE - 1]:
        die("DEF_LINE %d is not the m128i kernel.def" % DEF_LINE)
    if 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i")' not in lines[S64I_LINE - 1]:
        die("S64I_LINE %d is not the s64i kernel.def" % S64I_LINE)
    body = lines[DEF_LINE - 1:END_LINE]
    prefix, suffix = lines[:DEF_LINE - 1], lines[END_LINE:]
    text = "\n".join(body)

    # ---- pre-assertions: anchors occur exactly as expected ----
    n = lambda s: text.count(s)  # noqa: E731
    checks = [
        ("vector.store %cr_x, %x_stage_view[%x_stage_row, %x_stage_col] : vector<32xf16>, view<128x64xf16>", 1),
        ("vector.store %dq0_0, %w_stage_view[%stage_row, %wc0_0_l] : vector<16xf16>, view<64x64xf16>", 1),
        ("vector.store %dq1_0, %w2_stage_view[%stage_row, %wc1_0_l] : vector<16xf16>, view<64x64xf16>", 1),
        ("vector.store %inverse16, %inv_view[%bw, %c0] : vector<16xf32>, view<128x16xf32>", 1),
        ("%x_stage_view = buffer.view %x_stage[%origin] : buffer -> view<128x64xf16>", 1),
        ("%w_stage_view = buffer.view %w_stage[%origin] : buffer -> view<64x64xf16>", 1),
        ("%w2_stage_view = buffer.view %w2_stage[%origin] : buffer -> view<64x64xf16>", 1),
        ("%c256 = index.constant 256 : index", 1),
    ]
    for pat, want in checks:
        if n(pat) != want:
            die("anchor %r count %d != %d" % (pat[:70], n(pat), want))
    for v, want in (("%x_stage_view", 10), ("%w_stage_view", 10), ("%w2_stage_view", 10)):
        if len(re.findall(re.escape(v) + r"(?![\w])", text)) != want:
            die("%s usage count != %d" % (v, want))
    if len(re.findall(r"vector\.fragment\.load<result> %inv_view", text)) != 2:
        die("inv fragment.load<result> count != 2")
    for c in ("%swz_c3", "%swz_c5", "%swz_c6", "%swz_c7",
              "%x_flat", "%w_flat", "%w2_flat"):
        if re.search(re.escape(c) + r"(?![\w])", text):
            die("name %s already present in kernel" % c)

    frag_re = re.compile(
        r"^(\s*)%l([01])_(\d) = vector\.fragment\.load<lhs> %x_stage_view"
        r"\[%(wave_row|wave_row1), %fk(\d)\] shape \[%c16, %c16\] : view<128x64xf16> -> vector<16xf16>$")
    wload_re = re.compile(
        r"^(\s*)%rv(00|01|10|11)_(\d) = vector\.load %(w_stage_view|w2_stage_view)"
        r"\[%wr(00|01|10|11)_(\d), %fk(\d)\] : view<64x64xf16> -> vector<16xf16>$")

    sites = []
    out_lines = []
    const_inserted = False
    counts = {"S1": 0, "S2": 0, "S3": 0, "L1": 0, "L2": 0}
    for i, ln in enumerate(body):
        lineno = DEF_LINE + i
        ind = ln[:len(ln) - len(ln.lstrip())]
        stripped = ln.strip()

        # ---- insertions anchored to existing defs ----
        if stripped == "%c256 = index.constant 256 : index" and not const_inserted:
            out_lines.append(ln)
            out_lines += [ind + "%swz_c3 = index.constant 3 : index",
                          ind + "%swz_c5 = index.constant 5 : index",
                          ind + "%swz_c6 = index.constant 6 : index",
                          ind + "%swz_c7 = index.constant 7 : index"]
            const_inserted = True
            continue
        if stripped == "%x_stage_view = buffer.view %x_stage[%origin] : buffer -> view<128x64xf16>":
            out_lines.append(ln)
            out_lines.append(ind + "%x_flat = buffer.view %x_stage[%origin] : buffer -> view<8192xf16>")
            continue
        if stripped == "%w_stage_view = buffer.view %w_stage[%origin] : buffer -> view<64x64xf16>":
            out_lines.append(ln)
            out_lines.append(ind + "%w_flat = buffer.view %w_stage[%origin] : buffer -> view<4096xf16>")
            continue
        if stripped == "%w2_stage_view = buffer.view %w2_stage[%origin] : buffer -> view<64x64xf16>":
            out_lines.append(ln)
            out_lines.append(ind + "%w2_flat = buffer.view %w2_stage[%origin] : buffer -> view<4096xf16>")
            continue

        # ---- S1: x store ----
        if stripped == "vector.store %cr_x, %x_stage_view[%x_stage_row, %x_stage_col] : vector<32xf16>, view<128x64xf16>":
            g = [ind + "%swz_xs_m = index.andi %x_stage_row, %swz_c7 : index",
                 ind + "%swz_xs_j = index.div %x_stage_col, %c8 : index",
                 ind + "%swz_xs_k1 = index.add %swz_xs_j, %c1 : index",
                 ind + "%swz_xs_k2 = index.add %swz_xs_j, %c2 : index",
                 ind + "%swz_xs_k3 = index.add %swz_xs_j, %swz_c3 : index"]
            ks = ["%swz_xs_j", "%swz_xs_k1", "%swz_xs_k2", "%swz_xs_k3"]
            for t in range(4):
                g.append(ind + "%%swz_xs_s%d = vector.slice %%cr_x[%d] : vector<32xf16> -> vector<8xf16>" % (t, 8 * t))
            for t in range(4):
                g.append(ind + "%%swz_xs_p%d = index.xori %s, %%swz_xs_m : index" % (t, ks[t]))
                g.append(ind + "%%swz_xs_b%d = index.mul %%swz_xs_p%d, %%c8 : index" % (t, t))
                g.append(ind + "%%swz_xs_a%d = index.madd %%x_stage_row, %%c64, %%swz_xs_b%d : index" % (t, t))
            for t in range(4):
                g.append(ind + "vector.store %%swz_xs_s%d, %%x_flat[%%swz_xs_a%d] : vector<8xf16>, view<8192xf16>" % (t, t))
            counts["S1"] += 1
            sites.append((lineno, "S1 x-store", "%x_stage_row", "j..j+3, j=col/8 in {0,4}", len(g)))
            out_lines += g
            continue

        # ---- S2/S3: w / w2 stores ----
        matched = False
        for val, tile, flat, colv, tag, pre in (
                ("%dq0_0", "%w_stage_view", "w_flat", "%wc0_0_l", "S2 w-store", "ws"),
                ("%dq1_0", "%w2_stage_view", "w2_flat", "%wc1_0_l", "S3 w2-store", "w2s")):
            if stripped == "vector.store %s, %s[%%stage_row, %s] : vector<16xf16>, view<64x64xf16>" % (val, tile, colv):
                g = [ind + "%%%s_m = index.andi %%stage_row, %%swz_c7 : index" % pre,
                     ind + "%%%s_j = index.div %s, %%c8 : index" % (pre, colv),
                     ind + "%%%s_k1 = index.add %%%s_j, %%c1 : index" % (pre, pre),
                     ind + "%%%s_s0 = vector.slice %s[0] : vector<16xf16> -> vector<8xf16>" % (pre, val),
                     ind + "%%%s_s1 = vector.slice %s[8] : vector<16xf16> -> vector<8xf16>" % (pre, val),
                     ind + "%%%s_p0 = index.xori %%%s_j, %%%s_m : index" % (pre, pre, pre),
                     ind + "%%%s_p1 = index.xori %%%s_k1, %%%s_m : index" % (pre, pre, pre),
                     ind + "%%%s_b0 = index.mul %%%s_p0, %%c8 : index" % (pre, pre),
                     ind + "%%%s_b1 = index.mul %%%s_p1, %%c8 : index" % (pre, pre),
                     ind + "%%%s_a0 = index.madd %%stage_row, %%c64, %%%s_b0 : index" % (pre, pre),
                     ind + "%%%s_a1 = index.madd %%stage_row, %%c64, %%%s_b1 : index" % (pre, pre),
                     ind + "vector.store %%%s_s0, %%%s[%%%s_a0] : vector<8xf16>, view<4096xf16>" % (pre, flat, pre),
                     ind + "vector.store %%%s_s1, %%%s[%%%s_a1] : vector<8xf16>, view<4096xf16>" % (pre, flat, pre)]
                counts[tag[:2]] += 1
                sites.append((lineno, tag, "%stage_row", "j..j+1, j=col/8 in {0,2,4,6}", len(g)))
                out_lines += g
                matched = True
                break
        if matched:
            continue

        # ---- L1: x fragment.load<lhs> ----
        m = frag_re.match(ln)
        if m:
            ind2, B, Y, rb, fky = m.groups()
            if fky != Y:
                die("L1 fk/name mismatch at line %d (fk%s vs _%s)" % (lineno, fky, Y))
            kb = FK_BLOCK[fky]
            p = "swz_l%s%s" % (B, Y)
            rbase = {"wave_row": "%wave_row", "wave_row1": "%wave_row1"}[rb]
            g = [ind2 + "%%%s_r = index.add %s, %%lane_row : index" % (p, rbase),
                 ind2 + "%%%s_m = index.andi %%%s_r, %%swz_c7 : index" % (p, p),
                 ind2 + "%%%s_p0 = index.xori %s, %%%s_m : index" % (p, CONST[str(kb)], p),
                 ind2 + "%%%s_p1 = index.xori %s, %%%s_m : index" % (p, CONST[str(kb + 1)], p),
                 ind2 + "%%%s_b0 = index.mul %%%s_p0, %%c8 : index" % (p, p),
                 ind2 + "%%%s_b1 = index.mul %%%s_p1, %%c8 : index" % (p, p),
                 ind2 + "%%%s_a0 = index.madd %%%s_r, %%c64, %%%s_b0 : index" % (p, p, p),
                 ind2 + "%%%s_a1 = index.madd %%%s_r, %%c64, %%%s_b1 : index" % (p, p, p),
                 ind2 + "%%%s_h0 = vector.load %%x_flat[%%%s_a0] : view<8192xf16> -> vector<8xf16>" % (p, p),
                 ind2 + "%%%s_h1 = vector.load %%x_flat[%%%s_a1] : view<8192xf16> -> vector<8xf16>" % (p, p),
                 ind2 + "%%%s_v = vector.concat<0> %%%s_h0, %%%s_h1 : vector<8xf16>, vector<8xf16> -> vector<16xf16>" % (p, p, p),
                 ind2 + "%%l%s_%s = vector.fragment<lhs> %%%s_v shape [%%c16, %%c16] : vector<16xf16>" % (B, Y, p)]
            counts["L1"] += 1
            sites.append((lineno, "L1 x-load l%s%s" % (B, Y),
                          "%s + %%lane_row" % rbase,
                          "blocks %d,%d" % (kb, kb + 1), len(g)))
            out_lines += g
            continue

        # ---- L2: w / w2 vector.load ----
        m = wload_re.match(ln)
        if m:
            ind2, xx, Y, tile, wrxx, wry, fky = m.groups()
            if fky != Y or wrxx != xx:
                die("L2 index mismatch at line %d (rv%s_%s, wr%s_%s, fk%s)" % (lineno, xx, Y, wrxx, wry, fky))
            kb = FK_BLOCK[fky]
            want_tile = "w2_stage_view" if xx.startswith("1") else "w_stage_view"
            if tile != want_tile:
                die("L2 tile/view mismatch at line %d" % lineno)
            pre = "w2" if xx.startswith("1") else "w"
            p = "swz_%s%s%s" % (pre, xx, Y)
            rw = "%%wr%s_%s" % (wrxx, wry)
            flat = "w2_flat" if pre == "w2" else "w_flat"
            g = [ind2 + "%%%s_m = index.andi %s, %%swz_c7 : index" % (p, rw),
                 ind2 + "%%%s_p0 = index.xori %s, %%%s_m : index" % (p, CONST[str(kb)], p),
                 ind2 + "%%%s_p1 = index.xori %s, %%%s_m : index" % (p, CONST[str(kb + 1)], p),
                 ind2 + "%%%s_b0 = index.mul %%%s_p0, %%c8 : index" % (p, p),
                 ind2 + "%%%s_b1 = index.mul %%%s_p1, %%c8 : index" % (p, p),
                 ind2 + "%%%s_a0 = index.madd %s, %%c64, %%%s_b0 : index" % (p, rw, p),
                 ind2 + "%%%s_a1 = index.madd %s, %%c64, %%%s_b1 : index" % (p, rw, p),
                 ind2 + "%%%s_h0 = vector.load %%%s[%%%s_a0] : view<4096xf16> -> vector<8xf16>" % (p, flat, p),
                 ind2 + "%%%s_h1 = vector.load %%%s[%%%s_a1] : view<4096xf16> -> vector<8xf16>" % (p, flat, p),
                 ind2 + "%%rv%s_%s = vector.concat<0> %%%s_h0, %%%s_h1 : vector<8xf16>, vector<8xf16> -> vector<16xf16>" % (xx, Y, p, p)]
            counts["L2"] += 1
            sites.append((lineno, "L2 w-load rv%s%s" % (xx, Y),
                          "%%wr%s_%s (wave_col+C+lane_row)" % (wrxx, wry),
                          "blocks %d,%d" % (kb, kb + 1), len(g)))
            out_lines += g
            continue

        out_lines.append(ln)

    # ---- post-assertions ----
    if not const_inserted:
        die("constant block not inserted")
    if counts != {"S1": 1, "S2": 1, "S3": 1, "L1": 8, "L2": 16}:
        die("site counts %s != {S1:1,S2:1,S3:1,L1:8,L2:16}" % counts)
    newtext = "\n".join(out_lines)
    for pat in ("vector.fragment.load<lhs>", "vector.load %w_stage_view",
                "vector.load %w2_stage_view", "vector.store %cr_x, %x_stage_view",
                "vector.store %dq0_0, %w_stage_view", "vector.store %dq1_0, %w2_stage_view"):
        if pat in newtext:
            die("leftover access site: %s" % pat)
    if newtext.count("vector.store %inverse16, %inv_view[%bw, %c0] : vector<16xf32>, view<128x16xf32>") != 1:
        die("inv store altered")
    if len(re.findall(r"vector\.fragment\.load<result> %inv_view", newtext)) != 2:
        die("inv fragment loads altered")
    cnt = lambda pat: len(re.findall(pat, newtext))  # noqa: E731
    if cnt(r"vector\.fragment<lhs>") != 8:
        die("fragment<lhs> count != 8")
    if cnt(r"index\.xori") != 56:
        die("index.xori count %d != 56" % cnt(r"index\.xori"))
    if cnt(r"index\.andi") != 27:
        die("index.andi count %d != 27" % cnt(r"index\.andi"))
    if cnt(r"vector\.slice %cr_x\[|vector\.slice %dq0_0\[|vector\.slice %dq1_0\[") != 8:
        die("generated vector.slice count != 8")
    if cnt(r"vector\.concat<0>") != 24:
        die("vector.concat count %d != 24" % cnt(r"vector\.concat<0>"))
    if cnt(r"= buffer\.view %x_stage\[%origin\] : buffer -> view<8192xf16>") != 1:
        die("x_flat view missing")
    if "72xf16" in newtext:
        die("W=72 view leaked into W=64 program")

    out = prefix + out_lines + suffix
    with open(dst, "w") as f:
        f.write("\n".join(out))

    # ---- report ----
    print("swizzle phys_block = k ^ (r & 7) applied; %d LDS access sites (fail-closed counts all hit):"
          % len(sites))
    print("%-6s %-16s %-46s %-24s %s" % ("line", "class", "row index r", "block index k", "new lines"))
    for lineno, cls, row, blk, nl in sites:
        print("%-6d %-16s %-46s %-24s %d" % (lineno, cls, row, blk, nl))
    print("untouched (enumerated, out of scope): inv_view store (1) + inv fragment.load<result> (2) "
          "- linear on both sides, once per workgroup, 4-block f32 rows cannot take a mod-8 XOR")
    print("sha256 %s %s" % (sha256_file(src)[:16], src))
    print("sha256 %s %s" % (sha256_file(dst)[:16], dst))


if __name__ == "__main__":
    main()
