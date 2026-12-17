#!/usr/bin/env bash
# W28-C build: link three packers into one binary and drive them from fairsim.cc.
#   ref  = work/packing_ref.c        (byte-exact copy of the pinned deployed packing.c)
#   prop = work/packing_proposed.c   (the proposed fix, patch/packing.c.patch)
#   bal  = work/packing_variant_b.c  (variant B: equal-share expansion, cursor kept)
# Symbols are renamed with -D so the three coexist in one binary.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
g++ -std=c++11 -O1 -Wall -Iinclude -Dloom_serve_pack_spans=ref_pack_spans \
    -c packing_ref.c        -o build/packing_ref.o
g++ -std=c++11 -O1 -Wall -Iinclude -Dloom_serve_pack_spans=prop_pack_spans \
    -c packing_proposed.c   -o build/packing_proposed.o
g++ -std=c++11 -O1 -Wall -Iinclude -Dloom_serve_pack_spans=bal_pack_spans \
    -c packing_variant_b.c  -o build/packing_variant_b.o
g++ -std=c++11 -O1 -Wall -Iinclude -c fairsim.cc -o build/fairsim.o
g++ build/packing_ref.o build/packing_proposed.o build/packing_variant_b.o build/fairsim.o \
    -o fairsim
echo "BUILD OK: work/fairsim"
