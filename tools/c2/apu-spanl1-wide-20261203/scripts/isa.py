#!/usr/bin/env python3
"""Parse an `llvm-objdump -d --mcpu=gfx1151` listing of a Loom kernel HSACO and
report (a) the full mnemonic histogram and (b) every loop body found from backward
branches, with the instructions in each body classified.

Usage:
    isa.py LISTING [--json OUT.json]
    isa.py LISTING --region 0x196C 0x2B70        # classify one address range

Method
------
One instruction per listing line; the encoding column (`// ADDR: WORDS`) is the
authoritative address/width source, so `.long` lines (opcodes this objdump build
does not name) are still counted.  A loop body is any [target, branch] pair whose
branch is taken backwards; that is how the hot 4-position body is isolated without
having to re-derive the CFG.

Categories are assigned per mnemonic:
  load    global_load_* / ds_read_* / global_load            (bytes moved)
  store   global_store_* / ds_write_*
  expand  the fp8E4M3 -> f32 conversion group (v_bfi_b32, v_perm_b32,
          v_pk_mad_u16, v_cvt_pk_f32_fp8*, v_pk_mov_b32 when paired with them)
  addr    integer/address arithmetic (adds, shifts, multiplies, and/or masks used
          for offset computation, s_mov of addresses, s_addc, v_mad_u32_u24, ...)
  math    fp arithmetic that is not conversion (fma/mul/add/max/sub/exp/rcp/dpp)
  move    plain register moves and scheduler filler (v_mov_b32*, s_mov_b32,
          s_delay_alu, s_nop)
  ctrl    branches, barriers, waits, exec-mask ops
"""
import argparse
import json
import re
import sys
from collections import Counter

LINE = re.compile(r"^(?P<mn>[A-Za-z_.][A-Za-z0-9_.]*)\s+(?P<ops>.*?)\s*//\s*(?P<addr>[0-9a-fA-F]{6,16}):\s*"
                  r"(?P<enc>[0-9A-Fa-f ]+?)\s*(?:<(?P<sym>[^>]*)>)?$")
LONGLINE = re.compile(r"^\s*\.long\s+0x(?P<enc>[0-9a-fA-F]+)\s*//\s*(?P<addr>[0-9a-fA-F]{6,16}):"
                      r"\s*(?:<(?P<sym>[^>]*)>)?$")

LOADS = {"global_load_b8", "global_load_b16", "global_load_b32", "global_load_b64",
         "global_load_b128", "global_load_b256", "global_load_ubyte", "global_load_ushort",
         "ds_read_b32", "ds_read_b64", "ds_read_b128", "ds_read_u8", "ds_read_u16",
         "buffer_load_b32", "buffer_load_b64", "buffer_load_b128"}
STORES = {"global_store_b8", "global_store_b16", "global_store_b32", "global_store_b64",
          "global_store_b128", "global_store_b256", "ds_write_b32", "ds_write_b64",
          "ds_write_b128", "buffer_store_b32", "buffer_store_b64", "buffer_store_b128"}
# fp8E4M3 -> f32: the pair convert if the target has it, else the emulated group.
EXPAND_PREFIX = ("v_cvt_pk_f32_fp8", "v_cvt_sr_bf16_")
EXPAND = {"v_bfi_b32", "v_bfi3_b32", "v_bfi4_b32", "v_perm_b32", "v_pk_mad_u16",
          "v_pk_mov_b32", "v_cvt_off_f32_i4", "v_cvt_pk_f16_i8", "v_cvt_pk_f16_f8",
          "v_cvt_pk_f32_fp8_e32", "v_dot4_i32_i8", "v_dot4_u32_u8", "v_dot4_i32_u8"}
ADDR_PREFIX = ("v_lshl", "v_lshr", "v_ashr", "v_add_co", "v_addc", "v_add_u32", "v_sub",
               "v_mad_u32", "v_mad_i32", "v_med3", "v_and_b32", "v_or_b32", "v_xor_b32",
               "s_add", "s_sub", "s_lshl", "s_lshr", "s_ashr", "s_mul", "s_and", "s_or",
               "s_xor", "s_min", "s_max", "s_abs", "s_bfe", "s_bfi", "v_bfe", "v_mbcnt")
MATH_PREFIX = ("v_fma", "v_fmac", "v_mad_legacy", "v_mul", "v_div", "v_add_f32",
               "v_sub_f32", "v_max", "v_min", "v_exp", "v_log", "v_rcp", "v_sqrt",
               "v_rsqrt", "v_sin", "v_cos", "v_tanh", "v_add_f32_dpp", "v_pk_add",
               "v_pk_fma", "v_pk_mul", "v_dual_add", "v_dual_mul", "v_dual_fmac",
               "v_dual_max", "v_dual_min", "v_cndmask_b32")
MOVE = {"v_mov_b32", "v_mov_b32_e32", "v_mov_b32_e64", "s_mov_b32", "s_mov_b32",
        "s_mov_b64", "s_delay_alu", "s_delay_alu_e32", "s_nop", "v_mov_b64",
        "v_dual_mov_b32", "s_delay_alu instid0"}
CTRL = {"s_cbranch_scc0", "s_cbranch_scc1", "s_cbranch_scc0", "s_branch", "s_endpgm",
        "s_waitcnt", "s_waitcnt_depctr", "s_waitcnt_vscnt", "s_barrier", "s_setprio",
        "s_and_saveexec_b64", "s_or_restoreexec_b64", "s_setexec", "v_branch",
        "s_cbranch_execz", "s_delay_alu"}
BACKWARD = ("s_branch", "s_cbranch_scc0", "s_cbranch_scc1", "s_cbranch_execz", "v_branch")


