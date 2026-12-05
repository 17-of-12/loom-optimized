#!/bin/bash
set -u
cd "$(dirname "$0")"
./compile.sh patched.llm patched \
  g_moe_ggu_nvfp4_fused_sc_k2304_m128i \
  g_moe_ggu_nvfp4_fused_sc_k2304_s64i \
  g_moe_bucket_pair128
./compile.sh ../../apu-prefill-gemm-20261203/work/ours.llm ours_cur \
  g_moe_ggu_nvfp4_fused_sc_k2304
echo DONE > compiles.done
