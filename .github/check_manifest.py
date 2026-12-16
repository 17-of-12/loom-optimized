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
import re
import subprocess
import sys

# sha256sum (coreutils) prefixes a line with a backslash and escapes the name when
# a character in it needs quoting; the escape set has varied between builds (this
# host's 9.1 escapes backslash and newline but writes " raw), so the checker
# accepts both the raw and the backslash-prefixed form and normalizes to the raw
# name. Without that, the 1328 w14b-cov-rebuild quoted-name files split the sets
# (red gate 2026-12-16) and a manifest regenerated on a build that does escape
# would split them again.
_ESCAPED_CHAR = re.compile(r"\\(.)")
_ESCAPE_MAP = {'"': '"', "\\": "\\", "n": "\n"}


def _name_from_line(line, lineno):
    escaped = line.startswith("\\")
    body = line[1:] if escaped else line
    if (len(body) < 66 or body[64] != " " or body[65] not in " *"
            or re.fullmatch(r"[0-9a-f]{64}", body[:64]) is None):
        raise ValueError(f"SHA256SUMS line {lineno} is not '<sha256> <mode> <name>': {line[:72]!r}")
    name = body[66:]
    if escaped:
        name = _ESCAPED_CHAR.sub(lambda m: _ESCAPE_MAP.get(m.group(1), "\\" + m.group(1)), name)
    return name[2:] if name.startswith("./") else name


def tracked():
    """Every tracked path the manifest can and must describe.

    Symlinks are excluded, and for the same reason in both directions:
    `sha256sum` cannot hash a symlink to a directory (eleven `results/LATEST`
    pointers are), and it follows a symlink to a file, so a manifest line for a
    link would either fail to verify or describe the target under the link's
    name. `git ls-files -s` reports mode 120000 for a link; the target is an
    ordinary tracked file hashed under its own name, and the link's content --
    its target string -- is already pinned by the object id. The generator
    (tools/make-manifest.sh) applies the same rule, so coverage and
    verification cannot disagree about the set. Added 2026-12-09 after the
    first publish of 328 commits went red on exactly these 17 entries.

    The listing is NUL-separated (-z): line-based `git ls-files` C-style-quotes
    a path containing a double quote (whole path wrapped in quotes, inner quotes
    backslashed), which never matches the raw name the manifest carries for the
    1328 w14b-cov-rebuild quoted-name files, so those files read as both missing
    and extra on every run (red gate since the w14b files landed, 2026-12-15).
    """
    out = subprocess.run(["git", "ls-files", "-s", "-z"], capture_output=True, text=True, check=True).stdout
    skip = ("SHA256SUMS",)
    files = []
    for entry in out.split("\0"):
        if not entry:
            continue
        meta, _, path = entry.partition("\t")
        if meta.split(" ", 1)[0] == "120000":      # symlink
            continue
        if path in skip or "__pycache__/" in path or path.startswith(".pytest_cache/"):
            continue
        files.append(path)
    return files


def listed():
    names = []
    with open("SHA256SUMS", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            names.append(_name_from_line(line, lineno))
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
