#!/usr/bin/env python3
"""gguf_head.py - full GGUF v3 header reader (metadata keys+values AND tensor records).

The parser already on casper (/home/austinsr/gguf_dump.py) reads tensor name/dims/type but
throws the metadata keys away (it only counts them) and drops the data offset, so it cannot
answer "which kv key is new" or "what is this tensor's byte span". This reader keeps both.

usage:  gguf_head.py <file.gguf> <out.json>

JSON layout:
{
  "path": str, "bytes": int, "magic": "GGUF", "version": int,
  "n_tensors": int, "n_kv": int,
  "header_bytes": int,              # bytes consumed by magic+counts+kv+tensor-info records
  "metadata": { key: {"type": int, "value": <json>}, ... },   # insertion order preserved
  "tensors": [ {"name","dtype_id","dtype_name","dims":[..],"offset":int}, ... ]  # header order
}

Read-only on the input file (reads the header window only, never the weight payload).
"""
import hashlib
import json
import os
import struct
import sys

# ggml type ids (the value space of a GGUF v3 tensor record's dtype field).
# (elements_per_block, bytes_per_block); scalar types are (1, size).
TYPE_TABLE = {
    0:  ("f32",      1, 4),
    1:  ("f16",      1, 2),
    2:  ("bf16",     1, 2),
    3:  ("q4_0",    32, 18),
    4:  ("q4_1",    32, 20),
    5:  ("q5_0",    32, 21),
    6:  ("q5_1",    32, 24),
    7:  ("q8_0",    32, 33),
    # preflight.py spells id 8 as q8_1 (64,68); the r9700 reference program reads every id-8 tensor
    # of these files as 34-byte blocks of 32 elements ("token_embd.weight": view<201024x72x34xi8>),
    # i.e. q8_0 geometry. Every id-8 tensor here has an element count divisible by 64, so (32,34)
    # and (64,68) give byte-identical sizes and the span check cannot separate them; (32,34) wins.
    8:  ("q8_0",    32, 34),
    9:  ("q2_k",   256, 84),
    10: ("q3_k",   256, 110),
    11: ("q4_k",   256, 144),
    12: ("q5_k",   256, 192),
    13: ("q6_k",   256, 208),
    14: ("iq4_xs", 256, 132),   # as spelled in tools/c2/apu-rebase-batch-20261206/preflight.py
    15: ("iq4_nl",  32, 17),
    16: ("iq1_s",  256, 34),
    17: ("iq1_m",  256, 56),
    18: ("iq2_xS", 256, 84),
    19: ("iq3_xS", 256, 156),
    20: ("iq3_s",  256, 160),
    21: ("iq2_s",  256, 96),
    22: ("i8",       1, 1),
    23: ("i16",      1, 2),
    24: ("i32",      1, 4),
    25: ("i64",      1, 8),
    26: ("bf16_alt", 1, 2),
    27: ("fp4",     32, 18),   # aliases below kept for the newer v2-quant numbering
    28: ("fp8",      1, 1),
    # --- ids that occur in the two Inkling-2-Mini ggufs but in no project table.
    # Geometry is measured from the files themselves (every instance of the id matches exactly),
    # the names come from the r9700 reference program tmp/ref-r9700/ref_full.loom, which declares
    #   "blk.N.attn_sink_proj.weight" : view<24x2304xbf16>  -> id 30, 2 B per element
    #   "blk.N.ffn_down_exps.weight"  : view<191102976xi8>  -> id 40, nvfp4 pack (4.5 bit/elem)
    30: ("bf16",     1, 2),
    40: ("nvfp4",   16, 9),
}

# GGUF metadata value type ids (a different enum from the tensor dtype above).
KV_SCALAR = {0: ("uint8", 1), 1: ("int8", 1), 2: ("uint16", 2), 3: ("int16", 2),
             4: ("uint32", 4), 5: ("int32", 4), 6: ("float32", 4), 7: ("bool", 1),
             10: ("uint64", 8), 11: ("int64", 8), 12: ("float64", 8)}


def _rstr(b, off):
    (n,) = struct.unpack_from("<Q", b, off)
    off += 8
    return b[off:off + n].decode("utf-8", "replace"), off + n


VALUE_INLINE_MAX = 4096   # bytes of JSON below which a value is stored verbatim, else hashed


def _scalar(b, off, t):
    name, size = KV_SCALAR[t]
    fmt = {1: "<B", 2: "<H", 4: "<I", 8: "<Q"}[size]
    if name == "float32":
        fmt = "<f"
    elif name == "float64":
        fmt = "<d"
    elif name in ("int8", "int16", "int32", "int64"):
        fmt = {"int8": "<b", "int16": "<h", "int32": "<i", "int64": "<q"}[name]
    v = struct.unpack_from(fmt, b, off)[0]
    if name == "bool":
        v = bool(v)
    return v, off + size


