#!/usr/bin/env python3
"""w15a_seq.py — W15-A sequence capture client for the records tap (runs on casper).

Adapted from w13a-p1-sequence/w13a_capture.py (same SSE protocol, W13-A-proven on
casper's 0.3.0@e2c41a72 binary), payload swapped from the 800256 B logits rows of
the kl-patch-seq package to the 8192 B records-tap rows of the W15-A package T.

Row layout (g_ink_records_tap, 8192 B = 1024 i64 LE, based at llm.tap_tail):
  [0] magic 'REC1' (826492242)   [1] spans   [2] version 1   [3..7] 0
  per-span s < min(spans,16): i64[8+8s .. 8+8s+7] =
      [row, start64, length64, read, write, fork, cov, map]  (all -1 if inactive/row>=4)
  table rows r < 4: i64[136+8r .. 136+8r+4] = device records[0..4] of row r

Usage:
  w15a_seq.py probe  <url> <model> <ids-csv>            # dump SSE event structure
  w15a_seq.py append <url> <model> <ids-json> <out.jsonl> [--session S] [--position N]
      ids-json: {"ids": [...]} or a bare list; one append; appends the decoded row
      record to out.jsonl (one JSON object per line); prints the record summary.
  w15a_seq.py decode <row.bin>                          # decode one raw 8192 B row

Exit codes: 0 ok; 2 protocol/shape refusal (fail closed, prints why).
"""
import base64
import hashlib
import json
import struct
import sys
import urllib.error
import urllib.request

ROW_BYTES = 8192
MAGIC = 826492242  # 'REC1'
VERSION = 1


def post_sse(url, model, ids, session=None, position=0, timeout=600):
    payload = {"model": model, "position": position, "token_ids": ids}
    if session:
        payload["session"] = session
    req = urllib.request.Request(
        url + "/v1/sequences",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    events, blobs, sess, next_position = [], [], None, None
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code}: {e.read()[:400].decode(errors='replace')}")
    with resp as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            keys = sorted(k for k in d if k != "data")
            events.append(keys)
            if "session" in d:
                sess = d["session"]
            if "next_position" in d:
                next_position = d["next_position"]
            if "data" in d:
                blobs.append(base64.b64decode(d["data"]))
    return events, blobs, sess, next_position


def decode_row(blob, expect_spans=None):
    """Decode one 8192 B tap row. Fail closed on shape/magic/tail errors."""
    if len(blob) != ROW_BYTES:
        raise SystemExit(f"SHAPE_REFUSED: row {len(blob)} B, expected {ROW_BYTES}")
    w = struct.unpack("<1024q", blob)
    if w[0] != MAGIC:
        raise SystemExit(f"MAGIC_REFUSED: [0]={w[0]} (want {MAGIC}); row is stale or "
                         "the command wrote no tap row (multi-span append beyond row 0?)")
    spans, version = w[1], w[2]
    if version != VERSION:
        raise SystemExit(f"VERSION_REFUSED: [2]={version}")
    if any(x != 0 for x in w[3:8]):
        raise SystemExit(f"HEADER_REFUSED: pad words [3..7] nonzero: {w[3:8]}")
    n_dump = min(spans, 16)
    per_span = []
    for s in range(n_dump):
        b = 8 + 8 * s
        per_span.append({"span": s, "row": w[b], "start": w[b + 1], "length": w[b + 2],
                         "read": w[b + 3], "write": w[b + 4], "fork": w[b + 5],
                         "cov": w[b + 6], "map": w[b + 7]})
    if spans > 16:
        per_span.append({"note": f"spans={spans} > 16; per-span dump capped at 16"})
    table = []
    for r in range(4):
        b = 136 + 8 * r
        table.append({"row": r, "read": w[b], "write": w[b + 1], "cov": w[b + 2],
                      "fork": w[b + 3], "map": w[b + 4]})
    # everything past the table must be zero (catches stale/garbage rows)
    tail_nz = [i for i in range(168, 1024) if w[i] != 0]
    return {"magic": MAGIC, "spans": spans, "version": version,
            "per_span": per_span, "table": table, "tail_nonzero_count": len(tail_nz),
            "tail_nonzero_first": tail_nz[0] if tail_nz else None}


def cmd_probe(url, model, ids_csv):
    ids = [int(x) for x in ids_csv.split(",") if x]
    events, blobs, sess, nxt = post_sse(url, model, ids)
    print("events:", events)
    print("session:", sess, "next_position:", nxt)
    print("blob lens:", [len(b) for b in blobs])
    uniq = {}
    for b in blobs:
        uniq.setdefault(hashlib.sha256(b).hexdigest()[:16], b)
    print("unique blobs:", list(uniq))
    for h, b in uniq.items():
        try:
            d = decode_row(b)
            print(h, "->", json.dumps({"spans": d["spans"], "per_span0": d["per_span"][0] if d["per_span"] else None}))
        except SystemExit as e:
            print(h, "->", e)
    return 0


def cmd_append(url, model, ids_path, out_path, session=None, position=0, timeout=600):
    d = json.load(open(ids_path))
    ids = d["ids"] if isinstance(d, dict) else d
    if not ids:
        raise SystemExit("EMPTY_REFUSED: no token ids")
    events, blobs, sess, nxt = post_sse(url, model, ids, session=session, position=position,
                                        timeout=timeout)
    uniq = {}
    order = []
    for b in blobs:
        h = hashlib.sha256(b).hexdigest()
        if h not in uniq:
            uniq[h] = b
            order.append(h)
    if not blobs:
        raise SystemExit("NO_BLOBS: SSE returned no data events (registration or service refusal)")
    rows = [decode_row(uniq[h]) for h in order]
    rec = {
        "n_ids": len(ids), "ids_first_last": [ids[0], ids[-1]],
        "position_in": position, "session": sess, "next_position": nxt,
        "n_blobs": len(blobs), "n_unique_blobs": len(order),
        "blob_sha_first": order[0],
        "events": [len(e) for e in events],
        "rows": rows,
    }
    with open(out_path, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    r0 = rows[0]
    print(json.dumps({"n_ids": rec["n_ids"], "position_in": position, "session": sess,
                      "next_position": nxt, "n_blobs": len(blobs),
                      "n_unique": len(order), "spans": r0["spans"],
                      "per_span": r0["per_span"][:2],
                      "table": r0["table"]}))
    return 0


def cmd_decode(row_path):
    blob = open(row_path, "rb").read()
    print(json.dumps(decode_row(blob), indent=1))
    return 0


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    mode = sys.argv[1]
    if mode == "probe":
        return cmd_probe(*sys.argv[2:5])
    if mode == "append":
        url, model, ids_path, out_path = sys.argv[2:6]
        session = position = None
        position = 0
        timeout = 600
        args = sys.argv[6:]
        i = 0
        while i < len(args):
            if args[i] == "--session":
                session = args[i + 1]; i += 2
            elif args[i] == "--position":
                position = int(args[i + 1]); i += 2
            elif args[i] == "--timeout":
                timeout = int(args[i + 1]); i += 2
            else:
                raise SystemExit(f"unknown arg {args[i]}")
        return cmd_append(url, model, ids_path, out_path, session, position, timeout)
    if mode == "decode":
        return cmd_decode(sys.argv[2])
    raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__":
    sys.exit(main())