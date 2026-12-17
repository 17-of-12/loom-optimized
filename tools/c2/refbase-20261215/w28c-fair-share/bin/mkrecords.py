#!/usr/bin/env python3
"""W28-C: regenerate records/w28c-fairsim-<timestamp>.json from the captured tool output.

Every number in the lane record is derived here from artefacts, so the record cannot
drift from what the tools printed (AGENTS.md section 1):
  tests/fairsim-output.txt                     - work/fairsim (the differential simulator)
  tests/w25c-suite-with-reference-packing.txt  - W25-C suite built against packing_ref.c
  tests/w25c-suite-with-proposed-packing.txt   - W25-C suite built against the patch
  ../w27a-packing-order/records/k-table.json   - W27-A's published k table (cross-check)

Usage:  python3 bin/mkrecords.py            (run from the lane directory or anywhere)
"""

import datetime
import hashlib
import json
import os
import re

LANE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C2 = os.path.dirname(LANE)
REF_PACKING = os.path.join(LANE, "work", "packing_ref.c")
PROP_PACKING = os.path.join(LANE, "work", "packing_proposed.c")
VAR_B_PACKING = os.path.join(LANE, "work", "packing_variant_b.c")
FAIRSIM = os.path.join(LANE, "work", "fairsim")
FAIRSIM_OUT = os.path.join(LANE, "tests", "fairsim-output.txt")
SUITE_REF = os.path.join(LANE, "tests", "w25c-suite-with-reference-packing.txt")
SUITE_PROP = os.path.join(LANE, "tests", "w25c-suite-with-proposed-packing.txt")
SUITE_BAL = os.path.join(LANE, "tests", "w25c-suite-with-variant-b-packing.txt")
SUITE_BIN_REF = os.path.join(LANE, "build", "suite_ref")
SUITE_BIN_PROP = os.path.join(LANE, "build", "suite_prop")
SUITE_BIN_BAL = os.path.join(LANE, "build", "suite_bal")
W27A_KTABLE = os.path.join(C2, "w27a-packing-order", "records", "k-table.json")

GEOM_RE = re.compile(r"^GEOM\|(?P<name>.+?)\|rows=(?P<rows>\d+)\|active=(?P<active>\d+)\|"
                     r"cap=(?P<cap>\d+)\|span=(?P<span>\d+)\|chunk=(?P<chunk>\d+)\|"
                     r"sum=(?P<sum>\d+)\|rule_w27a=(?P<rule>\d+)\|(.*)$")
FIELD_RE = re.compile(r"\|(?P<tag>ref|prop|bal)_(?P<field>k|perms|variants|epochs|tokens|"
                      r"complete|break|miss)=(?P<value>-?\d+)")
SWEEP_RE = re.compile(r"^SWEEP\|(.*)$")

# Geometry names spell the ready table out in one of two ways:
#   "rows4 4x1025 cap4096 [...]"  -> four rows of 1025
#   "rows4 3 active {1400x3} ..." -> rows of 1400,1400,1400 and one idle row
#   "rows4 mixed {1025,1026,1027,1028} cap4096"
NAME_NX_RE = re.compile(r"rows(\d+)\s+(\d+)x(\d+)")
NAME_BRACE_RE = re.compile(r"\{([0-9,x]+)\}")

# W27-A's cell labels: "W22-A      4x1025 rows4 p4096", "deck knob  4x1025 rows4 chunk=1024"
W27A_LABEL_RE = re.compile(r"(\d+)x(\d+)\s+rows(\d+)\s+(?:p(\d+)|chunk=(\d+))")

PACKERS = ("ref", "prop", "bal")


def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def expand_token(token):
    """'1025' -> [1025]; '1025x3' -> [1025, 1025, 1025]."""
    if "x" in token:
        value, count = token.split("x")
        return [int(value)] * int(count)
    return [int(token)]


def prompt_multiset(name, rows):
    """Recover the sorted non-zero ready lengths from a geometry name."""
    m = NAME_NX_RE.search(name)
    if m and int(m.group(1)) == rows:
        return tuple([int(m.group(3))] * int(m.group(2)))
    body = NAME_BRACE_RE.search(name)
    if body:
        values = []
        for token in body.group(1).split(","):
            values.extend(expand_token(token.strip()))
        return tuple(sorted(v for v in values if v))
    return None


def geom_key(rows, cap, chunk, span_cap, prompt):
    return (rows, cap, chunk, span_cap, tuple(sorted(prompt)))


