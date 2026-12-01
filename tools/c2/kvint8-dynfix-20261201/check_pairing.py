#!/usr/bin/env python3
"""kvint8-dynfix: format-pairing assertion for the KV pool.

Enumerates EVERY pool write site and every pool read site in a .loom program
and refuses (fail-closed) if any write/read pair that touches the same pool
plane can disagree on format.

Regions (from offset provenance, per kernel):
  K  : paged-pool K plane   -- offset derives from @g_kv_offset8
  V  : paged-pool V plane   -- K offset + whole-plane stride (pool*1024)
  S  : paged scale sidecar  -- offset derives from @g_kv_offset8s (+sc_base)
  R  : SWA/GDN ring         -- offset derives from @g_gdn_slots, or from a
                               launch-argument ring base (fork copy); the
                               1040x8x32x4xf16 shape (2129920 B ring half)
                               identifies ring geometry on its own
  F  : SWA f16 paged pool   -- offset derives from @g_kv_offset (2048 B
                               position; f16 K plane 0 / f16 V plane 1)
  C  : swa_cur / carry buffers -- buffer operands %swa_cur (token-major f16
                               ring mirror) and %carry (standalone ring
                               buffer): f16 only, provenance is the buffer

Site dtype families:
  int8 : 8x32x4xi8 / 8x128xi8 (K codes)
  e4m3 : 8x32x4xf8E4M3 / 8x128xf8E4M3 (V codes, or K codes in the stock format)
  f16  : 8x4xf16 (K block scales), 8x32x4xf16 / 8x128xf16 / 1024x8x32x4xf16 /
         1040x8x32x4xf16 (ring / SWA f16 paged pool),
         [%tokens]x2x8x32x4xf16 / [%tokens]x2x8x128xf16 (swa_cur)

Pairing rules (any violation -> FAIL, exit 1):
  1. All paged-K sites (writes AND reads) share ONE dtype family.
  2. All paged-V sites share ONE dtype family.
  3. If paged K is int8: every kernel that writes K also writes scales, and
     every kernel that reads K also reads scales.
  4. All ring sites share ONE dtype family.
  5. All swa_cur sites share ONE dtype family.
  6. All SWA f16 paged-pool sites (region F) share ONE dtype family.
  7. Completeness: every pool-shaped view on the arena buffer must have a
     classifiable offset; every pool-shaped view on an unexpected buffer
     fails. A pool-shaped view whose offset is untagged (no provenance)
     fails -- an unenumerated site is exactly the failure mode this check
     exists to catch (exception: the 1040-ring shape, which names ring
     geometry unambiguously).

Usage:  python3 check_pairing.py PROGRAM.loom [--quiet]
Exit:   0 = PASS, 1 = FAIL (reasons printed as 'kvint8-dynfix: FAIL: ...')
"""
import re
import sys

# pool-shaped view dtypes (the only shapes that name KV pool memory)
KCODE = {"8x32x4xi8", "8x128xi8", "8x32x4xf8E4M3", "8x128xf8E4M3"}
SCALE = {"8x4xf16"}
RING = {"8x32x4xf16", "8x128xf16", "1024x8x32x4xf16", "1040x8x32x4xf16"}
RING_GEOM = {"1024x8x32x4xf16", "1040x8x32x4xf16"}  # whole ring halves: ring by geometry
FPAGED = {"8x32x4xf16", "8x128xf16"}  # SWA f16 paged pool (2048 B/pos)
SWACUR = {"[%tokens]x2x8x32x4xf16", "[%tokens]x2x8x128xf16"}
POOL_SHAPES = KCODE | SCALE | RING | SWACUR
RING_BUFFERS = {"swa_cur", "carry"}

RE_DEF = re.compile(r'^(kernel|func)\.(def|call) ', )
RE_KERNEL = re.compile(r'^kernel\.def (?:target\([^)]+\) )?export\("([^"]+)"\)')
RE_KV8 = re.compile(r'\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset8\(')
RE_KV8S = re.compile(r'\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset8s\(')
RE_KV2K = re.compile(r'\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset\(')
RE_GDN = re.compile(r'\s*([%][\w.]+(?:\s*,\s*%[\w.]+)*)\s*=\s*func\.call @g_gdn_slots\(')
RE_CONST = re.compile(r'\s*(%[\w.]+)\s*=\s*index\.constant\s+(\d+)\s*:\s*offset')
RE_SCALEPOOL = re.compile(r'\s*(%[\w.]+)\s*=\s*index\.scale\s+%pool,\s*(%[\w.]+)\s*:\s*index,\s*offset\s*->\s*offset')
RE_ADD = re.compile(r'\s*(%[\w.]+)\s*=\s*index\.add\s+(%[\w.]+),\s*(%[\w.]+)\s*:\s*offset')
RE_MADD = re.compile(r'\s*(%[\w.]+)\s*=\s*index\.madd\s+(%[\w.]+),\s*(%[\w.]+),\s*(%[\w.]+)\s*:\s*offset')
RE_VIEW = re.compile(r'\s*(%[\w.]+)\s*=\s*buffer\.view\s+%\w+\[\s*(%[\w.]+)\s*\]\s*:\s*buffer\s*->\s*view<([^>]+)>')
RE_VIEWBUF = re.compile(r'\s*(%[\w.]+)\s*=\s*buffer\.view\s+%(\w+)\[')
RE_STORE = re.compile(r'(?:vector|view)\.store\s+%[\w.]+,\s*(%[\w.]+)\[')
RE_LOAD = re.compile(r'(?:vector|view)\.load\s+(%[\w.]+)\[')


