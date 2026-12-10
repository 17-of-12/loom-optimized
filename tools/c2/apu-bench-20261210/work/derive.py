#!/usr/bin/env python3
"""derive.py — every program this campaign serves, derived from one sha-pinned source.

SOURCE  /home/user/projects/inkling/tmp/reproduce/apu/llm.loom
        sha256 c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
        (byte-identical to the live production program on strix-play,
         /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom — see records/shas.json)

Products (written to work/variants/, shas recorded in work/variants/shas.json):

  combined   apu-ggu-addr-20261210 row-64 patch (W 72->64) applied to BOTH kernels.
             Asserted to hash to that lane's recorded tools/c2/apu-ggu-addr-20261210/
             work/row64/variant.llm.sha = a80344bb...c56e48. That equality is the proof
             that the scoping below is the same edit the row-64 lane authored, not a
             reimplementation that drifted.
  gemm       the same edit applied to g_gemm_bf16_store_m128_n64 ONLY (779-1031).
  gdn        the same edit applied to g_moe_gdn_nvfp4_sc_f16o_k1152_m128i ONLY (3251-3709).
  probe-fp8  Part A probe: production program with every `index.assume %pool_arg
             [range(%pool_arg, lo, hi)]` tightened to [lo, lo], so the assumed range can
             bound no materialized pool and the compiler's TARGET/059 — which carries
             "known facts prove range [N, N]" — is emitted at EVERY memory budget instead
             of only when the pool exceeds our declared bound. Paired with the production
             storage.loom (declares %block_bytes 16,384).
  probe-fp4  the same probe applied to the fp4 arm program (e13ed2b8..., its storage
             declares 17,664) — built by derive.py --source <file> --sha <sha> --only probe.

Everything else in the file is asserted unchanged (line-by-line), so a wrong range fails
loudly instead of silently editing a third kernel.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re

SOURCE_DEFAULT = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
SOURCE_SHA_DEFAULT = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
HERE = os.path.dirname(os.path.abspath(__file__))
OUTDIR = os.path.join(HERE, "variants")

# apu-ggu-addr-20261210's own kernel ranges (its work/row64/patch_w64.py header).
GEMM_DEF, GEMM_HI = 779, 1031        # def g_gemm_bf16_store_m128_n64; body ends 1029
GDN_DEF, GDN_HI = 3251, 3709         # def g_moe_gdn_nvfp4_sc_f16o_k1152_m128i; ends 3707
COMBINED_SHA = "a80344bbb30a4b2b040397c11b8b3bf54b71cbb0c2321d4e341431af29c56e48"

# (old, new) per the row-64 lane: the +8 f16/row pad removed, so 128x72 -> 128x64 etc.
W64_SUBS = (("index.constant 18432 : offset", "index.constant 16384 : offset"),
            ("index.constant 9216 : offset", "index.constant 8192 : offset"),
            ("view<128x72xf16>", "view<128x64xf16>"),
            ("view<64x72xf16>", "view<64x64xf16>"))

POOL_ASSUME = re.compile(r"index\.assume %pool_arg \[range\(%pool_arg, (\d+), (\d+)\)\]")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read(path: str, want_sha: str) -> str:
    data = open(path, "rb").read()
    got = sha256_bytes(data)
    if want_sha and got != want_sha:
        raise SystemExit("derive.py: %s sha %s != pinned %s" % (path, got, want_sha))
    return data.decode("utf-8")


def w64_range(lines, lo, hi):
    """Apply the row-64 padding removal to lines [lo, hi]; returns {old: n_replaced}."""
    out = {}
    for old, new in W64_SUBS:
        out[old] = sum(lines[i].count(old) for i in range(lo - 1, hi))
        for i in range(lo - 1, hi):
            lines[i] = lines[i].replace(old, new)
    return out


def build_w64(text, which):
    """which in {gemm, gdn, combined} -> (program text, replacement report)."""
    lines = text.split("\n")
    if not lines[GEMM_DEF - 1].startswith('kernel.def export("g_gemm_bf16_store_m128_n64")'):
        raise SystemExit("derive.py: line %d is not the gemm kernel def" % GEMM_DEF)
    if not lines[GDN_DEF - 1].startswith('kernel.def export("g_moe_gdn_nvfp4_sc_f16o_k1152_m128i")'):
        raise SystemExit("derive.py: line %d is not the gdn kernel def" % GDN_DEF)

    ranges = []
    if which in ("gemm", "combined"):
        ranges.append(("gemm", GEMM_DEF, GEMM_HI))
    if which in ("gdn", "combined"):
        ranges.append(("gdn", GDN_DEF, GDN_HI))
    counts = {}
    for name, lo, hi in ranges:
        counts[name] = w64_range(lines, lo, hi)
        body = "\n".join(lines[lo - 1:hi])
        # fail-closed on any surviving 72-wide staging in a patched range
        for keep in ("72xf16",):
            if keep in body:
                raise SystemExit("derive.py: '%s' survived in %s range %d-%d" % (keep, name, lo, hi))
    out_text = "\n".join(lines)

    # line-scope proof: outside the patched ranges nothing changed (skipped for combined,
    # whose reference sha check below is the stronger statement of the same thing)
    if which != "combined":
        patched = set()
        for _, lo, hi in ranges:
            patched.update(range(lo - 1, hi))
        src_lines, out_lines = text.split("\n"), out_text.split("\n")
        if len(src_lines) != len(out_lines):
            raise SystemExit("derive.py: line count changed")
        for i in range(len(src_lines)):
            if i not in patched and src_lines[i] != out_lines[i]:
                raise SystemExit("derive.py: line %d changed outside the patched range:\n  -%s\n  +%s"
                                 % (i + 1, src_lines[i], out_lines[i]))
    return out_text, counts


def build_probe(text):
    """Tighten every `index.assume %pool_arg [range(%pool_arg, lo, hi)]` to [lo, lo]."""
    seen = {}

    def repl(m):
        lo, hi = m.group(1), m.group(2)
        seen["%s,%s" % (lo, hi)] = seen.get("%s,%s" % (lo, hi), 0) + 1
        return "index.assume %%pool_arg [range(%%pool_arg, %s, %s)]" % (lo, lo)

    out = POOL_ASSUME.sub(repl, text)
    return out, {"pool_assumes_tightened": sum(seen.values()), "by_form": seen}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=["gemm", "gdn", "combined", "probe", "probe-fp8", "probe-fp4"])
    ap.add_argument("--source", default=SOURCE_DEFAULT)
    ap.add_argument("--sha", default=SOURCE_SHA_DEFAULT)
    args = ap.parse_args()

    text = read(args.source, args.sha)
    if args.which.startswith("probe"):
        out_text, report = build_probe(text)
    else:
        out_text, report = build_w64(text, args.which)
        if args.which == "combined":
            got = sha256_bytes(out_text.encode("utf-8"))
            if got != COMBINED_SHA:
                raise SystemExit("derive.py: combined sha %s != row-64 lane's recorded "
                                 "variant.llm sha %s — this is not their patch" % (got, COMBINED_SHA))
            report["matches_row64_lane_variant"] = COMBINED_SHA

    os.makedirs(OUTDIR, exist_ok=True)
    path = os.path.join(OUTDIR, "llm.%s.loom" % args.which)
    with open(path, "w") as fh:
        fh.write(out_text)
    sha = sha256_bytes(out_text.encode("utf-8"))

    # merge into work/variants/shas.json (read-modify-write, keyed by product name)
    idx_path = os.path.join(OUTDIR, "shas.json")
    idx = {}
    if os.path.exists(idx_path):
        idx = json.load(open(idx_path))
    idx[args.which] = {"path": os.path.relpath(path, HERE), "sha256": sha,
                       "source": args.source, "source_sha": args.sha, "detail": report}
    with open(idx_path, "w") as fh:
        json.dump(idx, fh, indent=1, sort_keys=True)
    print(json.dumps({args.which: idx[args.which]}, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