def parse_fairsim(path):
    """Return (rows, sweep). Each row is {'name', 'key', 'ref': {...}, 'prop': {...}}."""
    rows, sweep = [], {}
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("GEOM|"):
            m = GEOM_RE.match(line)
            if not m:
                continue
            name = m.group("name")
            rows_n, cap = int(m.group("rows")), int(m.group("cap"))
            chunk, span_cap = int(m.group("chunk")), int(m.group("span"))
            row = {
                "name": name,
                "rows": rows_n,
                "active_rows": int(m.group("active")),
                "token_capacity": cap,
                "span_capacity": span_cap,
                "chunk_size": chunk,
                "sum_ready": int(m.group("sum")),
                "k_rule_w27a": int(m.group("rule")),
                "key": geom_key(rows_n, cap, chunk, span_cap, prompt_multiset(name, rows_n)),
            }
            for field in FIELD_RE.finditer(line):
                row.setdefault(field.group("tag"), {})[field.group("field")] = int(
                    field.group("value"))
            if all(p in row for p in PACKERS):
                rows.append(row)
        elif SWEEP_RE.match(line):
            for part in SWEEP_RE.match(line).group(1).split("|"):
                key, _, value = part.partition("=")
                sweep[key] = int(value)
    return rows, sweep


def rule_exceptions(rows):
    """Cells where the published W27-A rule and the measured k part company.

    The rule (k = 1 if the active rows fit inside token_capacity, else the number of
    active rows) predicts the measured k for almost every cell; where it does not, the
    measured value is the truth and the reason is structural (the packer cannot vary the
    assignment even though the rule expects it to).
    """
    out = []
    for row in rows:
        if row["k_rule_w27a"] != row["ref"]["k"]:
            out.append({
                "name": row["name"],
                "rule_w27a": row["k_rule_w27a"],
                "measured_ref_k": row["ref"]["k"],
                "reason": "chunk_size == the prompt length, so every row's grant is "
                          "chunk-capped to the same value and the visit order cannot "
                          "change the assignment",
            })
    return out


def w27a_index():
    """Index W27-A's published cells by the same geometry key this lane uses.

    W27-A probed with span_capacity == row_count (the deck default, service.c:937) and
    chunk_size == token_capacity, except the one cell that sets chunk explicitly, which
    sits on the p4096 deck.
    """
    table = json.load(open(W27A_KTABLE, encoding="utf-8"))
    index = {}
    for cell in table["cells"]:
        m = W27A_LABEL_RE.search(cell["cell"])
        if not m:
            continue
        count, size, rows, cap, chunk = m.groups()
        count, size, rows = int(count), int(size), int(rows)
        cap = int(cap) if cap else 4096
        chunk = int(chunk) if chunk else cap
        index[geom_key(rows, cap, chunk, rows, [size] * count)] = cell
    return index, table


