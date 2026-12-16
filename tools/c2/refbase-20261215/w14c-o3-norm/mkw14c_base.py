#!/usr/bin/env python3
"""mkw14c_base.py — W14-C base-metrics/L1 extraction (metrics receipt only, NOT ship artifacts).

Root-compiling the pristine g_ink_rms_norm_q8 on gfx1201 fails the documented
SUBRANGE/009 trap (build/base/g_ink_rms_norm_q8.log: `index.assume.range.origin_non_negative`
at `%pi` — the 4D view load's axis-0 origin comes from the un-lower-bounded %idx_arg):
    SUBRANGE/009: footprint origin ... vector.load ... [axis 0 ... origin %12]
sconvt16 NOTES finding-2 convention (W6-D base_stat_assume, W7-B mkw7b_base.py): insert
the program's own range assume — the deployed c1024-family kernels do exactly this
(commit_kv :21636 `%off_k_b = index.assume %off_k_arg [range(...,0,1048576)]`).
The call site already guarantees idx in [0, planes), planes in {1,2,3}; range(0,4) is
the contract, not new information. Semantics-preserving.

Writes: base_q8_assume.loom (kernel text-exact + the range constraint added to the
existing assume). Compile for the L1 differential arm.
"""
import hashlib
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom"
PIN = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
raw = open(SRC, "rb").read()
assert hashlib.sha256(raw).hexdigest() == PIN, "base pin mismatch"
D = raw.decode().split("\n")


def brace_extract(start_pat):
    hits = [i for i, l in enumerate(D) if start_pat in l]
    assert len(hits) == 1, (start_pat, len(hits))
    i = hits[0]
    depth = 0
    for j in range(i, len(D)):
        depth += D[j].count("{") - D[j].count("}")
        if depth == 0 and j > i:
            return "\n".join(D[i:j + 1])
        if depth == 0 and j == i and D[i].rstrip().endswith("{"):
            return "\n".join(D[i:j + 1])
    raise SystemExit(f"FAIL: brace match never closed for {start_pat}")


body = brace_extract('kernel.def export("g_ink_rms_norm_q8")')
OLD = "  %pi = index.assume %idx_arg [lt(%idx_arg, %pl)] : index\n"
NEW = "  %pi = index.assume %idx_arg [range(%idx_arg, 0, 4), lt(%idx_arg, %pl)] : index\n"
assert body.count(OLD) == 1, f"assume site count {body.count(OLD)} != 1"
body = body.replace(OLD, NEW)

out = os.path.join(HERE, "base_q8_assume.loom")
with open(out, "w") as f:
    f.write("// W14-C base-metrics/L1 extraction: text-exact g_ink_rms_norm_q8 + the\n"
            "// program's own [0,4) idx range assume (sconvt16 NOTES finding 2 convention;\n"
            "// deployed c1024-family precedent commit_kv :21636). Metrics/L1 receipt only —\n"
            "// not a ship artifact. Pristine monolith sha256 " + PIN + ".\n\n")
    f.write(body + "\n")
print("WROTE", out)