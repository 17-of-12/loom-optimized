#!/usr/bin/env python3
"""gen_variant_n128.py -- derive the lane's variant kernel from the deployed one.

Target kernel: g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i (M=128, N=64, K=64, 36,864 B LDS,
32 v_wmma per K-loop iteration).  The variant doubles the N axis: M=128, N=128, K=64,
55,296 B LDS, 64 v_wmma per K-loop iteration.  PREDICTION.md and LDS-BUDGET.md in the parent
directory hold the arithmetic and the measurement; this file only applies the edit.

Changes, all mechanical and all auditable from the diff:

  1. %tn 64 -> 128 (the launch-config copy and the body copy) => %out_tiles 18 -> 9,
     %out_origin strides by 128, the y view becomes view<128x128xf16, %y_layout>.
  2. %w_bytes 9,216 -> 18,432 (one constant feeds both %w_stage and %w2_stage) and every
     view<64x72xf16> weight view becomes view<128x72xf16>.  %x_bytes and the x stage are
     untouched, which is why the N axis is the cheap axis to double.
  3. %w_per_row 4 -> 2 and %w_seg_width 16 -> 32: each thread now stages 32 values of weight
     row t/2 instead of 16 values of row t/4, so each gemm grows a second fp4 column group
     (dq{g}_1) in the prologue, in the loop body and in the next-iteration prefetch, plus two
     extra loop carriers.  4 dequant invocations per iteration instead of 2.
  4. %wave_cols 32 -> 64 (assume range 0..32 -> 0..64): each wave covers 64 columns.
  5. The wave_live mma body is regenerated from the template the deployed kernel itself uses:
     per k-step 2 lhs fragments (unchanged) x 4 rhs columns x 2 gemms = 16 v_wmma (was 8),
     64 per iteration (was 32), and 16 accumulators (was 8).
  6. The epilogue gains the c2/c3 blocks for both row blocks: 8 swiglu+store blocks (was 4).

The script refuses to write unless the regenerated templates reproduce the deployed text
verbatim (for k-step 0's header/first column block and for the %oc00 epilogue block), and it
recounts the class-1 ops (the ones the PREDICTION table predicts) before writing.
"""
import re, sys, os, collections

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'base-kernel.loom')
DST = os.path.join(HERE, 'variant-kernel.loom')
XV = 'view<128x72xf16'
YV_OLD, YV_NEW = 'view<128x64xf16, %y_layout>', 'view<128x128xf16, %y_layout>'

L = open(SRC).read().split('\n')


def lines_containing(sub, startswith=None):
    out = []
    for i, ln in enumerate(L):
        s = ln.strip()
        if sub in ln and (startswith is None or s.startswith(startswith)):
            out.append(i)
    return out


def setline(idx0, text):
    L[idx0] = '  ' + text if not L[idx0].startswith('      ') else '      ' + text


def expect0(idx0, text):
    if L[idx0].strip() != text:
        sys.exit(f'line {idx0+1}: expected {text!r}\n            got {L[idx0].strip()!r}')


# ------------------------------------------------------------------ anchors on the pristine file
E = {
    'tn_cfg':   (7,  '%tn = index.constant 64 : index'),
    'tn_body':  (31, '%tn = index.constant 64 : index'),
    'wave_cols': (61, '%wave_cols = index.constant 32 : index'),
    'wave_col': (63, '%wave_col = index.assume %wave_col_value [range(%wave_col_value, 0, 32)] : index'),
    'x_bytes':  (70, '%x_bytes = index.constant 18432 : offset'),
    'w_bytes':  (73, '%w_bytes = index.constant 9216 : offset'),
    'w_per_row': (96, '%w_per_row = index.constant 4 : index'),
    'w_seg_w':  (99, '%w_seg_width = index.constant 16 : index'),
    'y_view':   (457, '%y_view = buffer.view %y[%tile_offset] : buffer -> view<128x64xf16, %y_layout>'),
    'ret':      (563, 'kernel.return'),
}
for k, (i, t) in E.items():
    expect0(i, t)

