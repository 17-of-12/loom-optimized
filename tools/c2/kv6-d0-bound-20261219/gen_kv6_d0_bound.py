#!/usr/bin/env python3
"""gen_kv6_d0_bound.py — gen_kv6_apu.py (fixed) + a d0-safe pool range bound.

kv6-d0-bound-20261219: byte-for-byte copy of kv6-apu-port-fix-20261219/gen_kv6_apu.py
(sha256 3aaf1587…fd9954) plus ONE new option and one pure text edit, `--pool-bound`:

  inherit (default)  no edit at all -> output is byte-identical to the fixed
                     campaign's out/llm.int6g16.loom (sha256 4dd2db53…87f3d5).
  d0                 every `range(%pool_arg, <lo>, 4194304)` upper bound is raised to
                     4,793,488, the kv6-d0 pool derived at a 64 GiB pool budget.  The
                     three `range(%pool_arg, 1, 16777216)` sites are left alone (already
                     >= the d0 bound).  Low bounds, every other line and every other
                     handler are untouched.

Why (F1 of kv6-geometry-audit-20261219): the 4,194,304 bound was inherited from the fp8
program, where it exactly equals the 64 GiB fp8-d0 derivation.  kv6-d0 (no draft region)
derives 4,793,488 at the same 64 GiB (page 229,376 B instead of 294,912 B), so the host
would accept the pool and the program would then refuse it on the first KV access.  d3
(the deployed configuration) derives 3,728,256 and is inside BOTH bounds, so the raise
cannot change d3 behaviour; it is proven compile-invisible below (identical HSACO).

Original docstring follows, unchanged in substance:

gen_kv6_apu.py — L1 patcher: f8E4M3 KV pool -> kv6 (4-bit codes + f16 scales).

Copy in kv6-apu-port-fix-20261219: two writer-packer defects fixed (W2 window
index 3g+4 -> 3g+2 via a real `index.constant 2`; high2 plane `u & 3` ->
`(u >> 4) & 3` via `vector.shrui` by 4).  Format semantics, the 12-byte layout,
the MARK and every other handler are unchanged; the source campaign
kv6-apu-port-20261218 (program 87abb5f9...ab485) is untouched.

Rebased 2026-12-18 from the int8-era generator (kvint8-apu-port-20261217), which
in turn reworked the previous lane's broken prologue insertions (markers after
the first `{` of a kernel.def = the launch-config header, not the body; minted
SSA name collisions).  This generator:

  * splits every kernel.def at its `} launch(...) {` line.  The marker comment
    and every insertion land inside the REAL body, after that line.  The header
    line and the whole launch-config block stay byte-identical (checked).
  * transforms at the f8 sites themselves: every new constant, scale offset,
    scale view, scale load and dequant line is emitted immediately before the
    consuming line, at that line's indentation, under a fresh `%kv8_<n>` name.
    No cross-scope references: a name is only referenced where the input already
    references it at that point.  The compile matrix (G1) checks.
  * keeps a per-line segment log; `unapply()` reconstructs the input body exactly
    and the round-trip is verified for every patched def before anything is written.
  * compile_all: whole-program `--root=@<KERNEL>` compiles of the INPUT and the
    OUTPUT for the 13 patched + 6 protected roots with `--compile-report=details`
    field extraction (vgpr/sgpr/occupancy/limiting_resource/LDS/spills) plus a
    base-vs-output HSACO sha comparison for the protected roots.

kv6 layout (MASTER-PLAN §2/§3.1; probe6 verified; the storage lane owns allocation):
    code plane  : 768 B/plane-position  (8 heads x 24 windows x 4 B)
    scale plane : 128 B/plane-position  (8 heads x 8 groups x f16)
    page (16 pos): 12288 B code + 2048 B scale, code/scale split (NOT interleaved)
    side arena  : pool*12288 (code) | +pool*12288 (scale), plane stride = pool*12288
    window w    : bytes 4w..4w+3 = dims 4w..4w+7 (low nibble c_i, high nibble c_{8+i})
    window 3g+2 : top 2 bits of the 16 group codes, 2 bits per code
    scale (h,g) : f16 at head h, group g (8 groups of 16 dims each)

Per-def edits (see PROVEN):
  - writer: quant ladder re-derived to 4-bit codes (3 windows of 4 B) + f16
    scale store at the scale-plane base via the g_kv_offset8s clone (W1-W3).
  - addr_unit / addr_key / flash2: the ORIGINAL code addresser @g_kv_offset8 is
    retyped 1024 -> 768 (retype_g_kv_offset8), and the scale addresser is the
    @g_kv_offset8s clone with position_bytes 1024 -> 128 (clone_g_kv_offset8s).
  - far: the three window loads (3g, 3g+1, 3g+2) of the lane's group + the half
    unpack (h = l_d4&1) + per-position scale load + E_dequant (R7).
  - q1: workgroup KV page staged as u-codes (4096 B = 2 planes x 8 rb x 2 hf
    x 16 c x 8 xi8) + f16 group scales (512 B, view<2x16x8xf16> at lds offset
    4096); cLDS 4096 -> 4608 (plan §4.1).
  - q2/q4: inline page sets, no LDS; 3-window loads + per-position dequant (R9/R10).
Group index by family: writer lane/8; addr/flash2 per access geometry; q1/q2/q4
q_c/2 (q_c = lane%16, the 16-code group a lane's half belongs to).
V-plane scale offset = K scale offset + pool*128 (the checker's scaflip rule);
writers instead call @g_kv_offset8s with %k_plane+1 (plan §3.2 W1-W3).

Claim vocabulary: this script produces a `tested` artifact — it compiles under
the G1 matrix and passes the pairing checker.  Numerical equivalence (G4/G5
oracle) is a later gate and is NOT claimed here.  Stage 1 is UNOPTIMIZED: the
q1/q2/q4 optimization pass (kvint8_opt) does not run until the module exists;
--opt dies loudly in the meantime.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

# Stage 1 of the kv6 port is UNOPTIMIZED: the int8 optimization pass (kvint8_opt)
# is imported only when --opt is requested. Its absence must not break stage 1.
try:
    import kvint8_opt
except ImportError:                                        # pragma: no cover
    kvint8_opt = None

CROOT = os.path.dirname(os.path.abspath(__file__))          # tools/c2/<this campaign>
C2 = os.path.dirname(CROOT)                                  # tools/c2
REPO = os.path.dirname(C2)                                   # the loom-optimized root
DEFAULT_IN = os.path.join(C2, "s52-restore-20261212", "programs", "patched.loom")
DEFAULT_OUT = os.path.join(CROOT, "out", "llm.int6g16.loom")
DEFAULT_STORAGE_OUT = os.path.join(CROOT, "out", "storage.int6g16.loom")
CENSUS = os.path.join(CROOT, "census.py")
CHECKER = os.path.join(CROOT, "check_pairing_kv6.py")
COMPILER = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
TARGET = "amdgpu:gfx1151"
INPUT_SHA256 = "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501"
RECORDS = os.path.join(CROOT, "records")
TMPDIR = os.path.join(CROOT, "tmp")
os.makedirs(TMPDIR, exist_ok=True)
LOGDIR = os.path.join(RECORDS, "compile-logs")

# --------------------------------------------------------------------------- pool bound
#: The inherited program pool range bound (fp8 heritage; == 64 GiB / 16,384 B page * 16).
POOL_BOUND_INHERIT = 4194304
#: Sites whose upper bound is already above the kv6-d0 derivation: left untouched.
POOL_BOUND_LEAVE = 16777216
#: kv6 storage geometry (kv6-geometry-audit-20261219 part A, byte-verified):
KV6_CODE_POS_BYTES = 768          # code plane, B/plane-position
KV6_CODE_PLANES = 16              # code planes (block_bytes %block_bytes = 12,288)
KV6_SCA_POS_BYTES = 128           # f16 group-scale sidecar, B/plane-position
KV6_SCA_PLANES = 16               # sidecar planes (sca block 2,048 B)
KV6_BLOCK = 16                    # positions per block (host source.c)
KV6_DRAFT_BLOCK_BYTES = 32768     # draft region block (2 planes x 16 pos x 2048 B)
KV6_DRAFT_PLANES = 2
#: The observed APU pool budget whose derivation F1 is about.
POOL_BUDGET_64GIB = 68719476736


def kv6_page_bytes(drafting):
    """Page bytes the host derives the pool from: sum(region count x block_bytes).

    Per position: code 16 planes x 768 B = 12,288; f16 sidecar 16 planes x 128 B = 2,048
    -> 14,336 B/position; a page is 16 positions -> 229,376 B.  A draft region adds
    2 planes x 32,768 B = 65,536 B per page -> 294,912 B.
    """
    per_pos = KV6_CODE_PLANES * KV6_CODE_POS_BYTES + KV6_SCA_PLANES * KV6_SCA_POS_BYTES
    page = KV6_BLOCK * per_pos
    if drafting:
        page += KV6_DRAFT_PLANES * KV6_DRAFT_BLOCK_BYTES
    return page


def kv6_pool(drafting, limit_bytes=POOL_BUDGET_64GIB):
    """pool = (limit // page_bytes) x block_size -- source.c:233-248."""
    return (limit_bytes // kv6_page_bytes(drafting)) * KV6_BLOCK


#: d0 (no draft region) derivation at 64 GiB.  Derived, then checked, not typed twice.
POOL_BOUND_D0 = kv6_pool(False)
POOL_BOUND_D3_DERIVED = kv6_pool(True)      # 3,728,256 -- informational, not applied
assert POOL_BOUND_D0 == 4793488, (POOL_BOUND_D0, "audit F1 says 4,793,488")
assert POOL_BOUND_D3_DERIVED == 3728256, POOL_BOUND_D3_DERIVED
assert POOL_BOUND_D0 <= POOL_BOUND_LEAVE

#: `%pool = index.assume %pool_arg [range(%pool_arg, lo, hi)] : index`, whole line pinned.
POOL_SITE_RX = re.compile(
    r"^(?P<indent>\s*)%pool = index\.assume %pool_arg "
    r"\[range\(%pool_arg, (?P<lo>\d+), (?P<hi>\d+)\)\] : index$")
#: Site multiset of the pinned input, so a moved or reshaped site fails loudly.
POOL_SITES_EXPECTED = {(16, POOL_BOUND_INHERIT): 9, (1, POOL_BOUND_INHERIT): 4,
                       (1, POOL_BOUND_LEAVE): 3}


def pool_bound_edit(lines, bound):
    """Raise every 4,194,304 pool range upper bound to `bound`.  Fail closed.

    Returns (lines, sites).  `bound is None` (inherit) leaves the text untouched.
    """
    sites, counts = [], {}
    out = list(lines)
    for i, ln in enumerate(lines):
        m = POOL_SITE_RX.match(ln)
        if not m:
            if "%pool_arg" in ln and "index.assume" in ln:
                die("unparsed index.assume %%pool_arg site at line %d: %r" % (i + 1, ln))
            continue
        lo, hi = int(m.group("lo")), int(m.group("hi"))
        counts[(lo, hi)] = counts.get((lo, hi), 0) + 1
        if bound is None or hi == POOL_BOUND_LEAVE:
            continue
        if hi != POOL_BOUND_INHERIT:
            die("unexpected pool bound %d at line %d" % (hi, i + 1))
        new = (m.group("indent")
               + f"%pool = index.assume %pool_arg [range(%pool_arg, {lo}, {bound})] : index")
        out[i] = new
        sites.append(dict(line=i + 1, lo=lo, old_hi=hi, new_hi=bound,
                          old=ln, new=new))
    if counts != POOL_SITES_EXPECTED:
        die("pool range site multiset is %r, expected %r" % (counts, POOL_SITES_EXPECTED))
    return out, dict(bound=bound, sites=sites, site_bounds={"%d,%d" % k: v for k, v in counts.items()},
                     lifted=len(sites))

#: Emitted once per patched definition and once in the cloned addresser, so that a
#: second run over the output is detected (the proven double-apply guard).
MARK = "%_kv6_apu_port_20261218%"

GS_SRC_NAME = "g_kv_offset8"
GS_DST_NAME = "g_kv_offset8s"
GS_SRC_HEAD = 'func.def inline @g_kv_offset8('
GS_DST_HEAD = 'func.def inline @g_kv_offset8s('
GS_POS_OLD = "%position_bytes = index.constant 1024 : offset"
#: kv6 scale sidecar is 128 B/plane-position (8 heads x 8 groups x f16), so the
#: cloned scale addresser g_kv_offset8s carries position_bytes 128 (int8 used 64).
GS_POS_NEW = "%position_bytes = index.constant 128 : offset"
#: kv6 code region is 768 B/plane-position (8 heads x 96 B), so the ORIGINAL code
#: addresser @g_kv_offset8 is retyped 1024 -> 768 (int8 left it at 1024).  This is
#: a separate edit from the clone above and is applied by retype_g_kv_offset8().
GS_CODE_OLD = "%position_bytes = index.constant 1024 : offset"
GS_CODE_NEW = "%position_bytes = index.constant 768 : offset"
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
    sys.stderr.write("gen_kv6_apu: FAIL: %s\n" % msg)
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
R_PAGEB = re.compile(r"^%page_bytes = index\.constant 16384 : offset$")
R_C256O = re.compile(r"^%c256_o = index\.constant 128 : offset$")
R_C128O = re.compile(r"^%c128_o = index\.constant 64 : offset$")
R_C16O = re.compile(r"^%c16_o = index\.constant 8 : offset$")
R_KCOFF = re.compile(r"^%kc_off = index\.scale %l_d4, %c16_o : index, offset -> offset$")
R_VCOFF = re.compile(r"^%vc_off = index\.scale %v_ch0, %c16_o : index, offset -> offset$")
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
    "writer": (R_POSB, R_TRUNC, R_VIEW, R_LOAD, R_STORE),
    "addr_unit": (R_POSB, R_KV8, R_JS, R_KOADD, R_VOADDF, R_VIEW, R_LOAD, R_EXT),
    "addr_key": (R_POSB, R_KV8, R_VOADDF, R_VIEW, R_LOAD, R_EXT),
    "flash2": (R_POSB, R_KV8, R_VIEW, R_LOAD, R_EXT),
    "far": (R_POSB, R_PAGEB, R_C256O, R_C128O, R_C16O, R_KCOFF, R_VCOFF, R_LDD1,
            R_LA1, R_VIEW, R_LOAD, R_EXT),
    "q1": (R_POSB, R_PAGEB, R_CLDS, R_S52C, R_LDSV, R_KPLANE, R_PHYS, R_VIEW,
           R_LOAD, R_STORE, R_EXT, F2_EXT),
    "q24": (R_POSB, R_PAGEB, R_KPLANE, R_PHYS, R_VIEW, R_LOAD, R_EXT, F2_EXT),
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
    """scb = pool*12288 (scale side base) and sca = pool*128 (scale plane stride).

    Cached per def.  kv6 geometry: the code region is 16 planes x pool x 768 B =
    pool*12288, so the scale sidecar base (immediately after the code region) is
    pool*12288 -- NOT int8's pool*16384.  The scale plane stride is pool*128 (the
    sidecar is 128 B/plane-position: 8 heads x 8 groups x f16), not int8's pool*64.
    The checker recognizes pool*12288 as the untagged scale base and pool*128 as
    the scale-plane stride.
    """
    if "scb" in tx.st:
        return
    c12288 = E_const(tx, E, "offset", 12288)
    scb = tx.fresh()
    E.append("%s = index.scale %%pool, %s : index, offset -> offset" % (scb, c12288))
    c128 = E_const(tx, E, "offset", 128)
    sca = tx.fresh()
    E.append("%s = index.scale %%pool, %s : index, offset -> offset" % (sca, c128))
    tx.st["scb"], tx.st["sca"], tx.st["c128"] = scb, sca, c128


def E_group6(tx, E):
    """Group index lane/4 (16-code group = 4 lanes of 4 codes; 8 groups/head)."""
    if "kbl" in tx.st:
        return
    c4 = E_const(tx, E, "index", 4)
    d = tx.fresh()
    E.append("%s = index.div %%lane, %s : index" % (d, c4))
    b = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 8)] : index" % (b, d, d))
    tx.st["kbl"] = b


