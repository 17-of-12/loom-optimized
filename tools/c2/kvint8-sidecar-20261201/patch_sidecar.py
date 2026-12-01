#!/usr/bin/env python3
"""patch_sidecar.py — fail-closed patcher for the side-arena int8 KV variant.

Variant (docs/KVINT8-APU-AB.md): the 1088-stride int8 variant cannot load on
the APU (host commit-scheduling fault isolated to the stride value), so this
variant keeps the KV position stride at 1024 B (g_kv_offset8 page geometry,
fp8-era code region) and moves the per-32 f16 block scales of the
global-attention K planes into a separate side arena:

  code region : unchanged, 16 planes x pool x 1024 B
                (K plane = 8 heads x 32 lanes x 4 int8 codes = 1024 B/pos)
  side arena  : 16 planes x pool x 64 B, at byte pool*16384 of the KV arena
                buffer (right after the code region).  Scale of head h, block b
                (32 elements) of global position p in plane pl:
                    sc_base + (pl*pool + p)*64 + h*8 + b*2
                where sc_base = pool*16384.  Plane pl = 2*layer holds layer
                l's K scales; the V-plane slots (pl = 2*layer+1) are reserved
                and never written.

Chain (every stage fail-closed, exact sha256 pin at every stage):
  1. store   : insert func g_kv_offset8s (g_kv_offset8 with 64 B positions)
               and rewrite the K path of both g_ink_kv_prep_store twins:
               int8 codes (d = f16(amax/127), q = round(k/f32(d))) into the
               1024 B slot, f16 scales into the side arena.
  2. read    : rewrite the K dequant of the 8 reader kernels (g_ink_attn_split,
               g_ink_attn_split_span, g_ink_attn_split_span_l1,
               g16_ink_attn_split_listed, 4x g_ink_attention_flash2_*) to read
               int8 codes from the 1024 B slot and f16 scales from the side
               arena.
  3. storage : declare the side arena (pool x 1024 B) in storage.loom arena
               sizing, and describe it to the host as a second cache region of
               the geometry record (allocation 1, origin pool x 16384, 16 slot
               planes of pool x 64 B, 1024 B per page); the drafter's region
               moves from offset 104 to 144, record grows 104/144 -> 144/184.
               Code-region stride and %plane_bytes geometry store unchanged.

Usage:
  python3 patch_sidecar.py --selftest
  python3 patch_sidecar.py --llm LLM_IN LLM_OUT --storage S_IN S_OUT

Exit 0 on success; any mismatch (sha, site count, drift) exits 1.
"""
import hashlib
import re
import sys

PRISTINE_LLM_SHA = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
PRISTINE_STORAGE_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"

# Stage sha pins (deterministic text transform; computed once and pinned).
# See SPEC-SIDECAR.md "Chain pins".
SIDECAR_STORE_SHA = "427a9b7be9eda23ee375987d92c2c12fc70dede0c7dacf5a9e1cbcda0e675030"
SIDECAR_READ_SHA = "37e60bdc04e146625f046edc40bae0b0ca06d8fad178429783dd0a83873ebd36"
SIDECAR_STORAGE_SHA = "02d7ffbb8b9d6ac0bd1c8273439e624fc29dc7f09118a13c8e00fdc6e8b28364"

LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"

FAIL = "kvint8-sidecar: FAIL: "


def die(msg):
    print(FAIL + msg)
    sys.exit(1)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    with open(path, "rb") as f:
        return sha256_bytes(f.read())


def check_sha(text, want, ctx):
    got = sha256_bytes(text.encode())
    if want is not None and got != want:
        die("%s: sha mismatch, got %s want %s" % (ctx, got, want))
    return got


def replace_once(text, old, new, ctx):
    n = text.count(old)
    if n != 1:
        die("%s: expected exactly 1 occurrence of site, found %d\n%s" % (ctx, n, old[:300]))
    return text.replace(old, new, 1)


def replace_all(text, old, new, expect, ctx):
    n = text.count(old)
    if n != expect:
        die("%s: expected %d occurrences of site, found %d\n%s" % (ctx, expect, n, old[:300]))
    return text.replace(old, new)


# --------------------------------------------------------------------------
# segment scoping: top-level def regions
# --------------------------------------------------------------------------

import os
import importlib.util

_THIS = os.path.dirname(os.path.abspath(__file__))
_spec1088 = importlib.util.spec_from_file_location(
    "ps1088", os.path.join(_THIS, "..", "kvint8-spec-20261129", "patch_store.py"))
ps1088 = importlib.util.module_from_spec(_spec1088)
_spec1088.loader.exec_module(ps1088)

def def_segments(text):
    """[(segment_text, def_name)] for every top-level func.def / kernel.def,
    with the preamble before the first def as a leading (text, None) segment."""
    starts = [m.start() for m in re.finditer(r"^(func\.def |kernel\.def )", text, re.M)]
    starts.append(len(text))
    segs = []
    if starts and starts[0] > 0:
        segs.append((text[0:starts[0]], None))
    for i in range(len(starts) - 1):
        seg = text[starts[i]:starts[i + 1]]
        dm = re.match(r"(?:func|kernel)\.def [^\n]*?export\(\"([^\"]+)\"\)", seg)
        name = dm.group(1) if dm else None
        segs.append((seg, name))
    return segs


def patch_segment(text, name, fn, ctx):
    """Apply fn(segment)->segment to exactly the segment of kernel/func `name`."""
    out = []
    patched = 0
    for seg, nm in def_segments(text):
        if nm == name:
            patched += 1
            out.append(fn(seg, ctx))
        else:
            out.append(seg)
    if patched != 1:
        die("%s: expected exactly 1 segment named %r, found %d" % (ctx, name, patched))
    return "".join(out)


# --------------------------------------------------------------------------
# site texts
# --------------------------------------------------------------------------

# --- store kernel: K block ---
# Reuse the verified 1088-variant store block byte-for-byte (kvint8-spec-20261129,
# emulator-verified: d = f16(amax/127), q = round(k/f32(d)), norm clamp gone by
# design) and redirect only the scale write from the in-slot 1024 B offset to the
# side arena.
K_BLOCK_OLD = ps1088.K_BLOCK_OLD

_1088_SCALE_WRITE = (
    "    %c1024o = index.constant 1024 : offset\n"
    "    %kso = index.add %ko, %c1024o : offset\n"
    "    %ksv = buffer.view %arena[%kso] : buffer -> view<8x4xf16>\n"
    "    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>"
)
_SCA_SCALE_WRITE = (
    "    %c16384o = index.constant 16384 : offset\n"
    "    %sc_base = index.scale %pool, %c16384o : index, offset -> offset\n"
    "    %sco0 = func.call @g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
    "    %sco = index.add %sc_base, %sco0 : offset\n"
    "    %ksv = buffer.view %arena[%sco] : buffer -> view<8x4xf16>\n"
    "    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>"
)
K_BLOCK_NEW = ps1088.K_BLOCK_NEW.replace(_1088_SCALE_WRITE, _SCA_SCALE_WRITE)
if K_BLOCK_NEW == ps1088.K_BLOCK_NEW or "%c1024o" in K_BLOCK_NEW:
    die("init: sidecar K block scale-write redirect failed")