def parse(path):
    """Return [(addr, mnemonic, operands, nbytes)] for every instruction line.

    For branch instructions `operands` gets the absolute target as `@0xNNNN`, taken
    from the `<symbol+0xNNNN>` annotation (resolving the symbol base from the
    `0000000000001000 <symbol>:` header) or, failing that, from a `0x...` operand:
    objdump prints s_cbranch/s_branch targets as a raw decimal simm field, so the
    annotation is the only usable form.
    """
    ins = []
    base = None
    for raw in open(path, "r", errors="replace"):
        line = raw.rstrip("\n")
        h = re.match(r"^([0-9a-fA-F]{6,16}) <([^>]+)>:$", line.strip())
        if h:
            base = int(h.group(1), 16)
            continue
        m = LINE.match(line.strip()) or LONGLINE.match(line)
        if not m:
            continue
        addr = int(m.group("addr"), 16)
        if base is None:
            base = addr
        if m is LONGLINE or m.groupdict().get("mn", ".long") == ".long":
            ins.append((addr, ".long", ".long 0x" + m.group("enc"),
                        len(m.group("enc").split()) * 4))
            continue
        mn, ops, enc, sym = m.group("mn"), m.group("ops"), m.group("enc"), m.group("sym")
        # `s_delay_alu instid0(...) | ...` prints its mnemonic plus qualifiers; keep
        # only the mnemonic token when the operand column is really a qualifier blob.
        if mn == "s_delay_alu" and " " in ops and ops.startswith("instid0"):
            ops = ""
        if sym and "+0x" in sym:
            ops = f"{ops} @{base + int(sym.split('+0x')[-1], 16):#x}".strip()
        ins.append((addr, mn, ops.strip(), len(enc.split()) * 4))
    ins.sort()
    return ins


def classify(mn, ops=""):
    if mn in LOADS or (mn.startswith("global_load") or mn.startswith("ds_read")):
        return "load"
    if mn in STORES or (mn.startswith("global_store") or mn.startswith("ds_write")):
        return "store"
    if mn in EXPAND or mn.startswith(EXPAND_PREFIX):
        return "expand"
    if mn.startswith("s_waitcnt") or mn in CTRL or mn == "s_barrier":
        return "ctrl"
    if mn in MOVE:
        return "move"
    if mn.startswith(ADDR_PREFIX):
        return "addr"
    if mn.startswith(MATH_PREFIX):
        return "math"
    if mn.startswith("s_load"):
        return "load"
    if mn.startswith("s_store"):
        return "store"
    return "other"


def loops(ins):
    """Every backward branch -> (target, branch_addr, kind)."""
    addrs = {a for a, _, _, _ in ins}
    out = []
    for a, mn, ops, _ in ins:
        if mn not in BACKWARD:
            continue
        for m in re.finditer(r"@(0x[0-9a-fA-F]+|\d+)\b", ops):
            t = int(m.group(1), 0)
            if t < a and t in addrs:
                out.append((t, a, mn))
                break
    out.sort()
    return out


def body_count(ins, lo, hi):
    """(count, category Counter) for instructions in [lo, hi] inclusive."""
    sel = [(mn, ops) for a, mn, ops, _ in ins if lo <= a <= hi]
    return len(sel), Counter(classify(mn, ops) for mn, ops in sel)


def report(path):
    ins = parse(path)
    hist = Counter(mn for _, mn, _, _ in ins)
    cats = Counter(classify(mn, ops) for _, mn, ops, _ in ins)
    ls = loops(ins)
    out = {
        "listing": path,
        "instructions": len(ins),
        "code_bytes": (ins[-1][0] + ins[-1][3] - ins[0][0]) if ins else 0,
        "histogram": dict(sorted(hist.items(), key=lambda kv: (-kv[1], kv[0]))),
        "categories": dict(cats),
        "loops": [{"target": f"0x{t:x}", "branch": f"0x{b:x}", "kind": mn,
                   "instructions": sum(1 for a, _, _, _ in ins if t <= a <= b),
                   "categories": dict(Counter(classify(m2, o) for a, m2, o, _ in ins if t <= a <= b))}
                  for t, b, mn in ls],
    }
    return ins, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("listing")
    ap.add_argument("--json", default=None)
    ap.add_argument("--region", nargs=2, default=None, metavar=("LO", "HI"))
    args = ap.parse_args()
    ins = parse(args.listing)
    if args.region:
        lo, hi = (int(x, 0) for x in args.region)
        sel = [(a, mn, ops) for a, mn, ops, _ in ins if lo <= a <= hi]
        c = Counter(classify(mn, ops) for _, mn, ops in sel)
        h = Counter(mn for _, mn, _ in sel)
        print(f"# region 0x{lo:x}..0x{hi:x}: {len(sel)} instructions")
        for k, v in c.most_common():
            print(f"  {k:8s} {v}")
        for k, v in h.most_common():
            print(f"    {k:28s} {v}")
        return
    _, out = report(args.listing)
    txt = json.dumps(out, indent=1)
    if args.json:
        with open(args.json, "w") as fh:
            fh.write(txt)
        print(f"# wrote {args.json}")
    print(json.dumps({k: out[k] for k in
                      ("listing", "instructions", "code_bytes", "categories")}, indent=1))
    for l in out["loops"]:
        print(f"# loop 0x{l['target']}-0x{l['branch']} ({l['kind']}) "
              f"{l['instructions']:5d} instr  " +
              " ".join(f"{k}={v}" for k, v in sorted(l["categories"].items())))


if __name__ == "__main__":
    sys.exit(main())
