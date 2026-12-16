#!/usr/bin/env python3
"""mkw14c.py — W14-C: O3 norm fusion, verify-band q8 norm triples -> fused kernels.

Lane W14-C, 2026-12-16. Reads (READ ONLY):
    /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
    (the deployed program 534f6e73..., pristine — this lane builds on the DEPLOYED base,
     not on the w11a/w12b/w13b determinism lineage)
Writes (all under this dir):
    casper-deployed.w14c-o3norm.loom   the patched monolith (deploy candidate)
    w14c-o3norm.patch                  unified diff pristine -> patched
    artifacts.sha256                   hashes of every artifact

What this patch does
--------------------
The verify band (@llm_verify, t<64 decode path) launches 249 reachable norm-family
dispatches per step (census: census_out.txt). 84 of them are the per-visit q/k/v input
norms, launched as 28 consecutive TRIPLES of g_ink_rms_norm_q8 (one launch per plane):

  A  (4 groups: steps 5/11/17/47, FULL pass -1/0 visits)
     [q8(%c3,%c0,%mix_out,%aqn_N), q8(%c3,%c1,...,%akn_N), q8(%c3,%c2,...,%avn_N)]
     -> g_ink_rms_norm_q8_p3   (packed 3-plane input, 3 weights, grid tokens x 3)
  B-inp (4 groups: steps 23/29/35/41, FULL loop visits)
     [q8(%c1,%c0,ctrl_out0,%aqn_N), q8(...,%ctrl_out1,%akn_N), q8(...,%ctrl_out2,%avn_N)]
     -> g_ink_rms_norm_q8_c3w  (3 separate inputs, 3 weights, grid tokens x 3)
  B-an (20 groups: steps 18..41 minus the 4 FULL, SWA loop visits)
     [q8(%c1,%c0,ctrl_out0,%an_N), q8(...,%ctrl_out1,%an_N), q8(...,%ctrl_out2,%an_N)]
     -> g_ink_rms_norm_q8_c3   (3 separate inputs, ONE shared weight, grid tokens x 3)

  84 launches -> 28 launches, delta = -56 per verify pass (t<64).
  Each fused kernel is the deployed g_ink_rms_norm_q8 body with a plane selected by
  workgroup.y (scf.select : buffer, the W4-B qr_prep idiom); see EQUIV.md.

Untouched by design:
  * every existing kernel.def (no body edits anywhere; the q8/plane_f16 defs stay);
  * the %gemm (t>=64) arms: the three plane_f16 launches stay verbatim, just co-located
    in one if body (same condition, same order, same args — identical control flow);
  * the 68 single q8 norm launches in the band (an/fn/ffn norms) — nothing to fuse with;
  * the 96 g_ink_concat_rms launches (already fused concat+norm) and the head norm;
  * the advance band (@llm_advance) and the dflash band — structurally similar triples
    exist there (ctrl_out + aq/ak/av_n weights) and are NOT touched (band-bounded scan);
  * the drafter program's 3 g_dsp_fuse_norm launches (separate program; W4-E's 252 =
    our 249 + those 3).

Fail-closed policy (mkw7b.py conventions): sha-pinned input; band bounds computed by
brace-matching @llm_verify and asserted at the recorded line; every group located by
its EXACT q8/plane_f16 launch-line text (never retyped: the plane_f16 lines are captured
from the file and re-emitted verbatim); every substitution count-asserted; post-rewrite
kernel census asserted; head / advance band / post-verify tail asserted byte-identical;
the three new kernel defs are built by transformation of the extracted g_ink_rms_norm_q8
def with every replacement site count-asserted (p3 body = original body verbatim;
c3/c3w differ by exactly 3 documented view/load substitutions).
"""
import hashlib, os, re, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom"
PIN = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
OUT = os.path.join(HERE, "casper-deployed.w14c-o3norm.loom")
PATCH = os.path.join(HERE, "w14c-o3norm.patch")

raw = open(SRC, "rb").read()
assert hashlib.sha256(raw).hexdigest() == PIN, "monolith sha mismatch (fail closed)"
lines = raw.decode().split("\n")
n_lines = len(lines)

def find_one(pat, why, contains=True):
    if contains:
        hits = [i for i, l in enumerate(lines) if pat in l]
    else:
        hits = [i for i, l in enumerate(lines) if l == pat]
    assert len(hits) == 1, f"{why}: {len(hits)} hits for {pat!r}"
    return hits[0]

