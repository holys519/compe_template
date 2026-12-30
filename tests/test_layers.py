"""Offline review checks. Run with python3 -IB tests/test_layers.py."""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from daily import layers


def link(path):
    return {"result.md": "result.md", "./result.md": "result.md", "audit.md": "audit.md"}.get(path)


def note(metric, **fields):
    return {"author": "editor", "sources": [["主結果", "result.md"]],
            "alternative": {"idea": "別の入力を試す", "main_gpu_hours": 7, "other_gpu_hours": 3},
            "review": {"metric": metric}, **fields}


CHECK = dict(status="確認済", reason="別の計算手順と一致", reviewer="review-a", evidence="audit.md")
DAY = date(2026, 10, 3)


class LayerTest(unittest.TestCase):
    def test_confirm_requires_other_reviewer_and_other_evidence(self):
        html, state, warnings = layers.render(note(CHECK), {}, DAY, link)
        self.assertEqual(state["metric"]["status"], "確認済")
        self.assertIn('href="audit.md"', html)
        self.assertFalse(warnings)
        for change in ({"reviewer": "Editor "}, {"reviewer": None}, {"evidence": "missing"},
                       {"evidence": "./result.md"}, {"evidence": None}):
            with self.subTest(change=change):
                _, state, warnings = layers.render(note({**CHECK, **change}), {}, DAY, link)
                self.assertEqual(state["metric"]["status"], "未確認")
                self.assertTrue(warnings)

    def test_faulty_scorer_stays_flagged_until_separate_check(self):
        # A scorer dropping the last output reports 1.0 versus 0.5 on fixed data.
        predictions = [1, 1]
        labels = [1, 0]
        suspect = int(predictions[0] == labels[0])
        reference = sum(a == b for a, b in zip(predictions, labels)) / len(labels)
        entry = dict(status="要注意" if suspect != reference else "確認済",
                     reason="最後の出力が分母にない", id="R1")
        _, state, _ = layers.render(note(entry), {}, DAY, link)
        html, gap, _ = layers.render({}, state, date(2026, 10, 4), link)
        self.assertIn("最後の出力が分母にない", html)
        self.assertIn("2026-10-03 から", html)
        for attempt in (CHECK, dict(CHECK, resolves=["R1"], reviewer="editor"),
                        dict(CHECK, resolves=["R1", "missing"])):
            _, blocked, _ = layers.render(note(attempt), gap, date(2026, 10, 5), link)
            self.assertEqual(blocked["metric"]["status"], "要注意")
        fixed = dict(CHECK, resolves=["R1"])
        html, cleared, warnings = layers.render(note(fixed), gap, date(2026, 10, 6), link)
        self.assertFalse(warnings)
        self.assertIn("R1 を解消", html)
        self.assertFalse(cleared["metric"]["pending"])
        self.assertIn("R1", state["metric"]["pending"])  # Prior report remains unchanged.

    def test_changed_layer_first_and_html_escaped(self):
        _, state, _ = layers.render(note(CHECK), {}, DAY, link)
        risk = dict(id="<id>", status="要注意", reason="<script>bad</script>")
        html, _, warnings = layers.render(note(risk), state, date(2026, 10, 4), link)
        self.assertFalse(warnings)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;id&gt;", html)
        self.assertLess(html.index("評価と公平性"), html.index("<details>"))
        self.assertIn("状態が同じ 4 項目", html)

    def test_invalid_and_legacy_checks_do_not_hide_valid_layers(self):
        for bad in (None, [], "wrong", ["確認済", "過去の記録"], {"status": ["invalid"]},
                    {"status": "不明", "reason": "テスト"}):
            with self.subTest(bad=bad):
                data = note(CHECK)
                data["review"]["challenge"] = bad
                _, state, warnings = layers.render(data, {}, DAY, link)
                self.assertTrue(warnings)
                self.assertEqual(state["challenge"]["status"], "未確認")
                self.assertEqual(state["metric"]["status"], "確認済")

    def test_real_gpu_usage_unknown_and_zero(self):
        for main, other, expected in [(7, 3, "30.0%"), (0, 3, "100.0%"), (3, 0, "0.0%"),
                                      (None, 3, "未確認"), (0, 0, "実消費なし")]:
            data = note(CHECK)
            data["alternative"].update(main_gpu_hours=main, other_gpu_hours=other)
            html, _, warnings = layers.render(data, {}, DAY, link)
            self.assertIn(f"別解の割合 {expected}", html)
            self.assertFalse(warnings)
        for bad in (-2, True, "3", float("nan"), 10 ** 400):
            data = note(CHECK)
            data["alternative"]["main_gpu_hours"] = bad
            html, _, warnings = layers.render(data, {}, DAY, link)
            self.assertIn("別解の割合 未確認", html)
            self.assertTrue(warnings)
        _, _, warnings = layers.render(note(CHECK, alternative={}), {}, DAY, link)
        self.assertIn("当日の別解案が未記入です。", warnings)


if __name__ == "__main__":
    unittest.main()
