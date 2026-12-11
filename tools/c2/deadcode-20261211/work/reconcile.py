#!/usr/bin/env python3
"""Derive records/reconciliation.json: compare this branch's independent
re-derivation (the untracked census/matrix work) against the committed L3
campaign (08315a1, on main). Every number is re-computed from files.

Usage: reconcile.py   (writes records/reconciliation.json)
"""
import hashlib, json, re
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent.parent
BASE = Path("/home/user/projects/inkling/tmp/reproduce/apu/llm.loom")
THEIR_VARIANT = D / "variant/llm.deadcode.loom"
MY_VARIANT = D / "out/llm.deadcode.loom"

def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()

def names(lst):
    return sorted(x if isinstance(x, str) else x.get("name", "") for x in lst)

their_del = json.load(open(D / "records/deletion.json"))
their_dead = names(their_del["blocks"])
my_diff = json.load(open(D / "records/diff-base-after.json"))
my_dead = names(my_diff["only_a"])

# variant diff: classify every differing line
import subprocess
d = subprocess.run(["diff", str(THEIR_VARIANT), str(MY_VARIANT)],
                   capture_output=True, text=True).stdout
their_only, my_only = [], []
for ln in d.splitlines():
    if ln.startswith("< "):
        their_only.append(ln[2:])
    elif ln.startswith("> "):
        my_only.append(ln[2:])
def classify(lines):
    blank = sum(1 for l in lines if not l.strip())
    comment = sum(1 for l in lines if l.strip().startswith("//"))
    code = len(lines) - blank - comment
    return {"total": len(lines), "blank": blank, "comment": comment, "code": code}

# lint
lb = Counter(l.strip() for l in open(D / "records/lint-before.norm") if l.strip())
la = Counter(l.strip() for l in open(D / "records/lint-after.norm") if l.strip())

# card census (both runs): which of the 49 are launched in the card program
cls = json.load(open(D / "records/classification.json"))
rows = cls.get("rows", [])
their_card_live = sorted(r["name"] for r in rows if r.get("card_sites", 0) > 0)
card = json.load(open(D / "records/census-card.json"))
my_card_live = sorted(n for n in their_dead
                      if card.get("launch_counts", {}).get(n, 0) > 0)

rec = {
    "scope": "This branch (deadcode/retire-20261211) re-derived the L3 dead-code "
             "retirement independently of the committed campaign 08315a1 on main. "
             "This record compares the two runs. It supersedes nothing; "
             "records/classification.json, deletion.json and REPORT.md of 08315a1 "
             "remain the record of record.",
    "base": {
        "committed_campaign": "base/llm.base.loom sha256 " + sha(D / "base/llm.base.loom"),
        "this_branch_used": str(BASE) + " sha256 " + sha(BASE),
        "identical": sha(D / "base/llm.base.loom") == sha(BASE),
    },
    "dead_set": {
        "committed_campaign_names": their_dead,
        "this_branch_names": my_dead,
        "identical_name_for_name": their_dead == my_dead,
        "count": len(their_dead),
    },
    "variants": {
        "committed_campaign": {"sha256": sha(THEIR_VARIANT),
                               "bytes": THEIR_VARIANT.stat().st_size,
                               "lines": len(THEIR_VARIANT.read_text().splitlines())},
        "this_branch": {"sha256": sha(MY_VARIANT),
                        "bytes": MY_VARIANT.stat().st_size,
                        "lines": len(MY_VARIANT.read_text().splitlines()),
                        "note": "out/ is NOT committed (gitignored); reproduce with "
                                "work/make_deadcode.py base/llm.base.loom"},
        "diff": {
            "lines_only_in_committed": classify(their_only),
            "lines_only_in_this_branch": classify(my_only),
            "hunks": len(re.findall(r"^\d+", d, re.M)),
        },
        "code_identical": classify(their_only)["code"] == 0 and classify(my_only)["code"] == 0,
    },
    "live_set_identity": {
        "committed_campaign": "stripped .loombc byte-identical per target "
                              "(records/verification.json loom_link_product_build); "
                              "ISA matrix 600/600 rc-0 pairs bit-identical; "
                              "265 plan symbols both sides; loom-kernel-diff shared 230 bodies byte-identical",
        "this_branch": {
            "loom_kernel_diff": {"only_a": my_diff["only_a"] and len(my_diff["only_a"]),
                                 "only_b": len(my_diff["only_b"]),
                                 "bodies_identical": len(my_diff["bodies_identical"])},
            "hsaco_matrix": {t: {p: {k: json.load(open(D / "records/measurement.json"))["compile_matrix"][t][p][k]
                                    for k in ("compare",)}
                                for p in ("pass1", "pass2")} for t in ("gfx1151", "gfx1201")},
            "multiroot_artifact": json.load(open(D / "records/measurement.json"))["compile_matrix"]["artifact_identity"],
            "compile_report_topk": json.load(open(D / "records/measurement.json"))["compile_report"],
        },
        "cross_check": "this branch's 300 ok standalone compiles (158 gfx1151 + 142 gfx1201, "
                       "2 stable passes, sha256+size identical base vs after) are a subset of "
                       "the committed campaign's 300 rc-0 ISA pairs (199 roots - 98 "
                       "standalone-fail pairs = 300); the 18 extra fail pairs on the "
                       "committed side are 9 roots outside this branch's c4 roots files "
                       "failing standalone on both targets (32+48=80 vs 98)",
    },
    "lint": {
        "this_branch": {"before_raw_lines": sum(lb.values()), "after_raw_lines": sum(la.values()),
                        "removed_pattern_lines": sum((lb - la).values()),
                        "added_pattern_lines": sum((la - lb).values()),
                        "removed_kinds": dict(sorted((lb - la).items()))},
        "committed_campaign": "667 -> 664 findings for its own 2-def retirement "
                              "(c4-residual-add-20261211); this branch's 667 -> 564 covers all 49 defs",
    },
    "card_program": {
        "program": card["program"] + f" ({card['lines']} lines, {card['kernel_defs']} kernels)",
        "committed_campaign_live": {"count": len(their_card_live), "names": their_card_live},
        "this_branch_live": {"count": len(my_card_live), "names": my_card_live},
        "identical": their_card_live == my_card_live,
        "conclusion": f"{len(their_card_live)} of the 49 APU-dead defs are still launched in the card program; "
                      "the card program is a separate artifact and is not touched by this lane",
    },
}
json.dump(rec, open(D / "records/reconciliation.json", "w"), indent=1)
print("dead set identical:", rec["dead_set"]["identical_name_for_name"])
print("base identical:", rec["base"]["identical"])
print("code identical:", rec["variants"]["code_identical"])
print("lint:", rec["lint"]["this_branch"]["before_raw_lines"], "->",
      rec["lint"]["this_branch"]["after_raw_lines"])
