"""End-to-end offline checks against the actual template CLIs."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import harness
from daily import brief
from demo_harness import run_demo
from experiment_lib import latest_run_dir, load_json
from status import show_harness


class HarnessTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=brief.checked(HERE))
        self.addCleanup(folder.cleanup)
        self.root = brief.checked(folder.name)
        self.today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
        self.yesterday = self.today - timedelta(days=1)

    def setup_diary(self):
        with redirect_stdout(io.StringIO()):
            harness.initialize(self.root, "Test", "Asia/Tokyo", self.yesterday)

    def test_init_and_draft_are_non_destructive(self):
        self.setup_diary()
        with self.assertRaises(ValueError):
            harness.initialize(self.root, "New", "UTC", None)
        self.assertEqual(load_json(self.root / "daily.json")["title"], "Test")
        note = harness.draft(self.root, None)
        self.assertEqual(note["date"], str(self.yesterday))
        self.assertFalse(note["summary"])
        self.assertIsNone(note["sync"]["pending"])
        self.assertEqual(list((self.root / "daily-notes").iterdir()), [])
        with self.assertRaises(ValueError):
            harness.draft(self.root, date(2000, 1, 1))

    def test_missing_build_and_missing_writer_are_distinct(self):
        self.setup_diary()
        before = io.StringIO()
        with redirect_stdout(before):
            show_harness(self.root)
        self.assertIn("missing or stale", before.getvalue())
        self.assertIn("Daily note missing", before.getvalue())
        self.assertEqual(brief.build(self.root), (1, [str(self.yesterday)]))
        after = io.StringIO()
        with redirect_stdout(after):
            show_harness(self.root)
        self.assertNotIn("missing or stale", after.getvalue())
        self.assertIn("Daily note missing", after.getvalue())
        page = self.root / "reports/daily/index.html"
        contents = page.read_bytes()
        self.assertEqual(brief.build(self.root, preview=True)[0], 2)
        self.assertEqual(page.read_bytes(), contents)

    def test_links_cannot_redirect_setup_or_output(self):
        other = brief.checked(self.root / "other")
        other.mkdir()
        brief.checked(self.root / "daily-sync").symlink_to(other, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.setup_diary()
        self.assertFalse((self.root / "daily.json").exists())
        self.assertFalse(list(other.iterdir()))

    def test_comparison_added_to_old_run_does_not_change_latest(self):
        parent = brief.checked(self.root / "runs/m/exp001")
        for name, day in [("new", self.today), ("old", self.yesterday)]:
            folder = brief.checked(parent / name)
            folder.mkdir(parents=True)
            brief.checked(folder / "job.json").write_text(
                json.dumps({"started_at": f"{day}T12:34:56+00:00"}), encoding="utf-8"
            )
        brief.checked(parent / "old/comparison.json").write_text("{}", encoding="utf-8")
        self.assertEqual(latest_run_dir(self.root, "m", "exp001"), parent / "new")

    def test_offline_flow_from_raw_csv_to_human_report(self):
        index = run_demo(self.root)
        summary = index.read_text(encoding="utf-8")
        self.assertIn("2.25 → 1.25", summary)
        self.assertIn("改善 2 件　／　悪化 2 件", summary)
        self.assertIn("完走・指標あり 2 件", summary)
        self.assertIn("未解消の注意 1 件", summary)
        self.assertIn("当日プレビュー", summary)
        self.assertFalse((self.root / "reports/daily").exists())
        self.assertEqual(load_json(self.root / "data/interim/eda.json")["train_only"], ["target"])
        for exp, run in (("exp001", "r1"), ("exp002", "r2")):
            folder = self.root / "runs/m" / exp / run
            job = load_json(folder / "job.json")
            self.assertEqual(job["decision"], "pass")
            self.assertIsNone(job["git_commit"])
            self.assertTrue((folder / "artifacts/submission.csv").is_file())
        result = subprocess.run(
            [sys.executable, "-B", "scripts/status.py"], cwd=self.root,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True,
            check=True, text=True,
        )
        self.assertIn("PAIRED", result.stdout)
        self.assertRegex(result.stdout, r"exp002.*completed.*pass.*yes")
        report = (self.root / "EXPERIMENT_REPORT.md").read_text(encoding="utf-8")
        self.assertIn("runs/m/exp002/r2/comparison.json", report)
        # Broken comparisons must leave the rest of the report readable.
        path = brief.checked(self.root / "runs/m/exp002/r2/comparison.json")
        path.write_text("{", encoding="utf-8")
        self.assertTrue(brief.build(self.root, preview=True)[1])
        self.assertIn("比較結果を確認できません", index.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
