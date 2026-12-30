"""Offline, synthetic tests for submission recommendations. No live quota or uploads."""

import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from submission_review import review  # noqa: E402

RULE = dict(dataset="toy", split="v1", truth="v1", evaluator="v1", metric="mae",
            direction="minimize", aggregation="mean", n_units=2)
CANDIDATE = "m/exp002/r2"
NOW = "2027-01-01T07:00:00+09:00"


class SubmissionReviewTest(unittest.TestCase):
    def setUp(self):
        self.assertEqual(HERE.resolve(), HERE)
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.assertEqual(self.root.resolve(), self.root)
        self.policy = dict(method="file", daily_limit=5, reset_jst="09:00",
                           deadline="2027-01-30T23:59:00+00:00", metric="mae",
                           direction="minimize", minimum_gain=0.0)
        artifact = "submissions/example.csv"
        digest = hashlib.sha256(self.write(artifact, "id,value\nx,1\n").read_bytes()).hexdigest()
        self.entry = dict(run=CANDIDATE, purpose="rank", minutes=5, validated=True,
                          rank_reason="過去の同条件で公開スコアと連動", artifact=artifact,
                          sha256=digest)
        self.snapshot = dict(competition="demo", method="file", remaining=1, used=4,
                             reserved=0, reconciled=True, submitted=[], candidates=[self.entry])
        self.run_data("m/exp001/r1", 1.0)
        self.run_data(CANDIDATE, 0.5)

    def write(self, name, payload):
        path = self.root / name
        self.assertEqual(path.resolve(), path)
        self.assertTrue(path.is_relative_to(self.root))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        return path

    def run_data(self, run, score, **rule):
        env, exp, run_id = run.split("/")
        job = dict(environment=env, experiment=exp, run_id=run_id,
                   state="completed", returncode=0, decision="pass")
        self.write(f"runs/{run}/job.json", job)
        self.write(f"runs/{run}/metrics.json", {"metrics": {"mae": score}})
        self.write(f"runs/{run}/evaluation.json", RULE | rule)

    def proposals(self, now=NOW, **changes):
        config = '[project]\ncompetition = "demo"\n[submission]\n'
        config += "".join(f"{k} = {json.dumps(v)}\n" for k, v in self.policy.items())
        self.write("configs/default.toml", config)
        self.write("submissions/review.json", dict(self.snapshot, observed_at=now) | changes)
        return [s for s in review(self.root, datetime.fromisoformat(now)) if s.startswith("提案 ")]

    def test_reset_is_0900_jst_not_local_midnight(self):
        self.assertTrue(self.proposals("2027-01-01T23:59:00+09:00"))
        self.assertTrue(self.proposals("2027-01-02T00:01:00+09:00",
                                       observed_at="2027-01-01T23:59:00+09:00"))
        self.assertTrue(self.proposals("2027-01-02T08:54:00+09:00"))
        self.assertFalse(self.proposals("2027-01-02T08:55:00+09:00"))
        self.assertFalse(self.proposals("2027-01-02T00:00:00+00:00",
                                        observed_at="2027-01-02T08:59:00+09:00"))
        self.assertTrue(self.proposals("2027-01-02T00:00:00+00:00"))

    def test_custom_reset_and_earlier_deadline(self):
        self.policy["reset_jst"] = "07:05"
        self.assertFalse(self.proposals())
        self.policy["reset_jst"] = "09:00"
        self.policy["deadline"] = "2026-12-31T22:04:00+00:00"
        self.assertFalse(self.proposals())
        self.assertFalse(self.proposals("2027-01-01T07:05:00+09:00"))

    def test_quota_history_and_competition(self):
        for changes in (dict(competition="other"), dict(method="notebook"), dict(reconciled=False),
                        dict(reserved=1), dict(used=5, remaining=0), dict(remaining=2),
                        dict(submitted=[self.entry["sha256"]]), dict(remaining=True),
                        dict(observed_at="2027-01-01T07:01:00+09:00")):
            with self.subTest(changes=changes):
                self.assertFalse(self.proposals(**changes))

    def test_duplicate_cannot_spend_two_slots(self):
        self.assertEqual(len(self.proposals(remaining=2, used=3,
                                            candidates=[self.entry, self.entry])), 1)

    def test_unvalidated_or_changed_artifact(self):
        self.entry["validated"] = False
        self.assertFalse(self.proposals())
        self.entry["validated"] = True
        self.write(self.entry["artifact"], "id,value\nx,99\n")
        self.assertFalse(self.proposals())

    def test_best_of_all_comparable_runs_and_minimum_gain(self):
        self.run_data("l/exp000/r0", 0.4)
        self.assertFalse(self.proposals())
        self.run_data("l/exp000/r0", 0.4, split="unrelated")
        self.assertTrue(self.proposals())
        self.policy["minimum_gain"] = 0.6
        self.assertFalse(self.proposals())
        self.policy["minimum_gain"] = 0.5
        self.assertTrue(self.proposals())
        self.entry["rank_reason"] = "  "
        self.assertFalse(self.proposals())

    def test_maximize_requires_strict_improvement(self):
        self.policy["direction"] = "maximize"
        self.run_data("m/exp001/r1", 1.0, direction="maximize")
        for score, expected in [(0.9, False), (1.0, False), (1.1, True)]:
            self.run_data(CANDIDATE, score, direction="maximize")
            self.assertEqual(bool(self.proposals()), expected)

    def test_validation_can_be_worse_with_a_decision_plan(self):
        self.run_data(CANDIDATE, 2.0)
        self.assertFalse(self.proposals())
        self.entry.update(purpose="validation", hypothesis="公式とローカルの採点が一致する",
                          expected="スコア2.0", action="不一致なら評価器を点検、一致なら比較基準に採用")
        self.entry.pop("rank_reason")
        self.assertTrue(self.proposals())
        for field in ("hypothesis", "expected", "action"):
            with self.subTest(field=field):
                self.assertFalse(self.proposals(candidates=[self.entry | {field: ""}]))

    def test_missing_or_malformed_input_is_not_a_proposal(self):
        now = datetime.fromisoformat(NOW)
        self.assertFalse(any(s.startswith("提案 ") for s in review(self.root, now)))
        self.assertTrue(self.proposals())
        self.write("submissions/review.json", "{")
        self.assertFalse(any(s.startswith("提案 ") for s in review(self.root, now)))

    def test_explicit_reset_and_stale_observation(self):
        self.policy["reset_jst"] = "explicit"
        later = "2027-01-01T07:30:00+09:00"
        self.assertTrue(self.proposals(next_reset=later))
        self.assertFalse(self.proposals())
        self.assertFalse(self.proposals(next_reset=later, observed_at="2027-01-01T06:40:00+09:00"))
        self.assertFalse(self.proposals(next_reset="2027-01-01T07:05:00+09:00"))

    def test_notebook_version_or_agent_replacement_required(self):
        self.policy["method"] = "notebook"
        self.assertFalse(self.proposals(method="notebook"))
        self.entry.update(version="demo", version_number=4, output="result.csv")
        self.assertTrue(self.proposals(method="notebook"))
        self.assertFalse(self.proposals(method="notebook", submitted=["demo/v4/result.csv"]))
        self.policy["method"] = "agent"
        self.assertFalse(self.proposals(method="agent"))
        self.entry["replacement"] = "初回、入替なし"
        self.assertTrue(self.proposals(method="agent"))

    def test_digest_case_and_metric_contract(self):
        self.assertFalse(self.proposals(submitted=[self.entry["sha256"].upper()]))
        self.assertFalse(self.proposals(submitted=["unknown"]))
        self.policy["metric"] = "total"
        for run, mean in (("m/exp001/r1", 1), (CANDIDATE, 0.5)):
            self.write(f"runs/{run}/metrics.json", {"metrics": {"mae": mean, "total": mean * 2}})
        self.assertFalse(self.proposals())
        self.policy["unit_mean_metric"] = "mae"
        self.assertTrue(self.proposals())
        self.write(f"runs/{CANDIDATE}/metrics.json", {"metrics": {"mae": 0.5, "total": 0.4}})
        self.assertFalse(self.proposals())

    def test_gain_boundary_and_aggregate_time(self):
        self.policy["minimum_gain"] = 0.1
        self.run_data("m/exp001/r1", 0.3)
        self.run_data(CANDIDATE, 0.2)
        self.assertTrue(self.proposals())
        extra = self.write("submissions/second.csv", "id,value\nx,3\n")
        second = self.entry | dict(purpose="validation", hypothesis="仮説", expected="予想",
                                   action="次の判断", artifact="submissions/second.csv",
                                   sha256=hashlib.sha256(extra.read_bytes()).hexdigest())
        self.assertEqual(len(self.proposals("2027-01-01T08:51:00+09:00", remaining=2, used=3,
                                            candidates=[self.entry, second])), 1)
        self.assertEqual(len(self.proposals(remaining=2, used=3, candidates=[self.entry, second])), 2)
