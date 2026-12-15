#!/usr/bin/env python3
"""mkw7b_base.py — W7-B base-metrics extraction (metrics receipt only, NOT ship artifacts).

Root-compiling the pristine g_ink_sconv_stat_c1024 / g_ink_sconv_dyn_c1024 on gfx1201
fails the documented TARGET/005 trap (build/base_g_ink_sconv_stat_c1024.log:
`index_cast.offset_non_negative` at the un-assumed `%chan_off = index.cast %chan_off_arg`,
:19507). sconvt16 NOTES finding-2 convention (used by W6-D's base_stat_assume.loom):
insert the program's own assume before the cast — the deployed c1024-family kernels do
exactly this (commit_kv :21636: `%off_k_b = index.assume %off_k_arg [range(...,0,1048576)]`).

Writes: base_stat_c1024_assume.loom, base_dyn_c1024_assume.loom (helpers + text-exact
kernel + assume). Then root-compile each for the metrics table.
"""
import hashlib, os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom"
PIN = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
raw = open(SRC, "rb").read()
assert hashlib.sha256(raw).hexdigest() == PIN
lines = raw.decode().split("\n")

def brace_extract(start_pat):
    hits = [i for i, l in enumerate(lines) if start_pat in l]
    assert len(hits) == 1, (start_pat, len(hits))
    i = hits[0]
    depth = 0
    for j in range(i, len(lines)):
        depth += lines[j].count("{") - lines[j].count("}")
        if depth == 0 and j > i:
            return "\n".join(lines[i:j + 1])
        if depth == 0 and j == i and lines[i].rstrip().endswith("{"):
            # body opens on the def line; keep scanning until close
            pass
    raise AssertionError(f"never closed: {start_pat}")

helpers = brace_extract('func.def inline @g_gdn_slots(') + "\n\n" + \
          brace_extract('func.def inline @g_gdn_span(')

CAST = "  %chan_off = index.cast %chan_off_arg : index to offset"
ASSUMED = ("  %chan_off_b = index.assume %chan_off_arg [range(%chan_off_arg, 0, 1048576)] : index\n"
           "  %chan_off = index.cast %chan_off_b : index to offset")

for name, out in [("g_ink_sconv_stat_c1024", "base_stat_c1024_assume.loom"),
                  ("g_ink_sconv_dyn_c1024", "base_dyn_c1024_assume.loom")]:
    body = brace_extract(f'kernel.def export("{name}")')
    assert body.count(CAST) == 1, f"{name}: cast sites {body.count(CAST)} != 1"
    body = body.replace(CAST, ASSUMED)
    hdr = (f"// W7-B base-metrics extraction: helpers + text-exact {name} + the program's own\n"
           "// [0,1048576) chan_off assume (sconvt16 NOTES finding 2 convention; deployed\n"
           "// c1024-family precedent commit_kv :21636). Metrics receipt only — not a ship\n"
           "// artifact. Pristine monolith sha256 " + PIN + ".\n\n")
    open(os.path.join(HERE, out), "w").write(hdr + helpers + "\n\n" + body + "\n")
    print(f"wrote {out}")
print("mkw7b_base: OK")