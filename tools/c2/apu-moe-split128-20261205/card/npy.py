#!/usr/bin/env python3
"""npy.py — pure-stdlib numpy .npy v1 reader/writer (no numpy on the box).

Writes the canonical numpy v1.0 header (descr / fortran_order / shape, padded to a
64-byte total with the 10-byte preamble), matching what IREE's npy reader
(iree_numpy_npy_read_into_contents) and real numpy accept:
  descr '<f4' f32, '<f2' f16, '<i4' i32, '|i1' i8.
The pilot round-trip (write -> loom-benchmark read -> dump -> byte-equal) validates
compatibility before any graded phase.
"""
from __future__ import annotations

import re
import struct

DESCR = {"f32": "<f4", "f16": "<f2", "i32": "<i4", "i8": "|i1", "u8": "|u1"}


def header_bytes(descr, shape):
    if isinstance(shape, int):
        shape = (shape,)
    shape_str = "(" + ", ".join(str(s) for s in shape) + ("," if len(shape) == 1 else "") + ")"
    body = "{'descr': '%s', 'fortran_order': False, 'shape': %s, }" % (descr, shape_str)
    h = body.encode("utf-8")
    pad = (64 - ((len(h) + 10) % 64)) % 64
    return b"\x93NUMPY" + b"\x01\x00" + struct.pack("<H", len(h) + pad) + h + b" " * pad


def write_npy(path, data, dtype, shape):
    if isinstance(shape, int):
        shape = (shape,)
    h = header_bytes(DESCR[dtype], shape)
    n = 1
    for s in shape:
        n *= s
    sizes = {"f32": 4, "f16": 2, "i32": 4, "i8": 1, "u8": 1}
    if len(data) != n * sizes[dtype]:
        raise SystemExit("npy size mismatch for %s: %d != %d" % (path, len(data), n * sizes[dtype]))
    with open(path, "wb") as fh:
        fh.write(h)
        fh.write(data)
    return len(h) + len(data)


def _parse_header(h):
    m = re.search(rb"'descr':\s*'([^']+)'", h)
    s = re.search(rb"'shape':\s*\(([^)]*)\)", h)
    descr = m.group(1).decode() if m else None
    shape = tuple(int(x) for x in s.group(1).split(b",") if x.strip()) \
        if s and s.group(1).strip() else ()
    if s is None and b"'shape': ()" in h:
        shape = ()
    return descr, shape


def read_npy(path):
    """Returns (descr, shape, data: bytes)."""
    with open(path, "rb") as fh:
        magic = fh.read(6)
        if magic != b"\x93NUMPY":
            raise SystemExit("npy magic mismatch: %s" % path)
        ver = fh.read(2)
        if ver != b"\x01\x00":
            raise SystemExit("npy version %r not supported: %s" % (ver, path))
        (hlen,) = struct.unpack("<H", fh.read(2))
        h = fh.read(hlen)
        descr, shape = _parse_header(h)
        data = fh.read()
    return descr, shape, data
