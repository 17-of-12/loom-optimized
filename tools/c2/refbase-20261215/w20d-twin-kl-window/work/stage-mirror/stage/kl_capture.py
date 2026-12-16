#!/usr/bin/env python3
"""kl_capture.py — W15-A L2.1 KL capture on casper (stdlib only; no numpy there).

Mirrors inkling/tools/kl-depth2.py's append loop (session continuation, keep the
last row per chunk-boundary position) but writes raw f32 rows + a position map
instead of an npz, because casper's interpreters have no numpy. The npz build +
kl-stats.py scoring run on venus (numpy 2.3.5, pinned analyzer).

Row format: 800256 B = 200064 f32 LE (kl-patch-seq layout: last two f32 are
1.0, 0.0; pad is 0x80644000 x6). One row per chunk-boundary position.

Usage: kl_capture.py <url> <model> <ids-json> <out-prefix> <chunk>
  ids-json: {"ids": [...]} or a bare list. Writes <out-prefix>.bin (rows in
  position order) and <out-prefix>.meta.json (positions + per-row sha256).
Exit: 0 ok; nonzero = protocol/shape refusal (fail closed).
"""
import base64
import hashlib
import json
import struct
import sys
import urllib.error
import urllib.request

PADDED = 200064
ROW_BYTES = PADDED * 4  # 800256


def append(url, model, ids, position, session=None, timeout=600):
    payload = {"model": model, "position": position, "token_ids": ids}
    if session:
        payload["session"] = session
    req = urllib.request.Request(url + "/v1/sequences",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    rows, sess = [], None
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}")
    with resp as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            if "session" in d:
                sess = d["session"]
            if "data" in d:
                b = base64.b64decode(d["data"])
                if len(b) % ROW_BYTES != 0:
                    raise SystemExit(f"REFUSED: blob {len(b)} B not a multiple of {ROW_BYTES}")
                for off in range(0, len(b), ROW_BYTES):
                    rows.append(b[off:off + ROW_BYTES])
    return rows, sess


def main():
    if len(sys.argv) != 6:
        raise SystemExit(__doc__)
    url, model, ids_path, out_prefix, chunk = sys.argv[1:6]
    chunk = int(chunk)
    doc = json.load(open(ids_path))
    ids = doc["ids"] if isinstance(doc, dict) else doc
    assert len(ids) > chunk, "text too short for chunked capture"

    kept = {}  # pos -> row bytes
    session, pos = None, 0
    while pos < len(ids) - 1:
        n = min(chunk, len(ids) - 1 - pos)
        rows, session = append(url, model, ids[pos:pos + n], pos, session)
        pos += n
        if not rows:
            raise SystemExit(f"REFUSED: no row at position {pos}")
        # shape gate on the last row (kl-patch-seq layout: x[0:200058] softcapped
        # logits, x[200058:200064] = 0x80644000 pad x6 — the sentinel measured in
        # the kl lane's strix-play rows.pkl and on the live casper K arm; an
        # earlier draft expected -inf and would refuse correct rows)
        last = rows[-1]
        pad_hex = struct.unpack("<6I", last[-24:])
        if pad_hex != (0x80644000,) * 6:
            raise SystemExit(f"REFUSED: row pad {[hex(x) for x in pad_hex]} != 0x80644000 x6 at {pos}")
        kept[pos] = last
        print(f"pos {pos}: {len(rows)} row(s)", flush=True)

    with open(out_prefix + ".bin", "wb") as fh:
        for p in sorted(kept):
            fh.write(kept[p])
    meta = {"chunk": chunk, "positions": sorted(kept),
            "row_sha256": {str(p): hashlib.sha256(kept[p]).hexdigest() for p in sorted(kept)}}
    with open(out_prefix + ".meta.json", "w") as fh:
        json.dump(meta, fh, indent=1)
    print(f"wrote {out_prefix}.bin: {len(kept)} positions")


if __name__ == "__main__":
    main()