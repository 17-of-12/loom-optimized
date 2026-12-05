#!/bin/bash
set -u
cd "$(dirname "$0")"
for k in g_row_scale_f16_tiles g_ink_moe_dn_nvfp4_w1_k1152_r4 g_moe_bucket; do
  ./compile.sh patched.llm sib_patched "$k"
  ./compile.sh ../../apu-prefill-gemm-20261203/work/ours.llm sib_ours "$k"
done
echo SIBDONE > siblings.done
