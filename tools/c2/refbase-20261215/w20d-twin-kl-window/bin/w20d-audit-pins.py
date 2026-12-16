#!/usr/bin/env python3
"""w20d-audit-pins.py — byte-level pin audit for the W20-D twin window (venus side).

Parses every PIN_* literal out of the window driver and every chk-pin out of the
restore-verify script, hashes the corresponding venus-side file with hashlib, and
prints OK/MISMATCH per pin. Exit 0 only if every auditable pin matches.

Why this exists (W19-A lesson, REPORT §2): a one-character pin defect in the W18-D
driver survived `bash -n` and the whole pre-registration because the driver had never
been executed; rendered tool output had mangled the sha digit (…66c74… vs the true
…66c75…). Only byte-level extraction + comparison is authoritative. This script is
the smoke test W19-A's Friction asked for: it runs the driver's pin comparisons
against the real files WITHOUT serving, minutes before any card window.

Pin->file map (venus sources; production pins verified against the tmp/w15a/pkg-base
mirror, which W19-A confirmed matches the live package file-for-file):

Usage:
  w20d-audit-pins.py [driver] [restore-verify]
"""
import hashlib
import os
import re
import sys

ROOT = "/home/user/projects/loom-optimized"
REF = ROOT + "/tools/c2/refbase-20261215"
LANE = REF + "/w20d-twin-kl-window"
PKG_B = ROOT + "/tmp/w18d-20261217/pkg-kl-B"
PKG_C = ROOT + "/tmp/w18c-fp8-twin/build/pkg-kl-C"
BASE = ROOT + "/tmp/w15a/pkg-base"

# production pins -> venus mirror (pkg-base), W19-A-confirmed production-identical
PROD = {
    "PIN_LLM": BASE + "/program/llm.loom",
    "PIN_PREPARE": BASE + "/program/prepare.loom",
    "PIN_CONTROL": BASE + "/program/control.loom",
    "PIN_SERVICE": BASE + "/program/service.loom",
    "PIN_STORAGE": BASE + "/program/storage.loom",
    "PIN_MODELJSON": BASE + "/model.json",
}
SINGLE = {
    "PIN_B_LLM": PKG_B + "/program/llm.loom",
    "PIN_B_STORAGE": PKG_B + "/program/storage.loom",
    "PIN_C_LLM": PKG_C + "/program/llm.loom",
    "PIN_C_STORAGE": PKG_C + "/program/storage.loom",
    "PIN_DECK": REF + "/w18d-kl-twoarm/bin/deploy-w18d-kl.json",
    "PIN_IDS": REF + "/w15a-gates-window/bin/l2-ids-103.json",
    "PIN_PROBE": REF + "/w15a-gates-window/bin/kl_probe.py",
    "PIN_CAPTURE": REF + "/w15a-gates-window/bin/kl_capture.py",
    "PIN_POLL": ROOT + "/tools/c2/windowlib/registration_poll.py",
}
# each shared support pin must match BOTH built packages
SHARED = {
    "program/prepare.loom": [PKG_B + "/program/prepare.loom", PKG_C + "/program/prepare.loom"],
    "program/control.loom": [PKG_B + "/program/control.loom", PKG_C + "/program/control.loom"],
    "program/service.loom": [PKG_B + "/program/service.loom", PKG_C + "/program/service.loom"],
    "model.json": [PKG_B + "/model.json", PKG_C + "/model.json"],
}
# restore-verify chk labels -> venus-auditable file (casper-only entries listed for format check)
RV_PROD = {
    "program/llm.loom": BASE + "/program/llm.loom",
    "program/prepare.loom": BASE + "/program/prepare.loom",
    "program/control.loom": BASE + "/program/control.loom",
    "program/service.loom": BASE + "/program/service.loom",
    "program/storage.loom": BASE + "/program/storage.loom",
    "model.json": BASE + "/model.json",
}
RV_CASPER_ONLY = {"live-deck", "dropin-10-variant", "dropin-20-stop"}

