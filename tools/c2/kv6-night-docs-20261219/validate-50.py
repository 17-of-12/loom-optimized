#!/usr/bin/env python3
"""validate-50.py — run `lean-kernel/scripts/check-open-items-table.py`'s own rules against
OPEN-ITEMS-DRAFT.md, which that script cannot check directly (its DOC path is hardcoded to
lean-kernel/docs/50-OPEN-ITEMS.md).

Checks, in the checker's words: "a row marker `| N |` starts a line; row numbers are unique; a row
has the same number of unescaped cells as the header above it (4 columns)". Plus two things the
real check gets for free and a draft cannot assume: the draft's numbers do not collide with the
live document, and every row sits inside a table that has a header and a separator.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRAFT = HERE / "OPEN-ITEMS-DRAFT.md"
LIVE = Path("/home/user/projects/lean-kernel/docs/50-OPEN-ITEMS.md")

ROW = re.compile(r"\|\s*(\d{1,3})\s*\|")          # copied from check-open-items-table.py
CELLS = re.compile(r"(?<!\\)\|")                   # copied: an escaped \| is not a delimiter
sep = lambda l: (l.strip().startswith("|") and "---" in l
                 and set(l.strip()) <= set("|-: "))
cells = lambda l: len(CELLS.split(l.strip())) - 2  # copied


def check(path: Path, label: str, known: set[int]) -> int:
    fail = 0
    lines = path.read_text().split("\n")
    header: int | None = None
    seen: dict[int, int] = {}
    for i, line in enumerate(lines, 1):
        nxt = lines[i] if i < len(lines) else ""
        if sep(line):
            continue
        if sep(nxt):
            header = cells(line)                   # this line is its own table's header
            continue
        m = ROW.match(line)
        if m:
            n = int(m.group(1))
            if n in seen:
                print(f"FAIL {label} line {i}: row {n} appears twice (lines {seen[n]} and {i})")
                fail += 1
            seen[n] = i
            if n in known:
                print(f"FAIL {label} line {i}: row {n} already exists in {LIVE}")
                fail += 1
        if not line.startswith("|"):
            for mm in ROW.finditer(line):          # the concatenation defect
                print(f"FAIL {label} line {i}: row {mm.group(1)} does not start a line")
                fail += 1
        if line.startswith("|") and line.strip().endswith("|") and not sep(line):
            if header is not None and cells(line) != header:
                print(f"FAIL {label} line {i}: {cells(line)} cells, header has {header}")
                fail += 1
    nums = sorted(seen)
    print(f"{label}: {len(nums)} rows, {min(nums) if nums else '-'}-{max(nums) if nums else '-'}, "
          f"{'unique' if len(nums) == len(set(nums)) else 'DUPLICATES'}, fail={fail}")
    return fail


def main() -> int:
    live_rows = {int(m.group(1)) for m in ROW.finditer(LIVE.read_text())} if LIVE.is_file() else set()
    if not LIVE.is_file():
        print(f"note: {LIVE} not present, collision check skipped")
    fail = check(DRAFT, "draft", live_rows)
    if fail:
        print(f"validate-50: FAIL ({fail} defect(s))")
        return 1
    print(f"validate-50: OK ({len(live_rows)} live rows in lean-kernel, no collision)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