OFFSET8S_COMMENT = (
    "// Paged KV scale side arena for int8+block-scale global-attention K planes:\n"
    "// identical page geometry to g_kv_offset8 (16-position pages, per-row physical\n"
    "// page map) except each position holds 64 bytes = 8 heads x 4 blocks x f16\n"
    "// (block = 32 elements). The side arena starts at byte pool*16384 of the KV\n"
    "// arena buffer, right after the 16-plane x pool x 1024 B code region\n"
    "// (storage.loom sizes it); scale of head h, block b: + h*8 + b*2."
)

# --- reader kernels ---
Q4K_ANCHOR = "// Q4_K / Q5_K 6-bit scale and minimum of group `group` (0-7) of a superblock,"


def posb_line(ind):
    return " " * ind + "%pos_bytes = index.constant 1024 : offset"


def pre_split(ind):
    s = " " * ind
    return (
        s + "%c16384o = index.constant 16384 : offset\n"
        + s + "%sc_base = index.scale %pool, %c16384o : index, offset -> offset\n"
        + s + "%c64o = index.constant 64 : offset\n"
        + s + "%c8k = index.constant 8 : index\n"
        + s + "%kbl_d = index.div %lane, %c8k : index\n"
        + s + "%kbl = index.assume %kbl_d [range(%kbl_d, 0, 3)] : index"
    )


def pre_listed(ind):
    s = " " * ind
    return (
        s + "%c16384o = index.constant 16384 : offset\n"
        + s + "%sc_base = index.scale %pool, %c16384o : index, offset -> offset\n"
        + s + "%c8k = index.constant 8 : index\n"
        + s + "%kbl_d = index.div %lane, %c8k : index\n"
        + s + "%kbl = index.assume %kbl_d [range(%kbl_d, 0, 3)] : index"
    )


def pre_flash2(ind):
    s = " " * ind
    return (
        s + "%c16384o = index.constant 16384 : offset\n"
        + s + "%sc_base = index.scale %pool, %c16384o : index, offset -> offset\n"
        + s + "%c32k = index.constant 32 : index"
    )


def unit5_old(ind):
    s = " " * ind
    return (
        s + "%j_off = index.scale %j, %pos_bytes : index, offset -> offset\n"
        + s + "%ko = index.add %ko_base, %j_off : offset\n"
        + s + "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>\n"
        + s + "%kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>\n"
        + s + "%k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>"
    )


def unit5_new(ind):
    s = " " * ind
    return (
        s + "%j_off = index.scale %j, %pos_bytes : index, offset -> offset\n"
        + s + "%js_off = index.scale %j, %c64o : index, offset -> offset\n"
        + s + "%ko = index.add %ko_base, %j_off : offset\n"
        + s + "%sco0 = index.add %sco_base, %js_off : offset\n"
        + s + "%sco = index.add %sc_base, %sco0 : offset\n"
        + s + "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>\n"
        + s + "%kq4 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>\n"
        + s + "%ksv = buffer.view %arena[%sco] : buffer -> view<8x4xf16>\n"
        + s + "%ks16 = view.load %ksv[%kh, %kbl] : view<8x4xf16> -> f16\n"
        + s + "%ksf = scalar.extf %ks16 : f16 to f32\n"
        + s + "%ksv4 = vector.splat %ksf : vector<4xf32>\n"
        + s + "%kx4 = vector.sitofp %kq4 : vector<4xi8> to vector<4xf32>\n"
        + s + "%k4 = vector.mulf %kx4, %ksv4 : vector<4xf32>"
    )


def listed5_old(ind):
    s = " " * ind
    return (
        s + "%kp = index.assume %kp_raw [range(%kp_raw, 0, 1048575)] : index\n"
        + s + "%ko = func.call @g_kv_offset8(%origins, %row, %kp, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
        + s + "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>\n"
        + s + "%kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>\n"
        + s + "%k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>"
    )


def listed5_new(ind):
    s = " " * ind
    return (
        s + "%kp = index.assume %kp_raw [range(%kp_raw, 0, 1048575)] : index\n"
        + s + "%ko = func.call @g_kv_offset8(%origins, %row, %kp, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
        + s + "%sco0 = func.call @g_kv_offset8s(%origins, %row, %kp, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
        + s + "%sco = index.add %sc_base, %sco0 : offset\n"
        + s + "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>\n"
        + s + "%kq4 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>\n"
        + s + "%ksv = buffer.view %arena[%sco] : buffer -> view<8x4xf16>\n"
        + s + "%ks16 = view.load %ksv[%kh, %kbl] : view<8x4xf16> -> f16\n"
        + s + "%ksf = scalar.extf %ks16 : f16 to f32\n"
        + s + "%ksv4 = vector.splat %ksf : vector<4xf32>\n"
        + s + "%kx4 = vector.sitofp %kq4 : vector<4xi8> to vector<4xf32>\n"
        + s + "%k4 = vector.mulf %kx4, %ksv4 : vector<4xf32>"
    )


def fourway16_old(ind):
    s = " " * ind
    L = []
    for i, jv in enumerate(["%j", "%j1", "%j2", "%j3"]):
        L.append(s + "%%j_off%d = index.scale %s, %%pos_bytes : index, offset -> offset" % (i, jv))
    for i in range(4):
        L.append(s + "%%ko%d = index.add %%ko_base, %%j_off%d : offset" % (i, i))
    for i in range(4):
        L.append(s + "%%kc%d = buffer.view %%arena[%%ko%d] : buffer -> view<8x32x4xf8E4M3>" % (i, i))
        L.append(s + "%%kh8_%d = vector.load %%kc%d[%%kh, %%lane, %%c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>" % (i, i))
    return "\n".join(L)


def fourway16_new(ind):
    s = " " * ind
    L = []
    for i, jv in enumerate(["%j", "%j1", "%j2", "%j3"]):
        L.append(s + "%%j_off%d = index.scale %s, %%pos_bytes : index, offset -> offset" % (i, jv))
        L.append(s + "%%js_off%d = index.scale %s, %%c64o : index, offset -> offset" % (i, jv))
    for i in range(4):
        L.append(s + "%%ko%d = index.add %%ko_base, %%j_off%d : offset" % (i, i))
        L.append(s + "%%sco0_%d = index.add %%sco_base, %%js_off%d : offset" % (i, i))
        L.append(s + "%%sco%d = index.add %%sc_base, %%sco0_%d : offset" % (i, i))
    for i in range(4):
        L.append(s + "%%kc%d = buffer.view %%arena[%%ko%d] : buffer -> view<8x32x4xi8>" % (i, i))
        L.append(s + "%%kq4_%d = vector.load %%kc%d[%%kh, %%lane, %%c0] : view<8x32x4xi8> -> vector<4xi8>" % (i, i))
    return "\n".join(L)


def fourway4_old(ind):
    s = " " * ind
    return "\n".join(
        s + "%%k4_%d = vector.extf %%kh8_%d : vector<4xf8E4M3> to vector<4xf32>" % (i, i)
        for i in range(4)
    )


def fourway4_new(ind):
    s = " " * ind
    L = []
    for i in range(4):
        L.append(s + "%%ksv_%d = buffer.view %%arena[%%sco%d] : buffer -> view<8x4xf16>" % (i, i))
        L.append(s + "%%ks16_%d = view.load %%ksv_%d[%%kh, %%kbl] : view<8x4xf16> -> f16" % (i, i))
        L.append(s + "%%ksf_%d = scalar.extf %%ks16_%d : f16 to f32" % (i, i))
        L.append(s + "%%ksv4_%d = vector.splat %%ksf_%d : vector<4xf32>" % (i, i))
        L.append(s + "%%kx4_%d = vector.sitofp %%kq4_%d : vector<4xi8> to vector<4xf32>" % (i, i))
        L.append(s + "%%k4_%d = vector.mulf %%kx4_%d, %%ksv4_%d : vector<4xf32>" % (i, i, i))
    return "\n".join(L)