# ---------------------------------------------------------------- band bounds
VERIFY_DEF = "command.def public target(@device) @llm_verify()"
iv = find_one(VERIFY_DEF, "llm_verify def")
assert iv + 1 == 67710, f"verify band start moved: {iv+1} != 67710"
depth, band_hi = 0, None
for i in range(iv, n_lines):
    depth += lines[i].count("{") - lines[i].count("}")
    if depth == 0 and i > iv:
        band_hi = i
        break
assert band_hi is not None, "llm_verify body never closed"
lo, hi = iv, band_hi  # 0-based inclusive
BAND_HI_RECORDED = 82734  # 0-based brace-matched end of @llm_verify (1-based 82735);
# census used 82742 (1-based) which included the band-adjacent config.decl lines —
# no kernel.launch sites live between the brace end and the census end.
assert band_hi == BAND_HI_RECORDED, f"verify band brace-end {band_hi} != recorded {BAND_HI_RECORDED}"
print(f"  verify band [{lo+1}, {hi+1}] (1-based), {hi-lo+1} lines")

# ---------------------------------------------------------------- q8 kernel def extraction
Q8_DEF_HEAD = 'kernel.def export("g_ink_rms_norm_q8") @g_ink_rms_norm_q8(%tokens: index) {'
q0 = find_one(Q8_DEF_HEAD, "q8 def head")
assert q0 + 1 == 19218, f"q8 def start moved: {q0+1} != 19218"
depth, q_end = 0, None
for i in range(q0, n_lines):
    depth += lines[i].count("{") - lines[i].count("}")
    if depth == 0 and i > q0:
        q_end = i
        break
assert q_end is not None, "q8 def never closed"
D = lines[q0:q_end + 1]  # 0-based inclusive; D[-1] == "}"
assert D[0] == Q8_DEF_HEAD
assert D[-2] == "  kernel.return", f"q8 def penultimate line: {D[-2]!r}"
assert D[-1] == "}", "q8 def last line not }"
print(f"  q8 def [{q0+1}, {q_end+1}] ({len(D)} lines)")

# structural assertions on the def we transform (every later substitution keys off these)
assert D[1] == "  %c1 = index.constant 1 : index"
assert D[2] == "  %c256 = index.constant 256 : index"
assert D[3] == "  kernel.launch.config workgroups(%tokens, %c1, %c1) workgroup_size(%c256, %c1, %c1) : index"
assert D[4] == ("} launch(%tokens_arg: index, %planes_arg: index, %idx_arg: index, "
                "%x: buffer, %w: buffer, %out: buffer, %xq: buffer) {")
assert D[5] == "  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index"
assert D[6] == "  %pl = index.assume %planes_arg [range(%planes_arg, 1, 4)] : index"
assert D[7] == "  %pi = index.assume %idx_arg [lt(%idx_arg, %pl)] : index"
assert D[8] == "  %tok_id = kernel.workgroup.id<x> : index"
XV_OLD = "  %xv = buffer.view %x[%zero] : buffer -> view<[%pl]x[%tokens]x576x4xf32>"
XV_NEW = "  %xv = buffer.view %x[%zero] : buffer -> view<[%tokens]x576x4xf32>"
LOAD_OLD = ("    %v = vector.load %xv[%pi, %tok, %ch, %c0] : "
            "view<[%pl]x[%tokens]x576x4xf32> -> vector<4xf32>")
LOAD_NEW = ("    %v = vector.load %xv[%tok, %ch, %c0] : "
            "view<[%tokens]x576x4xf32> -> vector<4xf32>")
assert D.count(XV_OLD) == 1, f"XV_OLD count {D.count(XV_OLD)} != 1"
assert D.count(LOAD_OLD) == 2, f"LOAD_OLD count {D.count(LOAD_OLD)} != 2"
BODY = D[8:]  # from %tok_id to the close — the shared arithmetic body

# insertion anchor: the g_ink_rms_norm_plane def right after the q8 def's blank line
anchor = find_one('kernel.def export("g_ink_rms_norm_plane") @g_ink_rms_norm_plane(%tokens: index) {',
                  "norm_plane def anchor")
assert anchor > q_end
# the q8 def is followed by exactly one blank line then the anchor
assert lines[q_end + 1] == "" and lines[anchor - 1] == "", "q8 def / anchor spacing unexpected"

