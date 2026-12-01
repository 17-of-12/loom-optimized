#!/usr/bin/env python3
"""Fail-closed text patcher: rewrite the K READ path of the eight global-attention
reader kernels from e4m3 dequant (`vector.extf`) to int8 codes x f16 block scale
(`vector.sitofp` x `scalar.extf(f16->f32)` x `vector.mulf`), and switch their arena
offset arithmetic from 1024 B/position (g_kv_offset8) to 1088 B/position
(g_kv_offset8i).

Target program: the store-patched deploy (output of kvint8-spec-20261129/patch_store.py),
sha256 da937059900e94c7078ddfe42efefae9bb4e650e6c4297eb6e1fa17c0a74c7ba.
The pristine deploy sha256 is 113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224.

Arena layout consumed (produced by the patched store kernels, 1088 B/position):
    +0x000  1024 B  int8 codes, head-major:  [kh][lane][0..4)  (8 heads x 128 elems)
    +0x400    64 B  f16 scales:  [kh][block]  (8 heads x 4 blocks x 2 B, block=32 elems)
K dequant per element:  f32(code) * f32(scale), where block = element/32 = lane/8
(split kernels, lane in [0,32)) or st_dim/32 (flash2 kernels, st_dim in [0,112]
step 16).  V stays e4m3; its offset is k_off + pool*1088, so the V half moves with
the stride change automatically.

Kernels patched (8; SWA-ring readers/stores keep e4m3 + 1024 by construction):
  g_ink_attn_split                 (near+far 4-elem units)
  g_ink_attn_split_span            (near+far 4-elem units)
  g_ink_attn_split_span_l1         (near 4-elem, 4-way unroll, far 4-elem)
  g_ink_attention_flash2_ts2       (2 passes x 16-elem)
  g_ink_attention_flash2_ts2_rdna4 (2 passes x 16-elem)
  g_ink_attention_flash2_partial      (6 passes x 16-elem)
  g_ink_attention_flash2_partial_rdna4(6 passes x 16-elem)
  g16_ink_attn_split_listed        (1 x 4-elem)

Site census (verified against the store-patched deploy by grep):
  27  K-dequant extf lines   (7 four-elem units + 1 four-way block (4 lines)
                              + 16 sixteenelem passes)
  20  g_kv_offset8 call sites (1+1+1+2+2+6+6+1)
   8  %pos_bytes 1024->1088 constants
   8  kernel preambles (scale-lane/block index constants)
The kvint8-spec SPEC.md claim of "11 K-read sites" does not match this program;
the authoritative counts above are what this patcher enforces.

Each site is scoped to one kernel; the patcher refuses (exit 1) unless every site
hits its expected count.  New SSA names (%c1024o %c8k %c32k %kbl* %kso* %ksv*
%ks16* %ksf* %ksv4* %ksv16* %kx4* %kx16* %km16* %kq4*) were verified absent from
all eight kernels before use.

Usage:
    python3 patch_read.py INPUT.loom OUTPUT.loom   # refuses unless every site hits
    python3 patch_read.py --selftest               # fixture + negative cases
"""
import sys

STORE_SHA256 = "da937059900e94c7078ddfe42efefae9bb4e650e6c4297eb6e1fa17c0a74c7ba"

# ---------------------------------------------------------------- templates

def pos_bytes_old(ind):
    return " " * ind + "%pos_bytes = index.constant 1024 : offset"

def pos_bytes_1088(ind):
    return " " * ind + "%pos_bytes = index.constant 1088 : offset"

def preamble_split(ind):
    s = " " * ind
    return [
        s + "%c1024o = index.constant 1024 : offset",
        s + "%c8k = index.constant 8 : index",
        s + "%kbl_d = index.div %lane, %c8k : index",
        s + "%kbl = index.assume %kbl_d [range(%kbl_d, 0, 3)] : index",
    ]

def preamble_flash2(ind):
    s = " " * ind
    return [
        s + "%c32k = index.constant 32 : index",
        s + "%c1024o = index.constant 1024 : offset",
    ]

def unit_old(ind):
    s = " " * ind
    return [
        s + "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>",
        s + "%kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>",
        s + "%k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>",
    ]

def unit_new(ind):
    s = " " * ind
    return [
        s + "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>",
        s + "%kq4 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>",
        s + "%kso = index.add %ko, %c1024o : offset",
        s + "%ksv = buffer.view %arena[%kso] : buffer -> view<8x4xf16>",
        s + "%ks16 = view.load %ksv[%kh, %kbl] : view<8x4xf16> -> f16",
        s + "%ksf = scalar.extf %ks16 : f16 to f32",
        s + "%ksv4 = vector.splat %ksf : vector<4xf32>",
        s + "%kx4 = vector.sitofp %kq4 : vector<4xi8> to vector<4xf32>",
        s + "%k4 = vector.mulf %kx4, %ksv4 : vector<4xf32>",
    ]

