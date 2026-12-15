#!/usr/bin/env python3
"""mkw6d.py — W6-D: O1 phase-1 on a copy of the monolith (FK1 family).

Lane W6-D, 2026-12-15. Reads (READ ONLY):
    /home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom
Writes (all under this dir):
    fk1_commit_standalone.loom   FK1-as-designed kernel + helpers (compile iteration;
                                 REFUTED race, see NOTES-premises.md §3 — not shipped)
    fk1_standalone.loom          FK1-lite kernel (stat+add fusion, sound) + helpers
    base_stat_assume.loom        g_ink_sconv_stat_c2304 with the program's own
                                 [0,1048576) chan_off assume inserted (base metrics only)
    base_commit_assume.loom      g_ink_sconv_commit_cap_c2304, same treatment
    casper-deployed.w6d-o1.loom  the patched monolith (FK1-lite; deploy candidate)

What it builds
--------------
FK1-as-designed `g_ink_sconv_stat_add_commit_c2304_t4` (DESIGN.md §5.1): grid
(t+spans, 9) x 256; conv+add arm x<t (stat_c2304 body verbatim + optional in-register
residual add), commit arm x>=t (commit_cap_c2304 body verbatim, span = x - t).
BUILT AND COMPILED HERE as the metrics/refutation artifact. NOT shipped: the conv arm
reads the arena reader slot while the commit arm writes the writer slot in the SAME
launch, and g_gdn_slots (:18016) makes reader == writer whenever start != fork
(non-fork = the common decode regime; in-tree confirmations: g_ink_sconv_replay_all's
"reader == writer in-place safe!" comment :21012, sconvt16 gen_sconvt_inputs.py:19-21
"at_fork=0 so reader=writer", and sconvt16's refusal of the one-launch form).

FK1-lite `g_ink_sconv_stat_add_c2304_t4` (the sound phase-1 shape): grid (t, 9) x 256;
stat_c2304 body verbatim + `%add_on` flag: use_add -> out = res_in + conv (the removed
g_ink_add's exact operation, a+b with a=res_in), else out = conv; dead-token
else-branch mirrors both originals (stat writes 0; add computes res_in + 0). Commit
stays the untouched, separately ordered commit_cap_c2304 launch. This is the shape the
shipped advance band already runs (g_ink_sconvt_stat_add_c2304, :22133).

Site rewrite (FK1-lite patch): inside @llm_verify (pristine 66599-81623) only, per
visit N (0..47): the attn-post block [stat(off_ap) ; commit(off_ap) ; [add]] and the
ffn-post block [stat(off_fp) ; commit(off_fp) ; add] have their stat line replaced by
one FK1-lite launch and their add line removed (280 -> 192 launches: 96 fused + 96
untouched commits; the 8 direct-write visits, detected structurally by the stat line's
out arg %ffn_inp, pass add_on=0 and keep out=%ffn_inp). Every site's args are extracted
from the pristine text by regex (never retyped); every substitution asserts its count.

The kernel bodies are extracted text-exact by brace matching; the two FK1 arms are
renamed mechanically (SSA names are unique per kernel scope, sconvt16 NOTES finding 3)
with a KEEP whitelist for the launch params and the shared prologue names.
"""
import hashlib, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom"
PIN = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"

lines = open(SRC).read().split("\n")
sha = hashlib.sha256("\n".join(lines).encode()).hexdigest()
assert sha == PIN, f"monolith changed: {sha} != {PIN}"

# ---------------------------------------------------------------- extraction
def find_def(name, kind="kernel.def export"):
    pat = f'{kind}("{name}")' if kind == "kernel.def export" else f"{kind} @{name}"
    hits = [i for i, l in enumerate(lines) if pat in l]
    assert len(hits) == 1, (name, len(hits))
    return hits[0]

