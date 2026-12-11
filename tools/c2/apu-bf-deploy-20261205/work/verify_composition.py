#!/usr/bin/env python3
"""verify_composition.py — fail-closed composition check for arm BF.

Arm BF must be exactly arm B (span_l1 LDS staging, bbd1589a...) plus the arm-F
`far` port (146a8b54...), and nothing else. Verified at the source level, the
strongest form available before the card:

  1. the `g_ink_attn_split_span_l1` kernel block of BF is byte-identical to
     arm B's (the far patcher must not touch it);
  2. the `g_ink_attention_flash2_ts2`, `g_ink_attention_flash2_ts2_rdna4`,
     `g_ink_attention_flash2_far` and `g_ink_far_zero` kernel blocks of BF are
     byte-identical to arm F's (same A-derived ts2 text on both sides -> same
     patched result);
  3. every other kernel shared by arm A and BF is byte-identical to arm A's;
  4. the line-level diff of B vs BF is confined to the far patch's documented
     regions (ts2 body, far/far_zero insertion, driver allocas/launches), and
     the line-level diff of F vs BF is confined to the span_l1 kernel region;
  5. the whole-program sha256 is recorded.

Exit 0 only if every check passes; anything else exits 1 with the violated
check named. Writes work/composition.json (machine-readable) + prints the
report.
"""
from __future__ import annotations

import hashlib
import json
import os

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(str(HERE / "composition.json"), what='composition check', force="--force" in sys.argv)
C2 = HERE.parent.parent

ARMS = {
    "A": C2 / "apu-spanl1-lds-20261203/base.llm",
    "B": C2 / "apu-spanl1-lds-20261203/patched_a.llm",
    "F": C2 / "apu-far-port-20261205/work/arm_f.llm",
    "BF": HERE / "arm_bf_from_b.llm",
}
PIN = {
    "A": "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef",
    "B": "bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426",
    "F": "146a8b5418ecc65cedb4760af2e4ce04aa1e2690a273245e4c8ae77d3bb6b355",
}

# the three identity groups the task names (kernel export name -> reference arm)
IDENTITIES = {
    "g_ink_attn_split_span_l1": "B",
    "g_ink_attention_flash2_ts2": "F",
    "g_ink_attention_flash2_ts2_rdna4": "F",
    "g_ink_attention_flash2_far": "F",
    "g_ink_far_zero": "F",
}

KERNEL_RE = re.compile(r'^kernel\.def .*export\("([^"]+)"\)')


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load(path: Path) -> tuple[str, list[str]]:
    raw = path.read_bytes()
    return sha256_bytes(raw), raw.decode("utf-8").split("\n")


def kernel_blocks(lines: list[str]) -> dict[str, tuple[int, int, bytes]]:
    """export name -> (start, end, block bytes). A block runs from its
    `kernel.def` header line to the first following line that is exactly '}'
    (the same region rule the patchers use)."""
    blocks = {}
    i = 0
    while i < len(lines):
        m = KERNEL_RE.match(lines[i])
        if m:
            name = m.group(1)
            j = i
            while j < len(lines) and lines[j] != "}":
                j += 1
            if j >= len(lines):
                raise SystemExit("FATAL: kernel %s has no closing brace" % name)
            block = "\n".join(lines[i:j + 1]).encode("utf-8")
            if name in blocks:
                raise SystemExit("FATAL: duplicate export %s" % name)
            blocks[name] = (i, j, block)
            i = j + 1
        else:
            i += 1
    return blocks


def diff_regions(a: list[str], b: list[str], max_span=4000):
    """Contiguous line regions that differ between two programs."""
    sm = SequenceMatcher(None, a, b, autojunk=False)
    regions = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            regions.append({"tag": tag, "src": [i1 + 1, i2], "dst": [j1 + 1, j2],
                            "span": max(i2 - i1, j2 - j1, abs(j1 - i1))})
    return regions


