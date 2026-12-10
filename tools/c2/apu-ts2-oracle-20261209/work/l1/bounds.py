#!/usr/bin/env python3
"""bounds.py -- the bound-aware refusal for the dynamic L1 chain (REPORT3, item 5).

WHY THIS EXISTS (AGENTS.md traps 30/34). An emulator that reads (or writes) a little
past a buffer does not fault, so a content-only score of a kernel that ran out of its
arena is a measurement of whatever memory happened to be there -- not a check. The
static gate (lean-kernel/scripts/arena-geometry-check.py) refuses a (program, storage)
pair whose addressable arena disagrees with the declared one; this module is its
dynamic half: for every kernel about to run, compute the maximum byte offset that
kernel can reach *from this fixture's own constants and page map*, compare it against
the arena the spec actually hands the kernel, and REFUSE BEFORE RUNNING when the reach
exceeds the arena.

METHOD -- reuse, not re-derivation. The interval arithmetic, the address object and the
refusal convention (last_byte = offset_hi + access_bytes - 1; refuse when
max_offset >= arena_bytes) are the static gate's own classes, imported from
arena-geometry-check.py (E, Caps, Address). What the gate derives from the program's
index.assume ranges and deck caps, this module pins from the FIXTURE: the page map's
actual physical pages (max physical -> max slot), the fixture's positions (max position
-> the run's page span per kernel), the fixture's layer (-> the plane pair 2L/2L+1) and
the kernel's own %pos_bytes constant (parsed from the kernel body -- 1024 for the fp8
kernels, 2048 for the f16 variant's readers). The closed form is then evaluated twice:
once arithmetically, once through the gate's Address.last_byte_at, and a disagreement
between the two is itself a refusal (fail closed).

Per-kernel page spans (what each kernel's addressing actually walks):
    kv_prep_store  the run's positions: pages of info col 1 (the writer stores only
                   where the run's tokens are)
    far            keys [0, max_F) through the page map (F predicted host-side by
                   oracle.run_F_model before any run)
    ts2            keys [0, pos_last] through the page map (far's [0, far_end) union
                   its own [far_end, pos_last] -- REPORT2 §4)
    far_zero       no arena address at all (writes far_end only) -> no bound, no refusal

A page map whose physical page reaches beyond the pool (physical*16+15 >= pool) is a
fixture contract violation (trap 34: entry ranges vs blocks) and is refused, not clamped.
"""

import importlib.util
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

AGC_PATH = os.environ.get(
    "ARENA_GATE",
    "/home/user/projects/lean-kernel/scripts/arena-geometry-check.py")


