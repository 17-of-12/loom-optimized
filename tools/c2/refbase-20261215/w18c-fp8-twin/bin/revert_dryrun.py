#!/usr/bin/env python3
"""W18-C dry run v3: revert the fp8 patch on 534f6e73 -> f16 twin, fail-closed.

Generic inverse of the gen_fp8.py substitution class:
  1. func.call @g_kv_offset8(  -> func.call @g_kv_offset(   (1 per non-flash def,
     = pool-site count for flash defs: ts2/ts2_rdna4 2, partial/partial_rdna4 6)
  2. type swap f8E4M3 -> f16   (view/vector types)
  3. flash readers: drop the 2 extf f8E4M3->f16 lines per site; the load result is
     renamed to the name the extf fed (kh8_X -> kh_X), reconstructing
     gen_fp8's flash_site_old exactly.
  4. decode/writer intermediates renamed to the f16-form names
     (kh8->kh16, vh8->vh16, k8->k16, v8->v16).
  5. index.constant 1024 : offset -> 2048            (1 per def)
  6. g_ink_kv_prep_store: layer assume range 0..7 -> 0..47 (the gen_fp8 fix_layer change)

Oracle: for every def with an f16 ancestor (llm.spliced.loom), the reverted body
must be byte-identical to the ancestor modulo a leading target(@rdnaX) annotation.
attn_split/attn_split_span are C=256 in the deployed program vs C=64 in the
ancestor, so their oracle is "differs only in span-constant lines" (verified by
multiset normalization, not byte identity).
Post-fork defs (sconvt_dyn, span_l1) have no ancestor: mechanical class only.
Writes NO artifact.
"""
import difflib
import re
import sys

sys.path.insert(0, "/home/user/projects/loom-optimized/tmp/w18c-fp8-twin")
from extract_defs import all_defs

P534 = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom"
PSPL = "/home/user/projects/inkling/work/llm.spliced.loom"

DEFS = [
    ("g_ink_sconv1_dyn_kv_prep_store", "writer", 0),
    ("g_ink_sconvt_dyn_kv_prep_store", "writer", 0),
    ("g_ink_kv_prep_store", "writer", 0),
    ("g_ink_kv_prep_store_lv", "writer", 0),
    ("g_ink_attn_split", "decode-reader", 0),
    ("g_ink_attn_split_span", "decode-reader", 0),
    ("g_ink_attn_split_span_l1", "decode-reader", 0),
    ("g16_ink_attn_split_listed", "decode-reader", 0),
    ("g_ink_attention_flash2_ts2", "flash-reader", 2),
    ("g_ink_attention_flash2_ts2_rdna4", "flash-reader", 2),
    ("g_ink_attention_flash2_partial", "flash-reader", 6),
    ("g_ink_attention_flash2_partial_rdna4", "flash-reader", 6),
]
# deployed C=256 vs ancestor C=64: these defs' oracle is span-constant-only diff
C256_DEFS = {"g_ink_attn_split", "g_ink_attn_split_span"}
# expected f8E4M3 occurrences per def body (w17d census cross-check: census counts
# LINES, these are OCCURRENCES; load lines carry two)
EXPECT_F8 = {
    "g_ink_sconv1_dyn_kv_prep_store": 8,
    "g_ink_sconvt_dyn_kv_prep_store": 8,
    "g_ink_kv_prep_store": 8,
    "g_ink_kv_prep_store_lv": 8,
    "g_ink_attn_split": 16,
    "g_ink_attn_split_span": 16,
    "g_ink_attn_split_span_l1": 48,
    "g16_ink_attn_split_listed": 8,
    "g_ink_attention_flash2_ts2": 16,
    "g_ink_attention_flash2_ts2_rdna4": 16,
    "g_ink_attention_flash2_partial": 48,
    "g_ink_attention_flash2_partial_rdna4": 48,
}


def get_def(text, name):
    lines, spans = all_defs(text)
    if name not in spans:
        return None
    i, j = spans[name]
    return "\n".join(lines[i:j])


def norm_ann(s):
    return re.sub(r"^kernel\.def (?:target\(@\w+\) )?", "kernel.def ", s, count=1)


