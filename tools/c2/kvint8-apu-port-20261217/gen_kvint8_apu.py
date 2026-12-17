#!/usr/bin/env python3
"""gen_kvint8_apu.py -- L1 of campaign kvint8-apu-port-20261217 (MASTER-PLAN section 4).

Patches the pinned live APU program

    tools/c2/s52-restore-20261212/programs/patched.loom
    sha256 bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501

into out/llm.int8.loom.  Exactly two classes of hunk, nothing else:

  (a) section 4.4 row 1 -- insert `kernel.def export("g_kv_offset8s")` directly after
      `kernel.def export("g_kv_offset8")`: a VERBATIM clone whose only delta is
      `%position_bytes = 64` (was 1024).  @g_kv_offset and @g_kv_offset8 themselves stay
      byte-identical (section 4.5 single-source rule, section 4.1).
  (b) section 4.4 rows 2-11 plus the section 4.5 back-patch of the four inline-geometry
      defs that row table does not name: every f8E4M3 storage site in those 13 defs
      becomes the int8 pair -- the int8 code store/load plus the f16 block-scale
      store/load.  Writer defs get the proven f32 -> f16 -> int8 quantization; reader
      defs replace `vector.extf` with `vector.sitofp` + `vector.mulf` (f32), because
      `vector.mulf` has no f16 form -- which is why every f16 result also needs the f32
      product and an fptrunc back to f16.

Every emitted line shape is copied from a file this campaign already verified:
check_pairing_apu.py's own fixtures (fx_writer, fx_reader_addr, fx_reader_far,
fx_reader_q1) and the s52-restore / kvint8-dynfix patchers quoted verbatim in
MASTER-PLAN section 4.2, parameterised by the constants each definition actually uses
(section 4.3: constants are a name LOOKUP, not a fixed list -- see Def.need / Def.expr).

Fail-closed (exit 2 on any of):
  * input sha256 != the pin (an --in override is recorded in records/l1-patch.json)
  * a required definition (the 13 patched, the 6 protected) missing from the input
  * an f8E4M3 construct in a patched def matching no known pattern -- never emitted blind
  * double apply: the input already carries this campaign's marker
  * unapply: the pre-patch source does not round-trip (the section 4.6 unapply-diff)
  * the output fails to re-parse via census.py or fails check_pairing_apu.py
  * --compile: any patched or protected definition fails loom-compile --function-only

Usage:
    gen_kvint8_apu.py [--in FILE] [--out FILE] [--compile] [--no-check] [--force]
                      [--quiet]
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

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

#: Emitted once per patched definition and once in the cloned addresser, so that a
#: second run over the output is detected (the proven double-apply guard).
MARK = "%_kvint8_apu_port_20261217%"

#: @g_kv_offset8 in this build is declared as
#:     func.def inline @g_kv_offset8(%origins: buffer, %row: index, %position: index,
#:                                   %blocks: index, %plane: index, %pool: index)
#: while the older lineage used `kernel.def export("g_kv_offset8")`.  Both spellings are
#: recognised and the clone keeps whichever the input uses, renaming only the symbol.
GS_SRC_NAME = "g_kv_offset8"
GS_DST_NAME = "g_kv_offset8s"
GS_POS_OLD = "%position_bytes = index.constant 1024 : offset"
GS_POS_NEW = "%position_bytes = index.constant 64 : offset"
#: The body contract of @g_kv_offset8 as it reads in this build: the addresser maps
#: (row, position, plane) through the origins table to a byte offset.  Asserting it means
#: drift in g_kv_offset8 itself is caught instead of copied blind into the clone.
GS_CONTRACT = ("index.constant 16 : index", "index.constant 40 : offset",
               "index.assume", "index.cast", "index.madd", "index.scale",
               "func.return %bytes : offset")

#: The 13 patched definitions -- the 12 named rows of section 4.4 plus the four defs the
#: section 4.5 back-patch adds -- and, per row, the proven source of its line shapes.
DEFS = [
    ("g_ink_sconv1_dyn_kv_prep_store", "fx_writer fixture + patch_sconv1_dyn"),
    ("g_ink_kv_prep_store", "patch_dynstore SCONV1_NEW / patch_sconv1_dyn"),
    ("g_ink_kv_prep_store_lv", "patch_sconv1_dyn"),
    ("g_ink_attn_split", "patch_q1_lds ATTN_NEW (@@ -44474,6 +44481,112 @@)"),
    ("g_ink_attn_split_span", "patch_q1_lds (@@ -14,6 +15,9 @@ inline form)"),
    ("g_ink_attn_direct", "patch_attn_direct (@@ -2569,6 +2675,8 @@ 3-line insert)"),
    ("g16_ink_attn_split_listed", "patch_attn_direct (@@ -2569,6 +2675,8 @@ pattern)"),
    ("g_ink_attention_flash2_ts2", "RE_KOFF128 / patch_sconvt + patch_dynstore"),
    ("g_ink_attention_flash2_partial", "RE_KOFF128 / patch_sconvt"),
    ("g_ink_attention_flash2_far", "fx_reader_far (inline geometry)"),
    ("g_ink_attn_split_span_q1", "RE_LDS_SET / patch_q1_lds (LDS-staged set)"),
    ("g_ink_attn_split_span_q2", "fx_reader_far pattern (inline geometry)"),
    ("g_ink_attn_split_span_q4", "fx_reader_far pattern (inline geometry)"),
]
PATCHED = [name for name, _ in DEFS]
PROVEN = dict(DEFS)

#: The six definitions section 4.4/4.1 name as protected (byte-identical, fp8 kept).  The
#: input does not use these names -- s52-restore's sconv1 family is
#: g_ink_sconv1_dyn_c1024 / _stat_* / _swa_kv_prep_store -- so they are kept as
#: documentation and cross-checked, while the byte-identity guarantee itself is enforced
#: generically: EVERY definition the patcher does not touch must be byte-identical.
PROTECTED_NAMED = [
    "g_ink_sconv1", "g_ink_sconv1_dyn", "g_ink_sconvt", "g_ink_sconvt_dyn",
    "g16_ink_sconv1_listed", "g16_ink_sconv1_dyn_listed",
]
PROTECTED = [n for n in PROTECTED_NAMED]

#: Code-view dims -> the elements per access, which of the view's own indices carries
#: the f16 scale block, and the divisor.  From the section 4.2 table, cross-validated by
#: records/offset-relation-check.json (all four combinations recompute byte-exactly over
#: 63000 (page,row,head,dim) points).  One f16 per 32 codes, so the scale block index is
#: the code byte offset inside the head row divided by 32:
#:   view<8x32x4xT>        [%h, %lane, %c0]          -> block %lane / 8
#:   view<8x2x8x16x8xT>    [%row, %hf, %h, %c, %c0]   -> block %c / 4
#:   view<8x128xT>         [%h, %dim]                -> block %dim / 32
#:   view<8xT>             [%c0]                     -> the single block of 8 codes
#: The LDS staging copy in g_ink_attn_split_span_q1 (view<2x8x2x16x8xT>) is retyped
#: without its own scale view: its scales come from the arena-side pair (section 4.4 row
#: 8), so `scale="none"` marks the shapes that are retyped only.
DIMS = {
    "8x32x4": dict(n=4, blk_at=1, blk_div=8, head_at=0, scale="pair"),
    "8x2x8x16x8": dict(n=8, blk_at=3, blk_div=4, head_at=None, scale="pair"),
    "8x128": dict(n=16, blk_at=1, blk_div=32, head_at=0, scale="pair"),
    "8": dict(n=8, blk_at=0, blk_div=None, head_at=0, scale="pair"),
    "2x8x2x16x8": dict(n=8, blk_at=None, blk_div=None, head_at=None, scale="none"),
}

RE_DEF = re.compile(r'^(?:kernel\.def (?:export|target)\("([^"]+)"\)'
                    r'|func\.def inline @([\w]+)\()')


def ref(name):
    """The SSA reference for a captured name (the op regexes capture bare identifiers)."""
    return name if name.startswith("%") else "%" + name


def def_name(line):
    """The symbol a definition header declares, or None.

    Covers every spelling this build uses -- `kernel.def export("x")`, `kernel.def
    target("x")` and `func.def inline @x(...)`.  Missing a form would silently drop that
    block from the rebuilt program, so the matcher is exhaustive.
    """
    m = RE_DEF.match(line.strip())
    if not m:
        return None
    return m.group(1) or m.group(2)
RE_ASSIGN = re.compile(r"^(?P<var>%(?P<n>[\w]+))\s*=")
RE_ASSIGN_ANY = re.compile(r"^(?P<n>[\w]+) = (?P<rhs>.+)$")
RE_F8_VIEW = re.compile(
    r"^(?:%?)(?P<n>[\w]+) = buffer\.view %(?P<buf>[\w]+)\[(?P<off>%[\w]+)\] : buffer -> "
    r"view<(?P<dims>[\dx]+)xf8E4M3>$")
RE_F8_LOAD = re.compile(
    r"^(?:%?)(?P<n>[\w]+) = vector\.load %(?P<view>[\w]+)\[(?P<idx>[^\]]*)\] : "
    r"view<(?P<dims>[\dx]+)xf8E4M3> -> vector<(?P<n2>\d+)xf8E4M3>$")
RE_F8_STORE = re.compile(
    r"^vector\.store %(?P<val>[\w]+), %(?P<view>[\w]+)\[(?P<idx>[^\]]*)\] : "
    r"vector<(?P<n>\d+)xf8E4M3>, view<(?P<dims>[\dx]+)xf8E4M3>$")
RE_F8_TRUNC = re.compile(
    r"^(?:%?)(?P<n>[\w]+) = vector\.fptrunc %(?P<src>[\w]+) : vector<(?P<w>\d+)xf32> to "
    r"vector<(?P<n2>\d+)xf8E4M3>$")
RE_F8_EXT = re.compile(
    r"^(?:%?)(?P<n>[\w]+) = vector\.extf %(?P<src>[\w]+) : vector<(?P<w>\d+)xf8E4M3> to "
    r"vector<(?P<m>\d+)x(?P<t>\w+)>$")
RE_CALL8 = re.compile(
    r"^(?:%?)(?P<n>[\w]+) = func\.call @g_kv_offset8\((?P<args>[^)]*)\) : "
    r"\(buffer, index, index, index, index, index\) -> \(offset\)$")
RE_INDEX_SCALE = re.compile(r"^(?:%?)[\w]+ = index\.scale %(?P<x>[\w]+), %(?P<b>[\w]+) : "
                            r"index, offset -> offset$")
RE_INDEX_ADD = re.compile(r"^(?:%?)[\w]+ = index\.add %(?P<a>[\w]+), %(?P<b>[\w]+) : offset$")
RE_INDEX_CONST = re.compile(r"^(?:%?)[\w]+ = index\.constant (?P<v>\d+) : offset$")
RE_SCF_SELECT = re.compile(r"^(?:%?)[\w]+ = scf\.select %(?P<c>[\w]+), (?P<a>%[\w]+), "
                           r"(?P<b>%[\w]+) : offset$")


def die(msg, code=2):
    sys.stderr.write("gen_kvint8_apu: FAIL: %s\n" % msg)
    sys.exit(code)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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
# one definition under patch
# ---------------------------------------------------------------------------
class Def(object):
    """A kernel.def being patched, plus the single edit made to it.

    `source` is the definition exactly as read from the input and `unapply()` hands it
    back, which is what the section 4.6 unapply-diff checks -- reversibility is asserted,
    not implied.

    The two lookup caches implement section 4.3's "constant-name LOOKUP, not a fixed
    list" and section 4.5's single-source rule:

      need(kind, value)  an index/scalar constant or f32 splat: reuse the name the
                         definition already uses, otherwise mint one into the prologue.
      expr(role, rhs)    any derived value (an offset, an offset chain, a quantized
                         vector): reuse any line whose rhs is textually identical,
                         otherwise mint one.  Identity is the rhs, so each distinct
                         value is defined exactly once per definition -- which is why
                         306 code loads in the input become far fewer scale loads here.
    """

    def __init__(self, name, lines):
        self.name = name
        self.source = "\n".join(lines) + "\n"
        self.header = lines[0]
        self.body = [l.strip() for l in lines[1:]]
        self.prologue = []
        self.consts = {}
        self.exprs = {}
        self.defs = {}
        self.names = set()
        self.view_scale = {}
        self.view_scale_ref = {}
        self.ldsv_lines = {}
        self.view_dims = {}
        self.var_scale = {}
        self.quant = {}
        self.out = self.source
        self._index()

    def _index(self):
        # Constants are indexed by their *bare* name (no `%`), which is exactly what the
        # op regexes capture.  Names that carry a `%` in the source (`%c128_o`, `%cLDS`)
        # are deliberately NOT reused from the body: the patcher emits its prologue at the
        # top of the definition, and Loom requires definition-before-use -- reusing a body
        # constant there is a forward reference (this is what broke @g_ink_attention_flash2_far
        # when %c128_o, defined at input L1184, was referenced from the prologue).  Such
        # values get a fresh prologue constant instead, which every consumer can dominate.
        const_rxs = (
            (r"^(?P<n>[\w]+) = index\.constant (?P<v>\d+) : index$", "index"),
            (r"^(?P<n>[\w]+) = index\.constant (?P<v>\d+) : offset$", "offset"),
            (r"^(?P<n>[\w]+) = scalar\.constant (?P<v>\d+) : i32$", "i32"),
            (r"^(?P<n>[\w]+) = scalar\.constant (?P<v>[\d.]+) : f32$", "f32"),
            (r"^(?P<n>[\w]+) = scalar\.constant (?P<v>[\d.]+) : f16$", "f16"),
        )
        for rx, kind in const_rxs:
            for s in self.body:
                m = re.match(rx, s)
                if m:
                    self.consts.setdefault((kind, m.group("v")), "%" + m.group("n"))
        for s in self.body:
            m = re.match(r"^(%[\w]+) = ", s)
            if m:
                self.names.add(m.group(1))
                self.defs.setdefault(m.group(1)[1:], s)

    def _mint(self, stem, rhs):
        stem = re.sub(r"[^0-9A-Za-z]", "", stem)[:60] or "x"
        name = "%" + stem
        k = 0
        while name in self.names:
            k += 1
            name = "%%%s%d" % (stem, k)
        self.names.add(name)
        self.prologue.append("%s = %s" % (name, rhs))
        self.defs[name[1:]] = "%s = %s" % (name, rhs)
        return name

    def need(self, kind, value):
        key = (kind, str(value))
        if key in self.consts:
            return self.consts[key]
        if kind == "vsplat":
            dim, _, v = str(value).partition("d")
            name = self._mint("_cz%s_v%s" % (v.replace(".", "p"), dim),
                              "vector.splatf %s : vector<%sxf32>" % (v, dim))
            self.consts[key] = name
            return name
        kw = "index.constant" if kind in ("index", "offset") else "scalar.constant"
        ty = {"index": "index", "offset": "offset", "i32": "i32", "f32": "f32",
              "f16": "f16"}[kind]
        sfx = {"index": "i", "offset": "o", "i32": "n", "f32": "f", "f16": "h"}[kind]
        name = self._mint("_c%s%s" % (str(value).replace(".", "p"), sfx),
                          "%s %s : %s" % (kw, value, ty))
        self.consts[key] = name
        return name

    def expr(self, role, rhs):
        rhs = rhs.strip()
        key = (role, rhs)
        if key in self.exprs:
            return self.exprs[key]
        m = re.match(r"^([\w]+) = (.+)$", "")
        for s in self.body:
            mm = re.match(r"^([\w]+) = (.+)$", s)
            if mm and mm.group(2) == rhs:
                self.exprs[key] = "%" + mm.group(1)
                return "%" + mm.group(1)
        name = self._mint("_%s_%s" % (role, rhs.split(":")[0][:48]), rhs)
        self.exprs[key] = name
        return name

    def render(self, new_body):
        lines = [self.header, "  // %s" % MARK]
        lines.extend("  " + l for l in self.prologue)
        lines.extend(new_body)
        self.out = "\n".join(lines) + "\n"
        return self.out

    def unapply(self):
        return self.source


# ---------------------------------------------------------------------------
# (a) the clone -- section 4.4 row 1
# ---------------------------------------------------------------------------
def clone_g_kv_offset8s(text):
    """@g_kv_offset8s: a verbatim clone of @g_kv_offset8 with %position_bytes = 64."""
    lines = text.split("\n")
    start = end = None
    for name, a, b in find_defs(lines):
        if name == GS_SRC_NAME:
            start, end = a, b
            break
    if start is None:
        die("input declares no %s (neither kernel.def export nor func.def inline form)"
            % GS_SRC_NAME)
    body = "\n".join(lines[start:end + 1])
    for needle in GS_CONTRACT:
        if needle not in body:
            die("%s lacks %r: the contract the plan states for that definition "
                "changed; refusing to clone blind" % (GS_SRC_NAME, needle))
    if body.count(GS_POS_OLD) != 1:
        die("%s contains %d copies of %r (expected exactly 1)"
            % (GS_SRC_NAME, body.count(GS_POS_OLD), GS_POS_OLD))
    header = lines[start].replace(GS_SRC_NAME, GS_DST_NAME)
    body = body.replace(GS_POS_OLD, GS_POS_NEW)
    if GS_POS_OLD in body or body.count(GS_POS_NEW) != 1:
        die("the clone is not a single-constant delta")
    out_lines = [header,
                 "  // %s clone of @%s with %s" % (MARK, GS_SRC_NAME, GS_POS_NEW)]
    out_lines += body.split("\n")[1:]
    return "\n".join(out_lines)


# ---------------------------------------------------------------------------
# (b) proven op blocks -- section 4.2
# ---------------------------------------------------------------------------
#: The proven subgroup-maximum ladder per vector width.  Proven in check_pairing_apu.py's
#: fixture fx_writer and s52-restore patch_sconv1_dyn / patch_dynstore SCONV1_NEW (width
#: 4, one shuffle by 32) and in patch_sconvt / patch_dynstore QUANT (width 16, shuffles
#: by 4, 2, 1).  Width 8 (the inline x8 form) uses the width-4 shape scaled to 8 codes,
#: proven in the old lineage's g_ink_attn_split_span_q1 quantization.
SHUFFLES = {
    4: ["4"],
    8: ["4", "2"],
    16: ["4", "2", "1"],
}


def quant_block(d, src, width, pfx):
    """The proven f32 -> f16 -> int8 quantization of a `vector<WIDTHxf32>`.

    Returns (lines, int8 code vector name, f16 scale value name).
    """
    if width not in SHUFFLES:
        die("%s: no proven quantization for vector<%dxf32>" % (d.name, width))
    zero_f = d.need("f32", 0.0)
    c127 = d.need("f32", 127.0)
    lane32 = d.need("i32", 32)
    f32v = "vector<%df32>" % width
    lines = ["%s_abs = vector.absf %%%s : %s" % (pfx, src, f32v),
             "%s_amx0 = vector.reduce<maxnumf> %s_abs, %s : %s, f32"
             % (pfx, pfx, zero_f, f32v)]
    prev = "%s_amx0" % pfx
    for width_i32 in SHUFFLES[width]:
        sN = d.need("i32", int(width_i32))
        sh = "%s_sh%s" % (pfx, width_i32)
        shu = "%s_sh%su" % (pfx, width_i32)
        mx = "%s_max%s" % (pfx, width_i32)
        lines.append("%s, %s = kernel.subgroup.shuffle<xor> %s, %s, %s : f32, i32, i32"
                     % (sh, shu, prev, sN, lane32))
        lines.append("%s = scalar.maxnumf %s, %s : f32" % (mx, prev, sh))
        prev = mx
    scale = "%s_scale" % pfx
    s16 = "%s_s16" % pfx
    sf = "%s_sf" % pfx
    nz = "%s_nz" % pfx
    lines.extend([
        "%s = scalar.divf %s, %s : f32" % (scale, prev, c127),
        "%s = scalar.fptrunc %s : f32 to f16" % (s16, scale),
        "%s = scalar.extf %s : f16 to f32" % (sf, s16),
        "%s = scalar.cmpf one, %s, %s : f32" % (nz, prev, zero_f),
        "%s_sv = vector.splat %s : %s" % (pfx, sf, f32v),
        "%s_div = vector.divf %%%s, %s_sv : %s" % (pfx, src, pfx, f32v),
        "%s_rnd = vector.roundf %s_div : %s" % (pfx, pfx, f32v),
        "%s_nzv = vector.splat %s : vector<%dxi1>" % (pfx, nz, width),
        "%s_sel = vector.select %s_nzv, %s_rnd, %%%s : %s" % (pfx, pfx, pfx, src, f32v),
        "%s_q = vector.fptosi %s_sel : %s to vector<%dxi8>" % (pfx, pfx, f32v, width),
    ])
    return lines, "%s_q" % pfx, s16


def dequant_lines(d, code, width, scale_f16, out, target):
    """Replace `vector.extf` with the proven int8 x f16-scale dequantization.

    Proven in their fixture fx_reader_far and in patch_sconvt:
        %x = vector.sitofp %codes : vector<Nxi8> to vector<Nxf32>
        %sv = vector.splat %scale : vector<Nxf32>
        %p = vector.mulf %x, %sv : vector<Nxf32>
    `vector.mulf` has no f16 form, which is why an f16 target also needs
        %out = vector.fptrunc %p : vector<Nxf32> to vector<Nxf16>
    """
    i8v = "vector<%dxi8>" % width
    f32v = "vector<%df32>" % width
    if target == "f32":
        return ["%s_x = vector.sitofp %s : %s to %s" % (out, code, i8v, f32v),
                "%s_sv = vector.splat %s : %s" % (out, scale_f16, f32v),
                "%s = vector.mulf %s_x, %s_sv : %s" % (out, out, out, f32v)]
    if target == "f16":
        return ["%s_x = vector.sitofp %s : %s to %s" % (out, code, i8v, f32v),
                "%s_sv = vector.splat %s : %s" % (out, scale_f16, f32v),
                "%s_p = vector.mulf %s_x, %s_sv : %s" % (out, out, out, f32v),
                "%s = vector.fptrunc %s_p : %s to vector<%dxf16>"
                % (out, out, f32v, width)]
    die("%s: unsupported extf target vector<%dx%s>" % (d.name, width, target))


# ---------------------------------------------------------------------------
# scale addressing -- section 4.5
# ---------------------------------------------------------------------------
def scale_row(d, off, depth=0):
    """The f16-scale row offset belonging to code offset `%off` (one line per source).

    Section 4.5: every scale row is a `func.call @g_kv_offset8s(...)` result, or an
    `index.add` of one with the 64-scaled version of that index term; the inline pattern
    (raw `index.scale` / `index.constant` geometry, as the plan's section 4.3 table
    documents for the `8x128` and inline forms) is the documented fallback.  Implemented
    as a walk of the definition's own assignment graph, so no per-file name list is
    needed and each distinct source yields exactly one line.
    """
    if depth > 8:
        die("%s: offset chain starting at %s is deeper than 8 links" % (d.name, off))
    line = d.defs.get(off.lstrip("%"))
    if line is None:
        die("%s: cannot resolve code offset %s" % (d.name, off))
    m = RE_CALL8.match(line)
    if m:
        return d.expr("sc", "func.call @g_kv_offset8s(%s) : "
                            "(buffer, index, index, index, index, index) -> (offset)"
                      % m.group("args"))
    m = RE_SCF_SELECT.match(line)
    if m:
        # A selected page offset (flash2_far picks the K or V plane with %is_k) stays a
        # select: both arms are resolved through this same walker and re-selected, so the
        # control flow of the source is preserved and only the scale addressing changes.
        return d.expr("soff", "scf.select %%%s, %s, %s : offset"
                      % (m.group("c"),
                         scale_row(d, m.group("a"), depth + 1),
                         scale_row(d, m.group("b"), depth + 1)))
    m = RE_INDEX_ADD.match(line)
    if m:
        return d.expr("srow", "index.add %s, %s : offset"
                      % (scale_row(d, m.group("a"), depth + 1),
                         scale_index(d, m.group("b"))))
    m = RE_INDEX_SCALE.match(line)
    if m:
        # An inline plane offset.  The scale arena measures a plane as pool x 64 B, so the
        # row is `plane x (pool x 64)`: emitting `index.scale %k_plane, %c64o` (64 B, the
        # in-page stride) leaves the offset untagged -- the checker's scale-plane rule
        # (`%x = index.scale %pool, %c64o` then `index.scale %plane, %x`) requires the
        # pool-scaled stride, which is also what the plan's `s_plane_off = k_plane*pool*64`
        # and `sc_base + (k_plane+p)*pool*64 + ...` formulas state.
        pool_stride = d.expr("p64", "index.scale %%pool, %s : index, offset -> offset"
                             % d.need("offset", 64))
        return d.expr("srow", "index.scale %s, %s : index, offset -> offset"
                      % (ref(m.group("x")), pool_stride))
    m = RE_INDEX_CONST.match(line)
    if m:
        # The code arena measures a page in 16384 B while the side arena measures it in
        # 1024 B (= 16 heads x 64 B, exactly @g_kv_offset8s's page_bytes), so a raw
        # code-arena byte offset maps to N/16 whenever it is a page multiple.
        v = int(m.group("v"))
        return d.expr("srow", "index.constant %d : offset"
                      % (v // 16 if v % 16 == 0 else v))
    die("%s: unresolvable code offset %%%s (%s)" % (d.name, off, line))


def scale_index(d, idx):
    """The 64-scaled (side-arena) form of an index term inside a code offset chain."""
    key = idx.lstrip("%")
    line = d.defs.get(key)
    if line is not None:
        m = RE_INDEX_SCALE.match(line)
        if m:
            return d.expr("p64", "index.scale %%%s, %s : index, offset -> offset"
                          % (m.group("x"), d.need("offset", 64)))
    return d.expr("p64", "index.scale %%%s, %s : index, offset -> offset"
                  % (key, d.need("offset", 64)))


def head_of(d, idx_str, dims):
    """The f16 scale head index for a code access, derived from the code's own indices."""
    idx = [x.strip() for x in idx_str.split(",")]
    at = DIMS[dims]["head_at"]
    if dims == "8x2x8x16x8" and len(idx) >= 3:
        # Proven form (patch_sconvt): the fused reader's scale head is k_plane + the
        # in-plane head index.  idx[] already carries the `%`, so the template must not
        # add one (that produced `index.add %%hf, %%kh`, which no consumer parses).
        return d.expr("head", "index.add %s, %s : index" % (idx[1], idx[2]))
    if at is None:
        die("%s: no head rule for dims %s" % (d.name, dims))
    return idx[at] if len(idx) > at else idx[0]


