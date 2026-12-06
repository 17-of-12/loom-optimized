#!/usr/bin/env python3
"""Rebase half-one: apply our fp8-E4M3 KV to the REFERENCE Inkling program.

Semantics come from the deployed fork (gen_fp8.py output; Inkling-attnv2-pool64-bf
program sha256 854354a3...): paged-pool writers encode K (norm-clipped) and
V (RMS-normalized) to e4m3 with vector.fptrunc -- the norm/clip arithmetic is
the scale and stays untouched; paged-pool readers load vector<Nxf8E4M3> and
vector.extf to the destination type; the position stride becomes 1024 via a
new @g_kv_offset8 helper; the SWA ring and the whole drafter stay f16/2048 in
their own regions.

The reference program's kernel names differ from ours, so the fork's patterns
are a guide, not a recipe. Every site below was enumerated from the reference
text (campaign KV-surface table). The transform is counted and shape-verified
and fails closed on any count mismatch. Input identity is pinned by sha256:
this script refuses to run on any program other than the pinned reference.

Convert (paged pool, 13 kernel defs):
  writers (3): g_ink_sconv1_dyn_kv_prep_store, g_ink_kv_prep_store,
               g_ink_kv_prep_store_lv
  readers via @g_kv_offset (6): g_ink_attention_flash2_ts2 (2 sites),
               g_ink_attention_flash2_partial (6 sites), g_ink_attn_split
               (2 blocks), g_ink_attn_direct (1), g_ink_attn_split_span (2),
               g16_ink_attn_split_listed (1)
  readers with inline paged addressing (4): g_ink_attention_flash2_far,
               g_ink_attn_split_span_q1, g_ink_attn_split_span_q2,
               g_ink_attn_split_span_q4 (pos_bytes AND page_bytes 32768->16384)
  far kernel intra-position geometry (half two, added after the offset-halving check
  caught it): the far kernel is the only converted reader whose WITHIN-position layout
  is explicit byte arithmetic instead of view-type-carried strides -- %kv_off = kv * %c256_o
  (head stride), %kc_off/%vc_off = chunk * %c16_o, %ld_d1 = select(is_k, %c128_o, pos_bytes)
  (second-load dim offset). Halving only pos_bytes/page_bytes left heads 4..7 reading past
  their 1024 B position into the next position's bytes (the trap-46 layout-split class, which
  the stride gate cannot see because every pos_bytes agrees at 1024). The deployed fork's far
  kernel (ref/deployed-fp8-pool64.llm.loom:25361-25363, program sha 854354a3...) halves the
  same three constants and keeps the old names: c256_o 256->128, c16_o 16->8, c128_o 128->64.
  The rebase now does the same, counted, inside the far body only (%c16_o also occurs in
  g_block_starts for unrelated block arithmetic and must not be touched).

Protected byte-identical (asserted, zero substitutions): every other def --
all SWA ring kernels (ring geometry is launch-supplied via %swa_off and
@g_gdn_slots; 2048 B/slot), every g_dsp_* drafter kernel (draft region,
allocation 9, %draft_pos_bytes 2048), all templates, all other funcs, and the
original @g_kv_offset (stays 2048 for the drafter).

storage: %kv_position_bytes 2048->1024, geometry[12] %block_bytes
32768->16384; %draft_pos_bytes / %draft_block_bytes / %logit_region probes
must survive unchanged.

Usage:
  gen_rebase_fp8.py            # write out/llm.rebase-fp8.loom + out/storage.rebase-fp8.loom
  gen_rebase_fp8.py --selftest # transform + all asserts into a scratch dir, plus
                               # two negative tests (corrupted site, re-apply)
"""
import hashlib
import json
import pathlib
import re
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / "ref" / "ref.llm.loom"
STORAGE_SRC = HERE / "ref" / "ref.storage.loom"
OUT_LLM = HERE / "out" / "llm.rebase-fp8.loom"
OUT_STORAGE = HERE / "out" / "storage.rebase-fp8.loom"
COUNTS_JSON = HERE / "records" / "patch-counts.json"

PIN_SRC = "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5"
PIN_STORAGE = "d1b75d6420b892c6b297ed3f73331faa349f0f0f4f514e7a450d8f9327ebc666"

counts = {}


def die(msg):
    sys.exit("gen_rebase_fp8: " + msg)