# ------------------------------------------------------------------ 1. scalar constants
L[7] = '  %tn = index.constant 128 : index'
L[31] = '  %tn = index.constant 128 : index'
L[61] = '  %wave_cols = index.constant 64 : index'
L[63] = '  %wave_col = index.assume %wave_col_value [range(%wave_col_value, 0, 64)] : index'
L[73] = '  %w_bytes = index.constant 18432 : offset'
L[96] = '  %w_per_row = index.constant 2 : index'
L[99] = '  %w_seg_width = index.constant 32 : index'

# ------------------------------------------------------------------ 2. view types + comment
for i, ln in enumerate(L):
    if 'view<64x72xf16>' in ln:
        L[i] = ln.replace('view<64x72xf16>', XV + '>')
    if YV_OLD in ln:
        L[i] = ln.replace(YV_OLD, YV_NEW)
    if ln.strip().startswith('// A: thread t stages'):
        L[i] = ('  // A: thread t stages 32 values of row t/2. W: 32 values of row t/2 '
                '(two 16-value fp4 column groups per weight row).')

# ------------------------------------------------------------------ 3. fp4 dequant column groups
# (first_line0, last_line0, gemm, variant_marker) -- variant_marker ''=in-loop current value,
# 'p'=prologue prefetch, 'n'=in-loop prefetch of the next iteration.  The deployed kernel names
# every value of a column group with the stems `wc{g}_{j}_c{vm}` (the in-block column constant),
# `wc{g}_{j}_l{vm}` (the k index), `wcol_{g}_{j}{vm}` and `dq{g}_{j}{vm}` (+ its `_b0`,
# `_payload`, `_q_view`, ... derivatives), so renaming a group is four string replacements.
DQ_BLOCKS = [(114, 132, 0, 'p'), (133, 151, 1, 'p'),
             (160, 191, 0, ''), (192, 223, 1, ''),
             (229, 247, 0, 'n'), (248, 266, 1, 'n')]
for first, last, g, vm in DQ_BLOCKS:
    expect0(first, f'%wc{g}_0_c{vm} = index.constant 0 : index')
    if vm == '':
        tail = (f'vector.store %dq{g}_0, %{"w" if g == 0 else "w2"}_stage_view[%stage_row, '
                f'%wc{g}_0_l] : vector<16xf16>, {XV}>')
    else:
        tail = (f'%dq{g}_0{vm}_payload = vector.load %dq{g}_0{vm}_q_view[0] : '
                f'view<2xi32> -> vector<2xi32>')
    expect0(last, tail)


def dq_duplicate(first, last, g, vm):
    """text of column group j=1 for gemm g, derived from the deployed j=0 block: the same code,
    with the group-0 stems renamed to group 1 and the in-block column constant set to 16."""
    lines = L[first:last + 1]
    head = re.sub(r'index\.constant 0 : index\s*$', 'index.constant 16 : index', lines[0])
    head = head.replace(f'wc{g}_0_c{vm}', f'wc{g}_1_c{vm}')
    body = '\n'.join(lines[1:])
    for a, b in [(f'wc{g}_0_c{vm}', f'wc{g}_1_c{vm}'), (f'wc{g}_0_l{vm}', f'wc{g}_1_l{vm}'),
                 (f'wcol_{g}_0{vm}', f'wcol_{g}_1{vm}'), (f'dq{g}_0{vm}', f'dq{g}_1{vm}')]:
        body = body.replace(a, b)
    return [head] + body.split('\n')


# splice duplicates bottom-up so earlier indices stay valid
for first, last, g, vm in sorted(DQ_BLOCKS, key=lambda b: -b[0]):
    L[last + 1:last + 1] = dq_duplicate(first, last, g, vm)