def E_unpack_consts4(tx, E):
    """4xi8 splat constants for the unpack primitives (once per def)."""
    if "uc4" in tx.st:
        return
    m15 = tx.fresh()
    E.append("%s = vector.splati 15 : vector<4xi8>" % m15)
    m3 = tx.fresh()
    E.append("%s = vector.splati 3 : vector<4xi8>" % m3)
    s2 = tx.fresh()
    E.append("%s = vector.splati 2 : vector<4xi8>" % s2)
    s4 = tx.fresh()
    E.append("%s = vector.splati 4 : vector<4xi8>" % s4)
    s6 = tx.fresh()
    E.append("%s = vector.splati 6 : vector<4xi8>" % s6)
    tx.st["uc4"] = (m15, m3, s2, s4, s6)


def E_unpack_consts8(tx, E):
    """8xi8 / 16xi8 splat constants for the unpack primitives (once per def)."""
    if "uc8" in tx.st:
        return
    E_unpack_consts4(tx, E)
    m15 = tx.fresh()
    E.append("%s = vector.splati 15 : vector<8xi8>" % m15)
    s4 = tx.fresh()
    E.append("%s = vector.splati 4 : vector<8xi8>" % s4)
    s4w = tx.fresh()
    E.append("%s = vector.splati 4 : vector<16xi8>" % s4w)
    tx.st["uc8"] = (m15, s4, s4w)


def E_i8splat(tx, E, expr, width, cache_key):
    """index SSA -> vector<widthxi8> splat (values here are < 128, exact)."""
    if cache_key in tx.st:
        return tx.st[cache_key]
    v32 = tx.fresh()
    E.append("%s = index.cast %s : index to i32" % (v32, expr))
    v8 = tx.fresh()
    E.append("%s = scalar.trunci %s : i32 to i8" % (v8, v32))
    vv = tx.fresh()
    E.append("%s = vector.splat %s : vector<%dxi8>" % (vv, v8, width))
    tx.st[cache_key] = vv
    return vv


def E_quarter(tx, E):
    """Addr-family (split, direct, listed) per-lane 16-code group geometry.

    A lane owns 4 consecutive dims (4*lane..+3), so its quarter is kq = lane%4
    inside group g = lane/4.  The quarter unpack needs the low4 window
    3g + (kq&1) with low-nibble shift 4*(kq>>1) and the W2 window 3g+2 with
    shift 2*kq (the pack side: W0/W1 lane i = c_{4i}|c_{4i+8}<<4, W2 lane i = the
    four 2-bit pairs of codes i, i+4, i+8, i+12).  Emits E_group6 plus the shift
    splats and the cached window pair; all values are lane-derived, so this runs
    once per def at the preamble.
    """
    if "preamble" in tx.st:
        return
    E_group6(tx, E)                          # kbl = lane/4 = group 0..7
    c4 = E_const(tx, E, "index", 4)
    c2 = E_const(tx, E, "index", 2)
    kq = tx.fresh()
    E.append("%s = index.rem %%lane, %s : index" % (kq, c4))
    kn = tx.fresh()
    E.append("%s = index.rem %s, %s : index" % (kn, kq, c2))
    kq2d = tx.fresh()
    E.append("%s = index.div %s, %s : index" % (kq2d, kq, c2))
    kq2 = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 2)] : index" % (kq2, kq2d, kq2d))
    # shN = 4*(kq>>1) (0/4), shK = 2*kq (0..6): vector<4xi8> splats
    c4i = E_const(tx, E, "index", 4)
    shNd = tx.fresh()
    E.append("%s = index.mul %s, %s : index" % (shNd, kq2, c4i))
    tx.st["shN"] = E_i8splat(tx, E, shNd, 4, "shN")
    shKd = tx.fresh()
    E.append("%s = index.mul %s, %s : index" % (shKd, kq, c2))
    tx.st["shK"] = E_i8splat(tx, E, shKd, 4, "shK")
    # window pair (3g + (kq&1), 3g+2)
    E_windows_g(tx, E, tx.st["kbl"], kn, "win_q")
    tx.st["wlo"] = tx.st["win_q"][0]
    tx.st["ww2"] = tx.st["win_q"][1]


