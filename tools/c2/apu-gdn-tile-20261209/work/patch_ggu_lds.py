#!/usr/bin/env python3
"""Patch the LDS tile width of g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i in an
APU llm.loom: the 72-f16-wide stage tiles (128x72 x_stage, 64x72 w_stage/w2_stage,
+8-f16/row padding = 4,096 B) become W-f16-wide.

The padding columns are never read or written (stores cover cols 0-63, loads read
cols fk..fk+15 with fk <= 48), so this is an addressing-only change: the same
values live at different LDS offsets. See PREDICTION.md in the task directory for
the bank-conflict and occupancy predictions this variant tests.

Scope: ONLY the m128i kernel (llm.loom:4911-5477 of program c8ab834b...). The
s64i sibling at 5478+ carries its own copies of the same constants and is never
touched; the post-conditions prove it.

Fail-closed: boundary lines must carry the expected defs; every replacement count
must equal the expected count exactly; anything else raises and writes nothing.

Usage: patch_ggu_lds.py <in.loom> <out.loom> <W:64|68>
"""
import hashlib
import sys

DEF_LINE = 4911          # 1-indexed: kernel.def export("..._m128i")
END_LINE = 5477          # 1-indexed inclusive: closing brace of the kernel
S64I_LINE = 5478         # 1-indexed: kernel.def export("..._s64i") (boundary guard)

WIDTHS = {"64": (16384, 8192), "68": (17408, 8704)}   # W -> (x_bytes, w_bytes)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    src, dst, w = sys.argv[1], sys.argv[2], sys.argv[3]
    if w not in WIDTHS:
        raise SystemExit("unknown width %r (want 64 or 68)" % w)
    xb, wb = WIDTHS[w]
    lines = open(src).read().split("\n")

    # ---- boundary guards (fail closed on any drift) ----
    assert 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i")' in lines[DEF_LINE - 1], "DEF_LINE"
    assert 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i")' in lines[S64I_LINE - 1], "S64I_LINE"
    body = lines[DEF_LINE - 1:END_LINE]
    assert len(body) == END_LINE - DEF_LINE + 1, "BODY_LEN"

    joined = "\n".join(body)
    n = lambda s: joined.count(s)  # noqa: E731

    # ---- anchor assertions: exact expected counts ----
    assert n("index.constant 18432") == 1, "X_BYTES_COUNT %d" % n("index.constant 18432")
    assert n("index.constant 9216") == 1, "W_BYTES_COUNT %d" % n("index.constant 9216")
    assert n("view<128x72xf16>") == 10, "VIEW128_COUNT %d" % n("view<128x72xf16>")
    assert n("view<64x72xf16>") == 20, "VIEW64_COUNT %d" % n("view<64x72xf16>")
    assert n("72xf16") == 30, "VIEW_TOTAL %d" % n("72xf16")

    # ---- replacements ----
    body_txt = joined
    body_txt = body_txt.replace("%x_bytes = index.constant 18432",
                                "%%x_bytes = index.constant %d" % xb)
    body_txt = body_txt.replace("%w_bytes = index.constant 9216",
                                "%%w_bytes = index.constant %d" % wb)
    body_txt = body_txt.replace("view<128x72xf16>", "view<128x%sxf16>" % w)
    body_txt = body_txt.replace("view<64x72xf16>", "view<64x%sxf16>" % w)

    # ---- post-assertions ----
    assert "72xf16" not in body_txt, "LEFTOVER_72"
    assert body_txt.count("view<128x%sxf16>" % w) == 10, "POST_VIEW128"
    assert body_txt.count("view<64x%sxf16>" % w) == 20, "POST_VIEW64"
    assert ("index.constant %d" % xb) in body_txt and ("index.constant %d" % wb) in body_txt
    # geometry is self-consistent: bytes == rows * W * 2
    assert xb == 128 * int(w) * 2 and wb == 64 * int(w) * 2, "GEOM"
    new_body = body_txt.split("\n")
    assert len(new_body) == len(body), "LINE_COUNT_CHANGED"

    out = lines[:DEF_LINE - 1] + new_body + lines[END_LINE:]
    assert len(out) == len(lines), "FILE_LEN"
    with open(dst, "w") as f:
        f.write("\n".join(out))
    print("patched m128i tiles to W=%s (x_bytes=%d, w_bytes=%d)" % (w, xb, wb))
    print("sha256 %s %s" % (sha256_file(src)[:16], src))
    print("sha256 %s %s" % (sha256_file(dst)[:16], dst))


if __name__ == "__main__":
    main()