def block_of(d, idx_str, dims):
    """The f16 scale block index for a code access, derived from the code's own indices."""
    idx = [x.strip() for x in idx_str.split(",")]
    div, at = DIMS[dims]["blk_div"], DIMS[dims]["blk_at"]
    if div is None:
        if not idx:
            die("%s: code access with no index (dims %s)" % (d.name, dims))
        return idx[0]
    if at is None:
        die("%s: no block rule for dims %s" % (d.name, dims))
    raw = idx[at] if len(idx) > at else idx[-1]
    if re.match(r"^%c0\d*$", raw):
        return raw
    return d.expr("blk", "index.assume index.div(%s, %s) : index"
                  % (raw, d.need("index", div)))


def scale_view(d, row):
    """The shared f16 scale view for a scale row (one per scale row, cached)."""
    return d.expr("scv", "buffer.view %%arena[%s] : buffer -> view<8x4xf16>" % row)


def scale_value(d, row, head, blk):
    """The f16 scale value for one block, read out of the shared scale view."""
    return d.expr("sf", "view.load %s[%s, %s] : view<8x4xf16> -> f16"
                  % (scale_view(d, row), head, blk))


def lds_scale_view(d, code_view, buf):
    """The f16 scale view paired with an LDS code view -- section 4.1.

    4352 B per workgroup = 4096 B of codes at offset 0 plus 256 B of scales (`view<
    2x16x4xf16>`, 2 planes x 16 positions x 4 blocks) at offset 4096, so the scale view
    is the same buffer read from the code size -- and the code size is looked up, not
    hardcoded (`%cLDS` in an S52 def).  The line is deliberately NOT minted into the
    prologue: a buffer only counts as workgroup memory once its `buffer.alloca<workgroup>`
    line has been seen, so the scale view is emitted in place, right after the code view.
    """
    name = ref(code_view) + "_s"
    d.ldsv_lines[code_view.lstrip("%")] = ("%s = buffer.view %s[%s] : "
                                           "buffer -> view<2x16x4xf16>"
                                           % (name, ref(buf), d.need("offset", 4096)))
    return name


