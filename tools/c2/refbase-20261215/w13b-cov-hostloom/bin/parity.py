#!/usr/bin/env python3
"""parity.py — W13-B: does each patched control program compile like the deployed one?

Reads build/sweep.log (from bin/compile-all.sh) plus the per-root reports in
build/base, build/exact and build/dual and answers, for each variant:

  * exit codes per artifact must match the base;
  * `.bin` artifacts must be byte-identical (the VM module; the hsaco side produces no
    binary because every hsaco compile of a control-program function fails, see below);
  * the diagnostic fingerprint of each artifact must match, where the fingerprint is the
    log/json text with the compiled file's path and all source positions replaced
    (`@SRC@`, `#`) — the patched files shift every line number below the edit, and the
    compile reports embed the source path, so raw bytes are not comparable.

ALLOWED names the artifacts a patch may legitimately change: the two artifacts of
@encode_state, the only function either variant edits. Any other difference fails.

The script also *reports* what changed on the allowed artifacts (error class before vs
after), because "the patched function now fails to compile differently" is a finding in
its own right — see REPORT.md §5.

Exit code 0 = parity holds for every variant.
"""

import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(os.path.dirname(HERE), "build")
SWEEP = os.path.join(BUILD, "sweep.log")
REPORT = os.path.join(BUILD, "parity.txt")

VARIANTS = {
    "base": "/home/user/projects/loom-optimized/tmp/w10a-deploy/control.loom",
    "exact": os.path.join(os.path.dirname(HERE),
                          "casper-deployed.w13b-control-cov-exact.loom"),
    "dual": os.path.join(os.path.dirname(HERE),
                         "casper-deployed.w13b-control-cov-dual.loom"),
}
# artifacts a patch is allowed to change: the edited function's own vm + hsaco reports,
# and the whole-module compiles (they contain the edited function's bytes by definition).
ALLOWED = {"r@encode_state", "h@encode_state", "r@__module__", "h@__module__"}
FORMAT_TAG = {"r": "vm", "h": "hsaco"}


def sha(path: str) -> str | None:
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def norm_text(text: str, src: str) -> str:
    """Strip everything that legitimately differs between two compilations of the same
    program under a different file name: the compiled file's path, every source position
    (`file:line:col`, `"start_line":N`, and the echoed `NNNN | ` source lines)."""
    text = text.replace(src, "@SRC@")
    text = re.sub(r'"filename":\s*"[^"]*"', '"filename":"@SRC@"', text)
    text = re.sub(r"@SRC@:(\d+):(\d+)", "@SRC@:#:#", text)
    text = re.sub(r"@SRC@:(\d+)", "@SRC@:#", text)
    text = re.sub(r'"(start_line|end_line|start_byte|end_byte|line|column)":\s*-?\d+',
                  r'"\1":"#"', text)
    return re.sub(r"^\s*[0-9]+ \| ", "  #| ", text, flags=re.M)


def fingerprint(path: str, src: str) -> str | None:
    """sha256 of the normalised text of a compile report/log (None if absent)."""
    if not os.path.isfile(path):
        return None
    return hashlib.sha256(
        norm_text(open(path, "r", encoding="utf-8", errors="replace").read(),
                  src).encode("utf-8")).hexdigest()


def diagnostics(path: str, src: str) -> list[str]:
    """The error codes a compile report/log actually emitted (normalised)."""
    if not os.path.isfile(path):
        return []
    text = open(path, "r", encoding="utf-8", errors="replace").read()
    return sorted(set(re.findall(r"error \[[A-Z]+/\d+\]", text)))