def fourway_loads_old(ind):
    s = " " * ind
    out = []
    for i in range(4):
        out.append(s + f"%kc{i} = buffer.view %arena[%ko{i}] : buffer -> view<8x32x4xf8E4M3>")
        out.append(s + f"%kh8_{i} = vector.load %kc{i}[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>")
    return out

def fourway_loads_new(ind):
    s = " " * ind
    out = []
    for i in range(4):
        out.append(s + f"%kc{i} = buffer.view %arena[%ko{i}] : buffer -> view<8x32x4xi8>")
        out.append(s + f"%kq4_{i} = vector.load %kc{i}[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>")
    return out

def fourway_extf_old(ind):
    s = " " * ind
    return [s + f"%k4_{i} = vector.extf %kh8_{i} : vector<4xf8E4M3> to vector<4xf32>" for i in range(4)]

def fourway_extf_new(ind):
    s = " " * ind
    out = []
    for i in range(4):
        out += [
            s + f"%kso_{i} = index.add %ko{i}, %c1024o : offset",
            s + f"%ksv_{i} = buffer.view %arena[%kso_{i}] : buffer -> view<8x4xf16>",
            s + f"%ks16_{i} = view.load %ksv_{i}[%kh, %kbl] : view<8x4xf16> -> f16",
            s + f"%ksf_{i} = scalar.extf %ks16_{i} : f16 to f32",
            s + f"%ksv4_{i} = vector.splat %ksf_{i} : vector<4xf32>",
            s + f"%kx4_{i} = vector.sitofp %kq4_{i} : vector<4xi8> to vector<4xf32>",
            s + f"%k4_{i} = vector.mulf %kx4_{i}, %ksv4_{i} : vector<4xf32>",
        ]
    return out

def f2_view_old(ind, sfx):
    return " " * ind + f"%k_cache_{sfx} = buffer.view %arena[%k_off_{sfx}] : buffer -> view<8x128xf8E4M3>"

def f2_view_new(ind, sfx):
    return " " * ind + f"%k_cache_{sfx} = buffer.view %arena[%k_off_{sfx}] : buffer -> view<8x128xi8>"

def f2_load_old(ind, sfx, dim):
    return " " * ind + f"%kh8_{sfx} = vector.load %k_cache_{sfx}[%kv, %st_dim_{dim}] : view<8x128xf8E4M3> -> vector<16xf8E4M3>"

def f2_load_new(ind, sfx, dim):
    return " " * ind + f"%kh8_{sfx} = vector.load %k_cache_{sfx}[%kv, %st_dim_{dim}] : view<8x128xi8> -> vector<16xi8>"

def f2_extf_old(ind, sfx):
    return " " * ind + f"%kh_{sfx} = vector.extf %kh8_{sfx} : vector<16xf8E4M3> to vector<16xf16>"

def f2_extf_new(ind, sfx, dim):
    s = " " * ind
    return [
        s + f"%kbl_d_{sfx} = index.div %st_dim_{dim}, %c32k : index",
        s + f"%kbl_{sfx} = index.assume %kbl_d_{sfx} [range(%kbl_d_{sfx}, 0, 3)] : index",
        s + f"%kso_{sfx} = index.add %k_off_{sfx}, %c1024o : offset",
        s + f"%ksv_{sfx} = buffer.view %arena[%kso_{sfx}] : buffer -> view<8x4xf16>",
        s + f"%ks16_{sfx} = view.load %ksv_{sfx}[%kv, %kbl_{sfx}] : view<8x4xf16> -> f16",
        s + f"%ksf_{sfx} = scalar.extf %ks16_{sfx} : f16 to f32",
        s + f"%ksv16_{sfx} = vector.splat %ksf_{sfx} : vector<16xf32>",
        s + f"%kx16_{sfx} = vector.sitofp %kh8_{sfx} : vector<16xi8> to vector<16xf32>",
        s + f"%km16_{sfx} = vector.mulf %kx16_{sfx}, %ksv16_{sfx} : vector<16xf32>",
        s + f"%kh_{sfx} = vector.fptrunc %km16_{sfx} : vector<16xf32> to vector<16xf16>",
    ]

# ---------------------------------------------------------------- site tables

