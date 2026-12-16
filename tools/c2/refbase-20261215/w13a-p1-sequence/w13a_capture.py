#!/usr/bin/env python3
"""w13a_capture.py — W13-A P1 sequence capture client (runs on casper).

Usage:
  w13a_capture.py probe   <url> <model> <tokjson> <ids-csv>
  w13a_capture.py capture <url> <model> <tokjson> <ids-csv> <out.bin>
  w13a_capture.py reset   <url> <model>

probe: POST /v1/sequences, dump event structure verbatim (truncated base64).
capture: same, but write concatenated decoded bytes to out.bin.
"""
import base64, json, sys, urllib.request, urllib.error

ROW = 200064 * 4  # 800256

def post_sse(url, model, ids, session=None, position=0, timeout=600):
    payload = {"model": model, "position": position, "token_ids": ids}
    if session:
        payload["session"] = session
    req = urllib.request.Request(url + "/v1/sequences",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    events, blobs, sess = [], [], None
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
            if "data" in d:
                blobs.append(base64.b64decode(d["data"]))
    return events, blobs, sess

def main():
    mode = sys.argv[1]
    if mode == "reset":
        url, model = sys.argv[2], sys.argv[3]
        # sequence services may expose a session list/reset; try GET then DELETE patterns
        for path in ["/v1/sequences", "/v1/sessions"]:
            try:
                req = urllib.request.Request(url + path)
                r = urllib.request.urlopen(req, timeout=10)
                print(path, "->", r.read()[:300].decode(errors="replace"))
            except urllib.error.HTTPError as e:
                print(path, "-> HTTP", e.code, e.read()[:200].decode(errors="replace"))
        return
    url, model, tokjson, ids_csv = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
    ids = [int(x) for x in ids_csv.split(",") if x]
    events, blobs, sess = post_sse(url, model, ids)
    print("events:", events)
    print("session:", sess)
    print("blob lens:", [len(b) for b in blobs])
    blob = b"".join(blobs)
    print("total bytes:", len(blob), "rows(full):", len(blob) // ROW, "remainder:", len(blob) % ROW)
    if mode == "probe":
        print("head hex:", blob[:32].hex())
        return
    out = sys.argv[6]
    open(out, "wb").write(blob)
    print("wrote", out)

if __name__ == "__main__":
    main()
