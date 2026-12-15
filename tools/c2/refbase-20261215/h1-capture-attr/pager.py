#!/usr/bin/env python3
"""pager.py <irpf path> <out json> — open a capture and page out its full dispatch-events
dataset into a JSON list of records {id, kernel, start, end, grid, workgroup, queue, agent,
lds, scratch, sgpr, vgpr} (start/end in ns), the format analyze.py consumes.

Writes the open/result payload (capture id, dispatch count, TRUNCATED warning with the
dropped-record count) to evidence/open.json next to the output.
"""
import json
import os
import sys
import time

from mcp_http import Mcp


def main(path, out):
    t0 = time.time()
    m = Mcp()
    info = m.call("capture_open", {"path": os.path.abspath(path)})
    evdir = os.path.join(os.path.dirname(os.path.abspath(out)), "evidence")
    os.makedirs(evdir, exist_ok=True)
    json.dump(info, open(os.path.join(evdir, "open.json"), "w"), indent=1)
    cid, total = info["id"], info["dispatches"]
    rows, offset, pages = [], 0, 0
    while True:
        r = m.call("capture_query", {"captureId": cid, "dataset": "dispatches",
                                     "offset": offset, "limit": 1000})
        batch = r.get("rows", [])
        if not batch:
            break
        rows.extend([{"id": x.get("id"), "kernel": x.get("kernel"), "start": x.get("start"),
                     "end": x.get("end"), "grid": x.get("grid"), "workgroup": x.get("workgroup"),
                     "queue": x.get("queue"), "agent": x.get("agent")} for x in batch])
        nxt = r.get("nextOffset")
        pages += 1
        if pages % 100 == 0:
            print("  page %d  rows %d  (%.0fs)" % (pages, len(rows), time.time() - t0), flush=True)
        if nxt is None or nxt == offset:
            break
        offset = nxt
    json.dump(rows, open(out, "w"), separators=(",", ":"))
    print("capture id=%s declared dispatches=%d paged=%d pages=%d bytes=%d in %.0fs"
          % (cid, total, len(rows), pages, os.path.getsize(out), time.time() - t0), flush=True)
    for w in info.get("warnings", []):
        print("  warning:", w, flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
