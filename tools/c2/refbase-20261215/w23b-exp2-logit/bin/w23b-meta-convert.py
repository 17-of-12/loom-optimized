#!/usr/bin/env python3
"""w23b-meta-convert.py — multi-tool capture -> kl_capture-format position view (venus).

W22-B REPORT §4.3 scoring tools (kl_npz.py, kl-stats.py, w22b-rowdiff.py) consume the
kl_capture.py output format: <prefix>.bin (rows concatenated) + <prefix>.meta.json
({"chunk", "positions", "row_sha256"}). w22b-kl-multi.py writes a per-session format
(chunks with position/next_position/row_sha256). This converter bridges the two WITHOUT
touching the pinned scorers:

  w23b-meta-convert.py <kl-dir> <label> <session-k> <out-prefix>

reads <kl-dir>/<label>.p<k>.meta.json + <kl-dir>/<label>.p<k>.bin and writes
<out-prefix>.bin + <out-prefix>.meta.json with positions = each chunk's next_position
(the consumed count — kl_capture.py's own keying convention: a 512-token append keys its
row at 512, confirmed by W20-D's as-run log "pos 102:" for a 103-id append).

Chunks with n_rows != 1 are REFUSED: a multi-row chunk's rows have no per-row position
key until the engine's row layout is observed in a real window (do not guess; extend
here then). Row shas are re-hashed from the .p<k>.bin on disk and must match the meta.

Usage:
  w23b-meta-convert.py <kl-dir> <label> <session-k> <out-prefix>
  w23b-meta-convert.py --selftest
"""
import hashlib
import json
import os
import struct
import sys
import tempfile

ROW_BYTES = 800256


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        selftest()
        return
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    kl_dir, label, k, out_prefix = sys.argv[1:5]
    k = int(k)
    convert(kl_dir, label, k, out_prefix)


def convert(kl_dir, label, k, out_prefix):
    meta_path = os.path.join(kl_dir, "%s.p%d.meta.json" % (label, k))
    bin_path = os.path.join(kl_dir, "%s.p%d.bin" % (label, k))
    if not (os.path.exists(meta_path) and os.path.exists(bin_path)):
        raise SystemExit("REFUSED: missing %s or %s" % (meta_path, bin_path))
    meta = json.load(open(meta_path))
    if meta["k"] != k:
        raise SystemExit("REFUSED: meta k=%r != requested %d" % (meta["k"], k))
    disk = open(bin_path, "rb").read()
    if len(disk) != meta["n_rows_total"] * ROW_BYTES:
        raise SystemExit("REFUSED: bin length %d != %d rows * %d"
                         % (len(disk), meta["n_rows_total"], ROW_BYTES))
    positions, shas = [], []
    for c in meta["chunks"]:
        if c["n_rows"] != 1:
            raise SystemExit("REFUSED: %s session %d chunk %d->%d carries %d rows — "
                             "no per-row position key yet (extend this tool with the "
                             "observed engine row layout)"
                             % (label, k, c["position"], c["next_position"], c["n_rows"]))
        positions.append(c["next_position"])
        shas.extend(c["row_sha256"])
    # re-hash cross-check (fail closed: metas and bytes must agree)
    i = 0
    for pos, want in zip(positions, shas):
        row = disk[i * ROW_BYTES:(i + 1) * ROW_BYTES]
        got = hashlib.sha256(row).hexdigest()
        if got != want:
            raise SystemExit("REFUSED: row @%d sha %s != meta %s" % (pos, got[:12], want[:12]))
        i += 1
    if len(disk) != i * ROW_BYTES:
        raise SystemExit("REFUSED: %d bytes left over after %d positioned rows"
                         % (len(disk) - i * ROW_BYTES, i))
    with open(out_prefix + ".bin", "wb") as fh:
        fh.write(disk)
    with open(out_prefix + ".meta.json", "w") as fh:
        json.dump({"chunk": 0, "positions": positions, "row_sha256": shas,
                   "converted_from": {"label": label, "session": k,
                                      "meta_sha_note": "content-converted, rows untouched"}},
                  fh, indent=1)
    print("converted %s session %d: %d positions %s -> %s"
          % (label, k, len(positions), positions, out_prefix))


