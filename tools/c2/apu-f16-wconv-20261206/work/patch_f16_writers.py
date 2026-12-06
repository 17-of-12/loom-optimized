#!/usr/bin/env python3
"""patch_f16_writers.py -- finish the f16 arena: convert the KV WRITERS.

Input:  the quarantined f16 variant  tools/c2/apu-f16-arena-20261206/work/ours_f16.llm
        (sha256 pinned below). It converted the two attention READERS (far, ts2-rdna3)
        to 2,048 B/plane while the remaining KV-pool kernels stayed fp8 at 1,024
        B/plane -- the layout split that faulted the GPU.
Output: ours_f16_wconv.llm -- every KV-pool kernel not yet converted (the 4 writers,
        the 4 decode readers, the 3 flash readers) at the f16 geometry the readers
        already use: @g_kv_offset (2,048 B/plane), f16 rows, LDS KV pages doubled
        (4,096 -> 8,192 B).

Trap 41, both numbers recorded: the fp8 fork's surface in the DEPLOYED program
(base.llm, sha 854354a3...) is 12 kernel definitions / 24 @g_kv_offset8 call sites;
this patcher's docstring count of 11 kernels / 22 sites is the VARIANT's residual --
the arena window pre-converted g_ink_attention_flash2_ts2 (rdna3, 2 sites), so the
variant carries 22 sites in 11 kernels. The converted program puts all 12 fork-surface
kernels at 2,048 B/plane (ts2-rdna3 keeps the arena window's conversion; the other 11
gain it here), plus the inline-addressed g_ink_attention_flash2_far (25210), which
the arena window had already converted.

The transform is the exact inverse of the fp8 fork (inkling/tools/gen_fp8.py):
every substitution is the fork's old<->new template pair run backwards, applied as
an indentation-tolerant, shape-verified block replacement with a counted expectation
inside a named kernel def. A miss, an extra hit, an unexpected shape, or an SSA
residue is a named error -- never a silent pass.

The e4m3 addresser: THIS patcher keeps the func.def @g_kv_offset8 definition (the
fork's structure -- only call sites go), but strip_orphan_addr.py then removes the
now-orphaned definition, because the gate attributes a definition's address
arithmetic to its address space whether or not anything calls it: a kept-but-orphaned
@g_kv_offset8 makes the gate report STRIDE_MISMATCH [1024, 2048] against the f16
storage, and the brief requires the gate to ACCEPT the converted variant. The
definition is preserved verbatim (e4m3_addr_def_preserved.txt, sha256
5523f9dbef1740036c1316313319abaa444c1c7edbbcab4db11883cc139ba1b9) and the pre-strip
intermediate kept (ours_f16_wconv_pre_strip.llm, sha256
5ba0f031e6a1a93571ffeef55cf6113faf8126eb219114f90f47dd5d282a866c). Re-running this
patcher restores the orphan; re-run strip_orphan_addr.py after it. The live e4m3 path
is untouched in the deployed package (base.llm / arm_bf.llm, sha 854354a3...).

Out of scope, evidence in REPORT.md: the SWA ring/cur writers and the state-commit
kernels (SWA/state regions via @g_gdn_slots, already f16/f32) and the drafter
g_dsp_kv_store_paged (draft-cache region, already 2,048 B/plane f16 via @g_kv_offset).
"""
import hashlib
import json
import re
import sys

IN = "/home/user/projects/loom-optimized/tools/c2/apu-f16-arena-20261206/work/ours_f16.llm"
IN_SHA = "8b470204886afd5f8513fb21015372a161f8d88427897eb696bd5b2ea27fb39b"
OUT = "/home/user/projects/loom-optimized/tools/c2/apu-f16-wconv-20261206/work/ours_f16_wconv.llm"

DEFRE = re.compile(r"^\s*(kernel\.def|func\.def)\b")
EXPRESS = re.compile(r'export\("([^"]+)"\)')
CALL8 = "func.call @g_kv_offset8("
CALL16 = "func.call @g_kv_offset("


