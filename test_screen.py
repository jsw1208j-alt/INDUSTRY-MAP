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

    def test_build_skips_stale_quarters_on_repo_data(self):
        # 실사(2026-11-27): JPM 카드는 4Q14 에서 멈췄는데 PER 39.6 이 조건 검색에 나왔다
        import datetime as dt
        res = screen.build(dt.datetime(2026, 11, 28, tzinfo=dt.timezone.utc))
        for r in res["rows"].values():
            if r.get("qold"):
                self.assertEqual(r["g_fin"], 0)
                for k in ("per", "pbr", "dy", "g_val"):
                    self.assertFalse(r.get(k), k)
        jpm = res["rows"].get("jpm")
        if jpm and jpm.get("qold"):
            self.assertNotIn("per", jpm)


class Stale(unittest.TestCase):
    def test_quarter_end(self):
        import datetime as dt
        self.assertEqual(screen.q_end("3Q26"), dt.date(2026, 9, 30))
        self.assertEqual(screen.q_end("4Q14"), dt.date(2014, 12, 31))
        self.assertIsNone(screen.q_end("FY26"))

    def test_stale_after_a_year(self):
        q = [{"p": "4Q14"}]
        self.assertEqual(screen.stale_quarters(q, "2026-11-28"), "4Q14")
        self.assertIsNone(screen.stale_quarters([{"p": "3Q26"}], "2026-11-28"))
        self.assertIsNone(screen.stale_quarters([{"p": "1Q26"}], "2026-11-28"))       # 242일: 늦지만 1년 안
        self.assertEqual(screen.stale_quarters([{"p": "2Q25"}], "2026-11-28"), "2Q25")   # 516일

    def test_unknown_label_keeps_old_behaviour(self):
        self.assertIsNone(screen.stale_quarters([{"p": "?"}], "2026-11-28"))
        self.assertIsNone(screen.stale_quarters([], "2026-11-28"))

    def test_past_day_for_eval(self):
        # 성적표는 그날 기준으로 같은 규칙을 쓴다: 2015년 봄이면 4Q14 는 최신
        self.assertIsNone(screen.stale_quarters([{"p": "4Q14"}], "2015-04-01"))


class Refined(unittest.TestCase):
    """2026-11-24 정밀화: 직전 분기·현금 질·신호 신선도·업종 등급이 예전 정의와 같은가"""

    def test_cash_quality_penalty(self):
        c = card(Q_UP)
        c["_fin"]["cf"] = str({"cfo": 5})                     # 올해(26년) 영업이익 10+10+20=40 인데 현금 5
        g, d = screen.finance(c, ["hbm"])
        self.assertEqual(d["cfq"], 0.12)
        g0, _ = screen.finance(card(Q_UP), ["hbm"])
        self.assertLess(g, g0 + 1)                             # 감점(-1)이 들어가 등급이 올라가지 않는다
        self.assertIsNone(screen.cash_quality(card(Q_UP), card(Q_UP)["quarters"]["rows"]))   # 현금 자료 없으면 None

    def test_qoq_persistence(self):
        _, d = screen.finance(card(Q_UP), ["hbm"])
        self.assertEqual(d["qq"], 100.0)                       # 직전 분기 10 → 20

    def test_signal_weight_decay(self):
        import datetime as dt
        now = dt.datetime(2026, 11, 24, tzinfo=dt.timezone.utc)
        w_new, _ = screen.fact_weight({"date": "2026-11-24", "status": "confirmed"}, now)
        w_old, _ = screen.fact_weight({"date": "2026-11-14", "status": "confirmed"}, now)
        w_one, _ = screen.fact_weight({"date": "2026-11-24", "status": "single"}, now)
        self.assertAlmostEqual(w_new, 1.0)
        self.assertAlmostEqual(w_old, 0.5)                     # 반감기 10일
        self.assertAlmostEqual(w_one, 0.5)                     # 한 곳 보도는 절반
        self.assertEqual(screen.sig_grade([1, 0, 0, 0], [1.0, 0, 0, 0]), 5)
        self.assertEqual(screen.sig_grade([1, 0, 0, 0], [0.05, 0, 0, 0]), 0)   # 다 바랜 신호는 없음

    def test_industry_grade_same_as_before(self):
        chains = [{"id": "c%d" % i, "companies": ["a%d" % i, "b%d" % i, "d%d" % i]} for i in range(10)]
        pcos = {}
        for i in range(10):
            for x in ("a", "b", "d"):
                pcos["%s%d" % (x, i)] = {"r20": float(i), "r60": float(-i)}
        g, med, br = screen.ind_grades(chains, pcos)
        order = sorted(med, key=lambda k: med[k]["r20"])
        self.assertEqual(g, {k: 1 + min(4, i * 5 // len(order)) for i, k in enumerate(order)})   # 예전 계산 그대로
        self.assertEqual(g["c9"], 5)
        g2, _, _ = screen.ind_grades(chains, pcos, keys=("r20", "r60"))
        self.assertEqual(g2["c9"], 3)                          # 60일이 반대라 평균은 가운데 (시험용 정의)


class Eval(unittest.TestCase):
    def test_quarter_available(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
        import screen_eval
        self.assertEqual(screen_eval.q_available("3Q26"), "2026-11-14")
        self.assertEqual(screen_eval.q_available("4Q25"), "2026-03-31")
        self.assertEqual(screen_eval.verdict([1.0] * 11), "hold")
        self.assertEqual(screen_eval.verdict([1.0] * 9 + [-1.0] * 3), "yes")
        self.assertEqual(screen_eval.verdict([1.0] * 6 + [-1.0] * 6), "no")
        self.assertEqual(screen_eval.verdict([-1.0] * 12), "reverse")


if __name__ == "__main__":
    unittest.main()
