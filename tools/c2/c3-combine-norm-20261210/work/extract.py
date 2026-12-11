#!/usr/bin/env python3
"""Extract combine + mix2-norm kernels from the APU program of record (verbatim)."""
import hashlib, sys

SRC = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
PIN = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
h = hashlib.sha256(open(SRC, "rb").read()).hexdigest()
if h != PIN:
    sys.exit(f"FAIL: program sha {h} != pin {PIN}")
lines = open(SRC).read().splitlines(keepends=True)

def grab(start, end, tag):
    body = lines[start-1:end]
    assert body[0].startswith("kernel.def export") or body[0].startswith("func.def"), (tag, body[0])
    assert body[-1].rstrip() == "}", (tag, body[-1])
    return "".join(body)

header = """// C3 SMOKE module: combine + following-norm kernels, VERBATIM from
// /home/user/projects/inkling/tmp/reproduce/apu/llm.loom (sha256 c8ab834b...).
// g_ink_moe_combine_sconv_span_add_c2304 (llm.loom:41561-41674) + helpers
// g_gdn_slots (716-737) / g_gdn_span (752-777); g_ink_mix2_norm_q8f (33503-34127).
target.decl @device
amdgpu.target<gfx11-generic> @rdna3
amdgpu.target<gfx12-generic> @rdna4

"""
parts = [header,
         grab(716, 736, "g_gdn_slots"), "\n",
         grab(752, 776, "g_gdn_span"), "\n",
         grab(41561, 41672, "combine"), "\n",
         grab(33503, 33764, "mix2_norm_q8f")]
out = "".join(parts)
open("work/combine_norm.loom", "w").write(out)
print(f"wrote work/combine_norm.loom ({len(out.splitlines())} lines)")
