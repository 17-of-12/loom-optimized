#!/usr/bin/env python3
"""w22b-kl-multi.py — multi-session sequence capture for the EXP-2 rows>=2 arms (casper-safe).

Spec: W22-B REPORT §4.4 (tools/c2/refbase-20261215/w22b-logit-export/REPORT.md). Arm B
needs N concurrent appends submitted together so the engine groups them into one N-span
epoch (the way w6a_workload.py --nsess 4 does for chat). kl_capture.py is one-session
per invocation and keeps only rows[-1] of each append, so it cannot express the
4-session reproduction. This tool:

  * loads an exact token_ids file — {"ids": [...]} or a bare list, either a flat
    int list (every session gets the same slice; arms A/C) or a list of per-session
    int lists (arm B's ids4-*: array k feeds session k, reproducing W22-A's x4 salted-
    text geometry; all arrays must be equal length). int32, nonnegative, nonempty —
    the /v1/sequences protocol's own constraints. Fail closed with a named error.
  * spawns nsess append workers behind a start barrier (threading.Barrier — in-process,
    tighter arrival skew than a file-gated subprocess fan-out),
  * mode "fresh": each worker opens a NEW session (no `session` body field, position 0)
    and appends ids[:depth] in one submission — arm B round 1 (depth 1024 <= prefill 4096,
    one submission; 4 sessions x 1024 = 4096 = one full prefill -> one 4-span epoch),
  * mode "cont": each worker continues session k from the round-1 meta (handle + exact
    completed position) and appends ids[from_pos:to_pos] — arm B round 2 (from 1024,
    one token: the second-epoch 1-token-span path W22-B rule 3 names),
  * streams the SSE response per session, splits `data` blobs into 800256 B rows,
    gates every row's pad sentinel (0x80644000 x6), validates the chunk position chain
    and (when the server echoes token_ids) that their concatenation equals the sent
    slice exactly, and writes one output prefix per session plus a combined meta.

Outputs:
  <prefix>.p<k>.bin        all rows session k streamed, in stream order
  <prefix>.p<k>.meta.json  that session's chunk structure + per-row sha256
  <prefix>.meta.json       combined: mode, nsess, depth/slice, per-session summaries,
                           barrier skew, errors. The combined meta is what the driver
                           validates (fail closed) and what round 2 consumes for handles.

Row->session attribution comes from each session's own meta (W22-B §4.4). If the engine
groups the sessions into one epoch, each session's chunk structure is identical; the
combined meta records that as evidence (recorded, never gated — arrival skew can split
an epoch, and a split is a measurement, not a harness failure).

Usage:
  w22b-kl-multi.py fresh <url> <model> <ids-json> <out-prefix> <nsess> <depth> [--timeout 600]
  w22b-kl-multi.py cont  <url> <model> <ids-json> <out-prefix> <nsess> <from-pos>
                          [--to-pos N] [--handles <round1-meta.json>] [--timeout 600]
  w22b-kl-multi.py --selftest        (no network; synthetic streams)

Exit: 0 ok; nonzero = named refusal (protocol/shape/HTTP). Stdlib only — casper's
interpreters have no numpy (same constraint as kl_capture.py).
"""
import base64
import hashlib
import json
import os
import struct
import sys
import threading
import time
import urllib.error
import urllib.request

ROW_BYTES = 800256          # 200064 f32 LE
PADDED = 200064
PAD_SENTINEL = (0x80644000,) * 6
INT32_MAX = 2 ** 31 - 1


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_ids(path):
    """Exact token_ids from {"ids": [...]} or a bare list -> (ids, fmt).

    fmt "flat": list[int] — every session gets the same slice (arms A/C).
    fmt "per_session": list[list[int]] — array k feeds session k (arm B reproduces
    W22-A's x4 geometry: 4 salted texts, one per session; all arrays must have the
    same length). Protocol constraints enforced per array: nonnegative int32, nonempty.
    Fail closed with a named error.
    """
    doc = json.load(open(path))
    ids = doc["ids"] if isinstance(doc, dict) else doc
    if isinstance(ids, list) and ids and isinstance(ids[0], list):
        for k, arr in enumerate(ids):
            _validate_ids_list(arr, "%s ids[%d]" % (path, k))
        lens = sorted({len(a) for a in ids})
        if len(lens) != 1:
            raise SystemExit("REFUSED: %s: per-session arrays differ in length: %r"
                             % (path, lens))
        return ids, "per_session"
    _validate_ids_list(ids, path)
    return ids, "flat"