# (short, kernel def line, pos_bytes indent, n_offset_calls, k unit specs)
# k unit specs: list of ("unit", indent, count) | ("fourway", indent) |
#               ("f2", sfx, st_dim, indent)
SPLIT_KERNELS = [
    # short, def_line, pos_ind, calls, [(unit 14sp x2)]
    ("split",
     'kernel.def export("g_ink_attn_split") @g_ink_attn_split(%tokens: index) {',
     6, 1, [("unit", 14, 2)]),
    ("span",
     'kernel.def export("g_ink_attn_split_span") @g_ink_attn_split_span(%spans: index) {',
     4, 1, [("unit", 16, 2)]),
    ("span_l1",
     'kernel.def export("g_ink_attn_split_span_l1") @g_ink_attn_split_span_l1(%spans: index) {',
     4, 1, [("unit", 14, 1), ("unit", 16, 1), ("fourway", 16)]),
    ("listed",
     'kernel.def export("g16_ink_attn_split_listed") @g16_ink_attn_split_listed(%count_buffer: buffer) {',
     6, 1, [("unit", 8, 1)]),
]

FLASH2_KERNELS = [
    ("ts2",
     'kernel.def target(@rdna3) export("g_ink_attention_flash2_ts2") @g_ink_attention_flash2_ts2(%tokens: index) {',
     [("p0", "p0", 6), ("p1", "p1", 8)]),
    ("ts2_rdna4",
     'kernel.def target(@rdna4) export("g_ink_attention_flash2_ts2_rdna4") @g_ink_attention_flash2_ts2_rdna4(%tokens: index) {',
     [("p0", "p0", 6), ("p1", "p1", 8)]),
    ("partial",
     'kernel.def target(@rdna3) export("g_ink_attention_flash2_partial") @g_ink_attention_flash2_partial(%tokens: index) {',
     [("p0", "p0", 6), ("p1", "p1", 6), ("p2", "p2", 8),
      ("p0_pt", "p0", 6), ("p1_pt", "p1", 6), ("p2_pt", "p2", 8)]),
    ("partial_rdna4",
     'kernel.def target(@rdna4) export("g_ink_attention_flash2_partial_rdna4") @g_ink_attention_flash2_partial_rdna4(%tokens: index) {',
     [("p0", "p0", 6), ("p1", "p1", 6), ("p2", "p2", 8),
      ("p0_pt", "p0", 6), ("p1_pt", "p1", 6), ("p2_pt", "p2", 8)]),
]

class PatchError(Exception):
    def __init__(self, name, detail):
        super().__init__(f"{name}: {detail}")
        self.name = name
        self.detail = detail

def kernel_slice(lines, def_line):
    try:
        start = lines.index(def_line)
    except ValueError:
        raise PatchError("KERNEL_NOT_FOUND", def_line[:60])
    for end in range(start + 1, len(lines)):
        if lines[end].startswith("kernel.def "):
            return start, end
    return start, len(lines)

def count_blocks(sl, block):
    n, i, L = 0, 0, len(block)
    while i <= len(sl) - L:
        if sl[i:i + L] == block:
            n += 1
            i += L
        else:
            i += 1
    return n

def replace_block(sl, block, repl):
    i = 0
    while i <= len(sl) - len(block):
        if sl[i:i + len(block)] == block:
            sl[i:i + len(block)] = repl
            i += len(repl)
        else:
            i += 1