def sha256_of(path_or_text, is_text=False):
    h = hashlib.sha256()
    if is_text:
        h.update(path_or_text.encode())
    else:
        h.update(pathlib.Path(path_or_text).read_bytes())
    return h.hexdigest()


def sub(text, old, new, expect, label):
    c = text.count(old)
    if c != expect:
        die("%s: expected %d occurrence(s), found %d" % (label, expect, c))
    counts[label] = counts.get(label, 0) + c
    return text.replace(old, new)


def rsub(text, pat, repl, expect, label):
    """regex substitution, counted; repl is a callable(match)."""
    rx = re.compile(pat, re.M)
    n = len(rx.findall(text))
    if n != expect:
        die("%s: expected %d match(es), found %d" % (label, expect, n))
    counts[label] = counts.get(label, 0) + n
    return rx.sub(repl, text)


# ---------------------------------------------------------------------------
# def map: name -> (start, end) line indices for kernels, templates and funcs
# ---------------------------------------------------------------------------
def all_defs(text):
    lines = text.split("\n")
    # every def form present in the reference: kernel.def with/without export and
    # with/without target, template.def with optional <@ref> prefix and target,
    # func.def with optional inline/public. The name is the last "@name(" on the line.
    pat = re.compile(r"^(kernel|template|func)\.def.* @([^\s(]+)\(")
    defs = []
    for i, ln in enumerate(lines):
        m = pat.match(ln)
        if m:
            defs.append((i, m.group(2)))
    defs.sort()
    spans = {}
    for j, (i, name) in enumerate(defs):
        end = defs[j + 1][0] if j + 1 < len(defs) else len(lines)
        if name in spans:
            die("duplicate def: %s" % name)
        spans[name] = (i, end)
    return lines, spans


def body_of(text, name):
    lines, spans = all_defs(text)
    i, j = spans[name]
    return "\n".join(lines[i:j])


def indent_of(text, tmpl):
    m = re.search(tmpl, text, re.M)
    if not m:
        die("indent probe failed: %s" % tmpl)
    return m.group(1)


# ---------------------------------------------------------------------------
# substitution templates
# ---------------------------------------------------------------------------
def flash_site_old(S, D, I):
    lines = [
        "%k_off_@S@ = func.call @g_kv_offset(%origins, %row, %kp_@S@, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)",
        "%v_off_@S@ = index.add %k_off_@S@, %plane_stride : offset",
        "%k_cache_@S@ = buffer.view %arena[%k_off_@S@] : buffer -> view<8x128xf16>",
        "%v_cache_@S@ = buffer.view %arena[%v_off_@S@] : buffer -> view<8x128xf16>",
        "%kh_@S@ = vector.load %k_cache_@S@[%kv, %st_dim_@D@] : view<8x128xf16> -> vector<16xf16>",
        "%vh_@S@ = vector.load %v_cache_@S@[%kv, %st_dim_@D@] : view<8x128xf16> -> vector<16xf16>",
        "scf.yield %kh_@S@, %vh_@S@ : vector<16xf16>, vector<16xf16>",
    ]
    return "".join((I + ln + "\n") for ln in lines).replace("@S@", S).replace("@D@", D)


def flash_site_new(S, D, I):
    lines = [
        "%k_off_@S@ = func.call @g_kv_offset8(%origins, %row, %kp_@S@, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)",
        "%v_off_@S@ = index.add %k_off_@S@, %plane_stride : offset",
        "%k_cache_@S@ = buffer.view %arena[%k_off_@S@] : buffer -> view<8x128xf8E4M3>",
        "%v_cache_@S@ = buffer.view %arena[%v_off_@S@] : buffer -> view<8x128xf8E4M3>",
        "%kh8_@S@ = vector.load %k_cache_@S@[%kv, %st_dim_@D@] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",
        "%vh8_@S@ = vector.load %v_cache_@S@[%kv, %st_dim_@D@] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",
        "%kh_@S@ = vector.extf %kh8_@S@ : vector<16xf8E4M3> to vector<16xf16>",
        "%vh_@S@ = vector.extf %vh8_@S@ : vector<16xf8E4M3> to vector<16xf16>",
        "scf.yield %kh_@S@, %vh_@S@ : vector<16xf16>, vector<16xf16>",
    ]
    return "".join((I + ln + "\n") for ln in lines).replace("@S@", S).replace("@D@", D)