def _validate_ids_list(ids, where):
    if not isinstance(ids, list) or not ids:
        raise SystemExit("REFUSED: %s: ids must be a nonempty list" % where)
    for i, v in enumerate(ids):
        if isinstance(v, bool) or not isinstance(v, int):
            raise SystemExit("REFUSED: %s: id[%d] is not an int: %r" % (where, i, v))
        if v < 0 or v > INT32_MAX:
            raise SystemExit("REFUSED: %s: id[%d] out of int32 nonnegative range: %d"
                             % (where, i, v))


def session_slices(ids, fmt, nsess, from_pos, to_pos):
    """Per-session [from_pos, to_pos) slices; per_session arrays feed sessions by index."""
    if fmt == "per_session":
        if len(ids) != nsess:
            raise SystemExit("REFUSED: ids file has %d session arrays but nsess=%d"
                             % (len(ids), nsess))
    else:
        ids = [ids] * nsess
    out = []
    for k, arr in enumerate(ids):
        if from_pos < 0 or to_pos > len(arr) or to_pos <= from_pos:
            raise SystemExit("REFUSED: session %d slice [%d,%d) invalid for len=%d"
                             % (k, from_pos, to_pos, len(arr)))
        out.append(arr[from_pos:to_pos])
    return out


def gate_pad(row, label):
    pad = struct.unpack("<6I", row[-24:])
    if pad != PAD_SENTINEL:
        raise SystemExit("REFUSED: %s row pad %s != 0x80644000 x6"
                         % (label, [hex(x) for x in pad]))


def split_rows(blob, label):
    if len(blob) % ROW_BYTES != 0:
        raise SystemExit("REFUSED: %s blob %d B not a multiple of %d"
                         % (label, len(blob), ROW_BYTES))
    rows = [blob[i:i + ROW_BYTES] for i in range(0, len(blob), ROW_BYTES)]
    for i, r in enumerate(rows):
        gate_pad(r, "%s row %d" % (label, i))
    return rows