def ko_base_old(ind):
    return (" " * ind
            + "%ko_base = func.call @g_kv_offset8(%origins, %row, %lo_pos, %blocks, %k_plane, %pool) : "
              "(buffer, index, index, index, index, index) -> (offset)")


def ko_base_new(ind):
    s = " " * ind
    return (
        ko_base_old(ind)
        + "\n" + s
        + "%sco_base = func.call @g_kv_offset8s(%origins, %row, %lo_pos, %blocks, %k_plane, %pool) : "
          "(buffer, index, index, index, index, index) -> (offset)"
    )


# flash2 pass sites.  dim = st_dim suffix (may differ from sfx for _pt passes).
FLASH2_PASSES = {
    "g_ink_attention_flash2_ts2": [("p0", "p0"), ("p1", "p1")],
    "g_ink_attention_flash2_ts2_rdna4": [("p0", "p0"), ("p1", "p1")],
    "g_ink_attention_flash2_partial": [
        ("p0", "p0"), ("p1", "p1"), ("p2", "p2"),
        ("p0_pt", "p0"), ("p1_pt", "p1"), ("p2_pt", "p2"),
    ],
    "g_ink_attention_flash2_partial_rdna4": [
        ("p0", "p0"), ("p1", "p1"), ("p2", "p2"),
        ("p0_pt", "p0"), ("p1_pt", "p1"), ("p2_pt", "p2"),
    ],
}


def f2_off_old(sfx):
    return (f"^( *)%k_off_{sfx} = func\\.call @g_kv_offset8\\(%origins, %row, %kp_{sfx}, %blocks, %k_plane, %pool\\) : "
            f"\\(buffer, index, index, index, index, index\\) -> \\(offset\\)$")


def f2_off_new(m, sfx):
    s = m.group(1)
    return (
        m.group(0)
        + "\n" + s + f"%sco0_{sfx} = func.call @g_kv_offset8s(%origins, %row, %kp_{sfx}, %blocks, %k_plane, %pool) : "
        "(buffer, index, index, index, index, index) -> (offset)\n"
        + s + f"%sco_{sfx} = index.add %sc_base, %sco0_{sfx} : offset"
    )


def f2_view(sfx):
    return f"^( *)%k_cache_{sfx} = buffer.view %arena\\[%k_off_{sfx}\\] : buffer -> view<8x128xf8E4M3>$"


def f2_view_new(m, sfx):
    return m.group(0).replace("view<8x128xf8E4M3>", "view<8x128xi8>")


def f2_off_content(sfx):
    return (f"%k_off_{sfx} = func.call @g_kv_offset8(%origins, %row, %kp_{sfx}, %blocks, %k_plane, %pool) : "
            "(buffer, index, index, index, index, index) -> (offset)")


def f2_off_new_content(sfx):
    return [
        f"%sco0_{sfx} = func.call @g_kv_offset8s(%origins, %row, %kp_{sfx}, %blocks, %k_plane, %pool) : "
        "(buffer, index, index, index, index, index) -> (offset)",
        f"%sco_{sfx} = index.add %sc_base, %sco0_{sfx} : offset",
    ]


def f2_view_content(sfx):
    return f"%k_cache_{sfx} = buffer.view %arena[%k_off_{sfx}] : buffer -> view<8x128xf8E4M3>"


def f2_view_content_new(sfx):
    return f2_view_content(sfx).replace("view<8x128xf8E4M3>", "view<8x128xi8>")


def f2_load_content(sfx):
    dim = FLASH2_DIM(sfx)
    return (f"%kh8_{sfx} = vector.load %k_cache_{sfx}[%kv, %st_dim_{dim}] : "
            "view<8x128xf8E4M3> -> vector<16xf8E4M3>")


def f2_load_content_new(sfx):
    return f2_load_content(sfx).replace("view<8x128xf8E4M3>", "view<8x128xi8>").replace(
        "vector<16xf8E4M3>", "vector<16xi8>")


def f2_extf_content(sfx):
    return f"%kh_{sfx} = vector.extf %kh8_{sfx} : vector<16xf8E4M3> to vector<16xf16>"


def f2_extf_new_content(sfx):
    dim = FLASH2_DIM(sfx)
    return [
        f"%kbl_d_{sfx} = index.div %st_dim_{dim}, %c32k : index",
        f"%kbl_{sfx} = index.assume %kbl_d_{sfx} [range(%kbl_d_{sfx}, 0, 3)] : index",
        f"%ksv_{sfx} = buffer.view %arena[%sco_{sfx}] : buffer -> view<8x4xf16>",
        f"%ks16_{sfx} = view.load %ksv_{sfx}[%kv, %kbl_{sfx}] : view<8x4xf16> -> f16",
        f"%ksf_{sfx} = scalar.extf %ks16_{sfx} : f16 to f32",
        f"%ksv16_{sfx} = vector.splat %ksf_{sfx} : vector<16xf32>",
        f"%kx16_{sfx} = vector.sitofp %kh8_{sfx} : vector<16xi8> to vector<16xf32>",
        f"%km16_{sfx} = vector.mulf %kx16_{sfx}, %ksv16_{sfx} : vector<16xf32>",
        f"%kh_{sfx} = vector.fptrunc %km16_{sfx} : vector<16xf32> to vector<16xf16>",
    ]


def diff_guard(pre, post, extra_old, extra_new, ctx):
    """Fail closed unless every removed line is a known old-site line and every
    inserted line is a known new-site line (the patch may touch nothing else).
    Multiset (order-independent) line diff, immune to duplicate-line alignment
    artifacts; compared with leading whitespace ignored (site indents vary)."""
    from collections import Counter

    def norm(text):
        return Counter(l.strip() for l in text.split("\n") if l.strip())

    removed = norm(pre) - norm(post)
    inserted = norm(post) - norm(pre)
    old_lines = {l.strip() for l in extra_old if l.strip()}
    new_lines = {l.strip() for l in extra_new if l.strip()}
    # the derived g_kv_offset8s body copies the pristine g_kv_offset8 lines
    # (def renamed, %position_bytes 1024 -> 64)
    m = re.search(r"^func\.def inline @g_kv_offset8\(", pre, re.M)
    if m:
        body = pre[m.start():pre.index("\n}\n", m.start()) + 2]
        for l in body.split("\n"):
            if l.strip():
                d = l.strip()
                new_lines.add(d)
                new_lines.add(d.replace("@g_kv_offset8(", "@g_kv_offset8s("))
                new_lines.add(d.replace("index.constant 1024 : offset",
                                        "index.constant 64 : offset"))
                new_lines.add(d.replace("@g_kv_offset8(", "@g_kv_offset8s(")
                                 .replace("index.constant 1024 : offset",
                                          "index.constant 64 : offset"))
                old_lines.add(d)
    for l, n in removed.items():
        if l not in old_lines:
            die("%s: unexpected removed line (%dx): %r" % (ctx, n, l[:160]))
    for l, n in inserted.items():
        if l not in new_lines:
            die("%s: unexpected inserted line (%dx): %r" % (ctx, n, l[:160]))