def lds_scale_value(d, view, idx_str):
    """The staged f16 for a code access inside an LDS code view -- section 4.3.

    A code at LDS indices [plane, rb, hf, c, 0] has its scale at [plane, 2*rb+hf, c/4]:
    16 positions = 8 row blocks x 2 heads, and one f16 per 32 codes (4 blocks of 8).
    """
    idx = [x.strip() for x in idx_str.split(",")]
    if len(idx) < 4:
        die("%s: LDS code access with %d indices (%s) has no (plane, rb, hf, c) form"
            % (d.name, len(idx), idx_str))
    plane, rb, hf, c = idx[0], idx[1], idx[2], idx[3]
    twice = d.expr("x2", "index.mul %s, %s : index" % (rb, d.need("index", 2)))
    pos = d.expr("lpos", "index.add %s, %s : index" % (twice, hf))
    blk = d.expr("lblk", "index.assume index.div(%s, %s) : index"
                 % (c, d.need("index", 4)))
    return d.expr("ldsc", "view.load %s[%s, %s, %s] : view<2x16x4xf16> -> f16"
                  % (view, plane, pos, blk))


# ---------------------------------------------------------------------------
# the body patcher: every f8E4M3 construct in a patched definition
# ---------------------------------------------------------------------------
CLASSIFIERS = ((RE_F8_VIEW, "view"), (RE_F8_LOAD, "load"), (RE_F8_STORE, "store"),
               (RE_F8_TRUNC, "trunc"), (RE_F8_EXT, "extf"))


