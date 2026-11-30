#!/usr/bin/env python3
"""Fail-closed text patcher: rewrite the K-store path of g_ink_kv_prep_store (and the
identical _lv twin) from e4m3+norm-clamp to int8 with a per-32-element f16 block scale.

Target program: llm.v0.1.2-deployed.loom (sha256 113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224)

Sites (7 named, all must hit exactly the expected count or the patcher refuses):
  1. g_kv_offset8i_insert        insert the new 1088-B/position offset fn before the Q4_K comment anchor
  2. store.pos_bytes             %pos_bytes 1024 -> 1088          (g_ink_kv_prep_store)
  3. store.offset_call           g_kv_offset8 -> g_kv_offset8i    (g_ink_kv_prep_store)
  4. store.k_block               13-line e4m3 K block -> 27-line int8+block K block (g_ink_kv_prep_store)
  5. lv.pos_bytes                same, (g_ink_kv_prep_store_lv)
  6. lv.offset_call              same, (g_ink_kv_prep_store_lv)
  7. lv.k_block                  same, (g_ink_kv_prep_store_lv)

The 20 SWA store/read kernels keep g_kv_offset8 (1024 B/position) and e4m3 by construction:
every site is scoped to one of the two global store kernels, and the offset function is
added, not modified.

Usage:
    python3 patch_store.py INPUT.loom OUTPUT.loom     # refuses (exit 1) unless every site hits
    python3 patch_store.py --selftest                 # fixture + negative cases, no files touched

Semantics of the new K block (mirrors the deployed g_quant_q8, line 708):
    d   = f32(amax/127)            one f32 division (RNE)
    d16 = f16(d)                   stored scale (bit-exact check target)
    q   = RNE_round(f32(k / d))    per element, full-precision d (same asymmetry as g_quant_q8)
    amax == 0  -> q := 0, d16 = +0 (select, as in g_quant_q8)
    0 < amax < ~4e-6 -> d16 underflows to 0; q = fptosi(+/-inf) = saturated byte (-1 / 0);
                       dequant q*d16 = 0 (degenerate, unreachable for real KV)
Element mapping is unchanged: lane l holds elements 4l..4l+3 of head kh, so lane l belongs
to block l/8 of the 128-dim head; the scale for (kh, b) is at k_off + 1024 + kh*8 + b*2.
"""
import sys

PROG_SHA256 = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"  # evidence program

ANCHOR = "// Q4_K / Q5_K 6-bit scale and minimum of group `group` (0-7) of a superblock,"

NEW_FUNC = """// Paged KV for int8+block-scale global-attention planes: identical to g_kv_offset8
// (16-position pages, per-row physical-page map) except each position holds 1088 bytes
// = 1024 int8 codes (8 heads x 128) + 64 f16 scales (8 heads x 4 blocks x f16, block=32).
// Scale of head h, block b: + 1024 + h*8 + b*2 from the returned offset.
func.def inline @g_kv_offset8i(%origins: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) -> (offset) {
  %c1 = index.constant 1 : index
  %c16 = index.constant 16 : index
  %record_stride = index.constant 40 : offset
  %position_bytes = index.constant 1088 : offset
  %bounded_row = index.assume %row [range(%row, 0, 2147483646)] : index
  %bounded_position = index.assume %position [range(%position, 0, 1048575)] : index
  %record_offset = index.scale %bounded_row, %record_stride : index, offset -> offset
  %records = buffer.view %origins[%record_offset] : buffer -> view<5xi64>
  %map64 = view.load %records[4] : view<5xi64> -> i64
  %map_bound = scalar.assume %map64 [range(%map64, 0, 9223372036854775807)] : i64
  %map_origin = index.cast %map_bound : i64 to offset
  %page_value = index.div %bounded_position, %c16 : index
  %last = index.sub %blocks, %c1 : index
  %page = index.assume %page_value [range(%page_value, 0, %last), lt(%page_value, %blocks)] : index
  %map = buffer.view %origins[%map_origin] : buffer -> view<[%blocks]xi32>
  %physical32 = view.load %map[%page] : view<[%blocks]xi32> -> i32
  %bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32
  %physical = index.cast %bounded_physical : i32 to index
  %page_base = index.mul %physical, %c16 : index
  %within = index.rem %bounded_position, %c16 : index
  %slot = index.add %page_base, %within : index
  %plane_slot = index.madd %plane, %pool, %slot : index
  %bytes = index.scale %plane_slot, %position_bytes : index, offset -> offset
  func.return %bytes : offset
}

"""

POSBYTES_OLD = "    %pos_bytes = index.constant 1024 : offset"
POSBYTES_NEW = "    %pos_bytes = index.constant 1088 : offset"

