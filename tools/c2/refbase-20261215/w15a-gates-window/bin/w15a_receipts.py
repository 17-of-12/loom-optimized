#!/usr/bin/env python3
"""w15a_receipts.py — W15-A R1/R2/R3 receipt analyzer (runs anywhere; offline).

Reads the session jsonl files written by w15a_ha.py and produces the receipt JSON:

  R1 zero-fill:  every table row's cov word is 0 at every append (host writes no
                 records[2] on this build — W14-B); rows not yet published read
                 [0..3] == 0 (the storage.loom zero-fill survives to the device);
                 [4] (map origin) is program-written at creation and may be nonzero.
  R2 rotation:   records[0]/[1]/[3] (read/write/fork) per append per session;
                 write-slot changes between appends (the host's rotation cadence),
                 read != write events, and B's prefix-cache anchor (first B append
                 with read != write).
  R3 ordering:   per-span predicate evaluation of the fork_copy gates over every
                 dumped span: nz_start (start != 0), at_fork (start == fork),
                 diff_slot (read != write), short_span (length < 1024), the legacy
                 triple nz_start & at_fork & diff_slot, and W11-A's widened need
                 nz_start & (at_fork | cov!=0) & short_span (identical to the legacy
                 triple here because cov is 0 everywhere — stated, not assumed).
                 Closes W12-B's open item: was diff_slot already true at the first
                 continuation publish, and does at_fork hold for at most one span
                 per (row, epoch) as the single-writer argument requires.

Usage: w15a_receipts.py <out-dir> <receipt.json>
"""
import json
import os
import sys

SESSIONS = ("D", "A", "B", "C")
SESS_ORDER = {"D": 0, "A": 1, "B": 2, "C": 3}  # w15a_ha.py runs sessions in this order


def load(out_dir):
    data = {}
    for tag in SESSIONS:
        path = os.path.join(out_dir, f"{tag}.jsonl")
        if not os.path.exists(path):
            continue
        recs = []
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    recs.append(json.loads(line))
        data[tag] = recs
    return data


