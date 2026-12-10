#!/usr/bin/env python3
"""tests/test_analyze.py — the decision machinery, tested on synthetic results.

The analyzer is the pre-registered rule, so these tests are the acceptance test for the rule
itself: metric recomputation, pair validity, pairing across the two block pairs, the exact
sign test, the three verdicts, and the L1 equivalence gate. Everything is offline — the
fixtures are written into a temporary directory, never into the campaign's real results/.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
sys.path.insert(0, CAMPAIGN)
import analyze  # noqa: E402


def row(block, arm, rep, mspt, pt=8192, ok=True, ct=32):
    """A rounds.jsonl row exactly as work/harness/run_block.py writes it."""
    return {"block": block, "arm": arm, "rep": rep, "ts": "2026-12-10T00:00:00Z",
            "label": "dec4x32@8k", "depth_target": 8192, "max_new": ct, "nsess": 4,
            "sampler": {"temperature": 1.0, "seed": 7}, "exit_code": 0 if ok else 1,
            "error": None if ok else "boom", "ok": ok,
            "exit_code_meaning": "ok" if ok else "failed", "salt": "s%d" % rep,
            "model_id": "m", "aggregate_tok_s": round(4 * 1000.0 / mspt, 3), "wall_s": 4.0,
            "rows": [{"session": i, "prompt_tokens": pt, "cached_tokens": 0, "ttft_s": 1.0,
                      "decode_s": mspt * ct / 1000.0, "completion_tokens": ct,
                      "tok_s": round(1000.0 / mspt, 3), "ms_per_token": mspt}
                     for i in range(4)],
            "ms_per_token_median": mspt}


class TestAnalyze(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntest-analyze-")
        self.results = os.path.join(self.tmp, "results")
        os.makedirs(self.results)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_rounds(self, rows, extra=None):
        with open(os.path.join(self.results, "rounds.jsonl"), "w") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
        for name, doc in (extra or {}).items():
            with open(os.path.join(self.results, name), "w") as fh:
                json.dump(doc, fh)

    def run_cli(self, *extra):
        p = subprocess.run([sys.executable, os.path.join(CAMPAIGN, "analyze.py"),
                            "--results", self.results] + list(extra),
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    # ---------------------------------------------------------------- metric
    def test_metric_is_the_median_of_rows_and_matches_the_stored_value(self):
        r = row("A1", "base", 1, 42.5)
        self.assertAlmostEqual(analyze.run_metric(r), 42.5)
        self.assertAlmostEqual(analyze.run_metric(dict(r, ms_per_token_median=None)), 42.5)

    def test_metric_recomputation_detects_a_tampered_stored_median(self):
        r = row("A1", "base", 1, 40.0)
        self.assertAlmostEqual(analyze.run_metric(dict(r, ms_per_token_median=9.999)), 9.999)
        honest = row("A1", "base", 1, 40.0)
        del honest["ms_per_token_median"]
        self.assertAlmostEqual(analyze.run_metric(honest), 40.0)

    def test_pair_validity_rules(self):
        self.assertTrue(analyze.valid_pair(row("A1", "base", 1, 40.0),
                                          row("B1", "nt", 1, 39.0))[0])
        self.assertFalse(analyze.valid_pair(row("A1", "base", 1, 40.0, ok=False),
                                            row("B1", "nt", 1, 39.0))[0])
        self.assertFalse(analyze.valid_pair(row("A1", "base", 1, 40.0, ct=0),
                                            row("B1", "nt", 1, 39.0))[0])
        ok, why = analyze.valid_pair(row("A1", "base", 1, 40.0, pt=8192),
                                     row("B1", "nt", 1, 39.0, pt=8205))
        self.assertFalse(ok)
        self.assertIn("prompt_tokens differ", why)
        self.assertTrue(analyze.valid_pair(row("A1", "base", 1, 40.0, pt=8192),
                                           row("B1", "nt", 1, 39.0, pt=8180))[0])

    def test_sign_test_exact_values(self):
        self.assertEqual(analyze.sign_p_gt(16, 16), 1 / 65536.0)
        self.assertEqual(analyze.sign_p_gt(8, 8), 1 / 256.0)
        self.assertEqual(analyze.sign_p_gt(0, 8), 1.0)
        self.assertAlmostEqual(analyze.sign_p_gt(12, 16), 2517 / 65536.0, places=6)

    # -------------------------------------------------------------- pairing
    def test_pairs_come_from_adjacent_blocks_only(self):
        rows = [row("A1", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B1", "nt", r, 38.0) for r in range(1, 9)]
        rows += [row("A2", "base", r, 41.0) for r in range(1, 9)]
        rows += [row("B2", "nt", r, 39.0) for r in range(1, 9)]
        rows += [row("A1", "base", 20, 40.0)]          # an orphan rep with no B1 partner
        pairs, invalid = analyze.collect(rows)
        self.assertEqual(len(pairs), 16)
        self.assertEqual({p["pair"] for p in pairs if p["block"] == "A1"} -
                         {"A1%d/B1%d" % (i, i) for i in range(1, 9)}, set())

    def test_verdict_keep(self):
        rows = []
        for rep in range(1, 9):
            rows.append(row("A1", "base", rep, 40.0 + rep * 0.05))
            rows.append(row("B1", "nt", rep, 38.0 + rep * 0.05))    # ~5 % faster
            rows.append(row("A2", "base", rep, 41.0 + rep * 0.05))
            rows.append(row("B2", "nt", rep, 38.5 + rep * 0.05))
        self.write_rounds(rows)
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("VERDICT: KEEP", out)
        self.assertIn("pairs: 16 valid", out)

    def test_verdict_rollback_for_a_sub_threshold_gain(self):
        rows = []
        for rep in range(1, 9):
            rows.append(row("A1", "base", rep, 40.0))
            rows.append(row("B1", "nt", rep, 39.9))                 # +0.25 %, under the bar
            rows.append(row("A2", "base", rep, 40.0))
            rows.append(row("B2", "nt", rep, 40.1))                 # slower
        self.write_rounds(rows)
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("VERDICT: ROLLBACK", out)

    def test_large_but_unsigned_result_is_not_kept(self):
        # 14 pairs much faster, 2 much slower: median still > 2 % but the sign test at
        # k=14/16 gives p=0.0021 -> KEEP. Flip it: 8 fast, 8 slow with a big median gain.
        rows = []
        for rep in range(1, 9):
            rows.append(row("A1", "base", rep, 40.0 if rep % 2 else 30.0))
            rows.append(row("B1", "nt", rep, 30.0 if rep % 2 else 40.0))
            rows.append(row("A2", "base", rep, 35.0))
            rows.append(row("B2", "nt", rep, 35.0))
        self.write_rounds(rows)
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("VERDICT: ROLLBACK", out)

    def test_insufficient_pairs_never_yields_keep(self):
        self.write_rounds([row("A1", "base", 1, 40.0), row("B1", "nt", 1, 30.0)])
        rc, out = self.run_cli()                                     # 1 pair < 16 required
        self.assertEqual(rc, 3, out)
        self.assertIn("INSUFFICIENT_PAIRS", out)
        # relax the pair requirement (the rule is unchanged): a single 40/30 pair gives
        # +33 % but p = 1.0, so the sign test refuses it — a big number is not a signal.
        rc, out = self.run_cli("--min-pairs", "1")
        self.assertEqual(rc, 0, out)
        self.assertIn("VERDICT: ROLLBACK", out)
        self.assertIn("one-sided p=0.5", out)          # 1/1 cannot be significant

    def test_invalid_pairs_are_listed_not_silently_dropped(self):
        rows = [row("A1", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B1", "nt", r, 39.0) for r in range(1, 9)]
        rows += [row("A2", "base", r, 40.0) for r in range(1, 8)]
        rows += [row("B2", "nt", r, 39.0) for r in range(1, 8)]
        rows += [row("A1", "base", 9, 40.0, ok=False), row("B1", "nt", 9, 39.0, ok=False)]
        self.write_rounds(rows)
        rc, out = self.run_cli()
        self.assertIn("pairs: 15 valid / 16 required", out)
        self.assertIn("A19/B19", out)
        self.assertIn("row not ok", out)
        self.assertEqual(rc, 3, out)

    def test_dry_run_rows_are_excluded(self):
        rows = [row("A1", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B1", "nt", r, 39.0) for r in range(1, 9)]
        rows += [row("A2", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B2", "nt", r, 39.0) for r in range(1, 9)]
        dry = dict(row("A1", "base", 99, 1.0), dry_run=True)
        self.write_rounds(rows + [dry])
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("rows in the log: 33 (1 dry-run excluded)", out)
        self.assertNotIn("A199/", out)

    def test_missing_rounds_file_refuses(self):
        p = subprocess.run([sys.executable, os.path.join(CAMPAIGN, "analyze.py"),
                            "--results", os.path.join(self.tmp, "nope")],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("REFUSE", p.stdout + p.stderr)

    # ------------------------------------------------------- L1 g2a gate
    def arm_file(self, sha, texts):
        return [{"rep": i + 1, "content": t, "reasoning": "", "finish_reason": "stop",
                 "usage": {"completion_tokens": 3}, "service_program_sha256": sha}
                for i, t in enumerate(texts)]

    def test_g2a_gate_identical_then_different_then_missing(self):
        rows = [row("A1", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B1", "nt", r, 39.0) for r in range(1, 9)]
        rows += [row("A2", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B2", "nt", r, 39.0) for r in range(1, 9)]
        self.write_rounds(rows, {"g2a_base.json": self.arm_file("113c95b7" + "0" * 56,
                                                                ["a", "a", "a"]),
                                 "g2a_nt.json": self.arm_file("2bce232c" + "0" * 56,
                                                              ["a", "a", "a"])})
        g = analyze.g2a_gate(self.results)
        self.assertEqual(g["status"], "IDENTICAL")
        self.assertTrue(g["programs_differ"])
        self.write_rounds(rows, {"g2a_base.json": self.arm_file("113c95b7" + "0" * 56,
                                                                ["a", "a", "a"]),
                                 "g2a_nt.json": self.arm_file("2bce232c" + "0" * 56,
                                                              ["a", "b", "a"])})
        self.assertEqual(analyze.g2a_gate(self.results)["status"], "DIFFERENT")
        os.remove(os.path.join(self.results, "g2a_nt.json"))
        self.assertEqual(analyze.g2a_gate(self.results)["status"], "MISSING")

    def test_verdict_reports_the_l1_gate(self):
        rows = [row("A1", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B1", "nt", r, 38.0) for r in range(1, 9)]
        rows += [row("A2", "base", r, 40.0) for r in range(1, 9)]
        rows += [row("B2", "nt", r, 38.0) for r in range(1, 9)]
        self.write_rounds(rows, {"g2a_base.json": self.arm_file("f" * 64, ["x", "x", "x"]),
                                 "g2a_nt.json": self.arm_file("f" * 64, ["x", "y", "x"])})
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("L1 equivalence (g2a):", out)
        self.assertIn("DIFFERENT", out)


if __name__ == "__main__":
    unittest.main()
