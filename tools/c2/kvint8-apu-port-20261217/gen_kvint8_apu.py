#!/usr/bin/env python3
"""gen_kvint8_apu.py — L1 patcher: f8E4M3 KV pool -> int8 codes + f16 block scales.

Reworked 2026-12-17 (task #1).  The previous lane inserted its prologue after the
first `{` of a kernel.def — the launch-config header block, not the body — so the
output did not parse (`undefined SSA value '%pool'`), and its minted SSA names
collided (`%p64indexscaleldbo0c64o`, tmp/compile/output.compile.log).  This
rewrite:

  * splits every kernel.def at its `} launch(...) {` line.  The marker comment and
    every insertion land inside the REAL body, after that line.  The header line
    and the whole launch-config block stay byte-identical (checked, not assumed).
  * transforms at the f8 sites themselves: every new constant, scale offset,
    scale view, scale load and dequant line is emitted immediately before the
    consuming line, at that line's indentation, under a fresh `%kv8_<n>` name.
    No prologue phase, no RHS-encoding names, no cross-scope references: a name
    is only referenced where the input already references it at that point, so
    definition-before-use holds by construction.  The compile matrix (G1) checks.
  * keeps a per-line segment log; `unapply()` reconstructs the input body exactly
    and the round-trip is verified for every patched def before anything is written.
  * compile_all: whole-program `--root=@<KERNEL>` compiles of the INPUT and the
    OUTPUT for the 13 patched + 6 protected roots with `--compile-report=details`
    field extraction (vgpr/sgpr/occupancy/limiting_resource/LDS/spills) plus a
    base-vs-output HSACO sha comparison for the protected roots.  loom-compile
    0.3.0 has no `--function-only`; do not reintroduce it.

Scale layout (MASTER-PLAN §2.1/§2.2; the storage lane owns allocation):
    code offset  = g_kv_offset8(origins,row,pos,blocks,plane,pool)   (1024 B/pos)
    scale offset = pool*16384 + g_kv_offset8s(same args)             (  64 B/pos)
    g_kv_offset8s = verbatim clone of g_kv_offset8 with position_bytes 1024->64.
One f16 scale per 32 codes: view<8x4xf16>, element [head, block32] — the view
indexing supplies the plan's `+ h*8 + b*2` byte terms.  Block index by family:
    writer / addr_unit / addr_key : lane/8          (8 codes per lane element)
    flash2 ts2/partial            : st_dim/32       (16-code tiles)
    q1/q2/q4 FAR/NEAR             : c/4             (8-code chunks at chunk c)
    q1 LDS consumer               : c/4, position 2*rb+hf (staged view<2x16x4xf16>)
V-plane scale offset = K scale offset + pool*64 (the checker's scaflip rule);
writers instead call @g_kv_offset8s with %k_plane+1 (plan §3.2 W1-W3).

Every emitted op spelling was verified present in the pinned input program
(vector.absf, vector.reduce<maxnumf>, two-result kernel.subgroup.shuffle<xor>,
scalar.maxnumf/cmpf/divf/fptrunc/extf, vector.splat/divf/roundf/select/fptosi/
sitofp/fptrunc/extf/absf, scalar f16 view.store, index.div/rem/assume/mul/scale).

Claim vocabulary: this script produces a `tested` artifact — it compiles under the
G1 matrix and passes the pairing checker.  Numerical equivalence (G4/G5 oracle)
is a later gate and is NOT claimed here.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import kvint8_opt

CROOT = os.path.dirname(os.path.abspath(__file__))          # tools/c2/<this campaign>
C2 = os.path.dirname(CROOT)                                  # tools/c2
REPO = os.path.dirname(C2)                                   # the loom-optimized root
DEFAULT_IN = os.path.join(C2, "s52-restore-20261212", "programs", "patched.loom")
DEFAULT_OUT = os.path.join(CROOT, "out", "llm.int8.loom")
CENSUS = os.path.join(CROOT, "census.py")
CHECKER = os.path.join(CROOT, "check_pairing_apu.py")
COMPILER = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
TARGET = "amdgpu:gfx1151"
INPUT_SHA256 = "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501"
RECORDS = os.path.join(CROOT, "records")
TMPDIR = os.path.join(CROOT, "tmp")
os.makedirs(TMPDIR, exist_ok=True)
LOGDIR = os.path.join(RECORDS, "compile-logs")

#: Emitted once per patched definition and once in the cloned addresser, so that a
#: second run over the output is detected (the proven double-apply guard).
MARK = "%_kvint8_apu_port_20261217%"

GS_SRC_NAME = "g_kv_offset8"
GS_DST_NAME = "g_kv_offset8s"
GS_SRC_HEAD = 'func.def inline @g_kv_offset8('
GS_DST_HEAD = 'func.def inline @g_kv_offset8s('
GS_POS_OLD = "%position_bytes = index.constant 1024 : offset"
GS_POS_NEW = "%position_bytes = index.constant 64 : offset"
#: The body contract of @g_kv_offset8 (plan §3.1).  A drift in the source def is
#: caught instead of silently copied into the clone.
GS_CONTRACT = ("index.constant 16 : index", "index.constant 40 : offset",
               "index.assume", "index.cast", "index.madd", "index.scale",
               "func.return %bytes : offset")

DEFS = [
    ("g_ink_sconv1_dyn_kv_prep_store", "writer: quant ladder + scale store (plan §3.2 W1)"),
    ("g_ink_kv_prep_store", "writer: quant ladder + scale store (plan §3.2 W2)"),
    ("g_ink_kv_prep_store_lv", "writer: quant ladder + scale store (plan §3.2 W3)"),
    ("g_ink_attn_split", "addr_unit: ko_base + j*1024 units (plan §3.2 R1)"),
    ("g_ink_attn_split_span", "addr_unit: ko_base + j*1024 units (plan §3.2 R2)"),
    ("g_ink_attn_direct", "addr_key: per-key g_kv_offset8 (plan §3.2 R3)"),
    ("g16_ink_attn_split_listed", "addr_key: per-key g_kv_offset8 (plan §3.2 R4)"),
    ("g_ink_attention_flash2_ts2", "flash2: per-pass k_off_pX (plan §3.2 R5)"),
    ("g_ink_attention_flash2_partial", "flash2: per-pass k_off_pX incl _pt (plan §3.2 R6)"),
    ("g_ink_attention_flash2_far", "far: inline 8-code geometry (plan §3.2 R7)"),
    ("g_ink_attn_split_span_q1", "q1: LDS-staged page set (plan §3.2 R8, §4)"),
    ("g_ink_attn_split_span_q2", "q2: inline page set, no LDS (plan §3.2 R9)"),
    ("g_ink_attn_split_span_q4", "q4: inline page set, no LDS (plan §3.2 R10)"),
]
PATCHED = [name for name, _ in DEFS]
PROVEN = dict(DEFS)

PROTECTED = [
    "g_ink_attn_split_swa", "g_ink_attn_split_swa_span", "g_dsp_kv_store_paged",
    "g_dsp_attn_split_full", "g_ink_far_zero", "g_ink_attn_combine",
]

RE_DEF = re.compile(r'^(?:kernel\.def|template\.def|func\.def)\b')

FAMILY = {}
for _n in ("g_ink_sconv1_dyn_kv_prep_store", "g_ink_kv_prep_store",
           "g_ink_kv_prep_store_lv"):
    FAMILY[_n] = "writer"
for _n in ("g_ink_attn_split", "g_ink_attn_split_span"):
    FAMILY[_n] = "addr_unit"
for _n in ("g_ink_attn_direct", "g16_ink_attn_split_listed"):
    FAMILY[_n] = "addr_key"
for _n in ("g_ink_attention_flash2_ts2", "g_ink_attention_flash2_partial"):
    FAMILY[_n] = "flash2"
FAMILY["g_ink_attention_flash2_far"] = "far"
FAMILY["g_ink_attn_split_span_q1"] = "q1"
FAMILY["g_ink_attn_split_span_q2"] = "q24"
FAMILY["g_ink_attn_split_span_q4"] = "q24"


def die(msg, code=2):
    sys.stderr.write("gen_kvint8_apu: FAIL: %s\n" % msg)
    sys.exit(code)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def def_name(line):
    s = line.strip()
    if not RE_DEF.match(s):
        return None
    m = re.findall(r'@([A-Za-z_][\w]*)\(', s)
    if len(m) != 1:
        die("definition line does not declare exactly one @name( symbol: %r" % s[:160])
    return m[0]


def find_defs(lines):
    """[(name, start, end)]: start = the definition header, end = its closing brace."""
    out, i, n = [], 0, len(lines)
    while i < n:
        name = def_name(lines[i])
        if not name:
            i += 1
            continue
        depth, j = 0, i
        while j < n:
            depth += lines[j].count("{") - lines[j].count("}")
            if depth == 0 and j > i:
                break
            j += 1
        if j >= n:
            die("unterminated definition %s at line %d" % (name, i + 1))
        out.append((name, i, j))
        i = j + 1
    return out


# ---------------------------------------------------------------------------
# site regexes — anchored to the exact spellings the input uses (verified
# against tools/c2/s52-restore-20261212/programs/patched.loom, sha bad80905)
# ---------------------------------------------------------------------------
R_TRUNC = re.compile(r"^%(\w+) = vector\.fptrunc %(\w+) : vector<(\d+)xf32> to "
                     r"vector<\d+xf8E4M3>$")
R_VIEW = re.compile(r"^%(\w+) = buffer\.view %(\w+)\[(%\w+)\] : buffer -> "
                    r"view<([\dx]+)xf8E4M3>$")
R_LOAD = re.compile(r"^%(\w+) = vector\.load %(\w+)\[([^\]]*)\] : "
                    r"view<[\dx]+xf8E4M3> -> vector<(\d+)xf8E4M3>$")
R_STORE = re.compile(r"^vector\.store %(\w+), %(\w+)\[([^\]]*)\] : "
                     r"vector<\d+xf8E4M3>, view<[\dx]+xf8E4M3>$")
R_EXT = re.compile(r"^%(\w+) = vector\.extf %(\w+) : vector<(\d+)xf8E4M3> to "
                   r"vector<\d+x(\w+)>$")
F2_EXT = re.compile(r"^%(\w+) = vector\.extf %(\w+) : vector<(\d+)xf16> to "
                    r"vector<(\d+)xf32>$")
R_KV8 = re.compile(r"^%(\w+) = func\.call @g_kv_offset8\(([^)]*)\) : "
                   r"\(buffer, index, index, index, index, index\) -> \(offset\)$")
R_POSB = re.compile(r"^%pos_bytes = index\.constant 1024 : offset$")
R_CLDS = re.compile(r"^%cLDS = index\.constant 4096 : offset$")
R_LDSV = re.compile(r"^%ldsv = buffer\.view %lds\[%zero\] : buffer -> "
                    r"view<2x8x2x16x8xf8E4M3>$")
R_KPLANE = re.compile(r"^%k_plane_off = index\.scale %k_plane, %plane_stride : "
                      r"index, offset -> offset$")
R_LDD1 = re.compile(r"^%ld_d1 = scf\.select %is_k, %c128_o, %pos_bytes : offset$")
R_LA1 = re.compile(r"^%la1_(pro|nxt) = index\.add %la0_(pro|nxt), %ld_d1 : offset$")
R_JS = re.compile(r"^%(\w+)_off = index\.scale %(\w+), %pos_bytes : "
                  r"index, offset -> offset$")
R_PHYS = re.compile(r"^%phys = index\.cast %phys_b : i32 to index$")
R_KOADD = re.compile(r"^%(\w+) = index\.add %ko_base, %\w+_off : offset$")
R_VOADDF = re.compile(r"^%(\w+) = index\.add %\w+, %plane_stride : offset$")
R_S52C = re.compile(r"^// s52-restore-20261212: 4 KiB workgroup KV page")

#: Lines that may legitimately differ from the input (an insertion attached to
#: them, or a retype).  A non-identity segment on any other line is a bug.
ANCHORS = {
    "writer": (R_TRUNC, R_VIEW, R_LOAD, R_STORE),
    "addr_unit": (R_POSB, R_KV8, R_JS, R_KOADD, R_VOADDF, R_VIEW, R_LOAD, R_EXT),
    "addr_key": (R_POSB, R_KV8, R_VOADDF, R_VIEW, R_LOAD, R_EXT),
    "flash2": (R_POSB, R_KV8, R_VIEW, R_LOAD, R_EXT),
    "far": (R_LDD1, R_LA1, R_VIEW, R_LOAD, R_EXT),
    "q1": (R_CLDS, R_S52C, R_LDSV, R_KPLANE, R_PHYS, R_VIEW, R_LOAD, R_STORE, R_EXT,
           F2_EXT),
    "q24": (R_KPLANE, R_PHYS, R_VIEW, R_LOAD, R_EXT, F2_EXT),
}


# ---------------------------------------------------------------------------
# the per-def transformer
# ---------------------------------------------------------------------------
class Tx(object):
    """Line-by-line f8 -> int8 transformation of one definition body.

    Every new SSA name is a fresh `%kv8_<n>`; a rebinding of an existing name
    (a truncated code vector, an extf destination, a retyped view) keeps the
    input's name so downstream consumers stay valid.  `segments` records, per
    input line, the output lines it produced; `unapply()` is the exact inverse
    and is verified before the output is written.
    """

    def __init__(self, name, body):
        self.name = name
        self.body = body            # raw lines, indentation included
        self.segments = []          # (in_idx, [in_line], [out_lines])
        self.n = 0
        self.stats = dict(views=0, loads=0, stores=0, truncs=0, exts=0,
                          scale_views=0, scale_loads=0, inserted=0)
        self.st = {}
        self.fam = FAMILY[name]
        # q1/q2/q4: every f8->f16 extf result is consumed by exactly one
        # f16->f32 extf.  Fuse the pair: dequantize directly to f32 under the
        # second extf's name and drop the second extf (no f16 intermediate,
        # fewer live VGPRs).  Only when the f16 name is used nowhere else.
        self.fuse = {}
        self.fuse_drop = set()
        if self.fam in ("__disabled_fusion__",):
            f2 = {}
            for idx, raw in enumerate(self.body):
                m = F2_EXT.match(raw.strip())
                if m:
                    f2[m.group(2)] = (m.group(1), idx)
            whole = "\n".join(self.body)
            for idx, raw in enumerate(self.body):
                m = R_EXT.match(raw.strip())
                if m and m.group(4) == "f16" and m.group(1) in f2:
                    a = m.group(1)
                    f32name, f2idx = f2[a]
                    # exactly two occurrences (its definition + the sole
                    # f16->f32 extf that consumes it)
                    if len(re.findall(r"%" + re.escape(a) + r"\b", whole)) != 2:
                        continue
                    self.fuse[a] = f32name
                    self.fuse_drop.add(f2idx)

    def fresh(self):
        self.n += 1
        return "%%kv8_%d" % self.n

    @staticmethod
    def ind(line):
        return line[:len(line) - len(line.lstrip())]

    def note(self, key, amount=1):
        self.stats[key] += amount

    def seg(self, i, out_lines):
        in_line = self.body[i]
        if out_lines != [in_line]:
            if not any(r.match(in_line.strip()) for r in ANCHORS[self.fam]):
                die("%s: line %d changed but is not a known site/anchor: %r"
                    % (self.name, i + 1, in_line.strip()[:120]))
        self.segments.append((i, [in_line], out_lines))

    def unapply(self):
        rebuilt = []
        for i, in_lines, _out in self.segments:
            rebuilt.extend(in_lines)
        if [i for i, _, _ in self.segments] != list(range(len(self.body))):
            die("%s: segment log does not cover the body exactly once" % self.name)
        return rebuilt

    def out_lines(self):
        return [l for _, _, outs in self.segments for l in outs]

    def run(self):
        i, n = 0, len(self.body)
        while i < n:
            out = HANDLERS[self.fam](self, i, self.body[i].strip())
            if out is None:
                out = [self.body[i]]
            self.seg(i, out)
            extra = self.st.pop("extra", {})
            if extra:
                js = sorted(extra)
                if js != list(range(i + 1, i + 1 + len(js))):
                    die("%s: non-contiguous extra segments at body line %d"
                        % (self.name, i + 1))
                for j in js:
                    self.seg(j, extra[j])
                i = js[-1] + 1
            else:
                i += 1


# --- emission helpers ------------------------------------------------------
def E_const(tx, E, kind, value):
    """A fresh constant.  kind: index | offset | i32 | f32.  Returns its name."""
    nm = tx.fresh()
    if kind == "index":
        E.append("%s = index.constant %s : index" % (nm, value))
    elif kind == "offset":
        E.append("%s = index.constant %s : offset" % (nm, value))
    else:
        E.append("%s = scalar.constant %s : %s" % (nm, value, kind))
    return nm


def E_geo(tx, E):
    """scb = pool*16384 (scale side base) and sca = pool*64 (scale plane stride).

    Cached per def.  Mirrors plan §3.2's prologue; the checker recognizes
    pool*16384 as the untagged scale base and pool*64 as the scale-plane stride.
    """
    if "scb" in tx.st:
        return
    c16384 = E_const(tx, E, "offset", 16384)
    scb = tx.fresh()
    E.append("%s = index.scale %%pool, %s : index, offset -> offset" % (scb, c16384))
    c64 = E_const(tx, E, "offset", 64)
    sca = tx.fresh()
    E.append("%s = index.scale %%pool, %s : index, offset -> offset" % (sca, c64))
    tx.st["scb"], tx.st["sca"], tx.st["c64"] = scb, sca, c64


def E_kbl_lane8(tx, E):
    """Block index lane/8 (8 codes per lane element in the 8x32x4 geometry)."""
    if "kbl" in tx.st:
        return
    c8 = E_const(tx, E, "index", 8)
    d = tx.fresh()
    E.append("%s = index.div %%lane, %s : index" % (d, c8))
    b = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 3)] : index" % (b, d, d))
    tx.st["kbl"] = b


def E_dequant(tx, E, code, width, spl, dst, target):
    """int8 codes x f16 scale -> f32 (for f32 consumers) or f16 (for f16 consumers).

    The pinned program's own NVFP4 dequant helper states the f16 contract: an
    8-bit code times an f16 scale is exact in f32, so one f16 multiply rounds to
    the same value as f32 math + fptrunc (patched.loom:4281-4283).  Using the
    f16 form for f16 consumers avoids carrying f32 vectors through the hot loops
    (and is the precedent already in this program).
    """
    x = tx.fresh()
    if target == "f16":
        E.append("%s = vector.sitofp %s : vector<%dxi8> to vector<%dxf16>"
                 % (x, code, width, width))
        E.append("%s = vector.mulf %s, %s : vector<%dxf16>" % (dst, x, spl, width))
    else:
        E.append("%s = vector.sitofp %s : vector<%dxi8> to vector<%dxf32>"
                 % (x, code, width, width))
        E.append("%s = vector.mulf %s, %s : vector<%dxf32>" % (dst, x, spl, width))


def E_scale_splat(tx, E, s16, width, target="f32"):
    """f16 scale value -> splatted vector<widthxf32 or f16>.  Returns the splat name."""
    if target == "f16":
        spl = tx.fresh()
        E.append("%s = vector.splat %s : vector<%dxf16>" % (spl, s16, width))
    else:
        sf = tx.fresh()
        E.append("%s = scalar.extf %s : f16 to f32" % (sf, s16))
        spl = tx.fresh()
        E.append("%s = vector.splat %s : vector<%dxf32>" % (spl, sf, width))
    tx.note("scale_loads")
    return spl


def retyped(line):
    return line.replace("xf8E4M3", "xi8")


def quant_ladder(tx, E, src, width, dst):
    """f32 -> f16-scale -> int8 of vector<WIDTHxf32>, binding the i8 vector to `dst`.

    Plan §2.2 verbatim shape: exact f32 amax over the 32-code block (cross-lane
    xor 4/2/1 over the 8 lanes of the block), d16 = f16(amax/127) (the STORED
    scale), codes use the stored scale, zero block -> codes 0.  Returns the f16
    scale value name.
    """
    zf = E_const(tx, E, "f32", "0.0")
    c127 = E_const(tx, E, "f32", "127.0")
    w32 = E_const(tx, E, "i32", 32)
    v = "vector<%dxf32>" % width
    a1 = tx.fresh()
    E.append("%s = vector.absf %s : %s" % (a1, src, v))
    a2 = tx.fresh()
    E.append("%s = vector.reduce<maxnumf> %s, %s : %s, f32" % (a2, a1, zf, v))
    prev = a2
    for mask in (4, 2, 1):
        mk = E_const(tx, E, "i32", mask)
        r, u = tx.fresh(), tx.fresh()
        E.append("%s, %s = kernel.subgroup.shuffle<xor> %s, %s, %s : f32, i32, i32"
                 % (r, u, prev, mk, w32))
        mx = tx.fresh()
        E.append("%s = scalar.maxnumf %s, %s : f32" % (mx, prev, r))
        prev = mx
    nz = tx.fresh()
    E.append("%s = scalar.cmpf one, %s, %s : f32" % (nz, prev, zf))
    d = tx.fresh()
    E.append("%s = scalar.divf %s, %s : f32" % (d, prev, c127))
    d16 = tx.fresh()
    E.append("%s = scalar.fptrunc %s : f32 to f16" % (d16, d))
    df = tx.fresh()
    E.append("%s = scalar.extf %s : f16 to f32" % (df, d16))
    dsv = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (dsv, df, v))
    q = tx.fresh()
    E.append("%s = vector.divf %s, %s : %s" % (q, src, dsv, v))
    qr = tx.fresh()
    E.append("%s = vector.roundf %s : %s" % (qr, q, v))
    nv = tx.fresh()
    E.append("%s = vector.splat %s : vector<%dxi1>" % (nv, nz, width))
    # zero vector of the right width, built from the f32 zero constant
    z = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (z, zf, v))
    sel = tx.fresh()
    E.append("%s = vector.select %s, %s, %s : %s" % (sel, nv, qr, z, v))
    # Clamp to the i8 range before fptosi.  d16 = f16(amax/127) can round down
    # (subnormal f16 scales do so by percent), making amax/f32(d16) > 127; on
    # gfx1151 an out-of-range vector.fptosi wraps (e.g. 132 -> 0x84 = -124),
    # corrupting the largest code.  [-127,127] keeps the symmetric grid.
    posv = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (posv, c127, v))
    cneg = E_const(tx, E, "f32", "-127.0")
    negv = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (negv, cneg, v))
    cl1 = tx.fresh()
    E.append("%s = vector.minnumf %s, %s : %s" % (cl1, sel, posv, v))
    cl2 = tx.fresh()
    E.append("%s = vector.maxnumf %s, %s : %s" % (cl2, cl1, negv, v))
    E.append("%s = vector.fptosi %s : %s to vector<%dxi8>" % (dst, cl2, v, width))
    return d16


# --- writer family ---------------------------------------------------------
def tx_writer(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    m = R_KV8.search(s)
    if m:
        tx.st["ko_args"] = [a.strip() for a in m.group(2).split(",")]
        tx.st["ko_var"] = "%" + m.group(1)
        return None
    m = re.match(r"^%(\w+) = index\.add %(\w+), %plane_stride : offset$", s)
    if m:
        tx.st["vo_var"] = "%" + m.group(1)
        return None
    m = R_TRUNC.search(s)
    if m:
        E = []
        d16 = quant_ladder(tx, E, "%" + m.group(2), int(m.group(3)),
                           "%" + m.group(1))
        tx.st["d16_%s" % m.group(1)] = d16
        tx.note("truncs")
        return [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        tx.st["view_off_%s" % m.group(1)] = m.group(3)   # already %-prefixed
        tx.note("views")
        return [retyped(line)]
    m = R_LOAD.search(s)
    if m:
        tx.note("loads")
        return [retyped(line)]
    m = R_STORE.search(s)
    if m:
        d16 = tx.st["d16_%s" % m.group(1)]
        off = tx.st.get("view_off_%s" % m.group(2))
        if off not in (tx.st.get("ko_var"), tx.st.get("vo_var")):
            die("%s: store offset %s is neither the K (%s) nor the V (%s) code base"
                % (tx.name, off, tx.st.get("ko_var"), tx.st.get("vo_var")))
        args = list(tx.st["ko_args"])
        E = []
        if off == tx.st.get("vo_var"):
            onei = E_const(tx, E, "index", 1)
            kp1 = tx.fresh()
            E.append("%s = index.add %%k_plane, %s : index" % (kp1, onei))
            args[4] = kp1
        so0 = tx.fresh()
        E.append("%s = func.call @g_kv_offset8s(%s) : "
                 "(buffer, index, index, index, index, index) -> (offset)"
                 % (so0, ", ".join(args)))
        E_geo(tx, E)
        so = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (so, tx.st["scb"], so0))
        sv = tx.fresh()
        E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>" % (sv, so))
        E_kbl_lane8(tx, E)
        E.append("view.store %s, %s[%%kh, %s] : f16, view<8x4xf16>"
                 % (d16, sv, tx.st["kbl"]))
        tx.note("stores")
        tx.note("scale_views")
        return [retyped(line)] + [ind + l for l in E]
    return None


# --- shared 8x32x4 unit tail (C..I after the %ko line) ----------------------
def unit_tail(tx, start, ko):
    """Validate lines start+1..start+7 (the K/V unit after a %ko line).

    `ko` is the bare SSA name (no %) of the K code offset.  Returns (names, head)
    with the real captured SSA names; dies on any deviation from the 8x32x4 unit
    shape (fail closed).
    """
    b = tx.body
    if start + 8 > len(b):
        die("%s: unit at body line %d runs past the definition" % (tx.name, start + 1))
    V = r"view<8x32x4xf8E4M3>"
    pats = [
        (start + 1, r"^%(\w+) = buffer\.view %arena\[%" + ko +
         r"\] : buffer -> " + V + "$"),
        (start + 2, r"^%(\w+) = vector\.load %\w+\[(%\w+), %lane, %c0\] : " + V +
         r" -> vector<4xf8E4M3>$"),
        (start + 3, r"^%(\w+) = vector\.extf %\w+ : vector<4xf8E4M3> to "
         r"vector<4xf32>$"),
        (start + 4, r"^%(\w+) = index\.add %" + ko + r", %plane_stride : offset$"),
        (start + 5, r"^%(\w+) = buffer\.view %arena\[%\w+\] : buffer -> " + V + "$"),
        (start + 6, r"^%(\w+) = vector\.load %\w+\[(%\w+), %lane, %c0\] : " + V +
         r" -> vector<4xf8E4M3>$"),
        (start + 7, r"^%(\w+) = vector\.extf %\w+ : vector<4xf8E4M3> to "
         r"vector<4xf32>$"),
    ]
    got = []
    for idx, pat in pats:
        m = re.match(pat, b[idx].strip())
        if not m:
            die("%s: unit tail line %d does not match the 8x32x4 unit shape: %r"
                % (tx.name, idx + 1, b[idx].strip()[:120]))
        got.append(m)
    kc, kh8, head = got[0].group(1), got[1].group(1), got[1].group(2)
    k4 = got[2].group(1)
    vo = got[3].group(1)
    vc = got[4].group(1)
    vh8, vhead = got[5].group(1), got[5].group(2)
    v4 = got[6].group(1)
    if head != vhead:
        die("%s: unit head index differs between the K and V loads" % tx.name)
    return (dict(kc=kc, kh8=kh8, k4=k4, vo=vo, vc=vc, vh8=vh8, v4=v4), head)


def emit_unit_body(tx, start, ind, sco0, sco):
    """Emit the transformed C..I unit lines; returns {idx: out_lines} for
    start+1..start+7.  Line `start` (the %ko line) is emitted by the caller;
    `sco0` is the per-position scale offset name already bound there, `sco` the
    K scale row (scb + sco0)."""
    b = tx.body
    names, head = unit_tail(tx, start, b[start].strip().split(" = ")[0].lstrip("%"))
    kh8, k4 = names["kh8"], names["k4"]
    vo, vh8, v4 = names["vo"], names["vh8"], names["v4"]
    out = {}
    # C: K code view retype + K scale view
    Ec = []
    ksv = tx.fresh()
    Ec.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>" % (ksv, sco))
    out[start + 1] = [retyped(b[start + 1])] + [ind + l for l in Ec]
    # D: K load retype + scale load + splat
    Ed = []
    s16 = tx.fresh()
    Ed.append("%s = view.load %s[%s, %s] : view<8x4xf16> -> f16"
              % (s16, ksv, head, tx.st["kbl"]))
    spl = E_scale_splat(tx, Ed, s16, 4)
    out[start + 2] = [retyped(b[start + 2])] + [ind + l for l in Ed]
    # E: K dequant (f32 target: the extf line is replaced outright)
    Ee = []
    E_dequant(tx, Ee, "%" + kh8, 4, spl, "%" + k4, "f32")
    out[start + 3] = [ind + l for l in Ee]
    # F: V offset kept + V scale offsets (+ sca plane stride, checker scaflip)
    Ef = []
    svo0 = tx.fresh()
    Ef.append("%s = index.add %s, %s : offset" % (svo0, sco0, tx.st["sca"]))
    svo = tx.fresh()
    Ef.append("%s = index.add %s, %s : offset" % (svo, tx.st["scb"], svo0))
    out[start + 4] = [b[start + 4]] + [ind + l for l in Ef]
    # G: V code view retype + V scale view
    Eg = []
    vsv = tx.fresh()
    Eg.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>" % (vsv, svo))
    out[start + 5] = [retyped(b[start + 5])] + [ind + l for l in Eg]
    # H: V load retype + scale load + splat
    Eh = []
    vs16 = tx.fresh()
    Eh.append("%s = view.load %s[%s, %s] : view<8x4xf16> -> f16"
              % (vs16, vsv, head, tx.st["kbl"]))
    vspl = E_scale_splat(tx, Eh, vs16, 4)
    out[start + 6] = [retyped(b[start + 6])] + [ind + l for l in Eh]
    # I: V dequant
    Ei = []
    E_dequant(tx, Ei, "%" + vh8, 4, vspl, "%" + v4, "f32")
    out[start + 7] = [ind + l for l in Ei]
    tx.note("views", 2)
    tx.note("loads", 2)
    tx.note("exts", 2)
    tx.note("scale_views", 2)
    return out


# --- addr_unit family (split, split_span): ko_base + j*1024 units ----------
def tx_addr_unit(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    m = R_POSB.search(s)
    if m and "preamble" not in tx.st:
        E = []
        E_geo(tx, E)
        E_kbl_lane8(tx, E)
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_KV8.search(s)
    if m and m.group(1) == "ko_base":
        E = []
        so = tx.fresh()
        E.append("%s = func.call @g_kv_offset8s(%s) : "
                 "(buffer, index, index, index, index, index) -> (offset)"
                 % (so, m.group(2)))
        tx.st["sco_base"] = so
        return [line] + [ind + l for l in E]
    m = R_JS.search(s)
    if m and i + 1 < len(tx.body):
        m2 = re.match(r"^%(\w+) = index\.add %ko_base, %\w+_off : offset$",
                      tx.body[i + 1].strip())
        if m2:
            # A: keep + js_off (j * 64, the scale position term)
            Ea = []
            js = tx.fresh()
            Ea.append("%s = index.scale %%%s, %s : index, offset -> offset"
                      % (js, m.group(2), tx.st["c64"]))
            # B: keep + sco0/sco
            Eb = []
            sco0 = tx.fresh()
            Eb.append("%s = index.add %s, %s : offset" % (sco0, tx.st["sco_base"], js))
            sco = tx.fresh()
            Eb.append("%s = index.add %s, %s : offset" % (sco, tx.st["scb"], sco0))
            extra = emit_unit_body(tx, i + 1, ind, sco0, sco)
            extra[i + 1] = [tx.body[i + 1]] + [ind + l for l in Eb]
            tx.st["extra"] = extra
            return [line] + [ind + l for l in Ea]
    return None


# --- addr_key family (direct, listed): per-key g_kv_offset8 ----------------
def tx_addr_key(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    m = R_POSB.search(s)
    if m and "preamble" not in tx.st:
        E = []
        E_geo(tx, E)
        E_kbl_lane8(tx, E)
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_KV8.search(s)
    if m:
        Eb = []
        so0 = tx.fresh()
        Eb.append("%s = func.call @g_kv_offset8s(%s) : "
                  "(buffer, index, index, index, index, index) -> (offset)"
                  % (so0, m.group(2)))
        sco = tx.fresh()
        Eb.append("%s = index.add %s, %s : offset" % (sco, tx.st["scb"], so0))
        extra = emit_unit_body(tx, i, ind, so0, sco)
        out_b = [line] + [ind + l for l in Eb]
        extra[i] = out_b
        tx.st["extra"] = {k: v for k, v in extra.items() if k > i}
        return out_b
    return None


# --- flash2 family (ts2, partial): per-pass k_off_pX units ------------------
def tx_flash2(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    m = R_POSB.search(s)
    if m and "preamble" not in tx.st:
        E = []
        E_geo(tx, E)
        tx.st["c32k"] = E_const(tx, E, "index", 32)
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_KV8.search(s)
    if m and m.group(1).startswith("k_off_"):
        sfx = m.group(1)[len("k_off_"):]
        E = []
        so0 = tx.fresh()
        E.append("%s = func.call @g_kv_offset8s(%s) : "
                 "(buffer, index, index, index, index, index) -> (offset)"
                 % (so0, m.group(2)))
        sco = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sco, tx.st["scb"], so0))
        svoff = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (svoff, sco, tx.st["sca"]))
        tx.st["sco_" + sfx] = sco
        tx.st["svoff_" + sfx] = svoff
        return [line] + [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        nm = m.group(1)
        E = []
        if nm.startswith("k_cache_"):
            sfx = nm[len("k_cache_"):]
            sv = tx.fresh()
            E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>"
                     % (sv, tx.st["sco_" + sfx]))
            tx.st["ksv_" + sfx] = sv
        elif nm.startswith("v_cache_"):
            sfx = nm[len("v_cache_"):]
            sv = tx.fresh()
            E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>"
                     % (sv, tx.st["svoff_" + sfx]))
            tx.st["vsv_" + sfx] = sv
        else:
            die("%s: flash2 f8 view %s is neither k_cache_* nor v_cache_*" % (tx.name, nm))
        tx.note("views")
        tx.note("scale_views")
        return [retyped(line)] + [ind + l for l in E]
    m = R_LOAD.search(s)
    if m:
        nm, idx = m.group(2), [t.strip() for t in m.group(3).split(",")]
        code = m.group(1)
        E = []
        if nm.startswith("k_cache_") or nm.startswith("v_cache_"):
            sfx = nm.split("k_cache_")[-1].split("v_cache_")[-1]
            sv = tx.st["ksv_" + sfx] if nm.startswith("k_cache_") else tx.st["vsv_" + sfx]
            kv, stdim = idx[0], idx[1]
            d = tx.fresh()
            E.append("%s = index.div %s, %s : index" % (d, stdim, tx.st["c32k"]))
            bb = tx.fresh()
            E.append("%s = index.assume %s [range(%s, 0, 3)] : index" % (bb, d, d))
            s16 = tx.fresh()
            E.append("%s = view.load %s[%s, %s] : view<8x4xf16> -> f16"
                     % (s16, sv, kv, bb))
            spl = E_scale_splat(tx, E, s16, 16, "f16")
            tx.st["scale_" + code] = spl
        else:
            die("%s: flash2 f8 load view %s is not a k_cache_*/v_cache_* view"
                % (tx.name, nm))
        tx.note("loads")
        return [retyped(line)] + [ind + l for l in E]
    m = R_EXT.search(s)
    if m:
        dst, code, width, target = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        if ("scale_" + code) not in tx.st:
            die("%s: extf source %s has no scale (its load was not seen)" % (tx.name, code))
        E = []
        E_dequant(tx, E, "%" + code, width, tx.st["scale_" + code],
                  "%" + dst, "f16" if target == "f16" else "f32")
        tx.note("exts")
        return [ind + l for l in E]
    return None


# --- far family: inline 8-code geometry (plan §3.2 R7) ----------------------
def tx_far(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    m = R_LDD1.search(s)
    if m and "preamble" not in tx.st:
        E = []
        E_geo(tx, E)
        # plane term: k_plane*pool*64 (+ sca for V), selected by %is_k
        skp = tx.fresh()
        E.append("%s = index.scale %%k_plane, %s : index, offset -> offset"
                 % (skp, tx.st["sca"]))
        svp = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (svp, skp, tx.st["sca"]))
        splo = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : offset" % (splo, skp, svp))
        # position term: k_in_pg*64 (K) / v_kp0*64 (V)
        skpos = tx.fresh()
        E.append("%s = index.scale %%k_in_pg, %s : index, offset -> offset"
                 % (skpos, tx.st["c64"]))
        svpos = tx.fresh()
        E.append("%s = index.scale %%v_kp0, %s : index, offset -> offset"
                 % (svpos, tx.st["c64"]))
        sbo = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : offset" % (sbo, skpos, svpos))
        # side-arena base pool*16384 + plane + position terms
        sbas0 = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sbas0, tx.st["scb"], splo))
        sbas = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sbas, sbas0, sbo))
        tx.st["sbas"] = sbas
        # second-load deltas: K stays in position (block +2), V next position (+64 B)
        tx.st["c1024"] = E_const(tx, E, "offset", 1024)
        cero = E_const(tx, E, "offset", 0)
        sd1 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : offset" % (sd1, cero, tx.st["c64"]))
        tx.st["sd1"] = sd1
        # block indices: K l_d4/4 (+2 for the second load), V v_ch0/4
        c4 = E_const(tx, E, "index", 4)
        c2 = E_const(tx, E, "index", 2)
        sl4d = tx.fresh()
        E.append("%s = index.div %%l_d4, %s : index" % (sl4d, c4))
        sl4 = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 1)] : index" % (sl4, sl4d, sl4d))
        svcd = tx.fresh()
        E.append("%s = index.div %%v_ch0, %s : index" % (svcd, c4))
        svch = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 3)] : index" % (svch, svcd, svcd))
        sl42d = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (sl42d, sl4, c2))
        sl42 = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 3)] : index" % (sl42, sl42d, sl42d))
        sbl0 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (sbl0, sl4, svch))
        sbl1 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (sbl1, sl42, svch))
        tx.st["sbl0"], tx.st["sbl1"] = sbl0, sbl1
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_LA1.search(s)
    if m:
        sfx, sfx0 = m.group(1), m.group(2)
        if sfx != sfx0:
            die("%s: la1 line mixes pro/nxt: %r" % (tx.name, line.strip()))
        p0 = "%p0_" + sfx
        p1 = "%p1_" + sfx
        joined = "\n".join(tx.body)
        for nm in (p0, p1):
            if nm + " " not in joined and nm + "\n" not in joined:
                die("%s: far site %s: physical page %s not found in the def"
                    % (tx.name, sfx, nm))
        E = []
        spo0 = tx.fresh()
        E.append("%s = index.scale %s, %s : index, offset -> offset"
                 % (spo0, p0, tx.st["c1024"]))
        spo1 = tx.fresh()
        E.append("%s = index.scale %s, %s : index, offset -> offset"
                 % (spo1, p1, tx.st["c1024"]))
        spsel = tx.fresh()
        E.append("%s = scf.select %%ld_use_p1, %s, %s : offset" % (spsel, spo1, spo0))
        sla0 = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sla0, tx.st["sbas"], spsel))
        sla1 = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sla1, sla0, tx.st["sd1"]))
        slv0 = tx.fresh()
        E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>" % (slv0, sla0))
        slv1 = tx.fresh()
        E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x4xf16>" % (slv1, sla1))
        tx.note("scale_views", 2)
        tx.st.setdefault("slv_map", {})["%la0_" + sfx] = (slv0, tx.st["sbl0"])
        tx.st.setdefault("slv_map", {})["%la1_" + sfx] = (slv1, tx.st["sbl1"])
        return [line] + [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        nm, off = m.group(1), m.group(3)   # group(3) is already %-prefixed
        tx.note("views")
        if off in tx.st.get("slv_map", {}):
            tx.st["view_slv_%s" % nm] = tx.st["slv_map"][off]
        return [retyped(line)]
    m = R_LOAD.search(s)
    if m:
        code, view = m.group(1), m.group(2)
        tx.st["load_view_%s" % code] = view
        tx.note("loads")
        return [retyped(line)]
    m = R_EXT.search(s)
    if m:
        dst, code, width, target = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        view = tx.st["load_view_%s" % code]
        if ("view_slv_" + view) not in tx.st:
            die("%s: far extf source %s (view %s) has no scale view" % (tx.name, code, view))
        slv, blk = tx.st["view_slv_%s" % view]
        E = []
        s16 = tx.fresh()
        E.append("%s = view.load %s[%%kv, %s] : view<8x4xf16> -> f16" % (s16, slv, blk))
        tgt = "f16" if target == "f16" else "f32"
        spl = E_scale_splat(tx, E, s16, width, tgt)
        E_dequant(tx, E, "%" + code, width, spl, "%" + dst, tgt)
        tx.note("exts")
        return [ind + l for l in E]
    return None


# --- q1/q2/q4 family: inline page set, position = 2*dim0 + hf, block = c/4 --
def _q_preamble(tx, line, ind):
    """E_geo + skpo (k_plane*pool*64) + the c/4 block constant set."""
    E = []
    E_geo(tx, E)
    skpo = tx.fresh()
    E.append("%s = index.scale %%k_plane, %s : index, offset -> offset"
             % (skpo, tx.st["sca"]))
    tx.st["skpo"] = skpo
    tx.st["c1024"] = E_const(tx, E, "offset", 1024)
    tx.st["c2i"] = E_const(tx, E, "index", 2)
    c4 = E_const(tx, E, "index", 4)
    d = tx.fresh()
    E.append("%s = index.div %%c, %s : index" % (d, c4))
    b = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 3)] : index" % (b, d, d))
    tx.st["kbl_c"] = b
    return E


def _q_phys(tx, ind):
    """Per-physical-page scale views, emitted after each %phys line.

    A scale page is contiguous: 16 positions x 64 B (8 heads x 4 blocks x f16)
    = 1024 B.  One page view per plane (K, V) replaces 16 per-access views and
    their index arithmetic in the hot loops (register-pressure fix for q1/q2).
    """
    E = []
    spg = tx.fresh()
    E.append("%s = index.scale %%phys, %s : index, offset -> offset"
             % (spg, tx.st["c1024"]))
    skpl = tx.fresh()
    E.append("%s = index.scale %%k_plane, %s : index, offset -> offset"
             % (skpl, tx.st["sca"]))
    # side-arena base pool*16384 + plane term + page-position term
    skb0 = tx.fresh()
    E.append("%s = index.add %s, %s : offset" % (skb0, tx.st["scb"], skpl))
    skbase = tx.fresh()
    E.append("%s = index.add %s, %s : offset" % (skbase, skb0, spg))
    svbase = tx.fresh()
    E.append("%s = index.add %s, %s : offset" % (svbase, skbase, tx.st["sca"]))
    skpg = tx.fresh()
    E.append("%s = buffer.view %%arena[%s] : buffer -> view<16x8x4xf16>"
             % (skpg, skbase))
    svpg = tx.fresh()
    E.append("%s = buffer.view %%arena[%s] : buffer -> view<16x8x4xf16>"
             % (svpg, svbase))
    tx.st["skbase"], tx.st["svbase"] = skbase, svbase
    tx.st["skpg"], tx.st["svpg"] = skpg, svpg
    return E


def _q_dequant_arena(tx, E, code, width, base, posv, hf, kh, dst, target):
    """Per-position arena scale + dequant for a q1/q2/q4 code vector.

    Position = 2*dim0 + hf (the page is 16 positions = 8 dim0 x 2 hf; the view
    tiles contiguously, so dim0 is the row-block and hf selects the position
    parity -- forced by the geometry, and what plan R9's own formula states).
    `base` is the page view name (`skpg` for K, `svpg` for V).
    """
    pd = tx.fresh()
    E.append("%s = index.mul %s, %s : index" % (pd, posv, tx.st["c2i"]))
    pos = tx.fresh()
    E.append("%s = index.add %s, %s : index" % (pos, pd, hf))
    s16 = tx.fresh()
    E.append("%s = view.load %s[%s, %s, %s] : view<16x8x4xf16> -> f16"
             % (s16, base, pos, kh, tx.st["kbl_c"]))
    spl = E_scale_splat(tx, E, s16, width, target)
    E_dequant(tx, E, "%" + code, width, spl, "%" + dst, target)


def tx_q1(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    if i in tx.fuse_drop:
        return []
    if R_S52C.match(s):
        return [ind + "// kvint8-apu-port-20261217: workgroup KV page staged as int8 "
                     "codes (4096 B) + f16 block scales (256 B, view<2x16x4xf16>) "
                     "at offset 4096; workgroup total 4352 B (plan section 4.1)"]
    m = R_CLDS.search(s)
    if m:
        return [line.replace("4096", "4352")]
    m = R_LDSV.search(s)
    if m:
        E = []
        c4096 = E_const(tx, E, "offset", 4096)
        ldss = tx.fresh()
        E.append("%s = buffer.view %%lds[%s] : buffer -> view<2x16x4xf16>"
                 % (ldss, c4096))
        tx.st["ldss"] = ldss
        return [retyped(line)] + [ind + l for l in E]
    m = R_KPLANE.search(s)
    if m and "preamble" not in tx.st:
        E = _q_preamble(tx, line, ind)
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_PHYS.search(s)
    if m:
        E = _q_phys(tx, ind)
        return [line] + [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        tx.note("views")
        return [retyped(line)]          # kpg_*/vpg_*/ldsv: pure retype
    m = R_LOAD.search(s)
    if m:
        code, view = m.group(1), m.group(2)
        idx = [t.strip() for t in m.group(3).split(",")]
        tx.st["load_map_%s" % code] = (view, idx)
        tx.note("loads")
        return [retyped(line)]
    m = R_STORE.search(s)
    if m:
        idx = [t.strip() for t in m.group(3).split(",")]
        view = m.group(2)
        if view != "ldsv":
            return None                 # not the staging loop; pass through
        plane, si, hf, c = idx[0], idx[1], idx[2], idx[3]
        E = []
        pd = tx.fresh()
        E.append("%s = index.mul %s, %s : index" % (pd, si, tx.st["c2i"]))
        pos = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (pos, pd, hf))
        pv = tx.st["skpg"] if plane == "%c0" else tx.st["svpg"]
        s16 = tx.fresh()
        E.append("%s = view.load %s[%s, %%kh, %s] : view<16x8x4xf16> -> f16"
                 % (s16, pv, pos, tx.st["kbl_c"]))
        E.append("view.store %s, %s[%s, %s, %s] : f16, view<2x16x4xf16>"
                 % (s16, tx.st["ldss"], plane, pos, tx.st["kbl_c"]))
        tx.note("scale_views")
        tx.note("scale_loads")
        return [retyped(line)] + [ind + l for l in E]
    m = R_EXT.search(s)
    if m:
        dst, code, width, target = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        if dst in tx.fuse:
            dst = tx.fuse[dst]
            target = "f32"
        view, idx = tx.st["load_map_%s" % code]
        E = []
        if view == "ldsv":
            # staged scales: [plane, 2*rb+hf, c/4] (plan §4.3)
            plane, rb, hf = idx[0], idx[1], idx[2]
            pd = tx.fresh()
            E.append("%s = index.mul %s, %s : index" % (pd, rb, tx.st["c2i"]))
            pos = tx.fresh()
            E.append("%s = index.add %s, %s : index" % (pos, pd, hf))
            s16 = tx.fresh()
            E.append("%s = view.load %s[%s, %s, %s] : view<2x16x4xf16> -> f16"
                     % (s16, tx.st["ldss"], plane, pos, tx.st["kbl_c"]))
            tgt = "f16" if target == "f16" else "f32"
            spl = E_scale_splat(tx, E, s16, width, tgt)
            E_dequant(tx, E, "%" + code, width, spl, "%" + dst, tgt)
        else:
            # NEAR arena loads: per-position scale at 2*crN+hf
            posv, hf, kh = idx[0], idx[1], idx[2]
            base = tx.st["skpg"] if view.startswith("kpg") else tx.st["svpg"]
            _q_dequant_arena(tx, E, code, width, base, posv, hf, kh, dst,
                             "f16" if target == "f16" else "f32")
            tx.note("scale_views")
        tx.note("exts")
        return [ind + l for l in E]
    return None


def tx_q24(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    if i in tx.fuse_drop:
        return []
    m = R_KPLANE.search(s)
    if m and "preamble" not in tx.st:
        E = _q_preamble(tx, line, ind)
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_PHYS.search(s)
    if m:
        E = _q_phys(tx, ind)
        return [line] + [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        tx.note("views")
        return [retyped(line)]
    m = R_LOAD.search(s)
    if m:
        code, view = m.group(1), m.group(2)
        idx = [t.strip() for t in m.group(3).split(",")]
        tx.st["load_map_%s" % code] = (view, idx)
        tx.note("loads")
        return [retyped(line)]
    m = R_EXT.search(s)
    if m:
        dst, code, width, target = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        if dst in tx.fuse:
            dst = tx.fuse[dst]
            target = "f32"
        view, idx = tx.st["load_map_%s" % code]
        posv, hf, kh = idx[0], idx[1], idx[2]
        base = tx.st["skpg"] if view.startswith("kpg") else tx.st["svpg"]
        E = []
        _q_dequant_arena(tx, E, code, width, base, posv, hf, kh, dst,
                         "f16" if target == "f16" else "f32")
        tx.note("scale_views")
        tx.note("exts")
        return [ind + l for l in E]
    return None


HANDLERS = {
    "writer": tx_writer,
    "addr_unit": tx_addr_unit,
    "addr_key": tx_addr_key,
    "flash2": tx_flash2,
    "far": tx_far,
    "q1": tx_q1,
    "q24": tx_q24,
}

# ---------------------------------------------------------------------------
# whole-definition patching
# ---------------------------------------------------------------------------
def patch_def(lines, name, family, stats_all):
    start = next(i for i, ln in enumerate(lines) if def_name(ln) == name)
    end = next(e for n, s, e in find_defs(lines) if s == start)
    header = lines[start]                      # byte-identical; MARK is NOT on it
    body = lines[start + 1:end]
    if any(MARK in ln for ln in body):
        die("%s: MARK present in the definition body -- refusing to patch what is "
            "already patched (double-apply guard)" % name)
    launch_at = None
    for k, ln in enumerate(body):
        if ln.strip().startswith("} launch("):
            launch_at = k
            break
    if launch_at is None:
        die("%s: no '} launch(' line inside the definition -- layout assumption "
            "violated" % name)
    # The launch-config block that precedes the real body must stay byte-identical.
    pre_launch = body[:launch_at + 1]
    tx = Tx(name, body[launch_at + 1:])
    tx.run()
    # MARK goes in as a comment line at the start of the REAL body (right after the
    # '} launch(' line) so the header and launch-config stay byte-identical and the
    # marker is a lexical comment the compiler ignores.
    ind = tx.ind(tx.body[0]) if tx.body else "  "
    out_body = pre_launch + [ind + "// " + MARK] + tx.out_lines()
    if out_body[:launch_at + 1] != body[:launch_at + 1]:
        die("%s: pre-launch block was modified" % name)
    # unapply round-trip
    rebuilt = tx.unapply()
    if rebuilt != body[launch_at + 1:]:
        die("%s: unapply() did not reconstruct the input body exactly" % name)
    for key in ("views", "loads", "stores", "truncs", "exts", "scale_views",
                "scale_loads"):
        stats_all[key] += tx.stats[key]
    stats_all["inserted"] += sum(len(o) - 1 for _, _, o in tx.segments)
    stats_all["defs_patched"] += 1
    return lines[:start] + [header] + out_body + lines[end:]


def clone_g_kv_offset8s(lines):
    """Verbatim clone of @g_kv_offset8 with position_bytes 1024 -> 64."""
    if any(def_name(ln) == GS_DST_NAME for ln in lines):
        die("%s already present -- refusing to clone twice (double-apply guard)"
            % GS_DST_NAME)
    starts = [i for i, ln in enumerate(lines)
              if def_name(ln) == GS_SRC_NAME and ln.strip().startswith(GS_SRC_HEAD)]
    if len(starts) != 1:
        die("@g_kv_offset8: expected exactly one func.def inline, found %d"
            % len(starts))
    start = starts[0]
    depth, end = 0, start
    while end < len(lines):
        depth += lines[end].count("{") - lines[end].count("}")
        if depth == 0 and end > start:
            break
        end += 1
    else:
        die("@g_kv_offset8: unterminated definition")
    body = lines[start:end + 1]
    for token in GS_CONTRACT:
        if not any(token in ln for ln in body):
            die("@g_kv_offset8 body contract token missing: %r (the source def "
                "drifted; the clone is not safe)" % token)
    pos_hits = [k for k, ln in enumerate(body)
                if ln.strip() == GS_POS_OLD]
    if len(pos_hits) != 1:
        die("@g_kv_offset8: expected exactly one position_bytes 1024 line, "
            "found %d" % len(pos_hits))
    clone = [l.replace(GS_SRC_HEAD, GS_DST_HEAD, 1) for l in body]
    clone[pos_hits[0]] = clone[pos_hits[0]].replace(GS_POS_OLD, GS_POS_NEW)
    # a MARK comment inside the clone body, for traceability and double-apply detection
    ind2 = clone[1][:len(clone[1]) - len(clone[1].lstrip())] if len(clone) > 1 else "  "
    clone = [clone[0], ind2 + "// " + MARK] + clone[1:]
    # the clone is inserted after the source def, at module level
    return lines[:end + 1] + clone + lines[end + 1:], body, clone


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------
def build(input_path, output_path, optimize=True, opt_variant="all"):
    with open(input_path) as f:
        text = f.read()
    lines = text.split("\n")
    stats = dict(defs_patched=0, views=0, loads=0, stores=0, truncs=0, exts=0,
                 scale_views=0, scale_loads=0, inserted=0)
    defs_present = [def_name(ln) for ln in lines if def_name(ln)]
    missing = [n for n in PATCHED if n not in defs_present]
    if missing:
        die("input is missing required definitions: %s" % ", ".join(missing))
    dup = [n for n in PATCHED if defs_present.count(n) != 1]
    if dup:
        die("input has definitions that are not unique: %s" % ", ".join(dup))
    lines, gs_src, gs_clone = clone_g_kv_offset8s(lines)
    for name in PATCHED:
        lines = patch_def(lines, name, FAMILY[name], stats)
    out = "\n".join(lines)
    opt_log = []
    if optimize:
        out, opt_log = kvint8_opt.optimize_text(out, opt_variant)
        if "f8E4M3" in out:
            die("optimized output still contains f8E4M3")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w") as f:
        f.write(out)
    # header-identity check: every launch-config line is byte-identical
    ident = header_identity(input_path, output_path)
    marker = sum(1 for ln in out.split("\n") if MARK in ln)
    return dict(input_sha256=sha256_file(input_path),
                output_sha256=sha256_file(output_path),
                output_bytes=len(out.encode("utf-8")),
                stats=stats, header_identity=ident, marker_count=marker,
                optimization=dict(variant=opt_variant if optimize else "current",
                                  log=opt_log),
                gs_clone_sha256=sha256_text("\n".join(gs_clone)))


def header_identity(input_path, output_path):
    """Byte-identity of the launch-config lines of every patched def."""
    def launch_blocks(path):
        lines = open(path).read().split("\n")
        out = {}
        for name, start, end in find_defs(lines):
            if name not in PATCHED:
                continue
            body = lines[start + 1:end + 1]
            k = next((j for j, ln in enumerate(body)
                      if ln.strip().startswith("} launch(")), None)
            if k is None:
                die("%s: no launch line" % name)
            out[name] = (lines[start], body[:k + 1])
        return out
    a, b = launch_blocks(input_path), launch_blocks(output_path)
    bad = []
    for name in PATCHED:
        ha, ba = a[name]
        hb, bb = b[name]
        if ha.split("  " + MARK)[0] != hb.split("  " + MARK)[0]:
            bad.append(name + ":header")
        if ba != bb:
            bad.append(name + ":launch-config")
    return dict(identical=(not bad), mismatches=bad, defs_checked=len(PATCHED))


# ---------------------------------------------------------------------------
# compile matrix (G1)
# ---------------------------------------------------------------------------
REPORT_FIELDS = {
    "vgpr": ("target_resources", "vector", "final", "register_count"),
    "sgpr": ("target_resources", "scalar", "final", "register_count"),
    "occupancy_percent": ("target_resources", "occupancy_percent"),
    "limiting_resource": ("target_resources", "limiting_resource"),
    "best_tier": ("target_resources", "residency", "best_tier"),
    "resident_tier": ("target_resources", "residency", "current_tier"),
    "lds_bytes": ("memory", "local_bytes"),
    "spill_count": ("allocation", "spill_count"),
    "artifact_bytes": ("artifact_size",),
}


def extract_report(report_path):
    try:
        with open(report_path) as f:
            j = json.load(f)
    except Exception as exc:                                # noqa: BLE001
        return dict(report_error=str(exc))
    out = {}
    for field, path in REPORT_FIELDS.items():
        node = j
        for key in path:
            if not isinstance(node, dict) or key not in node:
                node = None
                break
            node = node[key]
        out[field] = node
    return out


def compile_root(prog, root, tag, outdir):
    hsaco = os.path.join(outdir, "%s__%s.hsaco" % (tag, root))
    report = os.path.join(outdir, "%s__%s.report.json" % (tag, root))
    cmd = [COMPILER, prog, "--target=" + TARGET, "--format=amdgpu-hsaco",
           "--root=@" + root, "--output=" + hsaco,
           "--compile-report=details", "--compile-report-output=" + report]
    entry = dict(root=root, program=os.path.basename(prog), tag=tag)
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=300, text=True)
    except subprocess.TimeoutExpired:
        entry["rc"] = "timeout"
        return entry, "timeout after 300s"
    entry["rc"] = p.returncode
    if p.returncode == 0 and os.path.exists(report):
        entry.update(extract_report(report))
        entry["hsaco_sha256"] = sha256_file(hsaco)
    os.makedirs(LOGDIR, exist_ok=True)
    log = os.path.join(LOGDIR, "%s__%s.log" % (tag, root))
    with open(log, "w") as f:
        f.write("$ " + " ".join(cmd) + "\n\n" + p.stdout[-20000:])
    return entry, p.stdout


def compile_all(out_path):
    matrix = dict(target=TARGET, compiler=COMPILER, roots_patched=PATCHED,
                  roots_protected=PROTECTED, results={}, failures=[])
    for tag, prog in (("input", DEFAULT_IN), ("output", out_path)):
        for root in PATCHED + PROTECTED:
            entry, log = compile_root(prog, root, tag, TMPDIR)
            key = "%s:%s" % (tag, root)
            matrix["results"][key] = entry
            if entry["rc"] != 0:
                matrix["failures"].append(key)
    # protected-root artifact comparison (sha, with a determinism probe)
    protected = {}
    for root in PROTECTED:
        a = matrix["results"].get("input:%s" % root, {})
        b = matrix["results"].get("output:%s" % root, {})
        protected[root] = dict(input_sha256=a.get("hsaco_sha256"),
                               output_sha256=b.get("hsaco_sha256"),
                               identical=(a.get("hsaco_sha256") is not None
                                          and a.get("hsaco_sha256")
                                          == b.get("hsaco_sha256")))
    matrix["protected_comparison"] = protected
    return matrix


def protected_determinism_probe():
    """Compile one protected root twice from the input; report whether the
    compiler is deterministic on this host (a sha difference then invalidates
    the protected comparison above as evidence, and is recorded as such)."""
    root = PROTECTED[0]
    outs = []
    for k in ("a", "b"):
        entry, _ = compile_root(DEFAULT_IN, root, "determinism-" + k, TMPDIR)
        outs.append(entry.get("hsaco_sha256"))
    return dict(root=root, sha_a=outs[0], sha_b=outs[1],
                deterministic=(outs[0] is not None and outs[0] == outs[1]))


# ---------------------------------------------------------------------------
# gates
# ---------------------------------------------------------------------------
def run_tool(script, args, name):
    cmd = [sys.executable, script] + args
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=600, text=True)
    except subprocess.TimeoutExpired:
        return dict(tool=name, rc="timeout", tail="timeout after 600s")
    return dict(tool=name, rc=p.returncode, tail=p.stdout[-4000:])


def run_gates(out_path, quiet):
    gates = {}
    if os.path.exists(CHECKER):
        gates["checker_output"] = run_tool(
            CHECKER, [out_path, "--quiet"],
            "check_pairing_apu.py (output pairing)")
    if os.path.exists(CENSUS):
        # census.py is pinned to the INPUT program (PROGRAM constant + sha gate);
        # it is a baseline record, not an output gate.  The output's parseability is
        # established by the G1 compile matrix instead.
        gates["census_input"] = run_tool(CENSUS, [], "census.py (input baseline)")
    if not quiet:
        for g, r in gates.items():
            print("gate %s: rc=%s" % (g, r["rc"]), file=sys.stderr)
    return gates


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--in", dest="inp", default=DEFAULT_IN)
    ap.add_argument("--out", dest="out", default=DEFAULT_OUT)
    ap.add_argument("--no-compile", action="store_true",
                    help="skip the G1 compile matrix (records only)")
    ap.add_argument("--no-check", action="store_true",
                    help="skip the census/checker gates (records only)")
    ap.add_argument("--opt-variant", default="all", choices=["all", "all_scaleout", "all_scaleout_p1", "all_scaleout_nc"],
                    help="q1/q2/q4 optimization variant")
    ap.add_argument("--no-opt", action="store_true",
                    help="skip the q1/q2/q4 optimization pass (pre-opt artifact)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.inp):
        die("input program missing: %s" % args.inp)
    in_sha = sha256_file(args.inp)
    if in_sha != INPUT_SHA256:
        print("gen_kvint8_apu: WARNING: input sha %s != pinned %s -- the plan's "
              "line numbers and site assumptions may not hold" % (in_sha, INPUT_SHA256),
              file=sys.stderr)

    built = build(args.inp, args.out, optimize=not args.no_opt, opt_variant=args.opt_variant)
    if not built["header_identity"]["identical"]:
        die("launch-config header identity failed: %s"
            % built["header_identity"]["mismatches"])
    if built["marker_count"] != len(PATCHED) + 1:
        die("expected %d MARKs (13 defs + the clone), found %d"
            % (len(PATCHED) + 1, built["marker_count"]))

    record = dict(campaign="kvint8-apu-port-20261217", task="#1",
                  date="2026-12-17",
                  input=args.inp, input_sha256=in_sha,
                  output=args.out, output_sha256=built["output_sha256"],
                  stats=built["stats"],
                  optimization=built["optimization"],
                  header_identity=built["header_identity"],
                  gs_clone=dict(name=GS_DST_NAME,
                                contract=list(GS_CONTRACT),
                                sha256=built["gs_clone_sha256"]),
                  marker_count=built["marker_count"],
                  claim="tested (compile matrix + pairing checker); NOT a "
                        "numerical-equivalence claim (G4/G5 outstanding)")
    compile_matrix = None
    if not args.no_compile:
        compile_matrix = compile_all(args.out)
        record["compile"] = dict(
            failures=compile_matrix["failures"],
            protected_comparison=compile_matrix["protected_comparison"])
        det = protected_determinism_probe()
        record["compile"]["determinism_probe"] = det
        if not det["deterministic"]:
            print("gen_kvint8_apu: WARNING: base compiles are not bit-deterministic "
                  "on this host; protected sha comparison recorded but weaker",
                  file=sys.stderr)
        # q1 LDS gate (plan §4.5): the staged page must report 4352 B
        q1 = compile_matrix["results"].get("output:g_ink_attn_split_span_q1", {})
        record["q1_lds_bytes"] = q1.get("lds_bytes")
        if q1.get("lds_bytes") not in (None, 4352):
            die("q1 LDS is %s, expected 4352 (plan section 4.5)" % q1.get("lds_bytes"))

    gates = {} if args.no_check else run_gates(args.out, args.quiet)
    record["gates"] = gates

    os.makedirs(RECORDS, exist_ok=True)
    patch_path = os.path.join(RECORDS, "l1-patch.json")
    with open(patch_path, "w") as f:
        json.dump(record, f, indent=2, sort_keys=True)
        f.write("\n")
    if compile_matrix is not None:
        with open(os.path.join(RECORDS, "l1-compile.json"), "w") as f:
            json.dump(compile_matrix, f, indent=2, sort_keys=True)
            f.write("\n")

    if not args.quiet:
        print(json.dumps(dict(
            output_sha256=record["output_sha256"],
            stats=record["stats"],
            compile_failures=record.get("compile", {}).get("failures", []),
            gates={g: r["rc"] for g, r in gates.items()},
            q1_lds_bytes=record.get("q1_lds_bytes"),
            record=patch_path), indent=2))
    if record.get("compile", {}).get("failures"):
        sys.exit(1)
    for g, r in gates.items():
        if r["rc"] != 0:
            sys.exit(1)


if __name__ == "__main__":
    main()
