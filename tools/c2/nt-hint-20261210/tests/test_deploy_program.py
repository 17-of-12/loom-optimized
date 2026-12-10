#!/usr/bin/env python3
"""tests/test_deploy_program.py — provenance and refusal rules of the deployer.

The deployer is the only thing allowed to write the live program file, so its tests are the
proof that (a) only pre-registered bytes can be deployed, (b) the production backup can
never be silently overwritten by a variant, and (c) a half-finished deployment blocks the
next one. Live-card checks are opt-in via LOOM_TEST_LIVE=1 so the suite is runnable
anywhere; with it set, the live program sha must equal the pre-registered base sha.
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(CAMPAIGN, "work", "harness"))
import deploy_program as dp  # noqa: E402


class TestDeployProgram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntest-deploy-")
        # module-level paths are patched per test; nothing here touches the real work/ tree
        self._saved = (dp.VARIANTS, dp.BACKUP_FILE, dp.BACKUP_META, dp.LOCK, dp.DEPLOY_LOG)

    def tearDown(self):
        (dp.VARIANTS, dp.BACKUP_FILE, dp.BACKUP_META, dp.LOCK, dp.DEPLOY_LOG) = self._saved
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(text)
        return p

    def test_cli_selftest(self):
        p = subprocess.run([sys.executable,
                            os.path.join(CAMPAIGN, "work", "harness", "deploy_program.py"),
                            "selftest"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("PASS", p.stdout + p.stderr)

    def test_sha256_file_matches_hashlib(self):
        f = self.write("x.bin", "hello loom")
        self.assertEqual(dp.sha256_file(f), hashlib.sha256(b"hello loom").hexdigest())

    def test_variant_registry_matches_the_pre_registered_document(self):
        """PREGISTER.md §2 is the contract; the code's registry must say the same thing."""
        doc = open(os.path.join(CAMPAIGN, "records", "PREGISTER.md")).read()
        for arm in ("base", "nt"):
            self.assertIn(dp.VARIANTS[arm][1], doc,
                          "PREGISTER.md does not record the sha the code deploys for %s" % arm)
            rel = os.path.relpath(dp.VARIANTS[arm][0], CAMPAIGN)
            self.assertTrue(os.path.abspath(dp.VARIANTS[arm][0]) in doc or ("`%s`" % rel) in doc,
                            "PREGISTER.md does not record the file the code deploys for %s" % arm)

    def test_unknown_variant_is_refused(self):
        p = subprocess.run([sys.executable,
                            os.path.join(CAMPAIGN, "work", "harness", "deploy_program.py"),
                            "deploy", "--variant", "banana"], capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("invalid choice", p.stdout + p.stderr)

    def test_deploy_refuses_a_file_that_is_not_the_registered_bytes(self):
        good = self.write("nt/llm.loom", "the pre-registered nt bytes")
        dp.VARIANTS = dict(dp.VARIANTS,
                           nt=(good, hashlib.sha256(b"different bytes").hexdigest()))
        dp.LOCK = os.path.join(self.tmp, "work/deploy.lock")
        with self.assertRaises(SystemExit) as ctx:
            dp.deploy("nt", quiet=True)
        self.assertIn("REFUSE", str(ctx.exception))
        self.assertIn("!= pre-registered", str(ctx.exception))
        self.assertFalse(os.path.exists(dp.LOCK), "a refused deploy must not leave a lock")

    def test_deploy_refuses_when_the_backup_provenance_is_broken(self):
        good = self.write("base/llm.loom", "production bytes")
        dp.VARIANTS = dict(dp.VARIANTS, base=(good, hashlib.sha256(b"production bytes").hexdigest()))
        dp.BACKUP_FILE = self.write("backup/llm.loom", "someone else's file")
        dp.BACKUP_META = os.path.join(self.tmp, "backup/live-program.json")   # missing
        dp.LOCK = os.path.join(self.tmp, "work/deploy.lock")
        with self.assertRaises(SystemExit) as ctx:
            dp.deploy("base", quiet=True)
        self.assertIn("refusing to guess provenance", str(ctx.exception))

    def test_backup_never_overwritten_by_a_variant(self):
        # the meta says the backup is X, the file on disk is Y: provenance is broken.
        dp.BACKUP_FILE = self.write("backup/llm.loom", "production bytes")
        dp.BACKUP_META = self.write("backup/live-program.json", __import__("json").dumps(
            {"sha256": hashlib.sha256(b"something else entirely").hexdigest(), "path": "/x",
             "host": "h", "saved_utc": "t", "bytes": 1}))
        with self.assertRaises(SystemExit) as ctx:
            dp.backup_live()
        self.assertIn("REFUSE", str(ctx.exception))
        self.assertEqual(open(dp.BACKUP_FILE).read(), "production bytes",
                         "a refused backup must not rewrite the file")

    def test_lock_blocks_a_second_deployment(self):
        good = self.write("nt/llm.loom", "the pre-registered nt bytes")
        dp.VARIANTS = dict(dp.VARIANTS, nt=(good, hashlib.sha256(b"the pre-registered nt bytes").hexdigest()))
        dp.BACKUP_FILE = self.write("backup/llm.loom", "x")
        dp.BACKUP_META = self.write("backup/live-program.json", __import__("json").dumps(
            {"sha256": hashlib.sha256(b"x").hexdigest(), "path": "/x", "host": "h",
             "saved_utc": "t", "bytes": 1}))
        dp.LOCK = os.path.join(self.tmp, "work/deploy.lock")
        os.makedirs(os.path.dirname(dp.LOCK), exist_ok=True)
        open(dp.LOCK, "w").write("deploying nt 4242\n")
        with self.assertRaises(SystemExit) as ctx:
            dp.deploy("nt", quiet=True)
        self.assertIn("deployment in flight", str(ctx.exception))

    @unittest.skipUnless(os.environ.get("LOOM_TEST_LIVE") == "1",
                         "set LOOM_TEST_LIVE=1 to check the live card (SSH + 8402)")
    def test_live_program_matches_the_pre_registered_base(self):
        sha, _ = dp.read_live_sha()
        self.assertEqual(sha, dp.VARIANTS["base"][1])

    @unittest.skipUnless(os.environ.get("LOOM_TEST_LIVE") == "1",
                         "set LOOM_TEST_LIVE=1 to check the live card (SSH + 8402)")
    def test_live_service_serves_a_model_and_completes(self):
        rec = dp.verify("base", quiet=True)
        self.assertTrue(rec["models"])
        self.assertTrue(rec["completion"]["completion_chars"] > 0)


if __name__ == "__main__":
    unittest.main()
