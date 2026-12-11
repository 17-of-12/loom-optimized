#!/usr/bin/env python3
"""Build variant.loom from base.loom for C1 rel-bias hoist (zero-ABI design).

Design: the relative bias in these kernels is  dot(r16[tok,hd], table[dist])
where table is the 1024x16 f32 rope table held at the start of the %rel_bias
buffer (64 KiB) and r16 is loaded per (token, head) from %r_in.  C1 hoists the
per-key dot out of the inner loop into a precomputed slab:

    slab[tok, hd, d] = dot(r16[tok,hd], table[d])                    (V1 kernels)
    slab[tok, hd, d] = log2e * dot(r16[tok,hd], table[d])            (V2 q1/q2/q4)

The slab lives INSIDE the %rel_bias buffer at fixed offset 65536 (right after
the table), so no kernel signature changes: the 9 attention kernels keep their
exact launch ABI (no cascade through the fallback orchestrator), and the host
simply allocates the rel_bias buffer as table + slab.

Two new producer kernels (no callers, free signatures) fill the slab region:
  g_ink_attn_rel_slab        (V1: vector dotf, one d per lane, 32-step loop)
  g_ink_attn_rel_slab_log2   (V2: log2e-scaled, 16-dim scalar butterfly, serial d)
  launch args: (tokens, info, r_in, table, rel_bias)
  table      = input  65536 B   (1024x16 f32)
  rel_bias   = output 65536 + tokens*24*1024*4 B (slab written at offset 65536)

Every edit is an exact text match with an expected occurrence count;
any mismatch aborts.
"""
import sys, re, hashlib

BASE = "/home/user/austinsr/wt/c1/tools/c2/c1-relbias-20261210/programs/base.loom"
OUT = "/home/user/austinsr/wt/c1/tools/c2/c1-relbias-20261210/programs/variant.loom"

SLAB_BASE = 65536  # bytes; 1024*16*4, the rope table region

KERNELS = [
    # (name, indent of launch-body lines, v1 sites (suffix), tokvars per site)
    ("g_ink_attn_split_swa",        "        ", ["swa"],       ["tok"]),
    ("g_ink_attn_split",            "        ", [""],            ["tok"]),
    ("g_ink_attn_split_span",       "          ", [f"_{i}" for i in range(4)], [f"tok_{i}" for i in range(4)]),
    ("g_ink_attn_split_span_q1",    "          ", None,          None),
    ("g_ink_attn_split_span_q2",    "          ", None,          None),
    ("g_ink_attn_split_span_q4",    "          ", None,          None),
    ("g_ink_attn_split_swa_span",   "          ", [f"_{i}" for i in range(4)], [f"tok_{i}" for i in range(4)]),
    ("g16_ink_attn_split_listed",   "          ", [""],          ["token"]),
    ("g16_ink_attn_split_listed_swa","          ", [""],         ["token"]),
]

def kernel_block(text, name):
    m = text.find(f'kernel.def export("{name}")')
    if m < 0:
        sys.exit(f"kernel {name} not found")
    i = text.find("\nkernel.def ", m + 10)
    end = i if i >= 0 else len(text)
    return m, end, text[m:end]

def v1_swa_site(block):
    """split_swa: bias is %bv load + %rb dotf, no scf.yield (value used directly)."""
    pat = re.compile(
        rf"^(?P<ind>[ \t]*)%bv = vector\.load %rbv\[%db, %c0\] : view<1024x16xf32> -> vector<16xf32>\n"
        rf"[ \t]*%rb = vector\.dotf<reassoc\|contract> %r16, %bv, %zero_f : vector<16xf32>, vector<16xf32>, f32\n",
        re.M)
    new = rf"\g<ind>%rb = view.load %slab_v[%tok, %hd, %db] : view<[%tokens]x24x1024xf32> -> f32\n"
    out, n = pat.subn(new, block)
    if n != 1:
        sys.exit(f"V1 SWA SITE FAIL: {n} matches")
    return out