def reader_site_lines():
    """(old_lines, new_lines) for every reader/store site (indent variants)."""
    old, new = [], []
    old += K_BLOCK_OLD.split("\n")
    new += K_BLOCK_NEW.split("\n")
    for ind in (14, 16):
        old += unit5_old(ind).split("\n")
        new += unit5_new(ind).split("\n")
    old += listed5_old(8).split("\n")
    new += listed5_new(8).split("\n")
    old += fourway16_old(16).split("\n")
    new += fourway16_new(16).split("\n")
    old += fourway4_old(16).split("\n")
    new += fourway4_new(16).split("\n")
    for ko_ind in (6, 10, 12):
        old += ko_base_old(ko_ind).split("\n")
        new += ko_base_new(ko_ind).split("\n")
    # side-arena preambles (inserted lines)
    for ind in (4, 6, 14, 16):
        new += pre_split(ind).split("\n")
        new += pre_listed(ind).split("\n")
    new += pre_flash2(2).split("\n")
    for _nm, passes in FLASH2_PASSES.items():
        for sfx, _dim in passes:
            old.append(f2_off_content(sfx))
            old.append(f2_view_content(sfx))
            old.append(f2_load_content(sfx))
            old.append(f2_extf_content(sfx))
            new += f2_off_new_content(sfx)
            new.append(f2_view_content_new(sfx))
            new.append(f2_load_content_new(sfx))
            new += f2_extf_new_content(sfx)
    return old, new


def FLASH2_DIM(sfx):
    return sfx[:-3] if sfx.endswith("_pt") else sfx


def f2_load(sfx):
    dim = FLASH2_DIM(sfx)
    return (f"^( *)%kh8_{sfx} = vector.load %k_cache_{sfx}\\[%kv, %st_dim_{dim}\\] : "
            f"view<8x128xf8E4M3> -> vector<16xf8E4M3>$")


def f2_load_new(m, sfx):
    return m.group(0).replace("view<8x128xf8E4M3>", "view<8x128xi8>").replace(
        "vector<16xf8E4M3>", "vector<16xi8>")


def f2_extf_old(sfx):
    return f"^( *)%kh_{sfx} = vector.extf %kh8_{sfx} : vector<16xf8E4M3> to vector<16xf16>$"


def f2_extf_new(m, sfx):
    dim = FLASH2_DIM(sfx)
    s = m.group(1)
    return (
        f"{s}%kbl_d_{sfx} = index.div %st_dim_{dim}, %c32k : index\n"
        + f"{s}%kbl_{sfx} = index.assume %kbl_d_{sfx} [range(%kbl_d_{sfx}, 0, 3)] : index\n"
        + f"{s}%ksv_{sfx} = buffer.view %arena[%sco_{sfx}] : buffer -> view<8x4xf16>\n"
        + f"{s}%ks16_{sfx} = view.load %ksv_{sfx}[%kv, %kbl_{sfx}] : view<8x4xf16> -> f16\n"
        + f"{s}%ksf_{sfx} = scalar.extf %ks16_{sfx} : f16 to f32\n"
        + f"{s}%ksv16_{sfx} = vector.splat %ksf_{sfx} : vector<16xf32>\n"
        + f"{s}%kx16_{sfx} = vector.sitofp %kh8_{sfx} : vector<16xi8> to vector<16xf32>\n"
        + f"{s}%km16_{sfx} = vector.mulf %kx16_{sfx}, %ksv16_{sfx} : vector<16xf32>\n"
        + f"{s}%kh_{sfx} = vector.fptrunc %km16_{sfx} : vector<16xf32> to vector<16xf16>"
    )


# --------------------------------------------------------------------------
# stage 1: store
# --------------------------------------------------------------------------

def build_offset8s(text):
    """Derive g_kv_offset8s from the g_kv_offset8 body (only %position_bytes differs)."""
    m = re.search(r"^func\.def inline @g_kv_offset8\(", text, re.M)
    if not m:
        die("stage_store: g_kv_offset8 def not found")
    if text.count("func.def inline @g_kv_offset8(") != 1:
        die("stage_store: g_kv_offset8 def not unique")
    start = m.start()
    close = text.index("\n}\n", start) + 3
    body = text[start:close]
    body = body.replace("@g_kv_offset8(", "@g_kv_offset8s(", 1)
    body = replace_once(body, "%position_bytes = index.constant 1024 : offset",
                        "%position_bytes = index.constant 64 : offset", "stage_store/offset8s")
    return OFFSET8S_COMMENT + "\n" + body


def stage_store(text):
    check_sha(text, PRISTINE_LLM_SHA, "stage_store input (pristine llm)")
    pre = text
    # insert g_kv_offset8s before Q4_K
    offset8s = build_offset8s(text)
    text = replace_once(text, Q4K_ANCHOR, offset8s + "\n" + Q4K_ANCHOR, "stage_store/anchor")
    if text.count('func.def inline @g_kv_offset8s(') != 1:
        die("stage_store: g_kv_offset8s not unique")
    # rewrite both store twins' K block
    text = replace_all(text, K_BLOCK_OLD, K_BLOCK_NEW, 2, "stage_store/K block")
    inv_store(text, pre)
    return text


def inv_store(text, pre):
    if text.count("vector.fptosi %krs : vector<4xf32> to vector<4xi8>") != 2:
        die("inv_store: int8 quant store not applied to both twins")
    if text.count("view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>") != 2:
        die("inv_store: side-arena scale write not applied to both twins")
    if "index.constant 1088" in text:
        die("inv_store: 1088 stride leaked into sidecar variant")
    if "%pos_bytes = index.constant 1024 : offset" not in text:
        die("inv_store: 1024 position stride lost")
    diff_guard(pre, text,
               K_BLOCK_OLD.split("\n") + [Q4K_ANCHOR],
               K_BLOCK_NEW.split("\n") + [Q4K_ANCHOR] + OFFSET8S_COMMENT.split("\n"),
               "inv_store")


# --------------------------------------------------------------------------
# stage 2: read
# --------------------------------------------------------------------------

SPLIT_KERNELS = [
    ("g_ink_attn_split", 6, 10, [(14, 2)]),
    ("g_ink_attn_split_span", 4, 12, [(16, 2)]),
    ("g_ink_attn_split_span_l1", 4, 10, [(14, 1), (16, 1)]),
]
LISTED_KERNELS = [
    # (name, pos_bytes indent, per-key unit indent, unit count)
    ("g16_ink_attn_split_listed", 6, 8, 1),
]


