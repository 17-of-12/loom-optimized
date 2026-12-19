#!/usr/bin/env python3
"""check_pairing_apu.py — KV-pool format-pairing gate for kvint8-apu-port-20261217.

Port of tools/c2/kvint8-dynfix-20261201/check_pairing.py for the APU int8 sidecar
port (MASTER-PLAN G2). Enumerates EVERY pool write site and EVERY pool read site in
a .loom program and refuses (fail-closed) if any write/read pair touching the same
paged-pool plane can disagree on format.

What changes vs the 20261201 checker (each change is a blind spot it had on
bad80905, measured 2026-12-17 by running both):

  * New pool shapes: 8xi8 / 8xf8E4M3 (far's fused per-lane views),
    8x2x8x16x8xi8 / 8x2x8x16x8xf8E4M3 (q1/q2/q4 fused-token page views),
    8x2x8x16x8xf16 (drafter v2 fused draft read), scale 8x4xf16, and the q1
    workgroup-LDS views 2x8x2x16x8xi8 / 2x8x2x16x8xf8E4M3 / 2x16x4xf16.
    The old checker silently SKIPPED every one of these shapes (not in its
    POOL_SHAPES): far, q1, q2, q4 contributed zero sites to its 84.
  * Inline page provenance: far/q1/q2/q4 (and drafter v2) never call an addresser.
    Their arena offsets are tagged from the def's own arithmetic: %pos_bytes
    (1024 = paged KV code arena, 2048 = draft f16 arena), %plane_stride =
    index.scale %pool, %pos_bytes (whole-code-plane stride, vflip), plane bases
    (index.scale %plane, %plane_stride), scf.select fusion (K,V -> fused region X;
    S,S -> S), and the scale sidecar stride (%sca_plane_stride = index.scale %pool,
    64 -> scale-plane stride).
  * New region X (fused paged K/V, far's wave-select views): one family, and it
    must EQUAL the K and V families -- the plan's "K-only far fallback is NOT
    allowed (splits format)" constraint, encoded as a gate rule.
  * New region L (workgroup-LDS staging views in q1): code family must equal the
    paged code family; int8 LDS codes require an LDS scale view (2x16x4xf16) in
    the same def.
  * Scale pairing is plane-aware when resolvable: @g_kv_offset8s call sites carry
    their plane argument (%k_plane -> K; %k_plane derived by add-with-1 -> V;
    %v_plane* -> V), and a K-plane scale plus the scale-plane stride is the V-plane
    scale (plane flips K->V). An unresolvable scale plane satisfies the def-level
    requirement with a recorded WARN, never a silent pass of a resolvable mismatch.
  * Drafter/draft-arena (F) must stay f16: any non-f16 F site fails.

Regions:
  K/V : paged-pool K/V planes of the 16-plane 1024-B/pos code arena
  X   : fused paged K/V (far's scf.select %is_k views)
  S   : scale side arena (16 planes x 64 B; @g_kv_offset8s or inline scale bases)
  L   : workgroup-LDS staging views (q1)
  R   : SWA/GDN ring (@g_gdn_slots, or 1024/1040 x 8 x 32 x 4 x f16 ring geometry)
  C   : swa_cur / carry buffers (f16 only)
  F   : drafter/draft f16 paged arena (2048 B/pos; @g_kv_offset or pos_bytes 2048)

Pairing rules (any violation -> FAIL, exit 1):
  1. All paged-K sites (writes AND reads) share ONE dtype family.
  2. All paged-V sites share ONE dtype family.
  3. All fused (X) sites share ONE family, equal to the K and V families.
  4. If any paged code family is int8: every kernel writing K/V/X codes also writes
     scales, and every kernel reading them also reads scales (plane-aware when the
     site's plane is resolvable; see above). Same for V.
  5. All ring sites share ONE family and it is f16.
  6. All swa_cur/carry sites share ONE family and it is f16.
  7. All draft/f16-paged (F) sites share ONE family and it is f16.
  8. LDS code family == paged code family; int8 LDS codes => LDS scale view present.
  9. Completeness: every pool-shaped view on %arena must have classifiable offset
     provenance; pool-shaped views on unexpected buffers fail; untagged pool-shaped
     arena views fail (an unenumerated site is exactly the failure mode this check
     exists to catch; exceptions: the 1040/1024 ring shapes, which name ring
     geometry unambiguously, LDS views classified by buffer kind, and drafter-v2
     fused f16 views in a pos_bytes 2048 def).

Usage:  python3 check_pairing_apu.py PROGRAM.loom [--quiet] [--json FILE]
        python3 check_pairing_apu.py --selftest
Exit:   0 = PASS, 1 = FAIL (reasons printed as 'check_pairing_apu: FAIL: ...'),
        2 = usage/selftest failure.
"""
import json
import re
import sys
import pathlib

HERE = pathlib.Path(__file__).resolve().parent

