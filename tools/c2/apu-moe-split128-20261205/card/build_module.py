#!/usr/bin/env python3
"""build_module.py — build work/moe128.loom from work/patched.llm (single source).

Pattern: tools/c2/build_module25.py (self-contained module: header + helper funcs +
kernels + checks). Sources:
  - header: patched.llm up to the first blank line
  - helper: func.def inline @g_ue4m3_to_f16 (block)
  - helper: amdgpu.target<gfx11-generic> @t_nvfp4_gfx11 line + low.func.def
    @g_nvfp4_deq16_low (block)
  - kernels: g_moe_bucket, g_moe_bucket_pair128, g_nvfp4_deq16_low (gfx11 helper kernel),
    g_moe_ggu_nvfp4_fused_sc_k2304, g_moe_ggu_nvfp4_fused_sc_k2304_m128i,
    g_moe_ggu_nvfp4_fused_sc_k2304_s64i, g_row_scale_f16_tiles (blocks)
Integrity (build time):
  - whole-file shas pinned: ours.llm = 4632583b80b36cfe… (FINDINGS.md),
    patched.llm = 2c8338842f9f2ca7… (FINDINGS.md);
  - the gu-base kernel block extracted from ours.llm and from patched.llm must be
    byte-identical (proves the port left the arm-A kernel untouched);
  - every extracted block's sha256 is printed.
"""
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

OURS_SHA = "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef"

KERNELS = [
    "g_moe_bucket",
    "g_moe_bucket_pair128",
    "g_nvfp4_deq16_low",
    "g_moe_ggu_nvfp4_fused_sc_k2304",
    "g_moe_ggu_nvfp4_fused_sc_k2304_m128i",
    "g_moe_ggu_nvfp4_fused_sc_k2304_s64i",
    "g_row_scale_f16_tiles",
]

TOP = re.compile(r"^(kernel\.|func\.|low\.|graph\.|target\.|amdgpu\.|module\.|check\.)")


def block_kernel(lines, name):
    """kernel.def block: from the line carrying export(\"name\") to the line before
    the next top-level construct (kernel./func./low./graph./target./amdgpu./...)."""
    pat = re.compile(r'export\("%s"\)' % re.escape(name))
    s = e = None
    for i, l in enumerate(lines):
        if s is None:
            if pat.search(l):
                s = i
        elif TOP.match(l):
            e = i
            break
    if s is None or e is None:
        raise SystemExit("kernel block not found: %s" % name)
    return lines[s:e]


def block_helper_ue4m3(lines):
    """func.def inline @g_ue4m3_to_f16: to the standalone top-level closing brace."""
    s = e = None
    for i, l in enumerate(lines):
        if s is None:
            if l.startswith("func.def inline @g_ue4m3_to_f16"):
                s = i
        elif l == "}":
            e = i + 1
            break
    if s is None or e is None:
        raise SystemExit("helper block not found: g_ue4m3_to_f16")
    return lines[s:e]


def block_deq16(lines):
    """amdgpu.target line + low.func.def @g_nvfp4_deq16_low (its target decl sits on
    the line immediately above, as in the source)."""
    s = e = None
    for i, l in enumerate(lines):
        if s is None:
            if l.startswith("low.func.def") and "@g_nvfp4_deq16_low" in l:
                s = i - 1 if "@t_nvfp4_gfx11" in lines[i - 1] else i
        elif TOP.match(l):
            e = i
            break
    if s is None or e is None:
        raise SystemExit("deq16 helper block not found")
    return lines[s:e]