def decode_block_old(I):
    lines = [
        "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf16>",
        "%kh16 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
        "%k4 = vector.extf %kh16 : vector<4xf16> to vector<4xf32>",
        "%vo = index.add %ko, %plane_stride : offset",
        "%vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf16>",
        "%vh16 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf16> -> vector<4xf16>",
        "%v4 = vector.extf %vh16 : vector<4xf16> to vector<4xf32>",
    ]
    return "".join((I + ln + "\n") for ln in lines)


def decode_block_new(I):
    lines = [
        "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>",
        "%kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>",
        "%k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>",
        "%vo = index.add %ko, %plane_stride : offset",
        "%vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf8E4M3>",
        "%vh8 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>",
        "%v4 = vector.extf %vh8 : vector<4xf8E4M3> to vector<4xf32>",
    ]
    return "".join((I + ln + "\n") for ln in lines)


WRITER_STORE = {
    "K": (
        "    %k16 = vector.fptrunc %kout : vector<4xf32> to vector<4xf16>\n"
        "    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf16>\n"
        "    vector.store %k16, %kc[%kh, %lane, %c0] : vector<4xf16>, view<8x32x4xf16>\n",
        "    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>\n"
        "    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>\n"
        "    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>\n",
    ),
    "V": (
        "    %v16 = vector.fptrunc %vout : vector<4xf32> to vector<4xf16>\n"
        "    %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf16>\n"
        "    vector.store %v16, %vc[%kh, %lane, %c0] : vector<4xf16>, view<8x32x4xf16>\n",
        "    %v8 = vector.fptrunc %vout : vector<4xf32> to vector<4xf8E4M3>\n"
        "    %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf8E4M3>\n"
        "    vector.store %v8, %vc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>\n",
    ),
}

FAR_SITES = [  # (view name, offset ssa, load result)
    ("lv0_pro", "la0_pro", "pr0"),
    ("lv1_pro", "la1_pro", "pr1"),
    ("lv0_nxt", "la0_nxt", "nr0"),
    ("lv1_nxt", "la1_nxt", "nr1"),
]

# ---------------------------------------------------------------------------
# the transform specification
# ---------------------------------------------------------------------------
WRITERS = [
    "g_ink_sconv1_dyn_kv_prep_store",
    "g_ink_kv_prep_store",
    "g_ink_kv_prep_store_lv",
]
FLASH = [
    ("g_ink_attention_flash2_ts2", ["p0", "p1"]),
    ("g_ink_attention_flash2_partial", ["p0", "p1", "p2", "p0_pt", "p1_pt", "p2_pt"]),
]
DECODE = [
    ("g_ink_attn_split", 2),
    ("g_ink_attn_direct", 1),
    ("g_ink_attn_split_span", 2),
    ("g16_ink_attn_split_listed", 1),
]
INLINE = [
    "g_ink_attention_flash2_far",
    "g_ink_attn_split_span_q1",
    "g_ink_attn_split_span_q2",
    "g_ink_attn_split_span_q4",
]

CONVERTED = WRITERS + [n for n, _ in FLASH] + [n for n, _ in DECODE] + INLINE


def transform_kernel(text, name, fn):
    lines, spans = all_defs(text)
    if name not in spans:
        die("def not found: %s" % name)
    i, j = spans[name]
    body = fn("\n".join(lines[i:j]))
    lines[i:j] = body.split("\n")
    return "\n".join(lines)


def make_helper(body):
    b = sub(body, "func.def inline @g_kv_offset(", "func.def inline @g_kv_offset8(", 1, "helper rename")
    b = sub(b, "%position_bytes = index.constant 2048 : offset",
            "%position_bytes = index.constant 1024 : offset", 1, "helper 2048->1024")
    if "func.def inline @g_kv_offset(" in b:
        die("helper: old name survived")
    return b


# ---------------------------------------------------------------------------
# per-kernel transforms
# ---------------------------------------------------------------------------
def writer_ops(body, name):
    body = sub(body, "%pos_bytes = index.constant 2048 : offset",
               "%pos_bytes = index.constant 1024 : offset", 1, "%s pos_bytes" % name)
    body = sub(body, "func.call @g_kv_offset(", "func.call @g_kv_offset8(", 1,
               "%s kv_offset call" % name)
    for stream in ("K", "V"):
        body = sub(body, WRITER_STORE[stream][0], WRITER_STORE[stream][1], 1,
                   "%s %s store" % (name, stream))
    # the scale arithmetic must be untouched (it is the e4m3 scale)
    for probe in ("%qk_thr = scalar.constant 22.627416610717773 : f32",
                  "%inv_D = scalar.constant 0.0078125 : f32",
                  "%kf = scalar.minnumf %kf0, %one_f : f32"):
        if probe not in body:
            die("%s: scale arithmetic probe missing: %s" % (name, probe))
    return body


