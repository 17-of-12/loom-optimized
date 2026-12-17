#!/usr/bin/env python3
"""W26-B fix of W25-B's `patch_assume.py` (the blocker recorded in
`w25b-c1-contract/REPORT.md §Friction` / `records/…json:compile_parity_summary.blockers`):

  "`patch_assume.py` cannot strip the `@g_row_scale_f16_tiles` fact: the kernel declares
   `%k` (launch signature `%k_arg`) and writes `index.assume %k_arg [...]`, while the
   strip-multiple-of matcher only matches facts written with the *declared* name (`%k`).
   It fails closed … which is the right behaviour but leaves that root's compile blocked
   behind a one-line matcher fix."

Root cause, precisely: the patcher records only the **first** `index.assume` line of each
kernel ("first assume per kernel is the one we patch"), and requires it to bind the first
declared launch parameter. For `@g_row_scale_f16_tiles` the first assume binds `%rows_arg`
(`%rows = index.assume %rows_arg [range(...)]`, which has no `multiple_of`), so
`strip-multiple-of` reproduces the line verbatim and the tool refuses. The fact under
investigation lives on the **second** assume line (`%k = index.assume %k_arg [range(%k_arg,
256, 65536), multiple_of(%k_arg, 256)]`).

Changes in this version (behaviour for existing callers is unchanged):
  * every `index.assume` line of a kernel is collected (`assumes`), not just the first;
  * `--assume-var NAME` selects which assume to patch (default = the first declared launch
    parameter, exactly the old rule); the selected name must be a declared launch parameter;
  * `--mode replace-multiple-of --multiple N` rewrites the multiple instead of deleting it
    (needed to compile the *true* fact for K=1152 alongside the no-fact variant);
  * the byte-parity check (only planned lines may differ) is kept, as is every other
    refusal condition.

Usage:
  patch_assume.py <in.loom> <out.loom> --mode strip-multiple-of --kernel NAME [--kernel ...]
  patch_assume.py <in.loom> <out.loom> --mode replace-multiple-of --multiple 4 --kernel NAME
  patch_assume.py <in.loom> <out.loom> --mode strip-all --kernel NAME [--dry-run]
  patch_assume.py <in.loom> <out.loom> --mode replace-all --facts "range(%k_arg, 1152, 1152), "\
      multiple_of(%k_arg, 1)" --kernel NAME
"""
import argparse
import re
import sys

RE_KERNEL = re.compile(r"^kernel\.def\s+(?:target\(([^)]*)\)\s+)?(?:export\(\"([^\"]*)\"\)\s+)?"
                       r"@([\w.]+)\s*\(([^)]*)\)")
RE_LAUNCHSIGN = re.compile(r"^\}\s*launch\(([^)]*)\)\s*\{")
RE_ASSUME = re.compile(r"^%(\w+)\s*=\s*index\.assume\s+%(\w+)\s+\[([^\]]*)\](\s*:\s*\w+)?")


def kernel_blocks(lines):
    """name -> {def, launch_params, assumes:[(line, bound, src, facts, suffix), ...]}

    `assumes` holds *every* index.assume line in the launch body (W25-B kept only the first).
    """
    out, name, in_launch = {}, None, False
    for i, raw in enumerate(lines):
        s = raw.strip()
        m = RE_KERNEL.match(s)
        if m:
            name, in_launch = m.group(3), False
            out.setdefault(name, {"def": i, "launch_params": [], "assumes": []})
            continue
        if name and not in_launch:
            m = RE_LAUNCHSIGN.match(s)
            if m:
                out[name]["launch_params"] = [
                    p.split(":")[0].strip().lstrip("%") for p in m.group(1).split(",") if p.strip()]
                in_launch = True
            continue
        if name and in_launch:
            if s.startswith("kernel.return") or s == "}":
                name = None
                continue
            m = RE_ASSUME.match(s)
            if m:
                out[name]["assumes"].append((i, m.group(1), m.group(2), m.group(3), m.group(4) or ""))
    return out


def pick_assume(block, var, mode):
    """The assume line to patch.

    `--assume-var NAME` names it explicitly (must be a declared launch parameter).
    Otherwise: the first assume that carries a `multiple_of` fact — for kernels with a
    single assume line (all 8 W25-B twins) this is exactly the line W25-B patched, and for
    `@g_row_scale_f16_tiles`, whose first assume constrains `%rows_arg` and carries only a
    `range`, it is the second line (`%k = index.assume %k_arg [...]`) that W25-B could not
    reach. If no assume carries multiple_of, fall back to the first declared parameter.
    """
    params = block["launch_params"]
    if not params:
        sys.exit("FAIL: kernel has no `} launch(...)` parameter list")
    if var is not None:
        if var not in params:
            sys.exit(f"FAIL: --assume-var {var} is not a declared launch parameter "
                     f"({params}) — refusing")
        for a in block["assumes"]:
            if a[2] == var:                    # a = (line, bound, src, facts, suffix)
                return a
        sys.exit(f"FAIL: no `index.assume %{var}` line in this kernel "
                 f"({[a[2] for a in block['assumes']]}) — refusing")
    for a in block["assumes"]:
        if a[2] in params and re.search(r"\bmultiple_of\b", a[3]):
            return a
    for a in block["assumes"]:
        if a[2] == params[0]:
            return a
    sys.exit(f"FAIL: no `index.assume` line binds a declared launch parameter "
             f"({params}) — refusing")


