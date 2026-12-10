#!/usr/bin/env python3
"""compare_region.py — L1 gate for the splitctx variant.

The base (grid z=256) writes every (tok, hd, sp) entry: live partials for
sp < s_eff and explicit identity for s_eff <= sp < 256. The variant
(grid z=C_eff) writes only sp < C_eff. Therefore the two buffers must be
byte-identical on the region sp < C_eff (everything the combine chain can
read: it loops only over sp < s_eff, and s_eff <= C_eff by construction),
and may differ on the dead region C_eff <= sp < 256 (identity vs the 0x5A
init fill).

Layouts (from the kernel body views):
  pm, pl : [tokens] x 24 x 256 x f32
  po     : [tokens] x 24 x 256 x 32 x 4 x f32

Usage: compare_region.py <base_wd> <var_wd> <c_eff> <label>
Exit 0 iff the live region is byte-identical.
"""
import json
import os
import sys


def main() -> int:
    bwd, vwd, c_eff, label = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    spec = json.load(open(os.path.join(bwd, "spec.json")))
    sh = spec["grid"]
    t = spec["args"][0]["value"]
    SPLIT, H = 256, 24

    def load(wd, name):
        return open(os.path.join(wd, name + ".raw"), "rb").read()

    ok = True
    for name, sp_bytes in (("pm", 4), ("pl", 4), ("po", 32 * 4 * 4)):
        b, v = load(bwd, name), load(vwd, name)
        assert len(b) == t * H * SPLIT * sp_bytes, (name, len(b))
        live = dead = 0
        for tt in range(t):
            for h in range(H):
                base_off = ((tt * H + h) * SPLIT) * sp_bytes
                for sp in range(SPLIT):
                    off = base_off + sp * sp_bytes
                    be, ve = b[off:off + sp_bytes], v[off:off + sp_bytes]
                    if be != ve:
                        if sp < c_eff:
                            ok = False
                            print(f"{label}: {name} LIVE diff at tok={tt} hd={h} sp={sp}")
                        else:
                            dead += 1
                    elif sp < c_eff:
                        live += 1
        print(f"{label}: {name}: live-region (sp<{c_eff}) entries identical={ok} "
              f"({live} equal); dead-region (sp>={c_eff}) differing entries={dead}")
    print(label + ":", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
