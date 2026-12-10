#!/usr/bin/env python3
"""Row-64 padding variant: W 72 -> 64 (remove the +8 f16/row pad) for the two
line-64 kernels. Kernel-scoped line ranges; the padding columns (64-71) are never
accessed in either kernel (stores write cols 0-63 only; loads read fk..fk+15 with
fk in {0,16,32,48}).

gemm g_gemm_bf16_store_m128_n64  (llm.loom:779-1031):
  x_stage 18432 -> 16384, view 128x72 -> 128x64 (10 sites)
  w_stage  9216 ->  8192, view  64x72 ->  64x64 (10 sites)
gdn  g_moe_gdn_nvfp4_sc_f16o_k1152_m128i (llm.loom:3251-3709):
  x_stage 18432 -> 16384, w_stage 18432 -> 16384, view 128x72 -> 128x64 (29 sites)
"""
import hashlib, sys

SRC = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
OUT = "/home/austinsr/wt/gu2/tools/c2/apu-ggu-addr-20261210/work/row64/variant.llm"

lines = open(SRC).read().split("\n")
counts = {}
def sub(a, b, lo, hi):
    n = 0
    for i in range(lo - 1, hi):
        if a in lines[i]:
            lines[i] = lines[i].replace(a, b); n += 1
    return n

# gemm: lines 779-1031
counts["gemm.x_bytes"] = sub("index.constant 18432 : offset", "index.constant 16384 : offset", 779, 1031)
counts["gemm.w_bytes"] = sub("index.constant 9216 : offset", "index.constant 8192 : offset", 779, 1031)
counts["gemm.x_view"] = sub("view<128x72xf16>", "view<128x64xf16>", 779, 1031)
counts["gemm.w_view"] = sub("view<64x72xf16>", "view<64x64xf16>", 779, 1031)
# gdn: lines 3251-3709
counts["gdn.x_bytes"] = sub("index.constant 18432 : offset", "index.constant 16384 : offset", 3251, 3709)
counts["gdn.w_bytes"] = sub("index.constant 18432 : offset", "index.constant 16384 : offset", 3251, 3709)
counts["gdn.x_view"] = sub("view<128x72xf16>", "view<128x64xf16>", 3251, 3709)

open(OUT, "w").write("\n".join(lines))
h = hashlib.sha256(open(OUT, "rb").read()).hexdigest()
print("patch:", counts)
print("variant sha256:", h)
# sanity: no 72-wide views or old byte counts left in the two ranges
for lo, hi, name in ((779, 1031, "gemm"), (3251, 3709, "gdn")):
    body = "\n".join(lines[lo - 1:hi])
    assert "72xf16" not in body, f"72xf16 left in {name}"
    assert "18432" not in body and "9216" not in body, f"old bytes left in {name}"
print("sanity: no 72xf16 / old byte constants remain in either kernel range")