# ---------------------------------------------------------------- new kernel defs
SEL_COMMENT = [
    "  // W14-C O3: the three same-visit input-norm launches in ONE (the reference",
    "  // inkling_rms_norm_cols shape: grid rows x 3). workgroup.y selects the plane;",
    "  // per-plane arithmetic is the deployed g_ink_rms_norm_q8 body verbatim.",
]

def build_c3(shared_weight: bool):
    name = "g_ink_rms_norm_q8_c3" if shared_weight else "g_ink_rms_norm_q8_c3w"
    wdecl = ("%w: buffer" if shared_weight else "%w0: buffer, %w1: buffer, %w2: buffer")
    head = [
        f'kernel.def export("{name}") @{name}(%tokens: index, %planes: index) {{',
        "  %c1 = index.constant 1 : index",
        "  %c256 = index.constant 256 : index",
        "  kernel.launch.config workgroups(%tokens, %planes, %c1) workgroup_size(%c256, %c1, %c1) : index",
        f"}} launch(%tokens_arg: index, %planes_arg: index, %x0: buffer, %x1: buffer, "
        f"%x2: buffer, {wdecl}, %o0: buffer, %o1: buffer, %o2: buffer, %q0: buffer, "
        f"%q1: buffer, %q2: buffer) {{",
    ] + SEL_COMMENT + [
        D[5],   # %tokens assume, byte-identical
        D[6],   # %pl assume, byte-identical
        "  %pi_raw = kernel.workgroup.id<y> : index",
        "  %pi = index.assume %pi_raw [lt(%pi_raw, %pl)] : index",
        "  %zero_i = index.constant 0 : index",
        "  %one_i = index.constant 1 : index",
        "  %is0 = index.cmp eq, %pi, %zero_i : index",
        "  %is1 = index.cmp eq, %pi, %one_i : index",
        "  %xb = scf.select %is1, %x1, %x2 : buffer",
        "  %x = scf.select %is0, %x0, %xb : buffer",
    ]
    if not shared_weight:
        head += ["  %wb = scf.select %is1, %w1, %w2 : buffer",
                 "  %w = scf.select %is0, %w0, %wb : buffer"]
    head += [
        "  %ob = scf.select %is1, %o1, %o2 : buffer",
        "  %out = scf.select %is0, %o0, %ob : buffer",
        "  %qb = scf.select %is1, %q1, %q2 : buffer",
        "  %xq = scf.select %is0, %q0, %qb : buffer",
    ]
    body = list(BODY)
    # the ONLY body differences: the input view collapses 4D->3D (the source launches
    # bound planes=1,idx=0 over three single-plane buffers: identical byte addressing)
    i = body.index(XV_OLD); body[i] = XV_NEW
    assert body.count(LOAD_OLD) == 2
    for i in range(len(body)):
        if body[i] == LOAD_OLD:
            body[i] = LOAD_NEW
    assert XV_NEW in body and LOAD_OLD not in body
    return head + body  # BODY already ends with kernel.return + }

def build_p3():
    name = "g_ink_rms_norm_q8_p3"
    head = [
        f'kernel.def export("{name}") @{name}(%tokens: index, %planes: index) {{',
        "  %c1 = index.constant 1 : index",
        "  %c256 = index.constant 256 : index",
        "  kernel.launch.config workgroups(%tokens, %planes, %c1) workgroup_size(%c256, %c1, %c1) : index",
        f"}} launch(%tokens_arg: index, %planes_arg: index, %x: buffer, %w0: buffer, "
        f"%w1: buffer, %w2: buffer, %o0: buffer, %o1: buffer, %o2: buffer, %q0: buffer, "
        f"%q1: buffer, %q2: buffer) {{",
    ] + SEL_COMMENT + [
        "  // The input is the packed 3-plane %mix_out (planes=3), so the 4D view and",
        "  // the [%pi, %tok, %ch, %c0] loads below are the original body VERBATIM;",
        "  // only the weight/output/Q8 buffers are selected by workgroup.y.",
        D[5], D[6],
        "  %pi_raw = kernel.workgroup.id<y> : index",
        "  %pi = index.assume %pi_raw [lt(%pi_raw, %pl)] : index",
        "  %zero_i = index.constant 0 : index",
        "  %one_i = index.constant 1 : index",
        "  %is0 = index.cmp eq, %pi, %zero_i : index",
        "  %is1 = index.cmp eq, %pi, %one_i : index",
        "  %wb = scf.select %is1, %w1, %w2 : buffer",
        "  %w = scf.select %is0, %w0, %wb : buffer",
        "  %ob = scf.select %is1, %o1, %o2 : buffer",
        "  %out = scf.select %is0, %o0, %ob : buffer",
        "  %qb = scf.select %is1, %q1, %q2 : buffer",
        "  %xq = scf.select %is0, %q0, %qb : buffer",
    ]
    # p3: body byte-identical to the original (asserted: no substitution at all)
    assert XV_OLD in BODY and LOAD_OLD in BODY
    return head + list(BODY)  # BODY already ends with kernel.return + }