def status_of(path: str) -> str | None:
    if not os.path.isfile(path):
        return None
    try:
        doc = json.load(open(path, "r", encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return "<unparseable>"
    if isinstance(doc, dict):
        st = doc.get("status")
        if isinstance(st, dict):
            return f"{st.get('code')}/{st.get('name')}"
        return f"keys={sorted(doc.keys())}"
    return f"type={type(doc).__name__}"


def compare(label: str, rows: dict[str, dict[str, str]]) -> tuple[list[str], list[str]]:
    """Compare one variant's artifacts against base. Returns (report lines, offenders)."""
    src = VARIANTS[label]
    lines: list[str] = []
    offenders: list[str] = []
    for art in sorted(a for a in rows if label in rows[a]):
        allowed = art in ALLOWED
        b, v = os.path.join(BUILD, "base"), os.path.join(BUILD, label)
        exit_b, exit_v = rows[art].get("base"), rows[art].get(label)
        bin_b = sha(f"{b}/{art}.bin")
        bin_v = sha(f"{v}/{art}.bin")
        fp_b = fingerprint(f"{b}/{art}.log", VARIANTS["base"])
        fp_v = fingerprint(f"{v}/{art}.log", src)
        js_b = fingerprint(f"{b}/{art}.json", VARIANTS["base"])
        js_v = fingerprint(f"{v}/{art}.json", src)
        bin_eq = (bin_b == bin_v)
        log_eq = (fp_b == fp_v)
        js_eq = (js_b == js_v)
        ok = (exit_b == exit_v) and bin_eq and log_eq and js_eq
        if not ok and not allowed:
            offenders.append(
                f"{label}:{art} exit {exit_b}->{exit_v} bin_eq={bin_eq} "
                f"log_eq={log_eq} json_eq={js_eq}")
        diag_b = ",".join(diagnostics(f"{b}/{art}.log", VARIANTS["base"])) or "-"
        diag_v = ",".join(diagnostics(f"{v}/{art}.log", src)) or "-"
        lines.append(
            f"{label:<6} {art:<26} exit {exit_b}->{exit_v} "
            f"bin {'==' if bin_eq else '!!'} log {'==' if log_eq else '!!'} "
            f"json {'==' if js_eq else '!!'} diag [{diag_b}] -> [{diag_v}]")
    return lines, offenders


def main() -> int:
    if not os.path.isfile(SWEEP):
        sys.stderr.write("parity: run bin/compile-all.sh first (missing build/sweep.log)\n")
        return 2
    rows: dict[str, dict[str, str]] = {}
    for line in open(SWEEP, "r", encoding="utf-8"):
        parts = line.split()
        if len(parts) != 3 or not parts[2].startswith("exit="):
            continue
        label, art, code = parts
        if art[0] not in FORMAT_TAG:
            continue
        rows.setdefault(art, {})[label] = code
    if not rows:
        sys.stderr.write("parity: sweep.log has no compile rows\n")
        return 2

    all_lines: list[str] = []
    offenders: list[str] = []
    for label in ("exact", "dual"):
        lines, bad = compare(label, rows)
        all_lines += lines
        offenders += bad

    head = [
        "W13-B compile parity — every compiled artifact of each variant vs the base",
        f"base  {VARIANTS['base']}",
        f"exact {VARIANTS['exact']}",
        f"dual  {VARIANTS['dual']}",
        f"artifacts in sweep : {len(rows)} "
        f"({sum(1 for a in rows if a[0] == 'r')} vm + {sum(1 for a in rows if a[0] == 'h')} hsaco)",
        f"allowed to differ  : {sorted(ALLOWED)}",
        f"unexpected diffs   : {offenders if offenders else 'none'}",
    ]
    with open(REPORT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(head + all_lines) + "\n")
    print("\n".join(head))
    changed = [l for l in all_lines if ("!!" in l)]
    print(f"artifacts that differ from base ({len(changed)}):")
    for l in changed[:24]:
        print("  " + l)
    if len(changed) > 24:
        print(f"  ... {len(changed) - 24} more (see build/parity.txt)")
    if offenders:
        print(f"PARITY FAIL ({len(offenders)} unexpected differences)")
        return 1
    print("PARITY OK: every artifact outside the allowed set is identical after "
          "path/line normalisation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
