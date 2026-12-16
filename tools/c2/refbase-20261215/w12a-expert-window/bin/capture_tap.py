#!/usr/bin/env python3
"""W12-A expert-tap capture client (casper, sequence service).

Stdlib-only (runs on casper /usr/bin/python3 3.14). Talks to the tap package's
sequence channel: POST /v1/sequences {model, position, token_ids[, session]},
SSE `data:` events; events carrying "data" are base64 capture rows, events
carrying "session" establish the session id (docs/KL-CAPTURE-NOTES.md §4,
kl-depth2.py protocol).

Tap row (8192 B = 2048 i32, W11-B PLAN §2):
  i32[0] = magic 0x54505845 ('EXPT'), i32[1] = t, i32[2] = 48, i32[3] = 0
  visit v ids at i32 offset 4 + v*32 + tok*8 + k  (v < 48, tok < t <= 4)
  t > 4 -> the tap kernel wrote nothing (row stale/zero; magic absent).

Modes:
  probe   --url U --model M [--tokens N]
          Two-part bounded probe: (1) session-creating prefill append of N
          tokens (records the row; a prefill append carries NO fresh magic by
          design — the tap does not run on the gemm path), (2) a single-token
          decode append; the decode row MUST carry magic + t<=4 + 48 visits +
          ids in [0,128). Exit 0 only when the decode row validates.
  capture --url U --model M --teacher T.json --out DIR [--replay]
          For each teacher session: append the prompt in 4096-token chunks
          (rows tagged kind=prompt, skipped in analysis — row 0 may hold a
          STALE-but-valid magic row from an earlier session's decode appends;
          tagging is by request kind, not by magic), then the completion
          tokens ONE AT A TIME (rows tagged kind=decode, the measurement).
          Writes: rows.jsonl (one record per append), rows.raw.gz (raw bytes
          of every decode row, in order), manifest.json (per-row sha256 +
          counts). --replay replays teacher session 0 and writes
          replay.jsonl for the determinism check.
"""
import argparse
import base64
import gzip
import hashlib
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request

MAGIC = 0x54505845
ROW_BYTES = 8192
VOCAB = 200058
EXPERTS = 128


def post_append(url, model, tokens, position, session, timeout=1800):
    """One /v1/sequences append. Returns (rows: list[bytes], session, events)."""
    payload = {"model": model, "position": position, "token_ids": list(tokens)}
    if session:
        payload["session"] = session
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/sequences", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    rows, sess, events = [], session, []
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if not line.startswith("data: "):
                continue
            try:
                d = json.loads(line[6:])
            except Exception:
                continue
            events.append(d)
            if "session" in d:
                sess = d["session"]
            if "data" in d:
                b = base64.b64decode(d["data"])
                for off in range(0, len(b), ROW_BYTES):
                    chunk = b[off:off + ROW_BYTES]
                    rows.append(chunk if len(chunk) == ROW_BYTES else b"")
    return rows, sess, events


def parse_row(b):
    """-> dict with magic/t/visits/ids(48 slots of t*8)/valid."""
    out = {"len": len(b), "magic": None, "t": None, "visits": None,
           "ids": None, "valid": False}
    if len(b) != ROW_BYTES:
        return out
    magic, t, visits, third = struct.unpack("<4i", b[:16])
    out["magic"], out["t"], out["visits"] = magic, t, visits
    out["word3"] = third
    if magic != MAGIC or not (1 <= t <= 4) or visits != 48:
        return out
    ids = []
    ok = True
    for v in range(48):
        off = 4 + v * 32
        slot = struct.unpack("<32i", b[off * 4:(off + 32) * 4])
        ids.append(slot[:t * 8])
        for x in slot[:t * 8]:
            if not (0 <= x < EXPERTS):
                ok = False
    out["ids"] = ids
    out["valid"] = ok
    return out


