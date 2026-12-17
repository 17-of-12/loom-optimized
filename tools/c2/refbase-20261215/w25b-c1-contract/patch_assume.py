#!/usr/bin/env python3
"""W25-B fix option (a): the fail-closed program patcher for the flash2 assume contract.

Edits ONLY the `index.assume` fact lists of the kernels named on the command line, so a
variant can be compiled and compared against the deployed program:

  --mode strip-multiple-of   keep the range fact, drop `multiple_of(%x, N)`
  --mode strip-all           drop the whole fact list (replace by nothing)

Fail-closed rules (it refuses rather than guessing):
  * the file must contain a `kernel.def ... @name(` line for every requested kernel;
  * the assume line must be the first `index.assume` line inside that kernel's body and
    must bind the launch parameter that the kernel's `} launch(...)` header declares;
  * the rewritten line must differ from the original in the fact list only;
  * every other line of the file is byte-identical to the input (checked).

Usage:
  patch_assume.py <in.loom> <out.loom> --mode strip-multiple-of \
      --kernel g_ink_attention_flash2_ts2 [--kernel ...] [--dry-run]
"""
import argparse
import re
import sys

RE_KERNEL = re.compile(r"^kernel\.def\s+(?:target\(([^)]*)\)\s+)?(?:export\(\"([^\"]*)\"\)\s+)?"
                       r"@([\w.]+)\s*\(([^)]*)\)")
RE_LAUNCHSIGN = re.compile(r"^\}\s*launch\(([^)]*)\)\s*\{")
RE_ASSUME = re.compile(r"^%(\w+)\s*=\s*index\.assume\s+%(\w+)\s+\[([^\]]*)\](\s*:\s*\w+)?")


def kernel_blocks(lines):
    """name -> {def_line, launch_param, assume_line, assume_idx_in_line}"""
    out = {}
    name = None
    in_launch = False
    for i, raw in enumerate(lines):
        s = raw.strip()
        m = RE_KERNEL.match(s)
        if m:
            name, in_launch = m.group(3), False
            out.setdefault(name, {"def": i})
            continue
        if name and not in_launch:
            m = RE_LAUNCHSIGN.match(s)
            if m:
                params = [p.split(":")[0].strip().lstrip("%") for p in m.group(1).split(",") if p.strip()]
                out[name]["launch_param"] = params[0] if params else None
                in_launch = True
            continue
        if name and in_launch and "index.assume" in s:
            m = RE_ASSUME.match(s)
            if m:
                out[name].setdefault("assume", (i, m.group(1), m.group(2), m.group(3),
                                                m.group(4) or ""))
                name = None            # first assume per kernel is the one we patch
    return out


def strip_multiple_of(facts, var):
    """'[range(%t,16,8192), multiple_of(%t,16)]' -> 'range(%t, 16, 8192)'"""
    keep = []
    dropped = []
    for m in re.finditer(r"\b(multiple_of|range|lt)\(\s*%(\w+)\s*((?:,\s*[^)]*)?)\)", facts):
        kind, v, rest = m.group(1), m.group(2), m.group(3).strip().lstrip(",").strip()
        if kind == "multiple_of" and v == var:
            dropped.append(f"multiple_of(%{v}, {rest})")
            continue
        kept = f"{kind}(%{v}{', ' + rest if rest else ''})"
        keep.append(kept)
    return ", ".join(keep), dropped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--mode", choices=["strip-multiple-of", "strip-all"], default="strip-multiple-of")
    ap.add_argument("--kernel", action="append", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    text = open(a.inp).read()
    lines = text.split("\n")
    blocks = kernel_blocks(lines)
    edits = []
    for name in a.kernel:
        b = blocks.get(name)
        if not b or "assume" not in b:
            sys.exit(f"FAIL: kernel @{name} not found or has no index.assume line in {a.inp}")
        i, bound, src, facts, suffix = b["assume"]
        if b.get("launch_param") != src:
            sys.exit(f"FAIL: @{name} assume reads %{src} but launch header declares "
                     f"%{b.get('launch_param')} — refusing")
        if a.mode == "strip-all":
            new_facts, dropped = "", [facts]
            newline = f"%{bound} = index.assume %{src}[]{suffix}"
        else:
            new_facts, dropped = strip_multiple_of(facts, src)
            if not new_facts:
                sys.exit(f"FAIL: @{name} has no range/lt fact left after stripping "
                         f"{dropped} — refusing (empty fact list)")
            newline = f"%{bound} = index.assume %{src} [{new_facts}]{suffix}"
        if newline == lines[i].strip():
            sys.exit(f"FAIL: @{name} line {i + 1} unchanged by {a.mode} — refusing")
        edits.append((i, lines[i], newline, name, dropped))

    for i, old, new, name, dropped in edits:
        print(f"  @{name} line {i + 1}: -{old.strip()[:110]}")
        print(f"  {'':>{len(name) + 2}}  +{new[:110]}   (dropped: {', '.join(dropped)})")
    if a.dry_run:
        print("dry-run: not written")
        return 0
    out_lines = list(lines)
    for i, _old, new, _name, _d in edits:
        out_lines[i] = (" " * (len(lines[i]) - len(lines[i].lstrip()))) + new
    new_text = "\n".join(out_lines)
    # byte-parity check: only the edited lines may differ
    diff = [n for n, (x, y) in enumerate(zip(text.split("\n"), new_text.split("\n")), 1)
            if x != y]
    if len(diff) != len(edits):
        sys.exit(f"FAIL: {len(diff)} lines differ but {len(edits)} edits were planned")
    open(a.out, "w").write(new_text)
    print(f"wrote {a.out}: {len(edits)} line(s) changed, {len(new_text)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
