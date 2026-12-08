#!/usr/bin/env python3
"""gen_addr_probe.py — lift @g_kv_offset8 out of a program into a compilable kernel probe.

WHY: `loom-compile --root=@g_kv_offset8` is refused on the DEPLOYED program too — a `func.def`
is not a HAL entry point (`Lower direct HAL kernel arguments to the ABI register shape`,
see records/… and REPORT.md §5). So the addresser's arithmetic is evidenced two ways:

  1. through real kernels that inline it (`func.def inline`) — g_ink_kv_prep_store,
     g_ink_attn_split, g_ink_attn_direct, g_ink_attention_flash2_ts2, g_ink_attn_split_span_q1,
     g_ink_attention_flash2_far — compiled from both programs with the same command; and
  2. here, a minimal kernel whose only work is one call per plane parity, so the forked address
     math alone is measured (index.div / index.rem / index.assume on %plane, the pair-slot madd,
     the two scales and the offset add) against the same probe built from the fp8 addresser.

The addresser text is copied VERBATIM from the program file (the first func.def named
g_kv_offset8 through its closing brace); the sha256 of both sources is printed so the probe is
bound to the artifacts it was lifted from.

Usage: gen_addr_probe.py BASE_PROGRAM PATCHED_PROGRAM OUTDIR
"""
import hashlib
import pathlib
import sys

BODY = """target.decl @device

{addr}

kernel.def export("{kname}") @{kname}(%dummy: index) {{
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%c1, %c1, %c1) workgroup_size(%c1, %c1, %c1) : index
}} launch(%dummy_arg: index, %origins: buffer, %arena: buffer, %out: buffer) {{
  %origin = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1_i = index.constant 1 : index
  %c2 = index.constant 2 : index
  %c4096 = index.constant 4096 : index
  %c256 = index.constant 256 : index
  %c17 = index.constant 17 : index
  %c3 = index.constant 3 : index
  %pool = index.assume %c4096 [range(%c4096, 16, 4194304)] : index
  %blocks = index.assume %c256 [range(%c256, 1, 262144)] : index
  %row = index.assume %c0 [range(%c0, 0, 1023)] : index
  %position = index.assume %c17 [range(%c17, 0, 1048575)] : index
  %layer = index.assume %c3 [range(%c3, 0, 7)] : index
  %k_plane = index.mul %layer, %c2 : index
  %v_plane = index.add %k_plane, %c1_i : index
  %ko = func.call @g_kv_offset8(%origins, %row, %position, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %vo = func.call @g_kv_offset8(%origins, %row, %position, %blocks, %v_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
  %kv = buffer.view %arena[%ko] : buffer -> view<1xi8>
  %vv = buffer.view %arena[%vo] : buffer -> view<1xi8>
  %k8 = view.load %kv[%c0] : view<1xi8> -> i8
  %v8 = view.load %vv[%c0] : view<1xi8> -> i8
  %sum = scalar.addi %k8, %v8 : i8
  %out_view = buffer.view %out[%origin] : buffer -> view<1xi8>
  view.store %sum, %out_view[%c0] : i8, view<1xi8>
  kernel.return
}}
"""


def addresser(path):
    lines = pathlib.Path(path).read_text().splitlines(keepends=True)
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("func.def inline @g_kv_offset8("):
            start = i
            break
    if start is None:
        sys.exit("gen_addr_probe: %s has no @g_kv_offset8" % path)
    depth = 0
    for i in range(start, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if i > start and depth == 0:
            return "".join(lines[start:i + 1])
    sys.exit("gen_addr_probe: unbalanced braces in @g_kv_offset8 of %s" % path)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    base, patched, outdir = sys.argv[1:]
    od = pathlib.Path(outdir)
    od.mkdir(parents=True, exist_ok=True)
    for tag, prog in (("fp8", base), ("fp4", patched)):
        raw = pathlib.Path(prog).read_bytes()
        addr = addresser(prog)
        text = BODY.format(addr=addr.rstrip("\n"), kname="g_%s_addr_probe" % tag)
        out = od / ("probe.%s-addr.loom" % tag)
        out.write_text(text)
        print("wrote %-28s sha256 %s   (source %s sha256 %s, addresser %d lines)"
              % (out.name, hashlib.sha256(text.encode()).hexdigest(), prog,
                 hashlib.sha256(raw).hexdigest()[:12], addr.count("\n")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