def edit_fact(facts, var, mode, multiple):
    """Rewrite one fact list. Returns (new_facts_string, [changed fact texts])."""
    keep, changed = [], []
    found = False
    for m in re.finditer(r"\b(multiple_of|range|lt)\(\s*%(\w+)\s*((?:,\s*[^)]*)?)\)", facts):
        kind, v, rest = m.group(1), m.group(2), m.group(3).strip().lstrip(",").strip()
        if kind == "multiple_of" and v == var:
            found = True
            if mode == "strip-multiple-of":
                changed.append(f"multiple_of(%{v}, {rest})")
                continue
            if mode == "replace-multiple-of":
                changed.append(f"multiple_of(%{v}, {rest}) -> multiple_of(%{v}, {multiple})")
                keep.append(f"multiple_of(%{v}, {multiple})")
                continue
        kept = f"{kind}(%{v}{', ' + rest if rest else ''})"
        if mode == "strip-all":
            changed.append(f"{kind}(%{v}{', ' + rest if rest else ''})")
            continue
        keep.append(kept)
    return ", ".join(keep), changed, found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--mode", choices=["strip-multiple-of", "replace-multiple-of", "strip-all",
                                       "replace-all"],
                    default="strip-multiple-of")
    ap.add_argument("--multiple", type=int,
                    help="new multiple_of value (required for --mode replace-multiple-of)")
    ap.add_argument("--facts",
                    help="exact replacement fact list (required for --mode replace-all); "
                         "e.g. 'range(k_arg, 1152, 1152), multiple_of(k_arg, 1)' with a "
                         "leading %% on each name — the exact-value fact is the experiment "
                         "that distinguishes an identical artefact from a backend that "
                         "ignores index.assume")
    ap.add_argument("--kernel", action="append", required=True)
    ap.add_argument("--assume-var", default=None,
                    help="launch parameter whose assume line to patch "
                         "(default: the first assume that carries a multiple_of fact, "
                         "else the first declared launch parameter)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.mode == "replace-multiple-of" and a.multiple is None:
        sys.exit("FAIL: --mode replace-multiple-of needs --multiple N")
    if a.mode == "replace-all" and not a.facts:
        sys.exit("FAIL: --mode replace-all needs --facts '...'")

    text = open(a.inp).read()
    lines = text.split("\n")
    blocks = kernel_blocks(lines)
    if a.mode == "replace-all":
        for f in re.findall(r"[A-Za-z_]+\s*\(", a.facts):
            if not re.match(r"(multiple_of|range|lt|alignment|divisibility)\($", f.replace(" ", "")):
                sys.exit(f"FAIL: unsupported fact '{f.strip()}' in --facts — refusing")
    edits = []
    for name in a.kernel:
        b = blocks.get(name)
        if not b or not b["assumes"]:
            sys.exit(f"FAIL: kernel @{name} not found or has no index.assume line in {a.inp}")
        line, bound, src, facts, suffix = pick_assume(b, a.assume_var, a.mode)
        if a.mode == "strip-all":
            new_facts, changed, _ = "", [facts], True
            newline = f"%{bound} = index.assume %{src}[]{suffix}"
        elif a.mode == "replace-all":
            new_facts, changed = a.facts.strip().strip("[]"), [facts]
            newline = f"%{bound} = index.assume %{src} [{new_facts}]{suffix}"
        else:
            new_facts, changed, found = edit_fact(facts, src, a.mode, a.multiple)
            if not found:
                sys.exit(f"FAIL: @{name} assume on %{src} has no multiple_of fact — refusing")
            if not new_facts:
                sys.exit(f"FAIL: @{name} fact list would be empty after {a.mode} — refusing")
            newline = f"%{bound} = index.assume %{src} [{new_facts}]{suffix}"
        if newline == lines[line].strip():
            sys.exit(f"FAIL: @{name} line {line + 1} unchanged by {a.mode} — refusing")
        edits.append((line, lines[line], newline, name, changed))

    for line, old, new, name, changed in edits:
        print(f"  @{name} line {line + 1}: -{old.strip()[:120]}")
        print(f"  {'':>{len(name) + 2}}  +{new[:120]}   (changed: {', '.join(changed)})")
    if a.dry_run:
        print("dry-run: not written")
        return 0
    out_lines = list(lines)
    for line, _old, new, _name, _c in edits:
        indent = len(lines[line]) - len(lines[line].lstrip())
        out_lines[line] = " " * indent + new
    new_text = "\n".join(out_lines)
    diff = [n for n, (x, y) in enumerate(zip(text.split("\n"), new_text.split("\n")), 1)
            if x != y]
    if len(diff) != len(edits):
        sys.exit(f"FAIL: {len(diff)} lines differ but {len(edits)} edits were planned")
    open(a.out, "w").write(new_text)
    print(f"wrote {a.out}: {len(edits)} line(s) changed, {len(new_text)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