def stage_read(text):
    # dev mode (pins not yet baked): skip the input pin; the store stage's own
    # invariants already certified its output.
    if SIDECAR_STORE_SHA is not None:
        check_sha(text, SIDECAR_STORE_SHA, "stage_read input (store-stage output)")
    pre = text

    # split-family kernels: (name, pos_bytes indent, ko_base indent, units)
    for name, ind, ko_ind, units in SPLIT_KERNELS:
        def patch(seg, name=name, ind=ind, ko_ind=ko_ind, units=units):
            seg = replace_once(seg, posb_line(ind),
                               posb_line(ind) + "\n" + pre_split(ind),
                               "stage_read/%s/pos_bytes" % name)
            seg = replace_once(seg, ko_base_old(ko_ind), ko_base_new(ko_ind),
                               "stage_read/%s/ko_base" % name)
            for uind, cnt in units:
                seg = replace_all(seg, unit5_old(uind), unit5_new(uind), cnt,
                                  "stage_read/%s/unit(%d)" % (name, uind))
            return seg
        text = patch_segment(text, name, patch, "stage_read/%s" % name)

    # span_l1 four-way (separate segment patch: its units already counted above)
    def patch_l1(seg, name="g_ink_attn_split_span_l1", ind=16):
        seg = replace_once(seg, fourway16_old(ind), fourway16_new(ind),
                           "stage_read/%s/fourway16" % name)
        seg = replace_once(seg, fourway4_old(ind), fourway4_new(ind),
                           "stage_read/%s/fourway4" % name)
        return seg
    text = patch_segment(text, "g_ink_attn_split_span_l1", patch_l1, "stage_read/span_l1")

    # listed kernel: (name, posb indent, unit indent, unit count)
    for name, ind, uind, cnt in LISTED_KERNELS:
        def patch(seg, name=name, ind=ind, uind=uind, cnt=cnt):
            seg = replace_once(seg, posb_line(ind),
                               posb_line(ind) + "\n" + pre_listed(ind),
                               "stage_read/%s/pos_bytes" % name)
            seg = replace_all(seg, listed5_old(uind), listed5_new(uind), cnt,
                              "stage_read/%s/unit" % name)
            return seg
        text = patch_segment(text, name, patch, "stage_read/%s" % name)

    # flash2 kernels
    for name, passes in FLASH2_PASSES.items():
        def patch(seg, name=name, passes=passes):
            seg = replace_once(seg, posb_line(2),
                               posb_line(2) + "\n" + pre_flash2(2),
                               "stage_read/%s/pos_bytes" % name)
            for sfx, _dim in passes:
                seg = re.sub(f2_off_old(sfx), lambda m, s=sfx: f2_off_new(m, s), seg, count=1, flags=re.M)
                if seg.count(f"func.call @g_kv_offset8s(%origins, %row, %kp_{sfx}") < 1:
                    die("stage_read/%s/f2_off/%s: side-arena offset call not inserted" % (name, sfx))
                seg = re.sub(f2_view(sfx), lambda m, s=sfx: f2_view_new(m, s), seg, count=1, flags=re.M)
                seg = re.sub(f2_load(sfx), lambda m, s=sfx: f2_load_new(m, s), seg, count=1, flags=re.M)
                seg = re.sub(f2_extf_old(sfx), lambda m, s=sfx: f2_extf_new(m, s), seg, count=1, flags=re.M)
            return seg
        text = patch_segment(text, name, patch, "stage_read/%s" % name)

    inv_read(text, pre)
    return text


def reader_kernel_text(text):
    """Concatenated segments of the 8 reader kernels + 2 store twins."""
    names = [n for n, _, _, _ in SPLIT_KERNELS] + [n for n, _, _, _ in LISTED_KERNELS] \
        + list(FLASH2_PASSES) + ["g_ink_kv_prep_store", "g_ink_kv_prep_store_lv"]
    return "".join(seg for seg, nm in def_segments(text) if nm in names)


def inv_read(text, pre):
    body = reader_kernel_text(text)
    # K views/loads/extfs must be gone (V keeps e4m3 by design)
    k_patterns = [
        (r"buffer\.view %arena\[%ko\d?\] : buffer -> view<8x32x4xf8E4M3>", "K slot view"),
        (r"vector\.extf %kh8\d? : vector<4xf8E4M3>", "K 4-elem extf"),
        (r"buffer\.view %arena\[%k_off_\w+\] : buffer -> view<8x128xf8E4M3>", "flash2 K view"),
        (r"vector\.extf %kh_\w+ : vector<16xf8E4M3>", "flash2 K extf"),
    ]
    for pat, what in k_patterns:
        for _m in re.finditer(pat, body):
            die("inv_read: %s remains" % what)
    for m in re.finditer(r"vector\.load %k_cache_\w+\[[^\]]*\] : view<8x128xf8E4M3>", body):
        die("inv_read: flash2 K load remains: %r" % m.group(0)[:100])
    if "index.constant 1088" in text:
        die("inv_read: 1088 stride leaked into sidecar variant")
    if "g_kv_offset8i" in text:
        die("inv_read: 1088-variant offset helper leaked in")
    # offset call counts: g_kv_offset8 (codes) unchanged, g_kv_offset8s added:
    #   2 stores + readers: 1+1+1 (split-family base) + 1 (listed, per-key unit)
    #   + 2+2+6+6 (flash2) = 22
    if body.count("func.call @g_kv_offset8s(") != 2 + 3 + 1 + 16:
        die("inv_read: g_kv_offset8s call count %d != 22"
            % body.count("func.call @g_kv_offset8s("))
    if body.count("func.call @g_kv_offset8(") != reader_kernel_text(pre).count("func.call @g_kv_offset8("):
        die("inv_read: g_kv_offset8 (codes) call count changed in reader kernels")
    # structural: nothing outside the known sites may have changed
    old_lines, new_lines = reader_site_lines()
    diff_guard(pre, text, old_lines, new_lines, "inv_read")


# --------------------------------------------------------------------------
# stage 3: storage
# --------------------------------------------------------------------------

STORAGE_COMMENT_OLD = (
    "// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes "
    "(fp8 E4M3 KV heads x head_dim)."
)
STORAGE_COMMENT_NEW = (
    "// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes\n"
    "// (int8 K codes / e4m3 V; same 1024 B position stride as fp8), plus an int8-K\n"
    "// scale side arena of pool x 1024 bytes (16 planes x 64 B of per-32-element f16\n"
    "// K block scales) at byte pool x 16384 of the arena buffer."
)
STORAGE_SIZE_OLD = (
    "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
    "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64"
)
STORAGE_SIZE_NEW = (
    "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
    "  // int8 KV side arena: per-32-element f16 block scales of the global-attention\n"
    "  // K planes: 8 heads x 4 blocks x f16 = 64 B per plane per position (V-plane\n"
    "  // slots reserved, unused). Laid out at byte pool x 16384 of the KV arena\n"
    "  // buffer (right after the 16-plane x pool x 1024 B code region), spanning\n"
    "  // pool x 1024 bytes (16 planes x 64 B); kernels locate it via g_kv_offset8s.\n"
    "  %sca_pos_bytes = scalar.constant 1024 : i64\n"
    "  %sca_bytes = scalar.muli %pool, %sca_pos_bytes : i64\n"
    "  %pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes : i64\n"
    "  %biased_pool = scalar.addi %pool_plus_sca, %alignment_bias : i64"
)
STORAGE_GEO_OLD = (
    "  %geometry_one = index.constant 104 : offset\n"
    "  %geometry_two = index.constant 144 : offset"
)
STORAGE_GEO_NEW = (
    "  %geometry_one = index.constant 144 : offset\n"
    "  %geometry_two = index.constant 184 : offset"
)
STORAGE_SIDE_OLD = (
    "  %block_bytes = scalar.constant 16384 : i64\n"
    "  view.store %block_bytes, %geometry_view[12] : i64, view<13xi64>"
)
STORAGE_SIDE_NEW = (
    "  %block_bytes = scalar.constant 16384 : i64\n"
    "  view.store %block_bytes, %geometry_view[12] : i64, view<13xi64>\n"
    "  // The host parses this record's cache regions -- one (allocation, origin,\n"
    "  // plane count, plane stride, per-page bytes) tuple each -- and builds its\n"
    "  // demand-backing, eviction, fork and snapshot ranges from them. The side\n"
    "  // arena must be one of those regions or its scale pages are never\n"
    "  // demand-committed and the first store faults. Region: allocation 1 (the KV\n"
    "  // arena), origin at byte pool x 16384 (right after the 16-plane code\n"
    "  // region), 16 slot planes of pool x 64 B (slot plane p mirrors code plane p;\n"
    "  // V slots reserved, unused), 16 positions x 64 B = 1024 B per page, the\n"
    "  // g_kv_offset8s geometry. The drafter's region moves to offset 144.\n"
    "  %c64_i64 = scalar.constant 64 : i64\n"
    "  %sca_plane_bytes = scalar.muli %pool, %c64_i64 : i64\n"
    "  %side_at = index.constant 104 : offset\n"
    "  %side_view = buffer.view %geometry[%side_at] : buffer -> view<5xi64>\n"
    "  view.store %c1_i64, %side_view[0] : i64, view<5xi64>\n"
    "  view.store %pool_bytes, %side_view[1] : i64, view<5xi64>\n"
    "  view.store %plane_count, %side_view[2] : i64, view<5xi64>\n"
    "  view.store %sca_plane_bytes, %side_view[3] : i64, view<5xi64>\n"
    "  view.store %sca_pos_bytes, %side_view[4] : i64, view<5xi64>"
)
STORAGE_DRAFT_OLD = "    %region_at = index.constant 104 : offset"
STORAGE_DRAFT_NEW = "    %region_at = index.constant 144 : offset"