def flash_ops(body, name, sites):
    body = sub(body, "%pos_bytes = index.constant 2048 : offset",
               "%pos_bytes = index.constant 1024 : offset", 1, "%s pos_bytes" % name)
    for S in sites:
        D = S[:-3] if S.endswith("_pt") else S  # _pt tails index %st_dim without the suffix
        I = indent_of(body, r"^( *)%k_off_" + re.escape(S) + r" = func\.call @g_kv_offset\(")
        body = sub(body, flash_site_old(S, D, I), flash_site_new(S, D, I), 1,
                   "%s site %s" % (name, S))
    return body


def decode_ops(body, name, nblocks):
    body = sub(body, "%pos_bytes = index.constant 2048 : offset",
               "%pos_bytes = index.constant 1024 : offset", 1, "%s pos_bytes" % name)
    body = sub(body, "func.call @g_kv_offset(", "func.call @g_kv_offset8(", 1,
               "%s kv_offset call" % name)
    I = indent_of(body, r"^( *)%kc = buffer\.view %arena\[%ko\] : buffer -> view<8x32x4xf16>")
    body = sub(body, decode_block_old(I), decode_block_new(I), nblocks,
               "%s K/V blocks" % name)
    return body


def far_ops(body):
    body = sub(body, "%pos_bytes = index.constant 2048 : offset",
               "%pos_bytes = index.constant 1024 : offset", 1, "far pos_bytes")
    body = sub(body, "%page_bytes = index.constant 32768 : offset",
               "%page_bytes = index.constant 16384 : offset", 1, "far page_bytes")
    # intra-position geometry: head stride, chunk stride, second-load dim offset.
    # Values per the deployed fork's far kernel (deployed-fp8-pool64.llm.loom:25361-25363);
    # names stay (the deployed program keeps the stale names too).
    body = sub(body, "%c256_o = index.constant 256 : offset",
               "%c256_o = index.constant 128 : offset", 1, "far intra head stride")
    body = sub(body, "%c16_o = index.constant 16 : offset",
               "%c16_o = index.constant 8 : offset", 1, "far intra chunk stride")
    body = sub(body, "%c128_o = index.constant 128 : offset",
               "%c128_o = index.constant 64 : offset", 1, "far intra second-load offset")
    for probe in ("%c256_o = index.constant 128 : offset",
                  "%c16_o = index.constant 8 : offset",
                  "%c128_o = index.constant 64 : offset"):
        if body.count(probe) != 1:
            die("far: intra-geometry probe missing or duplicated: %s" % probe)
    for stale in ("%c256_o = index.constant 256 : offset",
                  "%c128_o = index.constant 128 : offset"):
        if stale in body:
            die("far: f16 intra constant survived: %s" % stale)
    for view, off, res in FAR_SITES:
        # the two view lines precede the two load lines; substitute each line
        # independently, counted
        body = sub(body,
                   "%" + view + " = buffer.view %arena[%" + off + "] : buffer -> view<8xf16>",
                   "%" + view + " = buffer.view %arena[%" + off + "] : buffer -> view<8xf8E4M3>",
                   1, "far view %s" % view)

        def repl(m, view=view, res=res):
            i = m.group("i")
            return (i + "%" + res + "_8 = vector.load %" + view +
                    "[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>\n" +
                    i + "%" + res + " = vector.extf %" + res + "_8 : vector<8xf8E4M3> to vector<8xf16>")
        body = rsub(body,
                    r"^(?P<i> *)%" + res + r" = vector\.load %" + view +
                    r"\[%c0\] : view<8xf16> -> vector<8xf16>$",
                    repl, 1, "far load %s" % res)
    return body