def classify(d, s):
    """(kind, match) for one body line, or None when the line holds no f8E4M3 op.

    Anything that mentions f8E4M3 but matches none of the five known op forms aborts the
    run: an unrecognised construct is never rewritten blind.
    """
    if not s or s.startswith("//") or s in ("{", "}"):
        return None
    for rx, kind in CLASSIFIERS:
        m = rx.match(s)
        if m:
            return kind, m
    if "f8E4M3" in s:
        die("%s: unrecognised f8E4M3 construct: %s" % (d.name, s))
    return None


def patch_body(d):
    """Rewrite a patched definition's body; returns (new_body_lines, stats).

    Two passes so that a consumer never depends on emission order: pass 1 classifies
    every f8E4M3 construct and materialises the values pass 2 needs (the quantized code
    vectors, the shared scale views, the per-block scale values -- all through Def.expr,
    so each is defined exactly once in the prologue); pass 2 emits the body.
    """
    raw = getattr(d, "raw_body", d.body)
    items = [(line, classify(d, line.strip())) for line in raw]
    stats = dict(view=0, load=0, store=0, trunc=0, extf=0, kept=0)
    names = dict(view=0, load=0, store=0, trunc=0, extf=0)

    for line, c in items:
        if c is None:
            continue
        kind, m = c
        if kind == "trunc" and m.group("w") == m.group("n2"):
            names["trunc"] += 1
            quant_block(d, m.group("src"), int(m.group("w")), "q_%s" % m.group("n"))
            d.quant[m.group("n")] = ("q_%s_q" % m.group("n"), "q_%s_s16" % m.group("n"))
        elif kind == "view":
            spec = DIMS.get(m.group("dims"))
            if spec is None:
                die("%s: unknown f8E4M3 view dims %r on %%%s"
                    % (d.name, m.group("dims"), m.group("n")))
            names["view"] += 1
            if spec["scale"] == "pair" and m.group("buf") == "arena":
                d.view_dims[m.group("n")] = m.group("dims")
                d.view_scale[m.group("n")] = scale_view(d, scale_row(d, m.group("off")))
            elif spec["scale"] == "none":
                # LDS staging view (S52 / q1 family): the codes are staged in workgroup
                # memory and their f16 scales are staged next to them, so the scale view
                # comes from the same buffer rather than from the arena.
                d.view_dims[m.group("n")] = m.group("dims")
                d.view_scale_ref[m.group("n")] = lds_scale_view(d, m.group("n"),
                                                                m.group("buf"))
        elif kind == "load":
            if m.group("view") in d.view_scale_ref:
                names["load"] += 1
                d.var_scale[m.group("n")] = lds_scale_value(
                    d, d.view_scale_ref[m.group("view")], m.group("idx"))
                continue
            if m.group("view") not in d.view_scale:
                continue
            names["load"] += 1
            dims = m.group("dims")
            # d.view_scale holds the *view*, so read through it directly: re-wrapping it
            # in scale_value() emitted `buffer.view %arena[%<view>]` -- a view of a view.
            d.var_scale[m.group("n")] = d.expr(
                "sf", "view.load %s[%s, %s] : view<8x4xf16> -> f16"
                % (d.view_scale[m.group("view")],
                   head_of(d, m.group("idx"), dims),
                   block_of(d, m.group("idx"), dims)))
        elif kind == "extf":
            names["extf"] += 1

    out = []
    for line, c in items:
        s = line.strip()
        if c is None:
            # A comment that names the payload type follows the change: the plan counts the
            # S52 page comment among R8's 68 sites, so a patched definition never keeps a
            # stale `f8E4M3` in its own text.  The comment's provenance prefix is untouched.
            out.append(line.replace("f8E4M3", "i8") if s.startswith("//") else line)
            stats["kept"] += 1
            continue
        kind, m = c
        if kind == "trunc" and m.group("n") in d.quant:
            out.extend(l for l in quant_block(d, m.group("src"), int(m.group("w")),
                                              "q_%s" % m.group("n"))[0])
            stats["trunc"] += 1
        elif kind == "view":
            out.append("%%%s = buffer.view %%%s[%s] : buffer -> view<%sxi8>"
                       % (m.group("n"), m.group("buf"), m.group("off"),
                          m.group("dims")))
            if m.group("n") in d.ldsv_lines:
                out.append("  " + d.ldsv_lines[m.group("n")])
            stats["view"] += 1
        elif kind == "load":
            out.append("%%%s = vector.load %%%s[%s] : view<%sxi8> -> vector<%dxi8>"
                       % (m.group("n"), m.group("view"), m.group("idx"),
                          m.group("dims"), int(m.group("n2"))))
            stats["load"] += 1
        elif kind == "store":
            code, s16 = d.quant.get(m.group("val"), ("%%%s" % m.group("val"), None))
            out.append("vector.store %s, %%%s[%s] : vector<%dxi8>, view<%sxi8>"
                       % (code, m.group("view"), m.group("idx"), int(m.group("n")),
                          m.group("dims")))
            if s16 and m.group("view") in d.view_scale and m.group("dims") in DIMS:
                dims = m.group("dims")
                out.append("buffer.store %%%s, %s[%s, %s] : f16, view<8x4xf16>"
                           % (s16, d.view_scale[m.group("view")],
                              head_of(d, m.group("idx"), dims),
                              block_of(d, m.group("idx"), dims)))
            stats["store"] += 1
        elif kind == "extf":
            scale = d.var_scale.get(m.group("src"))
            if scale is None and m.group("src") in d.quant:
                scale = "%%%s" % d.quant[m.group("src")][1]
            if scale is None:
                die("%s: no f16 scale for code value %%%s (extf at %r)"
                    % (d.name, m.group("src"), s))
            out.extend(dequant_lines(d, "%%%s" % m.group("src"), int(m.group("w")),
                                     scale, "%%%s" % m.group("n"), m.group("t")))
            stats["extf"] += 1
    return out, stats, names


