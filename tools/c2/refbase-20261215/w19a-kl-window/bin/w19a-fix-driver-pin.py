#!/usr/bin/env python3
"""w19a-fix-driver-pin.py — one-character pin fix in the W18-D driver copy on casper.

Defect (W19-A finding): window_w18d.sh PIN_KL_SUPPORT service.loom pin carries
'b1c75c8e73e247da31266c74…' (offset 23 = '4'); the actual capture-package
service.loom — identical in pkg-kl-A and pkg-kl-B, equal to the W18-D evidence
log value, and equal to the support file W15-A served (w15a preflight.json
stage_pins) — is 'b1c75c8e73e247da31266c75…' (offset 23 = '5'). Fail-closed:
refuses unless the wrong token occurs exactly once, and the corrected pin then
equals the sha256 of the staged pkg-a and pkg-b service.loom files.
"""
import hashlib
import sys

WRONG = "b1c75c8e73e247da31266c74129bcfdb54f79f34e1766527727fd501185815f7"
RIGHT = "b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7"

drv_path = sys.argv[1]
work = sys.argv[2]

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

for arm in ("pkg-a", "pkg-b"):
    real = sha(f"{work}/stage/{arm}/program/service.loom")
    assert real == RIGHT, f"staged {arm} service.loom sha {real} != expected corrected pin {RIGHT}"

src = open(drv_path).read()
n = src.count(WRONG)
assert n == 1, f"wrong token occurs {n} times (expected exactly 1) — refusing"
assert "program/service.loom:" + WRONG in src, "wrong token not on the service pin line — refusing"
fixed = src.replace(WRONG, RIGHT)
open(drv_path, "w").write(fixed)
print("driver fixed; new sha256:", sha(drv_path))
print("old sha256: f3c18603599a04463903313af10e74291fa385db508ccb4af35498c3bf39ffc5")