def patch_split_kernel(text, short, def_line, pos_ind, n_calls, units):
    lines = text.split("\n")
    start, end = kernel_slice(lines, def_line)
    sl = lines[start:end]
    hits = []
    # 1. pos_bytes -> 1088 + preamble
    pb_old = pos_bytes_old(pos_ind)
    n = sum(1 for l in sl if l == pb_old)
    if n != 1:
        raise PatchError("SITE_COUNT_MISMATCH",
                         f"{short}.pos_bytes: expected 1, got {n}")
    for i, l in enumerate(sl):
        if l == pb_old:
            sl[i:i + 1] = [pos_bytes_1088(pos_ind)] + preamble_split(pos_ind)
            break
    hits.append((f"{short}.pos_bytes+preamble", 1))
    # 2. offset calls
    n = sum(1 for l in sl if "func.call @g_kv_offset8(" in l)
    if n != n_calls:
        raise PatchError("SITE_COUNT_MISMATCH",
                         f"{short}.offset_calls: expected {n_calls}, got {n}")
    for i, l in enumerate(sl):
        if "func.call @g_kv_offset8(" in l:
            sl[i] = l.replace("func.call @g_kv_offset8(", "func.call @g_kv_offset8i(")
    hits.append((f"{short}.offset_calls", n_calls))
    # 3. K units
    for spec in units:
        if spec[0] == "unit":
            _, ind, cnt = spec
            old, new = unit_old(ind), unit_new(ind)
            n = count_blocks(sl, old)
            if n != cnt:
                raise PatchError("SITE_COUNT_MISMATCH",
                                 f"{short}.unit_{ind}: expected {cnt}, got {n}")
            replace_block(sl, old, new)
            hits.append((f"{short}.unit_{ind}", cnt))
        else:  # fourway
            _, ind = spec
            lo, ln = fourway_loads_old(ind), fourway_loads_new(ind)
            if count_blocks(sl, lo) != 1:
                raise PatchError("SITE_COUNT_MISMATCH", f"{short}.fourway_loads: expected 1")
            replace_block(sl, lo, ln)
            hits.append((f"{short}.fourway_loads", 1))
            eo, en = fourway_extf_old(ind), fourway_extf_new(ind)
            if count_blocks(sl, eo) != 1:
                raise PatchError("SITE_COUNT_MISMATCH", f"{short}.fourway_extf: expected 1")
            replace_block(sl, eo, en)
            hits.append((f"{short}.fourway_extf", 1))
    lines[start:end] = sl
    return "\n".join(lines), hits

def patch_flash2_kernel(text, short, def_line, passes):
    lines = text.split("\n")
    start, end = kernel_slice(lines, def_line)
    sl = lines[start:end]
    hits = []
    pb_old = pos_bytes_old(2)
    n = sum(1 for l in sl if l == pb_old)
    if n != 1:
        raise PatchError("SITE_COUNT_MISMATCH", f"{short}.pos_bytes: expected 1, got {n}")
    for i, l in enumerate(sl):
        if l == pb_old:
            sl[i:i + 1] = [pos_bytes_1088(2)] + preamble_flash2(2)
            break
    hits.append((f"{short}.pos_bytes+preamble", 1))
    n = sum(1 for l in sl if "func.call @g_kv_offset8(" in l)
    if n != len(passes):
        raise PatchError("SITE_COUNT_MISMATCH",
                         f"{short}.offset_calls: expected {len(passes)}, got {n}")
    for i, l in enumerate(sl):
        if "func.call @g_kv_offset8(" in l:
            sl[i] = l.replace("func.call @g_kv_offset8(", "func.call @g_kv_offset8i(")
    hits.append((f"{short}.offset_calls", len(passes)))
    for sfx, dim, ind in passes:
        for kind, old_fn, new_fn in (("view", f2_view_old, f2_view_new),
                                     ("load", f2_load_old, f2_load_new)):
            old = old_fn(ind, sfx, dim) if kind == "load" else old_fn(ind, sfx)
            new = new_fn(ind, sfx, dim) if kind == "load" else new_fn(ind, sfx)
            n = sum(1 for l in sl if l == old)
            if n != 1:
                raise PatchError("SITE_COUNT_MISMATCH",
                                 f"{short}.{sfx}.{kind}: expected 1, got {n}")
            for i, l in enumerate(sl):
                if l == old:
                    sl[i] = new
                    break
            hits.append((f"{short}.{sfx}.{kind}", 1))
        old = f2_extf_old(ind, sfx)
        new = f2_extf_new(ind, sfx, dim)
        n = sum(1 for l in sl if l == old)
        if n != 1:
            raise PatchError("SITE_COUNT_MISMATCH", f"{short}.{sfx}.extf: expected 1, got {n}")
        for i, l in enumerate(sl):
            if l == old:
                sl[i:i + 1] = new
                break
        hits.append((f"{short}.{sfx}.extf->10", 1))
    lines[start:end] = sl
    return "\n".join(lines), hits

def check_input(text):
    if "func.def inline @g_kv_offset8i(" not in text:
        raise PatchError("BAD_INPUT", "g_kv_offset8i missing: input is not the store-patched deploy")
    if text.count("func.def inline @g_kv_offset8i(") != 1:
        raise PatchError("BAD_INPUT", "g_kv_offset8i defined more than once")
    if "%pos_bytes = index.constant 1088 : offset" not in text:
        raise PatchError("BAD_INPUT", "store kernels still at 1024: input is not the store-patched deploy")