HEX64 = re.compile(r"^[0-9a-f]{64}$")
fails = []


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check(name, want, path):
    ok_hex = bool(HEX64.match(want))
    if not ok_hex:
        fails.append(f"{name}: pin literal not 64 lowercase hex: {want!r}")
        print(f"FORMAT-FAIL {name}: {want!r}")
        return
    if path is None:
        print(f"SKIP       {name} {want[:12]}… (casper-only file; format OK)")
        return
    if not os.path.exists(path):
        fails.append(f"{name}: source file missing: {path}")
        print(f"MISSING    {name} {want[:12]}…  source {path}")
        return
    got = sha(path)
    if got == want:
        print(f"OK         {name} {got[:16]}…  {path}")
    else:
        fails.append(f"{name}: {path} sha {got} != pin {want}")
        print(f"MISMATCH   {name}\n  got  {got}\n  want {want}\n  file {path}")


def main():
    driver = sys.argv[1] if len(sys.argv) > 1 else LANE + "/bin/window_w20d-twin.sh"
    rv = sys.argv[2] if len(sys.argv) > 2 else LANE + "/bin/w20d-restore-verify.sh"
    text = open(driver).read()

    # single pins: NAME=<64hex> on its own line
    for name, path in {**PROD, **SINGLE}.items():
        m = re.search(rf"^{name}=([0-9a-f]{{64}})\s*$", text, re.M)
        if not m:
            m2 = re.search(rf"^{name}=(\S+)\s*$", text, re.M)
            tok = m2.group(1) if m2 else "<absent>"
            fails.append(f"{name}: pin literal absent or not 64 hex in {driver}: {tok!r}")
            print(f"MALFORMED  {name}: {tok!r}")
            continue
        check(name, m.group(1), path)

    # shared support block: lines "path:sha" inside PIN_KL_SUPPORT="..."
    m = re.search(r'^PIN_KL_SUPPORT="(.*?)"', text, re.M | re.S)
    if not m:
        fails.append("PIN_KL_SUPPORT: block absent in driver")
        print("MALFORMED  PIN_KL_SUPPORT: block absent")
    else:
        rows = [ln for ln in m.group(1).splitlines() if ln.strip()]
        if len(rows) != len(SHARED):
            fails.append(f"PIN_KL_SUPPORT: {len(rows)} rows, expected {len(SHARED)}")
        for row in rows:
            f, _, want = row.partition(":")
            if f not in SHARED:
                fails.append(f"PIN_KL_SUPPORT: unexpected row {f!r} (storage must NOT be shared)")
                print(f"MALFORMED  PIN_KL_SUPPORT row {f!r}")
                continue
            for path in SHARED[f]:
                tag = "pkg-kl-B" if path.startswith(PKG_B) else "pkg-kl-C"
                check(f"support {f} @ {tag}", want, path)

    # EXPECT_B1_ROW: format only (it is a measurement expectation, not a file pin)
    m = re.search(r"^EXPECT_B1_ROW=(\S+)\s*$", text, re.M)
    if not m or not HEX64.match(m.group(1)):
        fails.append("EXPECT_B1_ROW: absent or not 64 hex")
        print("MALFORMED  EXPECT_B1_ROW")
    else:
        print(f"OK-FMT     EXPECT_B1_ROW {m.group(1)[:16]}… (cross-window expectation, W19-A B1 row)")

    # restore-verify chk pins
    if os.path.exists(rv):
        for line in open(rv):
            m = re.match(r"chk\s+(\S+)\s+([0-9a-f]{64}|<[^>]+>)\s+(\S+)\s*$", line.strip())
            if not m:
                continue
            label, want, _path = m.groups()
            check(f"restore-verify {label}", want, RV_PROD.get(label))
    else:
        print(f"NOTE       restore-verify script absent: {rv}")

    print()
    if fails:
        print(f"AUDIT FAIL ({len(fails)}):")
        for f in fails:
            print(" -", f)
        sys.exit(1)
    print("AUDIT PASS: every driver + restore-verify pin matches its venus-side file (hashlib, byte-level)")


if __name__ == "__main__":
    main()