def _load_agc():
    spec = importlib.util.spec_from_file_location("arena_geometry_check", AGC_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


agc = _load_agc()


class BoundsRefusal(Exception):
    """A fail-closed refusal with the gate's vocabulary (OUT_OF_BOUNDS etc.)."""

    def __init__(self, code, message, detail=None):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message
        self.detail = detail or {}
        self.as_dict = lambda: {"code": self.code, "message": self.message,
                                "detail": self.detail}


# ------------------------------------------------------------ kernel geometry

RE_POS_BYTES = re.compile(
    r"^\s*%\w*(pos|position)_bytes\w*\s*=\s*index\.constant\s+(\d+)\s*:\s*offset",
    re.M)


def kernel_geometry(program_path, symbol):
    """(pos_bytes, plane_pair_ok, arena_elem) for one kernel, from its own body.

    pos_bytes is the kernel's own `%pos_bytes`/`%position_bytes` constant (the stride
    its addresses are scaled by); the body must compute its K plane as `layer * 2`
    (the fleet convention both the fp8 and the f16 kernels use, so the fixture-pinned
    plane pair 2L/2L+1 is the pair the kernel walks); arena_elem is the element type of
    the kernel's widest %arena view (f8E4M3 fp8 / f16 variant)."""
    import gen_inputs as gi
    if not os.path.exists(program_path):
        raise BoundsRefusal("UNPARSABLE_PROGRAM", "program does not exist: %s" % program_path)
    lines = open(program_path).read().split("\n")
    scopes = gi.parse_scopes(lines)
    key = "kernel:%s" % symbol
    if key not in scopes:
        raise BoundsRefusal("UNPARSABLE_PROGRAM", "%s is not defined in %s" % (symbol, program_path))
    body = scopes[key].body
    m = RE_POS_BYTES.search("\n".join(body))
    if not m:
        raise BoundsRefusal("UNPARSABLE_PROGRAM",
                            "%s: no %%pos_bytes constant in its body" % symbol)
    pos_bytes = int(m.group(2))
    # the plane convention: %k_plane = index.mul %layer, %c2 with %c2 = 2
    if not re.search(r"%\w*k_plane\w*\s*=\s*index\.mul\s+%layer,\s*%\w+", "\n".join(body)):
        raise BoundsRefusal("UNPARSABLE_PROGRAM",
                            "%s: no `k_plane = layer * 2` convention in its body" % symbol)
    # widest arena view element type. A kernel may view LESS than a token's row (far
    # reads 8 B vectors inside the 1024 B row -- legal, the static gate says so); a
    # view WIDER than the row is the stride-mismatch class and is refused. The bound
    # itself is row-granular: the addressing is slot * pos_bytes and the kernel's
    # head/lane indexing reaches the row's last byte, so the reach ends at the row end.
    elem, widest = None, 0
    for line in body:
        mv = re.search(r"buffer\.view\s+%arena\[[^\]]*\]\s*:\s*buffer\s*->\s*view<([^>,]+)", line)
        if not mv:
            continue
        dims = mv.group(1)
        e = dims.split("x")[-1]
        n = 1
        for d in dims.split("x")[:-1]:
            n *= int(d) if d.isdigit() else 0
        if e in gi.ELEM_BYTES and n * gi.ELEM_BYTES[e] > widest:
            elem, widest = e, n * gi.ELEM_BYTES[e]
    if elem is None:
        raise BoundsRefusal("UNPARSABLE_PROGRAM", "%s: no arena view found" % symbol)
    if widest > pos_bytes:
        raise BoundsRefusal("GEOMETRY_INCONSISTENT",
                            "%s: arena view %d B is wider than the %d B position row"
                            % (symbol, widest, pos_bytes))
    # The addressing, from the same program (gen_inputs reads `@g_kv_offset*`): whether
    # this program's arena is plane-major or the fp4 pair-record layout, plus the half
    # offsets. bounds used to assume one row per (plane, slot) and scale it by
    # %pos_bytes; that is the plane-major case, and the pair-record case has a different
    # closed form (below). pool is a fixture fact, not a program fact, so the copy that
    # names the pool comes from the shape table (stage_bound prefers it); this one is the
    # program's answer on its own, and the two must agree on pos_bytes.
    ad = gi.kv_addressing(program_path, lines=lines, pos_bytes=pos_bytes, element=elem)
    return {"pos_bytes": pos_bytes, "arena_elem": elem, "row_bytes": pos_bytes,
            "view_bytes": widest, "addressing": ad}


# ------------------------------------------------------------ the bound itself

def page_span(pages, page_map, pool, what):
    """(max_physical, max_slot, expr) for the physical pages a kernel walks."""
    phys = [int(page_map[p]) for p in pages]
    if not phys:
        raise BoundsRefusal("BOUNDS_UNBOUNDED", "%s: empty page span" % what)
    max_phys = max(phys)
    max_slot = max_phys * 16 + 15
    if max_slot >= pool:
        # a map that reaches beyond the pool is a fixture contract violation (trap 34)
        raise BoundsRefusal("FIXTURE_PAGE_MAP_OOB",
                            "%s: page map reaches physical page %d -> slot %d >= pool %d"
                            % (what, max_phys, max_slot, pool))
    return max_phys, max_slot, "map%s" % sorted(set(pages))


def max_reachable_offset(kind, layer, pool, pos_bytes, max_slot, addressing=None,
                         view_bytes=None):
    """The fixture-pinned maximum byte offset `kind` can reach, evaluated twice.

    `addressing` is the program's arena addressing (gen_inputs.kv_addressing). The two
    models have different closed forms and the old code only knew one of them:

      plane_major  plane_hi = 2*layer+1, the V plane of the layer; the max byte is the
                   last byte of that plane's highest reached slot:
                       (plane_hi*pool + max_slot) * pos_bytes + (row_bytes - 1)
                   where row_bytes is the width the program's own view puts at that
                   address (== pos_bytes for every fp8/f16 kernel, so the formula is
                   byte-for-byte the one this module always published; a kernel that
                   views more than the row is refused as GEOMETRY_INCONSISTENT above).

      pair_record  ONE record holds the layer's K and V planes, so the highest address
                   the kernel touches is the V half of the LAST slot of the layer's pair:
                       (layer*pool + max_slot) * pos_bytes + v.off + access - 1
                   with access = max(the half's own bytes, the kernel's widest view at
                   that address). For the fp4f retype that is 1,104 B of record plus the
                   1,024 B carrier view's 448 B overflow past the record -- the number
                   the arena gate calls STRIDE_MISMATCH when the storage is sized
                   1,104 B/plane and the program is handed 1,024 B/plane.

    Cross-check: the same expression built as the gate's own E interval tree over
    fixture-pinned leaves and evaluated through agc.Address.last_byte_at (the gate's
    convention: hi + access_bytes - 1). A disagreement is a refusal, not a choice."""
    ad = addressing
    view = int(view_bytes) if view_bytes is not None else int(pos_bytes)
    if ad is None or ad.get("model") == "plane_major":
        plane_hi = 2 * int(layer) + 1
        access = max(int(pos_bytes), view)
        closed = (plane_hi * pool + max_slot) * int(pos_bytes) + (access - 1)
        phys = agc.E.assume("%physical", max_slot // 16, max_slot // 16)
        within = agc.E.assume("%within", 15, 15)
        slot_e = agc.E.make("add",
                            [agc.E.make("mul", [phys, agc.E.const(16)], None, None),
                             within], None, None)
        plane_slot = agc.E.make("madd", [agc.E.const(plane_hi, "plane"),
                                         agc.E.const(pool, "pool"), slot_e], None, None)
        bytes_e = agc.E.make("scale",
                             [plane_slot, agc.E.const(pos_bytes, "position_bytes")],
                             None, None)
        expr = "scale(madd(%d, %d, %d), %d) + %d - 1" % (plane_hi, pool, max_slot,
                                                         pos_bytes, access)
        kplane = plane_hi
    else:
        v = ad["plane"]["v"]
        kplane = int(layer)                     # the pair the layer's K and V share
        access = max(int(v["bytes"]), view)
        closed = (kplane * pool + max_slot) * int(pos_bytes) + int(v["off"]) + access - 1
        phys = agc.E.assume("%physical", max_slot // 16, max_slot // 16)
        within = agc.E.assume("%within", 15, 15)
        slot_e = agc.E.make("add",
                            [agc.E.make("mul", [phys, agc.E.const(16)], None, None),
                             within], None, None)
        pair_slot = agc.E.make("madd", [agc.E.const(kplane, "pair"),
                                        agc.E.const(pool, "pool"), slot_e], None, None)
        bytes_e = agc.E.make("scale",
                             [pair_slot, agc.E.const(pos_bytes, "position_bytes")],
                             None, None)
        bytes_e = agc.E.make("add", [bytes_e, agc.E.const(int(v["off"]), "kv_gap")],
                             None, None)
        expr = "add(scale(madd(%d, %d, %d), %d), %d) + %d - 1" % (
            kplane, pool, max_slot, pos_bytes, int(v["off"]), access)
    propagated = bytes_e.apply(agc.Caps())          # the gate's propagation, empty caps
    if propagated.hi is None:
        raise BoundsRefusal("BOUNDS_UNBOUNDED",
                            "gate interval propagation left the offset unbounded")
    addr = agc.Address(pos_bytes, propagated, access, "fixture-pinned",
                       "bounds.py", "write")
    via_gate = addr.last_byte_at(pool)
    if via_gate != closed:
        raise BoundsRefusal("BOUNDS_INCONSISTENT",
                            "closed form %d != gate Address.last_byte_at %s" % (closed, via_gate))
    return {"max_offset": closed, "plane_hi": kplane, "max_slot": max_slot,
            "pos_bytes": pos_bytes,
            "model": ad["model"] if ad else "plane_major",
            "expr": expr}


def stage_bound(kind, sh, origins, geom, far_max_f=None):
    """The bound record for one kernel at this fixture. Returns None for far_zero."""
    if kind == "far_zero":
        return None
    t, ctx, pool, layer = sh["tokens"], sh["context"], sh["pool"], sh["layer"]
    page_map = [int(x) for x in origins[10:10 + sh["blocks"]]]
    pos = ctx - t + np.arange(t)                           # the fixture's positions
    if kind == "kv_prep_store":
        pages = sorted({int(p) // 16 for p in pos})
        what = "kv_prep_store (run positions)"
    elif kind == "far":
        if far_max_f is None:
            raise BoundsRefusal("BOUNDS_UNBOUNDED",
                                "far: no F prediction given (oracle.run_F_model first)")
        if far_max_f <= 0:
            raise BoundsRefusal("BOUNDS_VACUOUS",
                                "far: F = %d, no keys addressed" % far_max_f)
        pages = list(range((far_max_f + 15) // 16))
        what = "far (keys [0,%d))" % far_max_f
    elif kind == "ts2":
        pages = list(range(int(pos[-1]) // 16 + 1))
        what = "ts2 (keys [0,%d])" % int(pos[-1])
    else:
        raise BoundsRefusal("UNKNOWN_KERNEL", kind)
    max_phys, max_slot, map_expr = page_span(pages, page_map, pool, what)
    # The addressing, and the widest view the kernel at `kind` puts at an address --
    # both from the program (gen_inputs / kernel_geometry), never a constant here.
    ad = sh.get("addressing") or geom.get("addressing")
    if ad is not None and int(ad["pos_bytes"]) != int(geom["pos_bytes"]):
        raise BoundsRefusal("GEOMETRY_INCONSISTENT",
                            "%s: %d B position row but the program's addresser scales by %d"
                            % (kind, geom["pos_bytes"], ad["pos_bytes"]))
    rec = max_reachable_offset(kind, layer, pool, geom["pos_bytes"], max_slot,
                               addressing=ad, view_bytes=geom["view_bytes"])
    rec.update({"kind": kind, "what": what, "max_physical": max_phys,
                "map_pages": map_expr, "layer": layer, "arena_elem": geom["arena_elem"]})
    return rec


def check_spec(spec, bound):
    """Compare a bound record against the arena the spec hands the kernel.

    Refusal convention is the static gate's: max_offset is an inclusive last byte and
    the run is refused when max_offset >= arena_bytes (margin = arena_bytes -
    max_offset - 1 reported; margin 0 means the reach sits exactly on the last byte).
    Returns the record with `verdict` set; raises BoundsRefusal on refusal."""
    arena_bytes = None
    for a in spec["args"]:
        if a["type"] == "buffer" and a["name"] == "arena":
            arena_bytes = a["size_bytes"]
    if arena_bytes is None:
        raise BoundsRefusal("BOUNDS_UNBOUNDED",
                            "spec for %s has no arena buffer arg" % spec.get("kernel"))
    if bound is None:
        return {"kind": spec.get("kernel"), "verdict": "no_arena_bound",
                "arena_bytes": arena_bytes}
    margin = arena_bytes - bound["max_offset"] - 1
    out = dict(bound)
    out.update({"arena_bytes": arena_bytes, "margin": margin,
                "spec_kernel": spec.get("kernel")})
    if bound["max_offset"] >= arena_bytes:
        raise BoundsRefusal(
            "OUT_OF_BOUNDS",
            "%s at layer %d reaches byte %s of a %s-byte arena (margin %s) - refusing "
            "before running (max_offset >= arena_bytes, the static gate's convention)"
            % (spec.get("kernel"), bound["layer"], format(bound["max_offset"], ","),
               format(arena_bytes, ","), format(margin, ",")),
            out)
    out["verdict"] = "pass"
    return out