def E_windows_g(tx, E, g, h, cache_key):
    """The two window indices for one (group g, half h) pair: the low4 window
    3g+h and the W2 window 3g+2, each with a range assume.  Cached.

    Returns (wlo, ww2).  g is an index SSA in [0,8), h in [0,2).
    """
    if cache_key in tx.st:
        return tx.st[cache_key]
    c3 = E_const(tx, E, "index", 3)
    c2i = E_const(tx, E, "index", 2)
    w3 = tx.fresh()
    E.append("%s = index.mul %s, %s : index" % (w3, g, c3))
    w3b = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 22)] : index" % (w3b, w3, w3))
    wlo = tx.fresh()
    E.append("%s = index.add %s, %s : index" % (wlo, w3b, h))
    wb = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 24)] : index" % (wb, wlo, wlo))
    ww2 = tx.fresh()
    E.append("%s = index.add %s, %s : index" % (ww2, w3b, c2i))
    w2b = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 24)] : index" % (w2b, ww2, ww2))
    tx.st[cache_key] = (wb, w2b)
    return wb, w2b


def E_unpack_quarter(tx, E, wA, wC, shN, shK, dst):
    """4 u-codes of one quarter (4k..4k+3) from two 4xi8 window words.

    wA = the low4 window 3g+(k&1) (byte i: low = code 4i, high = code 4i+8),
    wC = the W2 window 3g+2 (byte i: 2-bit pairs of codes i, i+4, i+8, i+12).
    shN = 4*(k>>1) (0/4), shK = 2k (0..6), both vector<4xi8> splats.
    Result dst: vector<4xi8> of u-codes (biased).

    uc4 is re-emitted every call: the unit bodies live in distinct scopes
    (FAR branch vs the NEAR scf.for) per def, so a def-level cache would
    reference out-of-scope constants (see E_unpack_half).
    """
    tx.st.pop("uc4", None)
    E_unpack_consts4(tx, E)
    m15, m3, s2, s4, s6 = tx.st["uc4"]
    a = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (a, wA, shN))
    b = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (b, a, m15))
    c = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (c, wC, shK))
    d = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (d, c, m3))
    e = tx.fresh()
    E.append("%s = vector.shli %s, %s : vector<4xi8>" % (e, d, s4))
    E.append("%s = vector.ori %s, %s : vector<4xi8>" % (dst, b, e))


def E_unpack_half(tx, E, wA, wB, wC, mSh, mSh8, dst):
    """8 u-codes of one half (8h..8h+7) of a 16-code group, from the group's
    three 4xi8 window words W0 (wA), W1 (wB), W2 (wC).

    Pack side (writer, verified in gen_kv6_apu.py R_STORE): W0[i] = c_i |
    c_{8+i}<<4, W1[i] = c_{4+i} | c_{12+i}<<4, W2[i] = the four 2-bit fields
    (c_i>>4, c_{4+i}>>4, c_{8+i}>>4, c_{12+i}>>4) in bits [1:0], [3:2],
    [5:4], [7:6].  For half h (0/1), mSh = per-lane splat of 4h (0/4),
    mSh8 = its 8xi8 twin:
      low8 = (concat(W0, W1) >> mSh8) & 15
      hi8  = concat((W2 >> mSh) & 3, ((W2 >> mSh) >> 2) & 3) << 4
      dst  = low8 | hi8
    (the >>2 on the already-shifted word picks the c_{4+i} field for h=0 and
    the c_{12+i} field for h=1).  Result dst: vector<8xi8> of u-codes
    (biased).  12 ops, 9 fresh values; no 16xi8.

    The uc4/uc8 splat constants are re-emitted on EVERY call: the call sites
    live in scf.if/scf.for bodies (flash2 per pass, q1 staging, q2/q4 far and
    near loops) that are distinct scopes, so a def-level cache would emit the
    constants in the first scope and reference them from later ones.
    """
    tx.st.pop("uc4", None)
    tx.st.pop("uc8", None)
    E_unpack_consts4(tx, E)
    E_unpack_consts8(tx, E)
    m15, m3, s2, s4, s6 = tx.st["uc4"]
    m158, s48, s4w = tx.st["uc8"]
    cAB = tx.fresh()
    E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>" % (cAB, wA, wB))
    lsh = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<8xi8>" % (lsh, cAB, mSh8))
    low8 = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<8xi8>" % (low8, lsh, m158))
    t2 = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (t2, wC, mSh))
    q0b = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (q0b, t2, m3))
    t4 = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (t4, t2, s2))
    q1b = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (q1b, t4, m3))
    hi4 = tx.fresh()
    E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>" % (hi4, q0b, q1b))
    hi8 = tx.fresh()
    E.append("%s = vector.shli %s, %s : vector<8xi8>" % (hi8, hi4, s48))
    E.append("%s = vector.ori %s, %s : vector<8xi8>" % (dst, low8, hi8))


def E_unpack_half_scalar(tx, E, W0, W1, W2, dst):
    """8 u-codes of one half (8h..8h+7) decoded with SCALAR i32 ops from the
    three 32-bit window words, so every temporary sits in SGPR (zero VGPR
    delta).  W0/W1/W2 are scalar i32 loads of the group's three window words.
    Byte j (j=0..3) of W0/W1 holds the low4 of code 8h+j / 8h+4+j in the
    nibble selected by h (shift 4h); byte j of W2 holds the four 2-bit
    fields of codes j, j+4, j+8, j+12.  Per lane:
      u(8h+j)   = ((W0 >> (8j+4h)) & 15) | (((W2 >> (8j+4h)) & 3) << 4)
      u(8h+4+j) = ((W1 >> (8j+4h)) & 15) | (((W2 >> (8j+4h+2)) & 3) << 4)
    Result dst: vector<8xi8> [u(8h)..u(8h+7)] via scalar.trunci +
    vector.from_elements (both proven in the int8 program).
    """
    shj, shj2 = tx.st["sc_shj"], tx.st["sc_shj2"]
    c15, c3, c4 = tx.st["sc_c15"], tx.st["sc_c3"], tx.st["sc_c4"]
    elems = []
    for j in range(4):
        for src, shift, out in ((W0, shj[j], "A"), (W1, shj[j], "B")):
            lo = tx.fresh()
            E.append("%s = scalar.shrui %s, %s : i32" % (lo, src, shift))
            lom = tx.fresh()
            E.append("%s = scalar.andi %s, %s : i32" % (lom, lo, c15))
            hi = tx.fresh()
            E.append("%s = scalar.shrui %s, %s : i32" % (hi, W2,
                                                         shj[j] if out == "A" else shj2[j]))
            him = tx.fresh()
            E.append("%s = scalar.andi %s, %s : i32" % (him, hi, c3))
            him4 = tx.fresh()
            E.append("%s = scalar.shli %s, %s : i32" % (him4, him, c4))
            u = tx.fresh()
            E.append("%s = scalar.ori %s, %s : i32" % (u, lom, him4))
            i8 = tx.fresh()
            E.append("%s = scalar.trunci %s : i32 to i8" % (i8, u))
            elems.append(i8)
    E.append("%s = vector.from_elements %s : vector<8xi8>"
             % (dst, ", ".join(elems)))


def E_unpack_full(tx, E, wA, wB, wC, dst):
    """16 u-codes of a whole group from its three 4xi8 window words.

    wA/wB = the two low4 words, wC = the W2 word.  All shifts are the
    constant 0/2/4/6.  Result dst: vector<16xi8> of u-codes (biased).

    uc4/uc8 are re-emitted every call (distinct-scope call sites; see
    E_unpack_half).
    """
    tx.st.pop("uc4", None)
    tx.st.pop("uc8", None)
    E_unpack_consts4(tx, E)
    E_unpack_consts8(tx, E)
    m15, m3, s2, s4, s6 = tx.st["uc4"]
    m158, s48, s4w = tx.st["uc8"]
    a = tx.fresh()
    E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>" % (a, wA, wB))
    b = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<8xi8>" % (b, a, m158))
    c = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<8xi8>" % (c, a, s48))
    d = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<8xi8>" % (d, c, m158))
    e = tx.fresh()
    E.append("%s = vector.concat<0> %s, %s : vector<8xi8>, vector<8xi8> -> vector<16xi8>" % (e, b, d))
    f = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (f, wC, m3))
    g = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (g, wC, s2))
    h = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (h, g, m3))
    i = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (i, wC, s4))
    j = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (j, i, m3))
    k = tx.fresh()
    E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (k, wC, s6))
    l = tx.fresh()
    E.append("%s = vector.andi %s, %s : vector<4xi8>" % (l, k, m3))
    m = tx.fresh()
    E.append("%s = vector.concat<0> %s, %s, %s, %s : vector<4xi8>, vector<4xi8>, vector<4xi8>, vector<4xi8> -> vector<16xi8>" % (m, f, h, j, l))
    n = tx.fresh()
    E.append("%s = vector.shli %s, %s : vector<16xi8>" % (n, m, s4w))
    E.append("%s = vector.ori %s, %s : vector<16xi8>" % (dst, e, n))


def E_decode6(tx, E, code, width, spl, dst, target):
    """kv6 u-codes x f16 scale -> f32/f16 consumer vector.

    u = q+32 is unsigned (1..63); the decoded value is (u-32)*scale.  The u-32
    step is an i8 vector.subi (exact for u in [1,63], q in [-31,31]), then
    vector.sitofp (exact in both f16 and f32 for |q|<=31) and the scale multiply.
    This is the decode the sibling probe verified (probe6.loom decode block).
    """
    c32 = tx.fresh()
    E.append("%s = vector.splati 32 : vector<%dxi8>" % (c32, width))
    q = tx.fresh()
    E.append("%s = vector.subi %s, %s : vector<%dxi8>" % (q, code, c32, width))
    x = tx.fresh()
    if target == "f16":
        E.append("%s = vector.sitofp %s : vector<%dxi8> to vector<%dxf16>"
                 % (x, q, width, width))
        E.append("%s = vector.mulf %s, %s : vector<%dxf16>" % (dst, x, spl, width))
    else:
        E.append("%s = vector.sitofp %s : vector<%dxi8> to vector<%dxf32>"
                 % (x, q, width, width))
        E.append("%s = vector.mulf %s, %s : vector<%dxf32>" % (dst, x, spl, width))