def do_probe(url, model, n_prefill, timeout):
    toks = [49956, 99876, 1590, 468, 957, 374, 2762, 2152] * (n_prefill // 8)
    report = {"phase": "probe", "model": model}
    # part 1: session-creating prefill append
    t0 = time.time()
    rows, sess, events = post_append(url, model, toks[:n_prefill], 0, None, timeout)
    report["prefill"] = {
        "tokens": n_prefill, "session": sess, "n_rows": len(rows),
        "row_lens": [len(b) for b in rows],
        "row0_magic": parse_row(rows[0])["magic"] if rows else None,
        "events_head": events[:4], "wall_s": round(time.time() - t0, 1),
    }
    if not sess:
        print(json.dumps(report, indent=1))
        raise SystemExit("PROBE_FAIL: no session id returned by the prefill append")
    # part 2: single-token decode append — the row must be a fresh tap row
    t0 = time.time()
    rows2, sess2, events2 = post_append(url, model, [toks[n_prefill % len(toks)]], n_prefill, sess, timeout)
    parsed = [parse_row(b) for b in rows2]
    report["decode"] = {
        "tokens": 1, "n_rows": len(rows2),
        "rows": [{k: p[k] for k in ("len", "magic", "t", "visits", "valid")} |
                 {"ids0": p["ids"][0] if p["ids"] else None,
                  "ids47": p["ids"][47] if p["ids"] else None} for p in parsed],
        "wall_s": round(time.time() - t0, 1),
    }
    good = any(p["valid"] and p["magic"] == MAGIC and p["t"] == 1 for p in parsed)
    report["probe_verdict"] = "PROBE_OK" if good else "PROBE_FAIL"
    print(json.dumps(report, indent=1))
    if not good:
        raise SystemExit(1)


def do_capture(url, model, teacher_path, outdir, replay_only, timeout):
    os.makedirs(outdir, exist_ok=True)
    teacher = json.load(open(teacher_path))
    sessions = teacher["sessions"]
    if replay_only:
        sessions = sessions[:1]
    rows_path = os.path.join(outdir, "rows.jsonl" if not replay_only else "replay.jsonl")
    raw_path = os.path.join(outdir, "rows.raw.gz" if not replay_only else "replay.raw.gz")
    manifest_path = os.path.join(outdir, "manifest.json" if not replay_only else "replay-manifest.json")
    # replay always starts fresh (it may run twice: in-service attempt + after restart)
    mode = "w"
    jsonl = open(rows_path, mode)
    raw = gzip.open(raw_path, "wb")
    manifest = {"rows": [], "note": "W12-A tap capture replay" if replay_only else "W12-A tap capture; rows in append order"}
    sess_by_idx = {}
    t_start = time.time()
    try:
        for s in sessions:
            idx = s["idx"]
            prompt_ids, comp_ids = s["prompt_ids"], s["completion_ids"]
            sess = sess_by_idx.get(idx)
            pos = 0
            # prompt in 4096-token chunks
            for c0 in range(0, len(prompt_ids), 4096):
                chunk = prompt_ids[c0:c0 + 4096]
                rows, sess, events = post_append(url, model, chunk, pos, sess, timeout)
                sess_by_idx[idx] = sess
                rec = {"sess": idx, "kind": "prompt", "chunk": c0 // 4096,
                       "position": pos, "n_tokens": len(chunk), "n_rows": len(rows),
                       "row_shas": [hashlib.sha256(b).hexdigest() for b in rows],
                       "events_head": events[:3] if c0 == 0 else None}
                jsonl.write(json.dumps(rec) + "\n")
                pos += len(chunk)
                print("[capture] sess%d prompt chunk %d: pos=%d rows=%d (%.0fs)"
                      % (idx, rec["chunk"], pos, len(rows), time.time() - t_start), flush=True)
            # completion tokens one at a time
            for step, tok in enumerate(comp_ids):
                rows, sess, events = post_append(url, model, [tok], pos, sess, timeout)
                sess_by_idx[idx] = sess
                parsed = [parse_row(b) for b in rows]
                good = len(parsed) == 1 and parsed[0]["valid"]
                rec = {"sess": idx, "kind": "decode", "step": step, "position": pos,
                       "token": tok, "n_rows": len(rows), "valid": good,
                       "row_shas": [hashlib.sha256(b).hexdigest() for b in rows]}
                if good:
                    rec["ids"] = parsed[0]["ids"]
                    rec["t"] = parsed[0]["t"]
                    raw.write(rows[0])
                    manifest["rows"].append(
                        {"sess": idx, "step": step, "sha256": rec["row_shas"][0]})
                jsonl.write(json.dumps(rec) + "\n")
                pos += 1
                if step % 32 == 0 or not good:
                    print("[capture] sess%d decode step %d/%d: pos=%d valid=%s (%.0fs)"
                          % (idx, step, len(comp_ids), pos, good, time.time() - t_start), flush=True)
                if not good:
                    raise SystemExit("CAPTURE_FAIL: sess%d step %d produced no valid tap row (rows=%d)"
                                     % (idx, step, len(rows)))
    finally:
        jsonl.close()
        raw.close()
        manifest["total_decode_rows"] = len(manifest["rows"])
        manifest["wall_s"] = round(time.time() - t_start, 1)
        json.dump(manifest, open(manifest_path, "w"), indent=1)
    print("[capture] done: %d decode rows, %.0fs -> %s"
          % (len(manifest["rows"]), time.time() - t_start, outdir), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("probe", "capture"))
    ap.add_argument("--url", default="http://127.0.0.1:8402")
    ap.add_argument("--model", required=True)
    ap.add_argument("--tokens", type=int, default=512, help="probe prefill size")
    ap.add_argument("--teacher")
    ap.add_argument("--out")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()
    if a.mode == "probe":
        do_probe(a.url, a.model, a.tokens, a.timeout)
    else:
        if not a.teacher or not a.out:
            raise SystemExit("capture needs --teacher and --out")
        do_capture(a.url, a.model, a.teacher, a.out, a.replay, a.timeout)


if __name__ == "__main__":
    main()