def stream_append(url, model, ids, position, session=None, timeout=600, opener=None):
    """One /v1/sequences append. Returns {handle, chunks, final_position}.

    chunks: [{position, next_position, n_token_ids, token_ids_seen, n_rows,
              row_sha256: [...]}] in stream order. Validates the position chain and,
    when the server echoes chunk token_ids, that their concatenation == the sent slice.
    """
    if not ids:
        raise SystemExit("REFUSED: empty token_ids slice")
    payload = {"model": model, "position": position, "token_ids": ids}
    if session:
        payload["session"] = session
    req = urllib.request.Request(url + "/v1/sequences",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    opener = opener or urllib.request.urlopen
    try:
        resp = opener(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise SystemExit("REFUSED: HTTP %d: %s" % (e.code, e.read()[:300].decode(errors="replace")))
    handle = session
    chunks = []
    expected_pos = position
    sent_concat = []
    done_pos = None
    with resp as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            if "session" in d:
                handle = d["session"]
            if "data" in d:
                if d.get("position") != expected_pos:
                    raise SystemExit("REFUSED: chunk position %r != expected %d"
                                     % (d.get("position"), expected_pos))
                blob = base64.b64decode(d["data"])
                rows = split_rows(blob, "chunk@%d" % expected_pos)
                echoed = d.get("token_ids")
                if echoed is not None:
                    if not isinstance(echoed, list):
                        raise SystemExit("REFUSED: chunk token_ids not a list")
                    sent_concat.extend(echoed)
                chunks.append({"position": d["position"],
                               "next_position": d["next_position"],
                               "n_token_ids": (len(echoed) if echoed is not None else None),
                               "token_ids_seen": (echoed is not None),
                               "n_rows": len(rows),
                               "row_sha256": [hashlib.sha256(x).hexdigest() for x in rows],
                               "_rows": rows})
                expected_pos = d["next_position"]
            elif "position" in d and "next_position" not in d:
                # pre-chunk: attached (handle already captured). post-chunk: done.
                if chunks:
                    done_pos = d["position"]
    if not chunks:
        raise SystemExit("REFUSED: no chunk events streamed")
    if handle is None:
        raise SystemExit("REFUSED: no session handle in stream (needed for continuation)")
    if done_pos is None:
        raise SystemExit("REFUSED: stream ended without a done event")
    if done_pos != expected_pos:
        raise SystemExit("REFUSED: done position %r != last next_position %d"
                         % (done_pos, expected_pos))
    if sent_concat and sent_concat != list(ids):
        raise SystemExit("REFUSED: chunk token_ids concatenation != sent slice "
                         "(%d vs %d ids)" % (len(sent_concat), len(ids)))
    out_chunks = []
    all_rows = []
    for c in chunks:
        all_rows.extend(c.pop("_rows"))
        out_chunks.append(c)
    return {"handle": handle, "chunks": out_chunks, "final_position": done_pos,
            "rows": all_rows}


def _worker(mode, url, model, prefix, k, position, slice_ids, handles, barrier,
            results, timeout):
    try:
        barrier.wait()
        t_issue = time.time()
        res = stream_append(url, model, slice_ids, position,
                            session=(handles[k] if mode == "cont" else None),
                            timeout=timeout)
        bin_path = "%s.p%d.bin" % (prefix, k)
        with open(bin_path, "wb") as fh:
            for r in res["rows"]:
                fh.write(r)
        shas = [sha for c in res["chunks"] for sha in c["row_sha256"]]
        meta = {"k": k, "handle": res["handle"], "final_position": res["final_position"],
                "n_ids_sent": len(slice_ids),
                "n_chunks": len(res["chunks"]), "chunks": res["chunks"],
                "n_rows_total": len(res["rows"]),
                "distinct_row_shas": len(set(shas)),
                "issue_t_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t_issue))}
        with open("%s.p%d.meta.json" % (prefix, k), "w") as fh:
            json.dump(meta, fh, indent=1)
        results[k] = meta
    except BaseException as e:  # noqa: BLE001 — record, re-raise marker via results
        results[k] = {"k": k, "error": "%s: %s" % (type(e).__name__, e)}


def _run(mode, url, model, ids_path, prefix, nsess, position, slices, handles, timeout):
    ids, fmt = load_ids(ids_path)
    if not isinstance(nsess, int) or nsess < 1:
        raise SystemExit("REFUSED: nsess must be a positive int")
    if mode == "cont":
        if handles is None:
            raise SystemExit("REFUSED: cont mode requires --handles <round1-meta.json>")
        if len(handles) != nsess:
            raise SystemExit("REFUSED: --handles has %d sessions, expected %d"
                             % (len(handles), nsess))
        for k, h in enumerate(handles):
            if not h:
                raise SystemExit("REFUSED: handle[%d] missing in --handles meta" % k)
    if len(slices) != nsess:
        raise SystemExit("REFUSED: %d slices for nsess=%d" % (len(slices), nsess))
    barrier = threading.Barrier(nsess)
    results = {}
    threads = []
    t0 = time.time()
    for k in range(nsess):
        th = threading.Thread(target=_worker,
                              args=(mode, url, model, prefix, k, position,
                                    slices[k], handles, barrier, results, timeout),
                              name="w23b-s%d" % k)
        threads.append(th)
        th.start()
    for th in threads:
        th.join()
    errors = [{"k": m["k"], "error": m["error"]} for m in results.values() if "error" in m]
    ok_sessions = [m for m in (results.get(k) for k in range(nsess))
                   if m is not None and "error" not in m]
    n_ids = len(ids) if fmt == "flat" else [len(a) for a in ids]
    combined = {"mode": mode, "model": model, "url": url, "nsess": nsess,
                "ids_file": ids_path, "ids_sha256": sha256_file(ids_path),
                "ids_fmt": fmt, "n_ids": n_ids, "position": position,
                "n_ids_sent": [len(s) for s in slices],
                "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
                "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "wall_s": round(time.time() - t0, 3),
                "sessions": ok_sessions, "errors": errors}
    with open(prefix + ".meta.json", "w") as fh:
        json.dump(combined, fh, indent=1)
    if errors:
        raise SystemExit("REFUSED: %d/%d session(s) failed: %s"
                         % (len(errors), nsess, json.dumps(errors)[:400]))
    print("w23b-kl-multi %s: %d sessions (%s), positions %d..%d, rows %s, wall %.1fs"
          % (mode, nsess, fmt, position, ok_sessions[0]["final_position"],
             [s["n_rows_total"] for s in ok_sessions], combined["wall_s"]))
    return combined


def cmd_fresh(argv):
    if len(argv) < 6:
        raise SystemExit(__doc__)
    url, model, ids_path, prefix, nsess, depth = argv[:6]
    timeout = 600
    if "--timeout" in argv:
        timeout = float(argv[argv.index("--timeout") + 1])
    nsess, depth = int(nsess), int(depth)
    ids, fmt = load_ids(ids_path)
    n_max = len(ids) if fmt == "flat" else len(ids[0])
    if depth <= 0 or depth > n_max:
        raise SystemExit("REFUSED: depth %d outside 1..len(ids)=%d" % (depth, n_max))
    slices = session_slices(ids, fmt, nsess, 0, depth)
    return _run("fresh", url, model, ids_path, prefix, nsess, 0, slices, None, timeout)


def cmd_cont(argv):
    if len(argv) < 6:
        raise SystemExit(__doc__)
    url, model, ids_path, prefix, nsess, from_pos = argv[:6]
    timeout = 600
    to_pos = None
    handles_path = None
    if "--to-pos" in argv:
        to_pos = int(argv[argv.index("--to-pos") + 1])
    if "--handles" in argv:
        handles_path = argv[argv.index("--handles") + 1]
    nsess, from_pos = int(nsess), int(from_pos)
    ids, fmt = load_ids(ids_path)
    n_max = len(ids) if fmt == "flat" else len(ids[0])
    if to_pos is None:
        to_pos = n_max
    if from_pos < 0 or to_pos > n_max or to_pos <= from_pos:
        raise SystemExit("REFUSED: slice [%d,%d) invalid for len(ids)=%d"
                         % (from_pos, to_pos, n_max))
    handles = None
    if handles_path:
        m = json.load(open(handles_path))
        if m.get("mode") != "fresh":
            raise SystemExit("REFUSED: --handles meta is mode %r, expected fresh" % m.get("mode"))
        handles = [s.get("handle") for s in sorted(m["sessions"], key=lambda s: s["k"])]
    slices = session_slices(ids, fmt, nsess, from_pos, to_pos)
    return _run("cont", url, model, ids_path, prefix, nsess, from_pos,
                slices, handles, timeout)


# --------------------------------------------------------------------- selftest
class FakeResp:
    """Minimal stand-in for the urlopen response: context manager + line iteration."""

    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self._lines)


def _synth_row(seed=0):
    row = bytes(ROW_BYTES - 24) + struct.pack("<6I", *PAD_SENTINEL)
    assert len(row) == ROW_BYTES
    return row


def _sse_events(handle, start_pos, n_ids, n_rows_per_chunk, chunk_sizes, bad_pad=False):
    """Build synthetic SSE lines for an append of n_ids starting at start_pos,
    split into chunks of the given sizes (each chunk emits n_rows_per_chunk rows)."""
    lines = []
    lines.append(b"event: attached\n")
    lines.append(("data: %s\n" % json.dumps({"session": handle, "position": start_pos})).encode())
    pos = start_pos
    for size in chunk_sizes:
        rows = b""
        for j in range(n_rows_per_chunk):
            r = _synth_row()
            if bad_pad and j == n_rows_per_chunk - 1:
                r = r[:-24] + struct.pack("<6I", *([0x7F800000] * 6))
            rows += r
        ev = {"session": handle, "position": pos, "next_position": pos + size,
              "token_ids": list(range(pos, pos + size)), "encoding": "base64",
              "data": base64.b64encode(rows).decode()}
        lines.append(b"event: chunk\n")
        lines.append(("data: %s\n" % json.dumps(ev)).encode())
        pos += size
    lines.append(b"event: done\n")
    lines.append(("data: %s\n" % json.dumps({"session": handle, "position": pos})).encode())
    return lines


def selftest():
    fails = []

    def check(name, cond, detail=""):
        print("%-62s %s %s" % (name, "PASS" if cond else "FAIL", detail))
        if not cond:
            fails.append(name)

    import tempfile
    # 1. load_ids: dict + bare list forms; refusals; per_session form
    with tempfile.TemporaryDirectory() as td:
        p1 = td + "/a.json"
        json.dump({"ids": [1, 2, 3]}, open(p1, "w"))
        check("load_ids: dict form", load_ids(p1) == ([1, 2, 3], "flat"))
        p2 = td + "/b.json"
        json.dump([4, 5], open(p2, "w"))
        check("load_ids: bare list form", load_ids(p2) == ([4, 5], "flat"))
        p3 = td + "/c.json"
        json.dump({"ids": [-1]}, open(p3, "w"))
        try:
            load_ids(p3)
            check("load_ids: negative id refused", False)
        except SystemExit as e:
            check("load_ids: negative id refused", "int32" in str(e))
        p4 = td + "/d.json"
        json.dump({"ids": []}, open(p4, "w"))
        try:
            load_ids(p4)
            check("load_ids: empty refused", False)
        except SystemExit as e:
            check("load_ids: empty refused", "nonempty" in str(e))
        p5 = td + "/e.json"
        json.dump({"ids": [True]}, open(p5, "w"))
        try:
            load_ids(p5)
            check("load_ids: bool refused", False)
        except SystemExit as e:
            check("load_ids: bool refused", "not an int" in str(e))
        # per_session: 4 arrays (arm B ids4-* form)
        p6 = td + "/f.json"
        json.dump({"ids": [[1, 2, 3], [4, 5, 6], [7, 8, 9], [10, 11, 12]]}, open(p6, "w"))
        ids6, fmt6 = load_ids(p6)
        check("load_ids: per_session form detected", fmt6 == "per_session" and len(ids6) == 4)
        check("session_slices: per_session distributes by index",
              session_slices(ids6, fmt6, 4, 1, 3) == [[2, 3], [5, 6], [8, 9], [11, 12]])
        check("session_slices: flat repeats same slice",
              session_slices([1, 2, 3], "flat", 4, 0, 2) == [[1, 2]] * 4)
        try:
            session_slices(ids6, fmt6, 3, 0, 3)
            check("session_slices: nsess != arrays refused", False)
        except SystemExit as e:
            check("session_slices: nsess != arrays refused", "nsess" in str(e))
        p7 = td + "/g.json"
        json.dump({"ids": [[1, 2], [1, 2, 3]]}, open(p7, "w"))
        try:
            load_ids(p7)
            check("load_ids: ragged per_session refused", False)
        except SystemExit as e:
            check("load_ids: ragged per_session refused", "differ in length" in str(e))

    # 2. stream_append happy path + chain validation (mock opener)
    ids = list(range(10))
    calls = []

    def opener_ok(req, timeout=None):
        calls.append(json.loads(req.data.decode()))
        return FakeResp(_sse_events("h0", 0, 10, 1, [10]))

    res = stream_append("http://x", "m", ids, 0, opener=opener_ok)
    check("stream_append: handle captured", res["handle"] == "h0")
    check("stream_append: final_position == 10", res["final_position"] == 10)
    check("stream_append: 1 chunk, 1 row", len(res["chunks"]) == 1 and len(res["rows"]) == 1)
    check("stream_append: payload has no session field on fresh",
          "session" not in calls[0])
    check("stream_append: payload token_ids exact", calls[0]["token_ids"] == ids)

    # multi-chunk echo concatenation check
    def opener_multi(req, timeout=None):
        calls.append(json.loads(req.data.decode()))
        return FakeResp(_sse_events("h1", 0, 6, 1, [4, 2]))
    res = stream_append("http://x", "m", ids[:6], 0, opener=opener_multi)
    check("stream_append: 2-chunk chain positions 0->4->6",
          [(c["position"], c["next_position"]) for c in res["chunks"]] == [(0, 4), (4, 6)])
    check("stream_append: 2 rows total", len(res["rows"]) == 2)

    # 3. refusals: bad pad, broken chain, missing done
    def opener_badpad(req, timeout=None):
        return FakeResp(_sse_events("h", 0, 4, 1, [4], bad_pad=True))
    try:
        stream_append("http://x", "m", ids[:4], 0, opener=opener_badpad)
        check("refusal: bad pad", False)
    except SystemExit as e:
        check("refusal: bad pad", "pad" in str(e))

    class BrokenChain(FakeResp):
        pass
    lines = _sse_events("h", 0, 4, 1, [4])
    # corrupt: done position wrong
    lines[-1] = lines[-1].replace(b'"position": 4', b'"position": 99')
    try:
        stream_append("http://x", "m", ids[:4], 0, opener=lambda req, timeout=None: FakeResp(lines))
        check("refusal: done position mismatch", False)
    except SystemExit as e:
        check("refusal: done position mismatch", "done position" in str(e))

    no_done = _sse_events("h", 0, 4, 1, [4])[:-2]
    try:
        stream_append("http://x", "m", ids[:4], 0,
                      opener=lambda req, timeout=None: FakeResp(no_done))
        check("refusal: missing done event", False)
    except SystemExit as e:
        check("refusal: missing done event", "done event" in str(e))

    # 4. end-to-end fresh mode with 4 mock sessions + barrier
    with tempfile.TemporaryDirectory() as td:
        ids_path = td + "/ids4.json"
        json.dump({"ids": list(range(6))}, open(ids_path, "w"))
        issued = []
        lock = threading.Lock()

        def opener_e2e(req, timeout=None):
            payload = json.loads(req.data.decode())
            with lock:
                issued.append((time.time(), payload))
                h = "h%d" % len(issued)
            return FakeResp(_sse_events(h, 0, 6, 1, [6]))

        orig = urllib.request.urlopen
        try:
            # stream_append resolves urllib.request.urlopen at call time, so the
            # patch reaches the worker threads without an opener parameter.
            urllib.request.urlopen = opener_e2e
            combined = _run("fresh", "http://x", "m", ids_path, td + "/out", 4, 0,
                            [list(range(6))] * 4, None, 30)
        finally:
            urllib.request.urlopen = orig
        check("e2e fresh: 4 sessions ok, 0 errors",
              len(combined["sessions"]) == 4 and not combined["errors"])
        check("e2e fresh: all handles distinct",
              len({s["handle"] for s in combined["sessions"]}) == 4)
        check("e2e fresh: all payloads sent exact 6 ids at position 0",
              all(p["token_ids"] == list(range(6)) and p["position"] == 0
                  and "session" not in p for _, p in issued))
        check("e2e fresh: barrier — 4 issues recorded", len(issued) == 4)
        for k in range(4):
            check("e2e fresh: session %d files written" % k,
                  os.path.exists(td + "/out.p%d.bin" % k)
                  and os.path.exists(td + "/out.p%d.meta.json" % k))
        check("e2e fresh: combined meta mode/nsess/fmt",
              combined["mode"] == "fresh" and combined["nsess"] == 4
              and combined["ids_fmt"] == "flat")
        # 5. cont mode consumes the fresh meta's handles
        handles_meta = json.load(open(td + "/out.meta.json"))
        handles = [s["handle"] for s in sorted(handles_meta["sessions"], key=lambda s: s["k"])]
        seen_sessions = []

        def opener_cont(req, timeout=None):
            payload = json.loads(req.data.decode())
            seen_sessions.append((payload.get("session"), payload["position"],
                                  payload["token_ids"]))
            return FakeResp(_sse_events(payload["session"], 5, 1, 1, [1]))

        orig = urllib.request.urlopen
        try:
            urllib.request.urlopen = opener_cont
            combined2 = _run("cont", "http://x", "m", ids_path, td + "/out2", 4, 5,
                             [[5]] * 4, handles, 30)
        finally:
            urllib.request.urlopen = orig
        check("e2e cont: 4 sessions ok", len(combined2["sessions"]) == 4
              and not combined2["errors"])
        check("e2e cont: handles passed through",
              sorted(s for s, _, _ in seen_sessions) == sorted(handles))
        check("e2e cont: position == from_pos, 1 token sent",
              all(p == 5 and t == [5] for _, p, t in seen_sessions))
        check("e2e cont: final_position == 6",
              all(s["final_position"] == 6 for s in combined2["sessions"]))
        # cont refuses without handles
        try:
            cmd_cont(["http://x", "m", ids_path, td + "/out3", "4", "5"])
            check("cont: missing --handles refused", False)
        except SystemExit as e:
            check("cont: missing --handles refused", "--handles" in str(e))

    print()
    if fails:
        print("SELFTEST FAIL (%d): %s" % (len(fails), fails))
        sys.exit(3)
    print("SELFTEST PASS: all w22b-kl-multi checks green")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        selftest()
    elif len(sys.argv) >= 2 and sys.argv[1] == "fresh":
        cmd_fresh(sys.argv[2:])
    elif len(sys.argv) >= 2 and sys.argv[1] == "cont":
        cmd_cont(sys.argv[2:])
    else:
        raise SystemExit(__doc__)