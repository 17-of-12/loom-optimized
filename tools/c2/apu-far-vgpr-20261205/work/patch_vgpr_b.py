#!/usr/bin/env python3
"""patch_vgpr_b.py -- candidate (b): convert-in-halves.

Splits each 8-element fp8 decode chain in the far kernel's %kt loop into two
4-element half-chains (2x view<4xf8E4M3> loads at +0/+4 bytes, 2x 4-element
vector.extf), carries the four vector<4xf16> halves across the loop, and
recombines them with vector.concat<0> at the loop head so the K-tile stores
and the V-tile interleave see byte-identical vectors.

The point: halve the live set of each decode chain (the 113-op
fp8_packed_bf16_decode_repair_zero_subnormal_nan plan emits per-element
decode ops; a 4-element chain keeps ~half the intermediates in flight), at
the cost of 2 extra loads per row and 2 concat ops at the head.

Semantics: same 8 bytes loaded per row (offsets +0/+4 of the same 8-byte
arena row), same per-element decode, same element order after concat.
Fail-closed: every site must match exactly once; anything else aborts.
"""
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "arm_f.llm"
DST = sys.argv[2] if len(sys.argv) > 2 else "arm_f_b.llm"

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

# --- name-collision guard (scoped to the far kernel def) --------------------
k0 = text.index('kernel.def export("g_ink_attention_flash2_far")')
k1 = text.index("kernel.def", k0 + 10)
region = text[k0:k1]
for nm in ("%c4_o", "%la0b_nxt", "%la1b_nxt", "%la0b_pro", "%la1b_pro",
           "%lv0a_nxt", "%lv0b_nxt", "%lv1a_nxt", "%lv1b_nxt",
           "%lv0a_pro", "%lv0b_pro", "%lv1a_pro", "%lv1b_pro",
           "%nr0a_8", "%nr0b_8", "%nr1a_8", "%nr1b_8",
           "%nr0a", "%nr0b", "%nr1a", "%nr1b",
           "%pr0a_8", "%pr0b_8", "%pr1a_8", "%pr1b_8",
           "%pr0a", "%pr0b", "%pr1a", "%pr1b",
           "%r0a", "%r0b", "%r1a", "%r1b",
           "%rk0", "%rk1"):
    if nm in region:
        print(f"FAIL [collision-guard]: {nm} already present in far kernel",
              file=sys.stderr)
        n_fail += 1
if n_fail:
    sys.exit(1)