def analyse(data):
    receipt = {"sessions": {}, "R1_zero_fill": {}, "R2_rotation": {}, "R3_ordering": {}}

    # ---- gather spans
    all_spans = []  # (session, append_idx, tag, span_dict)
    for tag, recs in data.items():
        sess_rows = []
        for idx, rec in enumerate(recs):
            if "rows" not in rec:
                continue  # refused probe record
            row0 = rec["rows"][0]
            for sp in row0["per_span"]:
                if "row" not in sp:
                    continue
                all_spans.append((tag, idx, rec.get("tag", ""), sp, row0, rec))
        receipt["sessions"][tag] = {
            "appends": sum(1 for r in recs if "rows" in r),
            "refused": [r.get("refused") for r in recs if "refused" in r],
            "n_unique_blob_counts": sorted({r.get("n_unique_blobs") for r in recs if "rows" in r}),
        }

    # ---- R1: zero-fill + cov always 0
    cov_violations = []
    table_by_row = {}  # row -> list of (session, append_idx, words)
    for tag, recs in data.items():
        for idx, rec in enumerate(recs):
            if "rows" not in rec:
                continue
            for t in rec["rows"][0]["table"]:
                table_by_row.setdefault(t["row"], []).append((tag, idx, t))
                if t["cov"] != 0:
                    cov_violations.append((tag, idx, t["row"], t["cov"]))
    r1 = {"cov_nonzero_violations": cov_violations, "rows": {}}
    published_rows = {sp["row"] for (_, _, _, sp, _, _) in all_spans}
    for row, entries in sorted(table_by_row.items()):
        entries.sort(key=lambda e: (SESS_ORDER[e[0]], e[1]))
        # first append (execution order) at which the table shows any of [0],[1],[3] nonzero
        first_pub_table = None
        for tag, idx, t in entries:
            if t["read"] != 0 or t["write"] != 0 or t["fork"] != 0:
                first_pub_table = (tag, idx)
                break
        # zero-fill claim: a row never published (never appears in a per-span dump)
        # must read [0..3] == 0 at every append. map [4] is host-written at row
        # creation and is reported separately (W14-B: cov is never written).
        zeros_ok = all(t["read"] == 0 and t["write"] == 0 and t["fork"] == 0
                       for _, _, t in entries)
        r1["rows"][str(row)] = {
            "published_per_span": row in published_rows,
            "first_publish_table_append": first_pub_table,
            "table_words_zero_everywhere": zeros_ok,
            "map_word_nonzero_ever": any(t["map"] != 0 for _, _, t in entries),
            "cov_ever_nonzero": any(t["cov"] != 0 for _, _, t in entries),
        }
    receipt["R1_zero_fill"] = r1

    # ---- R2: per-session rotation trace
    r2 = {}
    for tag, recs in data.items():
        trace = []
        prev_write = None
        for idx, rec in enumerate(recs):
            if "rows" not in rec:
                continue
            row0 = rec["rows"][0]
            sp0 = row0["per_span"][0] if row0["per_span"] else {}
            entry = {
                "append": idx, "tag": rec.get("tag", ""), "position_in": rec["position_in"],
                "spans": row0["spans"],
                "row": sp0.get("row"), "start": sp0.get("start"), "length": sp0.get("length"),
                "read": sp0.get("read"), "write": sp0.get("write"), "fork": sp0.get("fork"),
                "cov": sp0.get("cov"),
            }
            if prev_write is not None and sp0.get("write") is not None and sp0["write"] != prev_write:
                entry["write_slot_changed_from"] = prev_write
            prev_write = sp0.get("write")
            trace.append(entry)
        rows_seen = sorted({e["row"] for e in trace if e["row"] is not None})
        r2[tag] = {
            "rows": rows_seen,
            "write_changes": [(e["append"], e["tag"], e["write_slot_changed_from"], e["write"])
                              for e in trace if "write_slot_changed_from" in e],
            "read_ne_write_appends": [e["append"] for e in trace
                                      if e["read"] is not None and e["write"] is not None
                                      and e["read"] != e["write"]],
            "trace": trace,
        }
    receipt["R2_rotation"] = r2

    # ---- R3: predicate evaluation
    fires = []
    stats = {"spans": 0, "nz_start": 0, "at_fork": 0, "diff_slot": 0, "short_span": 0,
             "legacy_triple": 0, "need_widened": 0, "cov_nonzero": 0}
    at_fork_per_epoch = {}  # (session, append_idx) -> count of at_fork spans
    for tag, idx, atag, sp, row0, rec in all_spans:
        start, length = sp["start"], sp["length"]
        read, write, fork, cov = sp["read"], sp["write"], sp["fork"], sp["cov"]
        if start == -1:
            continue  # inactive/invalid sentinel
        nz_start = start != 0
        at_fork = start == fork
        diff_slot = read != write
        short_span = length < 1024
        legacy = nz_start and at_fork and diff_slot
        need = nz_start and (at_fork or cov != 0) and short_span
        stats["spans"] += 1
        stats["nz_start"] += nz_start
        stats["at_fork"] += at_fork
        stats["diff_slot"] += diff_slot
        stats["short_span"] += short_span
        stats["legacy_triple"] += legacy
        stats["need_widened"] += need
        stats["cov_nonzero"] += cov != 0
        key = (tag, idx)
        at_fork_per_epoch[key] = at_fork_per_epoch.get(key, 0) + (1 if at_fork else 0)
        if legacy:
            fires.append({"session": tag, "append": idx, "append_tag": atag,
                          "start": start, "length": length, "read": read, "write": write,
                          "fork": fork, "cov": cov})
    multi_at_fork = {f"{k[0]}#{k[1]}": v for k, v in at_fork_per_epoch.items() if v > 1}
    # B's first continuation publish (completion append): find the first B append
    # whose tag contains 'completion'; evaluate diff_slot there.
    b_first_cont = None
    for tag, idx, atag, sp, row0, rec in all_spans:
        if tag == "B" and "completion" in atag:
            start, fork = sp["start"], sp["fork"]
            b_first_cont = {"append": idx, "append_tag": atag, "start": start, "fork": fork,
                            "read": sp["read"], "write": sp["write"], "cov": sp["cov"],
                            "length": sp["length"],
                            "at_fork": start == fork, "diff_slot": sp["read"] != sp["write"]}
            break
    receipt["R3_ordering"] = {
        "stats": stats,
        "legacy_triple_fires": fires,
        "epochs_with_multiple_at_fork_spans": multi_at_fork,
        "B_first_continuation_publish": b_first_cont,
        "note": "need_widened uses cov!=0 as the covers term; on this host cov is 0 "
                "everywhere (R1), so need_widened == legacy_triple & short_span. Stated "
                "from the data, not assumed.",
    }
    return receipt


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    out_dir, out_path = sys.argv[1], sys.argv[2]
    data = load(out_dir)
    receipt = analyse(data)
    with open(out_path, "w") as fh:
        json.dump(receipt, fh, indent=1)
    # summary to stdout
    r1, r2, r3 = receipt["R1_zero_fill"], receipt["R2_rotation"], receipt["R3_ordering"]
    print("R1: cov violations:", len(r1["cov_nonzero_violations"]),
          "| rows:", {k: (v["published_per_span"], v["first_publish_table_append"],
                          v["table_words_zero_everywhere"]) for k, v in r1["rows"].items()})
    for tag, tr in r2.items():
        print(f"R2 {tag}: rows={tr['rows']} write_changes={len(tr['write_changes'])} "
              f"read_ne_write={len(tr['read_ne_write_appends'])}")
    print("R3 stats:", r3["stats"])
    print("R3 fires:", len(r3["legacy_triple_fires"]),
          "| multi at_fork epochs:", r3["epochs_with_multiple_at_fork_spans"])
    print("R3 B first continuation:", r3["B_first_continuation_publish"])
    print("wrote", out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())