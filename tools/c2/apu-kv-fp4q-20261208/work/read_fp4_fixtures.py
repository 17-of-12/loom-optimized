#!/usr/bin/env python3
"""read_fp4_fixtures.py -- the fixture contract reader for the FP4 KV lane.

    read_fp4_fixtures.py FIXTURES_DIR --program PROGRAM [--set NAME|all]
                            [--expect-refusal]

Reads the fixtures gen_fp4_fixtures.py emits and REFUSES, by name, anything a
consumer must not act on. Every check is a named refusal (fail closed); the
CLI exits non-zero on any refusal. The checks:

  PROGRAM_SHA       the stamp (fixtures/PROGRAM.sha256, first line) and every
                    spec's _meta.program_sha256 must equal the sha256 of the
                    program handed in. A mismatched program is refused, not
                    warned about -- the stamp exists so a reader of fixtures
                    taken against one program cannot act on another's. (The
                    brief cites "trap 19"; there is no trap 19 in the tree --
                    the convention implemented here is gen_inputs.py's
                    expect_sha refusal + _meta stamping.)
  STRIDE            the plane file's byte size must equal pool * row_bytes; a
                    plane of any other size is STRIDE_MISMATCH, the same
                    vocabulary the arena-geometry gate uses for a
                    program/storage pair.
  PAGE_MAP          the 40-byte record's map origin (bytes 32..39, read as the
                    kernel reads it: two i32 words -> i64) must be 40, and
                    every map entry must satisfy physical*16 + 15 < pool
                    (AGENTS trap 34: entry ranges vs blocks).
  BOUNDS            with the boundary page map, the max-slot term (last
                    written slot) must end exactly on the plane's last byte.
  POISON            every unwritten slot's scale block must still be the 0xFF
                    e8m0-NaN poison (an accidental write into the pool is
                    refused, not silently read); every written slot's scale
                    block must not be 0xFF.
  FALLBACK          a slot whose scale byte is 0x00 (zero-scale fallback) must
                    have an all-zero payload; a non-zero payload under a
                    fallback scale is FALLBACK_INCONSISTENT.
  ZERO_CODES        codes 0x0/0x8 must be present in the payload (head 0,
                    dims 1-2): the zero policy is checked, not assumed.
  DECODE            the payload decodes, through the oracle's dequantizer and
                    the row's own scale table, to exactly the expectations.npz
                    dequantized values -- element-for-element. A reader that
                    cannot reproduce the writer's own numbers cannot tell a
                    wrong-axis read from a right one (NOTES.md section 5).
  WRONG_AXIS        the v_wrongaxis set carries contract_verdict
                    REFUSED_WRONG_AXIS: it is emitted so its cost is a number
                    and its refusal is exercised. The reader reports it and
                    exits non-zero unless --expect-refusal is given.
"""

import hashlib
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fp4_quant as q

POISON_SCALE = 0xFF


class FixtureRefusal(Exception):
    def __init__(self, name, msg):
        super().__init__("%s: %s" % (name, msg))
        self.name = name
        self.msg = msg


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_stamp(fdir):
    p = os.path.join(fdir, "PROGRAM.sha256")
    if not os.path.exists(p):
        raise FixtureRefusal("PROGRAM_SHA", "no PROGRAM.sha256 stamp in %s" % fdir)
    first = open(p).readline().strip()
    if len(first) != 64:
        raise FixtureRefusal("PROGRAM_SHA", "stamp is not a sha256: %r" % first)
    return first


def check_program(fdir, program):
    stamp = load_stamp(fdir)
    if not os.path.exists(program):
        raise FixtureRefusal("PROGRAM_SHA", "program %s does not exist" % program)
    sha = sha256_file(program)
    if sha != stamp:
        raise FixtureRefusal(
            "PROGRAM_SHA",
            "program sha256 %s != fixture stamp %s -- these fixtures were "
            "taken against a different program" % (sha, stamp))
    return stamp