# ---- pool-shaped view dtypes -------------------------------------------------
KCODE = {"8x32x4xi8", "8x128xi8", "8xi8", "8x2x8x16x8xi8",
         "8x32x4xf8E4M3", "8x128xf8E4M3", "8xf8E4M3", "8x2x8x16x8xf8E4M3",
         "8x24x4xi8", "8x2x8x24x4xi8", "8x24xi32"}
# ^ kv6 g16 (20261218): far's window views (8 heads x 24 x 4xi8, the scalar
#   i32 twin 8x24xi32 reads the same bytes) and q1/q2/q4 fused-token pages.
SCALE = {"8x4xf16", "16x8x4xf16", "8x8xf16", "16x8x8xf16"}
# ^ kv6 g16: 16-code groups -> 8 f16 scales per head-position (8x8xf16 far,
#   16x8x8xf16 fused-token pages).
RING = {"8x32x4xf16", "8x128xf16", "1024x8x32x4xf16", "1040x8x32x4xf16"}
RING_GEOM = {"1024x8x32x4xf16", "1040x8x32x4xf16"}          # whole ring halves: ring by geometry
SWACUR = {"[%tokens]x2x8x32x4xf16", "[%tokens]x2x8x128xf16"}
LDS_CODE = {"2x8x2x16x8xi8", "2x8x2x16x8xf8E4M3"}
LDS_SCALE = {"2x16x4xf16", "2x16x8xf16"}                    # + kv6 g16 (8 groups/pos)
FUSED_F16 = {"8x2x8x16x8xf16"}                                # drafter v2 fused draft read
F_SHAPES = {"8x32x4xf16", "8x128xf16"} | FUSED_F16            # draft f16 paged dtype set
POOL_SHAPES = KCODE | SCALE | RING | SWACUR | LDS_CODE | LDS_SCALE | FUSED_F16
RING_BUFFERS = {"swa_cur", "carry"}
# alias views: same pool bytes under a different element type; the family is
# the bytes' family, not the element type's.
FAMILY_ALIAS = {"8x24xi32": "int8"}

RE_DEFSTART = re.compile(r"^(kernel|func|config|command)\.(def|decl) ")
RE_KERNEL = re.compile(r'^kernel\.def (?:target\([^)]*\)\s+)?export\("([^"]+)"\)')
RE_KV8 = re.compile(r"\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset8\(([^)]*)\)")
RE_KV8S = re.compile(r"\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset8s\(([^)]*)\)")
RE_KV2K = re.compile(r"\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset\(")
RE_GDN = re.compile(r"\s*([%][\w.]+(?:\s*,\s*%[\w.]+)*)\s*=\s*func\.call @g_gdn_slots\(")
RE_CONST = re.compile(r"\s*(%[\w.]+)\s*=\s*index\.constant\s+(\d+)\s*:\s*(?:offset|index)")
RE_SCALEPOOL = re.compile(r"\s*(%[\w.]+)\s*=\s*index\.scale\s+(%[\w.]+),\s*(%[\w.]+)\s*:\s*index,\s*offset\s*->\s*offset")
RE_ADD = re.compile(r"\s*(%[\w.]+)\s*=\s*index\.add\s+(%[\w.]+),\s*(%[\w.]+)\s*:\s*offset")
RE_ADD_IDX = re.compile(r"\s*(%[\w.]+)\s*=\s*index\.add\s+(%[\w.]+),\s*(%[\w.]+)\s*:\s*index\b")
RE_MADD = re.compile(r"\s*(%[\w.]+)\s*=\s*index\.madd\s+(%[\w.]+),\s*(%[\w.]+),\s*(%[\w.]+)\s*:\s*offset")
RE_SEL = re.compile(r"\s*(%[\w.]+)\s*=\s*scf\.select\s+%[\w.]+,\s*(%[\w.]+),\s*(%[\w.]+)\s*:\s*offset")
RE_VIEW = re.compile(r"\s*(%[\w.]+)\s*=\s*buffer\.view\s+%\w+\[\s*(%[\w.]+)\s*\]\s*:\s*buffer\s*->\s*view<([^>]+)>")
RE_VIEWBUF = re.compile(r"\s*(%[\w.]+)\s*=\s*buffer\.view\s+%(\w+)\[")
RE_ALLOCA_WG = re.compile(r"\s*(%[\w.]+)\s*=\s*buffer\.alloca<workgroup>")
RE_STORE = re.compile(r"(?:vector|view)\.store\s+%[\w.]+,\s*(%[\w.]+)\[")
RE_LOAD = re.compile(r"(?:vector|view)\.load\s+(%[\w.]+)\[")


def family(shape):
    if shape in FAMILY_ALIAS:
        return FAMILY_ALIAS[shape]
    if "xi8" in shape:
        return "int8"
    if "f8E4M3" in shape:
        return "e4m3"
    return "f16"