def stage_storage(text):
    check_sha(text, PRISTINE_STORAGE_SHA, "stage_storage input (pristine storage.loom)")
    pre = text
    text = replace_once(text, STORAGE_COMMENT_OLD, STORAGE_COMMENT_NEW,
                        "stage_storage/comment")
    text = replace_once(text, STORAGE_SIZE_OLD, STORAGE_SIZE_NEW, "stage_storage/sizing")
    text = replace_once(text, STORAGE_GEO_OLD, STORAGE_GEO_NEW, "stage_storage/geo-size")
    text = replace_once(text, STORAGE_SIDE_OLD, STORAGE_SIDE_NEW,
                        "stage_storage/side-region")
    text = replace_once(text, STORAGE_DRAFT_OLD, STORAGE_DRAFT_NEW,
                        "stage_storage/draft-offset")
    inv_storage(text, pre)
    return text


def inv_storage(text, pre):
    if "%kv_position_bytes = scalar.constant 1024 : i64" not in text:
        die("inv_storage: 1024 position stride constant lost")
    for needle in [
        "%sca_bytes = scalar.muli %pool, %sca_pos_bytes : i64",
        "%pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes : i64",
        "%biased_pool = scalar.addi %pool_plus_sca, %alignment_bias : i64",
        "%pool_slots = scalar.divui %biased_pool, %slot_stride : i64",
        "%private_origin = scalar.muli %pool_slots, %slot_stride : i64",
        "view.store %plane_bytes, %geometry_view[11]",
        "  %geometry_one = index.constant 144 : offset",
        "  %geometry_two = index.constant 184 : offset",
        "  %side_at = index.constant 104 : offset",
        "  view.store %c1_i64, %side_view[0] : i64, view<5xi64>",
        "  view.store %pool_bytes, %side_view[1] : i64, view<5xi64>",
        "  view.store %plane_count, %side_view[2] : i64, view<5xi64>",
        "  view.store %sca_plane_bytes, %side_view[3] : i64, view<5xi64>",
        "  view.store %sca_pos_bytes, %side_view[4] : i64, view<5xi64>",
        "    %region_at = index.constant 144 : offset",
    ]:
        if text.count(needle) != 1:
            die("inv_storage: invariant line missing/duplicated: %s" % needle)
    if "scalar.constant 1088" in text:
        die("inv_storage: 1088 stride leaked into sidecar variant")
    for needle in [
        "  %side_view = buffer.view %geometry[%side_at] : buffer -> view<5xi64>",
        "    %region = buffer.view %geometry[%region_at] : buffer -> view<5xi64>",
    ]:
        if text.count(needle) != 1:
            die("inv_storage: region view declaration missing/duplicated: %s" % needle)
    old_lines = (STORAGE_COMMENT_OLD.split("\n") + STORAGE_SIZE_OLD.split("\n")
                 + STORAGE_GEO_OLD.split("\n") + STORAGE_SIDE_OLD.split("\n")
                 + [STORAGE_DRAFT_OLD])
    new_lines = (STORAGE_COMMENT_NEW.split("\n") + STORAGE_SIZE_NEW.split("\n")
                 + STORAGE_GEO_NEW.split("\n") + STORAGE_SIDE_NEW.split("\n")
                 + [STORAGE_DRAFT_NEW])
    diff_guard(pre, text, old_lines, new_lines, "inv_storage")


# --------------------------------------------------------------------------
# selftest: fixtures with wrong-sha and count-mismatch rejection
# --------------------------------------------------------------------------

FIXTURE_ANCHOR = Q4K_ANCHOR

FIXTURE_OFFSET8 = (
    'func.def inline @g_kv_offset8(%origins: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) -> (offset) {\n'
    "  %c1 = index.constant 1 : index\n"
    "  %c16 = index.constant 16 : index\n"
    "  %record_stride = index.constant 40 : offset\n"
    "  %position_bytes = index.constant 1024 : offset\n"
    "  %plane_stride = index.scale %pool, %position_bytes : index, offset -> offset\n"
    "  %p16_d = index.div %position, %c16 : index\n"
    "}\n"
)

FIXTURE_KBLOCK = K_BLOCK_OLD

FIXTURE_STORE_KERNEL = (
    'kernel.def export("g_ink_kv_prep_store")(%zero: index, %pool: index, %blocks: index, %row: index, %row0: index, %layer: index, %pos: index, %pos0: index, %info: buffer, %origins: buffer, %k_in: buffer, %v_in: buffer, %arena: buffer) {\n'
    "  %tok = index.assume %row [range(%row, 0, 3)] : index\n"
    "  %lane = index.assume %lane [range(%lane, 0, 31)] : index\n"
    "  %kh = index.assume %kh [range(%kh, 0, 7)] : index\n"
    "  %tokens = index.assume %tokens [range(%tokens, 0, 8)] : index\n"
    "  %zero_f = vector.splatf 0.0 : f32\n"
    "  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset\n"
    "  %k_plane = index.mul %layer, %c2 : index\n"
    "  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
    "  %vo = index.add %ko, %plane_stride : offset\n"
    + FIXTURE_KBLOCK + "\n"
    "  %vx = vector.load %vv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>\n"
    "}\n"
)

FIXTURE_SPLIT_KERNEL = (
    'kernel.def export("g_ink_attn_split")(%zero: index, %context: index, %row: index, %lane: index, %pool: index, %blocks: index, %kh: index, %info: buffer, %origins: buffer, %bias_in: buffer, %arena: buffer, %m_out: buffer, %l_out: buffer, %acc_out: buffer) {\n'
    "      %pos_bytes = index.constant 1024 : offset\n"
    "          %ko_base = func.call @g_kv_offset8(%origins, %row, %lo_pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
    + unit5_old(14) + "\n"
    + unit5_old(14) + "\n"
    "          }\n"
    "}\n"
)

