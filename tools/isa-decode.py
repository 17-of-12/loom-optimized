#!/usr/bin/env python3
"""Classify and repair the instructions `llvm-objdump` cannot decode on gfx1151/gfx1201.

## The finding this tool exists for

On `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`, `llvm-objdump` (ROCm 22.0.0git) emits `.long` for
**80 words**, and they are not fringe: they include the kernel's entire packed-fp16 arithmetic and its
dual-issue pairs. Classified by the encoding field of the first word (bits[31:26]):

| encoding | words | what it is | can this tool name them |
|---|---|---|---|
| `0x35` VOP3P | 47 | `v_pk_mul_f16`, `v_pack_b32_f16`, `v_perm_b32`, `v_cndmask_b32` (packed) | **yes**, from the emulator's opcode table |
| `0x33` VOPD | 16 (+16 partners) | RDNA3/4 **dual-issue** pairs, 8 B each | no — two ops per word, layout not in hand |
| `0x06` | 16 | undetermined class | no |
| `0x00` | 1 | undetermined | no |

So a static instruction histogram taken straight from that listing is missing the compute core, and
**the VOPD pairs mean the listing's instruction *count* is wrong, not just its names** — 16 lines are
32 words of dual-issued work. Any argument of the form "this kernel executes N instructions per
iteration" must come from the emulator's dynamic mix, and the static listing may only be used for
*site* counts of the classes this tool can name.

## What it does

1. Repairs every `.long` whose opcode is in the emulator's `opcode -> (mnemonic, encoding_bytes)` table,
   using the verified VOP3 field layout (see below). An 8-byte VOP3 carrying a literal source is
   **12 bytes on disk**; objdump renders that as `.long` / a *fabricated* 4-byte instruction / `.long`,
   and the fabricated middle line is not an instruction at all — it is the src-field word.
2. Leaves a successfully decoded line untouched: it walks by the decoder's own addresses, so a
   non-VOP3 encoding (LDS, SOP, VMEM) can never be mistaken for a VOP3 by its bits[16:25].
3. **Never invents**: an opcode outside the table stays `.long`, and is reported by class.

Verified bit layouts (each checked against a known instruction before being used here):
    op   = bits[16:25] of the first word   (v_perm 580, v_mad_u32_u24 523, v_mul_lo_u32 812)
    vdst = bits[7:0]   of the first word
    src0 = bits[0:8] of the second word, src1 = bits[9:17], src2 = bits[18:26]
    a src field of 0xFF means a literal follows in the next word
"""

import argparse
import json
import re
import sys

LINE = re.compile(
    r"\s*(?:(?P<text>\S[^/]*?)\s+)?//\s+(?P<addr>[0-9A-F]{12}):\s+"
    r"(?P<w0>[0-9A-F]{8})(?P<w1>(?:\s+[0-9A-F]{8})?)"
)
ENC = {0x33: "VOPD (dual-issue pair, 2 ops in 8 B — not repairable here)",
       0x35: "VOP3P (packed)",
       0x34: "VOP3",
       0x06: "unknown class 0x06",
       0x00: "unknown class 0x00"}


def load_table(mix_path):
    """opcode -> (mnemonic, encoding_bytes), from the emulator's own decoder."""
    mix = json.load(open(mix_path))
    table = {}
    for name, rec in (mix.get("mnemonics") or {}).items():
        if isinstance(rec, dict) and "opcode" in rec and "encoding_bytes" in rec:
            table[rec["opcode"]] = (name, rec["encoding_bytes"])
    return table


def fields(w0, w1):
    v = int(w0, 16)
    out = {"op": (v >> 16) & 0x3FF, "vdst": v & 0xFF, "enc": (v >> 26) & 0x3F, "src": []}
    if w1:
        s = int(w1, 16)
        out["src"] = [(s >> (9 * i)) & 0xFF for i in range(3)]   # 9th bit is a modifier
    return out