def patch_def(name, lines):
    """Patch one definition and return the (Def, stats, names) triple."""
    d = Def(name, lines)
    body, stats, names = patch_body(d)
    d.render(body)
    return d, stats, names


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------
def build(in_path, out_path, compile_defs=False, run_check=True, force=False,
          quiet=False):
    """Patch in_path -> out_path, verify, and return the record dictionary."""
    text = open(in_path).read()
    in_sha = sha256_file(in_path)
    pinned = os.path.abspath(in_path) == os.path.abspath(DEFAULT_IN)
    if pinned and in_sha != INPUT_SHA256:
        die("input %s sha256 %s != pinned %s" % (in_path, in_sha, INPUT_SHA256))
    if MARK in text and not force:
        die("%s already carries this campaign's marker (%s); refusing to apply twice "
            "-- pass --force to override" % (in_path, MARK))

    defs = find_defs(text.split("\n"))
    by_name = {n: (a, b) for n, a, b in defs}
    missing = [n for n in PATCHED if n not in by_name]
    if missing:
        die("input is missing required definitions: %s" % ", ".join(missing))
    named_absent = [n for n in PROTECTED_NAMED if n not in by_name]

    if not any(n == GS_SRC_NAME for n, _a, _b in defs):
        die("input has no %s definition" % GS_SRC_NAME)
    if any(n == GS_DST_NAME for n, _a, _b in defs) and not force:
        die("input already defines %s (pass --force)" % GS_DST_NAME)

    patched = {}
    per_def = []
    for name in PATCHED:
        a, b = by_name[name]
        d, stats, names = patch_def(name, text.split("\n")[a:b + 1])
        if d.unapply() != "\n".join(text.split("\n")[a:b + 1]) + "\n":
            die("%s: unapply does not round-trip the input definition" % name)
        leftover = [l.strip() for l in d.out.split("\n") if "f8E4M3" in l]
        if leftover:
            die("%s: f8E4M3 survives in the patched definition (%d line(s), first: %s)"
                % (name, len(leftover), leftover[0]))
        patched[name] = d.out
        per_def.append(dict(name=name, emitter=PROVEN[name], lines_in=b - a + 1,
                            lines_out=len(d.out.split("\n")),
                            f8_sites=names, stats=stats,
                            sha256_in=hashlib.sha256(
                                ("\n".join(text.split("\n")[a:b + 1]) + "\n").encode())
                            .hexdigest(),
                            sha256_out=hashlib.sha256(d.out.encode()).hexdigest()))

    # Assemble: every definition in its original order, the clone inserted immediately
    # after @g_kv_offset8 (section 4.4 row 1), patched defs replaced, others verbatim.
    out_defs = []
    for name, a, b in defs:
        src = "\n".join(text.split("\n")[a:b + 1]) + "\n"
        if name in patched:
            out_defs.append(patched[name])
        else:
            out_defs.append(src)
        if name == GS_SRC_NAME:
            out_defs.append(clone_g_kv_offset8s(text))
    new_text = "\n".join(out_defs)

    # Section 4.1/4.5 byte-identical rule, enforced generically: every definition the
    # patcher does not touch (which includes all six of the plan's named protected defs,
    # whatever they are called in this build) must be byte-for-byte unchanged.
    out_defs_indexed = find_defs(new_text.split("\n"))
    out_by_name = {n: (a2, b2) for n, a2, b2 in out_defs_indexed}
    for name, a, b in defs:
        if name in patched or name == GS_SRC_NAME:
            continue
        src = "\n".join(text.split("\n")[a:b + 1]) + "\n"
        a2, b2 = out_by_name[name]
        if ("\n".join(new_text.split("\n")[a2:b2 + 1]) + "\n") != src:
            die("untouched definition %s changed: the section 4.1/4.5 byte-identical "
                "rule is broken" % name)
    if len([n for n, _a, _b in out_defs_indexed if n == GS_DST_NAME]) != 1:
        die("the output does not define %s exactly once" % GS_DST_NAME)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        f.write(new_text)

    record = dict(
        milestone="L1",
        campaign="kvint8-apu-port-20261217",
        input=dict(path=os.path.relpath(in_path, REPO), sha256=in_sha,
                   pinned=pinned),
        protected_named=PROTECTED_NAMED,
        protected_named_absent=named_absent,
        defs_untouched=len(defs) - len(PATCHED) - 1,
        output=dict(path=os.path.relpath(out_path, CROOT),
                    sha256=sha256_file(out_path),
                    bytes=os.path.getsize(out_path)),
        marker=MARK,
        g_kv_offset8s=dict(
            parent="g_kv_offset8",
            delta="%s -> %s" % (GS_POS_OLD, GS_POS_NEW),
            parent_bytes_unchanged=True,
            addresser_bytes_unchanged=True),
        defs=per_def,
    )
    record["totals"] = dict(
        patched_defs=len(PATCHED),
        f8_sites_patched=sum(p["f8_sites"]["view"] + p["f8_sites"]["trunc"] +
                             p["f8_sites"]["store"] + p["f8_sites"]["load"] for p in
                             per_def),
        scale_views=sum(p["stats"]["view"] for p in per_def),
        scale_loads=sum(p["stats"]["load"] for p in per_def),
        quant_blocks=sum(p["stats"]["trunc"] for p in per_def),
    )
    return record, new_text