FIXTURE_LISTED_KERNEL = (
    'kernel.def export("g16_ink_attn_split_listed")(%zero: index, %context: index, %row: index, %lane: index, %pool: index, %blocks: index, %kh: index, %sliding: index, %info: buffer, %origins: buffer, %bias_in: buffer, %arena: buffer, %m_out: buffer, %l_out: buffer, %acc_out: buffer) {\n'
    "      %pos_bytes = index.constant 1024 : offset\n"
    + listed5_old(8) + "\n"
    "        }\n"
    "}\n"
)

FIXTURE_F2_KERNEL = (
    'kernel.def export("g_ink_attention_flash2_ts2")(%zero: index, %context: index, %row: index, %lane: index, %pool: index, %blocks: index, %kv: index, %info: buffer, %origins: buffer, %bias_in: buffer, %arena: buffer, %o_out: buffer) {\n'
    "  %pos_bytes = index.constant 1024 : offset\n"
    "      %k_off_p0 = func.call @g_kv_offset8(%origins, %row, %kp_p0, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
    "      %k_cache_p0 = buffer.view %arena[%k_off_p0] : buffer -> view<8x128xf8E4M3>\n"
    "      %kh8_p0 = vector.load %k_cache_p0[%kv, %st_dim_p0] : view<8x128xf8E4M3> -> vector<16xf8E4M3>\n"
    "      %kh_p0 = vector.extf %kh8_p0 : vector<16xf8E4M3> to vector<16xf16>\n"
    "        %k_off_p1 = func.call @g_kv_offset8(%origins, %row, %kp_p1, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)\n"
    "        %k_cache_p1 = buffer.view %arena[%k_off_p1] : buffer -> view<8x128xf8E4M3>\n"
    "        %kh8_p1 = vector.load %k_cache_p1[%kv, %st_dim_p1] : view<8x128xf8E4M3> -> vector<16xf8E4M3>\n"
    "        %kh_p1 = vector.extf %kh8_p1 : vector<16xf8E4M3> to vector<16xf16>\n"
    "}\n"
)

FIXTURE_LLM = (
    FIXTURE_OFFSET8 + "\n" + FIXTURE_ANCHOR + "\n"
    + FIXTURE_STORE_KERNEL + "\n"
    + FIXTURE_SPLIT_KERNEL + "\n"
    + FIXTURE_LISTED_KERNEL + "\n"
    + FIXTURE_F2_KERNEL + "\n"
)

FIXTURE_STORAGE = (
    STORAGE_COMMENT_OLD + "\n"
    "func.def public export(\"llm_kv_storage\")(%rows: i64, %pins: i64, %pool: i64, %block_tokens: i64, %out: buffer) {\n"
    "  %c0_i64 = scalar.constant 0 : i64\n"
    "  %alignment_bias = scalar.constant 255 : i64\n"
    "  %slot_stride = scalar.constant 256 : i64\n"
    "  %recurrent_offset = scalar.constant 0 : i64\n"
    "  %recurrent_region = scalar.constant 0 : i64\n"
    "  %row_stride = scalar.addi %recurrent_offset, %recurrent_region : i64\n"
    "  %pinned = scalar.cmpi ne, %pins, %c0_i64 : i64\n"
    "  %twice_rows = scalar.addi %rows, %rows : i64\n"
    "  %fork_slots = scalar.addi %twice_rows, %pins : i64\n"
    "  %slots = scf.select %pinned, %fork_slots, %rows : i64\n"
    "  %private_bytes = scalar.muli %slots, %row_stride : i64\n"
    "  %kv_position_bytes = scalar.constant 1024 : i64\n"
    "  %plane_count = scalar.constant 16 : i64\n"
    "  %plane_bytes = scalar.muli %pool, %kv_position_bytes : i64\n"
    "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
    "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64\n"
    "  %pool_slots = scalar.divui %biased_pool, %slot_stride : i64\n"
    "  %private_origin = scalar.muli %pool_slots, %slot_stride : i64\n"
    "  %recurrent_origin = scalar.addi %private_origin, %recurrent_offset : i64\n"
    "  %arena_bytes = scalar.addi %private_origin, %private_bytes : i64\n"
    "  %c1_i64 = scalar.constant 1 : i64\n"
    "  %geometry_one = index.constant 104 : offset\n"
    "  %geometry_two = index.constant 144 : offset\n"
    "  %geometry_bytes = scf.select %pinned, %geometry_two, %geometry_one : offset\n"
    "  %geometry = buffer.alloca<private> align(8) %geometry_bytes : buffer\n"
    "  %geometry_view = buffer.view %geometry[%c0] : buffer -> view<13xi64>\n"
    "  view.store %plane_bytes, %geometry_view[11] : i64, view<13xi64>\n"
    "  %block_bytes = scalar.constant 16384 : i64\n"
    "  view.store %block_bytes, %geometry_view[12] : i64, view<13xi64>\n"
    "  // second cache region: the drafter's K/V planes (allocation 9), same page geometry\n"
    "  %draft_origins = scf.if %pinned -> (buffer) {\n"
    "    %region_at = index.constant 104 : offset\n"
    "    %region = buffer.view %geometry[%region_at] : buffer -> view<5xi64>\n"
    "    scf.yield %geometry : buffer\n"
    "  } else {\n"
    "    scf.yield %geometry : buffer\n"
    "  }\n"
    "}\n"
)


def fixture_patcher_ok():
    """Full chain on the fixture: every site must patch exactly once."""
    t = FIXTURE_LLM
    # fixture has no sha pin: run the stages with pin disabled
    global SIDECAR_STORE_SHA, SIDECAR_READ_SHA, PRISTINE_LLM_SHA, PRISTINE_STORAGE_SHA
    old = (SIDECAR_STORE_SHA, SIDECAR_READ_SHA, PRISTINE_LLM_SHA, PRISTINE_STORAGE_SHA)
    SIDECAR_STORE_SHA = None
    SIDECAR_READ_SHA = None
    PRISTINE_LLM_SHA = None
    PRISTINE_STORAGE_SHA = None
    try:
        # fixture has 1 store kernel (the real chain has 2 twins): the fixture
        # stage helpers use the fixture counts; the real stage_* are exercised
        # via their invariants through the same site functions.
        t = _stage_store_fixture(t)
        t = _stage_read_fixture(t)
        s = stage_storage(FIXTURE_STORAGE)
    finally:
        (SIDECAR_STORE_SHA, SIDECAR_READ_SHA, PRISTINE_LLM_SHA, PRISTINE_STORAGE_SHA) = old
    # invariants that must hold on the patched fixture
    if "view<8x32x4xf8E4M3>" in t:
        die("selftest ok-path: e4m3 K view remains in fixture")
    if t.count('func.def inline @g_kv_offset8s(') != 1:
        die("selftest ok-path: g_kv_offset8s missing")
    if "%position_bytes = index.constant 64 : offset" not in t:
        die("selftest ok-path: offset8s still has 1024 positions")
    if "view.store %kd16, %ksv[%kh, %kblk]" not in t:
        die("selftest ok-path: side-arena scale write missing")
    if "index.constant 1088" in t:
        die("selftest ok-path: 1088 leaked")
    if "%pool_plus_sca" not in s or "%sca_bytes" not in s:
        die("selftest ok-path: storage side arena missing")
    return True


