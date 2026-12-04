#!/usr/bin/env python3
"""Arm E (`apu-prefill-port-20261203`) — the one-line-per-kernel control experiment:
remove `target(@rdna3)` from our four `flash2` `kernel.def` lines and see what
loom-compile 0.3.0 / gfx1151 does.

Why this is a separate arm and not part of arm D:
  `../apu-prefill-gemm-20261203` §2 ranks the `@rdna3` pin second among the three
  differences and notes it is the *reason* the other two are available to us at all —
  every one of our four flash2 kernels is a `target(@rdna3)` specialization while the
  reference's five are plain `kernel.def`s, and the one kernel both programs declare
  generically (`g_attention_fallback_list`) compiles byte-identical from both sources.
  Arm D changes the body (and takes the reference's generic declaration with it); arm E
  changes ONLY the declaration, so D-vs-E separates "body" from "target profile".

Sites patched (from `work/known.json:arm_a_target_by_export`, the four names whose
`kernel.def` carries `target(@rdna3)` and which the reference also declares):

    kernel.def target(@rdna3) export("g_ink_attention_flash2_ts2")          -> generic
    kernel.def target(@rdna3) export("g_ink_attention_flash2_swa")           -> generic
    kernel.def target(@rdna3) export("g_ink_attention_flash2_partial")       -> generic
    kernel.def target(@rdna3) export("g_ink_attention_flash2_partial_swa")   -> generic

`kernel.def target(@rdna4) export("..._rdna4")` twins and every `template.def<...>`
line are left exactly as they are — the arm isolates one attribute, not the file.

The set of kernels and the replacement attribute are options, so one arm can be built
per kernel (`e_ts2.llm`, `e_swa.llm`, ...) or for the whole family at once
(`e_generic.llm`, the build the table measures):

    --kernel CSV   export names to patch (default: every name in
                   known.json:arm_a_target_by_export, i.e. the four flash2 kernels)
    --target NAME  what the declaration becomes: `generic` (default) drops the
                   `target(@rdna3)` attribute; `rdna4` swaps it for `target(@rdna4)`.

Usage:
    patch_arm_e.py SRC.loom DST.loom [--kernel CSV] [--target generic|rdna4]
                     [--expect-sha256 SHA] [--dry-run]

Fails closed (exit 2, writes nothing) unless SRC's sha matches --expect-sha256 when
given, every requested export is declared in known.json with the recorded target (a
hand-edited source is caught, not silently re-derived), the current attribute is
`target(@rdna3)`, and no other line changes.
"""
import argparse
import hashlib
import json
import os
import re
import sys

FAMILY_RE = re.compile(r'^kernel\.def (target\((@[A-Za-z0-9_]+)\) )?export\("([^"]+)"\)')
# The four `kernel.def target(@rdna3)` flash2 kernels of arm A.  known.json is the
# authoritative list (see work/known.json:arm_a_target_by_export); this tuple is the
# fallback when known.json is absent, and is *not* used to re-derive a source's targets.
FAMILY = ("g_ink_attention_flash2_ts2", "g_ink_attention_flash2_swa",
          "g_ink_attention_flash2_partial", "g_ink_attention_flash2_partial_swa")
TARGETS = ("generic", "rdna4")            # what `target(@rdna3)` becomes
ORIGIN = "@rdna3"                          # the attribute arm A carries


def refuse(msg):
    print(f"REFUSING: {msg}", file=sys.stderr)
    return 2


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_def_line(line, target):
    """Rewrite a `kernel.def target(@rdna3) export("X") ...` line for `target`."""
    if target == "generic":
        return re.sub(r"^kernel\.def target\(%s\) " % ORIGIN, "kernel.def ", line)
    return re.sub(r"^kernel\.def target\(%s\) " % ORIGIN,
                  f"kernel.def target(@{target}) ", line)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--kernel", default=None,
                    help="csv of export names (default: every kernel.def in known.json)")
    ap.add_argument("--target", default="generic", choices=TARGETS,
                    help="what target(@rdna3) becomes (default: generic = attribute gone)")
    ap.add_argument("--expect-sha256", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.isfile(args.src):
        return refuse(f"no such file: {args.src}")
    src_sha = sha256(args.src)
    if args.expect_sha256 and src_sha != args.expect_sha256:
        return refuse(f"{args.src} sha256 {src_sha} != expected {args.expect_sha256}")

    lines = open(args.src, "r", errors="strict").read().split("\n")
    found = {}
    for n, line in enumerate(lines):
        m = FAMILY_RE.match(line)
        if m:
            found.setdefault(m.group(3), []).append((n + 1, m.group(2) or "(generic)"))

    here = os.path.dirname(os.path.abspath(__file__))
    known_path = os.path.join(here, "known.json")
    declared = json.load(open(known_path))["arm_a_target_by_export"] \
        if os.path.isfile(known_path) else None

    if args.kernel:
        requested = [k.strip() for k in args.kernel.split(",") if k.strip()]
    elif declared is not None:
        requested = sorted(declared)
    else:
        requested = list(FAMILY)
    unknown = [k for k in requested if declared is not None and k not in declared]
    if unknown:
        return refuse(f"--kernel names not in known.json: {unknown} "
                      f"(known: {sorted(declared)})")
    if not requested:
        return refuse("--kernel parsed to nothing")
    if declared is None and sorted(requested) != sorted(FAMILY):
        return refuse(f"no known.json to validate {requested} against")

    edits = []
    for name in requested:
        hits = found.get(name, [])
        if declared is not None:
            want = declared.get(name)
            got = [t for _, t in hits]
            if got != [want]:
                return refuse(f"{name}: known.json says target {want}, the source has "
                              f"{got} at line(s) {[l for l, _ in hits]}")
        if len(hits) != 1:
            return refuse(f"{name}: {len(hits)} kernel.def lines, expected 1")
        ln, tgt = hits[0]
        if tgt != ORIGIN:
            return refuse(f"{name}: line {ln} is `{tgt}`, not target({ORIGIN}) — nothing "
                          f"to strip (already patched?)")
        edits.append((ln, name))

    out = list(lines)
    for ln, name in edits:
        out[ln - 1] = new_def_line(out[ln - 1], args.target)

    # everything except the edited lines must be untouched
    diff = [n for n in range(len(lines)) if lines[n] != out[n]]
    if sorted(n + 1 for n in diff) != sorted(ln for ln, _ in edits):
        return refuse(f"lines {[n + 1 for n in diff]} would change, expected only "
                      f"{[ln for ln, _ in edits]}")

    text = "\n".join(out)
    if not args.dry_run:
        with open(args.dst, "w") as fh:
            fh.write(text)
    print(f"# src {args.src}  sha256 {src_sha}  ({len(lines)} lines)  "
          f"--target {args.target}  kernels {','.join(requested)}")
    for ln, name in edits:
        print(f"  L{ln}: {lines[ln - 1][:78]} -> {out[ln - 1][:78]}")
    if args.dry_run:
        print(f"# {args.dst}  (dry run, not written)")
    else:
        print(f"# {args.dst}  sha256 {sha256(args.dst)}  ({len(out)} lines, "
              f"{os.path.getsize(args.dst)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