def family(shape):
    if shape in {"8x32x4xi8", "8x128xi8"}:
        return "int8"
    if shape in {"8x32x4xf8E4M3", "8x128xf8E4M3"}:
        return "e4m3"
    return "f16"


class Checker:
    def __init__(self, lines):
        self.lines = lines
        self.sites = []          # (kernel, lineno, region, family, shape, role)
        self.failures = []

    def fail(self, reason):
        self.failures.append(reason)

    def check(self):
        kernels = self.split_kernels()
        for name, start, end in kernels:
            self.check_kernel(name, start, end)
        return self.pair()

    def split_kernels(self):
        out = []
        i = 0
        n = len(self.lines)
        while i < n:
            m = RE_KERNEL.match(self.lines[i])
            if m:
                j = i + 1
                while j < n and not RE_DEF.match(self.lines[j]):
                    j += 1
                out.append((m.group(1), i, j))
                i = j
            else:
                i += 1
        return out

    def check_kernel(self, name, a, b):
        tags = {}      # ssa -> K|V|S|R
        vflip = set()  # ssa names that are whole-plane (K->V / ring K->V) strides
        consts = {}    # ssa -> int offset constant
        views = {}     # viewvar -> (region, family, shape, lineno)
        role = {}      # viewvar -> set('W','R')

        for li in range(a, b):
            line = self.lines[li]
            ln = li + 1

            m = RE_KV8S.search(line)
            if m:
                tags[m.group(1)] = "S"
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
                lhs = [t.strip() for t in m.group(1).split(",")]
                for t in lhs[:2]:            # read offset, write offset (flag is i1)
                    tags[t] = "R"
                continue
            m = RE_CONST.search(line)
            if m:
                consts[m.group(1)] = int(m.group(2))
                if int(m.group(2)) == 2129920:   # 1040*2048: ring V-half stride
                    vflip.add(m.group(1))
                continue
            m = RE_SCALEPOOL.search(line)
            if m:
                if consts.get(m.group(2)) == 1024:   # pool*1024: whole code plane
                    vflip.add(m.group(1))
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
                if tx and ty and tx != ty:
                    self.fail("mixed-region offset add at %s:%d (%s + %s)" % (name, ln, tx, ty))
                    continue
                if tx and ty:
                    if fx or fy:
                        self.fail("unexplained plane-stride add to tagged offset at %s:%d" % (name, ln))
                    tags[r] = tx
                    continue
                if (tx or ty) and (fx or fy):
                    t = tx or ty
                    if t == "K":
                        tags[r] = "V"          # K offset + pool*1024 -> V plane
                    elif t == "R":
                        tags[r] = "R"          # ring K-half + ring V stride -> ring V-half
                    else:
                        self.fail("plane-stride add to %s offset at %s:%d" % (t, name, ln))
                    continue
                if tx or ty:
                    tags[r] = tx or ty
                continue

            m = RE_VIEW.search(line)
            mb = RE_VIEWBUF.search(line)
            if m and mb:
                vv, off, shape = m.group(1), m.group(2), m.group(3).strip()
                if shape not in POOL_SHAPES:
                    continue                    # GDN f32 state etc.: not pool memory
                if mb.group(2) in RING_BUFFERS:
                    if family(shape) != "f16":
                        self.fail("non-f16 pool shape on %%%s at %s:%d (view<%s>)"
                                  % (mb.group(2), name, ln, shape))
                        continue
                    views[(vv, ln)] = ("C", family(shape), shape, ln)
                elif mb.group(2) == "arena":
                    t = tags.get(off)
                    if t is None and shape in RING_GEOM:
                        t = "R"          # whole ring half: ring geometry, any base
                    if t is None:
                        self.fail("unclassified pool site at %s:%d (view<%s> on %s): "
                                  "offset has no pool provenance" % (name, ln, shape, off))
                        continue
                    if t == "K" and shape not in KCODE:
                        self.fail("K-plane offset with non-code dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    if t == "V" and (shape not in KCODE or "xi8" in shape):
                        self.fail("V-plane offset with K-code dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    if t == "S" and shape not in SCALE:
                        self.fail("scale offset with wrong dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    if t == "R" and shape not in RING:
                        self.fail("ring offset with wrong dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    if t == "F" and shape not in FPAGED:
                        self.fail("SWA f16 paged offset with wrong dtype at %s:%d (view<%s>)" % (name, ln, shape))
                        continue
                    views[(vv, ln)] = (t, family(shape), shape, ln)
                else:
                    self.fail("pool-shaped view on unexpected buffer %%%%s at %s:%d"
                              % (mb.group(2), name, ln))
                continue

            m = RE_STORE.search(line)
            if m:
                role.setdefault(m.group(1), set()).add("W")
            m = RE_LOAD.search(line)
            if m:
                role.setdefault(m.group(1), set()).add("R")

        for (vv, ln), (region, fam, shape, _l) in views.items():
            r = ",".join(sorted(role.get(vv, set()))) or "-"
            self.sites.append((name, ln, region, fam, shape, r))

    def pair(self):
        def group(region):
            return [s for s in self.sites if s[2] == region]

        pk = group("K")
        pv = group("V")
        ps = group("S")
        pr = group("R")
        pc = group("C")

        # rule 1: paged K single family
        fams = sorted({s[3] for s in pk})
        if len(fams) > 1:
            w = sorted({s[0] for s in pk if "W" in s[5]})
            rd = sorted({s[0] for s in pk if "R" in s[5]})
            self.fail("paged K format split: families %s (writers %s; readers %s)"
                      % (fams, w, rd))
        # rule 2: paged V single family
        fams = sorted({s[3] for s in pv})
        if len(fams) > 1:
            self.fail("paged V format split: families %s" % fams)
        # rule 3: int8 K implies scale pairing per kernel
        if fams_k := (sorted({s[3] for s in pk}) or [None]):
            kfam = fams_k[0] if len(fams_k) == 1 else None
            if kfam == "int8":
                kwrite = {s[0] for s in pk if "W" in s[5]}
                kread = {s[0] for s in pk if "R" in s[5]}
                swrite = {s[0] for s in ps if "W" in s[5]}
                sread = {s[0] for s in ps if "R" in s[5]}
                missing_w = sorted(kwrite - swrite)
                if missing_w:
                    self.fail("int8 K writers with no scale write: %s" % missing_w)
                missing_r = sorted(kread - sread)
                if missing_r:
                    self.fail("int8 K readers with no scale read: %s" % missing_r)
        # rule 4: ring single family
        fams = sorted({s[3] for s in pr})
        if len(fams) > 1:
            self.fail("ring format split: families %s" % fams)
        # rule 5: swa_cur single family
        fams = sorted({s[3] for s in pc})
        if len(fams) > 1:
            self.fail("swa_cur format split: families %s" % fams)
        # rule 6: SWA f16 paged pool single family
        pf = group("F")
        fams = sorted({s[3] for s in pf})
        if len(fams) > 1:
            self.fail("SWA f16 paged pool format split: families %s" % fams)
        return not self.failures


def report(sites, failures, quiet=False):
    if not quiet:
        hdr = "%-38s %-6s %-6s %-5s %s" % ("kernel", "line", "region", "role", "dtype")
        print(hdr)
        print("-" * len(hdr))
        for name, ln, region, fam, shape, r in sorted(sites, key=lambda s: (s[2], s[0], s[1])):
            print("%-38s %-6d %-6s %-5s %s" % (name, ln, region, r, shape))
        print()
        for region, label in (("K", "paged K"), ("V", "paged V"), ("S", "scale"),
                              ("R", "ring"), ("C", "swa_cur"), ("F", "f16 paged")):
            g = [s for s in sites if s[2] == region]
            fams = sorted({s[3] for s in g})
            w = sum(1 for s in g if "W" in s[5])
            r = sum(1 for s in g if "R" in s[5])
            print("%-10s: %2d sites (W %d, R %d) family %s" % (label, len(g), w, r, fams or "-"))
        print()
    for f in failures:
        print("kvint8-dynfix: FAIL: %s" % f)
    if failures:
        print("PAIRING FAIL (%d violations)" % len(failures))
        return 1
    print("PAIRING PASS (%d sites: K %d, V %d, S %d, R %d, C %d, F %d)"
          % (len(sites),
             sum(1 for s in sites if s[2] == "K"), sum(1 for s in sites if s[2] == "V"),
             sum(1 for s in sites if s[2] == "S"), sum(1 for s in sites if s[2] == "R"),
             sum(1 for s in sites if s[2] == "C"), sum(1 for s in sites if s[2] == "F")))
    return 0


def main():
    args = [a for a in sys.argv[1:] if a != "--quiet"]
    if len(args) != 1:
        print("usage: check_pairing.py PROGRAM.loom [--quiet]", file=sys.stderr)
        return 2
    lines = open(args[0]).read().split("\n")
    c = Checker(lines)
    ok = c.check()
    return report(c.sites, [] if ok else c.failures, quiet="--quiet" in sys.argv)


if __name__ == "__main__":
    sys.exit(main())
