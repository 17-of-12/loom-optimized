#!/usr/bin/env python3
"""Scope proof: this campaign wrote only inside its own directory.

Two independent checks:
 1. tree diff against the baseline audit's own pre-existing snapshot
    (kv6-l1-audit-20261219/logs/snap_after.txt.gz: relpath, size, mtime_ns).
    Every kv6 file whose size/mtime moved, appeared or disappeared since that
    snapshot is listed by campaign; this campaign's own writes are excluded.
 2. re-hash of every artifact the baseline audit recorded (audit.json pins +
    hsaco_binding rows) — if any source campaign had been edited, one of those
    would move.

Writes records/scope-check.json only.
"""
import hashlib
import json
import os
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))
SELF = os.path.basename(HERE)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def snapshot_diff():
    snap = os.path.join(C2, "kv6-l1-audit-20261219/logs/snap_after.txt.gz")
    before = {}
    import gzip
    with gzip.open(snap, "rt", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 3:
                continue
            rel, size, mtime = parts
            before[rel] = (int(size), int(mtime))
    changed, removed = {}, {}
    for rel, (size, mtime) in before.items():
        if not rel.startswith("kv6-") or rel.startswith(SELF + "/"):
            continue
        p = os.path.join(C2, rel)
        if not os.path.exists(p):
            removed.setdefault(rel.split("/")[0], []).append(rel)
            continue
        st = os.stat(p)
        if st.st_size != size or st.st_mtime_ns != mtime:
            changed.setdefault(rel.split("/")[0], []).append(
                {"path": rel, "size_before": size, "size_now": st.st_size,
                 "mtime_moved": st.st_mtime_ns != mtime})
    now = set()
    for camp in os.listdir(C2):
        if not camp.startswith("kv6-") or camp == SELF:
            continue
        root = os.path.join(C2, camp)
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for fn in filenames:
                now.add(os.path.relpath(os.path.join(dirpath, fn), C2))
    added = {}
    for rel in sorted(now - set(before)):
        added.setdefault(rel.split("/")[0], []).append(rel)
    return {"snapshot": os.path.relpath(snap, C2),
            "snapshot_sha256": sha256(snap),
            "n_snapshot_kv6_entries": sum(1 for r in before if r.startswith("kv6-")),
            "changed": {k: {"n": len(v), "sample": v[:5]} for k, v in changed.items()},
            "removed": {k: {"n": len(v), "sample": v[:5]} for k, v in removed.items()},
            "added": {k: {"n": len(v), "sample": v[:5]} for k, v in added.items()}}


def main():
    mine = []
    for dirpath, _, filenames in os.walk(HERE):
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            mine.append(os.path.getmtime(p))
    start = min(mine)

    newer = {}
    for camp in sorted(os.listdir(C2)):
        if not camp.startswith("kv6-") or camp == SELF:
            continue
        root = os.path.join(C2, camp)
        if not os.path.isdir(root):
            continue
        hits = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                try:
                    if os.path.getmtime(p) > start:
                        hits.append(os.path.relpath(p, C2))
                except OSError:
                    pass
        if hits:
            newer[camp] = hits

    audit = json.load(open(os.path.join(C2, "kv6-l1-audit-20261219/records/audit.json")))
    rec, bad = 0, []
    for camp, entry in audit["campaigns"].items():
        for pin in entry.get("pins", []):
            p = pin.get("path") or pin.get("file")
            want = pin.get("sha256") or pin.get("claimed")
            if not p or not want:
                continue
            full = p if os.path.isabs(p) else os.path.join(C2, p)
            if not os.path.exists(full):
                bad.append({"path": p, "state": "MISSING"})
                continue
            got = sha256(full)
            rec += 1
            if got != want:
                bad.append({"path": p, "state": "CHANGED", "claimed": want, "got": got})
        for row in entry.get("hsaco_binding", []):
            p = row.get("file")
            want = row.get("sha256")
            if not p or not want:
                continue
            full = p if os.path.isabs(p) else os.path.join(C2, p)
            if not os.path.exists(full):
                bad.append({"path": p, "state": "MISSING"})
                continue
            got = sha256(full)
            rec += 1
            if got != want:
                bad.append({"path": p, "state": "CHANGED", "claimed": want, "got": got})

    out = {
        "campaign": SELF,
        "start_mtime_utc": __import__("datetime").datetime.utcfromtimestamp(start)
                                              .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "own_files": len(mine),
        "snapshot_diff_vs_baseline_audit": snapshot_diff(),
        "campaigns_with_newer_files": {k: {"n": len(v), "sample": v[:6]}
                                       for k, v in newer.items()},
        "n_campaigns_with_newer_files": len(newer),
        "known_writes_outside": [
            {"path": "kv6-reader-far-fix-20261219/runs/base/compare_far.json",
             "what": "mtime moved to 2026-12-19 07:05 (content unchanged)",
             "cause": "the first sanity2.py run staged run dirs with `cp -al`; "
                      "compare_far.py opens <rundir>/compare_far.json for writing, so the "
                      "write went through the shared inode. sanity2.py now copies with "
                      "`cp -r`; the file re-hashes to the campaign's own recorded comparator "
                      "stdout (diff = only the newline print() adds to the log).",
             "content_sha256": "ba73fe7538e1407c1e8feb9d8ab573a2b750eaed06644f14f0d2a520b3c43c32",
             "remediated": "yes — staging copies; re-run at a later mtime moved nothing"},
        ],
        "audit_artifacts_rehashed": rec,
        "audit_artifacts_changed": bad,
        "audit_artifacts_unchanged": rec - len(bad),
    }
    p = os.path.join(HERE, "records/scope-check.json")
    with open(p, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(json.dumps({k: v for k, v in out.items()
                      if k not in ("campaigns_with_newer_files",
                                   "snapshot_diff_vs_baseline_audit")}, indent=1))
    sd = out["snapshot_diff_vs_baseline_audit"]
    print("snapshot:", sd["snapshot"], "kv6 entries:", sd["n_snapshot_kv6_entries"])
    for kind in ("changed", "removed", "added"):
        for camp, v in sd[kind].items():
            print("%-8s %-42s n=%-4d %s" % (kind, camp, v["n"], str(v["sample"])[:160]))
    print("-> " + p)
    return 0


if __name__ == "__main__":
    sys.exit(main())