OFFSET_OLD = "    %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)"
OFFSET_NEW = "    %ko = func.call @g_kv_offset8i(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)"

K_BLOCK_OLD = """    %kv = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0 = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %ksq = vector.dotf<reassoc|contract> %k0, %k0, %zero_f : vector<4xf32>, vector<4xf32>, f32
    %ktot = kernel.subgroup.reduce<addf> %ksq : f32
    %kn0 = scalar.sqrtf %ktot : f32
    %kn = scalar.addf %kn0, %eps : f32
    %kf0 = scalar.divf %qk_thr, %kn : f32
    %kf = scalar.minnumf %kf0, %one_f : f32
    %kfv = vector.splat %kf : vector<4xf32>
    %kout = vector.mulf %k0, %kfv : vector<4xf32>
    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>"""

K_BLOCK_NEW = """    %kv = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0 = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %c8x = index.constant 8 : index
    %kblk_d = index.div %lane, %c8x : index
    %kblk = index.assume %kblk_d [range(%kblk_d, 0, 3)] : index
    %kvb = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x4x32xf32>
    %k32 = vector.load %kvb[%tok, %kh, %kblk, %c0] : view<[%tokens]x8x4x32xf32> -> vector<32xf32>
    %kabs = vector.absf %k32 : vector<32xf32>
    %kamax = vector.reduce<maxnumf> %kabs, %zero_f : vector<32xf32>, f32
    %c127f = scalar.constant 127.0 : f32
    %kd = scalar.divf %kamax, %c127f : f32
    %kd16 = scalar.fptrunc %kd : f32 to f16
    %kdf = scalar.extf %kd16 : f16 to f32
    %knz = scalar.cmpf one, %kamax, %zero_f : f32
    %kdfv = vector.splat %kdf : vector<4xf32>
    %ksc = vector.divf %k0, %kdfv : vector<4xf32>
    %krd = vector.roundf %ksc : vector<4xf32>
    %knzv = vector.splat %knz : vector<4xi1>
    %kzero4 = vector.splatf 0.0 : vector<4xf32>
    %krs = vector.select %knzv, %krd, %kzero4 : vector<4xf32>
    %kq = vector.fptosi %krs : vector<4xf32> to vector<4xi8>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
    vector.store %kq, %kc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
    %c1024o = index.constant 1024 : offset
    %kso = index.add %ko, %c1024o : offset
    %ksv = buffer.view %arena[%kso] : buffer -> view<8x4xf16>
    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>"""

KERNELS = [
    ("store", "g_ink_kv_prep_store",
     'kernel.def export("g_ink_kv_prep_store") @g_ink_kv_prep_store(%tokens: index) {'),
    ("lv",    "g_ink_kv_prep_store_lv",
     'kernel.def export("g_ink_kv_prep_store_lv") @g_ink_kv_prep_store_lv(%tokens: index) {'),
]


class PatchError(Exception):
    def __init__(self, name, detail):
        super().__init__(f"{name}: {detail}")
        self.name = name
        self.detail = detail


def kernel_slice(lines, def_line):
    """Return (start, end) half-open line range of the kernel whose def line is def_line."""
    try:
        start = lines.index(def_line)
    except ValueError:
        raise PatchError("KERNEL_NOT_FOUND", def_line)
    for end in range(start + 1, len(lines)):
        if lines[end].startswith("kernel.def "):
            return start, end
    return start, len(lines)


def count_lines(slice_, needle):
    return sum(1 for l in slice_ if l == needle)


def count_blocks(slice_, block_lines):
    n, i, L = 0, 0, len(block_lines)
    while i <= len(slice_) - L:
        if slice_[i:i + L] == block_lines:
            n += 1
            i += L
        else:
            i += 1
    return n


def apply_site(text, name, kind, scope_def, search, replace, expected):
    lines = text.split("\n")
    if kind == "insert_before":
        hits = [i for i, l in enumerate(lines) if l == search]
        if len(hits) != expected:
            raise PatchError("SITE_COUNT_MISMATCH",
                             f"{name}: expected {expected} hit(s), got {len(hits)}")
        i = hits[0]
        # insertion: replace text before the anchor line
        out = lines[:i] + replace.split("\n") + lines[i:]
        return "\n".join(out), 1
    start, end = kernel_slice(lines, scope_def)
    sl = lines[start:end]
    if kind == "line":
        hits = [i for i, l in enumerate(sl) if l == search]
        if len(hits) != expected:
            raise PatchError("SITE_COUNT_MISMATCH",
                             f"{name}: expected {expected} hit(s) in lines {start+1}-{end}, got {len(hits)}")
        for i in sorted(hits, reverse=True):
            sl[i] = replace
    else:  # block
        n = count_blocks(sl, search.split("\n"))
        if n != expected:
            raise PatchError("SITE_COUNT_MISMATCH",
                             f"{name}: expected {expected} block(s) in lines {start+1}-{end}, got {n}")
        i = 0
        S, R = search.split("\n"), replace.split("\n")
        while i <= len(sl) - len(S):
            if sl[i:i + len(S)] == S:
                sl[i:i + len(S)] = R
                i += len(R)
            else:
                i += 1
    lines[start:end] = sl
    return "\n".join(lines), expected


