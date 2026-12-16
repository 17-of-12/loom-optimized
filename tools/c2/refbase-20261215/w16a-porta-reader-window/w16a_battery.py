#!/usr/bin/env python3
"""w16a_battery.py — W16-A window: Port A fp8 KV reader decode/multi-step battery.

Runs on casper. Executes the battery pre-registered in
tools/c2/refbase-20261215/w15c-porta-fixed/PLAN.md (W15-C), against a sequence deck.

Batteries (each capture = one 800256 B row = 200064 f32; body = first 200058 f32,
pad = last 6 f32 expected -inf):
  A     single-shot 4-token anchor [200000, 200004, 35240, 150720], position 0,
        no session. Anchor sha256 167124a8... (W13-A/W14-A).
  B     new session: 8-token prompt in one request (row@7), then single-token
        appends of 150720 at positions 8..12 (rows@8..12). First cross-span
        (cache-reading) rows are 8..12.
  BTOK  new session: the same 8 tokens fed one per request, positions 0..7
        (rows@0..7). Positions 1..7 are separate spans -> cache reads.
  CCHUNK new session: 256-token text in 64-token page chunks at positions
        0,64,128,192 (rows@63,127,191,255).
  CTOK  new session: the same 256 tokens fed one per request, positions 0..255
        (rows@0..255). Reader at every position, page boundaries crossed at
        64/128/192, live count grows to 255.
  D     exact repeat of B (new session) -> determinism vs B.

Usage:
  w16a_battery.py probe  <url> <deck>
  w16a_battery.py run    <url> <deck> <label> <rowsdir> <manifest.jsonl> <batteries-csv>
                         [--max-seconds N] [--req-timeout S]

Exit codes: 0 ok; 3 request failed twice (verbatim on stderr); 4 row-shape
anomaly; 5 session/registration refused; 6 deadline exceeded.
"""
import base64, hashlib, json, os, sys, time
import urllib.request, urllib.error

ROW_BYTES = 800256            # 200064 f32
VOCAB = 200058                # body width
A_IDS = [200000, 200004, 35240, 150720]
B_TEXT = "The capital of France is the city of"          # 8 tokens (verified on casper tokenizer)
B_APPEND_ID = 150720
B_APPEND_POS = range(8, 13)                              # positions 8..12
C_TEXT = (
    "Loom is a compiler for AMD GPUs . The Inkling model is a looped mixture of experts served from a GGUF file . "
    "At decode time every new token attends to all cached keys and values of earlier tokens in the live set , because the "
    "key value cache is written once and read many times . Page boundaries matter when the cache is read back from device "
    "memory , since a visit that spans two pages must merge the results of both pages before the residual stream is updated . "
    "The mixture of experts routes each token to a small subset of experts , and the router decisions depend only on the "
    "hidden state of the current token . Determinism requires that the same tokens at the same positions produce the same "
    "logits on every capture , regardless of how the prompt was split across requests . This battery exercises the reader at "
    "position zero , at the first cached position , across page boundaries , and under repetition , recording margins and "
    "divergences instead of inventing thresholds . The key value cache is written once and read many times . Page boundaries "
    "matter when the cache is read back from device memory , since a visit that spans two pages must merge the results of "
    "both pages before the residual stream is updated . The reader executes only when the cache holds earlier tokens , so a "
    "sweep of single token appends is the direct test of that path ."
)
C_LEN = 256
C_CHUNK = 64

DEADLINE = time.time() + 5400
REQ_TIMEOUT = 120


def fail(code, msg):
    sys.stderr.write("W16A-FAIL rc=%d: %s\n" % (code, msg))
    sys.exit(code)


def encode_b():
    from tokenizers import Tokenizer
    import glob
    cands = glob.glob("/home/austinsr/wt/w16a/pkg-fp8/tokenizer.json") + \
            glob.glob("/home/austinsr/wt/w13a-sequence/pkg-f16/tokenizer.json")
    if not cands:
        fail(3, "tokenizer.json not found under either pkg")
    tk = Tokenizer.from_file(cands[0])
    b = tk.encode(B_TEXT).ids
    if len(b) != 8:
        fail(3, "B prompt encodes to %d tokens, expected 8: %r" % (len(b), b))
    c = tk.encode(C_TEXT).ids
    if len(c) < C_LEN:
        fail(3, "C prompt encodes to %d tokens, expected >= %d" % (len(c), C_LEN))
    return b, c[:C_LEN], cands[0]