def patch(text):
    """Apply all read sites. Returns (new_text, hits)."""
    check_input(text)
    out = text
    hits = []
    for short, def_line, pos_ind, n_calls, units in SPLIT_KERNELS:
        out, h = patch_split_kernel(out, short, def_line, pos_ind, n_calls, units)
        hits += h
    for short, def_line, passes in FLASH2_KERNELS:
        out, h = patch_flash2_kernel(out, short, def_line, passes)
        hits += h
    # post-conditions: no e4m3 K reads left in the eight kernels
    lines = out.split("\n")
    for short, def_line, *_ in [ (s, d, None, None, None) for s, d, *_ in SPLIT_KERNELS ] + [(s, d, None) for s, d, *_ in FLASH2_KERNELS]:
        a, b = kernel_slice(lines, def_line)
        body = lines[a:b]
        for l in body:
            if "vector.extf %kh8" in l or "vector.extf %kh_p" in l or "vector.extf %kh_" in l:
                raise PatchError("LEFTOVER_K_DEQUANT", f"{short}: {l.strip()[:70]}")
        for l in body:
            if "func.call @g_kv_offset8(" in l:
                raise PatchError("LEFTOVER_OFFSET8", f"{short}: {l.strip()[:70]}")
    return out, hits

# ---------------------------------------------------------------- selftest

FIXTURE = """target.decl @device
func.def inline @g_kv_offset8i(%origins: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) -> (offset) {
  func.return %zero : offset
}
kernel.def export("g_ink_attn_split") @g_ink_attn_split(%tokens: index) {
  %lane = index.constant 0 : index
  %c0 = index.constant 0 : index
  %kh = index.constant 0 : index
  %ko = index.constant 0 : offset
  %arena = buffer.cast %b : buffer, buffer
      %pos_bytes = index.constant 1024 : offset
  %ko_base = func.call @g_kv_offset8(%o, %r, %p, %b, %k, %p2) : (buffer, index, index, index, index, index) -> (offset)
              %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
              %kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
              %k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>
              %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
              %kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
              %k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>
}
"""

def selftest():
    # 1. split kernel sites hit on the fixture
    ok = True
    t, hits = patch_split_kernel(FIXTURE, "split",
        'kernel.def export("g_ink_attn_split") @g_ink_attn_split(%tokens: index) {',
        6, 1, [("unit", 14, 2)])
    assert "view<8x32x4xi8>" in t and t.count("%kx4 = vector.sitofp %kq4") == 2
    assert "@g_kv_offset8i(" in t and "index.constant 1088 : offset" in t
    print("selftest 1: split fixture sites hit + replaced  ok")
    # 2. wrong unit count refuses
    try:
        patch_split_kernel(FIXTURE, "split",
            'kernel.def export("g_ink_attn_split") @g_ink_attn_split(%tokens: index) {',
            6, 1, [("unit", 14, 3)])
        print("selftest 2: FAIL (expected SITE_COUNT_MISMATCH)"); ok = False
    except PatchError as e:
        assert e.name == "SITE_COUNT_MISMATCH"
        print("selftest 2: count mismatch refuses  ok")
    # 3. non-store-patched input refuses
    try:
        patch(FIXTURE.replace("func.def inline @g_kv_offset8i(", "func.def inline @g_kv_offset8("))
        print("selftest 3: FAIL (expected BAD_INPUT)"); ok = False
    except PatchError as e:
        assert e.name == "BAD_INPUT"
        print("selftest 3: unpatched-store input refuses  ok")
    # 4. leftover check: a kernel that missed an extf refuses
    bad = FIXTURE.replace(
        "              %k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>\n",
        "", 1)
    try:
        patch_split_kernel(bad, "split",
            'kernel.def export("g_ink_attn_split") @g_ink_attn_split(%tokens: index) {',
            6, 1, [("unit", 14, 2)])
        print("selftest 4: FAIL (expected SITE_COUNT_MISMATCH)"); ok = False
    except PatchError as e:
        assert e.name == "SITE_COUNT_MISMATCH"
        print("selftest 4: missing second unit refuses  ok")
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1

def main():
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    src, dst = sys.argv[1], sys.argv[2]
    text = open(src).read()
    import hashlib
    sha = hashlib.sha256(text.encode()).hexdigest()
    if sha != STORE_SHA256:
        print(f"input sha256 {sha}\nexpected       {STORE_SHA256}\n"
              f"(feed this the store-patched deploy, output of patch_store.py)",
              file=sys.stderr)
        sys.exit(1)
    out, hits = patch(text)
    open(dst, "w").write(out)
    for name, n in hits:
        print(f"  {name}: {n}")
    print(f"patched {len(hits)} sites -> {dst}")
    print(f"output sha256 {hashlib.sha256(out.encode()).hexdigest()}")

if __name__ == "__main__":
    main()