def _raw(b, off, t):
    """Return (end_off, raw_bytes) for a metadata value of type t."""
    if t in KV_SCALAR:
        return off + KV_SCALAR[t][1], b[off:off + KV_SCALAR[t][1]]
    if t == 8:
        (n,) = struct.unpack_from("<Q", b, off)
        return off + 8 + n, b[off:off + 8 + n]
    if t == 9:
        start = off
        (et,) = struct.unpack_from("<I", b, off)
        off += 4
        (n,) = struct.unpack_from("<Q", b, off)
        off += 8
        for _ in range(n):
            off, _ = _raw(b, off, et)
        return off, b[start:off]
    raise ValueError("metadata value type %d not supported" % t)


def _render(b, off, t):
    """JSON-safe rendering of a metadata value: verbatim when small, else sha256 + preview."""
    end, raw = _raw(b, off, t)
    if t == 9:
        (et,) = struct.unpack_from("<I", b, off)
        (n,) = struct.unpack_from("<Q", b, off + 4)
    if end - off <= VALUE_INLINE_MAX:
        v, _ = _rval(b, off, t)
        return v, end
    return ({"__hash__": hashlib.sha256(raw).hexdigest(), "__bytes__": end - off,
             "__preview__": _preview(b, off, t)}, end)


def _preview(b, off, t, nitems=3, width=120):
    if t == 8:
        s, _ = _rstr(b, off)
        return s[:width]
    if t == 9:
        (et,) = struct.unpack_from("<I", b, off)
        out, o = [], off + 12
        for _ in range(min(nitems, struct.unpack_from("<Q", b, off + 4)[0])):
            out.append(_preview(b, o, et, nitems, width))
            o, _ = _raw(b, o, et)
        return out
    v, _ = _rval(b, off, t)
    return v


def _rval(b, off, t):
    """Return (value, new_off) for a metadata value of type t (b also used for nested reads)."""
    if t in KV_SCALAR:
        return _scalar(b, off, t)
    if t == 8:
        return _rstr(b, off)
    if t == 9:
        (et,) = struct.unpack_from("<I", b, off)
        off += 4
        (n,) = struct.unpack_from("<Q", b, off)
        off += 8
        out = []
        for _ in range(n):
            v, off = _rval(b, off, et)
            out.append(v)
        return out, off
    raise ValueError("metadata value type %d not supported" % t)


def parse(path, max_read=64 * 1024 * 1024):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(min(max_read, size))
    if not head.startswith(b"GGUF"):
        raise ValueError("%s: not a GGUF file" % path)
    off = 4
    (version,) = struct.unpack_from("<I", head, off)
    off += 4
    (n_tensors, n_kv) = struct.unpack_from("<QQ", head, off)
    off += 16
    meta = {}
    for _ in range(n_kv):
        key, off = _rstr(head, off)
        (vt,) = struct.unpack_from("<I", head, off)
        off += 4
        val, off = _render(head, off, vt)
        if key in meta:
            raise ValueError("duplicate metadata key %r" % key)
        meta[key] = {"type": vt, "value": val}
    tensors = []
    for _ in range(n_tensors):
        name, off = _rstr(head, off)
        (nd,) = struct.unpack_from("<I", head, off)
        off += 4
        dims = list(struct.unpack_from("<%dQ" % nd, head, off))
        off += 8 * nd
        (dt,) = struct.unpack_from("<I", head, off)
        off += 4
        (toff,) = struct.unpack_from("<Q", head, off)
        off += 8
        tensors.append({"name": name, "dtype_id": dt,
                        "dtype_name": TYPE_TABLE.get(dt, ("? unknown",))[0],
                        "dims": dims, "offset": toff})
    return {"path": path, "bytes": size, "magic": "GGUF", "version": version,
            "n_tensors": n_tensors, "n_kv": n_kv, "header_bytes": off,
            "metadata": meta, "tensors": tensors}


if __name__ == "__main__":
    out = parse(sys.argv[1])
    with open(sys.argv[2], "w") as f:
        json.dump(out, f, indent=1, sort_keys=False)
    print("%s: v%d tensors=%d kv=%d header_bytes=%d file_bytes=%d -> %s"
          % (os.path.basename(sys.argv[1]), out["version"], out["n_tensors"],
             out["n_kv"], out["header_bytes"], out["bytes"], sys.argv[2]))