def die(msg):
    sys.stderr.write("patch_f16_writers: REFUSE %s\n" % msg)
    sys.exit(1)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def def_spans(lines):
    """{name: (start_idx0, end_idx0_incl)} for every kernel.def/func.def with an
    export() name. The target(@rdnaN) trap: take the export name, never the @target."""
    spans, i = {}, 0
    while i < len(lines):
        if DEFRE.match(lines[i]):
            m = EXPRESS.search(lines[i])
            if m is None and "func.def" in lines[i]:
                m2 = re.search(r"func\.def\s+(?:inline\s+)?@(\w+)", lines[i])
                m = m2
            if m:
                name = m.group(1)
                j = i + 1
                while j < len(lines) and lines[j] != "}":
                    j += 1
                if j >= len(lines):
                    die("unterminated def %s at line %d" % (name, i + 1))
                if name not in spans:
                    spans[name] = (i, j)
                    i = j
        i += 1
    return spans


class Op:
    """One indentation-tolerant, shape-verified block substitution inside a kernel def.

    anchor: regex finding the block's first line; group I = indentation.
    shapes: list of (line_regexes, new_template). A hit is a window starting at an
            anchor match whose every line fullmatches the regexes. new lines carry
            @I@ for the indentation.
    """

    def __init__(self, tag, anchor, shape, new, count):
        self.tag, self.anchor, self.shape, self.new = tag, anchor, shape, new
        self.count = count

    def apply(self, body, name):
        hits = []
        n = len(self.shape)
        for i, line in enumerate(body):
            m = self.anchor.match(line)
            if not m or i + n > len(body):
                continue
            ind = m.group("I")
            if all(rx.fullmatch(body[i + k]) for k, rx in enumerate(self.shape)):
                hits.append((i, [t.replace("@I@", ind) for t in self.new]))
        if len(hits) != self.count:
            die("%s: op %r hit %d sites, expected %d" % (name, self.tag, len(hits), self.count))
        for i, newlines in reversed(hits):
            body[i:i + len(self.shape)] = newlines
        return len(hits)


def rx(s):
    return re.compile(s)


# ---------------------------------------------------------------------------
# substitution families (the fp8 fork's templates, inverted)
# ---------------------------------------------------------------------------
ANCHOR_VIEW_KO = rx(r"^(?P<I> +)%kc = buffer\.view %arena\[%ko\] : buffer -> view<8x32x4xf8E4M3>$")

