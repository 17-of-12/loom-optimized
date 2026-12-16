#!/usr/bin/env python3
"""w14a analyze_row.py — bracket the first NaN in a capture_id 99 row.

Usage: analyze_row.py <row.bin> [--width 33432]

A capture_id 99 row is @inkling.capture_width f32 words. With capture_visit V,
every per-visit tensor of visit V is copied into its column range (layer.loom):

  col      id  tensor            width  step (after hook)
  0        10  x                 2304   mix_attn(+ctrl_qkv if pass>0)
  2304     11  xn                2304   norm_in
  4608     12  q                 3072   proj
  7680     13  k                 1024   proj
  8704     14  v                 1024   proj
  9728     15  r                 384    proj
  10112    19  gate              3072   proj
  13184    21  small             24     proj
  13208    22  q (prep)          3072   attn_prep
  16280    23  xn/k_act (f16)    1024   attn_prep
  17304    24  x/v_act (f16)     1024   attn_prep
  18328    25  r (prep)          384    attn_prep
  18712    16  ab                3072   attn (tile+post, incl. KV append)
  21784    17  ob                2304   oproj
  24088    27  cur               2304   post_attn
  26392    28  xn                2304   norm_ffn
  28696    29  small (router)    128    router
  28824    18  y                 2304   experts
  31128    20  cur               2304   post_ffn
  total 33432
"""
import struct, sys

RANGES = [
    (0,     2304, 10, "x          post mix_attn/ctrl_qkv"),
    (2304,  2304, 11, "xn         post norm_in"),
    (4608,  3072, 12, "q          post proj"),
    (7680,  1024, 13, "k          post proj"),
    (8704,  1024, 14, "v          post proj"),
    (9728,   384, 15, "r          post proj"),
    (10112, 3072, 19, "gate       post proj"),
    (13184,   24, 21, "small      post proj"),
    (13208, 3072, 22, "q          post attn_prep"),
    (16280, 1024, 23, "xn/k_act   post attn_prep (f16)"),
    (17304, 1024, 24, "x/v_act    post attn_prep (f16)"),
    (18328,  384, 25, "r          post attn_prep"),
    (18712, 3072, 16, "ab         post attn (tile+post)"),
    (21784, 2304, 17, "ob         post oproj"),
    (24088, 2304, 27, "cur        post post_attn"),
    (26392, 2304, 28, "xn         post norm_ffn"),
    (28696,  128, 29, "small      post router"),
    (28824, 2304, 18, "y          post experts"),
    (31128, 2304, 20, "cur        post post_ffn"),
]

def main():
    path = sys.argv[1]
    width = 33432
    if "--width" in sys.argv:
        width = int(sys.argv[sys.argv.index("--width") + 1])
    blob = open(path, "rb").read()
    n = len(blob) // 4
    print(f"file {path}: {len(blob)} B = {n} f32 (width {width}; rows {n // width})")
    vals = struct.unpack(f"<{n}f", blob[: n * 4])
    import math
    nan_rows = 0
    for r in range(n // width):
        row = vals[r * width : (r + 1) * width]
        row_nan = sum(1 for x in row if math.isnan(x))
        if row_nan:
            nan_rows += 1
        print(f"--- row {r}: {row_nan}/{len(row)} NaN")
        first_nan = next((i for i, x in enumerate(row) if math.isnan(x)), None)
        print(f"    first NaN col: {first_nan}")
        print(f"    {'col':>6} {'id':>3} {'w':>5} {'nan':>6} {'inf':>4} {'min':>10} {'max':>10}  tensor/step")
        for col, w, cid, name in RANGES:
            seg = row[col : col + w]
            nn = sum(1 for x in seg if math.isnan(x))
            ni = sum(1 for x in seg if math.isinf(x))
            fin = [x for x in seg if not (math.isnan(x) or math.isinf(x))]
            lo = f"{min(fin):.4g}" if fin else "-"
            hi = f"{max(fin):.4g}" if fin else "-"
            mark = "  <== FIRST NaN" if first_nan is not None and col <= first_nan < col + w and all(
                not any(math.isnan(v) for v in row[c2 : c2 + w2]) for c2, w2, _, _ in RANGES if c2 < col
            ) else ""
            print(f"    {col:>6} {cid:>3} {w:>5} {nn:>6} {ni:>4} {lo:>10} {hi:>10}  {name}{mark}")
    print(f"rows with NaN: {nan_rows}/{n // width}")

if __name__ == "__main__":
    main()
