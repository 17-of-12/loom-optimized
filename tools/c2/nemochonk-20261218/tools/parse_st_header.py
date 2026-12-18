#!/usr/bin/env python3
"""Parse a safetensors file's 8-byte header length + JSON header WITHOUT
loading tensor data. Emits a compact JSON summary to stdout.

Usage: parse_st_header.py FILE [OUT.json]
"""
import json, struct, sys, collections, re

def parse(path):
    with open(path, "rb") as f:
        (hlen,) = struct.unpack("<Q", f.read(8))
        hdr = json.loads(f.read(hlen))
    meta = hdr.pop("__metadata__", None)
    tensors = {}
    for name, info in hdr.items():
        tensors[name] = (info["dtype"], info["shape"], info["data_offsets"])
    return meta, tensors

def summarize(path):
    meta, tensors = parse(path)
    dtype_hist = collections.Counter(dt for dt, _, _ in tensors.values())
    # prefix patterns: strip trailing component names, keep structural skeleton
    def skeleton(name):
        parts = name.split(".")
        out = []
        for p in parts:
            if re.fullmatch(r"\d+", p):
                out.append("<i>")
            else:
                out.append(p)
        return ".".join(out)
    skel_hist = collections.Counter(skeleton(n) for n in tensors)
    # layer indices present
    layer_idx = sorted({int(m.group(1)) for n in tensors
                        for m in [re.search(r"layers\.(\d+)\.", n)] if m})
    # top-level groups (first component)
    top_hist = collections.Counter(n.split(".")[0] for n in tensors)
    # name histogram for each skeleton (bounded)
    per_skel_examples = {}
    for n in sorted(tensors):
        s = skeleton(n)
        per_skel_examples.setdefault(s, [])
        if len(per_skel_examples[s]) < 4:
            per_skel_examples[s].append(n)
    # total bytes per dtype from data_offsets
    bytes_by_dtype = collections.Counter()
    for dt, _, (a, b) in tensors.values():
        bytes_by_dtype[dt] += b - a
    # shape histogram per skeleton: skeleton -> {dtype: {shape: count}}
    shape_hist = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for n, (dt, shape, _) in tensors.items():
        shape_hist[skeleton(n)][dt][tuple(shape)] += 1
    shape_out = {s: {dt: {str(list(sh)): c for sh, c in d.items()}
                     for dt, d in v.items()} for s, v in shape_hist.items()}
    return {
        "file": path,
        "header_len": None,
        "n_tensors": len(tensors),
        "metadata": meta,
        "dtype_histogram": dict(dtype_hist),
        "bytes_by_dtype": {k: v for k, v in bytes_by_dtype.items()},
        "top_level_prefixes": dict(top_hist),
        "layer_indices": layer_idx,
        "skeleton_counts": dict(skel_hist),
        "skeleton_examples": per_skel_examples,
        "skeleton_shape_hist": shape_out,
        "tensor_names_sample": sorted(tensors)[:20],
    }

if __name__ == "__main__":
    path = sys.argv[1]
    out = summarize(path)
    js = json.dumps(out, indent=1)
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w") as f:
            f.write(js)
        print(f"wrote {sys.argv[2]}")
    else:
        print(js)
