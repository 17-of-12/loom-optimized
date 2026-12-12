#!/usr/bin/env python3
"""L2 offline experiments for c1-wrongout-20261212.

For each shape we compare the variant attention outputs (pm/pl/po) against the
base outputs, byte-exact, under different slab seeding conditions:

  base      : standard matrix (re-run; expect EXACT, reproduces L1 PASS)
  S         : static rel_bias.raw slab region [65536, end) filled with 0x5A
              (the harness init sentinel) instead of the correct bias dots,
              then variant/spec.json.  (task 3: 'seed the slab with a
              sentinel instead of the correct bias dots')
  P         : slab.raw (the producer OUTPUT file) slab region filled with 0x5A
              after the producer run, then variant/spec.json.  If outputs are
              still EXACT, the attention run never consumes the producer
              output -> the L1 matrix cannot see a broken producer->reader
              binding.
  W         : serve-time simulation: rel_bias bound to a 65,536-byte
              table-only file (exactly what @llm_advance binds:
              command.parameter view<65536xi8>), then variant/spec.json.
              This is what the served program actually reads.
"""
import json, os, shutil, subprocess, sys

D = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(D, "work", "fixtures")
RUN = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
ENV = dict(os.environ, QUAL="/home/austinsr/rocjitsu-venus", PRESET="gfx1151",
           HARNESS="/home/austinsr/rocjitsu-venus/guest/harness-gfx1151")
SLAB_OFF = 65536
SENT = 0x5A
OUTS = ("pm", "pl", "po")

def run_spec(workdir, spec):
    p = subprocess.run(["timeout", "600", "bash", RUN, workdir, spec, "300"],
                       env=ENV, capture_output=True, text=True, timeout=660)
    return p.returncode

def cmp_variant(shape):
    v = os.path.join(FIX, shape, "variant")
    b = os.path.join(FIX, shape, "base")
    res = {}
    for o in OUTS:
        vb = open(os.path.join(v, o + ".raw"), "rb").read()
        bb = open(os.path.join(b, o + ".raw"), "rb").read()
        if len(vb) != len(bb):
            res[o] = f"SIZE {len(vb)} vs {len(bb)}"
            continue
        n = sum(1 for a, c in zip(vb, bb) if a != c)
        res[o] = "EXACT" if n == 0 else f"DIFF n_diff={n}"
    return res

def fill_slab_region(path, value=SENT):
    size = os.path.getsize(path)
    assert size > SLAB_OFF, path
    with open(path, "r+b") as f:
        f.seek(SLAB_OFF)
        f.write(bytes([value]) * (size - SLAB_OFF))

def main(shapes):
    report = {}
    for s in shapes:
        vd = os.path.join(FIX, s, "variant")
        rb = os.path.join(vd, "rel_bias.raw")
        slab = os.path.join(vd, "slab.raw")
        table = os.path.join(vd, "table.raw")
        rb_orig = open(rb, "rb").read()
        slab_orig = open(slab, "rb").read()
        spec = os.path.join(vd, "spec.json")
        r = {}
        # base: already re-run by run_l1.sh
        r["base_rerun"] = cmp_variant(s)
        # S: sentinel in the STATIC reader input
        fill_slab_region(rb)
        r["S_rc"] = run_spec(vd, spec)
        r["S"] = cmp_variant(s)
        open(rb, "wb").write(rb_orig)
        # P: corrupt the producer OUTPUT file, re-run attention
        fill_slab_region(slab)
        r["P_rc"] = run_spec(vd, spec)
        r["P"] = cmp_variant(s)
        open(slab, "wb").write(slab_orig)
        # W: serve-time binding — 65,536-byte table-only rel_bias
        small = os.path.join(vd, "rel_bias_65536.tmp.raw")
        shutil.copyfile(table, small)
        assert os.path.getsize(small) == 65536
        specw = os.path.join(vd, "spec_serve_sim.tmp.json")
        sp = json.load(open(spec))
        orig_file = None
        for a in sp["args"]:
            if a.get("type") == "buffer" and a.get("file") == "rel_bias.raw":
                orig_file = a["file"]
                a["file"] = "rel_bias_65536.tmp.raw"
        assert orig_file
        json.dump(sp, open(specw, "w"), indent=1)
        r["W_rc"] = run_spec(vd, specw)
        r["W"] = cmp_variant(s)
        os.remove(small)
        os.remove(specw)
        report[s] = r
    print(json.dumps(report, indent=1))

if __name__ == "__main__":
    main(sys.argv[1:] or ["q1-short", "swa-short"])