DEF_C3 = build_c3(True)
DEF_C3W = build_c3(False)
DEF_P3 = build_p3()
# each def: open brace on the def line, balanced close, ends with kernel.return
for nm, d in (("c3", DEF_C3), ("c3w", DEF_C3W), ("p3", DEF_P3)):
    assert d[-1] == "}" and d[-2] == "  kernel.return", nm
    bal = sum(l.count("{") - l.count("}") for l in d)
    assert bal == 0, f"{nm} def braces unbalanced: {bal}"
NEW_DEFS = DEF_C3 + [""] + DEF_C3W + [""] + DEF_P3 + [""]

# ---------------------------------------------------------------- group scan + rewrite
F16 = "    kernel.launch @g_ink_rms_norm_plane_f16[%t](%t, {P}, {K}, {IN}, {W}, %info, {O}, {S}, {F}) : [index](index, index, index, buffer, view<2304xf32>, buffer, buffer, buffer, buffer)"
Q8 = "    kernel.launch @g_ink_rms_norm_q8[%t](%t, {P}, {K}, {IN}, {W}, {O}, {Q}) : [index](index, index, index, buffer, view<2304xf32>, buffer, buffer)"
PL = {0: ("%h", "%s_h", "%h16", "%h16q"), 1: ("%hk", "%s_hk", "%hk16", "%hk16q"), 2: ("%hv", "%s_hv", "%hv16", "%hv16q")}

def group_lines(kind, N):
    """Return the 15 line indices [J-1 .. J+11] of the triple for site `kind`/block N."""
    if kind == "A":
        specs = [("%c3", f"%c{p}", "%mix_out", f"%a{'qkv'[p]}n_{N}", p) for p in (0, 1, 2)]
    elif kind == "B_an":
        specs = [("%c1", "%c0", f"%ctrl_out{p}", f"%an_{N}", p) for p in (0, 1, 2)]
    elif kind == "B_inp":
        specs = [("%c1", "%c0", f"%ctrl_out{p}", f"%a{'qkv'[p]}n_{N}", p) for p in (0, 1, 2)]
    else:
        raise AssertionError(kind)
    idxs = []
    for P, K, IN, W, p in specs:
        o, s, f, q = PL[p]
        q8_txt = Q8.format(P=P, K=K, IN=IN, W=W, O=o, Q=q)
        f16_txt = F16.format(P=P, K=K, IN=IN, W=W, O=o, S=s, F=f)
        hits = [i for i in range(lo, hi + 1) if lines[i] == q8_txt]
        assert len(hits) == 1, f"{kind} N={N} plane {p}: {len(hits)} q8 sites"
        j = hits[0]
        # block layout (5 lines): j-3 "scf.if %gemm {", j-2 f16 launch, j-1 "} else {",
        # j q8 launch, j+1 "}"
        assert lines[j - 3] == "  scf.if %gemm {", f"{kind} N={N} plane {p}: if line"
        assert lines[j - 2] == f16_txt, f"{kind} N={N} plane {p}: f16 line mismatch:\n  got {lines[j-2]!r}\n  exp {f16_txt!r}"
        assert lines[j - 1] == "  } else {", f"{kind} N={N} plane {p}: else line"
        assert lines[j + 1] == "  }", f"{kind} N={N} plane {p}: close line"
        idxs.append(j)
    # the three blocks must be consecutive (nothing between them)
    assert idxs[1] == idxs[0] + 5 and idxs[2] == idxs[0] + 10, \
        f"{kind} N={N}: triple not consecutive: {idxs}"
    return idxs[0] - 3, idxs[2] + 1  # first block start, last block end

