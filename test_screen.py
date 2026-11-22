"""tools/screen.py (조건 검색 재료) 테스트 — 인터넷 없이 돈다.

  python -m unittest -q test_screen.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import screen  # noqa: E402


def card(q, debt="80%", shares="보통 1,000,000", div=None, equity=None):
    c = {"quarters": {"cur": "KRW", "rows": [dict(zip(("p", "rev", "op", "ni"), r)) for r in q]},
         "finance": {"tiles": [{"label": "부채비율", "value": debt}]},
         "stock": {"rows": [["발행주식 수 (9.30)", shares]]} if shares else {},
         "_fin": {}}
    if div is not None:
        c["_fin"]["div"] = str({"years": [2025], "unit": "원", "rows": {"보통주": [div]}})
    if equity is not None:
        c["_fin"]["bs"] = str({"equity": equity})
    return c


Q_UP = [("3Q25", 100, 10, 8), ("4Q25", 100, 10, 8), ("1Q26", 100, 10, 8), ("2Q26", 100, 10, 8), ("3Q26", 150, 20, 8)]
Q_TURN = [("3Q25", 100, -5, -5), ("4Q25", 100, 1, 1), ("1Q26", 100, 1, 1), ("2Q26", 100, 1, 1), ("3Q26", 100, 3, 1)]
Q_LOSS = [("3Q25", 100, 5, 5), ("4Q25", 100, 1, 1), ("1Q26", 100, 1, 1), ("2Q26", 100, 1, 1), ("3Q26", 100, -3, -3)]


class Finance(unittest.TestCase):
    def test_strong_growth_is_top_grade(self):
        g, d = screen.finance(card(Q_UP), ["hbm"])
        self.assertEqual(d["oy"], 100.0)
        self.assertEqual(g, 5)                 # 이익 +100%(2) + 이익률 13%(0) + 부채 80%(1) = 3

    def test_turnaround_flag(self):
        g, d = screen.finance(card(Q_TURN), ["hbm"])
        self.assertEqual(d.get("turn"), 1)
        self.assertNotIn("oy", d)              # 적자에서 흑자로 바뀐 것은 증가율로 쓰지 않는다

    def test_loss_is_low(self):
        g, d = screen.finance(card(Q_LOSS, debt="350%"), ["hbm"])
        self.assertEqual(d.get("loss"), 1)
        self.assertLessEqual(g, 2)

    def test_financials_skip_debt(self):
        a, _ = screen.finance(card(Q_UP, debt="900%"), ["finance"])
        b, _ = screen.finance(card(Q_UP, debt="900%"), ["hbm"])
        self.assertGreater(a, b)

    def test_needs_five_quarters(self):
        self.assertEqual(screen.finance(card(Q_UP[:4]), ["hbm"])[0], 0)


class Valuation(unittest.TestCase):
    def test_per_pbr_dividend(self):
        # 주가 10,000원 × 100만주 = 100억원, 최근 4분기 순이익 32억원 → PER 3.1
        v = screen.valuation(card(Q_UP, div=500, equity=50), {"c": 10000, "u": "KRW"})
        self.assertEqual(v["per"], 3.1)
        self.assertEqual(v["pbr"], 2.0)
        self.assertEqual(v["dy"], 5.0)

    def test_deficit_has_no_per(self):
        v = screen.valuation(card(Q_LOSS), {"c": 10000, "u": "KRW"})
        self.assertNotIn("per", v)

    def test_currency_mismatch_skipped(self):
        self.assertEqual(screen.valuation(card(Q_UP), {"c": 10, "u": "JPY"}), {})

    def test_absurd_dividend_dropped(self):
        v = screen.valuation(card(Q_UP, div=9000), {"c": 10000, "u": "KRW"})
        self.assertNotIn("dy", v)

    def test_shares_parse(self):
        self.assertEqual(screen.shares_of(card(Q_UP, shares="보통 5,846,278,608 · 우선 802,371,203")), 5846278608.0)
        self.assertEqual(screen.shares_of(card(Q_UP, shares="14,532,182,000주")), 14532182000.0)


class Grades(unittest.TestCase):
    def test_signal_grade(self):
        self.assertEqual(screen.sig_grade(None), 0)
        self.assertEqual(screen.sig_grade([3, 0, 0, 0]), 5)
        self.assertEqual(screen.sig_grade([1, 0, 0, 0]), 4)
        self.assertEqual(screen.sig_grade([1, 1, 0, 0]), 3)
        self.assertEqual(screen.sig_grade([0, 3, 0, 0]), 1)

    def test_cuts(self):
        self.assertEqual(screen.grade_by_cuts(-20, (-10, -3, 3, 10)), 1)
        self.assertEqual(screen.grade_by_cuts(0, (-10, -3, 3, 10)), 3)
        self.assertEqual(screen.grade_by_cuts(15, (-10, -3, 3, 10)), 5)

    def test_build_on_repo_data(self):
        res = screen.build()
        self.assertTrue(res["rows"])
        for r in res["rows"].values():
            for k in screen.WEIGHTS:
                self.assertIn(r["g_" + k], (0, 1, 2, 3, 4, 5))
            if "score" in r:
                self.assertTrue(0 <= r["score"] <= 100)


if __name__ == "__main__":
    unittest.main()
