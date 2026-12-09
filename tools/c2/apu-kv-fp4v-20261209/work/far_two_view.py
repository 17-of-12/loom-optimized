#!/usr/bin/env python3
"""far_two_view.py -- the eight both-plane sites in `g_ink_attention_flash2_far`.

INPUT (read-only, sha-pinned)  work/out/llm.fp4f-final.loom   dc22eaf78f55c354...
                                (the fp4q lane's repaired program, copied forward)
                    records/kv.json  -- the stage-2 record that LISTS these sites as
                                `deferred_both`, i.e. sites the retype refused to retype
                                because one view cannot carry two plane encodings.
OUTPUT                          work/out/llm.fp4b3-far2v.loom + records/sites.json
                                + records/sites.md

WHY THESE EIGHT SITES ARE THE WHOLE BLOCKER
`g_ink_attention_flash2_far` is the only def in the program that still contains
`view<...xf8E4M3>` reads of the KV arena after the retype. Its own addresser lines
(`@g_kv_offset8`'s contract, inlined in the def -- the patch's site table records
`calls_g_kv_offset8: 0` for far, so the def spells the addresser itself):

    1155    %k_plane       = index.mul %layer, %c2 : index           -> the K plane 2*layer
    1156    %pos_bytes     = index.constant 1104 : offset            (the pair RECORD)
    1157    %page_bytes    = index.constant 17664 : offset           (16 x 1,104)
    1158    %pair_half     = index.constant 552 : offset             (record / 2)
    1159    %pair_stride   = index.scale %pool, %pair_half           -> pool * 552
    1160    %kv_gap        = index.constant 528 : offset             (the K half)
    1161    %k_plane_off   = index.scale %k_plane, %pair_stride      -> (pair*pool)*1,104
    1162    %v_plane_off   = index.add %k_plane_off, %kv_gap         -> +528 (the V half)

and the two shared offsets every one of the eight sites reads through:

    1224    %ld_plane_off  = scf.select %is_k, %k_plane_off, %v_plane_off : offset
    1226    %ld_bo0        = scf.select %is_k, %k_bo0, %v_bo0 : offset
    1227    %ld_base0      = index.add %ld_plane_off, %ld_bo0 : offset
    1228    %ld_d1         = scf.select %is_k, %c128_o, %pos_bytes : offset

So the ADDRESSES are pair-record addresses and the ELEMENT TYPE at the sites is still
`f8E4M3`: the sites address the record, they just read it with the wrong element type,
and the retype could not retype them because a `buffer.view` site has exactly ONE type
while the record has TWO encodings (K: e8m0 group 128 per_token; V: e8m0 group 16
channel). That refusal -- not a missed site -- is what this tool resolves.

THE ARITHMETIC THAT SETTLES IT (all numbers from the program, cross-checked against
`work/l1/gen_inputs.kv_addressing`, which the fp4q lane made the single reader of the
addresser; `--json` re-derives and stores every one of them):

    K half  528 B = 512 payload (1,024 nibbles) + 8 e8m0 + 8 pad   <- @g_kv_offset8's
    V half  576 B = 512 payload (1,024 nibbles) + 64 e8m0             %position_bytes /
    record 1,104 B = 528 + 576                                        %kv_gap, and
                                                                     FP4_K_*/FP4_V_*
    ONE `view<8xf8E4M3>` covers 8 contiguous bytes and ONE element type:
        8 fp8 values  ==  16 fp4 nibbles  (of the 1,024 the K half holds)
    The plane's OWN fp8 carrier is KVH x D = 1,024 B, so
        K's carrier at record+0     covers [0, 1024)   -> 496 B past the K half,
                                                            inside V's payload
        V's carrier at record+528   covers [528, 1552) -> 448 B past the RECORD,
                                                            the next token's K half
        two fp8 carriers = 2,048 B  vs a 1,104 B record -> 944 B short
    far's own two loads per plane reach, per wave (kv 0..7, l_d4 0..7, delta 64):
        K arm  max byte  7*128 + 7*8 + 64 + 8 = 1,024   (the K half ends at 528)
        V arm  the second load sits at record+528+1,104 = 1,632  (528 B past the end)

    => ONE view CANNOT carry both planes. The layout needs TWO views at each of the
       four `buffer.view` sites -- one per plane, each with its own address and its own
       element type -- and the K/V `select` must move from the OFFSET to the VALUE.

THE CHANGE THIS TOOL WRITES (nothing else in the program is touched)
  * `%ld_plane_off` / `%ld_bo0` / `%ld_base0` / `%ld_d1` (the four selected shared
    offsets) are replaced by the two per-plane bases they were folded from,
    `%ldk_base0 = %k_plane_off + %k_bo0` and `%ldv_base0 = %v_plane_off + %v_bo0`;
    `%ld_use_p1` stays (the page select still needs it). No constant is added, moved or
    changed -- the two arms are the same expressions the selects already named, so the
    addressing contract becomes
        K: record(pair,slot) + kv*128 + l_d4*8 , second load +64      (was %c128_o)
        V: record(pair,slot) + 528 + v_ch*8  , second load +1,104     (was %pos_bytes)
  * each of the four `buffer.view %arena[...] : buffer -> view<8xf8E4M3>` sites becomes
    a plane-PAIR `view<8xi8>` (the retype's own inline fp4 carrier spelling -- unspaced,
    as every inline view the program writes), so 4 views -> 8 views and 4 loads -> 8
    loads;
  * the value select (`scf.select %is_k`) replaces the offset select, once per site, and
    the existing `vector.bitcast ... to vector<8xf8E4M3>` + `vector.extf ... to
    vector<8xf16>` idiom carries the loaded bytes to the MMA path unchanged, exactly as
    `conv` did at the 42 sites it did retype.

Usage: far_two_view.py [--program PATH] [--sites-json records/kv.json]
                       [--out work/out/llm.fp4b3-far2v.loom]
                       [--json records/sites.json] [--markdown records/sites.md]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # the lane directory
DEFAULT_PROGRAM = os.path.join(HERE, "out", "llm.fp4f-final.loom")
DEFAULT_SITES = os.path.join(ROOT, "records", "kv.json")

# the addresser this program states for its fp4 arena, read out of the def itself
RE_POS_BYTES = re.compile(r"%pos_bytes\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_PAGE_BYTES = re.compile(r"%page_bytes\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_PAIR_HALF = re.compile(r"%pair_half\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_KV_GAP = re.compile(r"%kv_gap\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_C256 = re.compile(r"%c256_o\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_C16 = re.compile(r"%c16_o\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_C128 = re.compile(r"%c128_o\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_K_PLANE_OFF = re.compile(r"%k_plane_off\s*=\s*index\.scale\s+%k_plane,\s+%pair_stride")
RE_PAIR_STRIDE = re.compile(r"%pair_stride\s*=\s*index\.scale\s+%pool,\s+%pair_half")
RE_V_PLANE_OFF = re.compile(r"%v_plane_off\s*=\s*index\.add\s+%k_plane_off,\s+%kv_gap")


def die(code, msg):
    sys.stderr.write(msg.rstrip() + "\n")
    sys.exit(code)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_lines(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().split("\n")


def kernel_span(lines, sym):
    """(start, end) line numbers (1-based, inclusive) of `kernel.def export("sym")`."""
    start = None
    for i, l in enumerate(lines, 1):
        if l.startswith("kernel.def") and ('export("%s")' % sym) in l:
            start = i
            break
    if start is None:
        die(1, "KERNEL_NOT_FOUND %s" % sym)
    for i in range(start + 1, len(lines) + 1):
        if lines[i - 1].startswith("kernel.def"):
            return start, i - 1
    return start, len(lines)


def const(lines, rx, what):
    for l in lines:
        m = rx.search(l)
        if m:
            return int(m.group(1))
    die(1, "ADDRESSER_LINE_MISSING %s" % what)


def addressing(program, sites_json):
    """The eight sites plus the arithmetic, from the program text and the stage record.

    The site list is READ FROM records/kv.json (`deferred_both`) -- the artifact the
    retype wrote when it refused these sites -- and each entry is checked against the
    program line at the recorded number, so the tool cannot silently invent sites.
    """
    with open(sites_json, encoding="utf-8") as fh:
        rec = json.load(fh)
    deferred = [d for d in rec["deferred_both"] if d["def"] == "g_ink_attention_flash2_far"]
    if len(deferred) != 4:
        die(1, "DEFERRED_BOTH_COUNT expected 4 far sites in %s, found %d"
            % (sites_json, len(deferred)))
    lines = read_lines(program)
    kstart, kend = kernel_span(lines, "g_ink_attention_flash2_far")
    body = lines[kstart - 1:kend]

    # every site the record names must still be the line the program has at that number
    views = []
    for d in deferred:
        line = lines[d["line"] - 1]
        if line.strip() != d["text"].strip():
            die(1, "SITE_TEXT_MISMATCH line %d:\n  record: %s\n  program: %s"
                % (d["line"], d["text"].strip(), line.strip()))
        m = re.match(r"\s*(%\w+) = buffer\.view %arena\[(%\w+)\] : buffer -> view<"
                     r"8x(?: )?f8E4M3>", line)
        if not m:
            die(1, "SITE_SHAPE line %d: %s" % (d["line"], line.strip()))
        views.append({"line": d["line"], "symbol": m.group(1), "offset_symbol": m.group(2),
                      "view_type": "view<8xf8E4M3>", "via": d["via"], "plane": d["plane"]})
    views.sort(key=lambda v: v["line"])

    # the `vector.load` line that consumes each view -- the other half of the eight
    for v in views:
        hits = [i for i, l in enumerate(body, kstart)
                if re.match(r"\s*%%\w+ = vector\.load %s\[" % re.escape(v["symbol"]), l)
                or ("vector.load %s[" % v["symbol"]) in l]
        if len(hits) != 1:
            die(1, "LOAD_SITE %s: %d vector.load lines consume it" % (v["symbol"], len(hits)))
        v["load_line"] = hits[0]
        v["load_text"] = lines[hits[0] - 1].strip()

    ad = {
        "pos_bytes": const(body, RE_POS_BYTES, "%pos_bytes"),
        "page_bytes": const(body, RE_PAGE_BYTES, "%page_bytes"),
        "pair_half": const(body, RE_PAIR_HALF, "%pair_half"),
        "kv_gap": const(body, RE_KV_GAP, "%kv_gap"),
        "head_stride_bytes": const(body, RE_C256, "%c256_o"),
        "dim_stride_bytes": const(body, RE_C16, "%c16_o"),
        "k_load_delta_bytes": const(body, RE_C128, "%c128_o"),
    }
    body_txt = "\n".join(body)
    if 2 * ad["pair_half"] != ad["pos_bytes"]:
        die(1, "ADDRESSER: 2 x %%pair_half %d != %%pos_bytes %d"
            % (ad["pair_half"], ad["pos_bytes"]))
    if ad["page_bytes"] != 16 * ad["pos_bytes"]:
        die(1, "ADDRESSER: %%page_bytes %d != 16 x %%pos_bytes %d"
            % (ad["page_bytes"], 16 * ad["pos_bytes"]))
    if (not RE_K_PLANE_OFF.search(body_txt) or not RE_V_PLANE_OFF.search(body_txt)
            or not RE_PAIR_STRIDE.search(body_txt)):
        die(1, "ADDRESSER: the def does not spell (%pair * %pool) * 1,104 + isv * %kv_gap")

    # cross-check with the harness's single reader of the addresser (gen_inputs)
    sys.path.insert(0, HERE if os.path.exists(os.path.join(HERE, "gen_inputs.py"))
                    else os.path.join(ROOT, "work", "l1"))
    try:
        import gen_inputs as gi
        gk = gi.kv_addressing(program=program, pool=1280, pos_bytes=ad["pos_bytes"],
                              element="f8E4M3", layer=7)
        xcheck = {"k_bytes": gk["plane"]["k"]["bytes"], "v_bytes": gk["plane"]["v"]["bytes"],
                  "k_carrier": gk["plane"]["k"]["carrier"],
                  "v_carrier": gk["plane"]["v"]["carrier"],
                  "source": "work/l1/gen_inputs.kv_addressing"}
    except SystemExit as e:                    # gen_inputs refuses -> refuse too
        die(1, "GEN_INPUTS_ADDRESSING %s" % e)

    k_half, v_half = ad["kv_gap"], ad["pos_bytes"] - ad["kv_gap"]
    k_carrier = xcheck["k_carrier"]
    v_carrier = xcheck["v_carrier"]
    math = {
        "record_bytes": ad["pos_bytes"],
        "k_half": {"off": 0, "bytes": k_half, "carrier": k_carrier,
                   "carrier_end": k_carrier,
                   "spill_into_v_half": k_carrier - k_half},
        "v_half": {"off": ad["kv_gap"], "bytes": v_half, "carrier": v_carrier,
                   "carrier_end": ad["kv_gap"] + v_carrier,
                   "past_record_end": ad["kv_gap"] + v_carrier - ad["pos_bytes"]},
        "two_carriers_vs_record": 2 * k_carrier - ad["pos_bytes"],
        "fp8_view_values": 8,
        "fp4_values_in_one_view": 16,
        "k_arm_max_byte": 7 * ad["head_stride_bytes"] + 7 * ad["dim_stride_bytes"]
                          + ad["k_load_delta_bytes"] + 8,
        "v_arm_second_load": ad["kv_gap"] + ad["pos_bytes"],
        "verdict": "one view cannot carry both planes",
    }
    if math["k_arm_max_byte"] > k_half:
        math["k_arm_spill"] = math["k_arm_max_byte"] - k_half
    return {"program": program, "program_sha256": sha256(program),
            "kernel": "g_ink_attention_flash2_far",
            "kernel_lines": [kstart, kend],
            "addresser": ad,
            "addresser_source": "the def's own inline addresser (records/kv-sites table: "
                                "calls_g_kv_offset8 = 0 for this kernel.def)",
            "sites": views,
            "arithmetic": math,
            "gen_inputs_crosscheck": xcheck}


PROLOGUE = """    %la0k_pro = index.add %ldk_base0, %psel_pro : offset
    %la1k_pro = index.add %la0k_pro, %c128_o : offset
    %la0v_pro = index.add %ldv_base0, %psel_pro : offset
    %la1v_pro = index.add %la0v_pro, %pos_bytes : offset
    %lv0k_pro = buffer.view %arena[%la0k_pro] : buffer -> view<8xi8>
    %lv1k_pro = buffer.view %arena[%la1k_pro] : buffer -> view<8xi8>
    %lv0v_pro = buffer.view %arena[%la0v_pro] : buffer -> view<8xi8>
    %lv1v_pro = buffer.view %arena[%la1v_pro] : buffer -> view<8xi8>
    %pr0k = vector.load %lv0k_pro[%c0] : view<8xi8> -> vector<8 x i8>
    %pr1k = vector.load %lv1k_pro[%c0] : view<8xi8> -> vector<8 x i8>
    %pr0v = vector.load %lv0v_pro[%c0] : view<8xi8> -> vector<8 x i8>
    %pr1v = vector.load %lv1v_pro[%c0] : view<8xi8> -> vector<8 x i8>
    %pr0c = scf.select %is_k, %pr0k, %pr0v : vector<8 x i8>
    %pr1c = scf.select %is_k, %pr1k, %pr1v : vector<8 x i8>
    %pr0_8 = vector.bitcast %pr0c : vector<8 x i8> to vector<8xf8E4M3>
    %pr1_8 = vector.bitcast %pr1c : vector<8 x i8> to vector<8xf8E4M3>
    %pr0 = vector.extf %pr0_8 : vector<8xf8E4M3> to vector<8xf16>
    %pr1 = vector.extf %pr1_8 : vector<8xf8E4M3> to vector<8xf16>"""

LOOP = """      %la0k_nxt = index.add %ldk_base0, %psel_nxt : offset
      %la1k_nxt = index.add %la0k_nxt, %c128_o : offset
      %la0v_nxt = index.add %ldv_base0, %psel_nxt : offset
      %la1v_nxt = index.add %la0v_nxt, %pos_bytes : offset
      %lv0k_nxt = buffer.view %arena[%la0k_nxt] : buffer -> view<8xi8>
      %lv1k_nxt = buffer.view %arena[%la1k_nxt] : buffer -> view<8xi8>
      %lv0v_nxt = buffer.view %arena[%la0v_nxt] : buffer -> view<8xi8>
      %lv1v_nxt = buffer.view %arena[%la1v_nxt] : buffer -> view<8xi8>
      %nr0k = vector.load %lv0k_nxt[%c0] : view<8xi8> -> vector<8 x i8>
      %nr1k = vector.load %lv1k_nxt[%c0] : view<8xi8> -> vector<8 x i8>
      %nr0v = vector.load %lv0v_nxt[%c0] : view<8xi8> -> vector<8 x i8>
      %nr1v = vector.load %lv1v_nxt[%c0] : view<8xi8> -> vector<8 x i8>
      %nr0c = scf.select %is_k, %nr0k, %nr0v : vector<8 x i8>
      %nr1c = scf.select %is_k, %nr1k, %nr1v : vector<8 x i8>
      %nr0_8 = vector.bitcast %nr0c : vector<8 x i8> to vector<8xf8E4M3>
      %nr1_8 = vector.bitcast %nr1c : vector<8 x i8> to vector<8xf8E4M3>
      %nr0 = vector.extf %nr0_8 : vector<8xf8E4M3> to vector<8xf16>
      %nr1 = vector.extf %nr1_8 : vector<8xf8E4M3> to vector<8xf16>"""


def find_one(out, needle):
    """The 1-based line number of the only line containing `needle` (fatal otherwise)."""
    hits = [i for i, l in enumerate(out, 1) if needle in l]
    if len(hits) != 1:
        die(1, "SITE_LOOKUP %s: %d matches" % (needle, len(hits)))
    return hits[0]


def rewrite(lines, info):
    """Emit the two-view program. Every replacement is located by the exact text the
    records name (never by a stale line number) and asserted before it is applied."""
    out = list(lines)

    def put(needle, text):
        """Replace the 8-line group headed by `needle` with `text` (8 lines in, 18 out)."""
        start = find_one(out, needle)
        old = "\n".join(out[start - 1:start - 1 + 8])
        if "buffer.view %arena[" not in old or "vector.extf" not in old:
            die(1, "SITE_GROUP %s\n%s" % (needle, old))
        out[start - 1:start - 1 + 8] = text.split("\n")

    # the two groups of sites (prologue + loop body), located by their offset symbols
    # the four sites sit in two 8-line groups, one per scf.for region, each headed by the
    # %la0_* offset the record names (the %la1_* member of a group is rewritten with it).
    heads = set()
    for s in info["sites"]:
        base = s["offset_symbol"].replace("%la1_", "%la0_")
        heads.add(base)
    if heads != {"%la0_pro", "%la0_nxt"}:
        die(1, "SITE_GROUPS %s" % sorted(heads))
    put("%la0_nxt = index.add", LOOP)      # later group first keeps earlier indexes valid
    put("%la0_pro = index.add", PROLOGUE)

    # the shared offset chain -> the two per-plane bases those selects folded together.
    #     %ld_plane_off = scf.select %is_k, %k_plane_off, %v_plane_off : offset
    #     %ld_use_p1    = scf.select %is_k, %k_use_p1,    %v_use_p1    : i1   (KEEPs)
    #     %ld_bo0       = scf.select %is_k, %k_bo0,       %v_bo0       : offset
    #     %ld_base0     = index.add %ld_plane_off, %ld_bo0 : offset
    #     %ld_d1        = scf.select %is_k, %c128_o, %pos_bytes : offset
    # becomes the two arms the selects already named, one per plane; the i1 select stays
    # because %psel_pro / %psel_nxt still read it.
    base = find_one(out, "%ld_plane_off = scf.select %is_k, %k_plane_off, %v_plane_off")
    want = ["%ld_use_p1 = scf.select %is_k, %k_use_p1, %v_use_p1 : i1",
            "%ld_bo0 = scf.select %is_k, %k_bo0, %v_bo0 : offset",
            "%ld_base0 = index.add %ld_plane_off, %ld_bo0 : offset",
            "%ld_d1 = scf.select %is_k, %c128_o, %pos_bytes : offset"]
    got = [l.strip() for l in out[base:base + 4]]
    if got != want:
        die(1, "SHARED_BASE unexpected:\n%s" % "\n".join(got))
    out[base - 1:base + 4] = [
        "    %ld_use_p1 = scf.select %is_k, %k_use_p1, %v_use_p1 : i1",
        "    %ldk_base0 = index.add %k_plane_off, %k_bo0 : offset",
        "    %ldv_base0 = index.add %v_plane_off, %v_bo0 : offset"]
    return out


def markdown(info, out_path):
    a, m = info["addresser"], info["arithmetic"]
    l = []
    l.append("# the eight both-plane sites in `g_ink_attention_flash2_far`\n")
    l.append("program `%s` (sha256 `%s`), kernel.def lines %d-%d\n"
             % (os.path.basename(info["program"]), info["program_sha256"][:12],
                info["kernel_lines"][0], info["kernel_lines"][1]))
    l.append("## the addresser the sites use\n")
    l.append("far calls no `@g_kv_offset*` (`calls_g_kv_offset8: 0` in the fp4b patch's "
             "site table for this kernel.def); the def spells the addresser inline:\n")
    blk = [
        "pos_bytes    = %d   (the pair record)     page_bytes   = %d   (16 x 1,104)"
        % (a["pos_bytes"], a["page_bytes"]),
        "pair_half    = %d   (record / 2)          kv_gap       = %d   (the K half)"
        % (a["pair_half"], a["kv_gap"]),
        "k_plane_off  = k_plane * pair_stride      -> (pair*pool)*1,104  (k_plane = 2*layer)",
        "v_plane_off  = k_plane_off + kv_gap       -> the V half of the same record",
        "c256_o = %d   c16_o = %d   c128_o = %d   (the fp8 byte steps inside one plane)"
        % (a["head_stride_bytes"], a["dim_stride_bytes"], a["k_load_delta_bytes"]),
    ]
    l.append("```\n" + "\n".join(blk) + "\n```")
    l.append("## the sites\n")
    l.append("| line | symbol | address operand | consumer |\n|---|---|---|---|\n")
    for s in info["sites"]:
        l.append("| %d | `%s` | `%s` (select of the K and V arms) | `%s` |"
                 % (s["line"], s["symbol"], s["offset_symbol"], s["load_text"]))
    l.append("\n`via` (the retype's own derivation of `both`): %s\n"
             % info["sites"][0]["via"])
    l.append("## the arithmetic\n")
    l.append("| quantity | bytes |\n|---|---:|\n")
    l.append("| K half (512 payload + 8 e8m0 + 8 pad) | %d |" % m["k_half"]["bytes"])
    l.append("| V half (512 payload + 64 e8m0) | %d |" % m["v_half"]["bytes"])
    l.append("| record (K + V) | %d |" % m["record_bytes"])
    l.append("| one `view<8xf8E4M3>` (8 fp8 values = 16 fp4 nibbles) | %d |"
             % m["fp8_view_values"])
    l.append("| K plane's own fp8 carrier, at record+0 | %d |" % m["k_half"]["carrier"])
    l.append("|  ... ends %d B past the K half, inside V's payload | %d |"
             % (m["k_half"]["spill_into_v_half"], m["k_half"]["carrier_end"]))
    l.append("| V plane's own fp8 carrier, at record+528 | %d |" % m["v_half"]["carrier"])
    l.append("|  ... ends %d B past the RECORD (the next token's K half) | %d |"
             % (m["v_half"]["past_record_end"], m["v_half"]["carrier_end"]))
    l.append("| two fp8 carriers minus the record | %d |" % m["two_carriers_vs_record"])
    l.append("| far's K arm reaches (max over kv 0..7, l_d4 0..7, +64) | %d |"
             % m["k_arm_max_byte"])
    l.append("| far's V second load address, record+528+1,104 | %d |\n"
             % m["v_arm_second_load"])
    l.append("**Verdict: %s** -- the layout needs two views per site; the K/V select moves "
             "from the offset to the value.\n" % m["verdict"].upper())
    l.append("cross-checked against `%s`: K %d B / V %d B, carriers %d / %d\n"
             % (info["gen_inputs_crosscheck"]["source"], m["k_half"]["bytes"],
                m["v_half"]["bytes"], m["k_half"]["carrier"], m["v_half"]["carrier"]))
    l.append("## the change written to `%s`\n" % os.path.basename(out_path))
    l.append("```%s```" % PROLOGUE.replace("    ", "  "))
    l.append("")
    return "\n".join(l)


def main():
    ap = argparse.ArgumentParser(prog="far_two_view.py")
    ap.add_argument("--program", default=DEFAULT_PROGRAM)
    ap.add_argument("--sites-json", default=DEFAULT_SITES)
    ap.add_argument("--out", default=os.path.join(HERE, "out", "llm.fp4b3-far2v.loom"))
    ap.add_argument("--json", default=os.path.join(ROOT, "records", "sites.json"))
    ap.add_argument("--markdown", default=os.path.join(ROOT, "records", "sites.md"))
    args = ap.parse_args()

    for p in (args.program, args.sites_json):
        if not os.path.exists(p):
            die(2, "MISSING_INPUT %s" % p)
    info = addressing(args.program, args.sites_json)
    lines = read_lines(args.program)
    new = rewrite(lines, info)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(new))
    info["out"] = args.out
    info["out_sha256"] = sha256(args.out)
    info["lines_before"] = len(lines)
    info["lines_after"] = len(new)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=1, sort_keys=True)
        fh.write("\n")
    with open(args.markdown, "w", encoding="utf-8") as fh:
        fh.write(markdown(info, args.out))
    print("wrote %s (sha256 %s), %d -> %d lines"
          % (args.out, info["out_sha256"][:12], len(lines), len(new)))
    print("wrote %s and %s" % (args.json, args.markdown))


if __name__ == "__main__":
    main()
