"""tools/reported.py 테스트 (인터넷 없이 돈다)"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import reported as R  # noqa: E402

NOW = dt.datetime(2026, 11, 10, tzinfo=dt.timezone.utc)


def card(cid, last, due=None):
    c = {"id": cid, "quarters": {"rows": [{"p": "1Q26"}, {"p": last}]} if last else {}}
    if due:
        c["calendar"] = [{"date": due, "text": "2026년 3분기보고서 제출 기한"}]
    return c


class Reported(unittest.TestCase):
    def test_target(self):
        self.assertEqual(R.target_of("2026년 3분기"), "3Q26")
        self.assertEqual(R.target_of(""), "")
        self.assertEqual(R.period_key("4Q25"), (25, 4))
        self.assertLess(R.period_key("4Q25"), R.period_key("1Q26"))

    def test_done_and_pending(self):
        cards = [card("a", "3Q26"), card("b", "2Q26", "2026.11.14"), card("c", None), card("d", "2Q26")]
        news = {"chains": {"x": [{"title": "디 · 연결재무제표기준영업(잠정)실적(공정공시)", "companies": ["d"]},
                                 {"title": "비 · 주요사항보고서", "companies": ["b"]}]}}
        res = R.build(cards, news, "2026년 3분기", None, NOW)
        self.assertEqual(res["target"], "3Q26")
        self.assertEqual(res["done"], {"a": "card", "d": "filing"})
        self.assertEqual(res["pending"], {"b": {"last": "2Q26", "due": "2026-11-14"}})   # 숫자 없는 c 는 모른다

    def test_filing_carries_over_within_quarter(self):
        prev = {"target": "3Q26", "done": {"e": "filing", "z": "card"}}
        res = R.build([card("e", "2Q26")], {}, "2026년 3분기", prev, NOW)
        self.assertEqual(res["done"], {"e": "filing"})
        self.assertEqual(res["pending"], {})
        res = R.build([card("e", "3Q26")], {}, "2026년 4분기", prev, NOW)                   # 분기가 바뀌면 새로 센다
        self.assertEqual(res["done"], {})
        self.assertEqual(res["pending"], {"e": {"last": "3Q26"}})

    def test_no_quarter_gives_empty(self):
        res = R.build([card("a", "3Q26")], {}, "", None, NOW)
        self.assertEqual((res["done"], res["pending"]), ({}, {}))


if __name__ == "__main__":
    unittest.main()