def v1_site(block, s, tokvar):
    """Replace the 3-line in-loop bias (bv load + dotf + yield) at site s."""
    pat = re.compile(
        rf"^(?P<ind>[ \t]*)%bv{s} = vector\.load %rbv\[%db{s}, %c0\] : view<1024x16xf32> -> vector<16xf32>\n"
        rf"[ \t]*%rd{s} = vector\.dotf<reassoc\|contract> %r16{s}, %bv{s}, %zero_f : vector<16xf32>, vector<16xf32>, f32\n"
        rf"[ \t]*scf\.yield %rd{s} : f32\n",
        re.M)
    new = (rf"\g<ind>%rd{s} = view.load %slab_v[%{tokvar}, %hd, %db{s}] : view<[%tokens]x24x1024xf32> -> f32\n"
           rf"\g<ind>scf.yield %rd{s} : f32\n")
    out, n = pat.subn(new, block)
    if n != 1:
        sys.exit(f"V1 SITE FAIL {s!r} ({tokvar}): {n} matches")
    return out

def v2_site(block, s, q):
    """Replace the 11-line in-loop bias (rbe..yield) at site {s} (suffix {q}_{k})."""
    pat = re.compile(
        rf"^(?P<ind>[ \t]*)%rbe_{s} = view\.load %rbv\[%db_{s}, %c\] : view<1024x16xf32> -> f32\n"
        rf"(?:[ \t]*%[^\n]*\n){{9}}"
        rf"[ \t]*scf\.yield %s_rb_{s} : f32\n",
        re.M)
    new = (rf"\g<ind>%s_rb_{s} = view.load %slab_v[%tok_{q}, %hd, %db_{s}] : view<[%tokens]x24x1024xf32> -> f32\n"
           rf"\g<ind>scf.yield %s_rb_{s} : f32\n")
    out, n = pat.subn(new, block)
    if n != 1:
        sys.exit(f"V2 SITE FAIL {s}: {n} matches")
    return out