# ------------------------------------------------------------------ 4. loop signature / yields
# line indices shift by 38 (two 19-line p-form blocks) once the duplicates are in; locate by text.
V8 = 'vector<8xf32>'
acc_new = [f'%o{g}r{r}c{c}' for g in (0, 1) for r in (0, 1) for c in range(4)]           # 16
acc_init = [f'%i{g}r{r}c{c}' for g in (0, 1) for r in (0, 1) for c in range(4)]
# the scf.for header spells every initial value as `<name> = <init> : <type>`
acc_init_decl = [f'%i{g}r{r}c{c} = %init : vector<8xf32>'
                 for g in (0, 1) for r in (0, 1) for c in range(4)]
dq_carriers = [v for g in (0, 1) for j in (0, 1) for v in
               (f'%cr_dq{g}_{j}_b0 = %dq{g}_{j}p_b0 : i8',
                f'%cr_dq{g}_{j}_payload = %dq{g}_{j}p_payload : vector<2xi32>')]
results = acc_new + [f'%unused_{i}' for i in range(9)]
forbidden = ', '.join([V8] * 16 + ['i8', 'vector<2xi32>', 'i8', 'vector<2xi32>',
                                   'i8', 'vector<2xi32>', 'i8', 'vector<2xi32>',
                                   'vector<32xf16>'])
forbidden_line = (', '.join(results) + ' = scf.for %step = [%c0 to %k_steps step %c1]('
                  + ', '.join(acc_init_decl + dq_carriers + ['%cr_x = %x_rawp : vector<32xf16>'])
                  + f') -> ({forbidden}) {{')
idx = [i for i, ln in enumerate(L) if ln.strip().startswith('%o0r0c0, %o0r0c1')]
assert len(idx) == 1, idx
L[idx[0]] = '  ' + forbidden_line

live_new = [f'%live_m{g}r{r}c{c}_3' for g in (0, 1) for r in (0, 1) for c in range(4)]
i = [k for k, ln in enumerate(L) if 'scf.if %wave_live -> (' in ln]
assert len(i) == 1, i
L[i[0]] = ('    ' + ', '.join(live_new) + ' = scf.if %wave_live -> ('
           + ', '.join([V8] * 16) + ') {')

# ------------------------------------------------------------------ 5. mma body (64 v_wmma)
def mma_step(k):
    out = [f'      %fk{k} = index.constant {16 * k} : index',
           f'      %l0_{k} = vector.fragment.load<lhs> %x_stage_view[%wave_row, %fk{k}] '
           f'shape [%c16, %c16] : {XV}> -> vector<16xf16>',
           f'      %l1_{k} = vector.fragment.load<lhs> %x_stage_view[%wave_row1, %fk{k}] '
           f'shape [%c16, %c16] : {XV}> -> vector<16xf16>']
    for g in (0, 1):
        wbuf = '%w_stage_view' if g == 0 else '%w2_stage_view'
        for c in range(4):
            prev = f'%m{g}r0c{c}_{k-1}' if k else f'%i{g}r0c{c}'
            prev1 = f'%m{g}r1c{c}_{k-1}' if k else f'%i{g}r1c{c}'
            out += [
                f'      %wr{g}{c}_{k}_c = index.constant {16 * c} : index',
                f'      %wr{g}{c}_{k}_b = index.add %wave_col, %wr{g}{c}_{k}_c : index',
                f'      %wr{g}{c}_{k} = index.add %wr{g}{c}_{k}_b, %lane_row : index',
                f'      %rv{g}{c}_{k} = vector.load {wbuf}[%wr{g}{c}_{k}, %fk{k}] : '
                f'{XV}> -> vector<16xf16>',
                f'      %rf{g}{c}_{k} = vector.fragment<rhs> %rv{g}{c}_{k} shape [%c16, %c16] '
                f': vector<16xf16>',
                f'      %m{g}r0c{c}_{k} = vector.mma %l0_{k}, %rf{g}{c}_{k}, {prev} : '
                f'vector<16xf16>, vector<16xf16>, vector<8xf32>',
                f'      %m{g}r1c{c}_{k} = vector.mma %l1_{k}, %rf{g}{c}_{k}, {prev1} : '
                f'vector<16xf16>, vector<16xf16>, vector<8xf32>',
            ]
    return out