def q_ops(body, name):
    body = sub(body, "%pos_bytes = index.constant 2048 : offset",
               "%pos_bytes = index.constant 1024 : offset", 1, "%s pos_bytes" % name)
    body = sub(body, "%page_bytes = index.constant 32768 : offset",
               "%page_bytes = index.constant 16384 : offset", 1, "%s page_bytes" % name)
    for vname, off in (("kpg_far", "ko_far"), ("vpg_far", "vo_far"),
                       ("kpg_nr", "ko_nr"), ("vpg_nr", "vo_nr")):
        body = sub(body, "buffer.view %arena[%" + off + "] : buffer -> view<8x2x8x16x8xf16>",
                   "buffer.view %arena[%" + off + "] : buffer -> view<8x2x8x16x8xf8E4M3>",
                   1, "%s view %s" % (name, vname))
    # far-page loads: one K + one V
    for res, vv in (("kh_r", "kpg_far"), ("vh_r", "vpg_far")):
        def repl(m, res=res, vv=vv):
            i = m.group("i")
            return (i + "%" + res + "_8 = vector.load %" + vv +
                    "[%rb_i, %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3> -> vector<8xf8E4M3>\n" +
                    i + "%" + res + " = vector.extf %" + res + "_8 : vector<8xf8E4M3> to vector<8xf16>")
        body = rsub(body,
                    r"^(?P<i> *)%" + res + r" = vector\.load %" + vv +
                    r"\[%rb_i, %hf, %kh, %c, %c0\] : view<8x2x8x16x8xf16> -> vector<8xf16>$",
                    repl, 1, "%s far load %s" % (name, res))
    # nr-page loads: eight K + eight V, index registers %cr0..%cr7
    for res, vv in (("kh_nr", "kpg_nr"), ("vh_nr", "vpg_nr")):
        for n in range(8):
            s = str(n)

            def repl(m, res=res, vv=vv, s=s):
                i = m.group("i")
                return (i + "%" + res + "_" + s + "_8 = vector.load %" + vv +
                        "[%cr" + s + ", %hf, %kh, %c, %c0] : view<8x2x8x16x8xf8E4M3> -> vector<8xf8E4M3>\n" +
                        i + "%" + res + "_" + s + " = vector.extf %" + res +
                        "_" + s + "_8 : vector<8xf8E4M3> to vector<8xf16>")
            body = rsub(body,
                        r"^(?P<i> *)%" + res + "_" + s + r" = vector\.load %" + vv +
                        r"\[%cr" + s + r", %hf, %kh, %c, %c0\] : view<8x2x8x16x8xf16> -> vector<8xf16>$",
                        repl, 1, "%s nr load %s_%s" % (name, res, s))
    return body


# ---------------------------------------------------------------------------
# the full transform + verification
# ---------------------------------------------------------------------------
def do_transform(orig_text, storage_orig):
    counts.clear()
    text = orig_text
    lines0, spans0 = all_defs(orig_text)
    for name in CONVERTED:
        if name not in spans0:
            die("kernel not found in source: %s" % name)
    if "g_kv_offset" not in spans0:
        die("func.def @g_kv_offset not found")

    # 1. writers
    for name in WRITERS:
        text = transform_kernel(text, name, lambda b, n=name: writer_ops(b, n))

    # 2. flash readers
    for name, sites in FLASH:
        text = transform_kernel(text, name, lambda b, n=name, s=sites: flash_ops(b, n, s))

    # 3. decode readers
    for name, nblocks in DECODE:
        text = transform_kernel(text, name, lambda b, n=name, k=nblocks: decode_ops(b, n, k))

    # 4. inline paged readers
    text = transform_kernel(text, "g_ink_attention_flash2_far", far_ops)
    for name in ("g_ink_attn_split_span_q1", "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4"):
        text = transform_kernel(text, name, lambda b, n=name: q_ops(b, n))

    # 5. splice @g_kv_offset8 (verbatim @g_kv_offset, 1024) after the original
    hi = text.index("func.def inline @g_kv_offset(")
    hend = text.index("\n}", hi) + 2
    original_helper = text[hi:hend]
    if original_helper.count("index.constant 2048 : offset") != 1:
        die("original @g_kv_offset helper: expected one 2048 constant")
    helper = make_helper(original_helper)
    text = text[:hend] + "\n\n" + helper + text[hend:]
    counts["helper @g_kv_offset8 inserted"] = 1

    # 6. storage fork
    storage = storage_orig
    storage = sub(storage,
                  "// KV geometry: 16 planes (K and V per attention layer) of pool x 2048 bytes (F16 KV heads x head_dim).",
                  "// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes (fp8 E4M3 KV heads x head_dim).",
                  1, "storage comment")
    storage = sub(storage, "%kv_position_bytes = scalar.constant 2048 : i64",
                  "%kv_position_bytes = scalar.constant 1024 : i64", 1, "storage kv_position_bytes")
    storage = sub(storage, "%block_bytes = scalar.constant 32768 : i64",
                  "%block_bytes = scalar.constant 16384 : i64", 1, "storage block_bytes geometry[12]")
    for probe in ("%plane_count = scalar.constant 16 : i64",
                  "%draft_pos_bytes = scalar.constant 2048 : i64",
                  "%draft_block_bytes = scalar.constant 32768 : i64",
                  "%logit_region = scalar.constant 32768 : i64"):
        if storage.count(probe) != 1:
            die("storage: unchanged probe missing or duplicated: %s" % probe)

    verify(orig_text, text, storage_orig, storage)
    return text, storage