def main() -> int:
    prog = {k: load(p) for k, p in ARMS.items()}
    problems = []

    # 0. source pins
    for k, pin in PIN.items():
        if prog[k][0] != pin:
            problems.append("source %s sha %s != pin %s" % (k, prog[k][0][:12], pin[:12]))
    if problems:
        print("COMPOSITION FAIL:"); [print("  " + p) for p in problems]
        return 1

    ka, kb, kf, kbf = (kernel_blocks(prog[k][1]) for k in ("A", "B", "F", "BF"))
    hf = {k: sha256_bytes(v[2]) for k, v in kf.items()}
    hb = {k: sha256_bytes(v[2]) for k, v in kb.items()}
    ha = {k: sha256_bytes(v[2]) for k, v in ka.items()}
    hbf = {k: sha256_bytes(v[2]) for k, v in kbf.items()}

    # 1-2. the three identity groups (span_l1 == B; far/far_zero/ts2(+rdna4) == F)
    ident_ok = {}
    for name, ref_arm in IDENTITIES.items():
        href = (hb if ref_arm == "B" else hf).get(name)
        hbfk = hbf.get(name)
        ok = href is not None and hbfk is not None and href == hbfk
        ident_ok[name] = {"ref_arm": ref_arm, "ref_sha": href, "bf_sha": hbfk, "identical": ok}
        if not ok:
            problems.append("kernel %s: BF %s != %s %s"
                            % (name, (hbfk or "missing")[:12], ref_arm, (href or "missing")[:12]))
    # span_l1 must actually differ from A (the patch is present, not lost)
    if hbf.get("g_ink_attn_split_span_l1") == ha.get("g_ink_attn_split_span_l1"):
        problems.append("span_l1 identical to A — the span_l1 patch is not present in BF")

    # 3. sibling kernels byte-identical to A
    shared = sorted(set(ha) & set(hbf))
    siblings_identical, siblings_different = [], []
    for name in shared:
        (siblings_identical if ha[name] == hbf[name] else siblings_different).append(name)
    for name in siblings_different:
        if name not in IDENTITIES:
            problems.append("sibling kernel %s differs from A (not an identity-group kernel)" % name)
    bf_only = sorted(set(hbf) - set(ha))
    for name in bf_only:
        if name not in ("g_ink_attention_flash2_far", "g_ink_far_zero"):
            problems.append("unexpected new kernel in BF: %s" % name)
    missing = sorted(set(ha) - set(hbf))
    for name in missing:
        problems.append("kernel missing from BF: %s" % name)

    # 4. diff-region confinement: attribute every differing DST line to the
    # kernel block it sits in (or to the driver, if outside all kernel blocks).
    def kernel_of(idx: int, blocks: dict) -> str:
        for name, (s, e, _b) in blocks.items():
            if s <= idx <= e:
                return name
        return "<driver>"

    def attribute(regions, blocks):
        by_kernel = {}
        for r in regions:
            for i in range(r["dst"][0] - 1, r["dst"][1]):
                name = kernel_of(i, blocks)
                by_kernel[name] = by_kernel.get(name, 0) + 1
        return by_kernel

    # B -> BF: only the far patch's edits may differ
    reg_bb = diff_regions(prog["B"][1], prog["BF"][1])
    # F -> BF: only the span_l1 kernel may differ
    reg_fb = diff_regions(prog["F"][1], prog["BF"][1])
    bb_kernels = attribute(reg_bb, kbf)
    fb_kernels = attribute(reg_fb, kbf)

    allowed_bb = {"g_ink_attention_flash2_ts2", "g_ink_attention_flash2_ts2_rdna4",
                  "g_ink_attention_flash2_far", "g_ink_far_zero", "<driver>"}
    unexpected_bb = sorted(set(bb_kernels) - allowed_bb)
    if unexpected_bb:
        problems.append("B->BF diff touches kernels outside the far patch: %s" % unexpected_bb)
    fb_driver = fb_kernels.pop("<driver>", 0)
    if fb_driver != 0:
        problems.append("F->BF diff has %d lines outside kernel blocks (the span_l1 patch is kernel-only)" % fb_driver)
    unexpected_fb = sorted(set(fb_kernels) - {"g_ink_attn_split_span_l1"})
    if unexpected_fb:
        problems.append("F->BF diff touches kernels outside span_l1: %s" % unexpected_fb)
    if not reg_bb:
        problems.append("B->BF shows no diff at all — the far patch is not present")
    if not reg_fb:
        problems.append("F->BF shows no diff at all — the span_l1 patch is not present")

    bf_sha, bf_lines = prog["BF"][0], len(prog["BF"][1])
    report = {
        "bf_program": {"path": str(ARMS["BF"]), "sha256": bf_sha, "lines": bf_lines,
                       "size_bytes": (ARMS["BF"]).stat().st_size},
        "sources": {k: {"sha256": prog[k][0], "size_bytes": ARMS[k].stat().st_size,
                        "lines": len(prog[k][1])} for k in ("A", "B", "F", "BF")},
        "kernel_counts": {"A": len(ka), "B": len(kb), "F": len(kf), "BF": len(kbf)},
        "identities": ident_ok,
        "siblings": {"shared_with_A": len(shared),
                     "identical_to_A": len(siblings_identical),
                     "different_from_A": siblings_different,
                     "bf_only_new_kernels": bf_only,
                     "missing_from_BF": missing},
        "diff_regions": {
            "B_to_BF": {"regions": len(reg_bb), "dst_lines_by_kernel": bb_kernels},
            "F_to_BF": {"regions": len(reg_fb), "dst_lines_by_kernel": fb_kernels}},
        "ok": not problems,
        "problems": problems,
    }
    writesafety.safe_write(str(HERE / "composition.json"),
              json.dumps(report, indent=1) + "\n",
              what="composition check", force="--force" in sys.argv)

    print("arm BF program sha256: %s (%d B, %d lines)" % (bf_sha, (ARMS["BF"]).stat().st_size, bf_lines))
    print("kernels: A %d / B %d / F %d / BF %d" % (len(ka), len(kb), len(kf), len(kbf)))
    print("identities:")
    for name, d in ident_ok.items():
        print("  %-38s vs %s: %s (%s)" % (name, d["ref_arm"], "IDENTICAL" if d["identical"] else "DIFFER", d["bf_sha"][:16]))
    print("siblings vs A: %d shared, %d byte-identical, %d different %s"
          % (len(shared), len(siblings_identical), len(siblings_different), siblings_different))
    print("new in BF vs A: %s" % bf_only)
    print("B->BF diff: %d regions; differing lines by region %s" % (len(reg_bb), bb_kernels))
    print("F->BF diff: %d regions; differing lines by region %s" % (len(reg_fb), fb_kernels))
    if problems:
        print("COMPOSITION FAIL:")
        for p in problems:
            print("  " + p)
        return 1
    print("COMPOSITION PASS: BF = B + far patch = F + span_l1 patch, byte-identical both ways")
    return 0


if __name__ == "__main__":
    sys.exit(main())