class Checker:
    def __init__(self, lines):
        self.lines = lines
        self.sites = []          # dicts: kernel, line, region, family, shape, role, prov, plane
        self.ignored = []        # pool-shaped views on non-pool buffers (weights etc.)
        self.failures = []
        self.warnings = []

    def fail(self, reason):
        self.failures.append(reason)

    def warn(self, reason):
        self.warnings.append(reason)

    @staticmethod
    def plane_of_arg(arg, kplane_plus):
        """Classify an addresser plane argument: 'K', 'V', or None (unresolvable)."""
        a = arg.strip()
        if a in kplane_plus:
            return "V"
        if re.match(r"^%v_plane", a) or re.match(r"^%v_off", a) or re.match(r"^%vo\b", a):
            return "V"
        if re.match(r"^%k_plane", a) or re.match(r"^%ko\b", a):
            return "K"
        return None

    def check(self):
        for name, a, b in self.split_kernels():
            self.check_kernel(name, a, b)
        return self.pair()

    def split_kernels(self):
        out = []
        i, n = 0, len(self.lines)
        while i < n:
            m = RE_KERNEL.match(self.lines[i])
            if m:
                j = i + 1
                while j < n and not RE_DEFSTART.match(self.lines[j]):
                    j += 1
                out.append((m.group(1), i, j))
                i = j
            else:
                i += 1
        return out

    def check_kernel(self, name, a, b):
        tags = {}        # ssa -> K|V|S|X|F|R
        plane_tags = {}  # ssa (S-tagged) -> 'K'/'V'/absent
        kplane_plus = set()  # ssa: %k_plane derived by add-with-1 (V plane index)
        vflip = set()    # ssa: whole-code-plane stride (pool x 1024)
        scaflip = set()  # ssa: whole-scale-plane stride (pool x 64)
        consts = {}      # ssa -> int offset constant
        views = {}       # (viewvar, line) -> (region, family, shape, prov, plane)
        role = {}        # viewvar -> set('W','R')
        wg_bufs = set()  # workgroup alloca buffer names
        pos_bytes = None
        inline = name in ("g_ink_attention_flash2_far", "g_ink_attn_split_span_q1",
                          "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4")

        for li in range(a, b):
            line = self.lines[li]
            ln = li + 1

            m = RE_KV8S.search(line)
            if m:
                args = [t.strip() for t in m.group(2).split(",")]
                plane = self.plane_of_arg(args[4], kplane_plus) if len(args) >= 6 else None
                tags[m.group(1)] = "S"
                if plane:
                    plane_tags[m.group(1)] = plane
                continue
            m = RE_KV8.search(line)
            if m:
                tags[m.group(1)] = "K"
                continue
            m = RE_KV2K.search(line)
            if m:
                tags[m.group(1)] = "F"
                continue
            m = RE_GDN.search(line)
            if m:
                for t in [t.strip() for t in m.group(1).split(",")][:2]:
                    tags[t] = "R"
                continue
            m = RE_CONST.search(line)
            if m:
                consts[m.group(1)] = int(m.group(2))
                if int(m.group(2)) == 2129920:   # 1040*2048: ring V-half stride
                    vflip.add(m.group(1))
                if m.group(1) == "%pos_bytes":
                    pos_bytes = int(m.group(2))
                continue
            m = RE_SCALEPOOL.search(line)
            if m:
                r, x, y = m.groups()
                yv = consts.get(y)
                if x == "%pool":
                    # pool x {1024, 768}: whole-plane strides / scale base
                    # (pos_bytes 1024 = f8/int8 code arena, 768 = kv6 g16;
                    # 64/128 = scale sidecar B/pos, 16384/12288 = whole arena)
                    if yv in (1024, 768):   # pool*pos_bytes: whole code plane
                        vflip.add(r)
                    elif yv in (64, 128):   # pool*scale B/pos: whole SCALE plane
                        scaflip.add(r)
                    elif yv in (16384, 12288):  # pool*16*pos_bytes: scale side base
                        pass                     # %sc_base: untagged base
                elif y in vflip:                 # plane x code-plane-stride -> K base
                    tags[r] = "K"
                elif y in scaflip:               # plane x scale-plane-stride -> S
                    tags[r] = "S"
                    if re.match(r"^%k_plane", x):
                        plane_tags[r] = "K"
                # else: e.g. %j_off = index.scale %j, %pos_bytes (intra-arena
                # position term): untagged, correct -- it carries no plane meaning.
                continue
            m = RE_SEL.search(line)
            if m:
                r, x, y = m.groups()
                tx, ty = tags.get(x), tags.get(y)
                px, py = plane_tags.get(x), plane_tags.get(y)
                if tx and ty and tx != ty:
                    if {tx, ty} == {"K", "V"}:
                        tags[r] = "X"            # wave-select fusion: K and V in one view
                    else:
                        self.fail("mixed-region offset select at %s:%d (%s + %s)"
                                  % (name, ln, tx, ty))
                elif tx == "S" and ty == "S":
                    tags[r] = "S"                # scale-plane select (e.g. K vs V scale)
                    if px and py and px != py:
                        plane_tags[r] = "KV"     # covers both planes
                    elif px or py:
                        plane_tags[r] = px or py
                elif tx or ty:
                    tags[r] = tx or ty
                    src = x if tags[r] == tx else y
                    if src in plane_tags and tags[r] == "S":
                        plane_tags[r] = plane_tags[src]
                continue
            m = RE_MADD.search(line)
            if m:
                ts = {tags.get(x) for x in (m.group(2), m.group(3), m.group(4))} - {None}
                if len(ts) > 1:
                    self.fail("mixed-region offset madd at %s:%d (%s)" % (name, ln, sorted(ts)))
                elif len(ts) == 1:
                    tags[m.group(1)] = ts.pop()
                continue
            m = RE_ADD.search(line)
            if m:
                r, x, y = m.group(1), m.group(2), m.group(3)
                tx, ty = tags.get(x), tags.get(y)
                fx, fy = x in vflip, y in vflip
                sx, sy = x in scaflip, y in scaflip
                # %k_plane + 1 -> V plane index (for @g_kv_offset8s plane args)
                if re.match(r"^%k_plane", x) and consts.get(y) == 1:
                    kplane_plus.add(r)
                if re.match(r"^%k_plane", y) and consts.get(x) == 1:
                    kplane_plus.add(r)
                if tx and ty and tx != ty:
                    self.fail("mixed-region offset add at %s:%d (%s + %s)" % (name, ln, tx, ty))
                    continue
                if tx and ty:
                    if fx or fy:
                        self.fail("unexplained plane-stride add to tagged offset at %s:%d" % (name, ln))
                    if sx or sy:
                        self.fail("unexplained scale-stride add to tagged offset at %s:%d" % (name, ln))
                    tags[r] = tx
                    continue
                if (tx or ty) and (fx or fy):
                    t = tx or ty
                    if t == "K":
                        tags[r] = "V"            # K offset + code-plane stride -> V plane
                    elif t == "R":
                        tags[r] = "R"            # ring K-half + ring V stride -> ring V-half
                    else:
                        self.fail("plane-stride add to %s offset at %s:%d" % (t, name, ln))
                    continue
                if (tx or ty) and (sx or sy):
                    t = tx or ty
                    src = x if t == tx else y
                    if t == "S":
                        tags[r] = "S"            # K-plane scale + scale stride -> V-plane scale
                        pt = plane_tags.get(src)
                        if pt == "K":
                            plane_tags[r] = "V"
                        elif pt == "V":
                            plane_tags[r] = None  # V + scale stride is not a used form
                        elif src in plane_tags:
                            plane_tags[r] = None
                    else:
                        self.fail("scale-stride add to %s offset at %s:%d" % (t, name, ln))
                    continue
                if tx or ty:
                    tags[r] = tx or ty
                    src = x if tags[r] == tx else y
                    if src in plane_tags and tags[r] == "S":
                        plane_tags[r] = plane_tags[src]
                continue

            m = RE_ADD_IDX.search(line)
            if m:
                r, x, y = m.groups()
                if re.match(r"^%k_plane", x) and consts.get(y) == 1:
                    kplane_plus.add(r)
                if re.match(r"^%k_plane", y) and consts.get(x) == 1:
                    kplane_plus.add(r)
                continue

            m = RE_VIEW.search(line)
            mb = RE_VIEWBUF.search(line)
            if m and mb:
                vv, off, shape = m.group(1), m.group(2), m.group(3).strip()
                if shape not in POOL_SHAPES:
                    continue                    # GDN f32 state, LDS f16 tiles: not pool memory
                if mb.group(2) in wg_bufs:
                    if shape in LDS_CODE or shape in LDS_SCALE:
                        views[(vv, ln)] = ("L", family(shape), shape, "lds", None)
                    else:
                        self.fail("pool-shaped non-LDS view on workgroup buffer %%%s at %s:%d (view<%s>)"
                                  % (mb.group(2), name, ln, shape))
                    continue
                if mb.group(2) in RING_BUFFERS:
                    if family(shape) != "f16":
                        self.fail("non-f16 pool shape on %s at %s:%d (view<%s>)"
                                  % (mb.group(2), name, ln, shape))
                        continue
                    views[(vv, ln)] = ("C", family(shape), shape, "buffer", None)
                    continue
                if mb.group(2) == "arena":
                    t = tags.get(off)
                    if t is None and shape in RING_GEOM:
                        t = "R"                  # whole ring half: ring geometry, any base
                    if t is None and shape in FUSED_F16 and pos_bytes == 2048:
                        t = "F"                  # drafter v2 fused draft read (2048 B/pos arena)
                    if t is None:
                        why = ("inline def without a recognizable plane base"
                               if inline and pos_bytes in (1024, 768) else "no provenance")
                        self.fail("unclassified pool site at %s:%d (view<%s> on %s): offset has %s"
                                  % (name, ln, shape, off, why))
                        continue
                    if t in ("K", "V", "X") and shape not in KCODE:
                        self.fail("%s-plane offset with non-code dtype at %s:%d (view<%s>)"
                                  % ("fused K/V" if t == "X" else t, name, ln, shape))
                        continue
                    if t == "S" and shape not in SCALE:
                        self.fail("scale offset with wrong dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    if t == "R" and shape not in RING:
                        self.fail("ring offset with wrong dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    if t == "F" and shape not in F_SHAPES:
                        self.fail("draft/f16-paged offset with wrong dtype at %s:%d (view<%s>)"
                                  % (name, ln, shape))
                        continue
                    prov = "addr8" if t in ("K", "V") and not inline else (
                        "inline" if inline else "addr")
                    views[(vv, ln)] = (t, family(shape), shape, prov, plane_tags.get(off))
                    continue
                else:
                    # Weight/other buffers may legitimately reuse pool-shaped tile
                    # geometries (the MoE kernels read view<8xi8> from %w); the
                    # buffer is the discriminator. Fail only for shapes that are
                    # unambiguously pool memory; record the rest as ignored.
                    if shape in RING_GEOM | SWACUR | LDS_CODE | LDS_SCALE:
                        self.fail("unambiguously pool-shaped view<%s> on unexpected "
                                  "buffer %s at %s:%d" % (shape, mb.group(2), name, ln))
                    else:
                        self.ignored.append({"kernel": name, "line": ln,
                                             "buffer": mb.group(2), "shape": shape})
                continue

            m = RE_ALLOCA_WG.search(line)
            if m:
                wg_bufs.add(m.group(1)[1:])
                continue

            m = RE_STORE.search(line)
            if m:
                role.setdefault(m.group(1), set()).add("W")
            m = RE_LOAD.search(line)
            if m:
                role.setdefault(m.group(1), set()).add("R")

        for (vv, ln), (region, fam, shape, prov, plane) in views.items():
            r = ",".join(sorted(role.get(vv, set()))) or "-"
            self.sites.append({"kernel": name, "line": ln, "region": region,
                               "family": fam, "shape": shape, "role": r,
                               "prov": prov, "plane": plane})

    def pair(self):
        def group(region):
            return [s for s in self.sites if s["region"] == region]

        pk, pv, ps, px = group("K"), group("V"), group("S"), group("X")
        pr, pc, pf, pl = group("R"), group("C"), group("F"), group("L")

        # rule 1: paged K single family
        fams = sorted({s["family"] for s in pk})
        if len(fams) > 1:
            w = sorted({s["kernel"] for s in pk if "W" in s["role"]})
            rd = sorted({s["kernel"] for s in pk if "R" in s["role"]})
            self.fail("paged K format split: families %s (writers %s; readers %s)" % (fams, w, rd))
        kfam = fams[0] if len(fams) == 1 else None
        # rule 2: paged V single family
        fams_v = sorted({s["family"] for s in pv})
        if len(fams_v) > 1:
            self.fail("paged V format split: families %s" % fams_v)
        vfam = fams_v[0] if len(fams_v) == 1 else None
        # rule 3: fused X single family, equal to K and V
        fams_x = sorted({s["family"] for s in px})
        if len(fams_x) > 1:
            self.fail("fused K/V (far) format split: families %s" % fams_x)
        xfam = fams_x[0] if len(fams_x) == 1 else None
        if xfam and kfam and xfam != kfam:
            self.fail("fused far format %s != paged K format %s (a K-only far fallback "
                      "splits the pool; the port is one format by design)" % (xfam, kfam))
        if kfam and vfam and kfam != vfam:
            self.fail("paged K format %s != paged V format %s (the pool is one format "
                      "by design: MASTER-PLAN §1)" % (kfam, vfam))
        # rule 4: int8 => scale pairing per writer/reader, plane-aware.
        # The needed planes come from the REGION (K code needs K-plane scales, V
        # code needs V-plane scales, fused X needs both); a scale site's plane is
        # resolvable when built from an @g_kv_offset8s plane arg, a %k_plane-based
        # inline scale base, or a K+scale-stride (V) / select-of-K-and-V (KV).
        # Per-KERNEL family: only kernels whose sites in the region are int8 owe
        # the scale pairing (in a uniform int8 program that is every code kernel;
        # in a mixed-format program the e4m3 kernels are flagged by rules 1-3
        # instead, not mislabelled here).
        code_fams = {kfam, vfam, xfam} - {None}
        if "int8" in code_fams:
            for region, label, need in (("K", "K", {"K"}), ("V", "V", {"V"}),
                                        ("X", "fused", {"K", "V"})):
                sites = group(region)
                for rw in ("W", "R"):
                    for kern in sorted({s["kernel"] for s in sites
                                        if rw in s["role"] and s["family"] == "int8"}):
                        have = [s for s in ps if s["kernel"] == kern and rw in s["role"]]
                        if not have:
                            self.fail("int8 %s %s kernel %s has no scale %s (rule 4)"
                                      % (label, "writer" if rw == "W" else "reader", kern,
                                         "write" if rw == "W" else "read"))
                            continue
                        have_planes = set()
                        for s in have:
                            p = s["plane"]
                            if p == "KV":
                                have_planes |= {"K", "V"}
                            elif p:
                                have_planes.add(p)
                        unres = any(s["plane"] is None for s in have)
                        missing = {p for p in need if p not in have_planes and not unres}
                        if missing:
                            self.fail("int8 %s %s kernel %s: scale %s missing for plane(s) %s"
                                      % (label, "writer" if rw == "W" else "reader", kern,
                                         rw, sorted(missing)))
                        elif unres and need - have_planes:
                            self.warn("int8 %s %s kernel %s: scale %s present but plane "
                                      "unresolvable for %s (def-level satisfaction)"
                                      % (label, "writer" if rw == "W" else "reader", kern,
                                         rw, sorted(need - have_planes)))
        # rule 5: ring single family, f16 by design
        fams = sorted({s["family"] for s in pr})
        if len(fams) > 1:
            self.fail("ring format split: families %s" % fams)
        if fams and fams != ["f16"]:
            self.fail("ring format %s != f16 (SWA ring is f16 by design)" % fams)
        # rule 6: swa_cur/carry single family, f16 by design
        fams = sorted({s["family"] for s in pc})
        if len(fams) > 1:
            self.fail("swa_cur format split: families %s" % fams)
        if fams and fams != ["f16"]:
            self.fail("swa_cur format %s != f16 (by design)" % fams)
        # rule 7: draft/f16-paged single family, f16 by design
        fams = sorted({s["family"] for s in pf})
        if len(fams) > 1:
            self.fail("draft f16 paged pool format split: families %s" % fams)
        if fams and fams != ["f16"]:
            self.fail("draft f16 paged pool format %s != f16 (drafter is untouched by the "
                      "int8 port)" % fams)
        # rule 8: LDS
        lcode = [s for s in pl if s["shape"] in LDS_CODE]
        lscale = [s for s in pl if s["shape"] in LDS_SCALE]
        if lcode:
            lfams = sorted({s["family"] for s in lcode})
            if len(lfams) > 1:
                self.fail("LDS code format split: families %s" % lfams)
            elif code_fams and lfams[0] not in code_fams:
                self.fail("LDS code format %s != paged code format %s"
                          % (lfams[0], sorted(code_fams)))
            if lfams == ["int8"] and not lscale:
                self.fail("int8 LDS codes without an LDS scale view (2x16x4xf16 / "
                          "2x16x8xf16) in the same def (q1 staging rule)")
        return not self.failures


def report(sites, failures, warnings=(), quiet=False, ignored=()):
    if not quiet:
        hdr = "%-38s %-6s %-6s %-5s %-6s %-22s %s" % ("kernel", "line", "region", "role",
                                                      "family", "dtype", "prov/plane")
        print(hdr)
        print("-" * len(hdr))
        for s in sorted(sites, key=lambda s: (s["region"], s["kernel"], s["line"])):
            print("%-38s %-6d %-6s %-5s %-6s %-22s %s/%s"
                  % (s["kernel"], s["line"], s["region"], s["role"], s["family"],
                     s["shape"], s["prov"], s["plane"] or "-"))
        print()
        for region, label in (("K", "paged K"), ("V", "paged V"), ("X", "fused K/V"),
                              ("S", "scale"), ("L", "LDS"), ("R", "ring"),
                              ("C", "swa_cur"), ("F", "draft f16 paged")):
            g = [s for s in sites if s["region"] == region]
            fams = sorted({s["family"] for s in g})
            w = sum(1 for s in g if "W" in s["role"])
            r = sum(1 for s in g if "R" in s["role"])
            print("%-16s: %2d sites (W %d, R %d) family %s" % (label, len(g), w, r, fams or "-"))
        print()
        if ignored:
            from collections import Counter
            ctr = Counter((i["buffer"], i["shape"]) for i in ignored)
            print("ignored pool-shaped views on non-pool buffers: %d" % len(ignored))
            for (buf, shape), n in sorted(ctr.items()):
                print("  %s view<%s> x%d" % (buf, shape, n))
            print()
    for f in warnings:
        print("check_pairing_apu: WARN: %s" % f)
    for f in failures:
        print("check_pairing_apu: FAIL: %s" % f)
    if failures:
        print("PAIRING FAIL (%d violations)" % len(failures))
        return 1
    print("PAIRING PASS (%d sites: K %d, V %d, X %d, S %d, L %d, R %d, C %d, F %d)"
          % (len(sites),
             sum(1 for s in sites if s["region"] == "K"), sum(1 for s in sites if s["region"] == "V"),
             sum(1 for s in sites if s["region"] == "X"), sum(1 for s in sites if s["region"] == "S"),
             sum(1 for s in sites if s["region"] == "L"), sum(1 for s in sites if s["region"] == "R"),
             sum(1 for s in sites if s["region"] == "C"), sum(1 for s in sites if s["region"] == "F")))
    return 0


def run_file(path, quiet=False, json_out=None):
    lines = pathlib.Path(path).read_text().split("\n")
    c = Checker(lines)
    c.check()
    rc = report(c.sites, c.failures, c.warnings, quiet=quiet, ignored=c.ignored)
    if json_out:
        pathlib.Path(json_out).write_text(json.dumps(
            {"program": str(path), "sites": c.sites, "ignored": c.ignored,
             "failures": c.failures,
             "warnings": c.warnings, "verdict": "pass" if not c.failures else "fail"},
            indent=1) + "\n")
    return rc


# ---- synthetic selftest fixtures ---------------------------------------------
# fx_writer: int8 codes via inline plane bases; scales via @g_kv_offset8s per plane
# (%k_plane and %k_plane+1) -- the planned W1-W3 shape.
FIXTURE_OK = """\
kernel.def export("fx_writer") @fx_writer(%tokens: index) {
  %zero = index.constant 0 : index
  %c1 = index.constant 1 : index
  %c64o = index.constant 64 : offset
  %pos_bytes = index.constant 1024 : offset
  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset
  %k_plane_off = index.scale %k_plane, %plane_stride : index, offset -> offset
  %ko = index.add %k_plane_off, %pg : offset
  %vo = index.add %ko, %plane_stride : offset
  %k_plane1 = index.add %k_plane, %c1 : index
  %sco_k = func.call @g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %sco_v = func.call @g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane1, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
  %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xi8>
  %sk = buffer.view %arena[%sco_k] : buffer -> view<8x4xf16>
  %sv = buffer.view %arena[%sco_v] : buffer -> view<8x4xf16>
  vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
  vector.store %v8, %vc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
  view.store %sk4, %sk[%kh, %b] : vector<4xf16>, view<8x4xf16>
  view.store %sv4, %sv[%kh, %b] : vector<4xf16>, view<8x4xf16>
}
kernel.def export("fx_reader_addr") @fx_reader_addr(%tokens: index) {
  %sca_plane_stride = index.scale %pool, %c64o : index, offset -> offset
  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %vo = index.add %ko, %plane_stride : offset
  %sko = func.call @g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %svoff = index.add %sko, %sca_plane_stride : offset
  %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
  %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xi8>
  %sk = buffer.view %arena[%sko] : buffer -> view<8x4xf16>
  %sv = buffer.view %arena[%svoff] : buffer -> view<8x4xf16>
  %k8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
  %v8 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
  %skf = view.load %sk[%kh, %b] : view<8x4xf16> -> f16
  %svf = view.load %sv[%kh, %b] : view<8x4xf16> -> f16
}
kernel.def export("fx_reader_far") @fx_reader_far(%tokens: index) {
  %c64o = index.constant 64 : offset
  %pos_bytes = index.constant 1024 : offset
  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset
  %k_plane_off = index.scale %k_plane, %plane_stride : index, offset -> offset
  %v_plane_off = index.add %k_plane_off, %plane_stride : offset
  %ld_plane_off = scf.select %is_k, %k_plane_off, %v_plane_off : offset
  %ld_base0 = index.add %ld_plane_off, %ld_bo0 : offset
  %la0 = index.add %ld_base0, %psel : offset
  %lv = buffer.view %arena[%la0] : buffer -> view<8xi8>
  %sca_plane_stride = index.scale %pool, %c64o : index, offset -> offset
  %s_k_plane = index.scale %k_plane, %sca_plane_stride : index, offset -> offset
  %s_v_plane = index.add %s_k_plane, %sca_plane_stride : offset
  %sbo = scf.select %is_k, %s_k_plane, %s_v_plane : offset
  %sbo2 = index.add %sbo, %sbase : offset
  %lvs = buffer.view %arena[%sbo2] : buffer -> view<8x4xf16>
  %k8 = vector.load %lv[%c0] : view<8xi8> -> vector<8xi8>
  %sf = view.load %lvs[%c0] : view<8x4xf16> -> f16
}
kernel.def export("fx_reader_q1") @fx_reader_q1(%tokens: index) {
  %zero = index.constant 0 : index
  %c4096 = index.constant 4096 : offset
  %c64o = index.constant 64 : offset
  %pos_bytes = index.constant 1024 : offset
  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset
  %k_plane_off = index.scale %k_plane, %plane_stride : index, offset -> offset
  %ko_far = index.add %k_plane_off, %pg_off : offset
  %vo_far = index.add %ko_far, %plane_stride : offset
  %kpg = buffer.view %arena[%ko_far] : buffer -> view<8x2x8x16x8xi8>
  %vpg = buffer.view %arena[%vo_far] : buffer -> view<8x2x8x16x8xi8>
  %sca_plane_stride = index.scale %pool, %c64o : index, offset -> offset
  %s_k_plane = index.scale %k_plane, %sca_plane_stride : index, offset -> offset
  %s_v_plane = index.add %s_k_plane, %sca_plane_stride : offset
  %sk = buffer.view %arena[%s_k_plane] : buffer -> view<8x4xf16>
  %sv = buffer.view %arena[%s_v_plane] : buffer -> view<8x4xf16>
  %skf = view.load %sk[%c0] : view<8x4xf16> -> f16
  %svf = view.load %sv[%c0] : view<8x4xf16> -> f16
  %cLDS = index.constant 4352 : offset
  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer
  %ldsc = buffer.view %lds[%zero] : buffer -> view<2x8x2x16x8xi8>
  %ldss = buffer.view %lds[%c4096] : buffer -> view<2x16x4xf16>
  %k8 = vector.load %kpg[%cr, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>
  %v8 = vector.load %vpg[%cr, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>
  vector.store %k8s, %ldsc[%c0, %si, %hf, %c, %c0] : vector<8xi8>, view<2x8x2x16x8xi8>
  %kr = vector.load %ldsc[%c0, %rb_i, %hf, %c, %c0] : view<2x8x2x16x8xi8> -> vector<8xi8>
  %sf = view.load %ldss[%c0, %rb_i, %c] : view<2x16x4xf16> -> f16
}
kernel.def export("fx_swa_ring") @fx_swa_ring(%tokens: index) {
  %cur = buffer.view %swa_cur[%zero] : buffer -> view<1040x8x32x4xf16>
  %r = vector.load %cur[%c0, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>
}
kernel.def export("fx_drafter") @fx_drafter(%tokens: index) {
  %ko = func.call @g_kv_offset(%origins, %row, %pos, %blocks, %c0, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %kv = buffer.view %arena[%ko] : buffer -> view<8x128xf16>
  vector.store %k16, %kv[%kh, %d0] : vector<128xf16>, view<8x128xf16>
}
"""

# readers-only mixed format: e4m3 writer + int8 reader without scales (must FAIL)
FIXTURE_MIXED_READERS = """\
kernel.def export("fx_writer_e4m3") @fx_writer_e4m3(%tokens: index) {
  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
  vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>
}
kernel.def export("fx_reader_int8_noscale") @fx_reader_int8_noscale(%tokens: index) {
  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
  %k8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
}
"""

# int8 writers without scale writes (must FAIL)
FIXTURE_NOSCALE = """\
kernel.def export("fx_writer_int8_noscale") @fx_writer_int8_noscale(%tokens: index) {
  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %vo = index.add %ko, %plane_stride : offset
  %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
  %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xi8>
  vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
  vector.store %v8, %vc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
}
"""

# unclassified pool-shaped arena view (must FAIL)
FIXTURE_UNCLASSIFIED = """\
kernel.def export("fx_opaque") @fx_opaque(%tokens: index) {
  %opaque = index.assume %mystery [range(%mystery, 0, 999)] : offset
  %kc = buffer.view %arena[%opaque] : buffer -> view<8x32x4xi8>
  %k8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
}
"""

# paged K int8 + paged V e4m3 (must FAIL: one-format rule)
FIXTURE_KV_SPLIT = """\
kernel.def export("fx_kint8") @fx_kint8(%tokens: index) {
  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
  %k8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
}
kernel.def export("fx_ve4m3") @fx_ve4m3(%tokens: index) {
  %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %vo = index.add %ko, %plane_stride : offset
  %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf8E4M3>
  %v8 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
}
"""


def selftest():
    import tempfile
    results = []

    def run(text, name, expect):
        c = Checker(text.split("\n"))
        c.check()
        ok = (expect == "pass" and not c.failures) or (expect == "fail" and c.failures)
        detail = c.failures[0] if c.failures else ("PASS %d sites, %d warnings"
                                                   % (len(c.sites), len(c.warnings)))
        results.append((name, ok, expect, detail))

    run(FIXTURE_OK, "synthetic valid int8 + mixed-arm (ring/draft f16)", "pass")
    run(FIXTURE_MIXED_READERS, "readers-only mixed format e4m3-write/int8-read", "fail")
    run(FIXTURE_NOSCALE, "int8 writer without scale write", "fail")
    run(FIXTURE_UNCLASSIFIED, "unclassified pool-shaped arena view", "fail")
    run(FIXTURE_KV_SPLIT, "paged K int8 + paged V e4m3 (one-format rule)", "fail")

    n_fail = sum(1 for _, ok, _, _ in results if not ok)
    for name, ok, expect, detail in results:
        print("[%s] %-55s expect=%-4s %s" % ("ok" if ok else "FAIL", name, expect, detail))
    print("SELFTEST %s (%d controls, %d failures)" % ("PASS" if n_fail == 0 else "FAIL",
                                                       len(results), n_fail))
    return 0 if n_fail == 0 else 2


def main():
    args = list(sys.argv[1:])
    if "--selftest" in args:
        return selftest()
    quiet = "--quiet" in args
    args = [a for a in args if a != "--quiet"]
    json_out = None
    if "--json" in args:
        i = args.index("--json")
        json_out = args[i + 1]
        args = args[:i] + args[i + 2:]
    if len(args) != 1:
        print("usage: check_pairing_apu.py PROGRAM.loom [--quiet] [--json FILE]\n"
              "       check_pairing_apu.py --selftest", file=sys.stderr)
        return 2
    return run_file(args[0], quiet=quiet, json_out=json_out)


if __name__ == "__main__":
    sys.exit(main())