FUSED = {
    "A":     "    kernel.launch @g_ink_rms_norm_q8_p3[%t, %c3](%t, %c3, %mix_out, %aqn_{N}, %akn_{N}, %avn_{N}, %h, %hk, %hv, %h16q, %hk16q, %hv16q) : [index, index](index, index, buffer, view<2304xf32>, view<2304xf32>, view<2304xf32>, buffer, buffer, buffer, buffer, buffer, buffer)",
    "B_inp": "    kernel.launch @g_ink_rms_norm_q8_c3w[%t, %c3](%t, %c3, %ctrl_out0, %ctrl_out1, %ctrl_out2, %aqn_{N}, %akn_{N}, %avn_{N}, %h, %hk, %hv, %h16q, %hk16q, %hv16q) : [index, index](index, index, buffer, buffer, buffer, view<2304xf32>, view<2304xf32>, view<2304xf32>, buffer, buffer, buffer, buffer, buffer, buffer)",
    "B_an":  "    kernel.launch @g_ink_rms_norm_q8_c3[%t, %c3](%t, %c3, %ctrl_out0, %ctrl_out1, %ctrl_out2, %an_{N}, %h, %hk, %hv, %h16q, %hk16q, %hv16q) : [index, index](index, index, buffer, buffer, buffer, view<2304xf32>, buffer, buffer, buffer, buffer, buffer, buffer)",
}
COMMENT = [
    "    // W14-C O3: the three same-visit input-norm launches and their fused Q8",
    "    // activation packing in ONE dispatch (grid tokens x 3; reference",
    "    // inkling_rms_norm_cols shape). The three source launches were consecutive",
    "    // and pairwise independent (disjoint inputs, disjoint h/hk/hv and",
    "    // h16q/hk16q/hv16q outputs); per-plane arithmetic is the deployed",
    "    // g_ink_rms_norm_q8 body verbatim. See EQUIV.md for the full argument.",
]

A_NS = [5, 11, 17, 47]
BINP_NS = [23, 29, 35, 41]
BAN_NS = [18, 19, 20, 21, 22, 24, 25, 26, 27, 28, 30, 31, 32, 33, 34, 36, 37, 38, 39, 40]
assert len(BAN_NS) == 20
sites = []  # (start, end, kind, N)
for N in A_NS: sites.append((*group_lines("A", N), "A", N))
for N in BINP_NS: sites.append((*group_lines("B_inp", N), "B_inp", N))
for N in BAN_NS: sites.append((*group_lines("B_an", N), "B_an", N))
# sites must not overlap and must sit inside the band
sites.sort()
for a, b in zip(sites, sites[1:]):
    assert a[1] < b[0], f"overlapping groups at {a[0]} and {b[0]}"
assert all(lo <= s[0] and s[1] <= hi for s in sites)
print(f"  {len(sites)} triple groups located (4 A + 4 B_inp + 20 B_an)")

out = []
skip_until = -1
n_fused = 0
for i in range(lo, hi + 1):
    if i < skip_until:
        continue
    site = next(((s, e, k, N) for s, e, k, N in sites if s == i), None)
    if site:
        s, e, k, N = site
        f16s = [lines[s + 1], lines[s + 6], lines[s + 11]]  # captured verbatim
        out.append("  scf.if %gemm {")
        out.extend(f16s)
        out.append("  } else {")
        out.extend(COMMENT)
        out.append(FUSED[k].format(N=N))
        out.append("  }")
        n_fused += 1
        skip_until = e + 1
        continue
    out.append(lines[i])
assert n_fused == 28, f"rewrote {n_fused} groups != 28"

new_lines = lines[:lo] + out + lines[hi + 1:]
# insert the new defs before the anchor (line-shift applied AFTER band rewrite, positionally exact)
ins_at = new_lines.index(lines[anchor])  # anchor line is unique (find_one above)
new_lines = new_lines[:ins_at] + NEW_DEFS + new_lines[ins_at:]
new_text = "\n".join(new_lines)

# ---------------------------------------------------------------- post-asserts
def cnt(pat, ls):
    return sum(l.count(pat) for l in ls)

