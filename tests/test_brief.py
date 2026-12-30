"""Offline tests. Run with python3 -IB tests/test_brief.py."""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from daily import brief
from daily.dispatch_guard import demo


class DailyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=brief.checked(brief.HERE))
        self.addCleanup(tmp.cleanup)
        self.project = brief.checked(tmp.name)
        self.notes = brief.checked(self.project / "daily-notes")
        self.notes.mkdir()
        self.out = self.project / "reports/daily"
        self.write("daily.json", {"title": "Test", "timezone": "Asia/Tokyo",
                                  "start": "2026-10-03", "end": "2026-10-05"})

    def write(self, name, data):
        path = brief.checked(self.project / name)
        brief.checked(path.parent).mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def sync(self, day, **fields):
        return {"observed_at": day + "T23:55:00+09:00", "last_success": day + "T23:54:00+09:00",
                "approval_observed_at": day + "T23:54:00+09:00", "approval": "ok", "pending": 0,
                "unmatched": 0, "missing_results": 0, **fields}

    def note(self, day, **fields):
        record = dict(date=day, title="Test", summary="Summary", facts=[["1", "Test"]],
                      author="writer", changed="変更なし", sync=self.sync(day),
                      alternative=dict(idea="Alternative", main_gpu_hours=0, other_gpu_hours=0),
                      work=["Work"], lesson=["Why?", "Because."], blocker="Waiting",
                      next="Analysis", sources=[["Record", "daily.json"]])
        self.write(f"daily-notes/{day}.json", {**record, **fields})

    def question(self, key):
        return dict(id=key, blocks=[], due="2026-10-09T13:00:00+09:00", question=f"Action {key}?", options="A/B",
                    recommend="A", fallback="Wait")

    def test_carry_forward_and_explicit_resolution(self):
        self.note("2026-10-03", decisions=[self.question("D1")])
        self.write("response.json", {"decision": "Declined"})
        self.note("2026-10-05", resolved={"D1": dict(by="human", decision="Declined", evidence="response.json")})
        self.assertEqual(brief.build(self.project), (3, ["2026-10-04"]))
        middle = (self.out / "2026-10-04.html").read_text()
        self.assertIn("Action D1?", middle)
        self.assertIn("解説が届いていません", middle)
        last = (self.out / "2026-10-05.html").read_text()
        self.assertNotIn('class="ask"', last)
        self.assertIn("解決した判断", last)
        self.assertIn("Declined", last)
        self.note("2026-10-04")
        self.assertEqual(brief.build(self.project), (3, []))
        self.assertIn("Action D1?", (self.out / "2026-10-04.html").read_text())

    def test_input_escaped_and_checks_explicit(self):
        self.note("2026-10-03", summary="<script>oops</script>")
        brief.build(self.project)
        html = (self.out / "2026-10-03.html").read_text()
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertEqual(html.count("確認記録がありません"), 5)

    def test_priority_and_overflow(self):
        questions = [self.question(str(n)) for n in range(5)]
        questions[-1]["priority"] = 1
        self.note("2026-10-03", decisions=questions)
        brief.build(self.project)
        html = (self.out / "2026-10-03.html").read_text()
        self.assertLess(html.index("Action 4?"), html.index("Action 0?"))
        self.assertEqual(html.split("<details>")[0].count('class="ask"'), 3)
        self.assertIn("ほか 2 件", html)

    def test_bad_decision_ids_keep_last_known_ledger(self):
        self.note("2026-10-03", decisions=[self.question("D1")])
        self.note("2026-10-05")
        for updates in ({"resolved": {"unknown": "Closed"}}, {"decisions": [self.question("D1")]}):
            with self.subTest(updates=updates):
                self.note("2026-10-04", **updates)
                self.assertEqual(brief.build(self.project), (3, ["2026-10-04"]))
                self.assertIn("判断依頼の形式エラー", self.page(4))
                self.assertIn("Action D1?", self.page(5))

    def page(self, day=None):
        return (self.out / (f"2026-10-{day:02d}.html" if day else "index.html")).read_text()

    def test_broken_day_does_not_lose_other_days(self):
        self.note("2026-10-03", decisions=[self.question("D1")])
        self.note("2026-10-05", title="Latest")
        self.write("daily-sync/2026-10-04.json", self.sync("2026-10-04", pending=8))
        for raw in (b"{", b"\xff", b"null", b'{"title":"\\ud800"}'):
            with self.subTest(raw=raw):
                brief.checked(self.notes / "2026-10-04.json").write_bytes(raw)
                self.assertEqual(brief.build(self.project), (3, ["2026-10-04"]))
                self.assertIn("日報の形式エラー", self.page(4))
                self.assertIn("未反映 8 件", self.page(4))
                self.assertIn("Action D1?", self.page(5))
                self.assertIn("Latest", self.page())
                self.assertIn("要確認　日報の形式エラー", self.page())

    def test_lost_reference_and_bad_layer_are_isolated(self):
        self.note("2026-10-03", sources=[["Old result", "moved.json"]])
        self.note("2026-10-04", review={"metric": {"status": "bad", "reason": "Oops"}})
        self.note("2026-10-05")
        self.assertEqual(brief.build(self.project), (3, ["2026-10-03", "2026-10-04"]))
        self.assertIn("リンク切れ・参照不可", self.page(3))
        self.assertNotIn('href="../../moved.json"', self.page(3))
        self.assertIn("点検状態または理由の形式が不正", self.page(4))
        for day in (3, 4, 5):
            self.assertIn("今日の解説", self.page(day))

    def test_changed_is_required(self):
        self.note("2026-10-03", changed={"before": "A", "after": "B", "reason": "New <data>"})
        self.note("2026-10-04", changed={"before": "A"})
        self.note("2026-10-05")
        self.assertEqual(brief.build(self.project), (3, ["2026-10-04"]))
        self.assertIn("A → B", self.page(3))
        self.assertIn("New &lt;data&gt;", self.page(3))
        self.assertIn("日報の形式エラー", self.page(4))
        self.assertIn("変更なし", self.page())

    def test_sample_shows_unfinished_and_cross_midnight_attempts(self):
        self.write("daily.json", {**brief.read(self.project / "daily.json"), "sample": True})
        self.write("runs/exp001/a/job.json", dict(started_at="2026-10-03T15:00:00Z"))
        self.write("runs/exp002/a/job.json", dict(started_at="2026-10-03T14:59:00Z",
                                                 ended_at="2026-10-05T00:30:00+09:00", exit_code=1))
        for d in (3, 4, 5):
            self.note(f"2026-10-0{d}")
        self.assertEqual(brief.build(self.project), (3, []))
        self.assertIn("終了記録なし 1 件", self.page(3))
        self.assertIn("終了記録なし 2 件", self.page(4))
        self.assertIn("最古の開始 2026-10-03 23:59", self.page(4))
        for html in (self.page(), self.page(5)):
            self.assertIn("過去の記録から再構成", html)
            self.assertIn("開始済み・終了記録なし 1 件", html)
            self.assertIn("最古の開始 2026-10-04 00:00", html)
            self.assertIn("失敗 1 件", html)
            self.assertNotIn("実行中", html)

    def test_sync_invalid_unknown_and_stale_approval(self):
        self.note("2026-10-03", sync=None)
        self.note("2026-10-04", sync=self.sync("2026-10-04", pending=True))
        self.note("2026-10-05", sync=self.sync("2026-10-05", approval_observed_at="2026-10-05T23:40:00+09:00"))
        self.assertEqual(len(brief.build(self.project)[1]), 3)
        self.assertIn("未反映 未確認", self.page(3))
        self.assertIn("承認源 未確認", self.page(4))
        self.assertIn("承認源 観測が古い", self.page())
        self.assertNotIn("観測時に有効", self.page(5))
        # Never fall back to a good narrative if the independent snapshot is broken.
        self.note("2026-10-05")
        self.write("daily-sync/2026-10-05.json", {})
        brief.build(self.project)
        self.assertIn("承認源 未確認", self.page())
        self.assertIn("入力を要確認　3 日", self.page())

    def test_only_future_jobs_and_unreadable_board_do_not_imply_normal(self):
        self.write("runs/exp001/a/job.json", dict(started_at="2026-10-05T10:00:00+09:00"))
        self.note("2026-10-03")
        self.note("2026-10-04", sync=self.sync("2026-10-04", board_ok=False, pending=0))
        brief.build(self.project)
        self.assertIn("未確認（実行記録なし）", self.page(3))
        self.assertNotIn("観測時点で警告なし", self.page(3))
        self.assertIn("看板の同期失敗", self.page(4))
        self.assertIn("未反映 未確認", self.page(4))
        self.assertIn("承認源 観測時に有効", self.page(4))

    def test_three_days_absent_and_combined_incident_reach_index(self):
        example = brief.ROOT / "examples" / "incident"
        self.write("daily.json", brief.read(example / "daily.json"))
        note_path = "daily-notes/2026-10-02.json"
        note = brief.read(example / note_path)
        note["sources"] = [["Test", "daily.json"]]
        self.write(note_path, note)
        for path in ("daily-sync/2026-10-05.json", "runs/g/exp001/example/job.json"):
            self.write(path, brief.read(example / path))
        self.assertEqual(brief.read(example / "daily-sync/2026-10-05.json"), demo()["sync"])
        self.assertEqual(brief.build(self.project), (4, ["2026-10-03", "2026-10-04", "2026-10-05"]))
        for html in (self.page(), self.page(5)):
            for word in ("解説が届いていません", "看板の同期失敗", "承認源 読取不能", "未反映 未確認",
                         "受理未照合 1 件", "集計漏れ 1 件", "終了記録なし 1 件",
                         "新規投入 0 件", "手元の分析 継続可", "未解消の注意 1 件",
                         "期限超過", "保留中の計画　P1、P2"):
                self.assertIn(word, html)
        self.assertIn("未決 5 件", self.page())
        self.assertIn("2026-10-05.html#decisions", self.page())
        self.assertIn("ほか 2 件", self.page(5))
        self.assertIn("R-01", self.page(5))
        self.assertLess(self.page(5).index("D-01"), self.page(5).index("D-02"))

    def test_many_comparisons_remain_available_when_note_is_missing(self):
        for i in range(5):
            run = f"m/exp001/r{i}"
            self.write(f"runs/{run}/job.json", dict(
                finished_at="2026-10-05T10:00:00Z", state="completed", returncode=0))
            self.write(f"runs/{run}/metrics.json", {"metrics": {"mae": 1}})
            self.write(f"runs/{run}/comparison.json", dict(
                candidate=run, baseline="m/exp000/b", metric="mae", direction="minimize",
                improved=2, worsened=1, unchanged=1, n=4, baseline_score=2, candidate_score=1))
        brief.build(self.project)
        index = self.page()
        self.assertIn("解説が届いていません", index)
        self.assertEqual(index.split("<details>")[0].count("改善 2 件"), 3)
        self.assertIn("ほか 2 件の比較", index)
        self.assertEqual(index.count("改善 2 件"), 5)

    def test_counts_both_formats_with_local_priority_and_jst_boundary(self):
        job = dict(finished_at="2026-10-03T15:00:00Z", returncode=0, state="completed")
        self.write("runs/g/exp001/test/job.json", job)
        self.write("runs/g/exp001/test/metrics.json", {"metrics": {"score": 0}})
        self.write("results/g/exp001/test/job.json", {**job, "returncode": 1})
        self.write("runs/exp002/test/job.json", dict(ended_at="2026-10-03T14:59:59Z", exit_code=1))
        self.write("runs/exp003/test/job.json", job)
        self.write("runs/exp004/test/job.json", {**job, "finished_at": "unknown"})
        self.write("results/l/exp029/test/job.json", {"apiVersion": "batch/v1", "kind": "Job"})
        counts, errors = brief.job_counts(self.project, ZoneInfo("Asia/Tokyo"))
        self.assertEqual(counts[date(2026, 10, 3)], {"失敗": 1})
        self.assertEqual(counts[date(2026, 10, 4)], {"完走・指標あり": 1, "要照合": 1})
        self.assertEqual(errors, 1)

    def test_idempotence_and_boundaries(self):
        brief.build(self.project)
        mtimes = {path: path.stat().st_mtime_ns for path in self.out.iterdir()}
        self.assertEqual(len(mtimes), 4)
        brief.build(self.project)
        self.assertEqual(mtimes, {path: path.stat().st_mtime_ns for path in self.out.iterdir()})
        with self.assertRaises(ValueError):
            brief.save(self.project / "daily.json", brief.MARK)
        with self.assertRaises(ValueError):
            brief.checked(brief.ROOT.parent)
        link = brief.checked(self.project / "alias")
        link.symlink_to(self.out, target_is_directory=True)
        with self.assertRaises(ValueError):
            brief.checked(link / "file")


if __name__ == "__main__":
    unittest.main()