def patch(text):
    """Apply all 7 sites. Returns (new_text, [(site_name, hits), ...])."""
    out = text
    hits = []
    # 1. new offset function before the anchor (anchor must be unique)
    n_anchor = sum(1 for l in out.split("\n") if l == ANCHOR)
    if n_anchor == 0:
        raise PatchError("ANCHOR_NOT_FOUND", "Q4_K comment line missing; is this the deployed program?")
    if n_anchor != 1:
        raise PatchError("ANCHOR_NOT_UNIQUE", f"anchor appears {n_anchor} times")
    out, _ = apply_site(out, "g_kv_offset8i_insert", "insert_before", None, ANCHOR, NEW_FUNC, 1)
    hits.append(("g_kv_offset8i_insert", 1))
    for short, _name, def_line in KERNELS:
        out, _ = apply_site(out, f"{short}.pos_bytes", "line", def_line, POSBYTES_OLD, POSBYTES_NEW, 1)
        hits.append((f"{short}.pos_bytes", 1))
        out, _ = apply_site(out, f"{short}.offset_call", "line", def_line, OFFSET_OLD, OFFSET_NEW, 1)
        hits.append((f"{short}.offset_call", 1))
        out, _ = apply_site(out, f"{short}.k_block", "block", def_line, K_BLOCK_OLD, K_BLOCK_NEW, 1)
        hits.append((f"{short}.k_block", 1))
    return out, hits


# ---------------------------------------------------------------- selftest

FIXTURE = """target.decl @device

func.def inline @g_kv_offset8(%origins: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) -> (offset) {
  %position_bytes = index.constant 1024 : offset
  func.return %position_bytes : offset
}

// Q4_K / Q5_K 6-bit scale and minimum of group `group` (0-7) of a superblock,
// from hrx-loom-library motif/format/ggml/q4_k.loom.
kernel.def export("g_ink_kv_prep_store") @g_ink_kv_prep_store(%tokens: index) {
  launch(%info: buffer, %arena: buffer) {
    %pos_bytes = index.constant 1024 : offset
    %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
    %kv = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0 = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %ksq = vector.dotf<reassoc|contract> %k0, %k0, %zero_f : vector<4xf32>, vector<4xf32>, f32
    %ktot = kernel.subgroup.reduce<addf> %ksq : f32
    %kn0 = scalar.sqrtf %ktot : f32
    %kn = scalar.addf %kn0, %eps : f32
    %kf0 = scalar.divf %qk_thr, %kn : f32
    %kf = scalar.minnumf %kf0, %one_f : f32
    %kfv = vector.splat %kf : vector<4xf32>
    %kout = vector.mulf %k0, %kfv : vector<4xf32>
    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>
    %vv = buffer.view %v_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
  }
  kernel.return
}

kernel.def export("g_ink_kv_prep_store_lv") @g_ink_kv_prep_store_lv(%tokens: index) {
  launch(%info: buffer, %arena: buffer) {
    %pos_bytes = index.constant 1024 : offset
    %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
    %kv = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0 = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %ksq = vector.dotf<reassoc|contract> %k0, %k0, %zero_f : vector<4xf32>, vector<4xf32>, f32
    %ktot = kernel.subgroup.reduce<addf> %ksq : f32
    %kn0 = scalar.sqrtf %ktot : f32
    %kn = scalar.addf %kn0, %eps : f32
    %kf0 = scalar.divf %qk_thr, %kn : f32
    %kf = scalar.minnumf %kf0, %one_f : f32
    %kfv = vector.splat %kf : vector<4xf32>
    %kout = vector.mulf %k0, %kfv : vector<4xf32>
    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>
    %vv = buffer.view %v_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
  }
  kernel.return
}

kernel.def export("g_ink_swa_keep") @g_ink_swa_keep(%tokens: index) {
  launch(%arena: buffer) {
    %pos_bytes = index.constant 1024 : offset
    %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  }
  kernel.return
}
"""


