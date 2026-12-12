#!/usr/bin/env python3
"""unknowns_check.py — §7 of the wall-time model is an assertion, not folklore.

docs/WALL-TIME-MODEL-20261211.md §7 lists what the model does not explain. A stale unknowns
list is how a model becomes folklore: an item that the tree has since resolved (or that the
tree has moved past) keeps being quoted as open. This script asserts every unknowns item (1-9 of the model doc's revised list) against
the anchors in records/unknowns-anchors-20261211.json:

  * "contains"      — the cited file still carries the cited text;
  * "recompute"     — the cited JSON field still equals the cited value;
  * "campaign_subset" — every tools/c2 directory referencing the pattern is in the allowed
                        set; a NEW directory re-checks the item by name (fail-closed);
  * completeness    — outcomes that postdate §7/§8 and the model doc must absorb: the C1
                        window (DEPLOY-FAILED, arm B wedged the iGPU) and, from 2026-12-12, the
                        SWA1P window (rank-1 prediction REFUTED at its pre-registered shape,
                        F1 + F3 fired, -0.27%). A missing Status-section absorption is stale.

    python3 unknowns_check.py          # assert all items + completeness
Exit codes: 0 all accurate; 2 a named item is stale or an anchor is missing.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
RECORD = HERE / "records" / "unknowns-anchors-20261211.json"


def fail(msg: str) -> None:
    print(f"unknowns_check: {msg}", file=sys.stderr)
    raise SystemExit(2)


def resolve(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else ROOT / path


def get_field(obj, field: str):
    cur = obj
    for part in field.split("."):
        if part.isdigit():
            cur = cur[int(part)]
        else:
            if not isinstance(cur, dict) or part not in cur:
                return None, part
            cur = cur[part]
    return cur, None


def main() -> int:
    data = json.loads(RECORD.read_text())
    stale = []
    for item in data["items"]:
        iid, claim = item["id"], item["claim"]
        problems = []
        for a in item["anchors"]:
            kind = a["kind"]
            if kind == "contains":
                p = resolve(a["path"])
                if not p.exists():
                    problems.append(f"anchor file missing: {a['path']}")
                elif a["text"] not in p.read_text():
                    problems.append(f"anchor text gone: {a['path']} :: {a['text']!r}")
            elif kind == "recompute":
                p = resolve(a["path"])
                if not p.exists():
                    problems.append(f"anchor file missing: {a['path']}")
                    continue
                val, missing = get_field(json.loads(p.read_text()), a["field"])
                if missing is not None:
                    problems.append(f"anchor field gone: {a['path']} :: {a['field']} (at {missing!r})")
                elif val != a["equals"]:
                    problems.append(f"anchor value moved: {a['path']} :: {a['field']} = {val!r} != {a['equals']!r}")
            elif kind == "campaign_subset":
                out = subprocess.run(
                    ["grep", "-rl", a["pattern"], str(ROOT / "tools/c2")],
                    capture_output=True, text=True, timeout=60)
                if out.returncode not in (0, 1):
                    problems.append(f"grep failed for {a['pattern']!r}: {out.stderr.strip()}")
                dirs = set()
                for line in out.stdout.splitlines():
                    rel = line[len(str(ROOT)) + 1:]
                    dirs.add("/".join(rel.split("/")[:3]))
                extra = dirs - set(a["allowed_dirs"])
                if extra:
                    problems.append(
                        f"new campaign directory referencing {a['pattern']!r}: {sorted(extra)} "
                        f"— re-check this item by name ({a.get('note', '')})")
            else:
                problems.append(f"unknown anchor kind {kind!r} in item {iid}")
        if problems:
            stale.append((iid, claim, problems))
            print(f"item {iid}: STALE — {claim}")
            for pr in problems:
                print(f"   {pr}")
        else:
            print(f"item {iid}: accurate — {claim}")

    # completeness leg: outcomes that postdate §7/§8 and the model doc must absorb.
    doc = resolve("docs/WALL-TIME-MODEL-20261211.md").read_text()
    for name, comp in data["completeness"].items():
        if name == "note":
            continue
        p = resolve(comp["path"])
        if not p.exists():
            fail(f"completeness[{name}]: outcome record missing at {comp['path']}")
        text = p.read_text()
        for must in comp["must_contain"]:
            if must not in text:
                fail(f"completeness[{name}]: outcome record no longer carries {must!r} "
                     f"— the outcome moved; re-read it")
        missing = [m for m in comp["model_doc_must_then_contain"] if m not in doc]
        if missing:
            stale.append((f"completeness[{name}]",
                          f"{name} outcome absorbed into the model doc",
                          [f"model doc lacks {m!r}" for m in missing]))
            print(f"completeness[{name}]: STALE — the outcome is recorded but the model doc "
                  f"lacks {missing}")
        else:
            print(f"completeness[{name}]: accurate — the model doc's Status section absorbs "
                  f"the {name} outcome")

    if stale:
        print(f"\n{len(stale)} item(s) stale; revise the list before the next lane quotes it.")
        return 2
    print("\nall unknowns items accurate against the tree; completeness legs green.")
    return 0


if __name__ == "__main__":
    sys.exit(main())