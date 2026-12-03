#!/usr/bin/env python3
"""snap192k.py <url> <out-dir> <tag> — pre-stop observation snapshot for one arm.

loom-serve keeps pool state only while the process is alive, and the IREE dispatch dump in the
serve log is written at exit, so /v1/status + /metrics must be read before the arm's server is
stopped (runarmN.sh never did this — it kills first). Writes status-<tag>.json,
metrics-<tag>.txt and snapshot-<tag>.json, prints one summary line.

The pool numbers come from /v1/status -> server.resources.pools[0].memory (the same path
loom-pool-guard.py uses); prefix_cache_endpoints / pool_resident only exist on /metrics
(docs/PREFIX-CACHE-1151-MEASURE.md:51).
"""
import json
import os
import re
import sys
import urllib.request

URL, OUT, TAG = sys.argv[1], sys.argv[2], sys.argv[3]


def get(path):
    with urllib.request.urlopen(urllib.request.Request(URL + path), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def metric(text, field):
    m = re.search(r'^loom_serve_model_observation\{[^}]*field="%s"[^\s]*\s+(\S+)' % re.escape(field),
                  text, re.M)
    return float(m.group(1)) if m else None


def active_requests(text):
    m = re.search(r"^loom_serve_model_active_requests\S*\s+(\S+)", text, re.M)
    return float(m.group(1)) if m else None


def main():
    status_raw = get("/v1/status")
    metrics_raw = get("/metrics")
    with open(os.path.join(OUT, "status-%s.json" % TAG), "w") as fh:
        fh.write(status_raw)
    with open(os.path.join(OUT, "metrics-%s.txt" % TAG), "w") as fh:
        fh.write(metrics_raw)
    doc = json.loads(status_raw)
    entry = (doc.get("data") or [{}])[0]
    pools = (((doc.get("server") or {}).get("resources") or {}).get("pools")) or []
    pool = pools[0].get("memory", {}) if pools else {}
    retained = pool.get("retained", {})
    snap = {
        "tag": TAG,
        "url": URL,
        "model": entry.get("id"),
        "context_length": entry.get("context_length"),
        "registration": (entry.get("loom") or {}).get("registration"),
        "pool_backing": pool.get("backing"),
        "pool_limit_bytes": retained.get("limit_bytes"),
        "pool_reserved_bytes": retained.get("reserved_bytes"),
        "pool_committed_bytes": retained.get("committed_bytes"),
        "pool_cached_bytes": retained.get("cached_bytes"),
        "pool_peak_bytes": retained.get("peak_bytes"),
        "pool_abandoned_bytes": retained.get("abandoned_bytes"),
        "pool_released_bytes": retained.get("released_bytes"),
        "pool_pending_bytes": retained.get("pending_bytes"),
        "pool_storage": pool.get("storage"),
        "pool_workspace": pool.get("workspace"),
        "metrics": {f: metric(metrics_raw, f) for f in
                    ("prefix_cache_endpoints", "pool_resident", "session_capacity",
                     "pool_capacity", "session_cache_endpoints", "elastic_state_committed_bytes",
                     "elastic_state_reserved_bytes", "prefill_rows", "decode_rows",
                     "backpressured_rows")},
        "active_requests": active_requests(metrics_raw),
    }
    with open(os.path.join(OUT, "snapshot-%s.json" % TAG), "w") as fh:
        json.dump(snap, fh, indent=1, sort_keys=True)
    print("SNAP %s reg=%s pool committed=%.3fGiB cached=%.3fGiB peak=%.3fGiB (limit=%.2fGiB) "
          "prefix_cache_endpoints=%s pool_resident=%s"
          % (TAG, snap["registration"],
             (snap["pool_committed_bytes"] or 0) / 2**30,
             (snap["pool_cached_bytes"] or 0) / 2**30,
             (snap["pool_peak_bytes"] or 0) / 2**30,
             (snap["pool_limit_bytes"] or 0) / 2**30,
             snap["metrics"].get("prefix_cache_endpoints"),
             snap["metrics"].get("pool_resident")))


if __name__ == "__main__":
    main()
