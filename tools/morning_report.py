#!/usr/bin/env python3
"""Generated morning report for the Loom optimization campaign.

Reads only records:
  bench/packages.json
  parity state JSON (refreshed with upstream-parity-check.py if missing/old)
  bench/roofline-*.json
  bench/walls.jsonl
  bench/perf_log.jsonl
  TODO_CAMPAIGN.md

Usage:
  python3 tools/morning_report.py
  python3 tools/morning_report.py --selftest
Exit 0 = report printed; 2 = UNKNOWN parity/error.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEAN = Path("/home/user/projects/lean-kernel")


def read_jsonl(path):
    out = []
    p = Path(path)
    if not p.exists():
        return out
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            out.append({"unparsed": line})
    return out


def parse_active_bundles(tracker):
    text = Path(tracker).read_text()
    # active section
    import re
    m = re.search(r"^## Active Work Bundles[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    body = m.group(1) if m else ""
    bundles = []
    starts = [i for i, l in enumerate(body.splitlines()) if l.startswith("### Bundle")]
    lines = body.splitlines()
    for idx, s in enumerate(starts):
        e = starts[idx + 1] if idx + 1 < len(starts) else len(lines)
        block = lines[s:e]
        header = block[0]
        next_task = next((l.strip() for l in block if l.strip().startswith("- [ ]")), None)
        pin = next((l.split("**Pin:**", 1)[1].strip() for l in block if l.startswith("**Pin:**")), None)
        bucket = next((l.split("**Bucket:**", 1)[1].strip() for l in block if l.startswith("**Bucket:**")), None)
        status = "IN PROGRESS" if "IN PROGRESS" in header else "PENDING" if "PENDING" in header else "COMPLETED" if "COMPLETED" in header else "UNKNOWN"
        bundles.append({"header": header, "status": status, "pin": pin, "bucket": bucket, "next": next_task})
    return bundles


def build_report(registry_path, state_path, tracker_path, walls_path, perf_path, roofline_override=None):
    reg = json.loads(Path(registry_path).read_text())
    if not Path(state_path).exists():
        state_path = Path(state_path)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        rc = subprocess.call([
            sys.executable, str(LEAN / "scripts/upstream-parity-check.py"),
            "--registry", str(registry_path), "--json", "--state-file", str(state_path)
        ])
        if rc != 0:
            print(f"UNKNOWN: parity check rc={rc} (state not reliable)")
    try:
        state = json.loads(Path(state_path).read_text())
    except Exception as e:
        print(f"UNKNOWN: parity state unreadable: {e!r}")
        return 2, []
    lines = []
    unknown = False
    lines.append("## PARITY")
    pkg_by_name = {p.get("name"): p for p in reg.get("packages", [])}
    for p in state.get("packages", []):
        st = p.get("status")
        lines.append(f"- {p.get('name')}: {st} local={p.get('local')} latest={p.get('latest')}")
        if st not in ("CURRENT", "OWN"):
            unknown = True
        if p.get("title"):
            lines.append(f"  title: {p.get('title')}")
    skills = state.get("skills", [])
    if skills:
        bad = [s for s in skills if s.get("status") != "CURRENT"]
        lines.append(f"- skills: {'CURRENT' if not bad else 'STALE/DIVERGENT (' + str(len(bad)) + ')'}")
        for s in bad[:10]:
            lines.append(f"  - {s.get('status')} {s.get('path') or s.get('file')}")

    # Roofline/buckets
    lines.append("\n## ROOFLINE / BUCKETS")
    rf_path = roofline_override
    if not rf_path:
        for p in reg.get("packages", []):
            if p.get("roofline"):
                rf_path = (Path(registry_path).parent / p["roofline"]).resolve()
                break
    rf = None
    if rf_path and Path(rf_path).exists():
        try:
            rf = json.loads(Path(rf_path).read_text())
        except Exception as e:
            lines.append(f"- UNKNOWN: roofline unreadable: {e!r}")
    if not rf:
        lines.append(f"- UNKNOWN: roofline missing ({rf_path}); run roofline.py --buckets for the current pin")
        unknown = True
    else:
        rev = rf.get("revision")
        if rev:
            lines.append(f"- revision: {rev}")
        for m in rf.get("metrics", []):
            lines.append(f"- {m.get('metric')}: measured={m.get('measured', 'UNKNOWN')} roof={m.get('roof', m.get('ceiling'))} target={m.get('target')}")
            buckets = m.get("buckets", {})
            if isinstance(buckets, dict):
                items = []
                for name, b in buckets.items():
                    over = b.get("over_budget_ms")
                    if over is None and b.get("floor_ms") is not None and b.get("measured_ms") is not None:
                        over = round(b["measured_ms"] - b["floor_ms"] / 0.9, 3)
                    items.append((over if over is not None else 0, name, b, over))
                for _, name, b, over in sorted(items, key=lambda x: -x[0]):
                    lines.append(f"  - {name}: floor_ms={b.get('floor_ms')} bound={b.get('bound')} over_budget_ms={over}")

    # Walls
    lines.append("\n## WALLS")
    walls = read_jsonl(walls_path)
    if not walls:
        lines.append("- none recorded")
    current_rev = {}
    for p in reg.get("packages", []):
        if p.get("revision"):
            current_rev[p.get("name")] = p["revision"]
    for w in walls:
        name = w.get("package"); rev = str(w.get("revision", ""))
        pin = current_rev.get(name)
        stale = pin and not (pin.startswith(rev) or rev.startswith(pin))
        status = "STALE" if stale else ("AT ROOF" if w.get("reviewed") is True else "PENDING REVIEW")
        lines.append(f"- {w.get('date')} {name}@{rev[:12]} {w.get('row')}/{w.get('bucket')}: {status} kind={w.get('kind')}")

    # Perf log
    lines.append("\n## PERF ROWS")
    rows = read_jsonl(perf_path)
    if not rows:
        lines.append("- none recorded (bench/perf_log.jsonl empty; first canonical perf.py round must create it)")
    for r in rows[-20:]:
        rev = str(r.get("revision", ""))
        name = r.get("package")
        pin = current_rev.get(name)
        stale = pin and not (pin.startswith(rev) or rev.startswith(pin))
        tag = "STALE" if stale else "CURRENT"
        if stale:
            lines.append(f"- STALE MEASUREMENT {name}@{rev[:12]} {r.get('row') or r.get('metric')}={r.get('value')} (pin {pin[:12]})")
        else:
            lines.append(f"- {tag} {name}@{rev[:12]} {r.get('row') or r.get('metric')}={r.get('value')}")

    # Active work
    lines.append("\n## ACTIVE WORK")
    bundles = parse_active_bundles(tracker_path)
    active = [b for b in bundles if b["status"] in ("IN PROGRESS", "PENDING")]
    if not active:
        lines.append("- none")
    next_action = None
    for b in active:
        lines.append(f"- {b['header']} pin={b['pin']} bucket={b['bucket']}")
        if b["next"]:
            lines.append(f"  next: {b['next']}")
            if next_action is None and b["status"] == "IN PROGRESS":
                next_action = b["next"]
    if next_action is None:
        for b in active:
            if b["next"]:
                next_action = b["next"]
                break
    lines.append("\n## NEXT ACTION")
    lines.append(next_action or "none (no active bundle with an unchecked task)")
    return (2 if unknown else 0), lines


def selftest():
    import shutil
    root = ROOT / "tmp" / "morning-report-selftest"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    reg = root / "packages.json"
    reg.write_text(json.dumps({"packages": [
        {"name": "testpkg", "repo": "x/y", "revision": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1",
         "roofline": "roofline-test.json"}]}))
    (root / "roofline-test.json").write_text(json.dumps({
        "revision": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1",
        "metrics": [{"metric": "decode", "roof": 100, "target": 90,
                     "buckets": {"moe": {"floor_ms": 10, "measured_ms": 30, "bound": "bandwidth"}}}]}))
    state = root / "state.json"
    state.write_text(json.dumps({"packages": [{"name": "testpkg", "status": "CURRENT",
        "local": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1", "latest": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1"}], "skills": []}))
    tracker = root / "TODO_CAMPAIGN.md"
    tracker.write_text("""## Active Work Bundles (x)
