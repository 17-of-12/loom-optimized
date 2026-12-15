#!/usr/bin/env python3
"""span_check.py - replay the H2 checkpoint-diff tensor records through a preflight.py dtype table.

Why: `tools/c2/apu-rebase-batch-20261206/preflight.py` sizes a GGUF tensor from a
(dtype_id -> (elements_per_block, bytes_per_block)) table. H2 (`h2-ckpt-diff/spans.json`, measured on
casper 2026-12-14) records, for every tensor of the two Inkling-2-Mini GGUFs, the dtype id, the dims,
and the **measured** byte span (each span was checked against the file's data section, and the spans
sum exactly to data_bytes on both sides). That makes it an oracle for the table: feed the same
(name, dims, dtype_id) records back in through a synthesised GGUF header and the table must return
the recorded span.

The GGUFs themselves live on casper (/opt/loom/... and /home/austinsr/ref9700-gguf3/...); this box
has neither. The header is therefore **reconstructed from the recorded tensor records** - every field
gguf_tensors reads (name, dtype, dims) is the measured one, so the only thing under test is the
dtype table, never the file.

usage: span_check.py --preflight PATH [--json OUT]
exit 0 = every recorded tensor resolved to its measured span; 1 = at least one did not.
"""
import argparse
import collections
import importlib.util
import json
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SPANS = os.path.join(os.path.dirname(HERE), "h2-ckpt-diff", "out_casper", "spans.json")


def load_preflight(path):
    spec = importlib.util.spec_from_file_location("pf_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_gguf(path, tensors):
    """GGUF v3 header with n_kv=0 and one tensor record per (name, dtype, dims).

    Record layout read by preflight.gguf_tensors: name_len u64, name, dtype u32, ndim u32,
    dims u64*ndim, 8 bytes alignment, 8 bytes data offset.
    """
    out = bytearray(b"GGUF")
    out += struct.pack("<I", 3)
    out += struct.pack("<Q", len(tensors))
    out += struct.pack("<Q", 0)                                # n_kv
    for t in tensors:
        name = t["name"].encode("utf-8")
        out += struct.pack("<Q", len(name)) + name
        out += struct.pack("<I", t["dtype_id"])
        dims = t["dims"]
        out += struct.pack("<I", len(dims))
        for d in dims:
            out += struct.pack("<Q", d)
        out += struct.pack("<Q", 0) + struct.pack("<Q", 0)      # alignment, data offset
    with open(path, "wb") as f:
        f.write(bytes(out))


def table_size(table, dtype_id, dims):
    """The size preflight's table computes, or None when the dtype is not in the table."""
    if dtype_id not in table:
        return None
    elems, block = table[dtype_id]
    n = 1
    for d in dims:
        n *= d
    return (n + elems - 1) // elems * block if elems > 1 else n * block


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--preflight", required=True, help="preflight.py under test")
    ap.add_argument("--spans", default=SPANS)
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args(argv)

    pf = load_preflight(args.preflight)
    table = pf.GGUF_TYPE_BYTES
    spans = json.load(open(args.spans))
    tmp = tempfile.mkdtemp(prefix="w4f-spans-")
    report = {"preflight": os.path.abspath(args.preflight), "spans": args.spans,
              "table": {str(k): list(v) for k, v in sorted(table.items())}, "sides": {}}

    for side in ("old", "new"):
        tensors = spans[side]["tensors"]
        gguf = os.path.join(tmp, "%s.gguf" % side)
        build_gguf(gguf, tensors)
        per_dtype = collections.defaultdict(lambda: {"n": 0, "resolved": 0, "exact": 0})
        unknown, mismatched = collections.Counter(), []
        for t in tensors:
            got = table_size(table, t["dtype_id"], t["dims"])
            d = per_dtype[t["dtype_id"]]
            d["n"] += 1
            if got is None:
                unknown[t["dtype_id"]] += 1
                continue
            d["resolved"] += 1
            if got == t["span"]:
                d["exact"] += 1
            else:
                mismatched.append({"name": t["name"], "dtype_id": t["dtype_id"],
                                   "dims": t["dims"], "measured": t["span"], "table": got})
        # the same records through the real parser (this is what a package check calls)
        try:
            parsed = pf.gguf_tensors(gguf)
            parser = {"tensors": len(parsed), "error": None}
        except Exception as e:                                  # GgufError or worse: report it
            parsed = {}
            parser = {"tensors": 0, "error": "%s: %s" % (type(e).__name__, e)}
        report["sides"][side] = {
            "n_tensors": len(tensors),
            "data_bytes_recorded": spans[side]["accounting"]["data_bytes"],
            "sum_recorded_spans": sum(t["span"] for t in tensors),
            "resolved": sum(1 for t in tensors if table_size(table, t["dtype_id"], t["dims"])
                            is not None),
            "unknown_dtype": dict(unknown),
            "unknown_total": sum(unknown.values()),
            "mismatched": mismatched[:5],
            "mismatch_total": len(mismatched),
            "per_dtype": {str(k): v for k, v in sorted(per_dtype.items())},
            "parser": parser,
        }
        if parsed:
            report["sides"][side]["parser"]["sum_parsed_spans"] = sum(parsed.values())

    ok = True
    for side, r in report["sides"].items():
        line = ("%s: %d tensors, resolved %d, unknown-dtype %d %s, span mismatches %d, parser %s"
                % (side, r["n_tensors"], r["resolved"], r["unknown_total"],
                   r["unknown_dtype"] or "", r["mismatch_total"],
                   ("%d tensors %d B" % (r["parser"]["tensors"],
                                         r["parser"].get("sum_parsed_spans", 0)))
                   if not r["parser"]["error"] else r["parser"]["error"]))
        print(line)
        good = (r["resolved"] == r["n_tensors"] and not r["mismatch_total"]
                and not r["parser"]["error"]
                and r["parser"].get("sum_parsed_spans") == r["data_bytes_recorded"])
        ok = ok and good
    print("span check:", "OK" if ok else "FAILED")
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(report, f, indent=1, sort_keys=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())