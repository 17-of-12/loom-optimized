#!/usr/bin/env python3
"""w23b-dedupe.py — aggregate EXP-2 row identity into records/w22b-row-dedupe.json (venus).

Spec: W22-B REPORT §4.3.1 (tools/c2/refbase-20261215/w22b-logit-export/REPORT.md):
"sha256 of the raw 800,256 B row, recorded per position ... and aggregated into
records/w22b-row-dedupe.json: {arm: {depth: {n_rows, n_distinct, shas[]}}} ... Every
number in the report is derived from these meta files, never from prose."

Input: a window kl/ directory (pulled from casper) containing, per capture label
  a-r<rep>-s<k> / b-r<rep>-r<k> / c-r<rep>-d<depth>:
    <label>.p<j>.meta.json  (per-session meta written by w22b-kl-multi.py; chunks carry
                             position/next_position/n_rows/row_sha256[])
    <label>.p<j>.bin        (the session's rows, stream order)
    <label>.meta.json       (combined meta)
Depth key = chunk next_position (the consumed count — kl_capture.py's convention: a
512-token append keys its row at 512). Chunks with n_rows > 1 are REFUSED with a named
error: a multi-row chunk's rows have no position key until the engine's row layout is
known from a real window; extend this tool then, do not guess.

Cross-check (fail closed): every row sha in the metas is re-hashed from the .p<j>.bin
files on disk; a mismatch means the pulled tree and its metas disagree.

Rule §4.5.6: arm A's intra-process control (identical prefixes at 512/1024 from the two
sessions of one rep) is INCLUDED in S but also broken out under "detail", so it is never
merged silently — the control pair is reported separately by the scorer.

Usage:
  w23b-dedupe.py <kl-dir> [--json out.json]
  w23b-dedupe.py --selftest
"""
import hashlib
import json
import os
import re
import sys
import tempfile

ROW_BYTES = 800256
LABEL_RE = re.compile(r"^(d2|[abcd])-r(\d+)-(.+)$")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def aggregate(kl_dir):
    out = {}     # arm -> depth -> {n_rows, n_distinct, shas}
    detail = {}  # arm -> depth -> list of {rep, session, label, sha, position}
    refused = []
    labels = sorted({f[:-len(".meta.json")] for f in os.listdir(kl_dir)
                     if f.endswith(".meta.json") and ".p" not in f[:-len(".meta.json")]})
    for label in labels:
        m = LABEL_RE.match(label)
        if not m:
            continue  # foreign file in the kl dir (e.g. a kl_capture.py output) — skip
        arm, rep, _sub = m.group(1).upper(), int(m.group(2)), m.group(3)
        combined = json.load(open(os.path.join(kl_dir, label + ".meta.json")))
        if combined.get("errors"):
            raise SystemExit("REFUSED: %s combined meta has errors: %s"
                             % (label, json.dumps(combined["errors"])[:200]))
        for sess in combined["sessions"]:
            bin_path = os.path.join(kl_dir, "%s.p%d.bin" % (label, sess["k"]))
            disk = open(bin_path, "rb").read()
            if len(disk) != sess["n_rows_total"] * ROW_BYTES:
                raise SystemExit("REFUSED: %s.p%d.bin length %d != %d rows * %d"
                                 % (bin_path, sess["k"], len(disk),
                                    sess["n_rows_total"], ROW_BYTES))
            disk_rows = [disk[i:i + ROW_BYTES] for i in range(0, len(disk), ROW_BYTES)]
            disk_shas = [hashlib.sha256(r).hexdigest() for r in disk_rows]
            meta_shas = [s for c in sess["chunks"] for s in c["row_sha256"]]
            if disk_shas != meta_shas:
                raise SystemExit("REFUSED: %s.p%d.bin rows disagree with meta shas"
                                 % (label, sess["k"]))
            for c in sess["chunks"]:
                depth = c["next_position"]
                if c["n_rows"] != 1:
                    refused.append({"label": label, "session": sess["k"],
                                    "position": c["position"],
                                    "next_position": depth, "n_rows": c["n_rows"]})
                    continue
                sha = c["row_sha256"][0]
                out.setdefault(arm, {}).setdefault(str(depth), {"n_rows": 0, "shas": []})
                out[arm][str(depth)]["n_rows"] += 1
                out[arm][str(depth)]["shas"].append(sha)
                detail.setdefault(arm, {}).setdefault(str(depth), []).append(
                    {"rep": rep, "session": sess["k"], "label": label, "sha": sha})
    for arm in out:
        for depth in out[arm]:
            out[arm][depth]["n_distinct"] = len(set(out[arm][depth]["shas"]))
    return {"arms": out, "detail": detail, "multirow_chunks_refused": refused}