### Bundle A — test (IN PROGRESS 2026-12-19)
**Pin:** testpkg@0f0e1e17a6775a23f017228aa5f7d59e50ced9f1
**Bucket:** moe — 20 ms
- [ ] A1 do the thing
""")
    walls = root / "walls.jsonl"
    walls.write_text(json.dumps({"date": "2026-12-19", "package": "testpkg",
        "revision": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1", "row": "decode",
        "bucket": "moe", "kind": "at-roof", "reviewed": True}) + "\n" +
        json.dumps({"date": "2026-12-19", "package": "testpkg", "revision": "old",
        "row": "decode", "bucket": "x", "kind": "at-roof", "reviewed": True}) + "\n")
    perf = root / "perf_log.jsonl"
    perf.write_text(json.dumps({"package": "testpkg", "revision": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1", "row": "decode", "value": 80}) + "\n" +
        json.dumps({"package": "testpkg", "revision": "deadbeef", "row": "decode", "value": 70}) + "\n")
    rc, lines = build_report(reg, state, tracker, walls, perf, root / "roofline-test.json")
    text = "\n".join(lines)
    cases = [
        ("rc0", rc == 0),
        ("next action", "A1 do the thing" in text),
        ("stale perf flagged", "STALE MEASUREMENT" in text),
        ("at roof only reviewed current", text.count("AT ROOF") == 1 and "STALE kind=at-roof" in text),
        ("buckets printed", "moe: floor_ms=10" in text),
    ]
    ok = True
    for name, passed in cases:
        print(f"{'PASS' if passed else 'FAIL'} {name}")
        ok = ok and passed
    # unknown parity must return 2
    state.write_text(json.dumps({"packages": [{"name": "testpkg", "status": "UNKNOWN"}], "skills": []}))
    rc2, _ = build_report(reg, state, tracker, walls, perf, root / "roofline-test.json")
    print(f"{'PASS' if rc2 == 2 else 'FAIL'} unknown parity -> 2")
    ok = ok and rc2 == 2
    shutil.rmtree(root)
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=str(ROOT / "bench/packages.json"))
    ap.add_argument("--state-file", default=str(LEAN / "tmp/parity-state.json"))
    ap.add_argument("--tracker", default=str(ROOT / "TODO_CAMPAIGN.md"))
    ap.add_argument("--walls", default=str(ROOT / "bench/walls.jsonl"))
    ap.add_argument("--perf-log", default=str(ROOT / "bench/perf_log.jsonl"))
    ap.add_argument("--roofline", default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    rc, lines = build_report(args.registry, args.state_file, args.tracker, args.walls,
                             args.perf_log, args.roofline)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
