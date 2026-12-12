#!/usr/bin/env python3
"""L1 checker for the C1 rel-bias-hoist pairs — dual layout.

Per shape:
  (a) run gate: all three emulator runs rc=0 (from results-l1/<shape>.log);
  (b) input gate: base/ and variant/ input files byte-identical (same shas);
  (c) differential: base outputs vs variant outputs, f32 elementwise
      (EXACT / NEAR(rel<=1e-6) / FAIL);
  (d) producer: variant/slab.raw vs golden/slab_golden.raw,
      written region only (d < min(pos+1,1024) per live token)
      (V1: EXACT / NEAR(1e-6); V2: EXACT / NEAR(1e-5), butterfly order).

LAYOUTS (detected from the producer output file's size, per the L2 task):
  old-separate-slab   (program b229d747, c1 fixtures 20261210):
      variant/rel_bias.raw == table (65536 B)
      variant/slab.raw     == slab  (t*24*1024*4 B), slab at offset 0
  merged-relbias-65536 (repaired program e47eac5e, c1-fixtures 20261212):
      variant/rel_bias.raw == table ++ slab (65536 + t*24*1024*4 B)
      variant/slab.raw     == producer output, size 65536 + slab bytes;
                             kernel writes the slab at offset 65536,
                             bytes [0,65536) must remain the init sentinel.
Writes results-l1/<shape>.json; prints a summary table; exit 0 iff all pass.
"""
import glob
import hashlib
import json
import os
import re
import struct
import sys

# Default to THIS checkout: the campaign dir is the parent of work/ (where this
# file lives). Never a hard-coded worktree: a path into some other worktree made
# the gate silently check another checkout's fixtures and print OVERALL: PASS
# (investigation 2026-12-12: c1f worktree run reported PASS from bench8).
_HERE = os.path.dirname(os.path.abspath(__file__))
D = os.environ.get("C1F_D", os.path.dirname(_HERE))
FIX = os.environ.get("C1F_FIX", os.path.join(D, "work", "fixtures"))
RES = os.environ.get("C1F_RES", os.path.join(D, "work", "results-l1"))
SLAB_BASE = 65536
EXT = 1024
SENTINEL = b"\x5A\x5A\x5A\x5A"