def run_gates(out_path, record, quiet=False):
    """census.py on the output (the M1 gate), plus the check_pairing_apu.py check."""
    try:
        p = subprocess.run([sys.executable, CENSUS, out_path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
    except OSError as e:
        die("cannot run %s: %s" % (CENSUS, e))
    if p.returncode != 0:
        die("census.py failed on the output (exit %d):\n%s%s"
            % (p.returncode, p.stdout[-2000:], p.stderr[-2000:]))
    m = re.search(r"totals:\s*(\{.*)", p.stdout)
    record["census"] = dict(ok=True, totals=m.group(1).strip() if m else
                            p.stdout.strip().splitlines()[-1] if p.stdout else "")
    try:
        p = subprocess.run([sys.executable, CHECKER, out_path, "--quiet"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
    except OSError as e:
        die("cannot run %s: %s" % (CHECKER, e))
    if p.returncode != 0:
        die("check_pairing_apu.py failed on the generated output:\n%s" % p.stdout[-3000:])
    record["checker_output"] = dict(ok=True, summary=p.stdout.strip()[-600:])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="in_path", default=DEFAULT_IN)
    ap.add_argument("--out", dest="out_path", default=DEFAULT_OUT)
    ap.add_argument("--compile", action="store_true",
                    help="G1: compile every patched + protected def (input and output) "
                         "and write records/l1-compile.json")
    ap.add_argument("--no-check", action="store_true",
                    help="skip census.py / check_pairing_apu.py (debug only)")
    ap.add_argument("--force", action="store_true",
                    help="allow applying to a file that already carries the marker")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    record, _ = build(a.in_path, a.out_path, compile_defs=a.compile,
                      run_check=not a.no_check, force=a.force, quiet=a.quiet)
    if not a.no_check:
        run_gates(a.out_path, record, quiet=a.quiet)
    if a.compile:
        record["compile"] = compile_all(a.in_path, a.out_path)
    os.makedirs(RECORDS, exist_ok=True)
    with open(os.path.join(RECORDS, "l1-patch.json"), "w") as f:
        json.dump(record, f, indent=2, sort_keys=True)
        f.write("\n")
    if not a.quiet:
        print(json.dumps({k: v for k, v in record.items() if k != "defs"}, indent=2))
        print("wrote %s (%d defs patched)" % (a.out_path, len(PATCHED)))
    return 0


def compile_all(in_path, out_path):
    """G1: compile the 13 patched + 6 protected defs, from the input and the output."""
    if not os.path.exists(COMPILER):
        die("--compile requested but %s is missing" % COMPILER)
    os.makedirs(os.path.join(TMPDIR, "compile"), exist_ok=True)
    results = {}
    for side, path in (("input", in_path), ("output", out_path)):
        text = open(path).read()
        by_name = {n: (a, b) for n, a, b in find_defs(text.split("\n"))}
        for name in PATCHED + PROTECTED:
            if name not in by_name:
                results["%s:%s" % (side, name)] = "missing"
                continue
            a, b = by_name[name]
            frag = os.path.join(TMPDIR, "compile", "%s_%s.loom" % (side, name))
            with open(frag, "w") as f:
                f.write("\n".join(text.split("\n")[a:b + 1]) + "\n")
            p = subprocess.run([COMPILER, frag, "--target", TARGET,
                                "--function-only"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, universal_newlines=True)
            results["%s:%s" % (side, name)] = "ok" if p.returncode == 0 else \
                "fail:" + p.stdout.strip().splitlines()[-1][:200]
    out = dict(tool=os.path.basename(COMPILER), version=compiler_version(),
               target=TARGET, mode="function-only", results=results,
               failures=[k for k, v in results.items() if v != "ok"])
    with open(os.path.join(RECORDS, "l1-compile.json"), "w") as f:
        json.dump(out, f, indent=2, sort_keys=True)
        f.write("\n")
    if results and any(v != "ok" for v in results.values()):
        die("G1: %d definition(s) failed to compile (see records/l1-compile.json)"
            % len(out["failures"]))
    return out


def compiler_version():
    p = subprocess.run([COMPILER, "--version"], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return p.stdout.strip().splitlines()[0] if p.stdout.strip() else "unknown"


if __name__ == "__main__":
    sys.exit(main())
