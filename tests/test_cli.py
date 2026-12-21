"""End-to-end smoke tests for the CLI, run as a subprocess.

Each test gets a throwaway database path and a throwaway HOME, so nothing is
written outside the temporary directory.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.db_path = self.tmp / "data" / "study.db"

        self.env = os.environ.copy()
        self.env["STUDY_TRACKER_DB"] = str(self.db_path)
        self.env["HOME"] = str(self.home)
        self.env["USERPROFILE"] = str(self.home)
        self.env["PYTHONPATH"] = str(ROOT)
        self.env["PYTHONIOENCODING"] = "utf-8"

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "study", *args],
            cwd=str(ROOT),
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def assert_ok(self, result: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
        self.assertEqual(
            result.returncode,
            0,
            msg=f"command failed\nstdout: {result.stdout}\nstderr: {result.stderr}",
        )
        return result


class CliSmokeTests(CliTestCase):
    def test_help_and_version(self):
        help_result = self.assert_ok(self.run_cli("--help"))
        self.assertIn("init", help_result.stdout)
        self.assertIn("review", help_result.stdout)

        version = self.assert_ok(self.run_cli("--version"))
        self.assertIn("0.1.0", version.stdout)

    def test_end_to_end_workflow(self):
        init = self.assert_ok(self.run_cli("init"))
        self.assertIn("Initialised database", init.stdout)
        self.assertTrue(self.db_path.exists())

        add = self.assert_ok(self.run_cli("add", "What is 2+2?", "4", "--deck", "math", "--tags", "arithmetic"))
        self.assertIn("Added card #1 to deck 'math'", add.stdout)

        listing = self.assert_ok(self.run_cli("list"))
        self.assertIn("What is 2+2?", listing.stdout)
        self.assertIn("[math]", listing.stdout)
        self.assertIn("arithmetic", listing.stdout)

        nxt = self.assert_ok(self.run_cli("next"))
        self.assertIn("What is 2+2?", nxt.stdout)

        review = self.assert_ok(self.run_cli("review", "--rating", "5"))
        self.assertIn("Reviewed 1 card(s).", review.stdout)
        self.assertIn("next review in 1 day(s)", review.stdout)

        after = self.assert_ok(self.run_cli("next"))
        self.assertIn("Nothing due right now", after.stdout)

        stats = self.assert_ok(self.run_cli("stats"))
        self.assertIn("Cards:       1", stats.stdout)
        self.assertIn("Reviews:     1", stats.stdout)
        self.assertIn("100.0%", stats.stdout)
        self.assertIn("Forecast", stats.stdout)

        csv_path = self.tmp / "export.csv"
        export = self.assert_ok(self.run_cli("export", str(csv_path)))
        self.assertIn("Exported 1 card(s)", export.stdout)
        self.assertEqual(csv_path.read_text(encoding="utf-8").splitlines()[0], "front,back,tags")

        imported = self.assert_ok(self.run_cli("import", str(csv_path), "--deck", "copy"))
        self.assertIn("Imported 1 card(s) into deck 'copy'", imported.stdout)

        copied = self.assert_ok(self.run_cli("list", "--deck", "copy"))
        self.assertIn("What is 2+2?", copied.stdout)
        self.assertNotIn("[math]", copied.stdout)

    def test_db_flag_overrides_the_environment(self):
        other = self.tmp / "flag" / "other.db"
        result = self.assert_ok(self.run_cli("--db", str(other), "init"))
        self.assertIn(str(other), result.stdout)
        self.assertTrue(other.exists())
        self.assertFalse(self.db_path.exists())

    def test_empty_database_messages(self):
        self.assert_ok(self.run_cli("init"))
        self.assertIn("No cards yet", self.assert_ok(self.run_cli("list")).stdout)
        self.assertIn("No cards due for review", self.assert_ok(self.run_cli("review", "--rating", "5")).stdout)
        self.assertIn("Nothing scheduled", self.assert_ok(self.run_cli("next")).stdout)

    def test_import_missing_file_exits_with_error(self):
        self.assert_ok(self.run_cli("init"))
        result = self.run_cli("import", str(self.tmp / "missing.csv"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("error:", result.stderr)

    def test_invalid_csv_exits_with_error(self):
        self.assert_ok(self.run_cli("init"))
        bad = self.tmp / "bad.csv"
        bad.write_text("question,answer\na,b\n", encoding="utf-8")
        result = self.run_cli("import", str(bad))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing required column", result.stderr)

    def test_invalid_rating_is_rejected_by_argparse(self):
        self.assert_ok(self.run_cli("init"))
        result = self.run_cli("review", "--rating", "9")
        self.assertEqual(result.returncode, 2)

    def test_default_database_path_uses_home(self):
        env = dict(self.env)
        env.pop("STUDY_TRACKER_DB")
        result = subprocess.run(
            [sys.executable, "-m", "study", "init"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        created = self.home / ".study-tracker" / "study.db"
        self.assertTrue(created.exists(), msg=result.stdout)


if __name__ == "__main__":
    unittest.main()
