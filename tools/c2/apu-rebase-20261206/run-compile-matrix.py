#!/usr/bin/env python3
"""Compile matrix for the rebase split-path surface: base (reference) vs converted (rebase),
on both serve targets (gfx1151 = APU, gfx1201 = the R9700 card), 16 roots.

The previous lane compiled 16 roots on gfx1151 only (records/rebase-program-record.json).
This lane adds: the gfx1201 column, the base-program column (so every row is a base-vs-converted
pair from the same tool and target), and the three f16 controls (the two SWA ring readers and one
drafter writer) that the rebase deliberately leaves byte-identical -- their ISA must NOT change.

Every compile runs under `timeout`; a root that fails records the first error line verbatim
(fail-closed: no silent skip). Output: records/compile-matrix.json + a printed table.
"""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent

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
COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
PROGRAMS = {"base": HERE / "ref" / "ref.llm.loom",
            "converted": HERE / "out" / "llm.rebase-fp8.loom"}
TARGETS = {"gfx1151": "amdgpu:gfx1151", "gfx1201": "amdgpu:gfx1201"}
OUT = HERE / "records" / "compile-matrix"
JSON_OUT = HERE / "records" / "compile-matrix.json"

CONVERTED = [
    "g_ink_sconv1_dyn_kv_prep_store", "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv",
    "g_ink_attention_flash2_ts2", "g_ink_attention_flash2_partial",
    "g_ink_attn_split", "g_ink_attn_direct", "g_ink_attn_split_span",
    "g16_ink_attn_split_listed", "g_ink_attention_flash2_far",
    "g_ink_attn_split_span_q1", "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4",
]
CONTROLS = ["g_ink_attn_split_swa", "g_ink_attn_split_swa_span", "g_dsp_kv_store_paged"]
ROOTS = [(r, "converted") for r in CONVERTED] + [(r, "control") for r in CONTROLS]


def one(program_tag, target_tag, root):
    prog = PROGRAMS[program_tag]
    d = OUT / target_tag / program_tag
    d.mkdir(parents=True, exist_ok=True)
    hsaco = d / (root + ".hsaco")
    report = d / (root + ".report.json")
    cmd = [COMPILE, str(prog), "--target=" + TARGETS[target_tag],
           "--format=amdgpu-hsaco", "--root=@" + root,
           "--output=" + str(hsaco), "--compile-report=details",
           "--compile-report-output=" + str(report)]
    try:
        p = subprocess.run(cmd, timeout=600, capture_output=True, text=True)
    except subprocess.TimeoutExpired:
        return {"status": "TIMEOUT", "error": "loom-compile exceeded 600 s"}
    row = {"status": "OK" if p.returncode == 0 and hsaco.exists() else "FAIL",
           "returncode": p.returncode}
    if report.exists():
        try:
            r = json.loads(report.read_text())
            tr = r.get("target_resources", {})
            row.update({
                "instructions": r.get("emission", {}).get("instruction_count"),
                "spill_count": r.get("allocation", {}).get("spill_count"),
                "vgpr": tr.get("vector", {}).get("final", {}).get("register_count"),
                "sgpr": tr.get("scalar", {}).get("final", {}).get("register_count"),
                "occupancy_percent": tr.get("occupancy_percent"),
                "limiting_resource": tr.get("limiting_resource"),
                "hsaco_bytes": r.get("artifact_size"),
            })
            for res in r.get("residency_constraints", {}).get("rows", []):
                if res.get("name") == "amdgpu.lds":
                    row["lds_units"] = res.get("units")
        except ValueError:
            row["report_error"] = "unparsable report"
    else:
        row["lds_units"] = None
    if row["status"] != "OK":
        err = [l for l in (p.stderr + p.stdout).splitlines() if "error" in l]
        row["error"] = err[0].strip() if err else (p.stderr.strip()[-300:] or "no error line")
        row["error_count"] = len(err)
    return row


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    results = {}
    for root, kind in ROOTS:
        for ptag in ("base", "converted"):
            for ttag in ("gfx1151", "gfx1201"):
                row = one(ptag, ttag, root)
                results["%s/%s/%s" % (root, ptag, ttag)] = {"kind": kind, **row}
                print("%-34s %-10s %-8s %s" % (root, ptag, ttag, row["status"]), flush=True)
    _jo = writesafety.resolve_out(str(JSON_OUT), what="compile matrix",
                                 argv=sys.argv[1:], lane_work=WS_WORK)
    pathlib.Path(_jo).write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    # table
    print("\n| kernel | kind | gfx1151 base | gfx1151 conv | gfx1201 base | gfx1201 conv |")
    print("|---|---|---|---|---|---|")
    for root, kind in ROOTS:
        cells = []
        for ptag in ("base", "converted"):
            for ttag in ("gfx1151", "gfx1201"):
                r = results["%s/%s/%s" % (root, ptag, ttag)]
                if r["status"] == "OK":
                    cells.append("%s i%s v%s o%s%% s%s" % (r.get("limiting_resource", "?")[:4],
                                 r.get("instructions"), r.get("vgpr"),
                                 r.get("occupancy_percent"), r.get("spill_count")))
                else:
                    cells.append("FAIL " + r.get("error", "?")[:60])
        print("| %s | %s | %s | %s | %s | %s |" % (root, kind, cells[0], cells[2], cells[1], cells[3]))
    print("\nwrote %s" % _jo)


if __name__ == "__main__":
    main()