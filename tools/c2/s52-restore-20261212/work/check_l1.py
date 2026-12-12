#!/usr/bin/env python3
"""L1 checker for the S52 q1-LDS-staging pair (2 arms, no producer).

Per shape:
  (a) run gate: base/spec.json and variant/spec.json both rc=0 (results-l1/<shape>.log);
  (b) input gate: base/ and variant/ input files byte-identical (same sha256);
  (c) non-trivial: base outputs are not pure sentinel;
  (d) differential: base vs variant pm/pl/po f32 elementwise -> EXACT (bitwise) required.

Exit 0 iff all shapes EXACT. Writes results-l1/<shape>.json.
"""
import hashlib
import json
import os
import re
import struct
import sys

D = "/home/austinsr/wt/s52r/tools/c2/s52-restore-20261212"
FIX = os.path.join(D, "work", "fixtures")
RES = os.path.join(D, "work", "results-l1")
SENTINEL = b"\x5a\x5a\x5a\x5a"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def cmp_f32(a, b):
    if a == b:
        return {"bitwise": True, "n_diff": 0, "n": len(a) // 4, "max_rel": 0.0}
    x = struct.unpack("<%df" % (len(a) // 4), a)
    y = struct.unpack("<%df" % (len(b) // 4), b)
    nd = 0
    mx = 0.0
    for i in range(len(x)):
        if x[i] != y[i]:
            nd += 1
            r = abs(x[i] - y[i]) / max(abs(x[i]), abs(y[i]), 1e-30)
            mx = max(mx, r)
    return {"bitwise": False, "n_diff": nd, "n": len(x), "max_rel": mx}


def main():
    shapes = sys.argv[1:] or sorted(os.listdir(FIX))
    summary = []
    for name in shapes:
        bdir = os.path.join(FIX, name, "base")
        vdir = os.path.join(FIX, name, "variant")
        spec = json.load(open(os.path.join(bdir, "spec.json")))
        out = {"shape": name, "kernel": spec["kernel"]}

        # (a) run gate
        rcs = []
        logp = os.path.join(RES, name + ".log")
        if os.path.exists(logp):
            for line in open(logp):
                m = re.search(r"rc=(\d+) shape=\S+ spec=(\S+)", line)
                if m:
                    rcs.append((m.group(2), int(m.group(1))))
        expected = [("base/spec.json", 0), ("variant/spec.json", 0)]
        out["runs_ok"] = rcs == expected

        # (b) input gate
        in_names = {a["file"] for a in spec["args"] if a.get("role") == "input"}
        bad = []
        for fn in sorted(in_names):
            bp, vp = os.path.join(bdir, fn), os.path.join(vdir, fn)
            if not (os.path.exists(bp) and os.path.exists(vp)) or sha(bp) != sha(vp):
                bad.append(fn)
        out["inputs_identical"] = not bad
        out["input_bad"] = bad

        outfiles = [a["file"] for a in spec["args"] if a.get("role") == "output"]

        # (c) non-trivial base outputs
        ns = {}
        for fn in outfiles:
            data = open(os.path.join(bdir, fn), "rb").read()
            ns[fn] = sum(1 for i in range(0, len(data), 4) if data[i:i + 4] != SENTINEL)
        out["base_output_nonsentinel"] = ns
        out["outputs_nontrivial"] = all(v > 0 for v in ns.values())

        # (d) differential
        diffs = {}
        for fn in outfiles:
            r = cmp_f32(open(os.path.join(bdir, fn), "rb").read(),
                        open(os.path.join(vdir, fn), "rb").read())
            v = "EXACT" if r["bitwise"] else ("NEAR(%.3e)" % r["max_rel"] if r["max_rel"] <= 1e-6
                                              else "FAIL(%.3e)" % r["max_rel"])
            diffs[fn] = dict(r, verdict=v)
        out["diff"] = diffs
        out["PASS"] = (out["runs_ok"] and out["inputs_identical"]
                       and out["outputs_nontrivial"]
                       and all(d["verdict"] == "EXACT" for d in diffs.values()))
        with open(os.path.join(RES, name + ".json"), "w") as f:
            json.dump(out, f, indent=2)
        summary.append(out)

    print("%-16s %-30s %-6s %-5s %s" % ("shape", "kernel", "runs", "in", "diff verdicts"))
    for o in summary:
        dv = ",".join("%s=%s" % (k.replace(".raw", ""), v["verdict"])
                      for k, v in sorted(o["diff"].items()))
        print("%-16s %-30s %-6s %-5s %s  PASS=%s" %
              (o["shape"], o["kernel"], "ok" if o["runs_ok"] else "FAIL",
               "ok" if o["inputs_identical"] else "BAD", dv, o["PASS"]))
    npass = sum(o["PASS"] for o in summary)
    print("OVERALL: %d/%d EXACT" % (npass, len(summary)))
    sys.exit(0 if npass == len(summary) else 1)


if __name__ == "__main__":
    main()