def revert(body, kind, name, n_sites=0, name_layer_fix=None):
    if name_layer_fix is None:
        name_layer_fix = {}
    log = {}

    def sub(old, new, expect, label):
        nonlocal body
        c = body.count(old)
        if c != expect:
            raise SystemExit("REVERT FAIL [%s]: %s expected %d, found %d" % (kind, label, expect, c))
        log[label] = c
        body = body.replace(old, new)

    n = body.count("func.call @g_kv_offset8(")
    if kind == "flash-reader":
        if n != n_sites:
            raise SystemExit("REVERT FAIL [flash]: off8 calls expected %d (pool sites), found %d" % (n_sites, n))
    elif n != 1:
        raise SystemExit("REVERT FAIL [%s]: off8 calls expected 1, found %d" % (kind, n))
    sub("func.call @g_kv_offset8(", "func.call @g_kv_offset(", n, "off8->off")

    if kind == "flash-reader":
        pat = re.compile(r"^ *(%(\w+)) = vector\.extf %(\w+) : vector<16xf8E4M3> to vector<16xf16>\n", re.M)
        ms = list(pat.finditer(body))
        if len(ms) != 2 * n:
            raise SystemExit("REVERT FAIL [flash]: extf lines expected %d, found %d" % (2 * n, len(ms)))
        ren = {}
        for m in ms:
            ren[m.group(3)] = m.group(2)  # kh8_p0 -> kh_p0 (no % prefix)
        for src, dst in ren.items():
            body = re.sub(r"\b%s\b" % src, dst, body)
        body = pat.sub("", body)
        log["extf dropped+renames"] = len(ren)
    elif kind == "decode-reader":
        for a, b in (("kh8", "kh16"), ("vh8", "vh16")):
            body = re.sub(r"\b%s\b" % a, b, body)
            log["rename %s" % a] = 1
    elif kind == "writer":
        for a, b in (("k8", "k16"), ("v8", "v16")):
            body = re.sub(r"\b%s\b" % a, b, body)
            log["rename %s" % a] = 1
        if name_layer_fix.get("fix", False):
            sub("range(%layer_arg, 0, 7)]", "range(%layer_arg, 0, 47)]", 1, "layer assume 0..7->0..47")

    sub("index.constant 1024 : offset", "index.constant 2048 : offset", 1, "pos_bytes 1024->2048")
    nf8 = body.count("f8E4M3")
    log["f8E4M3 swapped"] = nf8
    body = body.replace("f8E4M3", "f16")
    if "f8E4M3" in body or "@g_kv_offset8" in body:
        raise SystemExit("REVERT FAIL [%s]: residue f8E4M3=%d off8=%d"
                         % (kind, body.count("f8E4M3"), body.count("@g_kv_offset8")))
    return body, log


def span_only_diff(a, b):
    """True iff every changed line between a and b differs only by 64<->256 / 63<->255."""
    d = [l for l in difflib.unified_diff(a.split("\n"), b.split("\n"), lineterm="", n=0)
         if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    minus = sorted(l[1:] for l in d if l.startswith("-"))
    plus = sorted(l[1:] for l in d if l.startswith("+"))

    def norm(l):
        return l.replace("256", "64").replace("255", "63")
    return sorted(norm(l) for l in plus) == minus, len(d)


def main():
    text534 = open(P534).read()
    textspl = open(PSPL).read()
    print("== revert dry run on 534f6e73 (oracle: llm.spliced.loom f16 forms) ==")
    all_ok = True
    for name, kind, n_sites in DEFS:
        body = get_def(text534, name)
        if body is None:
            print("%-38s ABSENT" % name)
            continue
        try:
            rb, log = revert(body, kind, name, n_sites, {"fix": name == "g_ink_kv_prep_store"})
        except SystemExit as e:
            print("%-38s %s" % (name, e))
            all_ok = False
            continue
        if log.get("f8E4M3 swapped") + (2 * n_sites if kind == "flash-reader" else 0) != EXPECT_F8[name]:
            print("%-38s EXPECT-F8 MISMATCH: swapped %d (+%d extf), census says %d"
                  % (name, log["f8E4M3 swapped"], 2 * n_sites if kind == "flash-reader" else 0, EXPECT_F8[name]))
            all_ok = False
            continue
        anc = get_def(textspl, name)
        if anc is None:
            verdict = "NO F16 ANCESTOR (post-fork; mechanical class only)"
        elif name in C256_DEFS:
            ok, ndiff = span_only_diff(norm_ann(anc), norm_ann(rb))
            verdict = ("SPAN-CONSTANT-ONLY DIFF vs ancestor (%d diff lines)" % ndiff) if ok \
                else "ORACLE MISMATCH beyond span constants"
            if not ok:
                all_ok = False
        elif norm_ann(rb) == norm_ann(anc):
            verdict = "ORACLE BYTE-IDENTICAL"
        else:
            verdict = "ORACLE MISMATCH"
            all_ok = False
        print("%-38s %-14s %s" % (name, kind, verdict))
        if verdict == "ORACLE MISMATCH":
            d = list(difflib.unified_diff(norm_ann(anc).split("\n"), norm_ann(rb).split("\n"),
                                          lineterm="", n=1, fromfile="spliced", tofile="reverted"))
            print("\n".join(d[:30]))
            print("(%d diff lines)" % len(d))
    print("\nVERDICT:", "revert count-exact; every ancestor-bearing def reproduces its f16 form"
          if all_ok else "REVERT FAILED — see above")


if __name__ == "__main__":
    main()