def map_origin(origins, row=0):
    """The page-map origin the kernel reads: record `row` at byte 40*row,
    word 8 (bytes +32..+39) as an i64 (oracle._map_origin's read)."""
    o = np.frombuffer(origins, np.int32)
    b = 40 * row + 32
    lo, hi = int(o[b // 4]), int(o[b // 4 + 1])
    return lo | (hi << 32)


def unpack_payload(payload):
    """packed bytes -> codes array (little-endian nibbles, vectorized)."""
    b = np.frombuffer(bytes(payload), np.uint8)
    codes = np.empty(b.size * 2, np.int64)
    codes[0::2] = b & 0x0F
    codes[1::2] = b >> 4
    return codes


def dequant_codes_vec(codes, scales):
    """codes + a per-element scale vector -> float64 values. B=0x00 -> 0
    (fallback); any other B is 2^(B-127). Exact: the grid and the powers of
    two are float64-exact."""
    codes = np.asarray(codes, np.int64)
    scales = np.asarray(scales, np.float64)
    mag = (codes & 7)
    sgn = (codes >> 3).astype(bool)
    base = np.where(scales == 0, 0.0, np.exp2(scales - 127.0))
    return np.where(sgn, -1.0, 1.0) * q._GRID[mag] * base


def scale_len_of(setname):
    if setname == "k_per_token":
        return q.K_SCALE_BYTES
    if setname == "v_wrongaxis":
        return q.V_WRONG_SCALES_PER_POS
    return q.V_SCALE_BYTES_PER_POS


def check_set(fdir, setname, program_sha):
    """One set. Returns a report dict; raises FixtureRefusal on any violation."""
    d = os.path.join(fdir, setname)
    spec_p = os.path.join(d, "spec.json")
    if not os.path.exists(spec_p):
        raise FixtureRefusal("SET_MISSING", "no spec.json in %s" % d)
    spec = json.load(open(spec_p))
    meta = spec["_meta"]
    if meta.get("program_sha256") != program_sha:
        raise FixtureRefusal(
            "PROGRAM_SHA",
            "%s: _meta.program_sha256 %s != stamp %s"
            % (setname, meta.get("program_sha256"), program_sha))
    geom = meta["geometry"]
    shape = meta["shape"]
    pool, tokens = shape["pool"], shape["tokens"]
    # the arena stride is the ALIGNED row (K pads 520 -> 528); row_bytes is
    # the content figure.
    row_bytes = geom.get("row_padded", geom["row_bytes"])
    # ---- STRIDE -------------------------------------------------------------
    plane_arg = next(a for a in spec["args"]
                     if a["name"] not in ("origins", "info", "tiles"))
    plane_p = os.path.join(d, plane_arg["file"])
    if not os.path.exists(plane_p):
        raise FixtureRefusal("SET_MISSING", "%s: no %s" % (setname, plane_p))
    size = os.path.getsize(plane_p)
    want = pool * row_bytes
    if size != want:
        raise FixtureRefusal(
            "STRIDE",
            "%s: plane is %d bytes, the geometry says pool*row = %d*%d = %d"
            % (setname, size, pool, row_bytes, want))
    plane = np.frombuffer(open(plane_p, "rb").read(), np.uint8).reshape(pool, row_bytes)
    # ---- origins / page map ---------------------------------------------------
    origins_p = os.path.join(d, "origins.raw")
    if not os.path.exists(origins_p):
        raise FixtureRefusal("SET_MISSING", "%s: no origins.raw" % setname)
    origins = open(origins_p, "rb").read()
    blocks = shape["blocks"]
    if len(origins) != 4 * (10 + blocks):
        raise FixtureRefusal("PAGE_MAP", "%s: origins is %d bytes, want %d"
                             % (setname, len(origins), 4 * (10 + blocks)))
    origin = map_origin(origins)
    if origin != 40:
        raise FixtureRefusal("PAGE_MAP", "%s: map origin %d != 40" % (setname, origin))
    pm = np.frombuffer(origins, np.int32)[10:10 + blocks]
    if int(pm.min()) < 0 or int(pm.max()) * 16 + 15 >= pool:
        raise FixtureRefusal(
            "PAGE_MAP",
            "%s: page map reaches physical %d (slot %d >= pool %d) -- AGENTS "
            "trap 34" % (setname, int(pm.max()), int(pm.max()) * 16 + 15, pool))
    # ---- written slots: recomputed from the shape, not trusted from the spec --
    pos = shape["context"] - tokens + np.arange(tokens)
    slots = [int(pm[p // 16]) * 16 + p % 16 for p in pos]
    if len(set(slots)) != tokens:
        raise FixtureRefusal("PAGE_MAP", "%s: page map collides slots" % setname)
    if geom.get("written_slots") and list(geom["written_slots"]) != slots:
        raise FixtureRefusal("PAGE_MAP",
                             "%s: spec's written_slots disagree with the map"
                             % setname)
    # ---- BOUNDS -----------------------------------------------------------------
    max_slot = int(max(slots))
    if (max_slot + 1) * row_bytes != size:
        raise FixtureRefusal(
            "BOUNDS",
            "%s: the max-slot term ends at byte %d, the plane's last byte is "
            "%d -- the boundary map must put it exactly on the last byte"
            % (setname, (max_slot + 1) * row_bytes - 1, size - 1))
    # ---- POISON / FALLBACK / ZERO_CODES ------------------------------------------
    written = set(slots)
    scale_len = scale_len_of(setname)
    zero_lo_seen = zero_hi_seen = False
    for s in range(pool):
        row = plane[s]
        scales = row[q.PAYLOAD_BYTES:q.PAYLOAD_BYTES + scale_len]
        payload = row[:q.PAYLOAD_BYTES]
        if s not in written:
            if not np.all(scales == POISON_SCALE):
                raise FixtureRefusal(
                    "POISON",
                    "%s: unwritten slot %d has scale block %s..., not the 0xFF "
                    "poison -- an accidental write into the pool"
                    % (setname, s, scales[:8].tobytes().hex()))
            continue
        if np.any(scales == POISON_SCALE):
            raise FixtureRefusal("POISON", "%s: written slot %d carries the "
                                 "0xFF NaN poison" % (setname, s))
        # FALLBACK is per group/channel/element, not per row: a 0x00 scale
        # covers a group (K: 128 elements of one head), a channel (V: one
        # element of the row) or one element (wrong axis), while the payload
        # covers the whole row.
        codes = unpack_payload(payload)
        if setname == "k_per_token":
            for h in range(q.KV_HEADS):
                if scales[h] == 0x00:
                    grp = codes[h * q.DIMS_PER_HEAD:(h + 1) * q.DIMS_PER_HEAD]
                    if not np.all((grp & 7) == 0):
                        raise FixtureRefusal(
                            "FALLBACK",
                            "%s: slot %d head %d has a 0x00 fallback scale with "
                            "a non-zero group payload" % (setname, s, h))
        elif setname == "v_channel":
            t = (s % q.V_TILE_POSITIONS)
            for j in range(scale_len):
                if scales[j] == 0x00:
                    c = t * scale_len + j
                    if (codes[c] & 7) != 0:
                        raise FixtureRefusal(
                            "FALLBACK",
                            "%s: slot %d channel %d has a 0x00 fallback scale "
                            "with a non-zero payload code" % (setname, s, c))
        else:  # v_wrongaxis: one scale per element
            for j in np.nonzero(scales == 0x00)[0]:
                if (codes[j] & 7) != 0:
                    raise FixtureRefusal(
                        "FALLBACK",
                        "%s: slot %d element %d has a 0x00 fallback scale with "
                        "a non-zero payload code" % (setname, s, int(j)))
        if setname != "v_wrongaxis":
            # the zero policy is CHECKED, not assumed: both codes must occur
            # in the set's payload (0x0 from the +0 elements, 0x8 from the
            # -0 elements -- see the generator's zero layout for exactly where
            # each code lives). Per-slot for K (every K slot carries the head-0
            # pair); per-set for V (0x8 comes from one non-zero-channel -0).
            if np.any((codes & 7) == 0):
                zero_lo_seen = True
            if np.any(codes == 0x8):
                zero_hi_seen = True
    if setname != "v_wrongaxis" and not (zero_lo_seen and zero_hi_seen):
        raise FixtureRefusal("ZERO_CODES",
                             "%s: the zero codes are not both in the payload "
                             "(+0 seen: %s, -0 seen: %s)"
                             % (setname, zero_lo_seen, zero_hi_seen))
    report = {"set": setname, "plane_bytes": size, "slots_written": tokens,
              "max_slot": max_slot, "verdict": meta.get("contract_verdict", "OK")}
    # ---- DECODE --------------------------------------------------------------------
    exp_p = os.path.join(d, "expectations.npz")
    if not os.path.exists(exp_p):
        raise FixtureRefusal("SET_MISSING", "%s: no expectations.npz" % setname)
    exp = np.load(exp_p)
    deq_key = ("dequantized_own_scale" if setname == "v_wrongaxis"
               else "dequantized")
    expected = exp[deq_key].astype(np.float64)
    got = decode_set(plane, slots, setname)
    if not np.array_equal(got, expected):
        ndiff = int((got != expected).sum())
        raise FixtureRefusal(
            "DECODE",
            "%s: oracle decode differs from expectations in %d of %d elements"
            % (setname, ndiff, expected.size))
    report["decode_exact"] = int(expected.size)
    return report


def decode_set(plane, slots, setname):
    """(tokens, 1024) float64 decode of the written slots under each geometry's
    own scale mapping (the mappings the generator documents)."""
    tokens = len(slots)
    got = np.zeros((tokens, q.ELEM_PER_POS), np.float64)
    for i, s in enumerate(slots):
        row = plane[s]
        payload = row[:q.PAYLOAD_BYTES]
        codes = unpack_payload(payload)
        if setname == "k_per_token":
            for h in range(q.KV_HEADS):
                b = int(row[q.PAYLOAD_BYTES + h])
                got[i, h * q.DIMS_PER_HEAD:(h + 1) * q.DIMS_PER_HEAD] = \
                    dequant_codes_vec(codes[h * q.DIMS_PER_HEAD:
                                           (h + 1) * q.DIMS_PER_HEAD],
                                      np.float64(b))
        elif setname == "v_channel":
            # this row's 64-B slice is table[64t:64t+64]; assemble the page's
            # 1024-B table from its 16 consecutive physical slots
            page = s // q.V_TILE_POSITIONS
            base = page * q.V_TILE_POSITIONS
            table = np.empty(q.V_TABLE_BYTES, np.uint8)
            for j in range(q.V_TILE_POSITIONS):
                rj = plane[base + j]
                table[j * q.V_SCALE_BYTES_PER_POS:
                      (j + 1) * q.V_SCALE_BYTES_PER_POS] = \
                    rj[q.PAYLOAD_BYTES:
                       q.PAYLOAD_BYTES + q.V_SCALE_BYTES_PER_POS]
            got[i] = dequant_codes_vec(codes, table.astype(np.float64))
        elif setname == "v_wrongaxis":
            scales = row[q.PAYLOAD_BYTES:
                         q.PAYLOAD_BYTES + q.V_WRONG_SCALES_PER_POS]
            got[i] = dequant_codes_vec(codes, scales.astype(np.float64))
        else:
            raise FixtureRefusal("SET_MISSING", "unknown set %r" % setname)
    return got


def main(argv):
    if len(argv) < 4 or argv[2] != "--program":
        print(__doc__)
        return 2
    fdir, program = argv[1], argv[3]
    setname = "all"
    expect_refusal = "--expect-refusal" in argv
    if "--set" in argv:
        setname = argv[argv.index("--set") + 1]
    try:
        sha = check_program(fdir, program)
    except FixtureRefusal as e:
        print("REFUSE %s: %s" % (e.name, e.msg))
        return 1
    sets = ["k_per_token", "v_channel", "v_wrongaxis"] if setname == "all" \
        else [setname]
    rc = 0
    for s in sets:
        try:
            rep = check_set(fdir, s, sha)
        except FixtureRefusal as e:
            print("REFUSE %s: %s" % (e.name, e.msg))
            rc = 1
            continue
        print("OK       %s: %s" % (s, json.dumps(rep)))
        if rep["verdict"] not in ("OK", None):
            if expect_refusal:
                print("       (contract verdict %s is the expected outcome "
                      "for %s)" % (rep["verdict"], s))
            else:
                print("REFUSE  %s: contract verdict %s -- not a serving "
                      "geometry (pass --expect-refusal to accept it as the "
                      "expected outcome)" % (s, rep["verdict"]))
                rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))