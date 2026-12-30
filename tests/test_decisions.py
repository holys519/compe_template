"""Tests for the offline decision ledger. Run with python3 -IB tests/test_decisions.py."""

import sys
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from daily import decisions


def request(key, **fields):
    return {"id": key, "question": f"Action {key}?", "options": "A/B", "recommend": "A",
            "fallback": "Wait", "due": "2026-10-08T18:00:00+09:00", "blocks": [], **fields}


def report(day, prior=None, sample=False, **note):
    return decisions.render(note, prior or {}, date(2026, 10, day), ZoneInfo("Asia/Tokyo"),
                            {"reply.md": "../reply.md"}.get, sample=sample)


class DecisionTests(unittest.TestCase):
    def test_three_days_away_five_requests(self):
        _, state, _ = report(2, decisions=[request("D1"), request("D2", priority=3),
                                          request("D3", priority=1),
                                          request("D4", priority=3, blocks=["GPU-2"],
                                                  due="2026-10-04T18:00:00+09:00"),
                                          request("D5", priority=2, blocks=["GPU-4"],
                                                  due="2026-10-05T14:59:59Z")])
        for day in [3, 4, 5]:
            html, state, warnings = report(day, state)
            self.assertEqual(warnings, [])
        self.assertEqual(list(state["pending"]), ["D5", "D4", "D3", "D1", "D2"])
        self.assertIn("3 日経過", html)
        self.assertEqual(html.count("期限超過"), 2)
        self.assertIn("新しい判断依頼の有無は未確認", html)
        self.assertIn("ほか 2 件", html)
        first_three = html.split("<details>")[0]
        self.assertEqual(first_three.count('class="ask"'), 3)
        self.assertIn("GPU-2", first_three)
        self.assertIn("GPU-4", first_three)
        self.assertNotIn("Action D1?", first_three)

    def test_due_local_day_and_validation(self):
        _, state, _ = report(4, decisions=[request("D", due="2026-10-04T15:00:00Z")])
        self.assertFalse(state["pending"]["D"]["overdue"])
        _, state, _ = report(5, state)
        self.assertTrue(state["pending"]["D"]["overdue"])
        for patch in [{"due": None}, {"due": "2026-10-04T10:00"}, {"due": "Soon"},
                      {"blocks": "GPU-1"}, {"blocks": [None]}, {"priority": True}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                report(4, decisions=[request("X", **patch)])
        html, _, _ = report(5, sample=True, decisions=[request("D", due=None)])
        self.assertIn("期限　不明", html)
        self.assertIn("当時の判断を再現", html)

    def test_revision_keeps_age_and_previous_edition(self):
        _, initial, _ = report(1, decisions=[request("D1")])
        original = deepcopy(initial)
        _, state, _ = report(2, initial, decisions=[request("D2", priority=1)])
        html, state, _ = report(3, state, decisions=[
            request("D1", revision=2, priority=1, recommend="B <test>", blocks=["GPU-1"])])
        self.assertEqual(list(state["pending"]), ["D1", "D2"])
        self.assertEqual(initial, original)
        self.assertIn('href="2026-10-01.html"', html)
        self.assertIn("B &lt;test&gt;", html)
        self.assertIn("2 日経過", html)
        self.assertEqual([v["recommend"] for v in state["history"]["D1"]], ["A", "B <test>"])

    def test_only_documented_human_reply_clears_request(self):
        _, state, _ = report(1, decisions=[request("D")])
        human = {"by": "human", "decision": "Declined", "evidence": "reply.md"}
        for reply in ["Declined", {**human, "by": "agent"}, {**human, "evidence": "lost.md"}]:
            with self.subTest(reply=reply):
                _, state, warnings = report(2, state, resolved={"D": reply})
                self.assertTrue(warnings)
                self.assertIn("D", state["pending"])
        html, state, warnings = report(3, state, resolved={"D": human})
        self.assertEqual(warnings, [])
        self.assertNotIn("D", state["pending"])
        self.assertIn("Declined", html)
        self.assertIn('href="../reply.md"', html)
        with self.assertRaises(ValueError):
            report(4, state, decisions=[request("D", revision=2)])

    def test_consolidated_extension(self):
        _, state, _ = report(1, decisions=[request("E", kind="extension", blocks=["p1"])])
        with self.assertRaises(ValueError):
            report(2, state, decisions=[request("E2", kind="extension", blocks=["p2"])])
        _, state, _ = report(2, state, decisions=[
            request("E", revision=2, kind="extension", blocks=["p1", "p2"])])
        self.assertEqual(list(state["pending"]), ["E"])
        self.assertEqual(state["pending"]["E"]["blocks"], ["p1", "p2"])

    def test_invalid_revision_does_not_change_previous_day(self):
        _, initial, _ = report(1, decisions=[request("D1"), request("D2")])
        original = deepcopy(initial)
        for rev in (1, 3, True):
            with self.subTest(rev=rev), self.assertRaises(ValueError):
                report(2, initial, resolved={
                    "D1": {"by": "human", "decision": "No", "evidence": "reply.md"}},
                    decisions=[request("D2", revision=rev)])
            self.assertEqual(initial, original)


if __name__ == "__main__":
    unittest.main()
