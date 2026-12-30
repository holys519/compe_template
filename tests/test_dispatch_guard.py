"""Offline tests. Run with python3 -IB tests/test_dispatch_guard.py."""

import sys
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from daily.dispatch_guard import Approval, Job, comment, demo, simulate


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime.fromisoformat("2026-10-05T23:55:00+09:00")
        self.grant = Approval("P1", self.now, self.now + timedelta(hours=1),
                              submit_allowed=True)
        self.key = comment("P1", "R1")
        self.ledger = {}

    def attempt(self, **changes):
        fields = dict(now=self.now, grant=self.grant, ledger=self.ledger, jobs=[])
        fields.update(changes)
        return simulate("P1", "R1", **fields)

    def test_approval_unavailable_or_outside_scope(self):
        for expected, changes in (
            ("unknown", {"submit_allowed": False}),
            ("unknown", {"plan_id": "P2"}),
            ("unknown", {"last_success": None}),
            ("unknown", {"last_success": self.now.replace(tzinfo=None)}),
            ("unknown", {"last_success": self.now + timedelta(seconds=1)}),
            ("unavailable", {"readable": False}),
            ("stopped", {"stopped": True}),
            ("expired", {"expires_at": self.now}),
            ("stale", {"last_success": self.now - timedelta(minutes=15)}),
        ):
            with self.subTest(expected=expected, changes=changes):
                result = self.attempt(grant=replace(self.grant, **changes))
                self.assertEqual(result["sync"]["approval"], expected)
                self.assertEqual(result["new_submissions"], 0)
                self.assertFalse(result["local_analysis"])
                self.assertFalse(self.ledger)
        self.assertEqual(self.attempt(grant=None)["sync"]["approval"], "unavailable")

    def test_crash_after_acceptance_with_late_visibility(self):
        first = self.attempt()
        self.assertEqual(first["new_submissions"], 1)
        self.assertEqual(first["comment"], "compe:P1:R1")
        self.assertEqual(self.ledger, {self.key: None})
        for jobs in (None, [], [Job(self.key + "0", "12")]):
            retry = self.attempt(jobs=jobs)
            self.assertEqual(retry["new_submissions"], 0)
            self.assertEqual(retry["sync"]["unmatched"], None if jobs is None else 1)
        recovered = self.attempt(jobs=[Job(self.key, "42")], grant=None)
        self.assertEqual(recovered["job_id"], "42")
        self.assertEqual(recovered["new_submissions"], 0)
        self.assertEqual(self.ledger, {self.key: "42", self.key + "0": "12"})
        self.assertEqual(self.attempt()["new_submissions"], 0)

    def test_ambiguous_records_do_not_rewrite_previous_receipts(self):
        job = Job(self.key, "42")
        self.ledger[self.key] = "42"
        for jobs in ([job, Job(self.key, "43")], [Job(self.key, "43")]):
            result = self.attempt(jobs=jobs)
            self.assertEqual(result["new_submissions"], 0)
            self.assertEqual(result["sync"]["unmatched"], 1)
            self.assertEqual(self.ledger[self.key], "42")

    def test_new_id_still_reconciles_entire_plan(self):
        first, second = comment("P1", "old"), comment("P1", "other")
        foreign = comment("P10", "old")
        self.ledger.update({first: None, second: None, foreign: None})
        denied = self.attempt()
        self.assertEqual(denied["new_submissions"], 0)
        self.assertEqual(denied["sync"]["unmatched"], 2)
        self.assertNotIn(self.key, self.ledger)
        partial = self.attempt(jobs=[Job(first, "61"), Job(second, "62"), Job(second, "63")])
        self.assertEqual(partial["new_submissions"], 0)
        self.assertEqual(partial["sync"]["unmatched"], 1)
        self.assertEqual(self.ledger[first], "61")
        self.assertIsNone(self.ledger[second])
        recovered = self.attempt(jobs=[Job(first, "61"), Job(second, "62")])
        self.assertEqual(recovered["sync"]["unmatched"], 0)
        self.assertEqual(recovered["new_submissions"], 1)
        self.assertEqual(self.ledger[second], "62")
        self.assertIsNone(self.ledger[foreign])

    def test_ambiguous_request_without_receipt_remains_pending(self):
        other = comment("P1", "old")
        result = self.attempt(jobs=[Job(other, "22"), Job(other, "23")])
        self.assertEqual(result["new_submissions"], 0)
        self.assertIsNone(self.ledger[other])
        self.assertEqual(self.attempt()["new_submissions"], 0)

    def test_board_sync_is_independent_of_approval_observation(self):
        initial = self.attempt()["sync"]
        self.assertIsNone(initial["last_success"])
        self.assertEqual(initial["approval_observed_at"], self.now.isoformat())
        stale = self.now - timedelta(minutes=15)
        snap = self.attempt(grant=replace(self.grant, last_success=stale),
                            last_success=self.now, board_ok=True, pending=3)["sync"]
        self.assertEqual(snap["pending"], 3)
        self.assertEqual(snap["approval_observed_at"], stale.isoformat())
        self.assertEqual(snap["last_success"], self.now.isoformat())
        self.assertEqual(snap["approval"], "stale")
        self.assertEqual(snap["new_submissions"], 0)
        self.assertIsNone(self.attempt(grant=None)["sync"]["approval_observed_at"])

    def test_scheduler_or_aggregate_unavailable(self):
        self.assertEqual(self.attempt(jobs=None)["new_submissions"], 0)
        missing = Job(comment("P1", "R0"), "41", finished=True)
        held = self.attempt(jobs=[missing])
        self.assertEqual(held["sync"]["missing_results"], 1)
        self.assertEqual(held["new_submissions"], 0)
        other = Job(comment("P2", "R0"), "80", finished=True)
        ready = self.attempt(jobs=[replace(missing, results_verified=True), other])
        self.assertEqual(ready["new_submissions"], 1)

    def test_already_accepted_and_ledger_lost(self):
        result = self.attempt(jobs=[Job(self.key, "99")])
        self.assertEqual(result["new_submissions"], 0)
        self.assertEqual(result["job_id"], "99")

    def test_combined_outage(self):
        result = demo()
        self.assertEqual(result["new_submissions"], 0)
        self.assertTrue(result["local_analysis"])
        sync = result["sync"]
        self.assertEqual(sync["new_submissions"], result["new_submissions"])
        self.assertEqual(sync["local_analysis"], result["local_analysis"])
        self.assertEqual(sync["approval_observed_at"], "2026-10-05T20:55:00+09:00")
        self.assertEqual(sync["approval"], "unavailable")
        self.assertEqual(sync["last_success"], "2026-10-05T20:55:00+09:00")
        self.assertIsNone(sync["pending"])
        self.assertFalse(sync["board_ok"])
        self.assertEqual(sync["unmatched"], 1)
        self.assertEqual(sync["missing_results"], 1)
        self.assertEqual(len(sync["hold_reasons"]), 3)


if __name__ == "__main__":
    unittest.main()
