#!/usr/bin/env python3
"""Self-test for the per-command legal-shape gating in check_contract.py.

Covers the adjudication of the all-commands audit's @llm_dflash_propose t<8 findings:
the host can only launch propose with t = 8 x (draft spans) >= 8 (prepare.loom
%cap_tokens = %cap x 8, %block_tokens = 8 constant), so shapes outside that set are
skipped and flagged instead of reported as violations. Run: python3 test_legal_shapes.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_contract  # noqa: E402

PROG = os.path.join(HERE, "..", "w8a-combined", "build", "casper-deployed.w8a-combined.loom")
SHAPES = "4096:4,2048:1,1024:1,16:1,8:1,4:1,2:1,1:1"


def test_predicates():
    # propose: multiples of 8, >= 8 only
    legal = [t for t in (1, 2, 4, 7, 8, 16, 24, 4096) if check_contract.legal_for("llm_dflash_propose", t, 1)[0]]
    assert legal == [8, 16, 24, 4096], legal
    # every other command stays unrestricted (no predicate)
    for name in ("llm_advance", "llm_verify", "llm_prep_q8_0_q4_0", "llm_dflash_warm"):
        assert check_contract.legal_for(name, 1, 1)[0] is True, name
    ok, reason = check_contract.legal_for("llm_dflash_propose", 4, 1)
    assert ok is False and "prepare.loom" in reason and "dspark-draft8-verdict" in reason
    print("predicates ok")


def run_all_modes(target):
    out = os.path.join(tempfile.gettempdir(), f"w25b-legal-{target}.json")
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "check_contract.py"),
         os.path.join(HERE, "llm.json"), os.path.normpath(PROG), SHAPES,
         "--target", target, "--out", out],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.load(open(out)), r.stdout


def test_all_mode(target):
    out, stdout = run_all_modes(target)
    assert len(out) == 8, len(out)
    for row in out:
        p = row["commands"]["llm_dflash_propose"]
        if row["t"] % 8 != 0 or row["t"] < 8:
            assert "shape_skipped" in p, (row["t"], p)
            assert p["violations"] == [] and p["launches"] == 0, (row["t"], p)
        else:
            assert "shape_skipped" not in p, (row["t"], p)
            assert p["violations"] == [], (row["t"], p["violations"])
    # the known W26-D rowscale finding (k=1152 vs multiple_of 256) must still be reported
    rowscale = [v for r in out for v in r["violations"]
                if v["callee"] == "g_row_scale_f16_tiles" and v["param"] == "k_arg"]
    assert len(rowscale) == 288, len(rowscale)
    assert all(v["value"] == 1152 for v in rowscale)
    # no g_dsp_attn_split_* violation may remain under any command
    dsp = [v for r in out for v in r["violations"]
           if v["callee"].startswith("g_dsp_attn_split")]
    assert dsp == [], dsp
    assert "shape skipped" in stdout
    print(f"all-mode {target} ok")


def main():
    test_predicates()
    test_all_mode("rdna3")
    test_all_mode("rdna4")
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