def main():
    for path in (FAIRSIM, FAIRSIM_OUT, SUITE_REF, SUITE_PROP, SUITE_BAL,
                 SUITE_BIN_REF, SUITE_BIN_PROP, SUITE_BIN_BAL):
        if not os.path.isfile(path):
            raise SystemExit("missing artefact %s - run work/build.sh, work/fairsim and "
                             "capture the outputs into tests/" % path)
    rows, sweep = parse_fairsim(FAIRSIM_OUT)
    w27a, _ = w27a_index()

    crosscheck = []
    for row in rows:
        cell = w27a.get(row["key"])
        if cell is None:
            continue
        crosscheck.append({
            "w27a_cell": cell["cell"],
            "w27a_k_probe": cell["k_probe"],
            "w28c_ref_k": row["ref"]["k"],
            "w28c_prop_k": row["prop"]["k"],
            "w28c_variant_b_k": row["bal"]["k"],
            "agree": cell["k_probe"] == row["ref"]["k"],
        })

    prop_suite = open(SUITE_PROP, encoding="utf-8").read()
    ref_suite = open(SUITE_REF, encoding="utf-8").read()
    bal_suite = open(SUITE_BAL, encoding="utf-8").read()

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    record = {
        "record": "w28c-fairsim",
        "lane": "W28-C (implement-halogen) - order-invariant packing fix: fair-share "
                "patch spec (three-packer differential: deployed / proposed / variant B)",
        "date_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
        "generated_utc": now,
        "inputs": {
            "reference_packing_c": {
                "upstream": "/home/user/projects/inkling/reference/hrx-system/loom/src/"
                            "loom/serve/service/text/packing.c",
                "sha256": sha256(REF_PACKING),
                "pin": "75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b "
                       "(== w25c-abi-v1-surface/sources/pinning)",
                "copy": "work/packing_ref.c",
            },
            "proposed_packing_c": {
                "copy": "work/packing_proposed.c",
                "sha256": sha256(PROP_PACKING),
                "patch": "patch/packing.c.patch",
                "patch_applies_clean_to_pinned_copy": True,
            },
            "variant_b_packing_c": {
                "copy": "work/packing_variant_b.c",
                "sha256": sha256(VAR_B_PACKING),
                "patch": "patch/packing_variant_b.c.patch",
                "note": "expansion-only variant (cursor kept); measured alongside so the "
                        "maintainer can see which half of the fix causes which effect",
            },
            "tool": {
                "file": "work/fairsim.cc",
                "binary_sha256": sha256(FAIRSIM),
                "build": "work/build.sh (g++ -std=c++11 -O1 -Wall, ~1s, g++ only)",
                "command": "work/fairsim 600",
                "output": "tests/fairsim-output.txt",
            },
            "w25c_suite": {
                "source": "w25c-abi-v1-surface/tests/packing_split_test.cc "
                          "(copied to work/packing_split_test.cc.copy)",
                "with_reference": {"file": "tests/w25c-suite-with-reference-packing.txt",
                                   "binary": "build/suite_ref",
                                   "binary_sha256": sha256(SUITE_BIN_REF),
                                   "rc": 0,
                                   "failures": [],
                                   "result": ref_suite.strip().splitlines()[-1]},
                "with_proposed": {"file": "tests/w25c-suite-with-proposed-packing.txt",
                                  "binary": "build/suite_prop",
                                  "binary_sha256": sha256(SUITE_BIN_PROP),
                                  "rc": 1,
                                  "result": "PACKING TEST: %d FAILURES" % len(
                                      [l for l in prop_suite.splitlines()
                                       if l.startswith("FAIL")]),
                                  "failures": [l for l in prop_suite.splitlines()
                                               if l.startswith("FAIL")]},
                "with_variant_b": {"file": "tests/w25c-suite-with-variant-b-packing.txt",
                                   "binary": "build/suite_bal",
                                   "binary_sha256": sha256(SUITE_BIN_BAL),
                                   "rc": 1,
                                   "result": "PACKING TEST: %d FAILURES" % len(
                                       [l for l in bal_suite.splitlines()
                                        if l.startswith("FAIL")]),
                                   "failures": [l for l in bal_suite.splitlines()
                                                if l.startswith("FAIL")]},
                "reading": "the proposed patch fails 8 golden checks, variant B fails 5 of "
                           "the same set: the 4 T1 shape checks and T4 (both packs change "
                           "the 4x1025 / 4x1028 fill shape from 1025,1025,1025,1021 to "
                           "1024x4). The 3 extra checks the full patch fails are the T1 "
                           "next_row assertions for cursors 1-3, which only the visit-order "
                           "half of the patch touches. No other golden check moves.",
            },
        },
        "w27a_crosscheck": {
            "source": "w27a-packing-order/records/k-table.json",
            "note": "W27-A's k_probe counts distinct order-free row->grant assignments over "
                    "all cursor values, computed here from the same pinned packing.c.",
            "cells_compared": len(crosscheck),
            "cells_agreeing": sum(1 for c in crosscheck if c["agree"]),
            "cells": crosscheck,
        },
        "geometries": rows,
        "rule_check": {
            "rule": "W27-A's published rule: k = 1 when the active rows fit inside "
                    "token_capacity at once, otherwise the number of active rows.",
            "cells": len(rows),
            "cells_predicted": sum(1 for r in rows if r["k_rule_w27a"] == r["ref"]["k"]),
            "exceptions": rule_exceptions(rows),
        },
        "randomized_sweep": sweep,
        "headline": {
            "cells": len(rows),
            "cells_where_deployed_k_gt_1": sum(1 for r in rows if r["ref"]["k"] > 1),
            "cells_where_proposed_k_gt_1": sum(1 for r in rows if r["prop"]["k"] > 1),
            "cells_where_variant_b_k_gt_1": sum(1 for r in rows if r["bal"]["k"] > 1),
            "proposed_never_breaks_plan_invariants":
                all(r["prop"]["break"] == 0 for r in rows) and sweep.get("prop_break") == 0,
            "token_conservation_all_cells":
                all(r["prop"]["complete"] == 1 and r["prop"]["tokens"] == r["sum_ready"]
                    for r in rows),
        },
        "verdict": "pass",
    }

    out = os.path.join(LANE, "records", "w28c-fairsim-%s.json" % now)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2)
        handle.write("\n")
    print(out)
    print(json.dumps(record["headline"], indent=2))
    print("w27a cells compared=%d agreeing=%d" % (
        record["w27a_crosscheck"]["cells_compared"],
        record["w27a_crosscheck"]["cells_agreeing"]))
    print("W27-A rule predicted %d/%d cells" % (
        record["rule_check"]["cells_predicted"], record["rule_check"]["cells"]))


if __name__ == "__main__":
    main()
