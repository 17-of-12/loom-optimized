#!/usr/bin/env python3
"""W26-C reader-side assertion: the f16 SWA ring is architecturally untouched by fp8 KV.

Fail-closed static check against the PINNED deployed program (ledger row 20/22/23 pin).
No card, no service, no network. Exit 0 = assertion holds; non-zero = named failure.

Asserts, on program sha 534f6e73…:
  A1  every `@g_kv_offset8` (fp8 e4m3 pool addresser) occurrence lies inside one of the
      13 expected global-visit defs (incl. the addresser's own def line).
  A2  none of the 16 SWA / drafter defs contains a single `@g_kv_offset8` site.
  A3  no SWA / drafter def contains any `f8E4M3` type reference.
  A4  the SWA ring is typed f16 where it is written/committed/decoded:
      g_ink_swa_commit, g_ink_swa_fork_copy_all, g_ink_attn_split_swa,
      g_ink_attn_split_swa_span carry `view<…1040x8x32x4xf16>` ring views;
      g_ink_kv_prep_store_swa_ring / _cur store f16 (vector<…xf16> stores).
  A5  the decode key-count assumes bound the SWA window below the ring size:
      g_ink_attn_split_swa      range(%n_keys_raw, 1, 1024)
      g_ink_attn_split_swa_span range(%n_keys_raw, 1, 1028)   (both <= 1040 ring slots)

Record out: records/w26c-swa-f16-ring-assertion-20261217.json (path given by --out).
Reproduces the W17-D census (monolith-kv-addresser-census.txt, 25 @g_kv_offset8 sites)
independently; a census mismatch is a named failure, not a silent pass.
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone

PIN_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"

FP8_DEFS = {
    "g_kv_offset8",  # the addresser's own def line
    "g_ink_sconv1_dyn_kv_prep_store", "g_ink_sconvt_dyn_kv_prep_store",
    "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv",
    "g_ink_attn_split", "g_ink_attn_split_span", "g_ink_attn_split_span_l1",
    "g16_ink_attn_split_listed",
    "g_ink_attention_flash2_ts2", "g_ink_attention_flash2_ts2_rdna4",
    "g_ink_attention_flash2_partial", "g_ink_attention_flash2_partial_rdna4",
}
SWA_DEFS = [
    "g_ink_sconv1_swa_kv_prep_store", "g_ink_sconvt_swa_kv_prep_store",
    "g_ink_kv_prep_store_swa_ring", "g_ink_kv_prep_store_swa_cur",
    "g_ink_swa_commit", "g_ink_swa_fork_copy_all",
    "g_ink_attn_split_swa", "g_ink_attn_split_swa_span",
    "g16_ink_attn_split_listed_swa",
    "g_ink_attention_flash2_swa", "g_ink_attention_flash2_swa_rdna4",
    "g_ink_attention_flash2_partial_swa", "g_ink_attention_flash2_partial_swa_rdna4",
    "g_dsp_kv_store_swa", "g_dsp_kv_store_paged", "g_dsp_attn_split_full",
]
RING_F16_DEFS = ["g_ink_swa_commit", "g_ink_swa_fork_copy_all",
                 "g_ink_attn_split_swa", "g_ink_attn_split_swa_span"]
F16_STORE_DEFS = ["g_ink_kv_prep_store_swa_ring", "g_ink_kv_prep_store_swa_cur"]
NKEYS_EXPECT = {"g_ink_attn_split_swa": 1024, "g_ink_attn_split_swa_span": 1028}
RING_SLOTS = 1040

HDR = re.compile(r"\s*([a-z_]+)\.def\b(.*)")
EXPORT = re.compile(r'export\("([^"]+)"\)')
FIRSTAT = re.compile(r"@([A-Za-z0-9_]+)")


def die(msg):
    print(f"SWA-F16 ASSERTION FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("program")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    data = open(args.program, "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    if sha != PIN_SHA:
        die(f"program sha {sha} != pinned {PIN_SHA} (wrong input; refusing)")
    lines = data.decode("utf-8", errors="replace").splitlines()

    # def headers: name = export("…") if present else first @token
    defs = []  # (line, name)
    for i, l in enumerate(lines, 1):
        m = HDR.match(l)
        if not m:
            continue
        em = EXPORT.search(m.group(2))
        if em:
            name = em.group(1)
        else:
            fm = FIRSTAT.search(m.group(2))
            name = fm.group(1) if fm else None
        if name:
            defs.append((i, name))
    if not defs:
        die("no def headers parsed")
    bounds = {}
    for idx, (ln, name) in enumerate(defs):
        end = defs[idx + 1][0] - 1 if idx + 1 < len(defs) else len(lines)
        bounds.setdefault(name, []).append((ln, end))

    def body(name):
        if name not in bounds:
            die(f"def {name} not found in program")
        a, b = bounds[name][-1]  # last def with this name (target variants are distinct names)
        return a, b, "\n".join(lines[a - 1:b])

    fails = []

    # A1/A2: attribute every @g_kv_offset8 occurrence to its enclosing def
    import bisect
    dl = [d[0] for d in defs]
    attrib = {}
    for i, l in enumerate(lines, 1):
        if "@g_kv_offset8" not in l:
            continue
        j = bisect.bisect_right(dl, i) - 1
        owner = defs[j][1] if j >= 0 else None
        attrib.setdefault(owner, []).append(i)
    total = sum(len(v) for v in attrib.values())
    if total != 25:
        fails.append(f"A1: @g_kv_offset8 occurrences = {total}, W17-D census says 25")
    for owner, sites in sorted(attrib.items(), key=lambda x: str(x[0])):
        if owner not in FP8_DEFS:
            fails.append(f"A1: {len(sites)} @g_kv_offset8 site(s) in unexpected def {owner}: {sites}")

    # A2/A3/A4/A5 over the SWA/drafter set
    swa_report = {}
    for name in SWA_DEFS:
        a, b, txt = body(name)
        off8 = txt.count("@g_kv_offset8")
        f8 = len(re.findall(r"f8E4M3", txt))
        if off8:
            fails.append(f"A2: {name} contains {off8} @g_kv_offset8 site(s)")
        if f8:
            fails.append(f"A3: {name} contains {f8} f8E4M3 reference(s)")
        ring = len(re.findall(r"1040x8x32x4xf16", txt))
        swa_report[name] = {"lines": [a, b], "off8": off8, "f8E4M3": f8, "ring1040_f16_views": ring}
    for name in RING_F16_DEFS:
        if swa_report[name]["ring1040_f16_views"] < 1:
            fails.append(f"A4: {name} has no 1040x8x32x4xf16 ring view")
    for name in F16_STORE_DEFS:
        a, b, txt = body(name)
        if "xf16" not in txt:
            fails.append(f"A4: {name} stores no f16 (no xf16 view/store found)")
    for name, expect in NKEYS_EXPECT.items():
        a, b, txt = body(name)
        found = re.findall(r"range\(%n_keys_raw, 1, (\d+)\)", txt)
        if not found:
            fails.append(f"A5: {name}: no range(%n_keys_raw, 1, N) assume found")
            continue
        got = int(found[0])
        if got != expect or got > RING_SLOTS:
            fails.append(f"A5: {name}: n_keys upper bound {got} != expected {expect} (or > ring {RING_SLOTS})")
        swa_report[name]["n_keys_upper"] = got

    if fails:
        for f in fails:
            print("  " + f, file=sys.stderr)
        sys.exit(1)

    rec = {
        "record": "w26c-swa-f16-ring-assertion",
        "lane": "W26-C (implement-qwen4) consolidation",
        "date_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "claim_class": "tested",
        "scope": ("static analysis of the pinned deployed program (ledger rows 20-23 pin); "
                  "no card, no service, no runtime measurement"),
        "program": {"path": args.program, "sha256": sha, "pin": "ledger row 20 (docs/34)"},
        "assertion": ("the 40 SWA visits and the drafter keep the f16 KV ring: the fp8 e4m3 pool "
                      "addresser @g_kv_offset8 appears only in the 8 global-visit defs (13 defs "
                      "incl. the addresser def and the 4 flash2 ts2/partial variants), never in any "
                      "of the 16 SWA/drafter defs; the ring is typed f16 (1040x8x32x4xf16) in the "
                      "commit/copy/decode defs; the decode n_keys assumes (1024 / 1028) bound the "
                      "window below the 1040-slot ring"),
        "a1_off8_sites": {"total": total, "by_def": {k: v for k, v in sorted(attrib.items(), key=lambda x: str(x[0]))},
                          "expected_fp8_defs": sorted(FP8_DEFS)},
        "a2_a3_a4_a5_swa_defs": swa_report,
        "reproduces": ("W17-D census loom-optimized:tools/c2/refbase-20261215/"
                       "w17d-fp8-kv-quality/records/monolith-kv-addresser-census.txt (25 sites; "
                       "same per-def attribution); W17-D REPORT section 1 'which visits are fp8' row"),
        "cross_refs": ("loom-optimized:docs/MODEL-CARD-INKLING2-20261206.md (40 SWA / 8 global visits, "
                       "sliding_window_size 1024 = %cWIN); lean-kernel:AGENTS.md section 4 "
                       "(%cWIN1 1023 / %cWIN 1024 / %cRING 1040); "
                       "loom-optimized:docs/LOOPSEER-ASSESSMENT-20261208.md (n_keys assume history)"),
        "limits": ("static only: proves no fp8 addresser or f8E4M3 type exists in the SWA/drafter "
                   "defs of this program text; it does not prove runtime behaviour, and it says "
                   "nothing about a future program — re-run against any new program sha"),
        "verdict": "PASS — SWA stays f16 on 534f6e73 (reader-side assertion recorded, not asserted)",
    }
    with open(args.out, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    print(f"SWA-F16 ASSERTION PASS: 25/25 @g_kv_offset8 sites in the 13 fp8 defs; "
          f"0 in {len(SWA_DEFS)} SWA/drafter defs; ring f16; n_keys 1024/1028 <= {RING_SLOTS}")
    print(f"record: {args.out}")


if __name__ == "__main__":
    main()