ifb = [k for k, ln in enumerate(L) if 'scf.if %wave_live -> (' in ln][0]
mend = [k for k, ln in enumerate(L) if k > ifb and ln.strip() in ('} else {', '}')][0]
body_old = L[ifb + 1:mend]
probe = mma_step(0)
if probe[:3] != body_old[:3]:
    sys.exit('mma template header differs from deployed k-step 0:\n'
             + '\n'.join(body_old[:3]) + '\n vs \n' + '\n'.join(probe[:3]))
if probe[3:10] != body_old[3:10]:
    sys.exit('mma template (g=0,c=0,k=0) differs from deployed:\n'
             + '\n'.join(body_old[3:10]) + '\n vs \n' + '\n'.join(probe[3:10]))
# the deployed true-branch yield -- the last line of the body -- enumerates the eight k=3
# accumulators; the variant yields sixteen in the same (gemm, row, col) order.
dep_yield = ('      scf.yield '
             + ', '.join(f'%m{g}r{r}c{c}_3' for g in (0, 1) for r in (0, 1) for c in range(2))
             + ' : ' + ', '.join([V8] * 8))
if body_old[-1] != dep_yield:
    sys.exit('deployed wave_live true-branch yield differs:\n' + body_old[-1]
             + '\nvs\n' + dep_yield)
mma_new = [x for k in range(4) for x in mma_step(k)]
yield_new = ('      scf.yield '
             + ', '.join(f'%m{g}r{r}c{c}_3' for g in (0, 1) for r in (0, 1) for c in range(4))
             + ' : ' + ', '.join([V8] * 16))
L[ifb + 1:mend] = mma_new + [yield_new]

# the inner `else` of wave_live yields the 8 incoming accumulators -> 16
yld = ifb + 1 + len(mma_new) + 1
expect0(yld, '} else {')
L[yld + 1] = '      scf.yield ' + ', '.join(acc_init) + ' : ' + ', '.join([V8] * 16)

# the scf.for yield: 16 accumulators + the four dq carrier pairs + x_rawn
yfor = [k for k, ln in enumerate(L) if ln.strip().startswith('scf.yield %live_m0r0c0_3')][0]
dq_next = [v for g in (0, 1) for j in (0, 1) for v in
           (f'%dq{g}_{j}n_b0', f'%dq{g}_{j}n_payload')]
L[yfor] = ('    scf.yield ' + ', '.join(live_new + dq_next + ['%x_rawn']) + ' : '
           + forbidden)

