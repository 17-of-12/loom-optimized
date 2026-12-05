#!/usr/bin/env python3
"""compare.py — build the per-kernel L1 compare table from a compile cache.

    compare.py <cache_dir> <tag_base> <tag_patched> [--out FILE]

For every kernel that both tags have a cached .hsaco for, print both sha256 (and
the artifact sizes) with an identical/DIFFERENT verdict; kernels present on one
side only are listed as NEW/MISSING. This is the per-kernel form of
tools/c2/apu-spanl1-lds-20261203/compile_all_compare.sh, which for a multi-root
program can only compare the combined object -- and the combined object cannot say
*which* kernel moved. Used by measure.sh to answer the acceptance question
'sibling kernels byte-identical'.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(cache: Path, tag: str) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for path in cache.glob(f"{tag}.*.hsaco"):
        out[path.name[len(tag) + 1:-len(".hsaco")]] = path
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cache", type=Path)
    ap.add_argument("tag_base")
    ap.add_argument("tag_patched")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    base = collect(args.cache, args.tag_base)
    patch = collect(args.cache, args.tag_patched)
    if not base:
        raise SystemExit(f"compare.py: no {args.tag_base}.*.hsaco in {args.cache}")
    if not patch:
        raise SystemExit(f"compare.py: no {args.tag_patched}.*.hsaco in {args.cache}")

    shared = sorted(set(base) & set(patch))
    only_base = sorted(set(base) - set(patch))
    only_patch = sorted(set(patch) - set(base))
    same = [k for k in shared if digest(base[k]) == digest(patch[k])]
    diff = [k for k in shared if digest(base[k]) != digest(patch[k])]

    lines = [
        f"# per-kernel L1 compare -- {args.tag_base} vs {args.tag_patched} "
        f"in {args.cache}",
        "# target amdgpu:gfx1151, format amdgpu-hsaco, loom-compile 0.3.0",
        f"# shared roots {len(shared)}  byte-identical {len(same)}  "
        f"differing {len(diff)}",
        f"# {args.tag_patched} only: {', '.join(only_patch) or '(none)'}",
        f"# {args.tag_base} only: {', '.join(only_base) or '(none)'}",
        "",
        f"{'kernel':<44} {args.tag_base + ' sha256':<13} "
        f"{args.tag_patched + ' sha256':<13} {'base B':>8} {'patch B':>8}  verdict",
    ]
    for k in shared:
        verdict = "identical" if digest(base[k]) == digest(patch[k]) else "DIFFERENT"
        lines.append(f"{k:<44} {digest(base[k])[:12]:<13} "
                     f"{digest(patch[k])[:12]:<13} "
                     f"{base[k].stat().st_size:>8} {patch[k].stat().st_size:>8}  "
                     f"{verdict}")
    for k in only_patch:
        lines.append(f"{k:<44} {'-':<13} {digest(patch[k])[:12]:<13} "
                     f"{'-':>8} {patch[k].stat().st_size:>8}  NEW "
                     f"({args.tag_patched} only)")
    for k in only_base:
        lines.append(f"{k:<44} {digest(base[k])[:12]:<13} {'-':<13} "
                     f"{base[k].stat().st_size:>8} {'-':>8}  MISSING "
                     f"(not in {args.tag_patched})")
    text = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
