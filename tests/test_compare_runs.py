from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from compare_runs import checked, compare_runs  # noqa: E402

BASE = "m/exp001/r1"
CANDIDATE = "m/exp002/r2"
RULE = {
    "dataset": "mini",
    "split": "v1",
    "truth": "labels",
    "evaluator": "v1",
    "metric": "mae",
    "direction": "minimize",
    "aggregation": "mean",
    "n_units": 4,
}


class CompareRunsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=checked(Path(__file__).absolute().parent))
        self.addCleanup(tmp.cleanup)
        self.root = checked(Path(tmp.name))
        self.output = self.root / "runs" / CANDIDATE / "comparison.json"
        self.fixture(BASE, "a,0,1\nb,0,2\nc,1,1\nd,1,0\n", 1.0)
        self.fixture(CANDIDATE, "d,1,1\nb,0,0\na,0,0\nc,1,1\n", 0.5)

    def write(self, run, name, data):
        path = checked(self.root / "runs" / run / name)
        checked(path.parent).mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def fixture(self, run, rows, score):
        env, exp, run_id = run.split("/")
        job = dict(environment=env, experiment=exp, run_id=run_id, state="completed", returncode=0)
        self.write(run, "job.json", job)
        self.write(run, "evaluation.json", RULE)
        self.write(run, "metrics.json", {"metrics": {"mae": score}})
        self.write(run, "artifacts/units.csv", "id,fold,score\n" + rows)

    def test_minimize_matches_by_id_and_is_idempotent(self):
        result = compare_runs(self.root, BASE, CANDIDATE)
        self.assertEqual(result["mean_delta"], -0.5)
        self.assertEqual((result["improved"], result["worsened"], result["unchanged"]), (2, 1, 1))
        self.assertEqual(json.loads(self.output.read_text()), result)
        modified = self.output.stat().st_mtime_ns
        self.assertEqual(compare_runs(self.root, BASE, CANDIDATE), result)
        self.assertEqual(self.output.stat().st_mtime_ns, modified)
        self.fixture("m/exp003/r3", "a,0,1\nb,0,2\nc,1,1\nd,1,0\n", 1.0)
        with self.assertRaisesRegex(ValueError, "refusing"):
            compare_runs(self.root, "m/exp003/r3", CANDIDATE)
        self.assertEqual(json.loads(self.output.read_text()), result)

    def test_maximize_preserves_signed_delta(self):
        for name in (BASE, CANDIDATE):
            self.write(name, "evaluation.json", dict(RULE, direction="maximize"))
        result = compare_runs(self.root, BASE, CANDIDATE)
        self.assertEqual(result["mean_delta"], -0.5)
        self.assertEqual((result["improved"], result["worsened"]), (1, 2))

    def test_invalid_ids_folds_counts_and_scores(self):
        for row in ("", "a,1,1", "e,1,1", "d,0,1", ",1,1", "d,,1", "d,1,nan", "d,1,inf"):
            with self.subTest(row=row):
                rows = "id,fold,score\na,0,0\nb,0,0\nc,1,1\n" + row
                self.write(CANDIDATE, "artifacts/units.csv", rows)
                with self.assertRaises(ValueError):
                    compare_runs(self.root, BASE, CANDIDATE)
                self.assertFalse(self.output.exists())

    def test_job_and_evaluation_mismatches(self):
        job = json.loads((self.output.parent / "job.json").read_text())
        for name, data in (
            ("job.json", dict(job, state="failed")),
            ("job.json", dict(job, returncode=1)),
            ("job.json", dict(job, environment="l")),
            ("metrics.json", {"metrics": {"mae": 0.8}}),
            ("evaluation.json", dict(RULE, truth="changed")),
            ("evaluation.json", dict(RULE, budget=2)),
            ("evaluation.json", dict(RULE, aggregation="sum")),
            ("evaluation.json", dict(RULE, n_units=0)),
        ):
            with self.subTest(name=name, data=data):
                self.fixture(CANDIDATE, "d,1,1\nb,0,0\na,0,0\nc,1,1\n", 0.5)
                self.write(CANDIDATE, name, data)
                with self.assertRaises(ValueError):
                    compare_runs(self.root, BASE, CANDIDATE)
                self.assertFalse(self.output.exists())

    def test_rejects_traversal_and_output_link(self):
        for candidate in (BASE, "m/exp001/..", "m/../r1", "../exp001/r1", "/m/exp001/r1"):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                compare_runs(self.root, BASE, candidate)
        target = checked(self.root / "outside-run.json")
        checked(self.output).symlink_to(target)
        with self.assertRaises(ValueError):
            compare_runs(self.root, BASE, CANDIDATE)
        self.assertFalse(target.exists())
