#!/usr/bin/env python3
"""live_range.py -- VGPR liveness over an llvm-objdump -d listing (Loom HSACO).

Model (conservative upper bound):
* `.long` words are OPAQUE (this LLVM build cannot decode some gfx1151 VOP1
  encodings): they never kill a register, so ranges can only be over-long.
* Branches are treated as fall-through (union of paths).
* The loop body is modelled as CYCLIC (instruction sequence processed twice,
  second copy offset by +body_len) so loop-carried registers get def->use
  intervals crossing the back edge.
* A register with no def inside the body is loop-invariant: live across it.

Modes:
  --peak LO HI      peak simultaneous live + member set at the peak
  --across LO HI    registers live across the whole window
  --trace LO HI     per register live in the window: last def site + mnem
  --reg vN,...      per-register first-def/last-use spans (cyclic-aware)
"""
from __future__ import annotations
import argparse
import re

REG = re.compile(r"\bv(\d+)\b")
VRANGE = re.compile(r"\bv\[(\d+):(\d+)\]")
LINE = re.compile(r"^\s*(?P<mnem>[a-z][a-z0-9_.]*)\s+(?P<ops>.*?)\s*//\s*(?P<off>[0-9a-fA-F]{8,16}):")
STORE = ("ds_store", "global_store", "flat_store", "buffer_store",
         "scratch_store", "ds_conc_exc")


def parse(path: str):
    out = []
    with open(path) as fh:
        for line in fh:
            if line.startswith("\t.long"):
                m = re.search(r"//\s*([0-9a-fA-F]{8,16}):", line)
                if m:
                    out.append((int(m.group(1), 16), ".long", [], [], True))
                continue
            m = LINE.match(line)
            if not m:
                continue
            off = int(m.group("off"), 16)
            mnem = m.group("mnem")
            operands = [o.strip() for o in m.group("ops").split(",")]
            if not operands or operands[0] == "":
                continue
            defs, uses = [], []
            for idx, op in enumerate(operands):
                rs = set()
                for mm in VRANGE.finditer(op):
                    a, b = int(mm.group(1)), int(mm.group(2))
                    rs.update(range(min(a, b), max(a, b) + 1))
                for mm in REG.finditer(VRANGE.sub(" ", op)):
                    rs.add(int(mm.group(1)))
                if idx == 0 and not mnem.startswith(STORE) \
                        and not op.startswith(("vcc", "exec")):
                    defs.extend(sorted(rs))
                else:
                    uses.extend(sorted(rs))
            out.append((off, mnem, defs, uses, False))
    out.sort(key=lambda t: t[0])
    return out


class Liveness:
    def __init__(self, instrs, blo, bhi):
        self.body = [t for t in instrs if blo <= t[0] <= bhi]
        self.blo, self.bhi = blo, bhi
        self.L = bhi - blo + 4
        self.end_cap = bhi + self.L          # doubled-timeline horizon
        # per-register event lists on the doubled timeline
        self.per = {}
        self.def_sites = {}                  # reg -> [(off, mnem)] first pass
        for p in (0, 1):
            shift = p * self.L
            for off, mnem, defs, uses, opaque in self.body:
                if opaque:
                    continue
                for r in defs:
                    self.per.setdefault(r, []).append((off + shift, "d"))
                    if p == 0:
                        self.def_sites.setdefault(r, []).append((off, mnem))
                for r in uses:
                    self.per.setdefault(r, []).append((off + shift, "u"))
        # loop-invariant regs: no def in body AND at least one use in body
        self.invariant = {r for r in self.per
                          if all(k == "u" for _, k in self.per[r])
                          and any(off <= self.bhi for off, k in self.per[r]
                                  if k == "u")}
        self.ivs = self._intervals()

    def _intervals(self):
        ivs = []
        for r, evs in self.per.items():
            evs.sort()
            if r in self.invariant:
                ivs.append((r, 0, self.end_cap))
                continue
            open_def = None
            for off, k in evs:
                if k == "d":
                    if open_def is not None:
                        ivs.append((r, open_def, off))
                    open_def = off
                else:
                    if open_def is not None:
                        ivs.append((r, open_def, off))
                        open_def = None
            if open_def is not None:
                ivs.append((r, open_def, self.end_cap))
        return ivs

    def live_at(self, off):
        """Registers live at absolute offset `off` (second pass)."""
        p2 = off + self.L
        return sorted(r for r, s, e in self.ivs if s <= p2 <= e)

    def peak(self, lo, hi):
        best = (0, None, [])
        for off, *_ in self.body:
            if not (lo <= off <= hi):
                continue
            live = self.live_at(off)
            if len(live) > best[0]:
                best = (len(live), off, live)
        return best

    def across(self, lo, hi):
        lo2, hi2 = lo + self.L, hi + self.L
        return sorted(r for r, s, e in self.ivs if s < lo2 and e > hi2)

    def last_def_before(self, r, off):
        """Most recent body def of r at offset <= `off` (covers same-iteration
        and previous-iteration defs, since the window sits in the second pass)."""
        cands = [(d, m) for d, m in self.def_sites.get(r, []) if d <= off]
        if not cands:
            return None
        return max(cands, key=lambda t: t[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("listing")
    ap.add_argument("--body", required=True, help="loop body 0xLO-0xHI")
    ap.add_argument("--peak", default="")
    ap.add_argument("--across", default="")
    ap.add_argument("--trace", default="")
    ap.add_argument("--reg", default="")
    args = ap.parse_args()
    instrs = parse(args.listing)
    n_long = sum(1 for t in instrs if t[4])
    blo, bhi = (int(x, 16) for x in args.body.split("-"))
    lv = Liveness(instrs, blo, bhi)
    print(f"# listing: {len(instrs)} instrs, {n_long} opaque .long "
          f"(upper bound: opaque never kills)")
    print(f"# body 0x{blo:X}-0x{bhi:X}: {len(lv.body)} instrs, "
          f"{len(lv.invariant)} loop-invariant regs")
    if args.peak:
        plo, phi = (int(x, 16) for x in args.peak.split("-"))
        n, at, members = lv.peak(plo, phi)
        print(f"# PEAK in 0x{plo:X}-0x{phi:X}: {n} live at 0x{at:X}")
        print("#   members: " + ",".join(f"v{r}" for r in members))
    if args.across:
        alo, ahi = (int(x, 16) for x in args.across.split("-"))
        regs = lv.across(alo, ahi)
        print(f"# ACROSS 0x{alo:X}-0x{ahi:X}: {len(regs)} regs: "
              + ",".join(f"v{r}" for r in regs))
    if args.trace:
        tlo, thi = (int(x, 16) for x in args.trace.split("-"))
        regs = lv.across(tlo, thi)
        print(f"# TRACE across 0x{tlo:X}-0x{thi:X}: {len(regs)} regs")
        for r in regs:
            site = lv.last_def_before(r, tlo)
            if site:
                print(f"#   v{r}: last def 0x{site[0]:X} {site[1]}")
            else:
                print(f"#   v{r}: loop-invariant (no def in body)")
    if args.reg:
        want = [int(x.strip().lstrip("v")) for x in args.reg.split(",")
                if x.strip()]
        for r in want:
            lin = [(o, k) for o, k in lv.per.get(r, []) if o < blo + lv.L]
            lin.sort()
            if not lin:
                print(f"# v{r}: no events in body")
                continue
            fds = [o for o, k in lin if k == "d"]
            fu = [o for o, k in lin if k == "u"]
            print(f"# v{r}: defs {[hex(o) for o in fds]} "
                  f"uses {[hex(o) for o in fu]}")


if __name__ == "__main__":
    main()