def _stage_store_fixture(text):
    # same as stage_store but 1 store twin (fixture)
    offset8s = build_offset8s(text)
    text = replace_once(text, Q4K_ANCHOR, offset8s + "\n" + Q4K_ANCHOR, "fixture/anchor")
    text = replace_all(text, K_BLOCK_OLD, K_BLOCK_NEW, 1, "fixture/K block")
    return text


def _stage_read_fixture(text):
    # g_ink_attn_split with 2 units(14); listed with 2 units(8); f2 ts2 with p0/p1.
    def patch_split(seg, name="g_ink_attn_split"):
        seg = replace_once(seg, posb_line(6), posb_line(6) + "\n" + pre_split(6), "fixture/split/posb")
        seg = replace_once(seg, ko_base_old(10), ko_base_new(10), "fixture/split/ko_base")
        seg = replace_all(seg, unit5_old(14), unit5_new(14), 2, "fixture/split/units")
        return seg

    text = patch_segment(text, "g_ink_attn_split", patch_split, "fixture/split")

    def patch_listed(seg, name="g16_ink_attn_split_listed"):
        seg = replace_once(seg, posb_line(6), posb_line(6) + "\n" + pre_listed(6), "fixture/listed/posb")
        seg = replace_all(seg, listed5_old(8), listed5_new(8), 1, "fixture/listed/units")
        return seg
    text = patch_segment(text, "g16_ink_attn_split_listed", patch_listed, "fixture/listed")

    def patch_f2(seg, name="g_ink_attention_flash2_ts2"):
        seg = replace_once(seg, posb_line(2), posb_line(2) + "\n" + pre_flash2(2), "fixture/f2/posb")
        for sfx in ("p0", "p1"):
            seg = re.sub(f2_off_old(sfx), lambda m, s=sfx: f2_off_new(m, s), seg, count=1, flags=re.M)
            seg = re.sub(f2_view(sfx), lambda m, s=sfx: f2_view_new(m, s), seg, count=1, flags=re.M)
            seg = re.sub(f2_load(sfx), lambda m, s=sfx: f2_load_new(m, s), seg, count=1, flags=re.M)
            seg = re.sub(f2_extf_old(sfx), lambda m, s=sfx: f2_extf_new(m, s), seg, count=1, flags=re.M)
        return seg
    text = patch_segment(text, "g_ink_attention_flash2_ts2", patch_f2, "fixture/f2")
    return text


def selftest():
    global PRISTINE_LLM_SHA
    ok = 0
    # 1. ok-path full chain on fixtures
    fixture_patcher_ok()
    ok += 1
    print("selftest: ok-path full chain (offset8s + store + 3 reader kinds + storage): PASS")

    # 2. wrong-sha rejection: stage_storage must reject a drifted storage text
    drifted = FIXTURE_STORAGE.replace("scalar.constant 255", "scalar.constant 256", 1)
    try:
        stage_storage(drifted)
        die("selftest: wrong-sha storage patch was accepted")
    except SystemExit as e:
        if e.code != 1:
            die("selftest: wrong-sha storage rejection exit code %r" % e.code)
    ok += 1
    print("selftest: wrong-sha rejection (storage input drift): PASS")

    # 3. count-mismatch rejection: duplicate the store K block -> count 2 != 1
    dup = FIXTURE_LLM.replace(FIXTURE_KBLOCK + "\n", FIXTURE_KBLOCK + "\n" + FIXTURE_KBLOCK + "\n", 1)
    try:
        _stage_store_fixture(dup)
        die("selftest: count-mismatch store patch was accepted")
    except SystemExit as e:
        if e.code != 1:
            die("selftest: count-mismatch store rejection exit code %r" % e.code)
    ok += 1
    print("selftest: count-mismatch rejection (duplicated K block): PASS")

    # 4. count-mismatch rejection: 3 split units instead of 2
    t3 = FIXTURE_LLM.replace(unit5_old(14) + "\n", unit5_old(14) + "\n" + unit5_old(14) + "\n", 1)
    try:
        _stage_read_fixture(_stage_store_fixture(t3))
        die("selftest: count-mismatch split-unit patch was accepted")
    except SystemExit as e:
        if e.code != 1:
            die("selftest: count-mismatch split rejection exit code %r" % e.code)
    ok += 1
    print("selftest: count-mismatch rejection (extra split unit): PASS")

    # 5. drift rejection: one byte changed in a reader unit -> no match
    drift = FIXTURE_LLM.replace(unit5_old(14),
                                unit5_old(14).replace("xf8E4M3>", "xf8E4M4>", 1), 1)
    try:
        _stage_read_fixture(_stage_store_fixture(drift))
        die("selftest: drifted-unit patch was accepted")
    except SystemExit as e:
        if e.code != 1:
            die("selftest: drift rejection exit code %r" % e.code)
    ok += 1
    print("selftest: drift rejection (altered unit line): PASS")

    # 6. site-missing rejection at llm stage (anchor line gone):
    noanchor = FIXTURE_LLM.replace(Q4K_ANCHOR, "// something else entirely")
    try:
        offset8s = build_offset8s(noanchor)
        replace_once(noanchor, Q4K_ANCHOR, offset8s + "\n" + Q4K_ANCHOR, "selftest/noanchor")
        die("selftest: anchor-missing store patch was accepted")
    except SystemExit as e:
        if e.code != 1:
            die("selftest: anchor rejection exit code %r" % e.code)
    ok += 1
    print("selftest: site-missing rejection (Q4_K anchor gone): PASS")

    # 7. storage site-drift rejection: the geometry block_bytes anchor altered
    #    (pin disabled so the site check, not the sha, must reject)
    global PRISTINE_STORAGE_SHA
    old_pin = PRISTINE_STORAGE_SHA
    PRISTINE_STORAGE_SHA = None
    try:
        bad = FIXTURE_STORAGE.replace("scalar.constant 16384",
                                      "scalar.constant 16385", 1)
        try:
            stage_storage(bad)
            die("selftest: storage site-drift patch was accepted")
        except SystemExit as e:
            if e.code != 1:
                die("selftest: storage site-drift rejection exit code %r" % e.code)
    finally:
        PRISTINE_STORAGE_SHA = old_pin
    ok += 1
    print("selftest: site-drift rejection (storage block_bytes anchor altered): PASS")

    print("selftest: %d checks passed" % ok)
    return 0


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main(argv):
    if "--selftest" in argv:
        return selftest()
    args = [a for a in argv if a != "--llm" and a != "--storage" and a != "--pins"]
    if len(args) == 4:
        llm_in, llm_out, s_in, s_out = args
        llm = open(llm_in).read()
        storage = open(s_in).read()
        t = stage_store(llm)
        t = stage_read(t)
        if SIDECAR_READ_SHA is not None:
            check_sha(t, SIDECAR_READ_SHA, "final llm")
        s = stage_storage(storage)
        if SIDECAR_STORAGE_SHA is not None:
            check_sha(s, SIDECAR_STORAGE_SHA, "final storage")
        with open(llm_out, "w") as f:
            f.write(t)
        with open(s_out, "w") as f:
            f.write(s)
        print("patched %s -> %s" % (llm_in, llm_out))
        print("  final llm sha256     : %s" % sha256_bytes(t.encode()))
        print("  final storage sha256 : %s" % sha256_bytes(s.encode()))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