# --- 1. prologue: split the two 8-element fp8 loads into halves -------------
sub_once(
    "    %lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>\n"
    "    %lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>\n"
    "    %pr0_8 = vector.load %lv0_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>\n"
    "    %pr0 = vector.extf %pr0_8 : vector<8xf8E4M3> to vector<8xf16>\n"
    "    %pr1_8 = vector.load %lv1_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>\n"
    "    %pr1 = vector.extf %pr1_8 : vector<8xf8E4M3> to vector<8xf16>\n",
    "    %c4_o = index.constant 4 : offset\n"
    "    %la0b_pro = index.add %la0_pro, %c4_o : offset\n"
    "    %la1b_pro = index.add %la1_pro, %c4_o : offset\n"
    "    %lv0a_pro = buffer.view %arena[%la0_pro] : buffer -> view<4xf8E4M3>\n"
    "    %lv0b_pro = buffer.view %arena[%la0b_pro] : buffer -> view<4xf8E4M3>\n"
    "    %lv1a_pro = buffer.view %arena[%la1_pro] : buffer -> view<4xf8E4M3>\n"
    "    %lv1b_pro = buffer.view %arena[%la1b_pro] : buffer -> view<4xf8E4M3>\n"
    "    %pr0a_8 = vector.load %lv0a_pro[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "    %pr0b_8 = vector.load %lv0b_pro[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "    %pr1a_8 = vector.load %lv1a_pro[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "    %pr1b_8 = vector.load %lv1b_pro[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "    %pr0a = vector.extf %pr0a_8 : vector<4xf8E4M3> to vector<4xf16>\n"
    "    %pr0b = vector.extf %pr0b_8 : vector<4xf8E4M3> to vector<4xf16>\n"
    "    %pr1a = vector.extf %pr1a_8 : vector<4xf8E4M3> to vector<4xf16>\n"
    "    %pr1b = vector.extf %pr1b_8 : vector<4xf8E4M3> to vector<4xf16>\n",
    "prologue-split",
)

# --- 2. loop header: carry four halves --------------------------------------
sub_once(
    "        %r0 = %pr0 : vector<8xf16>, %r1 = %pr1 : vector<8xf16>) -> "
    "(f32, f32, vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf16>, vector<8xf16>) {",
    "        %r0a = %pr0a : vector<4xf16>, %r0b = %pr0b : vector<4xf16>, "
    "%r1a = %pr1a : vector<4xf16>, %r1b = %pr1b : vector<4xf16>) -> "
    "(f32, f32, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<4xf16>, vector<4xf16>, vector<4xf16>, "
    "vector<4xf16>) {",
    "loop-header-iterargs",
)

# --- 3. loop-head result names + recombination ------------------------------
sub_once(
    "    %m_final, %l_final, %o0, %o1, %o2, %o3, %o4, %o5, %o6, %o7, "
    "%dr0, %dr1 = scf.for %kt = [%c0 to %nT step %c1](",
    "    %m_final, %l_final, %o0, %o1, %o2, %o3, %o4, %o5, %o6, %o7, "
    "%dr0a, %dr0b, %dr1a, %dr1b = scf.for %kt = [%c0 to %nT step %c1](",
    "loop-result-names",
)
sub_once(
    "      scf.if %is_k {\n"
    "        %wk_s_s1 = index.min %wave_all, %c7 : index\n",
    "      %r0 = vector.concat<0> %r0a, %r0b : vector<4xf16>, "
    "vector<4xf16> -> vector<8xf16>\n"
    "      %r1 = vector.concat<0> %r1a, %r1b : vector<4xf16>, "
    "vector<4xf16> -> vector<8xf16>\n"
    "      scf.if %is_k {\n"
    "        %wk_s_s1 = index.min %wave_all, %c7 : index\n",
    "head-recombine",
)

# --- 4. tail: four 4-element half-chains ------------------------------------
sub_once(
    "      %lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>\n"
    "      %lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>\n"
    "      %nr0_8 = vector.load %lv0_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>\n"
    "      %nr0 = vector.extf %nr0_8 : vector<8xf8E4M3> to vector<8xf16>\n"
    "      %nr1_8 = vector.load %lv1_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>\n"
    "      %nr1 = vector.extf %nr1_8 : vector<8xf8E4M3> to vector<8xf16>\n",
    "      %la0b_nxt = index.add %la0_nxt, %c4_o : offset\n"
    "      %la1b_nxt = index.add %la1_nxt, %c4_o : offset\n"
    "      %lv0a_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<4xf8E4M3>\n"
    "      %lv0b_nxt = buffer.view %arena[%la0b_nxt] : buffer -> view<4xf8E4M3>\n"
    "      %lv1a_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<4xf8E4M3>\n"
    "      %lv1b_nxt = buffer.view %arena[%la1b_nxt] : buffer -> view<4xf8E4M3>\n"
    "      %nr0a_8 = vector.load %lv0a_nxt[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "      %nr0b_8 = vector.load %lv0b_nxt[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "      %nr1a_8 = vector.load %lv1a_nxt[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "      %nr1b_8 = vector.load %lv1b_nxt[%c0] : view<4xf8E4M3> -> vector<4xf8E4M3>\n"
    "      %nr0a = vector.extf %nr0a_8 : vector<4xf8E4M3> to vector<4xf16>\n"
    "      %nr0b = vector.extf %nr0b_8 : vector<4xf8E4M3> to vector<4xf16>\n"
    "      %nr1a = vector.extf %nr1a_8 : vector<4xf8E4M3> to vector<4xf16>\n"
    "      %nr1b = vector.extf %nr1b_8 : vector<4xf8E4M3> to vector<4xf16>\n",
    "tail-split",
)

# --- 5. yield: four halves ----------------------------------------------------
sub_once(
    "%nr0, %nr1 : f32, f32, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf16>, vector<8xf16>",
    "%nr0a, %nr0b, %nr1a, %nr1b : f32, f32, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
    "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<4xf16>, "
    "vector<4xf16>, vector<4xf16>, vector<4xf16>",
    "tail-yield",
)

if n_fail:
    print(f"patch_vgpr_b: {n_fail} site(s) failed; no output written",
          file=sys.stderr)
    sys.exit(1)

with open(DST, "w") as fh:
    fh.write(text)
print(f"patch_vgpr_b: wrote {DST} ({len(text)} bytes)")