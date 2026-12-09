#!/usr/bin/env python3
"""patch_vgpr_a.py -- candidate (a): convert-later / carry-fp8.

The far kernel's %kt loop carries the next tile's two K/V rows as decoded
vector<8xf16> (%r0/%r1) across the whole loop body (8 VGPR: v64-v71), while
the fp8 decode chains (2 x 113 ops) sit at the loop tail, where the scheduler
spreads their ~20 temporaries across the QK/softmax/PV MMA window.

This patch carries the raw fp8 (vector<8xf8E4M3>, 2 VGPR per row = 4 total)
and moves the vector.extf to the point of use: inside the is_k / is_v branches
at the loop head, immediately before the vector.store that consumes it.

Fail-closed: every site must match exactly the expected text and count;
anything else aborts with a named error.
"""
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "arm_f.llm"
DST = sys.argv[2] if len(sys.argv) > 2 else "arm_f_a.llm"

with open(SRC) as fh:
    text = fh.read()

n_fail = 0

def sub_once(old, new, tag):
    global text, n_fail
    c = text.count(old)
    if c != 1:
        print(f"FAIL [{tag}]: expected 1 occurrence, found {c}", file=sys.stderr)
        n_fail += 1
        return
    text = text.replace(old, new)

# --- 1. prologue: drop the now-unused f16 copies of the first tile ---------
sub_once(
    "    %pr0 = vector.extf %pr0_8 : vector<8xf8E4M3> to vector<8xf16>\n",
    "",
    "prologue-extf-pr0",
)
sub_once(
    "    %pr1 = vector.extf %pr1_8 : vector<8xf8E4M3> to vector<8xf16>\n",
    "",
    "prologue-extf-pr1",
)

# --- 2. loop header: carry fp8, result types follow ------------------------
sub_once(
    "        %r0 = %pr0 : vector<8xf16>, %r1 = %pr1 : vector<8xf16>) -> "
    "(f32, f32, vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf16>, vector<8xf16>) {",
    "        %r0 = %pr0_8 : vector<8xf8E4M3>, %r1 = %pr1_8 : "
    "vector<8xf8E4M3>) -> (f32, f32, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf8E4M3>, vector<8xf8E4M3>) {",
    "loop-header-iterargs",
)

# --- 3. K branch: decode at point of use -----------------------------------
sub_once(
    "        vector.store %r0, %k_view[%kk_s1, %kd0_s1] : vector<8xf16>, "
    "view<32x136xf16>\n"
    "        vector.store %r1, %k_view[%kk_s1, %kd1_s1] : vector<8xf16>, "
    "view<32x136xf16>\n",
    "        %rk0f_s1 = vector.extf %r0 : vector<8xf8E4M3> to vector<8xf16>\n"
    "        %rk1f_s1 = vector.extf %r1 : vector<8xf8E4M3> to vector<8xf16>\n"
    "        vector.store %rk0f_s1, %k_view[%kk_s1, %kd0_s1] : "
    "vector<8xf16>, view<32x136xf16>\n"
    "        vector.store %rk1f_s1, %k_view[%kk_s1, %kd1_s1] : "
    "vector<8xf16>, view<32x136xf16>\n",
    "k-branch-decode",
)

# --- 4. V branch: decode at point of use -----------------------------------
sub_once(
    "        %vi_s1 = vector.interleave<0> %r0, %r1 : vector<8xf16>, "
    "vector<8xf16> -> vector<16xf16>\n",
    "        %rv0f_s1 = vector.extf %r0 : vector<8xf8E4M3> to vector<8xf16>\n"
    "        %rv1f_s1 = vector.extf %r1 : vector<8xf8E4M3> to vector<8xf16>\n"
    "        %vi_s1 = vector.interleave<0> %rv0f_s1, %rv1f_s1 : "
    "vector<8xf16>, vector<8xf16> -> vector<16xf16>\n",
    "v-branch-decode",
)

# --- 5. tail: drop the two extf, carry the fp8 -----------------------------
sub_once(
    "      %nr0 = vector.extf %nr0_8 : vector<8xf8E4M3> to vector<8xf16>\n",
    "",
    "tail-extf-nr0",
)
sub_once(
    "      %nr1 = vector.extf %nr1_8 : vector<8xf8E4M3> to vector<8xf16>\n",
    "",
    "tail-extf-nr1",
)

# --- 6. yield: fp8 types ----------------------------------------------------
sub_once(
    "%nr0, %nr1 : f32, f32, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf16>, vector<8xf16>",
    "%nr0_8, %nr1_8 : f32, f32, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf8E4M3>, vector<8xf8E4M3>",
    "tail-yield",
)

if n_fail:
    print(f"patch_vgpr_a: {n_fail} site(s) failed; no output written",
          file=sys.stderr)
    sys.exit(1)

with open(DST, "w") as fh:
    fh.write(text)
print(f"patch_vgpr_a: wrote {DST} ({len(text)} bytes)")