def kernel_span(name):
    """(def_idx, launch_idx, body_start, body_end) — body = lines[body_start:body_end],
    body_end is the '}' closing the launch body (brace-matched from the '} launch(' line)."""
    d = find_def(name)
    li = None
    for i in range(d, d + 12):
        if lines[i].startswith("} launch("):
            li = i
            break
    assert li is not None, name
    depth = 0
    for i in range(d, li + 1):
        depth += lines[i].count("{") - lines[i].count("}")
    assert depth == 1, (name, depth)  # the def's '{' is still open; it is the body now
    for i in range(li + 1, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0:
            assert lines[i] == "}", repr(lines[i])
            return d, li, li + 1, i
    raise AssertionError(f"unbalanced body for {name}")

def grab_body(name):
    d, li, bs, be = kernel_span(name)
    body = "\n".join(lines[bs:be])
    assert "kernel.return" in body, name
    return body

def grab_func(name):
    d = find_def(name, "func.def inline")
    depth = 0
    for i in range(d, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0 and i > d:
            assert lines[i] == "}", repr(lines[i])
            return "\n".join(lines[d:i + 1])  # include the closing brace
    raise AssertionError(name)

STAT = "g_ink_sconv_stat_c2304"
COMMIT = "g_ink_sconv_commit_cap_c2304"
CAST = "  %chan_off = index.cast %chan_off_arg : index to offset\n"
stat_body = grab_body(STAT)
commit_body = grab_body(COMMIT)
assert stat_body.count(CAST) == 1 and commit_body.count(CAST) == 1
gdn_slots = grab_func("g_gdn_slots")
gdn_span = grab_func("g_gdn_span")

# ---------------------------------------------------------------- renaming
KEEP = {
    # launch params (FK1 union ABI)
    "tokens_arg", "spans_arg", "layer_arg", "chan_off_arg", "add_on_arg",
    "metadata", "info", "origins", "arena", "cur", "weight", "res_in", "out", "cap",
    # shared prologue names (defined once, before the arms)
    "tokens", "spans", "layer", "chan_off", "chan_off_b", "token_id", "thread_id",
    "thread", "zero", "zero_f", "c0_i32", "c256", "cC", "use_add", "is_conv",
}

def rename_ssa(text, sfx):
    def rep(m):
        n = m.group(1)
        return "%" + n if n in KEEP else "%" + n + sfx
    return re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)", rep, text)

def strip_keep_defs(text, names):
    """Remove prologue lines redefining KEEP names; each must appear at most once."""
    out, removed = [], []
    for l in text.split("\n"):
        s = l.strip()
        hit = next((n for n in names if s.startswith(f"%{n} =")), None)
        if hit:
            assert hit not in removed, hit
            removed.append(hit)
        else:
            out.append(l)
    assert set(removed) <= set(names), (removed, names)
    return "\n".join(out), removed

SHARED_DROP = ["tokens", "spans", "layer", "chan_off", "token_id", "thread_id", "thread",
               "zero", "c0_i32", "zero_f", "c256", "cC"]

def prep(text, sfx):
    stripped, removed = strip_keep_defs(text, SHARED_DROP)
    return rename_ssa(stripped, sfx), removed

stat_ren, stat_removed = prep(stat_body, "_a")
commit_ren, commit_removed = prep(commit_body, "_b")
assert set(stat_removed) == set(SHARED_DROP), stat_removed
assert set(commit_removed) == set(SHARED_DROP) - {"token_id"}, commit_removed  # commit has no %token_id (it defines %span_id)

# commit arm: span id becomes x - t
old_span = "  %span_id_b = kernel.workgroup.id<x> : index\n"
new_span = "  %span_id_b = index.sub %token_id, %tokens : index\n"
assert commit_ren.count(old_span) == 1
commit_ren = commit_ren.replace(old_span, new_span)

# ---------------------------------------------------------------- fused-add edit
def fuse_add(text, sfx):
    old = (f"    view.store %y{sfx}, %out_view{sfx}[%token{sfx}, %ch{sfx}] : f32, view<[%tokens]x2304xf32>\n"
           f"  }} else {{\n"
           f"    scf.if %in_c{sfx} {{\n"
           f"      %chz{sfx} = index.assume %c_raw{sfx} [range(%c_raw{sfx}, 0, 2303)] : index\n"
           f"      view.store %zero_f, %out_view{sfx}[%token{sfx}, %chz{sfx}] : f32, view<[%tokens]x2304xf32>\n"
           f"    }}\n"
           f"  }}")
    new = (f"    scf.if %use_add {{\n"
           f"      %ain{sfx} = view.load %ain_view{sfx}[%token{sfx}, %ch{sfx}] : view<[%tokens]x2304xf32> -> f32\n"
           f"      %ys{sfx} = scalar.addf %ain{sfx}, %y{sfx} : f32\n"
           f"      view.store %ys{sfx}, %out_view{sfx}[%token{sfx}, %ch{sfx}] : f32, view<[%tokens]x2304xf32>\n"
           f"    }} else {{\n"
           f"      view.store %y{sfx}, %out_view{sfx}[%token{sfx}, %ch{sfx}] : f32, view<[%tokens]x2304xf32>\n"
           f"    }}\n"
           f"  }} else {{\n"
           f"    scf.if %in_c{sfx} {{\n"
           f"      %chz{sfx} = index.assume %c_raw{sfx} [range(%c_raw{sfx}, 0, 2303)] : index\n"
           f"      scf.if %use_add {{\n"
           f"        %ainz{sfx} = view.load %ain_view{sfx}[%token{sfx}, %chz{sfx}] : view<[%tokens]x2304xf32> -> f32\n"
           f"        %ys0{sfx} = scalar.addf %ainz{sfx}, %zero_f : f32\n"
           f"        view.store %ys0{sfx}, %out_view{sfx}[%token{sfx}, %chz{sfx}] : f32, view<[%tokens]x2304xf32>\n"
           f"      }} else {{\n"
           f"        view.store %zero_f, %out_view{sfx}[%token{sfx}, %chz{sfx}] : f32, view<[%tokens]x2304xf32>\n"
           f"      }}\n"
           f"    }}\n"
           f"  }}")
    assert text.count(old) == 1, "fuse-add tail not found"
    text = text.replace(old, new)
    ov = f"  %out_view{sfx} = buffer.view %out[%zero] : buffer -> view<[%tokens]x2304xf32>\n"
    assert text.count(ov) == 1
    text = text.replace(ov, ov + f"  %ain_view{sfx} = buffer.view %res_in[%zero] : buffer -> view<[%tokens]x2304xf32>\n")
    return text

stat_ren = fuse_add(stat_ren, "_a")     # FK1-as-designed conv arm
commit_ren_noret = commit_ren
assert commit_ren.rstrip().endswith("kernel.return")
commit_ren = commit_ren.rstrip()[: -len("kernel.return")].rstrip("\n")  # arm body: no return (the kernel provides one)
assert stat_ren.rstrip().endswith("kernel.return")
stat_ren = stat_ren.rstrip()[: -len("kernel.return")].rstrip("\n")      # same for the conv arm
stat_lite, _ = prep(stat_body, "_s")
stat_lite = fuse_add(stat_lite, "_s")   # FK1-lite (keeps its own kernel.return)

# ---------------------------------------------------------------- kernels
PROLOGUE = """  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index
  %spans = index.assume %spans_arg [range(%spans_arg, 1, 8192)] : index
  %layer = index.assume %layer_arg [range(%layer_arg, 0, 47)] : index
  // W6-D: the TARGET/005 fix DESIGN.md §6 names — the program's own assume convention
  // (g_ink_sconvt_stat_add_c2304 :22136) before the index.cast to offset.
  %chan_off_b = index.assume %chan_off_arg [range(%chan_off_arg, 0, 1048576)] : index
  %chan_off = index.cast %chan_off_b : index to offset
  %token_id = kernel.workgroup.id<x> : index
  %thread_id = kernel.workitem.id<x> : index
  %thread = index.assume %thread_id [range(%thread_id, 0, 255)] : index
  %zero = index.constant 0 : offset
  %c0_i32 = scalar.constant 0 : i32
  %zero_f = scalar.constant 0.0 : f32
  %c256 = index.constant 256 : index
  %cC = index.constant 2304 : index
  %use_add = scalar.cmpi ne, %add_on_arg, %c0_i32 : i32
"""

FK1_COMMIT = f"""kernel.def export("g_ink_sconv_stat_add_commit_c2304_t4") @g_ink_sconv_stat_add_commit_c2304_t4(%tokens: index, %spans: index) {{
  %c1 = index.constant 1 : index
  %c256 = index.constant 256 : index
  %c9 = index.constant 9 : index
  %grid_x = index.add %tokens, %spans : index
  kernel.launch.config workgroups(%grid_x, %c9, %c1) workgroup_size(%c256, %c1, %c1) : index
}} launch(%tokens_arg: index, %spans_arg: index, %layer_arg: index, %chan_off_arg: index, %add_on_arg: i32,
         %metadata: buffer, %info: buffer, %origins: buffer, %arena: buffer,
         %cur: buffer, %weight: buffer, %res_in: buffer, %out: buffer, %cap: buffer) {{
// W6-D FK1-as-designed (DESIGN.md §5.1). BUILT FOR METRICS + REFUTATION ONLY — do not ship:
// the conv arm (x < t) reads the arena reader slot and the commit arm (x >= t) writes the
// arena writer slot in the SAME launch; g_gdn_slots makes reader == writer whenever
// start != fork (the common decode regime), so the arms race on the history rows. See
// NOTES-premises.md §3. The sound phase-1 kernel is g_ink_sconv_stat_add_c2304_t4 below.
{PROLOGUE}  %is_conv = index.cmp ult, %token_id, %tokens : index
  scf.if %is_conv {{
{stat_ren}
  }} else {{
{commit_ren}
  }}
  kernel.return
}}
"""

FK1_LITE_HEAD = f"""kernel.def export("g_ink_sconv_stat_add_c2304_t4") @g_ink_sconv_stat_add_c2304_t4(%tokens: index) {{
  %c1 = index.constant 1 : index
  %c256 = index.constant 256 : index
  %cblocks = index.constant 9 : index
  kernel.launch.config workgroups(%tokens, %cblocks, %c1) workgroup_size(%c256, %c1, %c1) : index
}} launch(%tokens_arg: index, %spans_arg: index, %layer_arg: index, %chan_off_arg: index, %add_on_arg: i32,
         %metadata: buffer, %info: buffer, %origins: buffer, %arena: buffer,
         %cur: buffer, %weight: buffer, %res_in: buffer, %out: buffer) {{
// W6-D FK1-lite (the sound phase-1 shape): g_ink_sconv_stat_c2304's body verbatim plus the
// removed g_ink_add's operation in-register. %add_on = 1 (40 attn-post + 48 ffn-post sites):
// live tokens store res_in + conv, dead tokens store res_in + 0 — the exact pair of values the
// separate stat (0 for dead) + add (a + b) launches produced, in the same order. %add_on = 0
// (the 8 direct-write visits): store conv / 0, exactly g_ink_sconv_stat_c2304. The conv-state
// commit stays the untouched, separately ordered g_ink_sconv_commit_cap_c2304 launch: the
// arena reader-slot read and writer-slot write are NOT in this launch (NOTES-premises.md §3).
// The fusion shape is the one the shipped advance band already runs
// (g_ink_sconvt_stat_add_c2304, :22133).
{PROLOGUE}"""
FK1_LITE = FK1_LITE_HEAD + "\n" + stat_lite + "\n}\n"

HDR = ("// W6-D standalone compile-iteration copy: helpers + the kernel only.\n"
       f"// Extracted from casper-deployed.loom (sha256 {PIN[:16]}...). Helpers text-exact.\n\n")
open(os.path.join(HERE, "fk1_commit_standalone.loom"), "w").write(
    HDR + gdn_slots + "\n\n" + gdn_span + "\n\n" + FK1_COMMIT)
# FK1-as-designed v2: the cap-branch div must use the prologue's ASSUMED chan_off value —
# the raw %chan_off_arg fails TARGET/003 (amdgpu.address.u32) under gfx1201 root-compile,
# and the BASE kernel g_ink_sconv_commit_cap_c2304 fails the same way (build/base_commit.log):
# the obstacle is inherited, not introduced. One-line deviation from the verbatim body,
# documented here and in BUILD.md.
FK1_COMMIT_V2 = FK1_COMMIT.replace(
    "%ch_base_b = index.div %chan_off_arg, %c12_b",
    "%ch_base_b = index.div %chan_off_b, %c12_b")
assert FK1_COMMIT_V2 != FK1_COMMIT
open(os.path.join(HERE, "fk1_commit_v2_standalone.loom"), "w").write(
    HDR + gdn_slots + "\n\n" + gdn_span + "\n\n" + FK1_COMMIT_V2)
open(os.path.join(HERE, "fk1_standalone.loom"), "w").write(
    HDR + gdn_slots + "\n\n" + gdn_span + "\n\n" + FK1_LITE)

# ------------------------------------------- base kernels with the assume fix (metrics only)
def assume_patched(name, out):
    d, li, bs, be = kernel_span(name)
    body = "\n".join(lines[bs:be])
    new = ("  %chan_off_b = index.assume %chan_off_arg [range(%chan_off_arg, 0, 1048576)] : index\n"
           "  %chan_off = index.cast %chan_off_b : index to offset\n")
    body = body.replace(CAST, new)
    assert body.count(new) == 1
    txt = "\n".join(lines[d:bs]) + "\n" + body + "\n}\n"
    open(os.path.join(HERE, out), "w").write(
        "// W6-D base-metrics extraction: helpers + text-exact kernel + the program's own\n"
        "// [0,1048576) chan_off assume (sconvt16 NOTES finding 2 convention).\n"
        "// Metrics receipt only — not a ship artifact.\n\n"
        + gdn_slots + "\n\n" + gdn_span + "\n\n" + txt)

assume_patched(STAT, "base_stat_assume.loom")
assume_patched(COMMIT, "base_commit_assume.loom")

# ---------------------------------------------------------------- site rewrite (FK1-lite patch)
R1A, R1B = 66599, 81623  # @llm_verify, 1-based inclusive
region = lines[R1A - 1:R1B]

def ridx(pat, what, expect=1):
    hits = [i for i, l in enumerate(region) if re.search(pat, l)]
    assert len(hits) == expect, f"{what}: expected {expect}, found {len(hits)}"
    return hits

TYPE13 = "[index](index, index, index, index, i32, buffer, buffer, buffer, buffer, buffer, view<36864xi8>, buffer, buffer)"

n_fused = n_direct = 0
for N in range(48):
    # ---- attn-post block
    ap_stat, = ridx(rf"^    kernel\.launch @g_ink_sconv_stat_c2304\[%t\]\(%t, %spans, %slot_{N}, %off_ap, %metadata, %info, %origins, %arena, %y, %apconv_{N}, (%y2|%ffn_inp)\) : ", f"ap stat v{N}")
    ap_out = re.search(rf"%apconv_{N}, (%y2|%ffn_inp)\)", region[ap_stat]).group(1)
    ap_commit = ap_stat + 1
    assert re.match(rf"^    kernel\.launch @g_ink_sconv_commit_cap_c2304\[%spans\]\(%t, %spans, %slot_{N}, %off_ap, %metadata, %origins, %arena, %y, %sc_cap\)", region[ap_commit]), f"ap commit v{N}"
    if ap_out == "%y2":
        ap_add = ap_commit + 1
        assert re.match(r"^    kernel\.launch @g_ink_add\[%t\]\(%t, %x, %y2, %ffn_inp\) : ", region[ap_add]), f"ap add v{N}"
        addon, res_in, out = "%one_i32", "%x", "%ffn_inp"
    else:
        assert region[ap_commit + 1].strip() == "}", f"ap direct-write v{N}: next line not block end"
        addon, res_in, out = "%zero_i32", "%y2", "%ffn_inp"
        n_direct += 1
    # ---- ffn-post block (always add)
    fp_stat, = ridx(rf"^    kernel\.launch @g_ink_sconv_stat_c2304\[%t\]\(%t, %spans, %slot_{N}, %off_fp, %metadata, %info, %origins, %arena, %y, %fpconv_{N}, %y2\) : ", f"fp stat v{N}")
    fp_commit = fp_stat + 1
    assert re.match(rf"^    kernel\.launch @g_ink_sconv_commit_cap_c2304\[%spans\]\(%t, %spans, %slot_{N}, %off_fp, %metadata, %origins, %arena, %y, %sc_cap\)", region[fp_commit]), f"fp commit v{N}"
    fp_add = fp_commit + 1
    assert re.match(r"^    kernel\.launch @g_ink_add\[%t\]\(%t, %ffn_inp, %y2, %x\) : ", region[fp_add]), f"fp add v{N}"
    # ---- step-header cross-check (nearest header above the attn-post stat)
    head = None
    for i in range(ap_stat, -1, -1):
        m2 = re.search(r"==== step (\d+) \(phys blk\.\d+, pass -?\d+, (FULL|SWA),", region[i])
        if m2:
            head = m2
            break
    assert head is not None and int(head.group(1)) == N, f"visit {N}: header mismatch {head}"
    # ---- substitutions, bottom-up (fp block after ap block) so indices stay valid.
    # The commit line is NEVER touched: only the stat line becomes the fused launch
    # (as two lines: comment + launch) and the add line is deleted.
    fused_fp = (f"    // W6-D FK1-lite: stat+add of this site in ONE launch (was g_ink_sconv_stat_c2304 + g_ink_add);\n"
                f"    // the commit launch below is untouched and stays ordered after it.\n"
                f"    kernel.launch @g_ink_sconv_stat_add_c2304_t4[%t](%t, %spans, %slot_{N}, %off_fp, %one_i32, %metadata, %info, %origins, %arena, %y, %fpconv_{N}, %ffn_inp, %x) : {TYPE13}")
    del region[fp_add]
    region[fp_stat:fp_stat + 1] = fused_fp.split("\n")
    if ap_out == "%y2":
        del region[ap_add]
        fused_ap = (f"    // W6-D FK1-lite: stat+add of this site in ONE launch (was g_ink_sconv_stat_c2304 + g_ink_add);\n"
                    f"    // the commit launch below is untouched and stays ordered after it.\n"
                    f"    kernel.launch @g_ink_sconv_stat_add_c2304_t4[%t](%t, %spans, %slot_{N}, %off_ap, %one_i32, %metadata, %info, %origins, %arena, %y, %apconv_{N}, %x, %ffn_inp) : {TYPE13}")
        region[ap_stat:ap_stat + 1] = fused_ap.split("\n")
    else:
        fused_ap = (f"    // W6-D FK1-lite: direct-write visit (no residual add): stat body with add_on=0, out=%ffn_inp;\n"
                    f"    // %res_in=%y2 is bound but never loaded (add_on=0). The commit launch below is untouched.\n"
                    f"    kernel.launch @g_ink_sconv_stat_add_c2304_t4[%t](%t, %spans, %slot_{N}, %off_ap, %zero_i32, %metadata, %info, %origins, %arena, %y, %apconv_{N}, %y2, %ffn_inp) : {TYPE13}")
        region[ap_stat:ap_stat + 1] = fused_ap.split("\n")
    n_fused += 2

assert n_fused == 96 and n_direct == 8, (n_fused, n_direct)

# ---- post-rewrite counts inside the region
txt = "\n".join(region)
assert txt.count("kernel.launch @g_ink_sconv_stat_add_c2304_t4") == 96
assert txt.count("kernel.launch @g_ink_sconv_commit_cap_c2304") == 96
assert txt.count("kernel.launch @g_ink_sconv_stat_c2304") == 0
assert txt.count("kernel.launch @g_ink_add[") == 0
assert txt.count(", %off_ap, %zero_i32, %metadata") == 8
assert txt.count(", %off_ap, %one_i32, %metadata") == 40
assert txt.count(", %off_fp, %one_i32, %metadata") == 48

# ---- assemble: insert the FK1-lite kernel def after commit_cap_c2304's closing brace
d, li, bs, be = kernel_span(COMMIT)
assert lines[be] == "}", repr(lines[be])
INS = ["", FK1_LITE.rstrip("\n"), ""]
out_lines = lines[:be + 1] + INS + lines[be + 1:]
off = len(INS)  # the insertion is before the region; shift its slice by off
assert out_lines[R1A - 1 + off:R1A + off] == lines[R1A - 1:R1A], "region offset wrong"
out_lines[R1A - 1 + off:R1B + off] = region
open(os.path.join(HERE, "casper-deployed.w6d-o1.loom"), "w").write("\n".join(out_lines))

print(f"FK1-lite: {n_fused} launches (88 add_on=1, 8 add_on=0 direct-write); "
      f"commit_cap_c2304 untouched x96; stat_c2304/g_ink_add x0 in @llm_verify")
print("ledger: 667 -> 579 (FK1-lite, -88). FK1-as-designed 667 -> 483 is REFUTED (arena race).")
print("wrote fk1_commit_standalone.loom, fk1_standalone.loom, base_stat_assume.loom,")
print("      base_commit_assume.loom, casper-deployed.w6d-o1.loom")