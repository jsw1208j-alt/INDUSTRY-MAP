"""핵심 숫자 칸 나누기 테스트

  python -m unittest test_metric_parse.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import metric_parse as M  # noqa: E402


class KorNum(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(M.kor_num("1조2천500억"), 1.25e12)
        self.assertEqual(M.kor_num("1조2천억"), 1.2e12)            # 천 다음에 바로 억
        self.assertEqual(M.kor_num("3천만"), 3e7)
        self.assertEqual(M.kor_num("501억4000만"), 50140000000)
        self.assertEqual(M.kor_num("15만3460"), 153460)
        self.assertEqual(M.kor_num("5,375"), 5375)
        self.assertIsNone(M.kor_num("하루"))


class Parse(unittest.TestCase):
    def test_amount_and_period(self):
        self.assertEqual(M.parse("501억4000만달러", "메모리 수출 (10월)"), {"per": "10월", "kind": "amount", "n": 50140000000, "u": "달러"})

    def test_pct_sign_and_rate(self):
        self.assertEqual(M.parse("-12.25%")["n"], -12.25)
        x = M.parse("연 3.00%")
        self.assertEqual((x["kind"], x["n"], x.get("rate")), ("pct", 3.0, True))

    def test_flags(self):
        x = M.parse("약 38조원")
        self.assertTrue(x["approx"])
        self.assertTrue(M.parse("95조원 이상")["plus"])
        self.assertTrue(M.parse("2000만명 돌파")["plus"])

    def test_range_pair_date(self):
        self.assertEqual(M.parse("5.5~6.5%"), {"kind": "range", "lo": 5.5, "hi": 6.5, "u": "%"})
        x = M.parse("1조2천500억~1조7천500억달러")
        self.assertEqual((x["kind"], x["lo"], x["hi"], x["u"]), ("range", 1.25e12, 1.75e12, "달러"))
        self.assertEqual(M.parse("+62% vs +19%")["n2"], 19)
        self.assertEqual(M.parse("2027년 1월 10일"), {"kind": "date", "d": "2027-01-10"})

    def test_level_count(self):
        self.assertEqual(M.parse("5,375선"), {"kind": "level", "n": 5375, "u": "선"})
        self.assertEqual(M.parse("15만3460대")["n"], 153460)

    def test_text_not_forced(self):
        for v in ("3분의 2", "하루 → 1시간", "고객사 확대"):
            self.assertEqual(M.parse(v), {"kind": "text"})


if __name__ == "__main__":
    unittest.main()
