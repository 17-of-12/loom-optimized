#!/usr/bin/env python3
"""patch_fp4_pair.py — fork the deployed APU program's KV addressing to the FAVOURABLE
f4e2m1 + e8m0 scale geometry (apu-kv-fp4 lane B, 2026-12-08). CPU only: no card, no service.

INPUT  (read-only, sha-pinned)  work/llm.base.loom — byte copy of the deployed APU program
        c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
        (/home/user/projects/inkling/tmp/reproduce/apu/llm.loom; 248 kernel.def,
         320 defs of the five kinds, 9,093 `kernel.launch @` sites).
OUTPUT                          work/llm.f4e2m1-pair-kv.loom

GEOMETRY (the favourable pair, apu-kv-fp4-20261207/NOTES.md §4)
    K plane position  528 B = 512 B f4e2m1 payload (1,024 nibbles) + 8 B e8m0 (one scale per
                      128 elements = per head-token, the group along the dim axis the QK dot
                      reduces over) + 8 B pad so the next position's payload stays 16 B aligned.
    V plane position  576 B = 512 B f4e2m1 payload + 64 B e8m0 (the per-channel table of a
                      16-position page, 1,024 scales, amortised to 64 B/position — the group
                      along the token axis the PV dot reduces over).
    pair position   1,104 B = 528 + 576, and 1,104 is a multiple of 16 so BOTH halves align.
    page (16 pos)  17,664 B = 16 x 1,104        token (8 pairs) 8,832 B = 8 x 1,104

WHY THE FORK IS A PAIR-INTERLEAVED RECORD AND NOT TWO PLANE REGIONS
    K and V now have different strides, and one constant cannot express that — but there are two
    ways to carry two strides, and they cost very different patches:
      (A) plane-contiguous: K region = pool x 528, V region = pool x 576, per plane. Then the
          K->V gap depends on the SLOT (pool*528 + slot*48), so the shared addresser must return
          two offsets (or be called twice at all 16 call sites); the page stride splits into
          8,448 / 9,216 so every page arithmetic in the 4 self-addressing kernels needs a parity
          select; and the inner-loop position strides split 528 / 576.
      (B) pair-interleaved (this patch): one 1,104-byte record holds K then V for one position.
          The K->V gap is the constant 528, the page stride is the constant 17,664 and the
          position stride is the constant 1,104 for both planes — so no site needs a select, the
          addresser keeps its signature and its single result, and the whole surface is
          14 retyped constants + 13 split plane strides + 24 gap adds + 4 page constants + the
          addresser's forked tail.
    The arena is the SAME SIZE either way (8 x 528 + 8 x 576 = 8 x 1,104 = 8,832 B/token), so (B)
    buys identical bytes for a fraction of the edits, and puts a position's K and V inside one
    1,104-byte window — the access pattern the fused writer wants. The cost of (B) is a topology
    change the next round must know about: the arena is addressed by (pair = plane/2, slot)
    instead of (plane, slot), so `%plane` reaching `@g_kv_offset8` must be a K plane (2*layer).
    The patcher PROVES that at every caller (PLANE_NOT_EVEN) and derives the pair count from the
    program's own `index.assume` ranges rather than from a docstring.

POOL ARG BOUND (2026-12-11, apu-bench-20261210 row 104/105)
    The base program's pool_arg assumes carry the fp8-era bound 4,194,304
    (= 64 GiB / 16,384 B per pool index with drafting off). The fp4 pair geometry changes
    bytes-per-index to 12,928 (8,832 KV + 4,096 draft), so the serve-time materializer
    derives pool_arg = 5,315,552 at 64 GiB and the inherited bound rejects it
    (TARGET/059 on 886 kernels, registration park; issue 57f27268). This patch therefore
    rewrites the 13 fp8-bounded pool_arg assumes (9x [16, 4194304] + 4x [1, 4194304]) to
    [16, 5315552] / [1, 5315552]; the 3 assumes already at [1, 16777216] are untouched.
    No OOB: the runtime arena derives from the storage's %pool runtime parameter (the same
    materialized pool), so allocation and indexing stay in lockstep at the wider bound.

WHAT THIS PATCH DOES NOT DO (the same boundary lane 1 drew, REPORT.md §5.1)
    It changes addressing, not arithmetic. Every `view<...xf8E4M3>` stays an e4m3 view, so the
    readers still read 1,024 bytes where a record now carries 512 payload + 8/64 scale bytes, and
    there is no quantizer on the write path and no dequant on the read path. Intra-record offsets
    (the dim/head steps inside a plane, e.g. `%kv_off = %kv * 128`) are e4m3 byte steps and are
    deliberately untouched — retyping them is the conversion lane's job. This artifact is a
    geometry patch, not a build.

FAIL-CLOSED CONTRACT — every code names the site it refused; nothing is written on refusal:
    BASE_SHA_MISMATCH      the input is not the pinned program
    INVENTORY_MISMATCH     the stride-carrying def set is not the 14 the artifact carries
    UNEXPECTED_STRIDE      an inline stride constant in a KV def is not the value we pinned
    UNCLASSIFIED_SITE      a reference to %pos_bytes / %position_bytes / %plane_stride /
                           %page_bytes that matches none of the classified patterns
    PLANE_NOT_EVEN         a @g_kv_offset8 caller whose plane argument is not provably 2*layer
    KV_GAP_SHAPE           the record is not (K+V) or not 16-byte aligned
    COUNT_MISMATCH         a site class did not come out at the expected count
    POOL_BOUND_MISMATCH    the pool_arg assumes at the fp8 bound 4,194,304 are not the
                           expected set (9x lo=16 + 4x lo=1), or a 4,194,304 bound survives
                           the rewrite to 5,315,552
    POST_CONDITION         the patched text still carries a 1,024 stride / a %plane_stride /
                           a 16,384 page, or its def, launch or drafter-stride counts moved

USAGE
    patch_fp4_pair.py [PROGRAM] [OUT] [--from-sha SHA] [--sites-json PATH|none]
                      [--k-bytes 528] [--v-bytes 576] [--dry-run] [--record-json FILE]
    patch_fp4_pair.py --selftest

Style follows inkling:tools/gen_fp8.py and this lane's predecessor work/patch_fp4_addr.py:
every substitution is counted, the expected count is asserted, each changed site is printed, and
any mismatch exits non-zero with the offending label.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
import re
import sys

BASE_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
HERE = pathlib.Path(__file__).resolve().parent

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(str(HERE / "selftest.reduced.loom"), what='selftest reduced program', force="--force" in sys.argv)
DEFAULT_SITES = HERE.parent / "records" / "kv-sites-apu-c8ab834b.json"

FP8_POS, FP8_PAGE = 1024, 16384           # what the deployed program carries today
SLOTS_PER_PAGE = 16                        # the storage's own page constant (geometry_view[0])
KV_DEFS = [
    "g_kv_offset8",                            # the addresser (func.def inline)
    "g_ink_attention_flash2_far", "g_ink_attention_flash2_ts2",
    "g_ink_sconv1_dyn_kv_prep_store", "g_ink_kv_prep_store", "g_ink_attn_split",
    "g_ink_attn_direct", "g_ink_attn_split_span", "g_ink_attn_split_span_q1",
    "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4",
    "g_ink_attention_flash2_partial", "g16_ink_attn_split_listed", "g_ink_kv_prep_store_lv",
]

# Site classes and their counts, counted from c8ab834b by classify() and re-asserted on every
# run. The `*_use` classes are references that need NO EDIT because the constant they read is the
# one this patch retypes (position stride 1,104 for both planes, page stride 17,664).
EXPECTED_FULL = {
    "stride_const": 14,     # %pos_bytes|%position_bytes = index.constant 1024 : offset
    "pair_def": 13,         # %plane_stride = index.scale %pool, %pos_bytes
    "pair_scale": 4,        # %k_plane_off = index.scale %k_plane, %plane_stride -> %pair_stride
    "gap_add": 24,          # %v_* = index.add %k_*, %plane_stride               -> %kv_gap
    "page_const": 4,        # %page_bytes = index.constant 16384 : offset        -> 17,664
    "page_use": 10,         # index.scale %<page>, %page_bytes                   pass
    "pos_use": 6,           # index.scale %<pos>, %pos_bytes                     pass
    "select_use": 1,        # scf.select %is_k, %<dim_step>, %pos_bytes          pass
    "addr_tail": 1,         # the addresser's %plane_slot + %bytes pair          forked
}
TOTAL_REFS = sum(EXPECTED_FULL.values()) - 1     # addr_tail spans two lines

DEF_RE = re.compile(r"^(kernel\.def|func\.def|command\.def|template\.def|low\.func\.def)\b(.*)$")
EXPORT_RE = re.compile(r'export\("([^"]+)"\)')
AT_NAME_RE = re.compile(r"@([A-Za-z0-9_.]+)")

R_STRIDE = re.compile(r"^(?P<i>\s*)%(?P<n>pos_bytes|position_bytes) = index\.constant "
                      r"(?P<v>\d+) : offset\s*$")
R_PAIRDEF = re.compile(r"^(?P<i>\s*)%plane_stride = index\.scale %pool, %pos_bytes : "
                       r"index, offset -> offset\s*$")
R_PAIRSCALE = re.compile(r"^(?P<i>\s*)%(?P<res>\w+) = index\.scale %(?P<mul>\w+), "
                         r"%plane_stride : index, offset -> offset\s*$")
R_GAPADD = re.compile(r"^(?P<i>\s*)%(?P<res>\w+) = index\.add %(?P<base>\w+), "
                      r"%plane_stride : offset\s*$")
R_PAGECONST = re.compile(r"^(?P<i>\s*)%page_bytes = index\.constant (?P<v>\d+) : offset\s*$")
R_PAGEUSE = re.compile(r"^(?P<i>\s*)%(?P<res>\w+) = index\.scale %(?P<mul>\w+), "
                       r"%page_bytes : index, offset -> offset\s*$")
R_POSUSE = re.compile(r"^(?P<i>\s*)%(?P<res>\w+) = index\.scale %(?P<mul>\w+), "
                      r"%pos_bytes : index, offset -> offset\s*$")
R_SELUSE = re.compile(r"^(?P<i>\s*)%(?P<res>\w+) = scf\.select %(?P<pred>\w+), %(?P<a>\w+), "
                      r"%pos_bytes : offset\s*$")
R_ADDR_TAIL = re.compile(
    r"%(?P<slot>\w+) = index\.madd %plane, %pool, %slot : index\s*\n"
    r"\s*%bytes = index\.scale %(?P=slot), %position_bytes : index, offset -> offset\s*$", re.M)
R_KPLANE = re.compile(r"^(?P<i>\s*)%k_plane = index\.mul %(?P<src>\w+), %c2 : index\s*$")
R_ASSUME = re.compile(r"%(?P<src>\w+) = index\.assume %\w+ \[range\(%\w+, (?P<lo>\d+), "
                      r"(?P<hi>\d+)\)\] : index")
NEW_SYMBOLS = ("pair_half", "pair_stride", "kv_gap", "pair", "max_plane", "bounded_plane",
               "isv", "pair_slot", "bytes_k", "bytes_v")
WATCH = re.compile(r"%(pos_bytes|position_bytes|plane_stride|page_bytes)\b")


class Refusal(Exception):
    def __init__(self, code, where, detail=""):
        Exception.__init__(self, "%s at %s%s" % (code, where, (" — " + detail) if detail else ""))
        self.code, self.where, self.detail = code, where, detail


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def parse_defs(lines):
    defs = []
    for idx, line in enumerate(lines, 1):
        m = DEF_RE.match(line)
        if m:
            nm = EXPORT_RE.search(line) or AT_NAME_RE.search(line)
            defs.append((m.group(1), nm.group(1) if nm else "<anonymous>", idx))
    return defs


def def_spans(defs, lines):
    out = {}
    for i, (kind, name, ln) in enumerate(defs):
        end = defs[i + 1][2] - 1 if i + 1 < len(defs) else len(lines)
        out.setdefault(name, []).append((kind, ln, end))
    return out


def classify(lines, spans, kv_defs):
    """Every reference to a KV stride symbol inside a KV definition, tagged with its class.

    Any reference no pattern claims is a Refusal(UNCLASSIFIED_SITE) naming the line — that walk
    is the contract, not a comment on it."""
    rows, counts = [], {k: 0 for k in EXPECTED_FULL}
    for name in kv_defs:
        for kind, a, b in spans.get(name, ()):
            body = "".join(lines[a - 1:b])
            tails = [a + body[:m.start()].count("\n") for m in R_ADDR_TAIL.finditer(body)]
            if kind == "func.def":
                if len(tails) != 1:
                    raise Refusal("UNCLASSIFIED_SITE", "%s: addresser tail" % name,
                                  "found %d %plane_slot/%bytes blocks, expected 1" % len(tails))
                counts["addr_tail"] += 1
                rows.append({"def": name, "line": tails[0], "cls": "addr_tail",
                             "text": lines[tails[0] - 1].strip()})
            claimed = set()
            for t in tails:
                if kind == "func.def":
                    claimed |= {t, t + 1}
            for off in range(a - 1, b):
                ln = lines[off]
                no = off + 1
                if not WATCH.search(ln) or no in claimed:
                    continue
                hit = None
                for rx, cls in ((R_STRIDE, "stride_const"), (R_PAIRDEF, "pair_def"),
                                (R_PAIRSCALE, "pair_scale"), (R_GAPADD, "gap_add"),
                                (R_PAGECONST, "page_const"), (R_PAGEUSE, "page_use"),
                                (R_POSUSE, "pos_use"), (R_SELUSE, "select_use")):
                    m = rx.match(ln)
                    if m:
                        hit = (cls, m)
                        break
                if hit is None:
                    raise Refusal("UNCLASSIFIED_SITE", "%s:%d" % (name, no), ln.strip())
                cls, m = hit
                if cls == "stride_const" and int(m.group("v")) != FP8_POS:
                    raise Refusal("UNEXPECTED_STRIDE", "%s:%d" % (name, no),
                                  "%%%s = %s : offset (this patch pins %d)"
                                  % (m.group("n"), m.group("v"), FP8_POS))
                if cls == "page_const" and int(m.group("v")) != FP8_PAGE:
                    raise Refusal("UNEXPECTED_STRIDE", "%s:%d" % (name, no),
                                  "%%page_bytes = %s : offset (this patch pins %d)"
                                  % (m.group("v"), FP8_PAGE))
                if cls == "pair_scale" and m.group("mul") != "k_plane":
                    raise Refusal("UNCLASSIFIED_SITE", "%s:%d" % (name, no),
                                  "%%%s is scaled by %%plane_stride but is not a %%k_plane"
                                  % m.group("res"))
                if cls == "gap_add" and not (m.group("res").startswith("v")
                                             and m.group("base").startswith("k")):
                    raise Refusal("UNCLASSIFIED_SITE", "%s:%d" % (name, no),
                                  "%%%s = %%%s + %%plane_stride is not a K->V gap"
                                  % (m.group("res"), m.group("base")))
                if cls == "pos_use" and m.group("mul") in ("plane", "pool"):
                    raise Refusal("UNCLASSIFIED_SITE", "%s:%d" % (name, no),
                                  "%%%s advances by %%plane, not by position" % m.group("res"))
                counts[cls] += 1
                rows.append({"def": name, "line": no, "cls": cls, "text": ln.strip()})
    return rows, counts


def plane_evidence(lines, spans, kv_defs):
    """Prove, per caller, that %k_plane = index.mul %<src>, %c2 with %<src> bounded — the pair
    layout and the halved pair stride hold only for an even plane. Returns the pair count
    (max(src range) + 1, ranges being inclusive as elsewhere in this program)."""
    hi = 0
    for name in kv_defs:
        for kind, a, b in spans.get(name, ()):
            if kind == "func.def":
                continue
            src = None
            n = 0
            for ln in lines[a - 1:b]:
                m = R_KPLANE.match(ln)
                if m:
                    src, n = m.group("src"), n + 1
            if src is None or n != 1:
                raise Refusal("PLANE_NOT_EVEN", name,
                              "%d `%%k_plane = index.mul %%<src>, %%c2` line(s); the pair "
                              "addressing needs exactly one, provably even" % n)
            top = None
            for ln in lines[a - 1:b]:
                m = R_ASSUME.search(ln)
                if m and m.group("src") == src:
                    top = int(m.group("hi"))
            if top is None:
                raise Refusal("PLANE_NOT_EVEN", "%s (%%%s)" % (name, src),
                              "no index.assume range on the plane source, so evenness and the "
                              "pair count cannot be read out of the artifact")
            hi = max(hi, top)
    return hi + 1


def patch(text, expected, sites=None, k_bytes=528, v_bytes=576, verbose=True, kv_defs=None,
          pool_expect=None):
    kv_defs = kv_defs or KV_DEFS
    lines = text.splitlines(keepends=True)
    defs = parse_defs(lines)
    spans = def_spans(defs, lines)

    absent = [n for n in kv_defs if n not in spans]
    if absent and not expected.get("__partial__"):
        raise Refusal("INVENTORY_MISMATCH", "definitions",
                      "KV definitions absent from this program: %s" % ", ".join(absent))
    rows, counts = classify(lines, spans, kv_defs)
    if sites is not None:
        want = sorted(n for n, v in sites.items() if v == FP8_POS)
        got = sorted({r["def"] for r in rows if r["cls"] == "stride_const"})
        if want != got:
            raise Refusal("INVENTORY_MISMATCH", "records/kv-sites",
                          "the inventory lists %d defs with an inline %d stride, the program %d"
                          % (len(want), FP8_POS, len(got)))

    for cls, want in expected.items():
        if cls.startswith("__"):
            continue
        if counts[cls] != want:
            raise Refusal("COUNT_MISMATCH", cls,
                          "expected %d site(s), found %d: %s"
                          % (want, counts[cls], ", ".join(
                              "%s:%d" % (r["def"], r["line"]) for r in rows if r["cls"] == cls)))

    record = k_bytes + v_bytes
    if record % 2 or (k_bytes + v_bytes) % 16 or k_bytes % 16:
        raise Refusal("KV_GAP_SHAPE", "pair record",
                      "K %d and record K+V %d must both be multiples of 16 B (four-register "
                      "payload loads) and their sum even (halved pair stride)" % (k_bytes, record))
    half = record // 2            # %k_plane even => %k_plane x pool x half == pair x pool x record
    page = record * SLOTS_PER_PAGE
    # `pairs` must be known before the addresser is rewritten: the new index.assume on %plane
    # (2*pairs-1) is what makes index.div/index.rem acceptable to the target — an unbounded
    # index fails TARGET/003 "address-width 'u32' ... constraint 'amdgpu.address.u32' is not
    # satisfied", observed on gfx1151 when this patch first tried the bare %plane. The range is
    # a promise the callers keep: every one of them builds %k_plane = index.mul %<src>, %c2 with
    # %<src> assumed 0..pairs-1 (plane_evidence refuses otherwise), so plane <= 2*pairs-2.
    pairs = plane_evidence(lines, spans, kv_defs)

    repl = {}

    def put(idx, new_lines):
        repl[idx] = new_lines

    scale_defs = {r["def"] for r in rows if r["cls"] == "pair_scale"}
    for r in rows:
        idx = r["line"] - 1
        i = re.match(r"\s*", lines[idx]).group(0)
        cls = r["cls"]
        if cls == "stride_const":
            nm = re.match(r"^\s*%(?P<n>\w+) = ", lines[idx]).group("n")
            if nm == "position_bytes":
                put(idx, [
                    i + "// f4e2m1 favourable geometry (lane B): a position RECORD carries the K\n",
                    i + "// plane (528 B = 512 payload + 8 e8m0 + 8 pad) and the V plane (576 B\n",
                    i + "// = 512 payload + 64 e8m0), so the arena is addressed by\n",
                    i + "// (pair = plane/2, slot) with a constant K->V gap of 528 B inside it.\n",
                    i + "%c2 = index.constant 2 : index\n",
                    i + "%%max_plane = index.constant %d : index\n" % (2 * pairs - 1),
                    i + "%bounded_plane = index.assume %plane [range(%plane, 0, %max_plane)] : "
                    "index\n",
                    i + "%%position_bytes = index.constant %d : offset\n" % record,
                    i + "%%kv_gap = index.constant %d : offset\n" % k_bytes,
                ])
            else:
                put(idx, [i + "%%pos_bytes = index.constant %d : offset\n" % record])
            r["after"] = "%%%s = %d : offset (was %d)" % (nm, record, FP8_POS)
        elif cls == "page_const":
            put(idx, [i + "%%page_bytes = index.constant %d : offset\n" % page])
            r["after"] = "%%page_bytes = %d : offset (was %d)" % (page, FP8_PAGE)
        elif cls == "pair_def":
            new = []
            if r["def"] in scale_defs:
                new.append(i + "%%pair_half = index.constant %d : offset\n" % half)
                new.append(i + "%pair_stride = index.scale %pool, %pair_half : "
                               "index, offset -> offset\n")
            new.append(i + "%%kv_gap = index.constant %d : offset\n" % k_bytes)
            put(idx, new)
            r["after"] = "%%plane_stride -> %s" % " + ".join(
                x.strip().split(" = ")[0] for x in new)
        elif cls == "pair_scale":
            put(idx, [lines[idx].replace("%plane_stride", "%pair_stride")])
            r["after"] = lines[idx].strip().replace("%plane_stride", "%pair_stride")
        elif cls == "gap_add":
            put(idx, [lines[idx].replace("%plane_stride", "%kv_gap")])
            r["after"] = lines[idx].strip().replace("%plane_stride", "%kv_gap")
        elif cls == "addr_tail":
            put(idx, [
                i + "%pair = index.div %bounded_plane, %c2 : index\n",
                i + "%isv = index.rem %bounded_plane, %c2 : index\n",
                i + "%pair_slot = index.madd %pair, %pool, %slot : index\n",
                i + "%%bytes_k = index.scale %%pair_slot, %%position_bytes : index, "
                "offset -> offset\n" % (),
                i + "%%bytes_v = index.scale %%isv, %%kv_gap : index, offset -> offset\n" % (),
                i + "%bytes = index.add %bytes_k, %bytes_v : offset\n",
            ])
            put(idx + 1, [])
            r["after"] = "pair = plane/2; bytes = (pair*pool + slot)*%d + (plane%%2)*%d" \
                         % (record, k_bytes)

    new_lines = []
    for idx in range(len(lines)):
        new_lines.extend(repl[idx] if idx in repl else [lines[idx]])
    new_text = "".join(new_lines)

    if pool_expect is not None:
        new_text = fix_pool_bound(new_text, pool_expect)

    post_check(new_text, text, defs=len(defs), record=record, k_bytes=k_bytes,
               v_bytes=v_bytes, page=page, kv_defs=kv_defs)
    rows.sort(key=lambda r: r["line"])
    if verbose:
        print_sites(rows, counts, kv_defs)
    return new_text, rows, counts


# The pool_arg bound the fp4 pair geometry's own serve-time materialization produces:
# 64 GiB / 12,928 B per pool index (8,832 KV + 4,096 draft) = 5,315,552 (Part A, measured
# apu-bench-20261210; records/partA-divisor.json). The base program declares the fp8-era
# bound 4,194,304 (64 GiB / 16,384, drafting off).
FP8_POOL_BOUND = 4194304
FP4_POOL_BOUND = 5315552
R_POOL_ASSUME = re.compile(
    r"^(\s*%pool = index\.assume %pool_arg \[range\(%pool_arg, (16|1), )(\d+)(\)\] : index)\s*$")
POOL_EXPECT_FULL = {16: 9, 1: 4}        # the deployed program's fp8-bounded assume set


def fix_pool_bound(text, expect):
    """Rewrite the inherited fp8 pool_arg bound to the fp4 geometry's own bound.
    Fail-closed: the full set of 4,194,304-bounded assumes (lo -> count) must equal `expect`
    before anything is rewritten, and no 4,194,304 may survive the rewrite."""
    lines = text.splitlines(keepends=True)
    hits = []
    found = {}
    for i, ln in enumerate(lines):
        m = R_POOL_ASSUME.match(ln)
        if m and int(m.group(3)) == FP8_POOL_BOUND:
            hits.append((i, int(m.group(2))))
            found[int(m.group(2))] = found.get(int(m.group(2)), 0) + 1
    want = {int(k): v for k, v in expect.items()}
    if found != want:
        raise Refusal("POOL_BOUND_MISMATCH", "pool_arg assume",
                      "expected %s site(s) at the fp8 bound %d, found %s at lines %s"
                      % (want, FP8_POOL_BOUND, found,
                         ", ".join("%d(lo=%d)" % (i + 1, lo) for i, lo in hits)))
    for i, _lo in hits:
        m = R_POOL_ASSUME.match(lines[i])
        lines[i] = "%s%d%s\n" % (m.group(1), FP4_POOL_BOUND, m.group(4))
    new_text = "".join(lines)
    if str(FP8_POOL_BOUND) in new_text:
        raise Refusal("POOL_BOUND_MISMATCH", "pool_arg assume",
                      "a %d bound survived the rewrite" % FP8_POOL_BOUND)
    return new_text


def post_check(new_text, old_text, defs, record, k_bytes, v_bytes, page, kv_defs):
    lines = new_text.splitlines(keepends=True)
    spans = def_spans(parse_defs(lines), lines)
    for name in kv_defs:
        for kind, a, b in spans.get(name, ()):
            for off in range(a - 1, b):
                ln = lines[off]
                m = R_STRIDE.match(ln)
                if m and int(m.group("v")) == FP8_POS:
                    raise Refusal("POST_CONDITION", "%s:%d" % (name, off + 1),
                                  "a %d stride survived the patch" % FP8_POS)
                m = R_PAGECONST.match(ln)
                if m and int(m.group("v")) == FP8_PAGE:
                    raise Refusal("POST_CONDITION", "%s:%d" % (name, off + 1),
                                  "a %d page stride survived the patch" % FP8_PAGE)
                if "%plane_stride" in ln:
                    raise Refusal("POST_CONDITION", "%s:%d" % (name, off + 1),
                                  "the retired %plane_stride symbol is still referenced")
    for name in kv_defs:
        for kind, a, b in spans.get(name, ()):
            body = "".join(lines[a - 1:b])
            for sym in NEW_SYMBOLS:
                use = re.search("%%(?:%s)\\b" % sym, body)
                if use is None:
                    continue
                dfn = re.search(r"^\s*%" + sym + r" = ", body, re.M)
                if dfn is None:
                    raise Refusal("POST_CONDITION", "%s: %%%s" % (name, sym),
                                  "referenced but never defined in this definition")
                if dfn.start() > use.start():
                    raise Refusal("POST_CONDITION", "%s: %%%s" % (name, sym),
                                  "used at offset %d, defined at %d — the constant does not "
                                  "dominate the use" % (use.start(), dfn.start()))
    got_defs = len(parse_defs(lines))
    if got_defs != defs:
        raise Refusal("POST_CONDITION", "definition count", "%d before, %d after" % (defs,
                                                                                      got_defs))
    for pat in (r"kernel\.launch @", r"%pos_bytes = index\.constant 2048 : offset",
                r"@g_kv_offset\("):
        n0, n1 = len(re.findall(pat, old_text)), len(re.findall(pat, new_text))
        if n0 != n1:
            raise Refusal("POST_CONDITION", pat, "%d before, %d after" % (n0, n1))
    if k_bytes + v_bytes != record or record * SLOTS_PER_PAGE != page:
        raise Refusal("POST_CONDITION", "geometry", "K+V, record and page disagree")


def print_sites(rows, counts, kv_defs):
    print("sites   %d classified references in %d definition(s) of %d named"
          % (len(rows), len({r["def"] for r in rows}), len(kv_defs)))
    print("class   " + "  ".join("%s=%d" % (c, counts[c]) for c in EXPECTED_FULL))
    print()
    print("%-8s %-34s %-13s %s" % ("line", "definition", "class", "change"))
    print("-" * 112)
    for r in rows:
        print("%-8d %-34s %-13s %s" % (r["line"], r["def"][:34], r["cls"],
                                       (r.get("after") or r["text"])[:78]))


def accounting(new_text, kv_defs, k_bytes, v_bytes):
    """Bytes/token DERIVED FROM THE PATCHED TEXT: every factor is read back out of the program."""
    lines = new_text.splitlines(keepends=True)
    defs = parse_defs(lines)
    spans = def_spans(defs, lines)
    kind, a, b = spans["g_kv_offset8"][0]
    body = "".join(lines[a - 1:b])
    rec = int(re.search(r"%position_bytes = index\.constant (\d+) : offset", body).group(1))
    gap = int(re.search(r"%kv_gap = index\.constant (\d+) : offset", body).group(1))
    pairs = plane_evidence(lines, spans, kv_defs)
    kblines = [off for name in kv_defs for kind, a, b in spans.get(name, ())
               for off in range(a - 1, b)]
    pages = sorted({int(R_PAGECONST.match(lines[off]).group("v")) for off in kblines
                    if R_PAGECONST.match(lines[off])})
    npos = len([off for off in kblines if R_STRIDE.match(lines[off])])
    npage = len([off for off in kblines if R_PAGECONST.match(lines[off])])
    print("--- byte accounting, read back out of the patched program ---")
    print("addresser %s line %d: (pair*pool + slot) x %d + (plane mod 2) x %d"
          % ("g_kv_offset8", a, rec, gap))
    print("          record %d = K half %d + V half %d  (declared %d + %d) : %s"
          % (rec, gap, rec - gap, k_bytes, v_bytes,
             "OK" if (gap, rec - gap) == (k_bytes, v_bytes) else "NO"))
    print("          16 B alignment: record %s, K half %s, V half %s"
          % tuple("OK" if x % 16 == 0 else "NO" for x in (rec, gap, rec - gap)))
    print("constants %d stride site(s) at %d B in the %d KV defs; %d %%page_bytes site(s) at %s B;"
          " 16 x %d = %d : %s"
          % (npos, rec, len(kv_defs), npage, pages, rec, rec * 16,
             "OK" if pages in ([], [rec * 16]) else "NO"))
    print("pairs     %d from the callers' own index.assume (0..%d, inclusive) x 2 planes = %d "
          "planes — the storage's plane_count is 16 too" % (pairs, pairs - 1, pairs * 2))
    tok = rec * pairs
    print("token     %d pairs x %d B = %d B/token" % (pairs, rec, tok))
    print("          = K payload %d + K scales %d + K pad %d + V payload %d + V scales %d"
          % (pairs * 512, pairs * 8, pairs * 8, pairs * 512, pairs * 64))
    print("          sum %d : %s" % (pairs * (512 + 8 + 8 + 512 + 64),
                                      "OK" if pairs * (512 + 8 + 8 + 512 + 64) == tok else "NO"))
    for label, ref in (("design 8,768 (K unpadded 520)", 8 * 520 + 8 * 576),
                       ("lane 1 8,704 (block_1d-32)", 16 * 544),
                       ("fp8 today 16,384", 16 * 1024)):
        print("vs %-28s %7d -> %+6d B/token (%+.2f %%)"
              % (label, ref, tok - ref, 100.0 * (tok - ref) / ref))
    print("pool      bound %d (was %d): 64 GiB / 12,928 B per index (8,832 KV + 4,096 draft)"
          % (FP4_POOL_BOUND, FP8_POOL_BOUND))
    print("arena     fp8-era pool %d x %d B = %d B (%.2f GiB); fp4 bound pool %d x %d B = %d B"
          " (%.2f GiB); delta vs fp8 at same pool %+.1f %%"
          % (FP8_POOL_BOUND, tok, FP8_POOL_BOUND * tok, FP8_POOL_BOUND * tok / 2.0 ** 30,
             FP4_POOL_BOUND, tok, FP4_POOL_BOUND * tok, FP4_POOL_BOUND * tok / 2.0 ** 30,
             100.0 * (tok - 16384) / 16384))
    return {"record_bytes": rec, "k_position_bytes": gap, "v_position_bytes": rec - gap,
            "pairs": pairs, "bytes_per_token": tok, "page_bytes": rec * 16,
            "design_bytes_per_token": 8768, "delta_vs_design": tok - 8768,
            "pool_arg_bound": FP4_POOL_BOUND, "pool_arg_bound_was": FP8_POOL_BOUND,
            "arena_bytes_at_pool_4194304": FP8_POOL_BOUND * tok,
            "arena_bytes_at_pool_bound": FP4_POOL_BOUND * tok}


# --------------------------------------------------------------------------- selftest
def reduced_program(bad=None):
    """A reduced program carrying one instance of every classified site: the addresser, a
    group-1 caller (addresser + K->V add), a split caller (position adds) and a self-addressing
    caller (pair scale, page arithmetic, select). `bad` injects a defect for a negative control."""
    addr = (
        "func.def inline @g_kv_offset8(%origins: buffer, %row: index, %position: index, "
        "%blocks: index, %plane: index, %pool: index) -> (offset) {\n"
        "  %c1 = index.constant 1 : index\n"
        "  %c16 = index.constant 16 : index\n"
        "  %record_stride = index.constant 40 : offset\n"
        "  %position_bytes = index.constant 1024 : offset\n"
        "  %bounded_row = index.assume %row [range(%row, 0, 2147483646)] : index\n"
        "  %slot = index.add %page_base, %within : index\n"
        "  %plane_slot = index.madd %plane, %pool, %slot : index\n"
        "  %bytes = index.scale %plane_slot, %position_bytes : index, offset -> offset\n"
        "  func.return %bytes : offset\n"
        "}\n")
    g1 = (
        "kernel.def target(@rdna3) export(\"g_red_read\") @g_red_read(%o: buffer, "
        "%arena: buffer, %layer: index, %pool: index) {\n"
        "  %layer_b = index.assume %layer [range(%layer, 0, 7)] : index\n"
        "  %pool = index.assume %pool_arg [range(%pool_arg, 16, 4194304)] : index\n"
        "  %c2 = index.constant 2 : index\n"
        "  %k_plane = index.mul %layer_b, %c2 : index\n"
        "  %pos_bytes = index.constant 1024 : offset\n"
        "  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset\n"
        "  %ko = func.call @g_kv_offset8(%o, %row, %pos, %blocks, %k_plane, %pool) : "
        "(buffer, index, index, index, index, index) -> (offset)\n"
        "  %vo = index.add %ko, %plane_stride : offset\n"
        "}\n")
    sp = (
        "kernel.def target(@rdna3) export(\"g_red_split\") @g_red_split(%o: buffer, "
        "%arena: buffer, %layer: index, %pool: index) {\n"
        "  %layer_b = index.assume %layer [range(%layer, 0, 7)] : index\n"
        "  %pool = index.assume %pool_arg [range(%pool_arg, 1, 4194304)] : index\n"
        "  %c2 = index.constant 2 : index\n"
        "  %k_plane = index.mul %layer_b, %c2 : index\n"
        "  %pos_bytes = index.constant 1024 : offset\n"
        "  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset\n"
        "  %ko_base = func.call @g_kv_offset8(%o, %row, %lo_pos, %blocks, %k_plane, %pool) : "
        "(buffer, index, index, index, index, index) -> (offset)\n"
        "  %j_off = index.scale %j, %pos_bytes : index, offset -> offset\n"
        "  %ko = index.add %ko_base, %j_off : offset\n"
        "  %vo = index.add %ko, %plane_stride : offset\n"
        "}\n")
    sa = (
        "kernel.def target(@rdna3) export(\"g_red_far\") @g_red_far(%o: buffer, "
        "%arena: buffer, %layer: index, %pool: index) {\n"
        "  %layer_b = index.assume %layer [range(%layer, 0, 7)] : index\n"
        "  %c2 = index.constant 2 : index\n"
        "  %k_plane = index.mul %layer_b, %c2 : index\n"
        "  %pos_bytes = index.constant 1024 : offset\n"
        "  %page_bytes = index.constant 16384 : offset\n"
        "  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> offset\n"
        "  %k_plane_off = index.scale %k_plane, %plane_stride : index, offset -> offset\n"
        "  %v_plane_off = index.add %k_plane_off, %plane_stride : offset\n"
        "  %pg_off = index.scale %phys, %page_bytes : index, offset -> offset\n"
        "  %kk_off0 = index.scale %k_in_pg, %pos_bytes : index, offset -> offset\n"
        "  %ld_d1 = scf.select %is_k, %c128_o, %pos_bytes : offset\n"
        "  %ko_far = index.add %k_plane_off, %pg_off : offset\n"
        "  %vo_far = index.add %ko_far, %plane_stride : offset\n"
        "}\n")
    if bad == "unclassified":
        sp = sp.replace("%vo = index.add %ko, %plane_stride : offset",
                        "%vo = index.sub %ko, %plane_stride : offset")
    elif bad == "odd_plane":
        g1 = g1.replace("%k_plane = index.mul %layer_b, %c2 : index",
                        "%k_plane = index.add %layer_b, %c1 : index")
    elif bad == "page_shape":
        sa = sa.replace("%page_bytes = index.constant 16384 : offset",
                        "%page_bytes = index.constant 8192 : offset")
    elif bad == "missing_class":
        g1 = g1.replace("  %vo = index.add %ko, %plane_stride : offset\n", "")
    elif bad == "foreign_stride":       # a second %pos_bytes at another region's stride
        g1 = g1.replace("  %vo = index.add %ko, %plane_stride : offset\n",
                        "  %vo = index.add %ko, %plane_stride : offset\n"
                        "  %pos_bytes = index.constant 2048 : offset\n")
    elif bad == "late_def":             # %plane_stride defined after its use
        g1 = (g1.replace("  %plane_stride = index.scale %pool, %pos_bytes : index, offset "
                         "-> offset\n", "")
              .replace("  %vo = index.add %ko, %plane_stride : offset\n",
                       "  %vo = index.add %ko, %plane_stride : offset\n"
                       "  %plane_stride = index.scale %pool, %pos_bytes : index, offset -> "
                       "offset\n"))
    elif bad == "count":
        g1 = g1.replace("  %vo = index.add %ko, %plane_stride : offset\n",
                        "  %vo = index.add %ko, %plane_stride : offset\n"
                        "  %vo2 = index.add %ko, %plane_stride : offset\n")
    elif bad == "pool_bound":         # a second lo=1 assume at the fp8 bound
        sp = sp.replace("  %pool = index.assume %pool_arg [range(%pool_arg, 1, 4194304)] : index\n",
                        "  %pool = index.assume %pool_arg [range(%pool_arg, 1, 4194304)] : index\n"
                        "  %pool2 = index.assume %pool_arg [range(%pool_arg, 1, 4194304)] : index\n")
    return "target.decl @device\n" + addr + g1 + sp + sa


REDUCED = ["g_kv_offset8", "g_red_read", "g_red_split", "g_red_far"]
REDUCED_EXPECT = {"stride_const": 4, "pair_def": 3, "pair_scale": 1, "gap_add": 4,
                  "page_const": 1, "page_use": 1, "pos_use": 2, "select_use": 1,
                  "addr_tail": 1, "__partial__": True}


def selftest():
    text = reduced_program()
    writesafety.safe_write(str(HERE / "selftest.reduced.loom"), text,
          what="selftest reduced program", force="--force" in sys.argv)
    for bad in ("unclassified", "odd_plane", "page_shape", "missing_class", "count",
                "pool_bound"):
        pathlib.Path(HERE / ("selftest.reduced.%s.loom" % bad)).write_text(reduced_program(bad))
    print("=== selftest: reduced program %d lines, %d defs, 1 addresser + 3 caller shapes"
          % (len(text.splitlines()), len(REDUCED)))
    pool_expect = {16: 1, 1: 1}        # one lo=16 + one lo=1 assume in the reduced program
    ok = True
    try:
        out, rows, counts = patch(text, REDUCED_EXPECT, sites=None, verbose=False,
                                  kv_defs=REDUCED, pool_expect=pool_expect)
    except Refusal as e:
        print("  positive case REFUSED: %s" % e)
        return 1
    want = {"%pos_bytes = index.constant 1104 : offset": 3,
            "%position_bytes = index.constant 1104 : offset": 1,
            "%kv_gap = index.constant 528 : offset": 4,
            "%pair_stride = index.scale %pool, %pair_half : index, offset -> offset": 1,
            "%pair_half = index.constant 552 : offset": 1,
            "%page_bytes = index.constant 17664 : offset": 1,
            "%pair = index.div %bounded_plane, %c2 : index": 1,
            "%isv = index.rem %bounded_plane, %c2 : index": 1,
            "%bounded_plane = index.assume %plane [range(%plane, 0, %max_plane)] : index": 1,
            "%max_plane = index.constant 15 : index": 1,
            "%bytes = index.add %bytes_k, %bytes_v : offset": 1,
            "%pool = index.assume %pool_arg [range(%pool_arg, 16, 5315552)] : index": 1,
            "%pool = index.assume %pool_arg [range(%pool_arg, 1, 5315552)] : index": 1}
    for pat, n in want.items():
        got = sum(1 for l in out.splitlines() if l.strip() == pat)
        print("  %-62s x%d %s" % (pat, got, "OK" if got == n else "FAIL want %d" % n))
        ok = ok and got == n
    for gone in ("%plane_stride", "index.constant 1024 : offset",
                 "index.constant 16384 : offset", "%plane_slot", "4194304"):
        got = sum(1 for l in out.splitlines() if gone in l)
        print("  %-62s x%d %s" % ("retired " + gone, got, "OK" if got == 0 else "FAIL"))
        ok = ok and got == 0
    print("  classes  " + " ".join("%s=%d" % (c, counts[c]) for c in EXPECTED_FULL))
    print("  sites    %d, each printed with its line number:" % len(rows))
    for r in rows:
        print("    line %-5d %-12s %-13s %s" % (r["line"], r["def"], r["cls"],
                                                (r.get("after") or r["text"])[:66]))
    print("  negative controls (each must be refused, by name):")
    for bad, code in (("unclassified", "UNCLASSIFIED_SITE"), ("odd_plane", "PLANE_NOT_EVEN"),
                      ("page_shape", "UNEXPECTED_STRIDE"), ("missing_class", "COUNT_MISMATCH"),
                      ("count", "COUNT_MISMATCH"), ("foreign_stride", "UNEXPECTED_STRIDE"),
                      ("late_def", "POST_CONDITION"), ("pool_bound", "POOL_BOUND_MISMATCH")):
        try:
            patch(reduced_program(bad), REDUCED_EXPECT, sites=None, verbose=False,
                  kv_defs=REDUCED, pool_expect=pool_expect)
            print("    %-14s NOT REFUSED                                 FAIL" % bad)
            ok = False
        except Refusal as e:
            good = e.code == code
            print("    %-14s %-19s %s" % (bad, e.code, "OK" if good else "FAIL want " + code))
            ok = ok and good
    try:
        patch(text, EXPECTED_FULL, sites=None, verbose=False, kv_defs=REDUCED,
              pool_expect=POOL_EXPECT_FULL)
        print("    %-14s NOT REFUSED (the full-program count table is advisory)  FAIL" % "full")
        ok = False
    except Refusal as e:
        print("    %-14s %-19s OK (reduced program cannot pass the deployed count table)"
              % ("full", e.code))
    print("selftest %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("program", nargs="?", default=str(HERE / "llm.base.loom"))
    ap.add_argument("out", nargs="?", default=str(HERE / "llm.f4e2m1-pair-kv.loom"))
    ap.add_argument("--from-sha", default=BASE_SHA,
                    help="pinned base sha256; pass '' to patch an unpinned program")
    ap.add_argument("--sites-json", default=str(DEFAULT_SITES),
                    help="site inventory to cross-check; 'none' skips it")
    ap.add_argument("--k-bytes", type=int, default=528)
    ap.add_argument("--v-bytes", type=int, default=576)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="override the write-safety refusal on the committed selftest "
                         "reduced program (the import-time guard also reads this from argv)")
    ap.add_argument("--record-json", default=None)
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    text = pathlib.Path(args.program).read_text()
    got_sha = sha256(text)
    if args.from_sha and got_sha != args.from_sha:
        sys.exit("Refusal BASE_SHA_MISMATCH at %s — sha256 %s, pinned %s; nothing written"
                 % (args.program, got_sha, args.from_sha))
    sites = None
    if args.sites_json.lower() != "none":
        inv = json.load(open(args.sites_json, encoding="utf-8"))
        if inv["sha256"] != got_sha:
            sys.exit("Refusal BASE_SHA_MISMATCH at %s — the site inventory was built from %s; "
                     "nothing written" % (args.program, inv["sha256"][:12]))
        sites = {s["name"]: next((x["bytes"] for x in s["inline_strides"]
                                  if x["bytes"] == FP8_POS), 0) for s in inv["sites"]}
    try:
        new_text, rows, counts = patch(text, EXPECTED_FULL, sites=sites,
                                       k_bytes=args.k_bytes, v_bytes=args.v_bytes,
                                       pool_expect=POOL_EXPECT_FULL)
    except Refusal as e:
        sys.exit("%s; nothing written" % e)
    print()
    acct = accounting(new_text, KV_DEFS, args.k_bytes, args.v_bytes)
    print()
    print("base    %s (%s)  %d lines, %d defs (%d kernel.def), %d `kernel.launch @`"
          % (args.program, got_sha[:12], len(text.splitlines()), len(parse_defs(
              text.splitlines())), len([d for d in parse_defs(text.splitlines())
                                        if d[0] == "kernel.def"]),
              len(re.findall(r"kernel\.launch @", text))))
    nlines = len(new_text.splitlines())
    nd = parse_defs(new_text.splitlines())
    print("patched %d lines (+%d), %d defs (%d kernel.def), %d `kernel.launch @`"
          % (nlines, nlines - len(text.splitlines()), len(nd),
             len([d for d in nd if d[0] == "kernel.def"]),
             len(re.findall(r"kernel\.launch @", new_text))))
    if args.dry_run:
        print("dry-run: nothing written")
        return 0
    pathlib.Path(args.out).write_text(new_text)
    print("wrote   %s" % args.out)
    print("sha256  %s" % sha256(new_text))
    if args.record_json:
        with open(args.record_json, "w", encoding="utf-8") as fh:
            json.dump({"schema": "kv-fp4-patch/1", "base": args.program, "base_sha256": got_sha,
                       "out": args.out, "out_sha256": sha256(new_text),
                       "k_bytes": args.k_bytes, "v_bytes": args.v_bytes,
                       "sites": rows, "counts": counts, "accounting": acct}, fh,
                      indent=1, sort_keys=True)
        print("record  %s" % args.record_json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
