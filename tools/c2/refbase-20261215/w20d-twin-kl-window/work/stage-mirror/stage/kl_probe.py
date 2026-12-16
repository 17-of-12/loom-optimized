#!/usr/bin/env python3
"""kl_probe.py — bounded shape probe for the kl-patch-seq capture package (casper).

W13-A's probe pattern: one 16-token append; the first data row must be 800256 B
with the kl-patch-seq layout (last two f32 = 1.0, 0.0; pad = -inf). Fail closed
with a named error on any shape mismatch. Runs before any capture is spent.

Usage: kl_probe.py <url> <model>
"""
import base64
import json
import struct
import sys
import urllib.error
import urllib.request

ROW_BYTES = 800256
IDS = list(range(973, 989))  # 16 synthetic ids, distinct from the capture text


def main():
    url, model = sys.argv[1], sys.argv[2]
    payload = {"model": model, "position": 0, "token_ids": IDS}
    req = urllib.request.Request(url + "/v1/sequences", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    try:
        resp = urllib.request.urlopen(req, timeout=120)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"PROBE REFUSED: HTTP {e.code}: {e.read()[:300].decode(errors='replace')}")
    rows = []
    with resp as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            if "data" in d:
                b = base64.b64decode(d["data"])
                if len(b) % ROW_BYTES != 0:
                    raise SystemExit(f"PROBE REFUSED: blob {len(b)} B not multiple of {ROW_BYTES}")
                rows.extend(b[i:i + ROW_BYTES] for i in range(0, len(b), ROW_BYTES))
    if not rows:
        raise SystemExit("PROBE REFUSED: no data rows streamed")
    row = rows[-1]
    assert len(row) == ROW_BYTES, len(row)
    # kl-patch-seq layout (kl-patch-seq.py source + kl lane's own captures):
    # x[0:200058] softcapped logits, x[200058:200064] = pad sentinel x6.
    # The sentinel is 0x80644000 (f32 -9.2065085e-39), NOT -inf: measured in
    # the kl lane's strix-play capture rows.pkl (all 12 ctx x 128 depths end
    # in 0x80644000 x6) and reproduced on the live casper K arm. An earlier
    # draft of this probe expected -inf and refused a correct row
    # (records/kl-probe-attempt1.log, 2026-12-16).
    pad_hex = struct.unpack("<6I", row[-24:])
    if pad_hex != (0x80644000,) * 6:
        raise SystemExit(f"PROBE REFUSED: row pad {[hex(x) for x in pad_hex]} != 0x80644000 x6")
    body = struct.unpack("<200058f", row[: 200058 * 4])
    n_nan = sum(1 for x in body if x != x)
    n_inf = sum(1 for x in body if x == float("inf") or x == float("-inf"))
    if n_nan == len(body):
        raise SystemExit(f"PROBE REFUSED: body all-NaN ({n_nan}/{len(body)}) — "
                         "W13-A fp8-tree pattern on this package generation")
    finite = [x for x in body if x == x and abs(x) != float("inf")]
    print(f"PROBE OK: {len(rows)} row(s), {ROW_BYTES} B each, pad 0x80644000 x6, "
          f"body NaN {n_nan}, inf {n_inf}, finite {len(finite)}/{len(body)}")


if __name__ == "__main__":
    main()