def verify(orig_text, text, storage_orig, storage):
    """Fail-closed structural cross-checks of the patched pair."""
    # --- def inventory: output == input + {@g_kv_offset8}; non-converted byte-identical
    o_lines, o_spans = all_defs(orig_text)
    n_lines, n_spans = all_defs(text)
    if len(o_spans) != 312:
        die("def inventory: expected 312 defs (248 kernel + 36 template + 28 func), parsed %d" % len(o_spans))
    added = set(n_spans) - set(o_spans)
    removed = set(o_spans) - set(n_spans)
    if added != {"g_kv_offset8"} or removed:
        die("def inventory: added=%s removed=%s" % (sorted(added), sorted(removed)))
    for name in o_spans:
        if name in CONVERTED or name == "g_kv_offset":
            # g_kv_offset is handled below: the new @g_kv_offset8 def is spliced
            # immediately after its closing brace, inside the span that runs to
            # the next def, so a span compare would see the splice, not a change.
            continue
        o = "\n".join(o_lines[o_spans[name][0]:o_spans[name][1]])
        n = "\n".join(n_lines[n_spans[name][0]:n_spans[name][1]])
        if o != n:
            die("protected body modified: %s" % name)
    counts["protected defs verified byte-identical"] = len(o_spans) - 1
    # the original @g_kv_offset helper block (def line through closing brace) must
    # be byte-identical
    o_hi = orig_text.index("func.def inline @g_kv_offset(")
    o_hend = orig_text.index("\n}", o_hi) + 2
    n_hi = text.index("func.def inline @g_kv_offset(")
    n_hend = text.index("\n}", n_hi) + 2
    if text[n_hi:n_hend] != orig_text[o_hi:o_hend]:
        die("original @g_kv_offset helper block modified")
    counts["original @g_kv_offset helper block byte-identical"] = 1
    # the new helper is the original with 2048->1024 and nothing else
    expect_helper = orig_text[o_hi:o_hend].replace(
        "func.def inline @g_kv_offset(", "func.def inline @g_kv_offset8(", 1
    ).replace("%position_bytes = index.constant 2048 : offset",
              "%position_bytes = index.constant 1024 : offset", 1)
    n_hi8 = text.index("func.def inline @g_kv_offset8(")
    n_hend8 = text.index("\n}", n_hi8) + 2
    if text[n_hi8:n_hend8] != expect_helper:
        die("@g_kv_offset8 is not the verbatim 1024 clone of @g_kv_offset")

    # --- drafter keeps the 2048 helper and no fp8 leakage
    for name in ("g_dsp_kv_store_paged", "g_dsp_attn_split_full"):
        b = body_of(text, name)
        if b.count("func.call @g_kv_offset(") != 1:
            die("drafter %s: expected exactly one @g_kv_offset call" % name)
        if b.count("index.constant 2048 : offset") != 1:
            die("drafter %s: 2048 position stride must survive" % name)
        if "@g_kv_offset8" in b:
            die("drafter %s: fp8 helper leaked into drafter body" % name)
    counts["drafter @g_kv_offset(2048) calls verified"] = 2
    v2 = body_of(text, "g_dsp_attn_split_full_v2")
    if "xf8E4M3" in v2 or "@g_kv_offset8" in v2:
        die("g_dsp_attn_split_full_v2: drafter region must stay f16/2048")
    counts["drafter v2 f16/2048 verified"] = 1

    # --- whole-program counts, expected values derived from the spec
    n_writers = len(WRITERS)
    n_flash_sites = sum(len(s) for _, s in FLASH)
    n_decode_blocks = sum(k for _, k in DECODE)
    n_inline = len(INLINE)
    n_calls = n_writers + n_flash_sites + len(DECODE)  # one @g_kv_offset8 call per kernel/site-group
    # per-q-kernel occurrences of the 5-d page view type: 4 view lines + 2 far loads
    # + 16 nr loads = 22; per-far-kernel occurrences of view<8xf16>: 4 views + 4 loads = 8
    n_q_occ = 22
    n_far_occ = 8
    o = orig_text.count
    checks = [
        ("@g_kv_offset( def+drafter calls", text.count("@g_kv_offset("), 1 + 2),
        ("@g_kv_offset8( def+calls", text.count("@g_kv_offset8("), 1 + n_calls),
        ("func.def inline @g_kv_offset8(", text.count("func.def inline @g_kv_offset8("), 1),
        ("index.constant 2048 : offset remaining", text.count("index.constant 2048 : offset"),
         o("index.constant 2048 : offset") - len(CONVERTED)),
        ("index.constant 1024 : offset", text.count("index.constant 1024 : offset"),
         o("index.constant 1024 : offset") + len(CONVERTED) + 1),
        ("index.constant 32768 : offset remaining", text.count("index.constant 32768 : offset"),
         o("index.constant 32768 : offset") - n_inline),
        ("index.constant 16384 : offset", text.count("index.constant 16384 : offset"),
         o("index.constant 16384 : offset") + n_inline),
        ("view<8x128xf16> remaining", text.count("view<8x128xf16>"),
         o("view<8x128xf16>") - 4 * n_flash_sites),
        ("view<8x128xf8E4M3>", text.count("view<8x128xf8E4M3>"), 4 * n_flash_sites),
        ("view<8x32x4xf16> remaining", text.count("view<8x32x4xf16>"),
         o("view<8x32x4xf16>") - 4 * n_decode_blocks - 4 * n_writers),
        ("view<8x32x4xf8E4M3>", text.count("view<8x32x4xf8E4M3>"),
         4 * n_decode_blocks + 4 * n_writers),
        ("view<8x2x8x16x8xf16> remaining", text.count("view<8x2x8x16x8xf16>"),
         o("view<8x2x8x16x8xf16>") - n_q_occ * (n_inline - 1)),
        ("view<8x2x8x16x8xf8E4M3>", text.count("view<8x2x8x16x8xf8E4M3>"),
         n_q_occ * (n_inline - 1)),
        ("view<8xf16> remaining", text.count("view<8xf16>"), o("view<8xf16>") - n_far_occ),
        ("view<8xf8E4M3>", text.count("view<8xf8E4M3>"), n_far_occ),
        ("vector<16xf8E4M3>", text.count("vector<16xf8E4M3>"), 4 * n_flash_sites),
        ("vector<4xf8E4M3>", text.count("vector<4xf8E4M3>"),
         4 * n_decode_blocks + 4 * n_writers),
        ("vector<8xf8E4M3>", text.count("vector<8xf8E4M3>"),
         2 * 4 + 2 * 18 * (n_inline - 1)),
        ("writer fptrunc K e4m3", text.count("vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>"),
         n_writers),
        ("writer fptrunc V e4m3", text.count("vector.fptrunc %vout : vector<4xf32> to vector<4xf8E4M3>"),
         n_writers),
        # far intra-geometry: halved trio present once each program-wide, f16 trio gone
        ("far intra c256_o=128", text.count("%c256_o = index.constant 128 : offset"), 1),
        ("far intra c16_o=8", text.count("%c16_o = index.constant 8 : offset"), 1),
        ("far intra c128_o=64", text.count("%c128_o = index.constant 64 : offset"), 1),
        ("far intra c256_o=256 gone", text.count("%c256_o = index.constant 256 : offset"), 0),
        ("far intra c128_o=128 gone", text.count("%c128_o = index.constant 128 : offset"), 0),
    ]
    for label, got, want in checks:
        if got != want:
            die("program check %s: expected %d, found %d" % (label, want, got))
        counts["check: " + label] = got

    # --- storage counts
    os_ = storage_orig.count
    schecks = [
        ("scalar.constant 2048 : i64 remaining", storage.count("scalar.constant 2048 : i64"),
         os_("scalar.constant 2048 : i64") - 1),
        ("scalar.constant 1024 : i64", storage.count("scalar.constant 1024 : i64"),
         os_("scalar.constant 1024 : i64") + 1),
        ("scalar.constant 32768 : i64 remaining", storage.count("scalar.constant 32768 : i64"),
         os_("scalar.constant 32768 : i64") - 1),
        ("scalar.constant 16384 : i64", storage.count("scalar.constant 16384 : i64"),
         os_("scalar.constant 16384 : i64") + 1),
    ]
    for label, got, want in schecks:
        if got != want:
            die("storage check %s: expected %d, found %d" % (label, want, got))
        counts["check: " + label] = got