# ------------------------------------------------------------------ 6. epilogue (8 result blocks)
def epi_block(r, c):
    row = '%wave_row' if r == 0 else '%wave_row1'
    p = f'%a{r}{c}'
    return [
        f'  %oc{r}{c}_c = index.constant {16 * c} : index',
        f'  %oc{r}{c} = index.add %wave_col, %oc{r}{c}_c : index',
        f'  %g{r}{c} = vector.mulf %o{0}r{r}c{c}, %inv{r} : vector<8xf32>',
        f'  %u{r}{c} = vector.mulf %o1r{r}c{c}, %inv{r} : vector<8xf32>',
        f'  %g{r}{c}s = vector.mulf %g{r}{c}, %gus_v : vector<8xf32>',
        f'  %u{r}{c}s = vector.mulf %u{r}{c}, %gus_v : vector<8xf32>',
        f'  {p}beta = vector.splatf 4.0 : vector<8xf32>',
        f'  {p}invb2 = vector.splatf 0.5 : vector<8xf32>',
        f'  {p}lb = vector.splatf 25.0 : vector<8xf32>',
        f'  {p}invlb2 = vector.splatf 0.08 : vector<8xf32>',
        f'  {p}two = vector.splatf 2.0 : vector<8xf32>',
        f'  {p}one = vector.splatf 1.0 : vector<8xf32>',
        f'  {p}g2 = vector.mulf %g{r}{c}s, {p}invb2 : vector<8xf32>',
        f'  {p}gs2 = vector.logisticf<afn> {p}g2 : vector<8xf32>',
        f'  {p}gt = vector.mulf {p}gs2, {p}two : vector<8xf32>',
        f'  {p}gtanh = vector.subf {p}gt, {p}one : vector<8xf32>',
        f'  {p}gb = vector.mulf {p}beta, {p}gtanh : vector<8xf32>',
        f'  {p}gsig = vector.logisticf<afn> %g{r}{c}s : vector<8xf32>',
        f'  {p}gact = vector.mulf {p}gb, {p}gsig : vector<8xf32>',
        f'  {p}u2 = vector.mulf %u{r}{c}s, {p}invlb2 : vector<8xf32>',
        f'  {p}us2 = vector.logisticf<afn> {p}u2 : vector<8xf32>',
        f'  {p}ut = vector.mulf {p}us2, {p}two : vector<8xf32>',
        f'  {p}utanh = vector.subf {p}ut, {p}one : vector<8xf32>',
        f'  {p}uact = vector.mulf {p}lb, {p}utanh : vector<8xf32>',
        f'  %v{r}{c} = vector.mulf {p}gact, {p}uact : vector<8xf32>',
        f'  vector.fragment.store<result> %v{r}{c}, %y_view[{row}, %oc{r}{c}] shape [%c16, %c16] '
        f': vector<8xf32>, {YV_NEW}',
    ]


yview = [k for k, ln in enumerate(L) if ln.strip().startswith('%y_view = buffer.view')][0]
first_block = yview + 1
if L[first_block:first_block + 26] != epi_block(0, 0):
    sys.exit('epilogue template does not reproduce the deployed %oc00 block:\n'
             + '\n'.join(L[first_block:first_block + 26])[:800] + '\nvs\n'
             + '\n'.join(epi_block(0, 0))[:800])
last_store = [k for k, ln in enumerate(L) if 'vector.fragment.store<result> %v11,' in ln][0]
L[first_block:last_store + 1] = [b for r in (0, 1) for c in range(4) for b in epi_block(r, c)]

# ------------------------------------------------------------------ write + census
txt = '\n'.join(L)
# LDS byte check: the staging views are the ground truth for the LDS figure LDS-BUDGET.md claims
# (base 18,432 x + 9,216 w + 9,216 w2 = 36,864; variant 18,432 x 3 = 55,296).
def staged_bytes(src):
    tot, per = 0, {}
    for name in ('x_stage_view', 'w_stage_view', 'w2_stage_view'):
        m = re.search(rf'%{name} = buffer\.view \S+\[.*?\] : buffer -> view<(\d+)x(\d+)xf16>',
                      src)
        if not m:
            sys.exit(f'no view definition for %{name}')
        per[name] = int(m.group(1)) * int(m.group(2)) * 2
        tot += per[name]
    return tot, per


var_bytes, var_per = staged_bytes(txt)
base_bytes, base_per = staged_bytes(open(SRC).read())
if (var_bytes, base_bytes) != (55296, 36864):
    sys.exit(f'LDS bytes: variant {var_bytes} {var_per}, base {base_bytes} {base_per}; '
             'want 55296 / 36864')

open(DST, 'w').write(txt)


