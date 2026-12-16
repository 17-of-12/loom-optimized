#!/usr/bin/env python3
"""w15a_ha.py — W15-A H-A rotation workload over the sequence service (runs on casper).

Sessions (all against the records-tap package T on the window port; deck prefill_capacity
512 — the kl-c1 proven append size — so chunk = 512 = one span per append, except the
D probe which tests whether the host splits an oversized append into a multi-span
epoch):
  D (probe): ONE 4096-token append. If the response dump shows spans=8, the host
     splits oversized appends (multi-span epochs observable); if it errors, the
     single-span workload stands and the multi-span cov-race question stays
     analytical (W12-B). Recorded either way.
  A: prompt0 (33,375 raw tokens of prompts_base.json[0], sha 9beebe04...) in 512-token
     chunks, then the 21-token completion. Self-published baseline.
  B: the SAME prompt0 + SAME completion as a NEW session. Exercises the prefix-cache
     anchor: if the host reserves B from A's cached entry, B's first continuation span
     shows read != write (A's slot vs B's slot) with start == fork.
  C: prompt0, then deliberate short appends across SWA ring boundaries (window 1024):
     +417 (ends exactly at 33,792 = 33x1024), +1 (first token of the new ring cycle),
     +512, +511 (ends at 34,816 = 34x1024), +1. The two +1 appends are the targeted
     H-A rotation candidates: length 1 < 1024 (short_span), and if the host rotated
     the write slot at that publish, read != write and start == fork (at_fork).
     Note: with capacity 512 the prefill itself crosses a boundary every 2 appends
     (2x512 = 1024); the dump shows the host's actual rotation cadence.

Every append's tap row is decoded (w15a_seq.decode_row) and written to
<out-dir>/<session>.jsonl (one record per append, in order). Position bookkeeping:
the server's next_position when present, else the client running total; both are
recorded so the receipt can state which was used.

Usage:
  w15a_ha.py run <url> <model> <ha-ids.json> <out-dir> [--timeout 600] [--skip-d]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from w15a_seq import post_sse, decode_row  # noqa: E402
import hashlib  # noqa: E402

CHUNK = 512


def append(url, model, ids, session, position, out_fh, tag, timeout):
    try:
        events, blobs, sess, nxt = post_sse(url, model, ids, session=session,
                                            position=position, timeout=timeout)
    except SystemExit as e:
        # fail-closed refusal recorded, not raised: the D probe must record a
        # rejection without killing the workload.
        rec = {"tag": tag, "n_ids": len(ids), "position_in": position, "refused": str(e)}
        out_fh.write(json.dumps(rec) + "\n")
        out_fh.flush()
        print(json.dumps({"tag": tag, "REFUSED": str(e)[:200]}))
        return session, position + len(ids), False
    uniq, order = {}, []
    for b in blobs:
        h = hashlib.sha256(b).hexdigest()
        if h not in uniq:
            uniq[h] = b
            order.append(h)
    if not blobs:
        raise SystemExit(f"NO_BLOBS [{tag}]: SSE returned no data events at position {position}")
    rows = [decode_row(uniq[h]) for h in order]
    rec = {"tag": tag, "n_ids": len(ids), "position_in": position,
           "session": sess, "next_position": nxt, "n_blobs": len(blobs),
           "n_unique_blobs": len(order), "blob_sha_first": order[0], "rows": rows}
    out_fh.write(json.dumps(rec) + "\n")
    out_fh.flush()
    r0 = rows[0]
    ps = r0["per_span"][0] if r0["per_span"] else {}
    print(json.dumps({"tag": tag, "n_ids": len(ids), "pos_in": position,
                      "session": sess, "next_pos": nxt, "uniq": len(order),
                      "spans": r0["spans"],
                      "span0": {k: ps.get(k) for k in ("row", "start", "length", "read", "write", "fork", "cov")}}))
    return sess, (nxt if nxt is not None else position + len(ids)), True


def run(url, model, ids_path, out_dir, timeout, skip_d=False):
    d = json.load(open(ids_path))
    prompt = d["prompt0_ids"]
    comp = d["completion_ids"]
    os.makedirs(out_dir, exist_ok=True)
    n_prompt_appends = (len(prompt) + CHUNK - 1) // CHUNK
    print(json.dumps({"prompt_tokens": len(prompt), "completion_tokens": len(comp),
                      "prompt_appends": n_prompt_appends, "chunk": CHUNK}))

    results = {}
    sessions = ("D", "A", "B", "C") if not skip_d else ("A", "B", "C")
    for tag in sessions:
        path = os.path.join(out_dir, f"{tag}.jsonl")
        with open(path, "w") as fh:
            session, position = None, 0
            if tag == "D":
                # probe: one oversized append (4096 > capacity 512). Record whether
                # the host splits it into a multi-span epoch or refuses it.
                _, _, ok = append(url, model, prompt[:4096], session, position, fh,
                                  "D:oversize-probe", timeout)
                if ok:
                    session, position, _ = append(url, model, prompt[4096:4096 + 8], session,
                                                  position, fh, "D:+8-followup", timeout)
                continue
            # prompt chunks
            for k in range(0, len(prompt), CHUNK):
                session, position, _ = append(url, model, prompt[k:k + CHUNK], session,
                                              position, fh, f"{tag}:prompt{k//CHUNK}", timeout)
            # tail appends per session
            if tag in ("A", "B"):
                session, position, _ = append(url, model, comp, session, position, fh,
                                              f"{tag}:completion", timeout)
            elif tag == "C":
                # prompt0 ends at 33,375 = 32*1024 + 47. +417 -> 33,792 = 33*1024.
                tail = prompt[:417]                       # crosses to the ring boundary
                session, position, _ = append(url, model, tail, session, position, fh,
                                              "C:+417-boundary", timeout)
                session, position, _ = append(url, model, prompt[417:418], session,
                                              position, fh, "C:+1-new-ring-cycle", timeout)
                session, position, _ = append(url, model, prompt[418:418 + 512], session,
                                              position, fh, "C:+512", timeout)
                session, position, _ = append(url, model, prompt[418 + 512:418 + 512 + 511],
                                              session, position, fh, "C:+511-boundary2", timeout)
                session, position, _ = append(url, model, prompt[418 + 512 + 511:419 + 512 + 511],
                                              session, position, fh, "C:+1-new-ring-cycle2", timeout)
        results[tag] = path
    print(json.dumps({"written": results}))
    return 0


def main():
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    mode = sys.argv[1]
    if mode != "run":
        raise SystemExit(f"unknown mode {mode}")
    url, model, ids_path, out_dir = sys.argv[2:6]
    timeout = 600
    skip_d = "--skip-d" in sys.argv
    if "--timeout" in sys.argv:
        timeout = int(sys.argv[sys.argv.index("--timeout") + 1])
    return run(url, model, ids_path, out_dir, timeout, skip_d)


if __name__ == "__main__":
    sys.exit(main())