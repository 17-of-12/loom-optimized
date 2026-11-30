#!/usr/bin/env python3
"""Manifest coverage gate.

`sha256sum -c SHA256SUMS` proves the entries that exist are correct. It cannot prove the
manifest covers the tree: a file committed without being staged when the manifest was
generated verifies perfectly and is simply absent. That happened on 2026-11-30 - two
documents were committed after `tools/make-manifest.sh` had run, so the manifest
described 1040 of 1042 files and CI was happy.

This asserts the property that was missing: every tracked file, except the manifest
itself and generated caches, appears exactly once.
"""
import subprocess
import sys


def tracked():
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout
    skip = ("SHA256SUMS",)
    files = []
    for line in out.splitlines():
        if line in skip or "__pycache__/" in line or line.startswith(".pytest_cache/"):
            continue
        files.append(line)
    return files


def listed():
    names = []
    with open("SHA256SUMS", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            _, _, path = line.partition("  ")
            names.append(path[2:] if path.startswith("./") else path)
    return names


def main():
    tr, li = tracked(), listed()
    tr_set, li_set = set(tr), set(li)
    missing = sorted(tr_set - li_set)
    extra = sorted(li_set - tr_set)
    dupes = sorted({p for p in li if li.count(p) > 1})

    if missing:
        print(f"MISSING FROM MANIFEST: {len(missing)} tracked file(s) not listed", file=sys.stderr)
        for p in missing[:20]:
            print(f"  {p}", file=sys.stderr)
    if extra:
        print(f"NOT IN TREE: {len(extra)} manifest entr(ies) name no tracked file", file=sys.stderr)
        for p in extra[:20]:
            print(f"  {p}", file=sys.stderr)
    if dupes:
        print(f"DUPLICATED: {len(dupes)} path(s) listed more than once", file=sys.stderr)
        for p in dupes[:10]:
            print(f"  {p}", file=sys.stderr)
    if missing or extra or dupes:
        print("manifest coverage: FAILED (regenerate with tools/make-manifest.sh after staging)",
              file=sys.stderr)
        return 1
    print(f"manifest coverage: {len(tr)} tracked files, all listed exactly once")
    return 0


if __name__ == "__main__":
    sys.exit(main())