def census(src):
    c = collections.Counter()
    c['kernel_lines'] = len(src.split('\n'))
    for pat, key in [(r'^\s*%l\d+_\d+ = vector\.fragment\.load<lhs>', 'lhs_fragment_load'),
                     (r'^\s*%rv\d\d_\d+ = vector\.load', 'rhs_vector_load'),
                     (r'= vector\.mma\b', 'vector_mma'),
                     (r'= vector\.fragment<rhs>', 'fragment_rhs'),
                     (r'= low\.invoke @g_nvfp4_deq16_low', 'deq16_low'),
                     (r'^\s*vector\.store\b', 'vector_store'),
                     (r'^\s*vector\.store \S+, %x_stage_view', 'store_x_stage'),
                     (r'^\s*vector\.store \S+, %w_stage_view', 'store_w_stage'),
                     (r'^\s*vector\.store \S+, %w2_stage_view', 'store_w2_stage'),
                     (r'^\s*vector\.fragment\.store<result>', 'fragment_store_result')]:
        c[key] = len(re.findall(pat, src, flags=re.M))
    return c


base_c, var_c = census(open(SRC).read()), census(txt)
# (label, base count predicted by PREDICTION.md, variant count predicted by PREDICTION.md).
# The base column is a regression check on this generator: if the generator's view of the
# deployed kernel disagrees with the measured baseline, the variant numbers mean nothing.
ROWS = [
    ('lhs fragment loads (LDS)', 'lhs_fragment_load', 8, 8),
    ('rhs vector<16xf16> loads (LDS)', 'rhs_vector_load', 16, 32),
    ('vector.mma (all in the K loop)', 'vector_mma', 32, 64),
    ('vector.fragment<rhs>', 'fragment_rhs', 16, 32),
    ('fp4 dequant invocations', 'deq16_low', 2, 4),
    ('vector.store sites (total)', 'vector_store', 4, 6),
    ('  ... into %x_stage_view', 'store_x_stage', 1, 1),
    ('  ... into %w_stage_view', 'store_w_stage', 1, 2),
    ('  ... into %w2_stage_view', 'store_w2_stage', 1, 2),
    ('result fragment stores (epilogue)', 'fragment_store_result', 4, 8),
]
print(f'{"op":34s} {"base":>6s} {"pred":>5s} | {"variant":>8s} {"pred":>5s}')
bad = 0
for name, key, pb, pv in ROWS:
    ok = (base_c[key] == pb and var_c[key] == pv)
    bad += not ok
    print(f'{name:34s} {base_c[key]:6d} {pb:5d} | {var_c[key]:8d} {pv:5d}  '
          f'{"ok" if ok else "MISMATCH"}')
if bad:
    os.unlink(DST)
    sys.exit(f'{bad} census mismatches -- variant removed')
print(f'\nwrote {DST} ({len(L)} lines; base {len(open(SRC).read().splitlines())} lines)')

# ------------------------------------------------- full-module splice (what loom-compile consumes)
# base-kernel.loom is one kernel extracted from work/base.loom (the shipped llm.loom), which holds
# the `low.func @g_nvfp4_deq16_low` etc. that the kernel references.  A standalone compile of the
# kernel text fails on the missing symbol, so the compilable artifact is base.loom with the kernel
# section swapped -- the same way compile/base.m128i.hsaco was produced.
FULL = os.path.join(HERE, 'base.loom')
FULL_OUT = os.path.join(HERE, 'variant.loom')
if os.path.exists(FULL):
    full_txt = open(FULL).read()
    src_txt = open(SRC).read()
    header = ('kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i") '
              '@g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i(%cnt_buf: buffer, %n: index) {')
    i = full_txt.index(header)
    j = full_txt.index('\nkernel.def ', i) + 1
    if full_txt[i:j] != src_txt:
        sys.exit(f'base.loom kernel section is not work/base-kernel.loom -- refusing to splice')
    out_txt = full_txt[:i] + txt.strip('\n') + '\n\n' + full_txt[j:]
    open(FULL_OUT, 'w').write(out_txt)
    print(f'wrote {FULL_OUT} ({len(out_txt.splitlines())} lines; base.loom '
          f'{len(full_txt.splitlines())} lines, kernel section replaced at offset {i})')