def repair(text, table):
    words, original = {}, {}
    for line in text.split("\n"):
        m = LINE.match(line)
        if m:
            a = int(m.group("addr"), 16)
            words[a] = (m.group("w0"), m.group("w1").strip())
            original[a] = line.rstrip()
    if not words:
        return text.split("\n"), {"words": 0}

    addrs = sorted(words)
    st = {"words": len(addrs), "repaired": 0, "repaired_12": 0, "undecoded": 0,
          "classes": {}, "emitted": 0}
    out, cur, last = [], addrs[0], addrs[-1]
    while cur <= last:
        if cur not in words:
            nxt = [x for x in addrs if x > cur]
            if not nxt:
                break
            cur = nxt[0]
            continue
        w0, w1 = words[cur]
        f = fields(w0, w1)
        was_long = ".long" in original[cur]
        if not was_long:
            # a decode the disassembler got right: never second-guess it
            out.append(original[cur])
            cur = ([x for x in addrs if x > cur] or [last + 4])[0]
            continue
        # The encoding field, not the opcode bits, decides which class a word belongs to:
        # a VOPD pair (0x33) can carry a bit pattern in [16:25] that is a valid VOP3P opcode,
        # so consulting the table first silently mis-decodes dual-issue instructions.
        entry = table.get(f["op"]) if f["enc"] in (0x34, 0x35) else None
        if entry is None:
            out.append(original[cur])
            k = ENC.get(f["enc"], "class 0x%02x" % f["enc"])
            st["classes"][k] = st["classes"].get(k, 0) + 1
            st["undecoded"] += 1
            cur += 4
            continue
        name, size = entry
        if size == 8 and 0xFF in f["src"]:      # VOP3 + literal = 12 B on disk
            size = 12
        if size == 12 and (cur + 8) not in words:
            out.append(original[cur])
            st["undecoded"] += 1
            cur += 4
            continue
        if size == 12 and (cur + 4) in words:
            f = fields(w0, words[cur + 4][0])       # srcs sit in the field word
        srcs = ", ".join("v%d" % x if x != 0xFF else "Lit" for x in f["src"])
        body = "%s v%d, %s" % (name, f["vdst"], srcs) if srcs else name
        if size == 12:
            out.append("%-58s // %012X: %s  Lit=0x%s  [repaired 12 B]" % (
                body, cur, w0, words[cur + 8][0]))
            st["repaired_12"] += 1
        else:
            out.append("%-58s // %012X: %s  [repaired %d B]" % (body, cur, w0, size))
        st["repaired"] += 1
        cur += size
    st["emitted"] = len(out)
    return out, st


def selftest():
    table = {580: ("v_perm_b32", 8), 812: ("v_mul_lo_u32", 12), 785: ("v_pack_b32_f16", 8),
             16: ("v_pk_mul_f16", 8)}
    ok = True

    def check(cond, msg, payload=None):
        nonlocal ok
        if not cond:
            print("SELFTEST FAIL", msg, payload if payload is not None else "")
            ok = False

    # 12-byte VOP3+literal: objdump fabricates a v_cndmask out of the src-field word
    case12 = "\n".join([
        "\t.long 0xd72c0014                                  // 0000000018A0: D72C0014",
        "\tv_cndmask_b32_e32 v0, v6, v255, vcc_lo            // 0000000018A4: 0201FF06",
        "\t.long 0x00001200                                  // 0000000018A8: 00001200",
        "\tds_load_b128 v[112:115], v18 offset:18432         // 0000000018AC: DBFC4800 70000012",
    ])
    l12, s12 = repair(case12, table)
    rep = [l for l in l12 if "repaired 12 B" in l]
    check(len(rep) == 1 and "v_mul_lo_u32 v20, v6" in rep[0] and "0x00001200" in rep[0],
          "12-byte form not recovered:", rep)
    check(not any("v_cndmask" in l for l in l12), "fabricated v_cndmask survived")
    check(any("ds_load_b128" in l for l in l12), "instruction after the literal was lost")
    check(s12["repaired_12"] == 1, "12-byte counter wrong", s12)

    # 8-byte VOP3P: name restored, and the following instruction survives
    case8 = "\n".join([
        "\t.long 0xD4100014                                  // 000000001574: D4100014",
        "\ts_nop 0                                             // 00000000157C: BF800000",
    ])
    l8, _ = repair(case8, table)
    check(any("v_pk_mul_f16" in l for l in l8), "8-byte name not restored", l8)
    check(any("s_nop" in l for l in l8), "instruction at +8 swallowed after 8-byte repair", l8)

    # a decoded LDS instruction must never be rewritten, even if its bits look like a VOP3 op
    case_lds = "\tDS_LOAD_B128 v[112:115], v18 offset:18432           // 0000000018AC: DBFC4800 70000012"
    llds, _ = repair(case_lds, {0xFFFF: ("WRONG", 4)})
    check(any("DS_LOAD_B128" in l for l in llds), "a decoded instruction was overwritten", llds)

    # negative controls: unknown opcode stays .long and is classified, never invented
    lb, sb = repair("\t.long 0xdeadbeef                                  // 000000001000: DEADBEEF",
                    table)
    check(not any("v_" in l for l in lb) and sb["repaired"] == 0, "invented an instruction", lb)
    check(sb["undecoded"] == 1, "unknown word not counted", sb)
    lv, sv = repair("\t.long 0xcc104014                                  // 000000001574: CC104014",
                    table)
    check(any("VOPD" in k for k in sv["classes"]), "VOPD not classified", sv["classes"])
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("isa", nargs="?")
    ap.add_argument("--mix", help="rocjitsu instruction-mix JSON for the same kernel")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.isa and a.mix):
        ap.error("isa and --mix are both required (or --selftest)")
    lines, st = repair(open(a.isa, errors="replace").read(), load_table(a.mix))
    print("\n".join(lines))
    if a.stats:
        print("\n# isa-decode: %s" % json.dumps(st, sort_keys=True), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
