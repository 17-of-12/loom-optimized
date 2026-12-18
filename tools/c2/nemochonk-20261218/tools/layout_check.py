#!/usr/bin/env python3
"""Empirical layout check: dequant one MTP routed expert from shard 4
(MXFP4 packed U8 + UE8M0 scale) and one F32 qscale_weight block,
without loading whole tensors. Reads only the needed byte ranges."""
import json, struct, sys, collections

path = sys.argv[1] if len(sys.argv) > 1 else "consolidated-00004-of-00004.safetensors"
with open(path, "rb") as f:
    (hlen,) = struct.unpack("<Q", f.read(8))
    hdr = json.loads(f.read(hlen))
    data_base = 8 + hlen

E2M1 = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0,
        -0.0, -0.5, -1.0, -1.5, -2.0, -3.0, -4.0, -6.0]

def read_tensor(name):
    info = hdr[name]
    dt, shape, (a, b) = info["dtype"], info["shape"], info["data_offsets"]
    f = open(path, "rb")
    f.seek(data_base + a)
    raw = f.read(b - a)
    f.close()
    return dt, shape, raw

# --- 1. MXFP4 expert w1 ---
name = "mtp_layers.0.experts.103.w1.weight"
dt, shape, raw = read_tensor(name)
sname = "mtp_layers.0.experts.103.w1.weight_scale"
sdt, sshape, sraw = read_tensor(sname)
print(f"{name}: dtype={dt} shape={shape} bytes={len(raw)}")
print(f"{sname}: dtype={sdt} shape={sshape} bytes={len(sraw)}")
assert dt == "U8" and shape == [4096, 384]
assert sdt == "U8" and sshape == [4096, 24]
# unpack first row: 384 bytes -> 768 e2m1 values, 24 scale blocks of 32
row = raw[:384]
vals = []
for byte in row:
    vals.append(E2M1[byte & 0xF])        # low nibble = even element
    vals.append(E2M1[byte >> 4])         # high nibble = odd element
assert len(vals) == 768
scales_row = sraw[:24]
print("scale bytes row0:", list(scales_row))
print("scale as 2^(b-127):", [2.0 ** (b - 127) for b in scales_row])
# dequant row with per-block scales
deq = []
for blk in range(24):
    s = 2.0 ** (scales_row[blk] - 127)
    for v in vals[blk * 32:(blk + 1) * 32]:
        deq.append(v * s)
import statistics
print(f"dequant row0: n={len(deq)} min={min(deq):.4f} max={max(deq):.4f} "
      f"mean={statistics.mean(deq):.5f} stdev={statistics.pstdev(deq):.5f}")
print("first 16 dequant:", [round(x, 4) for x in deq[:16]])
# scale byte histogram across whole tensor
hist = collections.Counter(sraw)
print("scale byte histogram (top 10):", hist.most_common(10))
print("distinct scale bytes:", len(hist), "min:", min(hist), "max:", max(hist))

# --- 2. F32 qscale ue8m0 check (optional; tensor may live in another shard) ---
import math
if "mtp_linear.qscale_weight" in hdr:
    qname = "mtp_linear.qscale_weight"
    qdt, qshape, qraw = read_tensor(qname)
    print(f"\n{qname}: dtype={qdt} shape={qshape}")
    assert qdt == "F32" and qshape == [3072, 192]
    n = 4096
    floats = struct.unpack(f"<{n}f", qraw[:4 * n])
    pow2 = sum(1 for x in floats if x > 0 and math.log2(x) == round(math.log2(x)))
    print(f"sampled {n} qscale floats: all>0={all(x > 0 for x in floats)}, "
          f"power-of-2={pow2}/{n}, min={min(floats):.6g}, max={max(floats):.6g}")
    print("first 8:", floats[:8])
else:
    print("\nmtp_linear.qscale_weight not in this shard; skipped")
print("\nLAYOUT_CHECK_OK")