# gen_fp8.py decode_block_new -> decode_block_old
DECODE_SHAPE = [
    rx(r"^ +%kc = buffer\.view %arena\[%ko\] : buffer -> view<8x32x4xf8E4M3>$"),
    rx(r"^ +%kh8 = vector\.load %kc\[%kh, %lane, %c0\] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
    rx(r"^ +%k4 = vector\.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>$"),
    rx(r"^ +%vo = index\.add %ko, %plane_stride : offset$"),
    rx(r"^ +%vc = buffer\.view %arena\[%vo\] : buffer -> view<8x32x4xf8E4M3>$"),
    rx(r"^ +%vh8 = vector\.load %vc\[%kh, %lane, %c0\] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
    rx(r"^ +%v4 = vector\.extf %vh8 : vector<4xf8E4M3> to vector<4xf32>$"),
]
DECODE_NEW = [
    "@I@%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf16>",
    "@I@%kh16 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
    "@I@%k4 = vector.extf %kh16 : vector<4xf16> to vector<4xf32>",
    "@I@%vo = index.add %ko, %plane_stride : offset",
    "@I@%vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf16>",
    "@I@%vh16 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
    "@I@%v4 = vector.extf %vh16 : vector<4xf16> to vector<4xf32>",
]

# the attn_split LDS staging block (arena -> LDS), post-fork addition; types only
STAGE_SHAPE = [
    rx(r"^ +%kc = buffer\.view %arena\[%ko\] : buffer -> view<8x32x4xf8E4M3>$"),
    rx(r"^ +%k8 = vector\.load %kc\[%kh, %lane, %c0\] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
    rx(r"^ +vector\.store %k8, %ldsv\[%c0, %i, %lane, %c0\] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>$"),
    rx(r"^ +%vo = index\.add %ko, %plane_stride : offset$"),
    rx(r"^ +%vc = buffer\.view %arena\[%vo\] : buffer -> view<8x32x4xf8E4M3>$"),
    rx(r"^ +%v8 = vector\.load %vc\[%kh, %lane, %c0\] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
    rx(r"^ +vector\.store %v8, %ldsv\[%c1, %i, %lane, %c0\] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>$"),
]
STAGE_NEW = [
    "@I@%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf16>",
    "@I@%k8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
    "@I@vector.store %k8, %ldsv[%c0, %i, %lane, %c0] : vector<4xf16>, view<2x16x32x4xf16>",
    "@I@%vo = index.add %ko, %plane_stride : offset",
    "@I@%vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf16>",
    "@I@%v8 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
    "@I@vector.store %v8, %ldsv[%c1, %i, %lane, %c0] : vector<4xf16>, view<2x16x32x4xf16>",
]

# span_l1's _i staging block
STAGE_I_SHAPE = [
    rx(r"^ +%kc_i = buffer\.view %arena\[%ko_i\] : buffer -> view<8x32x4xf8E4M3>$"),
    rx(r"^ +%k8_i = vector\.load %kc_i\[%kh, %lane, %c0\] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
    rx(r"^ +vector\.store %k8_i, %ldsv\[%c0, %i, %lane, %c0\] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>$"),
    rx(r"^ +%vo_i = index\.add %ko_i, %plane_stride : offset$"),
    rx(r"^ +%vc_i = buffer\.view %arena\[%vo_i\] : buffer -> view<8x32x4xf8E4M3>$"),
    rx(r"^ +%v8_i = vector\.load %vc_i\[%kh, %lane, %c0\] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
    rx(r"^ +vector\.store %v8_i, %ldsv\[%c1, %i, %lane, %c0\] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>$"),
]
STAGE_I_NEW = [
    "@I@%kc_i = buffer.view %arena[%ko_i] : buffer -> view<8x32x4xf16>",
    "@I@%k8_i = vector.load %kc_i[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
    "@I@vector.store %k8_i, %ldsv[%c0, %i, %lane, %c0] : vector<4xf16>, view<2x16x32x4xf16>",
    "@I@%vo_i = index.add %ko_i, %plane_stride : offset",
    "@I@%vc_i = buffer.view %arena[%vo_i] : buffer -> view<8x32x4xf16>",
    "@I@%v8_i = vector.load %vc_i[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
    "@I@vector.store %v8_i, %ldsv[%c1, %i, %lane, %c0] : vector<4xf16>, view<2x16x32x4xf16>",
]

# span_l1's 4-way unrolled LDS compute block (16 lines: 8 loads, 8 extf); names kept
LDS_C_SHAPE, LDS_C_NEW = [], []
for suf, d in (("_0", ""), ("_1", "1"), ("_2", "2"), ("_3", "3")):
    jtok = "%j" + d
    LDS_C_SHAPE.append(rx("^ +%kh8" + suf + " = vector\\.load %ldsv\\[%c0, " + re.escape(jtok) + ", %lane, %c0\\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"))
    LDS_C_NEW.append("@I@%kh8" + suf + " = vector.load %ldsv[%c0, " + jtok + ", %lane, %c0] : view<2x16x32x4xf16> -> vector<4xf16>")
for suf, d in (("_0", ""), ("_1", "1"), ("_2", "2"), ("_3", "3")):
    jtok = "%j" + d
    LDS_C_SHAPE.append(rx("^ +%vh8" + suf + " = vector\\.load %ldsv\\[%c1, " + re.escape(jtok) + ", %lane, %c0\\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"))
    LDS_C_NEW.append("@I@%vh8" + suf + " = vector.load %ldsv[%c1, " + jtok + ", %lane, %c0] : view<2x16x32x4xf16> -> vector<4xf16>")
for suf in ("_0", "_1", "_2", "_3"):
    LDS_C_SHAPE.append(rx("^ +%k4" + suf + " = vector\\.extf %kh8" + suf + " : vector<4xf8E4M3> to vector<4xf32>$"))
    LDS_C_NEW.append("@I@%k4" + suf + " = vector.extf %kh8" + suf + " : vector<4xf16> to vector<4xf32>")
for suf in ("_0", "_1", "_2", "_3"):
    LDS_C_SHAPE.append(rx("^ +%v4" + suf + " = vector\\.extf %vh8" + suf + " : vector<4xf8E4M3> to vector<4xf32>$"))
    LDS_C_NEW.append("@I@%v4" + suf + " = vector.extf %vh8" + suf + " : vector<4xf16> to vector<4xf32>")


def pos_bytes_op():
    return Op("pos-bytes-1024-to-2048",
              rx(r"^(?P<I> +)%pos_bytes = index\.constant 1024 : offset$"),
              [rx(r"^ +%pos_bytes = index\.constant 1024 : offset$")],
              ["@I@%pos_bytes = index.constant 2048 : offset"], 1)


def flash_site_op(S, D):
    # gen_fp8.py flash_site_new -> flash_site_old (the scf.yield line is geometry-free)
    shape = [
        rx(r"^ +%%k_off_%s = func\.call @g_kv_offset8\(%%origins, %%row, %%kp_%s, %%blocks, %%k_plane, %%pool\) : \(buffer, index, index, index, index, index\) -> \(offset\)$" % (S, S)),
        rx(r"^ +%%v_off_%s = index\.add %%k_off_%s, %%plane_stride : offset$" % (S, S)),
        rx(r"^ +%%k_cache_%s = buffer\.view %%arena\[%%k_off_%s\] : buffer -> view<8x128xf8E4M3>$" % (S, S)),
        rx(r"^ +%%v_cache_%s = buffer\.view %%arena\[%%v_off_%s\] : buffer -> view<8x128xf8E4M3>$" % (S, S)),
        rx(r"^ +%%kh8_%s = vector\.load %%k_cache_%s\[%%kv, %%st_dim_%s\] : view<8x128xf8E4M3> -> vector<16xf8E4M3>$" % (S, S, D)),
        rx(r"^ +%%vh8_%s = vector\.load %%v_cache_%s\[%%kv, %%st_dim_%s\] : view<8x128xf8E4M3> -> vector<16xf8E4M3>$" % (S, S, D)),
        rx(r"^ +%%kh_%s = vector\.extf %%kh8_%s : vector<16xf8E4M3> to vector<16xf16>$" % (S, S)),
        rx(r"^ +%%vh_%s = vector\.extf %%vh8_%s : vector<16xf8E4M3> to vector<16xf16>$" % (S, S)),
    ]
    new = [
        "@I@%%k_off_%s = func.call @g_kv_offset(%%origins, %%row, %%kp_%s, %%blocks, %%k_plane, %%pool) : (buffer, index, index, index, index, index) -> (offset)" % (S, S),
        "@I@%%v_off_%s = index.add %%k_off_%s, %%plane_stride : offset" % (S, S),
        "@I@%%k_cache_%s = buffer.view %%arena[%%k_off_%s] : buffer -> view<8x128xf16>" % (S, S),
        "@I@%%v_cache_%s = buffer.view %%arena[%%v_off_%s] : buffer -> view<8x128xf16>" % (S, S),
        "@I@%%kh_%s = vector.load %%k_cache_%s[%%kv, %%st_dim_%s] : view<8x128xf16> -> vector<16xf16>" % (S, S, D),
        "@I@%%vh_%s = vector.load %%v_cache_%s[%%kv, %%st_dim_%s] : view<8x128xf16> -> vector<16xf16>" % (S, S, D),
    ]
    return Op("flash-site-%s" % S,
              rx(r"^(?P<I> +)%%k_off_%s = func\.call @g_kv_offset8\(" % S),
              shape, new, 1)


def writer_ops(off_k, off_v):
    # gen_fp8.py WRITER_STORE inverted; the store lines are unique per kernel body.
    # The pos_bytes and offset8-call ops are NOT here: each kernel table adds its own
    # (the offset8 line's assignment symbol differs: %ko vs %ko8).
    return [
        Op("k-fptrunc", rx(r"^(?P<I> +)%k8 = vector\.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>$"),
           [rx(r"^ +%k8 = vector\.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>$")],
           ["@I@%k16 = vector.fptrunc %kout : vector<4xf32> to vector<4xf16>"], 1),
        Op("k-view", rx(r"^(?P<I> +)%%kc = buffer\.view %%arena\[%s\] : buffer -> view<8x32x4xf8E4M3>$" % off_k),
           [rx(r"^ +%%kc = buffer\.view %%arena\[%s\] : buffer -> view<8x32x4xf8E4M3>$" % off_k)],
           ["@I@%%kc = buffer.view %%arena[%s] : buffer -> view<8x32x4xf16>" % off_k], 1),
        Op("k-store", rx(r"^(?P<I> +)vector\.store %k8, %kc\[%kh, %lane, %c0\] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>$"),
           [rx(r"^ +vector\.store %k8, %kc\[%kh, %lane, %c0\] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>$")],
           ["@I@vector.store %k16, %kc[%kh, %lane, %c0] : vector<4xf16>, view<8x32x4xf16>"], 1),
        Op("v-fptrunc", rx(r"^(?P<I> +)%v8 = vector\.fptrunc %vout : vector<4xf32> to vector<4xf8E4M3>$"),
           [rx(r"^ +%v8 = vector\.fptrunc %vout : vector<4xf32> to vector<4xf8E4M3>$")],
           ["@I@%v16 = vector.fptrunc %vout : vector<4xf32> to vector<4xf16>"], 1),
        Op("v-view", rx(r"^(?P<I> +)%%vc = buffer\.view %%arena\[%s\] : buffer -> view<8x32x4xf8E4M3>$" % off_v),
           [rx(r"^ +%%vc = buffer\.view %%arena\[%s\] : buffer -> view<8x32x4xf8E4M3>$" % off_v)],
           ["@I@%%vc = buffer.view %%arena[%s] : buffer -> view<8x32x4xf16>" % off_v], 1),
        Op("v-store", rx(r"^(?P<I> +)vector\.store %v8, %vc\[%kh, %lane, %c0\] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>$"),
           [rx(r"^ +vector\.store %v8, %vc\[%kh, %lane, %c0\] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>$")],
           ["@I@vector.store %v16, %vc[%kh, %lane, %c0] : vector<4xf16>, view<8x32x4xf16>"], 1),
    ]


# sconvt's pos_bytes line keeps its own name (%kv_pos_bytes); the offset8 call keeps
# %ko8. Those two ops carry a template that must echo the matched symbol, so they are
# built as explicit pairs rather than through the generic template path.
def sconvt_ops():
    ops = [
        Op("kv-pos-bytes-1024-to-2048",
           rx(r"^(?P<I> +)%kv_pos_bytes = index\.constant 1024 : offset$"),
           [rx(r"^ +%kv_pos_bytes = index\.constant 1024 : offset$")],
           ["@I@%kv_pos_bytes = index.constant 2048 : offset"], 1),
        Op("offset8-call-ko8",
           rx(r"^(?P<I> +)%ko8 = func\.call @g_kv_offset8\("),
           [rx(r"^ +%ko8 = func\.call @g_kv_offset8\(")], None, 1),
    ]
    ops += writer_ops("%ko8", "%vo8")
    return ops


# ---------------------------------------------------------------------------
# per-kernel tables and the operations that echo a matched symbol
# ---------------------------------------------------------------------------
FLASH_SITES = {
    "g_ink_attention_flash2_ts2_rdna4": [("p0", "p0"), ("p1", "p1")],
    "g_ink_attention_flash2_partial": [("p0", "p0"), ("p1", "p1"), ("p2", "p2"),
                                       ("p0_pt", "p0"), ("p1_pt", "p1"), ("p2_pt", "p2")],
    "g_ink_attention_flash2_partial_rdna4": [("p0", "p0"), ("p1", "p1"), ("p2", "p2"),
                                             ("p0_pt", "p0"), ("p1_pt", "p1"), ("p2_pt", "p2")],
}


def ops_for(name):
    if name in ("g_ink_sconv1_dyn_kv_prep_store", "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv"):
        return ([pos_bytes_op(),
                 Op("offset8-call", rx(r"^(?P<I> +)%ko = func\.call @g_kv_offset8\("),
                    [rx(r"^ +%ko = func\.call @g_kv_offset8\(")], None, 1)]
                + writer_ops("%ko", "%vo"))
    if name == "g_ink_sconvt_dyn_kv_prep_store":
        return sconvt_ops()
    if name == "g_ink_attn_split":
        return [Op("lds-size", rx(r"^(?P<I> +)%cLDS = index\.constant 4096 : offset$"),
                   [rx(r"^ +%cLDS = index\.constant 4096 : offset$")],
                   ["@I@%cLDS = index.constant 8192 : offset"], 1),
                Op("ldsv-view",
                   rx(r"^(?P<I> +)%ldsv = buffer\.view %lds\[%v2zero\] : buffer -> view<2x16x32x4xf8E4M3>$"),
                   [rx(r"^ +%ldsv = buffer\.view %lds\[%v2zero\] : buffer -> view<2x16x32x4xf8E4M3>$")],
                   ["@I@%ldsv = buffer.view %lds[%v2zero] : buffer -> view<2x16x32x4xf16>"], 1),
                pos_bytes_op(),
                Op("offset8-call", rx(r"^(?P<I> +)%ko_base = func\.call @g_kv_offset8\("),
                   [rx(r"^ +%ko_base = func\.call @g_kv_offset8\(")], None, 1),
                Op("decode-block", ANCHOR_VIEW_KO, DECODE_SHAPE, DECODE_NEW, 2),
                Op("lds-staging-block", ANCHOR_VIEW_KO, STAGE_SHAPE, STAGE_NEW, 2),
                Op("lds-load-pair-k",
                   rx(r"^(?P<I> +)%k8 = vector\.load %ldsv\[%c0, %j, %lane, %c0\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
                   [rx(r"^ +%k8 = vector\.load %ldsv\[%c0, %j, %lane, %c0\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
                    rx(r"^ +%k4 = vector\.extf %k8 : vector<4xf8E4M3> to vector<4xf32>$")],
                   ["@I@%k8 = vector.load %ldsv[%c0, %j, %lane, %c0] : view<2x16x32x4xf16> -> vector<4xf16>",
                    "@I@%k4 = vector.extf %k8 : vector<4xf16> to vector<4xf32>"], 2),
                Op("lds-load-pair-v",
                   rx(r"^(?P<I> +)%v8 = vector\.load %ldsv\[%c1, %j, %lane, %c0\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
                   [rx(r"^ +%v8 = vector\.load %ldsv\[%c1, %j, %lane, %c0\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
                    rx(r"^ +%v4 = vector\.extf %v8 : vector<4xf8E4M3> to vector<4xf32>$")],
                   ["@I@%v8 = vector.load %ldsv[%c1, %j, %lane, %c0] : view<2x16x32x4xf16> -> vector<4xf16>",
                    "@I@%v4 = vector.extf %v8 : vector<4xf16> to vector<4xf32>"], 2)]
    if name == "g_ink_attn_split_span":
        return [pos_bytes_op(),
                Op("offset8-call", rx(r"^(?P<I> +)%ko_base = func\.call @g_kv_offset8\("),
                   [rx(r"^ +%ko_base = func\.call @g_kv_offset8\(")], None, 1),
                Op("decode-block", ANCHOR_VIEW_KO, DECODE_SHAPE, DECODE_NEW, 2)]
    if name == "g_ink_attn_split_span_l1":
        return [Op("lds-comment",
                   rx(r"^(?P<I> +)// apu-spanl1-lds-20261203: 4 KiB workgroup KV page \(2 planes x 16 positions x 32 lanes x 4B f8E4M3\)$"),
                   [rx(r"^ +// apu-spanl1-lds-20261203: 4 KiB workgroup KV page \(2 planes x 16 positions x 32 lanes x 4B f8E4M3\)$")],
                   ["@I@// apu-spanl1-lds-20261203 + apu-f16-wconv-20261206: 8 KiB workgroup KV page (2 planes x 16 positions x 32 lanes x 2B f16)"], 1),
                Op("lds-size", rx(r"^(?P<I> +)%cLDS = index\.constant 4096 : offset$"),
                   [rx(r"^ +%cLDS = index\.constant 4096 : offset$")],
                   ["@I@%cLDS = index.constant 8192 : offset"], 1),
                Op("ldsv-view",
                   rx(r"^(?P<I> +)%ldsv = buffer\.view %lds\[%zero\] : buffer -> view<2x16x32x4xf8E4M3>$"),
                   [rx(r"^ +%ldsv = buffer\.view %lds\[%zero\] : buffer -> view<2x16x32x4xf8E4M3>$")],
                   ["@I@%ldsv = buffer.view %lds[%zero] : buffer -> view<2x16x32x4xf16>"], 1),
                pos_bytes_op(),
                Op("offset8-call", rx(r"^(?P<I> +)%ko_base = func\.call @g_kv_offset8\("),
                   [rx(r"^ +%ko_base = func\.call @g_kv_offset8\(")], None, 1),
                Op("decode-block", ANCHOR_VIEW_KO, DECODE_SHAPE, DECODE_NEW, 2),
                Op("lds-staging-block-i",
                   rx(r"^(?P<I> +)%kc_i = buffer\.view %arena\[%ko_i\] : buffer -> view<8x32x4xf8E4M3>$"),
                   STAGE_I_SHAPE, STAGE_I_NEW, 1),
                Op("lds-compute-16",
                   rx(r"^(?P<I> +)%kh8_0 = vector\.load %ldsv\[%c0, %j, %lane, %c0\] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>$"),
                   LDS_C_SHAPE, LDS_C_NEW, 1)]
    if name == "g16_ink_attn_split_listed":
        return [pos_bytes_op(),
                Op("offset8-call", rx(r"^(?P<I> +)%ko = func\.call @g_kv_offset8\("),
                   [rx(r"^ +%ko = func\.call @g_kv_offset8\(")], None, 1),
                Op("decode-block", ANCHOR_VIEW_KO, DECODE_SHAPE, DECODE_NEW, 1)]
    if name in FLASH_SITES:
        # no standalone offset8-call op: each flash_site_op converts its own call line
        ops = [pos_bytes_op()]
        for S, D in FLASH_SITES[name]:
            ops.append(flash_site_op(S, D))
        return ops
    die("no operation table for %r" % name)


# SSA residue expectations on the CONVERTED body: (substring, count). The renamed
# names prove every def/use pair moved together; the kept names prove nothing else moved.
POST_CHECKS = {
    "g_ink_sconv1_dyn_kv_prep_store": [("%k16", 2), ("%k8", 0), ("%v16", 2), ("%v8", 0)],
    "g_ink_sconvt_dyn_kv_prep_store": [("%k16", 2), ("%k8", 0), ("%v16", 2), ("%v8", 0)],
    "g_ink_kv_prep_store": [("%k16", 2), ("%k8", 0), ("%v16", 2), ("%v8", 0)],
    "g_ink_kv_prep_store_lv": [("%k16", 2), ("%k8", 0), ("%v16", 2), ("%v8", 0)],
    "g_ink_attn_split": [("%kh8", 0), ("%vh8", 0), ("%kh16", 4), ("%vh16", 4),
                         ("%k8", 8), ("%v8", 8)],
    "g_ink_attn_split_span": [("%kh8", 0), ("%vh8", 0), ("%kh16", 4), ("%vh16", 4)],
    "g_ink_attn_split_span_l1": [("%kh8", 8), ("%vh8", 8), ("%kh16", 4), ("%vh16", 4),
                                 ("%k8_i", 2), ("%v8_i", 2)],
    "g16_ink_attn_split_listed": [("%kh8", 0), ("%vh8", 0), ("%kh16", 2), ("%vh16", 2)],
}


def post_checks(name, body):
    text = "\n".join(body)
    if "f8E4M3" in text:
        die("%s: f8E4M3 residue after conversion" % name)
    if CALL8 in text:
        die("%s: @g_kv_offset8 call residue after conversion" % name)
    for sub, want in POST_CHECKS.get(name, []):
        got = text.count(sub)
        if got != want:
            die("%s: SSA residue check %r count %d != %d" % (name, sub, got, want))
    if name in FLASH_SITES:
        for S, _ in FLASH_SITES[name]:
            for pre in ("kh8", "vh8"):
                if text.count("%%%s_%s " % (pre, S)) or text.count("%%%s_%s," % (pre, S)):
                    die("%s: %s_%s residue" % (name, pre, S))
            # the converted site: one kh load def, one yield use; vh: load def +
            # "scf.yield %kh_S, %vh_S :" (vh is followed by the colon, kh by a comma)
            if text.count("%%kh_%s " % S) != 1 or text.count("%%kh_%s," % S) != 1:
                die("%s: site %s kh load/yield count wrong" % (name, S))
            if text.count("%%vh_%s " % S) != 2 or text.count("%%vh_%s :" % S) != 1:
                die("%s: site %s vh load/yield count wrong" % (name, S))


TARGETS = ["g_ink_sconv1_dyn_kv_prep_store", "g_ink_sconvt_dyn_kv_prep_store",
           "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv",
           "g_ink_attn_split", "g_ink_attn_split_span", "g_ink_attn_split_span_l1",
           "g16_ink_attn_split_listed",
           "g_ink_attention_flash2_ts2_rdna4", "g_ink_attention_flash2_partial",
           "g_ink_attention_flash2_partial_rdna4"]


def main():
    sha_in = sha256_file(IN)
    if sha_in != IN_SHA:
        die("input sha256 %s != pinned %s" % (sha_in, IN_SHA))
    lines = open(IN).read().split("\n")
    spans = def_spans(lines)
    for t in TARGETS + ["g_kv_offset8"]:
        if t not in spans:
            die("def not found in input: %s" % t)

    receipt = {"input": IN, "input_sha256": sha_in, "kernels": {}}
    n_off8_before = sum(1 for l in lines if CALL8 in l)
    f8_before = sum(1 for l in lines if "f8E4M3" in l)

    for t in TARGETS:
        lo, hi = spans[t]
        body = lines[lo:hi + 1]
        n_ops = 0
        for op in ops_for(t):
            if op.new is None:
                # symbol-echoing op: the replacement echoes the matched line's symbol
                hits = [i for i, l in enumerate(body) if op.anchor.match(l)]
                if len(hits) != op.count:
                    die("%s: op %r hit %d, expected %d" % (t, op.tag, len(hits), op.count))
                for i in reversed(hits):
                    newl = body[i].replace(CALL8, CALL16) if op.tag.startswith("offset8") else \
                        body[i].replace("index.constant 1024", "index.constant 2048")
                    body[i] = newl
                n_ops += len(hits)
            else:
                n_ops += op.apply(body, t)
        post_checks(t, body)
        receipt["kernels"][t] = {"def_line_start_variant": lo + 1,
                                 "def_line_end_variant": hi + 1, "substitutions": n_ops}
        lines[lo:hi + 1] = body

    out_text = "\n".join(lines)
    n_off8_after = sum(1 for l in lines if CALL8 in l)
    if n_off8_after != 0:
        die("program still carries %d @g_kv_offset8 call sites" % n_off8_after)
    if out_text.count(CALL16) != sum(1 for l in open(IN).read().split("\n") if CALL16 in l) + n_off8_before:
        die("@g_kv_offset call sites did not grow by exactly the offset8 sites")
    if out_text.count("func.def inline @g_kv_offset8(") != 1:
        die("the e4m3 addresser @g_kv_offset8 definition must stay defined exactly once")
    f8_after = sum(1 for l in lines if "f8E4M3" in l)
    f8_in_targets = 0
    in_lines = open(IN).read().split("\n")
    for t in TARGETS:
        lo, hi = spans[t]
        f8_in_targets += sum(1 for l in in_lines[lo:hi + 1] if "f8E4M3" in l)
    if f8_before - f8_in_targets != f8_after:
        die("f8E4M3 accounting: before %d - converted %d != after %d"
            % (f8_before, f8_in_targets, f8_after))

    with open(OUT, "w") as f:
        f.write(out_text)
    receipt["output"] = OUT
    receipt["output_sha256"] = sha256_file(OUT)
    receipt["output_bytes"] = len(out_text.encode())
    receipt["g_kv_offset8_call_sites"] = {"before": n_off8_before, "after": n_off8_after}
    receipt["f8E4M3_lines"] = {"before": f8_before, "converted": f8_in_targets, "after": f8_after}
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()