def scalar_config_variant(block, name):
    """Replace a kernel's launch-config preamble (which reads a device cnt buffer)
    with a scalar-config wrapper: workload0 becomes `%cnt: index`, workload1 stays
    `%n: index`. Everything from the `} launch(` line on is kept byte-identical, so
    the measured dispatch is the same kernel body with the same grid the production
    config program computes (workgroups = (n/64, cnt, 1), wg = 256). This is the
    pre-registered fallback for the check dialect, which requires scalar workloads
    to specialize a launch config.
    Returns (variant_block_lines, launch_body_sha, verbatim_block_sha)."""
    li = None
    for i, l in enumerate(block):
        if l.startswith("} launch("):
            li = i
            break
    if li is None:
        raise SystemExit("no '} launch(' line in kernel block: %s" % name)
    body = block[li:]  # '} launch(...' .. end, kept verbatim
    variant = [
        'kernel.def export("%s") @%s(%%cnt: index, %%n: index) {' % (name, name),
        "  %c1 = index.constant 1 : index",
        "  %tn = index.constant 64 : index",
        "  %wg = index.constant 256 : index",
        "  %out_tiles = index.div %n, %tn : index",
        "  kernel.launch.config workgroups(%out_tiles, %cnt, %c1) "
        "workgroup_size(%wg, %c1, %c1) : index",
    ] + body

    def sha(ls):
        return hashlib.sha256("\n".join(ls).encode()).hexdigest()
    return variant, sha(body), sha(block)


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(C.WORK, "patched.llm")
    checks = sys.argv[2] if len(sys.argv) > 2 else os.path.join(C.WORK, "checks.loom")
    out = sys.argv[3] if len(sys.argv) > 3 else os.path.join(C.WORK, "moe128.loom")
    ours = sys.argv[4] if len(sys.argv) > 4 else None

    if C.sha256_file(src) != C.PATCHED_PROGRAM_SHA:
        raise SystemExit("patched.llm sha mismatch: %s" % C.sha256_file(src))
    text = open(src).read()
    lines = text.splitlines()

    # header: up to the first blank line (target.decl + the two amdgpu.target decls)
    hb = 0
    while hb < len(lines) and lines[hb].strip():
        hb += 1
    header = lines[:hb]

    ue4 = block_helper_ue4m3(lines)
    deq = block_deq16(lines)  # includes its amdgpu.target line
    parts = ["\n".join(header), "", "\n".join(ue4), "", "\n".join(deq), ""]
    variant_sha = {}
    for name in KERNELS:
        if name == "g_nvfp4_deq16_low":
            continue  # already emitted (with its target line)
        b = block_kernel(lines, name)
        if name in ("g_moe_ggu_nvfp4_fused_sc_k2304_m128i",
                    "g_moe_ggu_nvfp4_fused_sc_k2304_s64i"):
            # check dialect cannot specialize a launch config that reads a device
            # cnt buffer; wrap with a scalar-config variant (launch body verbatim)
            v, body_sha, verbatim_sha = scalar_config_variant(b, name)
            variant_sha[name] = (verbatim_sha[:16], body_sha[:16])
            b = v
        parts.append("\n".join(b))
        parts.append("")

    checks_text = open(checks).read()
    module = "\n".join(parts) + "\n" + checks_text.rstrip("\n") + "\n"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w").write(module)

    # integrity + shas
    a = block_kernel(lines, "g_moe_ggu_nvfp4_fused_sc_k2304")
    a_sha = hashlib.sha256("\n".join(a).encode()).hexdigest()
    print("arm-A (gu base) kernel block sha256: %s" % a_sha)
    if ours:
        if C.sha256_file(ours) != OURS_SHA:
            raise SystemExit("ours.llm sha mismatch: %s" % C.sha256_file(ours))
        a0 = block_kernel(open(ours).read().splitlines(), "g_moe_ggu_nvfp4_fused_sc_k2304")
        if a0 != a:
            raise SystemExit("ARM-A KERNEL DRIFT: patched.llm gu base != ours.llm gu base")
        print("arm-A block byte-identical to ours.llm ✓")
    print("module written: %s (%d B)" % (out, os.path.getsize(out)))
    for name in KERNELS:
        b = block_deq16(lines) if name == "g_nvfp4_deq16_low" else block_kernel(lines, name)
        tag = ("  [scalar-config variant, launch body verbatim]"
               if name in variant_sha else "")
        print("  %s %s%s" % (name, hashlib.sha256("\n".join(b).encode()).hexdigest()[:16], tag))
    for name, (vs, bs) in variant_sha.items():
        print("  %s: verbatim_block=%s launch_body=%s" % (name, vs, bs))
    print("  g_ue4m3_to_f16 %s" % hashlib.sha256("\n".join(ue4).encode()).hexdigest()[:16])


if __name__ == "__main__":
    main()