total_old, total_new = cnt("kernel.launch @", lines), cnt("kernel.launch @", new_lines)
assert total_old - total_new == 56, f"launch delta {total_old - total_new} != 56"
for name, old, new in [
    ("kernel.launch @g_ink_rms_norm_q8[", 304, 220),
    ("kernel.launch @g_ink_rms_norm_q8_c3[", 0, 20),
    ("kernel.launch @g_ink_rms_norm_q8_c3w[", 0, 4),
    ("kernel.launch @g_ink_rms_norm_q8_p3[", 0, 4),
    ("kernel.launch @g_ink_rms_norm_plane_f16[", 152, 152),
    ("kernel.launch @g_ink_rms_norm_plane_f16_lv[", 152, 152),
    ("kernel.launch @g_ink_concat_rms[", 192, 192),
]:
    o, nw = cnt(name, lines), cnt(name, new_lines)
    assert (o, nw) == (old, new), f"census {name}: ({o},{nw}) != ({old},{new})"
    print(f"  {name}: {o} -> {nw}")
# anchored export census (W12-B roots convention: ^kernel.def export("...") at line start)
exp_re = re.compile(r'^kernel\.def export\("')
o, nw = (sum(1 for l in lines if exp_re.match(l)),
         sum(1 for l in new_lines if exp_re.match(l)))
assert (o, nw) == (136, 139), f"export census: ({o},{nw}) != (136,139)"
print(f"  kernel.def export (anchored): {o} -> {nw}")
# verify band: no triple-shape q8 site remains; 68 singles remain
iv2 = next(i for i, l in enumerate(new_lines) if VERIFY_DEF in l)
assert iv2 == lo + len(NEW_DEFS)  # defs inserted after the band -> band start unchanged
hi2 = iv2
depth = 0
for i in range(iv2, len(new_lines)):
    depth += new_lines[i].count("{") - new_lines[i].count("}")
    if depth == 0 and i > iv2:
        hi2 = i
        break
assert hi2 == hi - 56 + len(NEW_DEFS), \
    f"new band end {hi2} != {hi - 56 + len(NEW_DEFS)} (band shrank 2 lines/group x 28)"
bnew = new_lines[iv2:hi2 + 1]
q8_in_band = [l for l in bnew if "kernel.launch @g_ink_rms_norm_q8[" in l]
assert len(q8_in_band) == 68, f"verify-band q8 sites {len(q8_in_band)} != 68"
for l in q8_in_band:
    # the 68 remaining sites are the ffn (fn_N) and pass-(-1/0) attention (an_N)
    # singles — planes=%c1, single %h output; any %c3 plane, %hk/%hv output or
    # %aq/%ak/%av weight would be a leftover triple member.
    m = re.search(r'\(%t, (%c\d), %c\d, %\w+, (%\w+), %h, %h16q\)', l)
    assert m and m.group(1) == "%c1" and re.match(r'%(an|fn)_\d+$', m.group(2)), \
        f"unexpected remaining q8 site: {l}"
fused_in_band = sum(1 for l in bnew if "kernel.launch @g_ink_rms_norm_q8_c3[" in l
                    or "kernel.launch @g_ink_rms_norm_q8_c3w[" in l
                    or "kernel.launch @g_ink_rms_norm_q8_p3[" in l)
assert fused_in_band == 28
print(f"  verify band: 68 single q8 + 28 fused launches (was 152 q8)")
# head / tail byte-identity (the def insertion sits at line ~19315, before the band)
assert new_lines[:ins_at] == lines[:anchor], "head changed"
assert new_lines[ins_at + len(NEW_DEFS):][:lo - anchor] == lines[anchor:lo], "mid changed"
assert new_lines[hi2 + 1:] == lines[hi + 1:], "tail changed"
print(f"  head (lines 1..{ins_at}) byte-identical: OK")
print(f"  tail (post-band) byte-identical: OK")

# ---------------------------------------------------------------- write artifacts
open(OUT, "w").write(new_text)
diff = subprocess.run(["diff", "-u",
                       "--label=a/casper-deployed.534f6e73.pristine.loom",
                       "--label=b/casper-deployed.w14c-o3norm.loom", SRC, OUT],
                      capture_output=True, text=True)
open(PATCH, "w").write(diff.stdout)
print(f"  patch: {len(diff.stdout.splitlines())} lines, "
      f"{sum(1 for l in diff.stdout.splitlines() if l.startswith('@@'))} hunks")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

with open(os.path.join(HERE, "artifacts.sha256"), "w") as f:
    for p in [SRC, OUT, PATCH, os.path.abspath(__file__)]:
        f.write(f"{sha(p)}  {p}\n")
print(f"  out sha256: {sha(OUT)}")
print("mkw14c: OK")