def main():
    text = open(BASE).read()
    orig_sha = hashlib.sha256(text.encode()).hexdigest()

    # ---- per attention kernel: add the slab view (no signature change)
    for name, indent, v1sites, tokvars in KERNELS:
        m, end, block = kernel_block(text, name)
        if "%cslab_base" in block or "%slab_v" in block:
            sys.exit(f"unexpected pre-existing slab symbols in {name}")
        rbv_lines = [l for l in block.splitlines() if "buffer.view %rel_bias" in l]
        if len(rbv_lines) != 1:
            sys.exit(f"{name}: expected 1 %rel_bias view line, got {len(rbv_lines)}")
        rbv_line = rbv_lines[0].strip()
        # sanity: %tokens in scope before the rbv line (it is the launch-body assume)
        pos_rbv = block.find(rbv_line)
        pos_tok = block.find("%tokens = index.assume")
        if pos_tok < 0 or pos_tok > pos_rbv:
            sys.exit(f"{name}: %tokens assume not before %rbv view")
        add = (f"{indent}%cslab_base = index.constant {SLAB_BASE} : offset\n"
               f"{indent}%slab_v = buffer.view %rel_bias[%cslab_base] : buffer -> view<[%tokens]x24x1024xf32>\n")
        if block.count(rbv_line) != 1:
            sys.exit(f"{name}: rbv line not unique")
        block = block.replace(rbv_line, rbv_line + "\n" + add.rstrip("\n"), 1)
        # sites
        if v1sites:
            for s, tv in zip(v1sites, tokvars):
                block = v1_swa_site(block) if s == "swa" else v1_site(block, s, tv)
        else:
            nq = 1 if name.endswith("q1") else (2 if name.endswith("q2") else 4)
            for q in range(nq):
                for k in range(8):
                    block = v2_site(block, f"{q}_{k}", q)
        text = text[:m] + block + text[end:]

    # ---- producers (new kernels, appended; no callers so signatures are free)
    producers = f'''
kernel.def export("g_ink_attn_rel_slab") @g_ink_attn_rel_slab(%tokens: index) {{
  %c1 = index.constant 1 : index
  %c24 = index.constant 24 : index
  %c32 = index.constant 32 : index
  kernel.launch.config workgroups(%tokens, %c24, %c1) workgroup_size(%c32, %c1, %c1) : index
}} launch(%tokens_arg: index, %info: buffer, %r_in: buffer, %table: buffer, %rel_bias: buffer) {{
  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index
  %t_id = kernel.workgroup.id<x> : index
  %t = index.assume %t_id [lt(%t_id, %tokens)] : index
  %h_id = kernel.workgroup.id<y> : index
  %h = index.assume %h_id [range(%h_id, 0, 23)] : index
  %lane_raw = kernel.workitem.id<x> : index
  %lane = index.assume %lane_raw [range(%lane_raw, 0, 31)] : index
  %zero = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %c32 = index.constant 32 : index
  %cEXT = index.constant 1024 : index
  %cslab_base = index.constant {SLAB_BASE} : offset
  %zero_f = scalar.constant 0.0 : f32
  %c0_i32 = scalar.constant 0 : i32
  %info_v = buffer.view %info[%zero] : buffer -> view<[%tokens]x4xi32>
  %live32 = view.load %info_v[%t, 2] : view<[%tokens]x4xi32> -> i32
  %live = scalar.cmpi ne, %live32, %c0_i32 : i32
  %rv = buffer.view %r_in[%zero] : buffer -> view<[%tokens]x24x16xf32>
  %r16 = vector.load %rv[%t, %h, %c0] : view<[%tokens]x24x16xf32> -> vector<16xf32>
  %rbv = buffer.view %table[%zero] : buffer -> view<1024x16xf32>
  %sv = buffer.view %rel_bias[%cslab_base] : buffer -> view<[%tokens]x24x1024xf32>
  scf.if %live {{
    %pos32 = view.load %info_v[%t, 1] : view<[%tokens]x4xi32> -> i32
    %pos_b = scalar.assume %pos32 [range(%pos32, 0, 1048575)] : i32
    %pos = index.cast %pos_b : i32 to index
    %d0 = index.add %pos, %c1 : index
    %d1 = index.min %d0, %cEXT : index
    %d2 = index.assume %d1 [range(%d1, 1, 1024)] : index
    scf.for %i = [%lane to %d2 step %c32] {{
      %d = index.assume %i [range(%i, 0, 1023)] : index
      %bv = vector.load %rbv[%d, %c0] : view<1024x16xf32> -> vector<16xf32>
      %rd = vector.dotf<reassoc|contract> %r16, %bv, %zero_f : vector<16xf32>, vector<16xf32>, f32
      view.store %rd, %sv[%t, %h, %d] : f32, view<[%tokens]x24x1024xf32>
    }}
  }}
  kernel.return
}}

kernel.def export("g_ink_attn_rel_slab_log2") @g_ink_attn_rel_slab_log2(%tokens: index) {{
  %c1 = index.constant 1 : index
  %c24 = index.constant 24 : index
  %c32 = index.constant 32 : index
  kernel.launch.config workgroups(%tokens, %c24, %c1) workgroup_size(%c32, %c1, %c1) : index
}} launch(%tokens_arg: index, %info: buffer, %r_in: buffer, %table: buffer, %rel_bias: buffer) {{
  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index
  %t_id = kernel.workgroup.id<x> : index
  %t = index.assume %t_id [lt(%t_id, %tokens)] : index
  %h_id = kernel.workgroup.id<y> : index
  %h = index.assume %h_id [range(%h_id, 0, 23)] : index
  %lane_raw = kernel.workitem.id<x> : index
  %lane = index.assume %lane_raw [range(%lane_raw, 0, 31)] : index
  %zero = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %c16 = index.constant 16 : index
  %c32 = index.constant 32 : index
  %cEXT = index.constant 1024 : index
  %cslab_base = index.constant {SLAB_BASE} : offset
  %c1_i32 = scalar.constant 1 : i32
  %c2_i32 = scalar.constant 2 : i32
  %c4_i32 = scalar.constant 4 : i32
  %c8_i32 = scalar.constant 8 : i32
  %c32_i32 = scalar.constant 32 : i32
  %c0_i32 = scalar.constant 0 : i32
  %zero_f = scalar.constant 0.0 : f32
  %log2e_f = scalar.constant 1.4426950408889634 : f32
  %c_v = index.rem %lane, %c16 : index
  %c = index.assume %c_v [range(%c_v, 0, 15)] : index
  %is_l0 = index.cmp eq, %lane, %c0 : index
  %info_v = buffer.view %info[%zero] : buffer -> view<[%tokens]x4xi32>
  %live32 = view.load %info_v[%t, 2] : view<[%tokens]x4xi32> -> i32
  %live = scalar.cmpi ne, %live32, %c0_i32 : i32
  %rv = buffer.view %r_in[%zero] : buffer -> view<[%tokens]x24x16xf32>
  %r1_r = view.load %rv[%t, %h, %c] : view<[%tokens]x24x16xf32> -> f32
  %r1 = scalar.mulf %r1_r, %log2e_f : f32
  %rbv = buffer.view %table[%zero] : buffer -> view<1024x16xf32>
  %sv = buffer.view %rel_bias[%cslab_base] : buffer -> view<[%tokens]x24x1024xf32>
  scf.if %live {{
    %pos32 = view.load %info_v[%t, 1] : view<[%tokens]x4xi32> -> i32
    %pos_b = scalar.assume %pos32 [range(%pos32, 0, 1048575)] : i32
    %pos = index.cast %pos_b : i32 to index
    %d0 = index.add %pos, %c1 : index
    %d1 = index.min %d0, %cEXT : index
    %d2 = index.assume %d1 [range(%d1, 1, 1024)] : index
    scf.for %d = [%c0 to %d2 step %c1] {{
      %rbe = view.load %rbv[%d, %c] : view<1024x16xf32> -> f32
      %rbp = scalar.mulf %r1, %rbe : f32
      %b1r, %b1u = kernel.subgroup.shuffle<xor> %rbp, %c1_i32, %c32_i32 : f32, i32, i32
      %b1 = scalar.addf %rbp, %b1r : f32
      %b2r, %b2u = kernel.subgroup.shuffle<xor> %b1, %c2_i32, %c32_i32 : f32, i32, i32
      %b2 = scalar.addf %b1, %b2r : f32
      %b4r, %b4u = kernel.subgroup.shuffle<xor> %b2, %c4_i32, %c32_i32 : f32, i32, i32
      %b4 = scalar.addf %b2, %b4r : f32
      %b8r, %b8u = kernel.subgroup.shuffle<xor> %b4, %c8_i32, %c32_i32 : f32, i32, i32
      %s_rb = scalar.addf %b4, %b8r : f32
      scf.if %is_l0 {{
        view.store %s_rb, %sv[%t, %h, %d] : f32, view<[%tokens]x24x1024xf32>
      }}
    }}
  }}
  kernel.return
}}
'''
    if not text.endswith("\n"):
        text += "\n"
    text += producers

    open(OUT, "w").write(text)
    vsha = hashlib.sha256(text.encode()).hexdigest()
    print("base sha:   %s" % orig_sha)
    print("variant sha:%s" % vsha)
    print("variant lines: %d (base %d)" % (len(text.splitlines()), len(open(BASE).read().splitlines())))

if __name__ == "__main__":
    main()