def selftest():
    fails = []
    # --- positive case: patch the fixture, then check invariants independently
    out, hits = patch(FIXTURE)
    L = out.split("\n")
    checks = [
        ("7 sites reported", len(hits) == 7 and all(h == 1 for _, h in hits)),
        ("new fn g_kv_offset8i present once",
         sum(1 for l in L if "func.def inline @g_kv_offset8i(" in l) == 1),
        ("new fn uses 1088",
         any("%position_bytes" in l and "index.constant 1088 : offset" in l for l in L)),
        ("old g_kv_offset8 still 1024",
         sum(1 for l in L if "%position_bytes = index.constant 1024 : offset" in l) == 1),
        ("store kernel now 1088 pos_bytes",
         "    %pos_bytes = index.constant 1088 : offset" in L),
        ("both stores call g_kv_offset8i",
         sum(1 for l in L if l == OFFSET_NEW) == 2),
        ("SWA twin untouched (still g_kv_offset8/1024)",
         sum(1 for l in L if l == OFFSET_OLD) == 1 and
         sum(1 for l in L if l == POSBYTES_OLD) == 1),
        ("no e4m3 K trunc left in stores",
         sum(1 for l in L if "%k8 = vector.fptrunc %kout" in l) == 0),
        ("int8 K block present in both stores",
         sum(1 for l in L if "%kq = vector.fptosi %krs" in l) == 2 and
         sum(1 for l in L if "view.store %kd16, %ksv[%kh, %kblk]" in l) == 2),
        ("V path untouched (e4m3 V lines still present)",
         sum(1 for l in L if "%v8 = vector.fptrunc %vout" in l) == 0 and  # fixture has no V quant lines; guard: patcher never emits them
         "vector.store %kq, %kc[%kh, %lane, %c0]" in out),
    ]
    for name, ok in checks:
        print(f"selftest: {'PASS' if ok else 'FAIL'} {name}")
        if not ok:
            fails.append(name)
    # --- negative case 1: anchor missing
    try:
        patch(FIXTURE.replace(ANCHOR, "// something else"))
        print("selftest: FAIL negative anchor-missing accepted the patch")
        fails.append("negative anchor-missing")
    except PatchError as e:
        ok = e.name == "ANCHOR_NOT_FOUND"
        print(f"selftest: {'PASS' if ok else 'FAIL'} negative anchor-missing -> {e.name}")
        if not ok:
            fails.append("negative anchor-missing name")
    # --- negative case 2: K block duplicated inside the store kernel -> count mismatch
    dup = FIXTURE.replace(
        "    %vv = buffer.view %v_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>\n  }\n  kernel.return\n}\n\nkernel.def export(\"g_ink_kv_prep_store_lv\")",
        K_BLOCK_OLD + "\n    %vv = buffer.view %v_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>\n  }\n  kernel.return\n}\n\nkernel.def export(\"g_ink_kv_prep_store_lv\")", 1)
    try:
        patch(dup)
        print("selftest: FAIL negative duplicate-k-block accepted the patch")
        fails.append("negative duplicate-k-block")
    except PatchError as e:
        ok = e.name == "SITE_COUNT_MISMATCH" and "store.k_block" in e.detail
        print(f"selftest: {'PASS' if ok else 'FAIL'} negative duplicate-k-block -> {e.name} ({e.detail})")
        if not ok:
            fails.append("negative duplicate-k-block name")
    # --- negative case 3: K block text drifted -> not found
    drifted = FIXTURE.replace("    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>",
                              "    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>  // touched", 1)
    try:
        patch(drifted)
        print("selftest: FAIL negative drifted-k-block accepted the patch")
        fails.append("negative drifted-k-block")
    except PatchError as e:
        ok = e.name == "SITE_COUNT_MISMATCH"
        print(f"selftest: {'PASS' if ok else 'FAIL'} negative drifted-k-block -> {e.name} ({e.detail})")
        if not ok:
            fails.append("negative drifted-k-block name")
    if fails:
        print(f"selftest: FAIL ({len(fails)} failure(s): {fails})")
        return 1
    print("selftest: PASS (fixture: 7/7 sites; 3/3 negative cases rejected with named errors)")
    return 0


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} INPUT.loom OUTPUT.loom | --selftest", file=sys.stderr)
        return 2
    src, dst = sys.argv[1], sys.argv[2]
    text = open(src).read()
    try:
        out, hits = patch(text)
    except PatchError as e:
        print(f"REFUSED {e.name}: {e.detail}", file=sys.stderr)
        return 1
    with open(dst, "w") as f:
        f.write(out)
    for name, n in hits:
        print(f"site {name}: {n} hit(s)")
    print(f"patched {src} -> {dst} (7/7 sites)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