def post_sse(url, deck, ids, position, session, timeout):
    payload = {"model": deck, "position": position, "token_ids": ids}
    if session is not None:
        payload["session"] = session
    req = urllib.request.Request(url + "/v1/sequences",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    events, blobs, sess, nextpos = [], [], None, None
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode(errors="replace")
        raise RuntimeError("HTTP %d: %s" % (e.code, body))
    with resp as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            events.append(sorted(k for k in d if k != "data"))
            if d.get("session"):
                sess = d["session"]
            if "next_position" in d:
                nextpos = d["next_position"]
            if "data" in d:
                blobs.append(base64.b64decode(d["data"]))
    return events, blobs, sess, nextpos


def capture(url, deck, label, rowsdir, manifest, battery, pos, ids, position, session):
    """One capture with a single retry; fail-closed on shape anomaly."""
    t0 = time.time()
    last_err = None
    for attempt in (1, 2):
        try:
            if time.time() > DEADLINE:
                fail(6, "deadline exceeded before %s-pos%d" % (battery, pos))
            events, blobs, sess, nextpos = post_sse(url, deck, ids, position, session, REQ_TIMEOUT)
            blob = b"".join(blobs)
            if len(blob) != ROW_BYTES:
                last_err = "row shape: %d bytes (%d blobs), expected %d" % (len(blob), len(blobs), ROW_BYTES)
            else:
                sha = hashlib.sha256(blob).hexdigest()
                fn = os.path.join(rowsdir, "%s-%s-pos%03d.bin" % (label, battery, pos))
                tmp = fn + ".part"
                with open(tmp, "wb") as f:
                    f.write(blob)
                os.rename(tmp, fn)
                rec = {"t": round(time.time(), 3), "tree": label, "battery": battery,
                       "pos": pos, "position_param": position, "token_ids": ids if len(ids) <= 8 else "<%d ids>" % len(ids),
                       "session": sess, "next_position": nextpos, "events": events,
                       "blob_lens": [len(b) for b in blobs], "nbytes": len(blob),
                       "sha256": sha, "elapsed_s": round(time.time() - t0, 3), "attempt": attempt}
                with open(manifest, "a") as f:
                    f.write(json.dumps(rec) + "\n")
                return blob, sess
            # shape anomaly: retry once, then stop
        except Exception as e:  # noqa: BLE001 - verbatim report required
            last_err = "%s: %s" % (type(e).__name__, e)
        sys.stderr.write("W16A retry %d/2 %s-pos%d: %s\n" % (attempt, battery, pos, last_err))
        time.sleep(5)
    with open(manifest, "a") as f:
        f.write(json.dumps({"t": time.time(), "tree": label, "battery": battery, "pos": pos,
                            "error": last_err}) + "\n")
    fail(3, "%s-pos%d failed twice: %s" % (battery, pos, last_err))


def sweep(url, deck, label, rowsdir, manifest, battery, ids, start_pos, session=None):
    """Single-token appends: token ids[k] sent at position start_pos+k."""
    for k, tid in enumerate(ids):
        blob, session = capture(url, deck, label, rowsdir, manifest,
                                battery, start_pos + k, [tid], start_pos + k, session)
    return session


def main():
    global DEADLINE, REQ_TIMEOUT
    mode = sys.argv[1]
    args = sys.argv[2:]
    if mode == "probe":
        url, deck = args[0], args[1]
        events, blobs, sess, nextpos = post_sse(url, deck, [A_IDS[0]], 0, None, 120)
        print("events:", events)
        print("session:", sess, "next_position:", nextpos)
        print("blob lens:", [len(b) for b in blobs])
        blob = b"".join(blobs)
        print("total bytes:", len(blob), "row sha256:", hashlib.sha256(blob).hexdigest() if len(blob) == ROW_BYTES else "N/A")
        if len(blob) != ROW_BYTES:
            fail(4, "probe row not 800256 B")
        return
    url, deck, label, rowsdir, manifest, batteries = args[:6]
    i = 6
    while i < len(args):
        if args[i] == "--max-seconds":
            DEADLINE = time.time() + float(args[i + 1]); i += 2
        elif args[i] == "--req-timeout":
            REQ_TIMEOUT = float(args[i + 1]); i += 2
        else:
            fail(3, "unknown arg %s" % args[i])
    os.makedirs(rowsdir, exist_ok=True)
    b_ids, c_ids, tok_path = encode_b()
    print("tokenizer:", tok_path)
    print("B_IDS:", b_ids)
    print("C_IDS[:8]:", c_ids[:8], "... len", len(c_ids))
    with open(manifest, "a") as f:
        f.write(json.dumps({"t": time.time(), "tree": label, "deck": deck, "url": url,
                            "B_IDS": b_ids, "C_IDS": c_ids, "B_APPEND_ID": B_APPEND_ID,
                            "tokenizer": tok_path}) + "\n")
    todo = batteries.split(",")
    for bat in todo:
        if time.time() > DEADLINE:
            fail(6, "deadline before battery %s" % bat)
        t0 = time.time()
        print("== battery %s ==" % bat, flush=True)
        if bat == "A":
            capture(url, deck, label, rowsdir, manifest, "A", 0, A_IDS, 0, None)
        elif bat in ("B", "D"):
            tag = "D" if bat == "D" else "B"
            sess = None
            # 8-token prompt in one request -> row at position 7
            blob, sess = capture(url, deck, label, rowsdir, manifest, tag, 7, b_ids, 0, sess)
            # single-token appends at positions 8..12
            for p in B_APPEND_POS:
                blob, sess = capture(url, deck, label, rowsdir, manifest, tag, p,
                                     [B_APPEND_ID], p, sess)
        elif bat == "BTOK":
            sweep(url, deck, label, rowsdir, manifest, "BTOK", b_ids, 0, None)
        elif bat == "CCHUNK":
            sess = None
            for ci in range(0, C_LEN, C_CHUNK):
                chunk = c_ids[ci:ci + C_CHUNK]
                last_pos = ci + len(chunk) - 1
                blob, sess = capture(url, deck, label, rowsdir, manifest, "CCHUNK",
                                     last_pos, chunk, ci, sess)
        elif bat == "CTOK":
            sweep(url, deck, label, rowsdir, manifest, "CTOK", c_ids, 0, None)
        else:
            fail(3, "unknown battery %s" % bat)
        print("   battery %s done in %.1fs" % (bat, time.time() - t0), flush=True)
    print("ALL DONE", label, batteries)


if __name__ == "__main__":
    main()