def f32(data):
    return struct.unpack("<%df" % (len(data) // 4), data)


def cmp_f32(a_bytes, b_bytes):
    if a_bytes == b_bytes:
        return {"bitwise": True, "max_abs": 0.0, "max_rel": 0.0,
                "n_diff": 0, "n": len(a_bytes) // 4, "worst": None}
    a = f32(a_bytes)
    b = f32(b_bytes)
    max_abs = max_rel = 0.0
    n_diff = 0
    worst = None
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            d = abs(x - y)
            rel = d / max(abs(x), abs(y), 1e-30)
            if d > max_abs:
                max_abs = d
                worst = [i, x, y]
            if rel > max_rel:
                max_rel = rel
            n_diff += 1
    return {"bitwise": False, "max_abs": max_abs, "max_rel": max_rel,
            "n_diff": n_diff, "n": len(a), "worst": worst}


def verdict(r, rel_tol):
    if r["bitwise"] or r["n_diff"] == 0:
        return "EXACT"
    if r["max_rel"] <= rel_tol:
        return "NEAR(rel=%.3e)" % r["max_rel"]
    return "FAIL(rel=%.3e)" % r["max_rel"]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def slab_stable_check(slabf, golden, pos, r16f, tabf, sttol=4e-6):
    """f32 slab region vs golden, tolerance relative to the sum of |terms|."""
    g = f32(golden)
    s = slabf
    max_abs = max_stable = 0.0
    n_diff = n_checked = 0
    worst = worst_st = None
    for t_i, p in enumerate(pos):
        d2 = min(p + 1, EXT)
        for h in range(24):
            rrow = r16f[((t_i * 24 + h) * 16):((t_i * 24 + h) * 16 + 16)]
            base_i = (t_i * 24 + h) * EXT
            for d in range(d2):
                trow = tabf[d * 16:(d + 1) * 16]
                tsum = 0.0
                for c in range(16):
                    tsum += abs(rrow[c] * trow[c])
                i = base_i + d
                x, y = g[i], s[i]
                n_checked += 1
                if x != y:
                    diff = abs(x - y)
                    st = diff / max(tsum, 1e-30)
                    if diff > max_abs:
                        max_abs = diff
                        worst = [i, x, y]
                    if st > max_stable:
                        max_stable = st
                        worst_st = [i, x, y, tsum]
                    n_diff += 1
    v = ("EXACT" if n_diff == 0 else
         ("NEAR(stable=%.3e)" % max_stable if max_stable <= sttol
          else "FAIL(stable=%.3e)" % max_stable))
    return {"verdict": v, "n_checked": n_checked, "n_diff": n_diff,
            "max_abs": max_abs, "max_stable_rel": max_stable, "tol_stable": sttol,
            "worst": worst, "worst_stable": worst_st}


def preflight(shapes):
    """Fail closed with a named list of missing files instead of a raw
    FileNotFoundError from whichever worktree happens to hold the bytes."""
    if not os.path.isdir(FIX):
        print("FATAL: fixture tree not found at %s — run run_l1.sh in this checkout "
              "(or point C1F_FIX at a tree that has the .raw payloads); the L1 "
              "gate fails closed" % FIX)
        sys.exit(2)
    if not shapes:
        print("FATAL: no shapes found under %s; refusing to PASS an empty matrix" % FIX)
        sys.exit(2)
    missing = []
    for name in shapes:
        bdir = os.path.join(FIX, name, "base")
        vdir = os.path.join(FIX, name, "variant")
        gdir = os.path.join(FIX, name, "golden")
        for p in (os.path.join(bdir, "manifest.json"), os.path.join(bdir, "spec.json"),
                  os.path.join(vdir, "spec.json"), os.path.join(vdir, "spec_producer.json"),
                  os.path.join(gdir, "slab_golden.raw")):
            if not os.path.exists(p):
                missing.append(p)
        for adir, spath in ((bdir, os.path.join(bdir, "spec.json")),
                            (vdir, os.path.join(vdir, "spec_producer.json")),
                            (vdir, os.path.join(vdir, "spec.json"))):
            if not os.path.exists(spath):
                continue
            sp = json.load(open(spath))
            hs = sp.get("hsaco")
            if hs and not os.path.exists(os.path.join(adir, hs)):
                missing.append(os.path.join(adir, hs))
            for a in sp["args"]:
                if a.get("type") == "buffer" and not os.path.exists(os.path.join(adir, a["file"])):
                    missing.append(os.path.join(adir, a["file"]))
    if missing:
        uniq = sorted(set(missing))
        print("FATAL: %d fixture payload file(s) missing from %s; the L1 gate fails "
              "closed (payloads for this checkout were never regenerated — see "
              "NOTES.md 'Payload provenance')" % (len(uniq), FIX))
        for p in uniq[:40]:
            print("  missing: %s" % p)
        if len(uniq) > 40:
            print("  ... and %d more" % (len(uniq) - 40))
        sys.exit(2)


def main():
    shapes = sys.argv[1:] or sorted(os.listdir(FIX))
    preflight(shapes)
    summary = []
    for name in shapes:
        all_pass = True
        bdir = os.path.join(FIX, name, "base")
        vdir = os.path.join(FIX, name, "variant")
        gdir = os.path.join(FIX, name, "golden")
        manifest = json.load(open(os.path.join(bdir, "manifest.json")))
        spec = json.load(open(os.path.join(bdir, "spec.json")))
        vspec = json.load(open(os.path.join(vdir, "spec.json")))
        pspec = json.load(open(os.path.join(vdir, "spec_producer.json")))
        out = {"shape": name, "kernel": manifest["kernel"],
               "producer": manifest["producer"]}
        fam = manifest["family"]
        t = len(manifest["positions"])
        slab_bytes = t * 24 * EXT * 4

        # (a) run gate
        logp = os.path.join(RES, name + ".log")
        rcs = []
        if os.path.exists(logp):
            for line in open(logp):
                m = re.search(r"rc=(\d+) shape=\S+ spec=(\S+)", line)
                if m:
                    rcs.append((m.group(2), int(m.group(1))))
        expected = [("base/spec.json", 0),
                    ("variant/spec_producer.json", 0),
                    ("variant/spec.json", 0)]
        out["runs"] = [{"spec": s, "rc": r} for s, r in rcs]
        out["runs_ok"] = rcs == expected

        # (b) input gate. The table is read from base/table.raw when present
        # (old trees) else variant/table.raw (new trees: base arm has no
        # table.raw file; its rel_bias.raw IS the table).
        in_names = set()
        for a in spec["args"] + pspec["args"]:
            if a.get("role") == "input":
                in_names.add(a["file"])
        bad = []
        notes = []
        for fn in sorted(in_names):
            if fn in ("rel_bias.raw", "slab.raw"):
                continue
            bp, vp = os.path.join(bdir, fn), os.path.join(vdir, fn)
            if not (os.path.exists(bp) and os.path.exists(vp)):
                bad.append("missing:%s" % fn)
            elif sha(bp) != sha(vp):
                bad.append(fn)
        tabp = os.path.join(bdir, "table.raw")
        if not os.path.exists(tabp):
            tabp = os.path.join(vdir, "table.raw")
        tab_b = open(tabp, "rb").read()
        assert len(tab_b) == SLAB_BASE, (name, len(tab_b))
        rb_b = open(os.path.join(bdir, "rel_bias.raw"), "rb").read()
        rb_v = open(os.path.join(vdir, "rel_bias.raw"), "rb").read()
        if rb_b != tab_b:
            bad.append("rel_bias.raw(base!=table)")
        if len(rb_v) < SLAB_BASE or rb_v[:SLAB_BASE] != tab_b:
            bad.append("rel_bias.raw(variant table region != table)")
        else:
            notes.append("rel_bias.raw: table at [0..65536) in both arms")
            if len(rb_v) == SLAB_BASE:
                out["layout"] = "old-separate-slab"
                out["slab_offset"] = 0
            elif len(rb_v) == SLAB_BASE + slab_bytes:
                out["layout"] = "merged-relbias-65536"
                out["slab_offset"] = SLAB_BASE
                # the fixture's rel_bias tail is static bias data: verify it
                # against the golden with the same stable bound as (d)
                r16f = f32(open(os.path.join(vdir, "r_in.raw"), "rb").read())
                tabf = f32(tab_b)
                st = slab_stable_check(f32(rb_v[SLAB_BASE:]),
                                       open(os.path.join(gdir, "slab_golden.raw"), "rb").read(),
                                       manifest["positions"], r16f, tabf)
                out["fixture_tail_vs_golden"] = st
                if st["verdict"].startswith("FAIL"):
                    bad.append("rel_bias.raw(variant tail != golden)")
            else:
                bad.append("rel_bias.raw(variant size %d unexpected)" % len(rb_v))
        out["inputs_identical"] = not bad
        out["input_bad"] = bad
        out["input_notes"] = notes

        # sanity: base outputs not pure sentinel
        non_sent = {}
        outfiles = [a["file"] for a in spec["args"] if a.get("role") == "output"]
        for fn in outfiles:
            data = open(os.path.join(bdir, fn), "rb").read()
            nz = 0
            for i in range(0, len(data), 4):
                if data[i:i + 4] != SENTINEL:
                    nz += 1
            non_sent[fn] = nz
        out["base_output_nonsentinel"] = non_sent
        out["outputs_nontrivial"] = all(v > 0 for v in non_sent.values())

        # (c) differential
        diffs = {}
        for fn in outfiles:
            bp = os.path.join(bdir, fn)
            vp = os.path.join(vdir, fn)
            if not (os.path.exists(bp) and os.path.exists(vp)):
                diffs[fn] = {"missing": True}
                continue
            r = cmp_f32(open(bp, "rb").read(), open(vp, "rb").read())
            v = verdict(r, 1e-6)
            diffs[fn] = dict(r, verdict=v)
            if v.startswith("FAIL"):
                all_pass = False
        out["diff"] = diffs

        # (d) producer slab vs golden. Tolerance: the host golden is a naive
        # sequential sum; the compiler reassociates/contracts the 16-term
        # dotf, which shows up as ~2ulp absolute at large magnitudes and as
        # a larger RAW relative error where cancellation shrinks the result
        # (measured max_abs 9.5e-7, raw rel 5.5e-5 on dense-p128). The sound
        # cross-implementation bound is relative to the sum of |terms|:
        # err = |g-s| / sum_c |r16_c*table_c| <= ~16ulp (~2e-6); we use 4e-6.
        # The kernel-to-kernel exactness bar is the diff section (EXACT).
        #
        # Layout: the offset of the slab inside the producer output file is
        # DETECTED FROM THE FILE SIZE:
        #   len == slab_bytes            -> old layout, offset 0
        #   len == SLAB_BASE + slab_bytes-> merged layout, offset 65536
        pos = manifest["positions"]
        slabp = os.path.join(vdir, "slab.raw")
        if not os.path.exists(slabp):
            out["slab"] = {"missing": True}
            all_pass = False
        else:
            relb = open(slabp, "rb").read()
            L = len(relb)
            if L == slab_bytes:
                off = 0
                out["slab_offset_detected"] = 0
            elif L == SLAB_BASE + slab_bytes:
                off = SLAB_BASE
                out["slab_offset_detected"] = SLAB_BASE
            else:
                out["slab"] = {"missing": True, "len": L,
                                "expect": [slab_bytes, SLAB_BASE + slab_bytes]}
                all_pass = False
                off = None
            if off is not None:
                if out.get("layout") and out["layout"] != \
                        ("old-separate-slab" if off == 0 else "merged-relbias-65536"):
                    bad2 = "slab offset %d disagrees with fixture layout %s" % (off, out["layout"])
                    out.setdefault("input_bad", []).append(bad2)
                    out["inputs_identical"] = False
                # merged layout: the kernel must not touch [0, SLAB_BASE)
                if off == SLAB_BASE:
                    head = relb[:SLAB_BASE]
                    nonsent = sum(1 for i in range(0, len(head), 4)
                                  if head[i:i + 4] != SENTINEL)
                    out["slab_head_sentinel_violations"] = nonsent
                    if nonsent:
                        all_pass = False
                golden = open(os.path.join(gdir, "slab_golden.raw"), "rb").read()
                r16f = f32(open(os.path.join(vdir, "r_in.raw"), "rb").read())
                tabf = f32(open(tabp, "rb").read())
                st = slab_stable_check(f32(relb[off:off + slab_bytes]),
                                       golden, pos, r16f, tabf)
                out["slab"] = st
                if st["verdict"].startswith("FAIL"):
                    all_pass = False

        slab_ok = (not out.get("slab", {}).get("missing")
                   and not str(out.get("slab", {}).get("verdict", "")).startswith("FAIL"))
        ok = (out["runs_ok"] and out["inputs_identical"]
              and out["outputs_nontrivial"] and all_pass and slab_ok
              and all(not d.get("missing") and
                      d.get("verdict", "").startswith(("EXACT", "NEAR"))
                      for d in diffs.values()))
        out["PASS"] = ok
        with open(os.path.join(RES, name + ".json"), "w") as f:
            json.dump(out, f, indent=2)
        summary.append(out)

    print("%-16s %-30s %-6s %-6s %-10s %s" %
          ("shape", "kernel", "runs", "in", "slab", "diff verdicts"))
    for out in summary:
        dv = ",".join("%s=%s" % (k.replace(".raw", ""), v.get("verdict", "?"))
                      for k, v in sorted(out.get("diff", {}).items()))
        print("%-16s %-30s %-6s %-6s %-10s %s" %
              (out["shape"], out["kernel"],
               "ok" if out["runs_ok"] else "FAIL",
               "ok" if out["inputs_identical"] else "BAD",
               out.get("slab", {}).get("verdict", "missing"), dv))
        print("   PASS=%s layout=%s n_diff(slab)=%s" %
              (out["PASS"], out.get("layout", "?"),
               out.get("slab", {}).get("n_diff", "?")))
    print("OVERALL:", "PASS" if all(o["PASS"] for o in summary) else "FAIL")
    sys.exit(0 if all(o["PASS"] for o in summary) else 1)


if __name__ == "__main__":
    main()