def selftest():
    fails = []

    def check(name, cond, detail=""):
        print("%-62s %s %s" % (name, "PASS" if cond else "FAIL", detail))
        if not cond:
            fails.append(name)

    import struct
    row = bytes(ROW_BYTES - 24) + struct.pack("<6I", 0x80644000, 0x80644000, 0x80644000,
                                              0x80644000, 0x80644000, 0x80644000)
    row2 = bytes(ROW_BYTES - 24) + struct.pack("<6I", 0x80644001, 0x80644000, 0x80644000,
                                               0x80644000, 0x80644000, 0x80644000)
    with tempfile.TemporaryDirectory() as td:
        # build metas explicitly
        def build(label, sess_specs):
            """sess_specs: list of (k, [(pos, next_pos, [rows...]), ...])"""
            combined = {"mode": "fresh", "errors": [], "sessions": []}
            for k, chunks in sess_specs:
                blob = b""
                chunk_metas = []
                for pos, npos, rows in chunks:
                    shas = []
                    for r in rows:
                        blob += r
                        shas.append(hashlib.sha256(r).hexdigest())
                    chunk_metas.append({"position": pos, "next_position": npos,
                                        "n_rows": len(rows), "row_sha256": shas})
                open(os.path.join(td, "%s.p%d.bin" % (label, k)), "wb").write(blob)
                combined["sessions"].append({"k": k, "handle": "h%d" % k,
                                             "chunks": chunk_metas,
                                             "n_rows_total": sum(len(rows) for _, _, rows in chunks),
                                             "final_position": chunks[-1][1]})
            json.dump(combined, open(os.path.join(td, label + ".meta.json"), "w"))

        # arm A rep 1: s1 = 512/1024/1025 (row, row2, row); s2 = 512/1024/1026 (row, row2, row2)
        build("a-r1-s1", [(0, [(0, 512, [row]), (512, 1024, [row2]), (1024, 1025, [row])])])
        build("a-r1-s2", [(0, [(0, 512, [row]), (512, 1024, [row2]), (1024, 1026, [row2])])])
        # arm C rep 1: single-session labels per depth
        build("c-r1-d1025", [(0, [(0, 1025, [row])])])
        # foreign file (kl_capture-style) must be skipped without error
        json.dump({"positions": [1]}, open(os.path.join(td, "zz-foreign.meta.json"), "w"))
        res = aggregate(td)
        a = res["arms"]["A"]
        check("arm A depth 512: 2 rows, 1 distinct", a["512"]["n_rows"] == 2 and a["512"]["n_distinct"] == 1)
        check("arm A depth 1024: 2 rows, 1 distinct", a["1024"]["n_rows"] == 2 and a["1024"]["n_distinct"] == 1)
        check("arm A depth 1025: 1 row", a["1025"]["n_rows"] == 1)
        check("arm A depth 1026: 1 row", a["1026"]["n_rows"] == 1)
        check("arm C depth 1025: 1 row", res["arms"]["C"]["1025"]["n_rows"] == 1)
        check("detail keeps rep/session breakdown",
              len(res["detail"]["A"]["512"]) == 2
              and {d["label"] for d in res["detail"]["A"]["512"]} == {"a-r1-s1", "a-r1-s2"})
        check("foreign meta skipped", "zz" not in res["arms"])
        # multi-row chunk refusal
        build("b-r1-r1", [(0, [(0, 1024, [row, row2])])])
        res2 = aggregate(td)
        check("multi-row chunk refused (not guessed)",
              len(res2["multirow_chunks_refused"]) == 1
              and res2["multirow_chunks_refused"][0]["n_rows"] == 2)
        # bin/meta disagreement refusal
        with open(os.path.join(td, "c-r1-d1025.p0.bin"), "r+b") as fh:
            fh.seek(0)
            fh.write(b"\x01")  # corrupt first byte -> sha mismatch
        try:
            aggregate(td)
            check("bin/meta sha mismatch refused", False)
        except SystemExit as e:
            check("bin/meta sha mismatch refused", "disagree" in str(e))

    print()
    if fails:
        print("SELFTEST FAIL (%d): %s" % (len(fails), fails))
        sys.exit(3)
    print("SELFTEST PASS: all w23b-dedupe checks green")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        selftest()
        return
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    kl_dir = sys.argv[1]
    json_out = None
    if "--json" in sys.argv:
        json_out = sys.argv[sys.argv.index("--json") + 1]
    res = aggregate(kl_dir)
    if res["multirow_chunks_refused"]:
        sys.stderr.write("WARNING: %d multi-row chunk(s) refused (no position key yet): %s\n"
                         % (len(res["multirow_chunks_refused"]),
                            json.dumps(res["multirow_chunks_refused"])[:300]))
    for arm in sorted(res["arms"]):
        for depth in sorted(res["arms"][arm], key=int):
            d = res["arms"][arm][depth]
            print("arm %s depth %s: n_rows=%d n_distinct=%d" % (arm, depth, d["n_rows"], d["n_distinct"]))
    if json_out:
        with open(json_out, "w") as fh:
            json.dump(res, fh, indent=1)
        print("wrote", json_out)


if __name__ == "__main__":
    main()