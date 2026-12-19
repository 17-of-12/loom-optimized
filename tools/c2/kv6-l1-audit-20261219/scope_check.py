#!/usr/bin/env python3
"""Prove that audit.py + sanity.py write nothing outside this campaign directory.

Snapshots (relpath, size, mtime_ns) of every file under tools/c2 except this
campaign, runs both scripts, snapshots again, and records the diff. A non-empty
diff means something outside the campaign moved while the audit ran (concurrent
lanes on this shared tree also move files -- the diff names them).

Usage: python3 scope_check.py [--json records/scope-check.json]
"""
import argparse
import json
import os
import subprocess
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))
SKIP = "kv6-l1-audit-20261219"


def snap():
    out = {}
    for d, dirs, files in os.walk(C2):
        if os.path.relpath(d, C2).startswith(SKIP):
            continue
        for f in files:
            p = os.path.join(d, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out[os.path.relpath(p, C2)] = [st.st_size, st.st_mtime_ns]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(HERE, "records/scope-check.json"))
    a = ap.parse_args()
    before = snap()
    runs = []
    for script in ("audit.py", "sanity.py"):
        p = subprocess.run([sys.executable, os.path.join(HERE, script)],
                           capture_output=True, text=True, timeout=3600)
        runs.append({"script": script, "rc": p.returncode})
    after = snap()
    changed = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    res = {"campaign": "kv6-l1-audit-20261219",
           "checked_root": "tools/c2 (this campaign excluded)",
           "n_files_before": len(before), "n_files_after": len(after),
           "runs": runs,
           "changed": changed, "added": added, "removed": removed,
           "n_outside_writes": len(changed) + len(added) + len(removed),
           "verdict": "NO_WRITES_OUTSIDE_CAMPAIGN" if not (changed or added or removed)
           else "OUTSIDE_WRITES_DETECTED"}
    with open(a.json, "w") as f:
        json.dump(res, f, indent=1)
        f.write("\n")
    print(json.dumps({k: res[k] for k in ("n_files_before", "n_files_after",
                                          "n_outside_writes", "verdict")}, indent=1))
    if changed:
        print("changed:", changed[:10])
    return 0 if res["verdict"].startswith("NO_WRITES") else 1


if __name__ == "__main__":
    sys.exit(main())