# --------------------------------------------------------------------- selftest
def selftest():
    fails = []

    def check(name, cond, detail=""):
        print("%-62s %s %s" % (name, "PASS" if cond else "FAIL", detail))
        if not cond:
            fails.append(name)

    row = bytes(ROW_BYTES - 24) + struct.pack("<6I", *([0x80644000] * 6))
    row2 = bytes(ROW_BYTES - 24) + struct.pack("<6I", 0x80644001, *[0x80644000] * 5)
    with tempfile.TemporaryDirectory() as td:
        # happy path: one session, chunks 0->512, 512->1024, 1024->1025
        blob = row + row2 + row
        open(os.path.join(td, "t.p0.bin"), "wb").write(blob)
        shas = [hashlib.sha256(r).hexdigest() for r in (row, row2, row)]
        json.dump({"k": 0, "handle": "h", "final_position": 1025, "n_rows_total": 3,
                   "chunks": [{"position": 0, "next_position": 512, "n_rows": 1, "row_sha256": [shas[0]]},
                              {"position": 512, "next_position": 1024, "n_rows": 1, "row_sha256": [shas[1]]},
                              {"position": 1024, "next_position": 1025, "n_rows": 1, "row_sha256": [shas[2]]}]},
                  open(os.path.join(td, "t.p0.meta.json"), "w"))
        convert(td, "t", 0, os.path.join(td, "view"))
        vmeta = json.load(open(os.path.join(td, "view.meta.json")))
        check("convert: positions = next_positions", vmeta["positions"] == [512, 1024, 1025])
        check("convert: row shas preserved", vmeta["row_sha256"] == shas)
        check("convert: bin bytes untouched",
              open(os.path.join(td, "view.bin"), "rb").read() == blob)
        # refusals
        json.dump({"k": 1, "handle": "h", "n_rows_total": 3, "chunks": []},
                  open(os.path.join(td, "t.p0.meta.json"), "w"))
        try:
            convert(td, "t", 0, os.path.join(td, "view2"))
            check("refusal: meta k mismatch", False)
        except SystemExit as e:
            check("refusal: meta k mismatch", "meta k" in str(e))
        # multi-row refusal (own 2-row bin so the length check passes first)
        open(os.path.join(td, "m.p0.bin"), "wb").write(row + row2)
        json.dump({"k": 0, "handle": "h", "n_rows_total": 2,
                   "chunks": [{"position": 0, "next_position": 1024, "n_rows": 2,
                               "row_sha256": [shas[0], shas[1]]}]},
                  open(os.path.join(td, "m.p0.meta.json"), "w"))
        try:
            convert(td, "m", 0, os.path.join(td, "view3"))
            check("refusal: multi-row chunk", False)
        except SystemExit as e:
            check("refusal: multi-row chunk", "n_rows" in str(e) or "rows" in str(e))
        # sha mismatch
        json.dump({"k": 0, "handle": "h", "n_rows_total": 3,
                   "chunks": [{"position": 0, "next_position": 512, "n_rows": 1, "row_sha256": [shas[0]]},
                              {"position": 512, "next_position": 1024, "n_rows": 1, "row_sha256": [hashlib.sha256(b"x").hexdigest()]},
                              {"position": 1024, "next_position": 1025, "n_rows": 1, "row_sha256": [shas[2]]}]},
                  open(os.path.join(td, "t.p0.meta.json"), "w"))
        try:
            convert(td, "t", 0, os.path.join(td, "view4"))
            check("refusal: bin/meta sha mismatch", False)
        except SystemExit as e:
            check("refusal: bin/meta sha mismatch", "sha" in str(e))
        # length mismatch
        json.dump({"k": 0, "handle": "h", "n_rows_total": 4,
                   "chunks": [{"position": 0, "next_position": 512, "n_rows": 1, "row_sha256": [shas[0]]}]},
                  open(os.path.join(td, "t.p0.meta.json"), "w"))
        try:
            convert(td, "t", 0, os.path.join(td, "view5"))
            check("refusal: bin length vs n_rows_total", False)
        except SystemExit as e:
            check("refusal: bin length vs n_rows_total", "length" in str(e))

    print()
    if fails:
        print("SELFTEST FAIL (%d): %s" % (len(fails), fails))
        sys.exit(3)
    print("SELFTEST PASS: all w23b-meta-convert checks green")


if __name__ == "__main__":
    main()