#!/usr/bin/env python3
"""tests/test_measurement_log.py — the measurement log's schema and arithmetic.

Checks (a) the row schema run_block.py writes, (b) that every number in the row is derived
from the captured per-row data (ms_per_token == decode_s*1000/completion_tokens, and the
row median equals the median of the rows), (c) that a summary the service produced but that
the runner could not parse is recorded as not-ok rather than dropped, and (d) that the
dry-run row is flagged so the analyzer excludes it. Runs offline: the ladder is replaced by
a stub that prints a fixed summary, so no card is touched.
"""
import json
import os
import statistics
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(CAMPAIGN, "work", "harness"))
import run_block  # noqa: E402

STUB = r'''#!/usr/bin/env python3
import json, sys
# argv: label depth max_new outfile [flags...]
out = {"label": sys.argv[1], "depth_target": int(sys.argv[2]), "max_new": int(sys.argv[3]),
       "nsess": 4, "aggregate_tok_s": 12.5, "wall_s": 3.2,
       "sampler": {"temperature": 1.0, "seed": 7}, "salt": "stub0000",
       "cached_tokens_all_zero": True, "model_id": "stub-model",
       "rows": [{"session": i, "prompt_tokens": int(sys.argv[2]), "cached_tokens": 0,
                 "ttft": 1.0, "decode_s": round((i + 1) * 0.5, 3),
                 "tokens": int(sys.argv[3]), "tok_s": 8.0, "full_s": 4.0,
                 "text": "ok"} for i in range(4)]}
open(sys.argv[4], "w").write(json.dumps(out))
'''

REQUIRED = ["block", "rep", "arm", "ts", "label", "depth_target", "max_new", "nsess",
            "sampler", "exit_code", "error", "ok", "exit_code_meaning", "rows"]


class TestMeasurementLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntest-log-")
        self.out = os.path.join(self.tmp, "results")
        os.makedirs(self.out)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rows(self):
        p = os.path.join(self.out, "rounds.jsonl")
        return [json.loads(l) for l in open(p) if l.strip()]

    def test_dry_run_row_schema_and_flag(self):
        subprocess.run([sys.executable, os.path.join(CAMPAIGN, "work", "harness",
                                                     "run_block.py"), "A1", "1",
                        "--arm", "base", "--out", self.out, "--dry-run"],
                       check=True, capture_output=True)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        for k in REQUIRED:
            self.assertIn(k, r, "row missing %s" % k)
        self.assertTrue(r["dry_run"], "dry-run rows must be flagged")
        self.assertEqual(r["arm"], "base")
        self.assertEqual(r["label"], "dec4x32@8k")
        self.assertEqual(r["sampler"], {"temperature": 1.0, "seed": 7})
        self.assertTrue(r["ok"])
        self.assertIn("dryrun", json.dumps(r))  # salt records that nothing was measured

    def test_live_row_arithmetic_against_a_stubbed_ladder(self):
        stub = os.path.join(self.tmp, "ladder_stub.py")
        open(stub, "w").write(STUB)
        saved = run_block.LADDER
        try:
            run_block.LADDER = stub                      # no card: the stub stands in
            row = run_block.one_rep("B1", 3, 8192, 32, self.tmp, "http://stub")
        finally:
            run_block.LADDER = saved
        self.assertTrue(row["ok"], row.get("error"))
        self.assertEqual(row["block"], "B1")
        self.assertEqual(row["rep"], 3)
        self.assertEqual(row["model_id"], "stub-model")
        self.assertEqual(row["depth_target"], 8192)
        self.assertEqual(row["max_new"], 32)
        self.assertEqual(len(row["rows"]), 4)
        for r in row["rows"]:
            self.assertAlmostEqual(r["ms_per_token"],
                                   round(r["decode_s"] * 1000.0 / r["completion_tokens"], 3),
                                   places=3)
        self.assertAlmostEqual(row["ms_per_token_median"],
                               round(statistics.median([r["ms_per_token"]
                                                        for r in row["rows"]]), 3), places=3)
        self.assertEqual(row["salt"], "stub0000")
        self.assertEqual(row["exit_code_meaning"], "ok")

    def test_unparseable_summary_is_recorded_as_not_ok(self):
        stub = os.path.join(self.tmp, "bad.py")
        open(stub, "w").write("import sys\nopen(sys.argv[4],'w').write('{not json')\n")
        saved = run_block.LADDER
        try:
            run_block.LADDER = stub
            row = run_block.one_rep("A2", 1, 8192, 32, self.tmp, "http://stub")
        finally:
            run_block.LADDER = saved
        self.assertFalse(row["ok"])
        self.assertIn("unparseable", row["error"])
        self.assertEqual(row["exit_code_meaning"], "ok")   # rc was 0, the file was the problem

    def test_failed_ladder_is_recorded_not_dropped(self):
        stub = os.path.join(self.tmp, "fail.py")
        open(stub, "w").write("import sys\nsys.exit(1)\n")
        saved = run_block.LADDER
        try:
            run_block.LADDER = stub
            row = run_block.one_rep("B2", 2, 8192, 32, self.tmp, "http://stub")
        finally:
            run_block.LADDER = saved
        self.assertFalse(row["ok"])
        self.assertEqual(row["exit_code"], 1)
        self.assertEqual(row["exit_code_meaning"], "failed")
        self.assertNotIn("rows", row)      # nothing was captured, so nothing is claimed

    def test_refusals(self):
        for args in ([ "A1", "0", "--arm", "base"],            # reps must be >= 1
                     ["A1", "1"]):                             # live block needs an arm
            p = subprocess.run([sys.executable,
                                os.path.join(CAMPAIGN, "work", "harness", "run_block.py")]
                               + args, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0, args)
            self.assertIn("REFUSE", p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