# Kept as an alias so existing call sites read naturally; every reader of the
# kv6 arena decodes u-codes, so this is E_decode6.
def E_dequant(tx, E, code, width, spl, dst, target):
    return E_decode6(tx, E, code, width, spl, dst, target)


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


def retyped6(line):
    """f8 code view -> kv6 packed-byte view: type i8 and the 8x32x4 (head,lane,4)
    geometry becomes 8x24x4 (head, 4-byte window, 4).  Used by the writer and the
    addr families, whose code views are 8x32x4xf8E4M3."""
    return line.replace("xf8E4M3", "xi8").replace("8x32x4", "8x24x4")


def quant_ladder(tx, E, src, width, dst):
    """f32 -> f16-scale -> kv6 u-code of vector<WIDTHxf32>, binding i8 to `dst`.

    kv6 g16 shape: exact f32 amax over the 16-code group (cross-lane xor 2/1 over
    the 4 lanes of the group), d16 = f16(amax/31) (the STORED scale), codes use
    the stored scale, zero block -> q=0 -> u=32.  The symmetric grid is [-31,31];
    u = q+32 is computed in the f32 domain (addf) before vector.fptosi, which is
    the exact shape the sibling probe verified (probe6.loom quant chain).  Returns
    the f16 scale value name.
    """
    zf = E_const(tx, E, "f32", "0.0")
    c31 = E_const(tx, E, "f32", "31.0")
    c32f = E_const(tx, E, "f32", "32.0")
    w32 = E_const(tx, E, "i32", 32)
    v = "vector<%dxf32>" % width
    a1 = tx.fresh()
    E.append("%s = vector.absf %s : %s" % (a1, src, v))
    a2 = tx.fresh()
    E.append("%s = vector.reduce<maxnumf> %s, %s : %s, f32" % (a2, a1, zf, v))
    prev = a2
    for mask in (2, 1):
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
    E.append("%s = scalar.divf %s, %s : f32" % (d, prev, c31))
    d16 = tx.fresh()
    E.append("%s = scalar.fptrunc %s : f32 to f16" % (d16, d))
    df = tx.fresh()
    E.append("%s = scalar.extf %s : f16 to f32" % (df, d16))
    dsv = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (dsv, df, v))
    q = tx.fresh()
    E.append("%s = vector.divf %s, %s : %s" % (q, src, dsv, v))
    # roundevenf is the RNE rounding proven to match np.rint on gfx1151
    # (probe6 / kv6-unpack-proto-20261218; plain roundf is unproven).
    qr = tx.fresh()
    E.append("%s = vector.roundevenf %s : %s" % (qr, q, v))
    nv = tx.fresh()
    E.append("%s = vector.splat %s : vector<%dxi1>" % (nv, nz, width))
    z = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (z, zf, v))
    sel = tx.fresh()
    E.append("%s = vector.select %s, %s, %s : %s" % (sel, nv, qr, z, v))
    # Clamp to the symmetric [-31,31] grid before fptosi: d16 = f16(amax/31) can
    # round down (subnormal f16 scales do so by percent), making amax/f32(d16) >
    # 31; on gfx1151 an out-of-range vector.fptosi wraps, corrupting the code.
    posv = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (posv, c31, v))
    cneg = E_const(tx, E, "f32", "-31.0")
    negv = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (negv, cneg, v))
    cl1 = tx.fresh()
    E.append("%s = vector.minnumf %s, %s : %s" % (cl1, sel, posv, v))
    cl2 = tx.fresh()
    E.append("%s = vector.maxnumf %s, %s : %s" % (cl2, cl1, negv, v))
    # u = q + 32 in the f32 domain, then fptosi (probe-verified).  q in [-31,31]
    # so u in [1,63]; zero block -> sel=0 -> u=32 (decodes to 0).
    c32v = tx.fresh()
    E.append("%s = vector.splat %s : %s" % (c32v, c32f, v))
    uf = tx.fresh()
    E.append("%s = vector.addf %s, %s : %s" % (uf, cl2, c32v, v))
    E.append("%s = vector.fptosi %s : %s to vector<%dxi8>" % (dst, uf, v, width))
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
    # kv6 coherence: the writer's inline per-position code stride feeds the K->V
    # plane_stride (pool * pos_bytes); it must equal the retyped code addresser's
    # 768 B/plane-position or the V plane lands at the wrong offset.  The func.def
    # @g_kv_offset8 is retyped in clone_g_kv_offset8s; this is the inline twin.
    m = re.match(r"^%pos_bytes = index[.]constant 1024 : offset$", s)
    if m:
        return [ind + "%pos_bytes = index.constant 768 : offset"]
    m = R_TRUNC.search(s)
    if m:
        E = []
        code = "%" + m.group(1)
        # The LDS staging buffer is allocated once, on the first writer (K).  It is
        # [plane(2), head(8), lane(32), code(4)] i8 = 2048 B (probe6.loom shape).
        if "ldsu" not in tx.st:
            zero = E_const(tx, E, "offset", 0)
            cLDS = E_const(tx, E, "offset", 2048)
            lds = tx.fresh()
            E.append("%s = buffer.alloca<workgroup> align(16) %s : buffer"
                     % (lds, cLDS))
            ldsu = tx.fresh()
            E.append("%s = buffer.view %s[%s] : buffer -> view<2x8x32x4xi8>"
                     % (ldsu, lds, zero))
            tx.st["ldsu"] = ldsu
        d16 = quant_ladder(tx, E, "%" + m.group(2), int(m.group(3)), code)
        tx.st["d16_%s" % m.group(1)] = d16
        # Stage the lane's 4 u-codes into LDS.  Plane by writer order: the first
        # fptrunc in a def is K (plane 0), the second is V (plane 1).
        plane = tx.st.get("trunc_plane", 0)
        tx.st["trunc_plane"] = plane + 1
        tx.st["plane_%s" % m.group(1)] = plane
        pv = E_const(tx, E, "index", plane)
        cz = E_const(tx, E, "index", 0)
        E.append("vector.store %s, %s[%s, %%kh, %%lane, %s] : vector<4xi8>, "
                 "view<2x8x32x4xi8>" % (code, tx.st["ldsu"], pv, cz))
        tx.note("truncs")
        return [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        tx.st["view_off_%s" % m.group(1)] = m.group(3)   # already %-prefixed
        tx.note("views")
        return [retyped6(line)]
    m = R_LOAD.search(s)
    if m:
        tx.note("loads")
        return [retyped(line)]
    m = R_STORE.search(s)
    if m:
        code = m.group(1)
        d16 = tx.st["d16_%s" % code]
        off = tx.st.get("view_off_%s" % m.group(2))
        if off not in (tx.st.get("ko_var"), tx.st.get("vo_var")):
            die("%s: store offset %s is neither the K (%s) nor the V (%s) code base"
                % (tx.name, off, tx.st.get("ko_var"), tx.st.get("vo_var")))
        args = list(tx.st["ko_args"])
        E = []
        # --- barrier: the group's 4 lanes' u-codes must all be in LDS before any
        # lane packs them.  Straight-line body, so every lane reaches this barrier.
        E.append("kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)")
        E_group6(tx, E)                       # kbl = lane/4 = group index 0..7
        c4 = E_const(tx, E, "index", 4)
        c2 = E_const(tx, E, "index", 2)   # FIX 2026-12-19: real 3g+2 offset (was c4)
        c1 = E_const(tx, E, "index", 1)
        c0 = E_const(tx, E, "index", 0)
        base = tx.fresh()
        E.append("%s = index.mul %s, %s : index" % (base, tx.st["kbl"], c4))
        b1 = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (b1, base, c1))
        b2 = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (b2, b1, c1))
        b3 = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (b3, b2, c1))
        plane = tx.st["plane_%s" % code]
        pv = E_const(tx, E, "index", plane)
        ldsu = tx.st["ldsu"]
        LV = "view<2x8x32x4xi8>"
        c03 = tx.fresh()
        E.append("%s = vector.load %s[%s, %%kh, %s, %s] : %s -> vector<4xi8>"
                 % (c03, ldsu, pv, base, c0, LV))
        c47 = tx.fresh()
        E.append("%s = vector.load %s[%s, %%kh, %s, %s] : %s -> vector<4xi8>"
                 % (c47, ldsu, pv, b1, c0, LV))
        c811 = tx.fresh()
        E.append("%s = vector.load %s[%s, %%kh, %s, %s] : %s -> vector<4xi8>"
                 % (c811, ldsu, pv, b2, c0, LV))
        c1215 = tx.fresh()
        E.append("%s = vector.load %s[%s, %%kh, %s, %s] : %s -> vector<4xi8>"
                 % (c1215, ldsu, pv, b3, c0, LV))
        # --- pack 16 u-codes -> 12 bytes (3 x 4-byte windows), probe op set ---
        m15 = tx.fresh()
        E.append("%s = vector.splati 15 : vector<4xi8>" % m15)
        m3 = tx.fresh()
        E.append("%s = vector.splati 3 : vector<4xi8>" % m3)
        s2 = tx.fresh()
        E.append("%s = vector.splati 2 : vector<4xi8>" % s2)
        s4 = tx.fresh()
        E.append("%s = vector.splati 4 : vector<4xi8>" % s4)
        s6 = tx.fresh()
        E.append("%s = vector.splati 6 : vector<4xi8>" % s6)
        p1 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (p1, c03, m15))
        p2 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (p2, c811, m15))
        p3 = tx.fresh()
        E.append("%s = vector.shli %s, %s : vector<4xi8>" % (p3, p2, s4))
        W0 = tx.fresh()
        E.append("%s = vector.ori %s, %s : vector<4xi8>" % (W0, p1, p3))
        p4 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (p4, c47, m15))
        p5 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (p5, c1215, m15))
        p6 = tx.fresh()
        E.append("%s = vector.shli %s, %s : vector<4xi8>" % (p6, p5, s4))
        W1 = tx.fresh()
        E.append("%s = vector.ori %s, %s : vector<4xi8>" % (W1, p4, p6))
        # FIX 2026-12-19: the high2 plane holds bits 5:4 of each u-code, so the
        # mask has to be applied to (u >> 4), not to u (that took bits 1:0).
        h0 = tx.fresh()
        E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (h0, c03, s4))
        t0 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (t0, h0, m3))
        h1 = tx.fresh()
        E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (h1, c47, s4))
        t1 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (t1, h1, m3))
        t2 = tx.fresh()
        E.append("%s = vector.shli %s, %s : vector<4xi8>" % (t2, t1, s2))
        h3 = tx.fresh()
        E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (h3, c811, s4))
        t3 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (t3, h3, m3))
        t4 = tx.fresh()
        E.append("%s = vector.shli %s, %s : vector<4xi8>" % (t4, t3, s4))
        h5 = tx.fresh()
        E.append("%s = vector.shrui %s, %s : vector<4xi8>" % (h5, c1215, s4))
        t5 = tx.fresh()
        E.append("%s = vector.andi %s, %s : vector<4xi8>" % (t5, h5, m3))
        t6 = tx.fresh()
        E.append("%s = vector.shli %s, %s : vector<4xi8>" % (t6, t5, s6))
        t7 = tx.fresh()
        E.append("%s = vector.ori %s, %s : vector<4xi8>" % (t7, t0, t2))
        t8 = tx.fresh()
        E.append("%s = vector.ori %s, %s : vector<4xi8>" % (t8, t4, t6))
        W2 = tx.fresh()
        E.append("%s = vector.ori %s, %s : vector<4xi8>" % (W2, t7, t8))
        # --- window indices 3g, 3g+1, 3g+2 and the three 4-byte stores ---
        c3 = E_const(tx, E, "index", 3)
        w0 = tx.fresh()
        E.append("%s = index.mul %s, %s : index" % (w0, tx.st["kbl"], c3))
        w0b = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 21)] : index" % (w0b, w0, w0))
        w1 = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (w1, w0b, c1))
        w1b = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 23)] : index" % (w1b, w1, w1))
        w2 = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (w2, w0b, c2))  # 3g+2
        w2b = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 23)] : index" % (w2b, w2, w2))
        CV = "view<8x24x4xi8>"
        cv = m.group(2)
        E.append("vector.store %s, %%%s[%%kh, %s, %s] : vector<4xi8>, %s"
                 % (W0, cv, w0b, c0, CV))
        E.append("vector.store %s, %%%s[%%kh, %s, %s] : vector<4xi8>, %s"
                 % (W1, cv, w1b, c0, CV))
        E.append("vector.store %s, %%%s[%%kh, %s, %s] : vector<4xi8>, %s"
                 % (W2, cv, w2b, c0, CV))
        # --- scale store (g_kv_offset8s + scb + view<8x8xf16>[head, group]) ---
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
        E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>" % (sv, so))
        E.append("view.store %s, %s[%%kh, %s] : f16, view<8x8xf16>"
                 % (d16, sv, tx.st["kbl"]))
        tx.note("stores")
        tx.note("scale_views")
        return [ind + l for l in E]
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
    K scale row (scb + sco0).

    kv6: each 4-code load becomes two 4-byte window loads (the low4 window and
    the W2 window, indices cached by the preamble from lane/4 and lane%4) plus
    the quarter unpack, rebindng the input's code SSA under the same name as a
    vector<4xi8> of u-codes.  Scale views are view<8x8xf16> (8 groups/head).
    """
    b = tx.body
    names, head = unit_tail(tx, start, b[start].strip().split(" = ")[0].lstrip("%"))
    kh8, k4 = names["kh8"], names["k4"]
    vo, vh8, v4 = names["vo"], names["vh8"], names["v4"]
    out = {}
    # C: K code view retype (8x24x4 window geometry) + K scale view
    Ec = []
    ksv = tx.fresh()
    Ec.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>" % (ksv, sco))
    out[start + 1] = [b[start + 1].replace("view<8x32x4xf8E4M3>", "view<8x24x4xi8>")]
    out[start + 1] += [ind + l for l in Ec]
    # D: K load -> two window loads + quarter unpack + scale load + splat
    Ed = []
    a = tx.fresh()
    Ed.append("%s = vector.load %%kc[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
              % (a, head, tx.st["wlo"]))
    c = tx.fresh()
    Ed.append("%s = vector.load %%kc[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
              % (c, head, tx.st["ww2"]))
    E_unpack_quarter(tx, Ed, a, c, tx.st["shN"], tx.st["shK"], "%" + kh8)
    s16 = tx.fresh()
    Ed.append("%s = view.load %s[%s, %s] : view<8x8xf16> -> f16"
              % (s16, ksv, head, tx.st["kbl"]))
    spl = E_scale_splat(tx, Ed, s16, 4)
    out[start + 2] = [ind + l for l in Ed]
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
    Eg.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>" % (vsv, svo))
    out[start + 5] = [b[start + 5].replace("view<8x32x4xf8E4M3>", "view<8x24x4xi8>")]
    out[start + 5] += [ind + l for l in Eg]
    # H: V load -> two window loads + quarter unpack + scale load + splat
    Eh = []
    a = tx.fresh()
    Eh.append("%s = vector.load %%vc[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
              % (a, head, tx.st["wlo"]))
    c = tx.fresh()
    Eh.append("%s = vector.load %%vc[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
              % (c, head, tx.st["ww2"]))
    E_unpack_quarter(tx, Eh, a, c, tx.st["shN"], tx.st["shK"], "%" + vh8)
    vs16 = tx.fresh()
    Eh.append("%s = view.load %s[%s, %s] : view<8x8xf16> -> f16"
              % (vs16, vsv, head, tx.st["kbl"]))
    vspl = E_scale_splat(tx, Eh, vs16, 4)
    out[start + 6] = [ind + l for l in Eh]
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
        E_quarter(tx, E)
        tx.st["preamble"] = True
        # the code position term: 1024 B/plane-position (f8) -> 768 (kv6)
        return [ind + "%pos_bytes = index.constant 768 : offset"] + [ind + l for l in E]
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
            # A: keep + js_off (j * 128, the scale position term, kv6 sidecar)
            Ea = []
            js = tx.fresh()
            Ea.append("%s = index.scale %%%s, %s : index, offset -> offset"
                      % (js, m.group(2), tx.st["c128"]))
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
        E_quarter(tx, E)
        tx.st["preamble"] = True
        return [ind + "%pos_bytes = index.constant 768 : offset"] + [ind + l for l in E]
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
        tx.st["preamble"] = True
        # code position term 1024 -> 768 (kv6); only feeds %plane_stride here
        return [ind + "%pos_bytes = index.constant 768 : offset"] + [ind + l for l in E]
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
            E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>"
                     % (sv, tx.st["sco_" + sfx]))
            tx.st["ksv_" + sfx] = sv
        elif nm.startswith("v_cache_"):
            sfx = nm[len("v_cache_"):]
            sv = tx.fresh()
            E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>"
                     % (sv, tx.st["svoff_" + sfx]))
            tx.st["vsv_" + sfx] = sv
        else:
            die("%s: flash2 f8 view %s is neither k_cache_* nor v_cache_*" % (tx.name, nm))
        tx.note("views")
        tx.note("scale_views")
        # 8x128xf8 (head, 128 dim) -> 8x24x4xi8 (head, 4-byte window, 4)
        return [line.replace("view<8x128xf8E4M3>", "view<8x24x4xi8>")] + [ind + l for l in E]
    m = R_LOAD.search(s)
    if m:
        nm, idx = m.group(2), [t.strip() for t in m.group(3).split(",")]
        code = m.group(1)
        E = []
        if nm.startswith("k_cache_") or nm.startswith("v_cache_"):
            sfx = nm.split("k_cache_")[-1].split("v_cache_")[-1]
            sv = tx.st["ksv_" + sfx] if nm.startswith("k_cache_") else tx.st["vsv_" + sfx]
            kv, stdim = idx[0], idx[1]
            # st_dim is a multiple of 16 in [0,112): one whole 16-code group
            c16 = E_const(tx, E, "index", 16)
            c3 = E_const(tx, E, "index", 3)
            c1i = E_const(tx, E, "index", 1)
            c2i = E_const(tx, E, "index", 2)
            g = tx.fresh()
            E.append("%s = index.div %s, %s : index" % (g, stdim, c16))
            gb = tx.fresh()
            E.append("%s = index.assume %s [range(%s, 0, 8)] : index" % (gb, g, g))
            w0 = tx.fresh()
            E.append("%s = index.mul %s, %s : index" % (w0, gb, c3))
            w0b = tx.fresh()
            E.append("%s = index.assume %s [range(%s, 0, 22)] : index" % (w0b, w0, w0))
            w1 = tx.fresh()
            E.append("%s = index.add %s, %s : index" % (w1, w0b, c1i))
            w1b = tx.fresh()
            E.append("%s = index.assume %s [range(%s, 0, 23)] : index" % (w1b, w1, w1))
            w2 = tx.fresh()
            E.append("%s = index.add %s, %s : index" % (w2, w0b, c2i))
            w2b = tx.fresh()
            E.append("%s = index.assume %s [range(%s, 0, 24)] : index" % (w2b, w2, w2))
            a = tx.fresh()
            E.append("%s = vector.load %s[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
                     % (a, "%" + nm, kv, w0b))
            bb = tx.fresh()
            E.append("%s = vector.load %s[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
                     % (bb, "%" + nm, kv, w1b))
            c = tx.fresh()
            E.append("%s = vector.load %s[%s, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
                     % (c, "%" + nm, kv, w2b))
            E_unpack_full(tx, E, a, bb, c, "%" + code)
            s16 = tx.fresh()
            E.append("%s = view.load %s[%s, %s] : view<8x8xf16> -> f16" % (s16, sv, kv, gb))
            spl = E_scale_splat(tx, E, s16, 16, "f16")
            tx.st["scale_" + code] = spl
        else:
            die("%s: flash2 f8 load view %s is not a k_cache_*/v_cache_* view"
                % (tx.name, nm))
        tx.note("loads")
        return [ind + l for l in E]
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
    m = R_POSB.search(s)
    if m:
        # code position term: 1024 B/plane-position (f8) -> 768 (kv6)
        return [ind + "%pos_bytes = index.constant 768 : offset"]
    m = R_PAGEB.search(s)
    if m:
        # code page: 16 positions x 768 B = 12288 B (kv6)
        return [ind + "%page_bytes = index.constant 12288 : offset"]
    m = R_C256O.search(s)
    if m:
        # head-row stride: 8 heads x 128 B (f8) -> 8 x 96 B (kv6 code row)
        return [ind + "%c256_o = index.constant 96 : offset"]
    m = R_C128O.search(s)
    if m:
        # K chunk-2 code delta: 64 B (f8: dims 64..127) -> 48 B (kv6: the second
        # half of the 96 B head row)
        return [ind + "%c128_o = index.constant 48 : offset"]
    m = R_C16O.search(s)
    if m:
        # the 8 B-per-8-dim chunk stride has no kv6 counterpart: kc_off/vc_off
        # are rewritten to the head-row base and the dim term moves into the
        # window indices, so this constant is dropped.
        return []
    m = R_KCOFF.search(s)
    if m:
        # K chunk 1: dims 8*l_d4..+7 -> 16-code group l_d4/2, half l_d4&1
        E = []
        c2 = E_const(tx, E, "index", 2)
        g1d = tx.fresh()
        E.append("%s = index.div %%l_d4, %s : index" % (g1d, c2))
        g1 = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 4)] : index" % (g1, g1d, g1d))
        h1 = tx.fresh()
        E.append("%s = index.rem %%l_d4, %s : index" % (h1, c2))
        E.append("%kc_off = index.constant 0 : offset")
        tx.st["g1b"], tx.st["h1"] = g1, h1
        return [ind + l for l in E]
    m = R_VCOFF.search(s)
    if m:
        # V: dims 8*v_ch0..+7 -> 16-code group v_ch0/2, half v_ch0&1
        E = []
        c2 = E_const(tx, E, "index", 2)
        gvd = tx.fresh()
        E.append("%s = index.div %%v_ch0, %s : index" % (gvd, c2))
        gv = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 8)] : index" % (gv, gvd, gvd))
        hv = tx.fresh()
        E.append("%s = index.rem %%v_ch0, %s : index" % (hv, c2))
        E.append("%vc_off = index.constant 0 : offset")
        tx.st["gvb"], tx.st["hv"] = gv, hv
        return [ind + l for l in E]
    m = R_LDD1.search(s)
    if m and "preamble" not in tx.st:
        for k in ("g1b", "h1", "gvb", "hv"):
            if k not in tx.st:
                die("%s: preamble without the kc_off/vc_off rewrites (%s missing)"
                    % (tx.name, k))
        E = []
        E_geo(tx, E)
        # plane term: k_plane*pool*128 (+ sca for V), selected by %is_k
        skp = tx.fresh()
        E.append("%s = index.scale %%k_plane, %s : index, offset -> offset"
                 % (skp, tx.st["sca"]))
        svp = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (svp, skp, tx.st["sca"]))
        splo = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : offset" % (splo, skp, svp))
        # position term: k_in_pg*128 (K) / v_kp0*128 (V) -- the kv6 scale sidecar
        # is 128 B/plane-position (8 heads x 8 groups x f16)
        skpos = tx.fresh()
        E.append("%s = index.scale %%k_in_pg, %s : index, offset -> offset"
                 % (skpos, tx.st["c128"]))
        svpos = tx.fresh()
        E.append("%s = index.scale %%v_kp0, %s : index, offset -> offset"
                 % (svpos, tx.st["c128"]))
        sbo = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : offset" % (sbo, skpos, svpos))
        # side-arena base pool*12288 + plane + position terms
        sbas0 = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sbas0, tx.st["scb"], splo))
        sbas = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sbas, sbas0, sbo))
        tx.st["sbas"] = sbas
        # second-load scale delta: K stays in position (group +4), V next
        # position (+128 B)
        cero = E_const(tx, E, "offset", 0)
        sd1 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : offset" % (sd1, cero, tx.st["c128"]))
        tx.st["sd1"] = sd1
        # windows: the half unpack (h = l_d4&1 / v_ch0&1) needs all three of
        # the group's window words (3g, 3g+1, 3g+2); K chunk 2 is group g1+4
        # (the la1 view is already +48 B in, so its window indices are the
        # relative 3g1+j again).
        c1 = E_const(tx, E, "index", 1)
        c4 = E_const(tx, E, "index", 4)
        g2d = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (g2d, tx.st["g1b"], c4))
        g2 = tx.fresh()
        E.append("%s = index.assume %s [range(%s, 0, 8)] : index" % (g2, g2d, g2d))
        trips = []
        for wkey, wg in (("K1", tx.st["g1b"]), ("K2", g2), ("V", tx.st["gvb"])):
            w0, w2 = E_windows_g(tx, E, wg, "%c0", "win_" + wkey)
            w1 = tx.fresh()
            E.append("%s = index.add %s, %s : index" % (w1, w0, c1))
            w1b = tx.fresh()
            E.append("%s = index.assume %s [range(%s, 0, 23)] : index"
                     % (w1b, w1, w1))
            trips.append((w0, w1b, w2))
        (k1a, k1b, k1c), (k2a, k2b, k2c), (va, vb, vc) = trips
        f0 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (f0, k1a, va))
        f1 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (f1, k1b, vb))
        f2 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (f2, k1c, vc))
        s0 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (s0, k2a, va))
        s1 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (s1, k2b, vb))
        s2 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (s2, k2c, vc))
        tx.st["f_w0"], tx.st["f_w1"], tx.st["f_w2"] = f0, f1, f2
        tx.st["s_w0"], tx.st["s_w1"], tx.st["s_w2"] = s0, s1, s2
        # half shift: h = select(is_k, h1, hv); mSh = 4h (i8 splat, 4xi8 and
        # its 8xi8 twin mSh8 for the concat(W0,W1) low-nibble path)
        hs = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index"
                 % (hs, tx.st["h1"], tx.st["hv"]))
        c4i = E_const(tx, E, "index", 4)
        shAd = tx.fresh()
        E.append("%s = index.mul %s, %s : index" % (shAd, hs, c4i))
        tx.st["mSh"] = E_i8splat(tx, E, shAd, 4, "mSh")
        mSh8 = tx.fresh()
        E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>"
                 % (mSh8, tx.st["mSh"], tx.st["mSh"]))
        tx.st["mSh8"] = mSh8
        # scalar (i32/SGPR) shift constants for the scalar unpack path: the
        # vector unpack inflates this def's VGPR demand ~7x per op (ladder:
        # 192 -> 214 with 3 ops, -> 256 with 10; the def must stay <= 238), so
        # the default site decodes in scalar ops and builds the 8xi8 u-code
        # vector with from_elements.
        sh_i32 = tx.fresh()
        E.append("%s = index.cast %s : index to i32" % (sh_i32, shAd))
        c2s = tx.fresh()
        E.append("%s = scalar.constant 2 : i32" % c2s)
        c15s = tx.fresh()
        E.append("%s = scalar.constant 15 : i32" % c15s)
        c3s = tx.fresh()
        E.append("%s = scalar.constant 3 : i32" % c3s)
        c4s = tx.fresh()
        E.append("%s = scalar.constant 4 : i32" % c4s)
        shj, shj2 = [], []
        for j in range(4):
            if j == 0:
                sj = sh_i32
            else:
                sj = tx.fresh()
                cc = tx.fresh()
                E.append("%s = scalar.constant %d : i32" % (cc, 8 * j))
                E.append("%s = scalar.addi %s, %s : i32" % (sj, sh_i32, cc))
            shj.append(sj)
            sj2 = tx.fresh()
            E.append("%s = scalar.addi %s, %s : i32" % (sj2, sj, c2s))
            shj2.append(sj2)
        tx.st["sc_shj"], tx.st["sc_shj2"] = shj, shj2
        tx.st["sc_c15"], tx.st["sc_c3"], tx.st["sc_c4"] = c15s, c3s, c4s
        # scale groups: chunk1 = select(is_k, g1, gv); chunk2 = select(is_k, g1+4, gv)
        sbl0 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index"
                 % (sbl0, tx.st["g1b"], tx.st["gvb"]))
        sbl1 = tx.fresh()
        E.append("%s = scf.select %%is_k, %s, %s : index" % (sbl1, g2, tx.st["gvb"]))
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
        # kv6 scale page: 16 positions x 128 B = 2048 B (int8: 1024 B)
        c2048 = E_const(tx, E, "offset", 2048)
        spo0 = tx.fresh()
        E.append("%s = index.scale %s, %s : index, offset -> offset"
                 % (spo0, p0, c2048))
        spo1 = tx.fresh()
        E.append("%s = index.scale %s, %s : index, offset -> offset"
                 % (spo1, p1, c2048))
        spsel = tx.fresh()
        E.append("%s = scf.select %%ld_use_p1, %s, %s : offset" % (spsel, spo1, spo0))
        sla0 = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sla0, tx.st["sbas"], spsel))
        sla1 = tx.fresh()
        E.append("%s = index.add %s, %s : offset" % (sla1, sla0, tx.st["sd1"]))
        slv0 = tx.fresh()
        E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>" % (slv0, sla0))
        slv1 = tx.fresh()
        E.append("%s = buffer.view %%arena[%s] : buffer -> view<8x8xf16>" % (slv1, sla1))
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
        # code view view<8xf8E4M3> -> view<8x24x4xi8> (8 heads x 24 windows x 4)
        # + an i32 twin of the same bytes for the scalar unpack path
        return [line.replace("view<8xf8E4M3>", "view<8x24x4xi8>")
                , ind + "%%%s_32 = buffer.view %%arena[%s] : buffer -> view<8x24xi32>" % (nm, off)]
    m = R_LOAD.search(s)
    if m:
        code, view = m.group(1), m.group(2)
        tx.st["load_view_%s" % code] = view
        E = []
        if view.startswith("lv1"):
            w0, w1, w2 = tx.st["s_w0"], tx.st["s_w1"], tx.st["s_w2"]
        elif view.startswith("lv0"):
            w0, w1, w2 = tx.st["f_w0"], tx.st["f_w1"], tx.st["f_w2"]
        else:
            die("%s: far f8 load view %s is not lv0_*/lv1_*" % (tx.name, view))
        kvmin = os.environ.get("KV6_FAR_MIN")
        if kvmin in ("1", "2", "3", "4"):
            a = tx.fresh()
            E.append("%s = vector.load %s[%%kv, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
                     % (a, "%" + view, w0))
        if kvmin == "1":
            E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>"
                     % ("%" + code, a, a))
            tx.note("loads")
            return [ind + l for l in E]
        if kvmin in ("2", "3", "4"):
            b = tx.fresh()
            E.append("%s = vector.load %s[%%kv, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
                     % (b, "%" + view, w1))
        if kvmin == "2":
            E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>"
                     % ("%" + code, a, a))
            tx.note("loads")
            return [ind + l for l in E]
        if kvmin in ("3", "4"):
            c = tx.fresh()
            E.append("%s = vector.load %s[%%kv, %s, %%c0] : view<8x24x4xi8> -> vector<4xi8>"
                     % (c, "%" + view, w2))
        if os.environ.get("KV6_FAR_MIN") == "3":
            E_unpack_consts4(tx, E)
            E_unpack_consts8(tx, E)
            m158 = tx.st["uc8"][0]
            x1 = tx.fresh()
            E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>" % (x1, a, b))
            x2 = tx.fresh()
            E.append("%s = vector.shrui %s, %s : vector<8xi8>" % (x2, x1, tx.st["mSh8"]))
            E.append("%s = vector.andi %s, %s : vector<8xi8>" % ("%" + code, x2, m158))
            tx.note("loads")
            return [ind + l for l in E]
        if os.environ.get("KV6_FAR_MIN") == "4":
            E_unpack_half(tx, E, a, b, c, tx.st["mSh"], tx.st["mSh8"], "%" + code)
            tx.note("loads")
            return [ind + l for l in E]
        # default: scalar SGPR path (zero VGPR delta, see E_unpack_half_scalar)
        v32 = view + "_32"
        W0 = tx.fresh()
        E.append("%s = view.load %s[%%kv, %s] : view<8x24xi32> -> i32"
                 % (W0, "%" + v32, w0))
        W1 = tx.fresh()
        E.append("%s = view.load %s[%%kv, %s] : view<8x24xi32> -> i32"
                 % (W1, "%" + v32, w1))
        W2 = tx.fresh()
        E.append("%s = view.load %s[%%kv, %s] : view<8x24xi32> -> i32"
                 % (W2, "%" + v32, w2))
        E_unpack_half_scalar(tx, E, W0, W1, W2, "%" + code)
        tx.note("loads")
        return [ind + l for l in E]
    m = R_EXT.search(s)
    if m:
        dst, code, width, target = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        view = tx.st["load_view_%s" % code]
        if ("view_slv_" + view) not in tx.st:
            die("%s: far extf source %s (view %s) has no scale view" % (tx.name, code, view))
        slv, blk = tx.st["view_slv_%s" % view]
        E = []
        s16 = tx.fresh()
        E.append("%s = view.load %s[%%kv, %s] : view<8x8xf16> -> f16" % (s16, slv, blk))
        tgt = "f16" if target == "f16" else "f32"
        spl = E_scale_splat(tx, E, s16, width, tgt)
        E_dequant(tx, E, "%" + code, width, spl, "%" + dst, tgt)
        tx.note("exts")
        return [ind + l for l in E]
    return None


# --- q1/q2/q4 family: inline page set, position = 2*dim0 + hf, block = c/4 --
def _q_preamble(tx, E):
    """E_geo + the per-lane group/half geometry, once per def.

    c = lane%16 (0..15): the old 8-byte f8 load at row offset 8c covered 8
    consecutive dims = half (c&1) of 16-code group (c/2).  The kv6 arena keeps
    each group's 16 u-codes in three 4-byte windows (3g, 3g+1, 3g+2), so the
    unpack reads all three; the cached shift splats are shA = 4h, shB = 4h+2.
    """
    E_geo(tx, E)
    c16 = E_const(tx, E, "index", 16)
    cd = tx.fresh()
    E.append("%s = index.rem %%lane, %s : index" % (cd, c16))
    c = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 16)] : index" % (c, cd, cd))
    tx.st["q_c"] = c
    c2 = E_const(tx, E, "index", 2)
    c4 = E_const(tx, E, "index", 4)
    c1 = E_const(tx, E, "index", 1)
    cgd = tx.fresh()
    E.append("%s = index.div %s, %s : index" % (cgd, c, c2))
    cg = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 8)] : index" % (cg, cgd, cgd))
    ch = tx.fresh()
    E.append("%s = index.rem %s, %s : index" % (ch, c, c2))
    tx.st["q_cg"], tx.st["q_ch"] = cg, ch
    w0, w2 = E_windows_g(tx, E, cg, "%c0", "qwin")
    w1 = tx.fresh()
    E.append("%s = index.add %s, %s : index" % (w1, w0, c1))
    w1b = tx.fresh()
    E.append("%s = index.assume %s [range(%s, 0, 23)] : index" % (w1b, w1, w1))
    tx.st["q_w0"], tx.st["q_w1"], tx.st["q_w2"] = w0, w1b, w2
    shAd = tx.fresh()
    E.append("%s = index.mul %s, %s : index" % (shAd, ch, c4))
    tx.st["q_mSh"] = E_i8splat(tx, E, shAd, 4, "qmSh")
    mSh8 = tx.fresh()
    E.append("%s = vector.concat<0> %s, %s : vector<4xi8>, vector<4xi8> -> vector<8xi8>"
             % (mSh8, tx.st["q_mSh"], tx.st["q_mSh"]))
    tx.st["q_mSh8"] = mSh8
    return E


def _q_phys(tx, ind):
    """Per-physical-page scale views, emitted after each %phys line.

    A kv6 scale page is 16 positions x 128 B (8 heads x 8 groups x f16)
    = 2048 B.  One page view per plane (K, V) replaces the per-access views
    and their index arithmetic in the hot loops.
    """
    E = []
    c2048 = E_const(tx, E, "offset", 2048)
    spg = tx.fresh()
    E.append("%s = index.scale %%phys, %s : index, offset -> offset"
             % (spg, c2048))
    skpl = tx.fresh()
    E.append("%s = index.scale %%k_plane, %s : index, offset -> offset"
             % (skpl, tx.st["sca"]))
    # side-arena base pool*12288 + plane term + page-position term
    skb0 = tx.fresh()
    E.append("%s = index.add %s, %s : offset" % (skb0, tx.st["scb"], skpl))
    skbase = tx.fresh()
    E.append("%s = index.add %s, %s : offset" % (skbase, skb0, spg))
    svbase = tx.fresh()
    E.append("%s = index.add %s, %s : offset" % (svbase, skbase, tx.st["sca"]))
    skpg = tx.fresh()
    E.append("%s = buffer.view %%arena[%s] : buffer -> view<16x8x8xf16>"
             % (skpg, skbase))
    svpg = tx.fresh()
    E.append("%s = buffer.view %%arena[%s] : buffer -> view<16x8x8xf16>"
             % (svpg, svbase))
    tx.st["skbase"], tx.st["svbase"] = skbase, svbase
    tx.st["skpg"], tx.st["svpg"] = skpg, svpg
    return E


def _q_dequant_arena(tx, E, code, width, base, posv, hf, kh, dst, target):
    """Per-position arena scale + dequant for a q1/q4 code vector.

    The code vector is already the unpacked 8 u-codes (vector<8xi8>, rebound
    at R_LOAD).  Position = 2*dim0 + hf (the page is 16 positions = 8 dim0
    x 2 hf); group = c/2 (def-level, cached).  `base` is the page view name
    (`skpg` for K, `svpg` for V).
    """
    c2 = E_const(tx, E, "index", 2)
    pd = tx.fresh()
    E.append("%s = index.mul %s, %s : index" % (pd, posv, c2))
    pos = tx.fresh()
    E.append("%s = index.add %s, %s : index" % (pos, pd, hf))
    s16 = tx.fresh()
    E.append("%s = view.load %s[%s, %s, %s] : view<16x8x8xf16> -> f16"
             % (s16, base, pos, kh, tx.st["q_cg"]))
    spl = E_scale_splat(tx, E, s16, width, target)
    E_dequant(tx, E, "%" + code, width, spl, "%" + dst, target)


def _q_window_loads(tx, view, i0, i1, i2, code):
    """The three window-word loads of the lane's group + the half unpack, which
    rebinds the original name %code as an 8xi8 u-code vector (downstream
    references keep working).  Returns the emitted lines."""
    E = []
    a = tx.fresh()
    E.append("%s = vector.load %s[%s, %s, %s, %s, %%c0] : "
             "view<8x2x8x24x4xi8> -> vector<4xi8>"
             % (a, "%" + view, i0, i1, i2, tx.st["q_w0"]))
    b = tx.fresh()
    E.append("%s = vector.load %s[%s, %s, %s, %s, %%c0] : "
             "view<8x2x8x24x4xi8> -> vector<4xi8>"
             % (b, "%" + view, i0, i1, i2, tx.st["q_w1"]))
    c = tx.fresh()
    E.append("%s = vector.load %s[%s, %s, %s, %s, %%c0] : "
             "view<8x2x8x24x4xi8> -> vector<4xi8>"
             % (c, "%" + view, i0, i1, i2, tx.st["q_w2"]))
    E_unpack_half(tx, E, a, b, c, tx.st["q_mSh"], tx.st["q_mSh8"], "%" + code)
    return E


def tx_q1(tx, i, s):
    line = tx.body[i]
    ind = tx.ind(line)
    if i in tx.fuse_drop:
        return []
    m = R_POSB.search(s)
    if m:
        # code position term: 1024 B/plane-position (f8) -> 768 (kv6)
        return [ind + "%pos_bytes = index.constant 768 : offset"]
    m = R_PAGEB.search(s)
    if m:
        # code page: 16 positions x 768 B = 12288 B (kv6)
        return [ind + "%page_bytes = index.constant 12288 : offset"]
    if R_S52C.match(s):
        return [ind + "// kv6-apu-port-20261218: workgroup KV page staged as 4-bit "
                     "u-codes (4096 B = 2 planes x 8 rb x 2 hf x 16 c x 8 xi8) + f16 "
                     "group scales (512 B, view<2x16x8xf16>) at offset 4096; "
                     "workgroup total 4608 B (plan section 4.1)"]
    m = R_CLDS.search(s)
    if m:
        return [line.replace("4096", "4608")]
    m = R_LDSV.search(s)
    if m:
        E = []
        c4096 = E_const(tx, E, "offset", 4096)
        ldss = tx.fresh()
        E.append("%s = buffer.view %%lds[%s] : buffer -> view<2x16x8xf16>"
                 % (ldss, c4096))
        tx.st["ldss"] = ldss
        return [line.replace("view<2x8x2x16x8xf8E4M3>", "view<2x8x2x16x8xi8>")] + [ind + l for l in E]
    m = R_KPLANE.search(s)
    if m and "preamble" not in tx.st:
        E = _q_preamble(tx, [])
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_PHYS.search(s)
    if m:
        E = _q_phys(tx, ind)
        return [line] + [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        tx.note("views")
        # kpg_*/vpg_*: 8x2x8x16x8xf8E4M3 -> 8x2x8x24x4xi8 (window geometry)
        # ldsv: staged f8E4M3 -> xi8 (u-codes)
        return [line.replace("view<8x2x8x16x8xf8E4M3>", "view<8x2x8x24x4xi8>")
                    .replace("view<2x8x2x16x8xf8E4M3>", "view<2x8x2x16x8xi8>")]
    m = R_LOAD.search(s)
    if m:
        code, view = m.group(1), m.group(2)
        idx = [t.strip() for t in m.group(3).split(",")]
        tx.st["load_map_%s" % code] = (view, idx)
        tx.note("loads")
        if view in ("kpg_far", "vpg_far", "kpg_nr", "vpg_nr"):
            # 8-byte f8 load -> the group's three window loads + the half
            # unpack, rebound as 8 u-codes (vector<8xi8>) under the same name.
            E = _q_window_loads(tx, view, idx[0], idx[1], idx[2], code)
            return [ind + l for l in E]
        # ldsv consumer loads: pure retype (u-codes, already unpacked in staging)
        return [retyped(line)]
    m = R_STORE.search(s)
    if m:
        idx = [t.strip() for t in m.group(3).split(",")]
        view = m.group(2)
        if view != "ldsv":
            return None                 # not the staging loop; pass through
        plane, si, hf, c = idx[0], idx[1], idx[2], idx[3]
        E = []
        c2 = E_const(tx, E, "index", 2)
        pd = tx.fresh()
        E.append("%s = index.mul %s, %s : index" % (pd, si, c2))
        pos = tx.fresh()
        E.append("%s = index.add %s, %s : index" % (pos, pd, hf))
        pv = tx.st["skpg"] if plane == "%c0" else tx.st["svpg"]
        s16 = tx.fresh()
        E.append("%s = view.load %s[%s, %%kh, %s] : view<16x8x8xf16> -> f16"
                 % (s16, pv, pos, tx.st["q_cg"]))
        E.append("view.store %s, %s[%s, %s, %s] : f16, view<2x16x8xf16>"
                 % (s16, tx.st["ldss"], plane, pos, tx.st["q_cg"]))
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
            # staged scales: [plane, 2*rb+hf, c/2]
            plane, rb, hf = idx[0], idx[1], idx[2]
            c2 = E_const(tx, E, "index", 2)
            pd = tx.fresh()
            E.append("%s = index.mul %s, %s : index" % (pd, rb, c2))
            pos = tx.fresh()
            E.append("%s = index.add %s, %s : index" % (pos, pd, hf))
            s16 = tx.fresh()
            E.append("%s = view.load %s[%s, %s, %s] : view<2x16x8xf16> -> f16"
                     % (s16, tx.st["ldss"], plane, pos, tx.st["q_cg"]))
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
    m = R_POSB.search(s)
    if m:
        return [ind + "%pos_bytes = index.constant 768 : offset"]
    m = R_PAGEB.search(s)
    if m:
        return [ind + "%page_bytes = index.constant 12288 : offset"]
    m = R_KPLANE.search(s)
    if m and "preamble" not in tx.st:
        E = _q_preamble(tx, [])
        tx.st["preamble"] = True
        return [line] + [ind + l for l in E]
    m = R_PHYS.search(s)
    if m:
        E = _q_phys(tx, ind)
        return [line] + [ind + l for l in E]
    m = R_VIEW.search(s)
    if m:
        tx.note("views")
        return [line.replace("view<8x2x8x16x8xf8E4M3>", "view<8x2x8x24x4xi8>")]
    m = R_LOAD.search(s)
    if m:
        code, view = m.group(1), m.group(2)
        idx = [t.strip() for t in m.group(3).split(",")]
        tx.st["load_map_%s" % code] = (view, idx)
        tx.note("loads")
        if view in ("kpg_far", "vpg_far", "kpg_nr", "vpg_nr"):
            E = _q_window_loads(tx, view, idx[0], idx[1], idx[2], code)
            return [ind + l for l in E]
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
    # Retype the SOURCE code addresser @g_kv_offset8 itself, 1024 -> 768.  The kv6
    # packed code view is view<8x24x4xi8> = 768 B/plane-position (8 heads x 96 B),
    # so every code offset the writers/readers compute through @g_kv_offset8 must
    # stride by 768, not the f8 1024.  All 15 call sites live in patched kernels
    # (verified: no protected root calls @g_kv_offset8), so this cannot change a
    # protected root's inlined HSACO.  `body` is a copy made above, so the clone
    # below is unaffected and keeps its own 128 B/plane-position scale stride.
    src_pb = start + pos_hits[0]
    lines[src_pb] = lines[src_pb].replace(GS_CODE_OLD, GS_CODE_NEW)
    if GS_CODE_NEW not in lines[src_pb]:
        die("@g_kv_offset8: source position_bytes retype to 768 did not apply: %r"
            % lines[src_pb])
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
def build(input_path, output_path, optimize=False, opt_variant="all", pool_bound=None):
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
    # the pool bound edit is last: it is line-local and never touches a patched def body
    lines, bound_log = pool_bound_edit(lines, pool_bound)
    out = "\n".join(lines)
    opt_log = []
    if optimize:
        if kvint8_opt is None:
            die("--opt requested but the kvint8_opt module is not present in %s; "
                "stage 1 of the kv6 port is UNOPTIMIZED (use --no-opt)" % CROOT)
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
                pool_bound=bound_log,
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
    ap.add_argument("--opt", action="store_true",
                    help="run the q1/q2/q4 optimization pass (requires the "
                         "kvint8_opt module; stage 1 of the kv6 port is "
                         "UNOPTIMIZED, so this dies while the module is absent)")
    ap.add_argument("--opt-variant", default="all", choices=["all"],
                    help="q1/q2/q4 optimization variant (stage 1: only 'all')")
    ap.add_argument("--no-opt", action="store_true",
                    help="(default) skip the q1/q2/q4 optimization pass")
    ap.add_argument("--pool-bound", choices=["inherit", "d0"], default="inherit",
                    help=("inherit: leave range(%%pool_arg,..) bounds byte-identical to the "
                          "pinned fixed program; d0: raise every 4,194,304 upper bound to "
                          f"{POOL_BOUND_D0} (the kv6-d0 pool at 64 GiB, F1 of the geometry audit)"))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.inp):
        die("input program missing: %s" % args.inp)
    in_sha = sha256_file(args.inp)
    if in_sha != INPUT_SHA256:
        print("gen_kv6_apu: WARNING: input sha %s != pinned %s -- the plan's "
              "line numbers and site assumptions may not hold" % (in_sha, INPUT_SHA256),
              file=sys.stderr)

    built = build(args.inp, args.out,
                  optimize=(args.opt and not args.no_opt), opt_variant=args.opt_variant,
                  pool_bound=(POOL_BOUND_D0 if args.pool_bound == "d0" else None))
    if not built["header_identity"]["identical"]:
        die("launch-config header identity failed: %s"
            % built["header_identity"]["mismatches"])
    if built["marker_count"] != len(PATCHED) + 1:
        die("expected %d MARKs (13 defs + the clone), found %d"
            % (len(PATCHED) + 1, built["marker_count"]))

    record = dict(campaign="kv6-d0-bound-20261219",
                  task="#2 (d0-safe pool range bound; generator reproducibility)",
                  date="2026-12-19",
                  base_campaign="kv6-apu-port-fix-20261219",
                  base_gen_sha256=("3aaf1587955c1a994bb17229d474d113e2308ddc66028898303aaf79bcfd9954"),
                  base_output_sha256="4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5",
                  fix=["range(%pool_arg, <lo>, 4194304) -> 4793488 when --pool-bound=d0 "
                       "(F1 of kv6-geometry-audit-20261219); inherited sites 16777216 untouched"],
                  input=args.inp, input_sha256=in_sha,
                  output=args.out, output_sha256=built["output_sha256"],
                  stats=built["stats"],
                  optimization=built["optimization"],
                  pool_bound=built["pool_bound"],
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
            print("gen_kv6_apu: WARNING: base compiles are not bit-deterministic "
                  "on this host; protected sha comparison recorded but weaker",
                  file=sys.stderr)
        # q1 LDS gate (plan §4.5): the staged page must report 4608 B
        q1 = compile_matrix["results"].get("output:g_ink_attn_split_span_q1", {})
        record["q1_lds_bytes"] = q1.get("lds_bytes")
        if q1.get("lds_bytes") not in (None, 4608):
            die("q1 LDS is %s, expected 4608 (plan section 4.5)" % q1.get("lds_bytes"))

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