def main():
    selftest = "--selftest" in sys.argv
    src_sha = sha256_of(SRC)
    sto_sha = sha256_of(STORAGE_SRC)
    if src_sha != PIN_SRC:
        die("input identity: %s sha256 %s != pinned %s" % (SRC, src_sha, PIN_SRC))
    if sto_sha != PIN_STORAGE:
        die("input identity: %s sha256 %s != pinned %s" % (STORAGE_SRC, sto_sha, PIN_STORAGE))

    orig_text = SRC.read_text()
    storage_orig = STORAGE_SRC.read_text()
    text, storage = do_transform(orig_text, storage_orig)
    counts_after_transform = dict(counts)

    if selftest:
        scratch = pathlib.Path(tempfile.mkdtemp(prefix="rebase-selftest-", dir=str(HERE)))
        (scratch / "llm.rebase-fp8.loom").write_text(text)
        (scratch / "storage.rebase-fp8.loom").write_text(storage)
        # negative test A: a corrupted site must fail closed
        mutated = orig_text.replace(
            "%k_off_p0 = func.call @g_kv_offset(%origins, %row, %kp_p0, %blocks, %k_plane, %pool)",
            "%k_off_p0 = func.call @g_kv_offsetX(%origins, %row, %kp_p0, %blocks, %k_plane, %pool)", 1)
        if mutated == orig_text:
            die("selftest negative A: mutation did not apply")
        try:
            do_transform(mutated, storage_orig)
            die("selftest negative A: corrupted site did NOT fail closed")
        except SystemExit as e:
            print("negative A (corrupted ts2 site) failed closed as required: %s" % e)
        # negative test B: re-applying to the output must fail closed
        try:
            do_transform(text, storage)
            die("selftest negative B: re-apply did NOT fail closed")
        except SystemExit as e:
            print("negative B (re-apply to output) failed closed as required: %s" % e)
        # negative test C: a corrupted far intra-geometry constant must fail closed
        mutated_c = orig_text.replace(
            "    %c256_o = index.constant 256 : offset",
            "    %c256_o = index.constant 257 : offset", 1)
        if mutated_c == orig_text:
            die("selftest negative C: mutation did not apply")
        try:
            do_transform(mutated_c, storage_orig)
            die("selftest negative C: corrupted far intra site did NOT fail closed")
        except SystemExit as e:
            print("negative C (corrupted far intra constant) failed closed as required: %s" % e)
        # negative test D: a corrupted q1 page-view line must fail closed
        mutated_d = orig_text.replace(
            "buffer.view %arena[%ko_far] : buffer -> view<8x2x8x16x8xf16>",
            "buffer.view %arena[%ko_far] : buffer -> view<8x2x8x16x8xbf16>", 1)
        if mutated_d == orig_text:
            die("selftest negative D: mutation did not apply")
        try:
            do_transform(mutated_d, storage_orig)
            die("selftest negative D: corrupted q1 site did NOT fail closed")
        except SystemExit as e:
            print("negative D (corrupted q1 page view) failed closed as required: %s" % e)
        print("selftest scratch: %s" % scratch)
        print("counts:")
        for k in sorted(counts_after_transform):
            print("  %-58s %d" % (k, counts_after_transform[k]))
        print("SELFTEST PASS")
        return

    OUT_LLM.parent.mkdir(parents=True, exist_ok=True)
    COUNTS_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_LLM.write_text(text)
    OUT_STORAGE.write_text(storage)
    COUNTS_JSON.write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n")
    print("counts:")
    for k in sorted(counts):
        print("  %-58s %d" % (k, counts[k]))
    print("converted kernels: %d (writers %d, flash-reader defs %d, decode-reader defs %d, inline-reader defs %d)"
          % (len(CONVERTED), len(WRITERS), len(FLASH), len(DECODE), len(INLINE)))
    print("wrote %s (%d B) sha256 %s" % (OUT_LLM, OUT_LLM.stat().st_size, sha256_of(OUT_LLM)))
    print("wrote %s (%d B) sha256 %s" % (OUT_STORAGE, OUT_STORAGE.stat().st_size, sha256_of(OUT_STORAGE)))
    print("wrote %s" % COUNTS_JSON)


if __name__ == "__main__":
    main()