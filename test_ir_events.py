"""IR 개최 공시 읽기 테스트 (인터넷 없이 돈다)

  python -m unittest test_ir_events.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import ir_events as I  # noqa: E402


class Parse(unittest.TestCase):
    def test_dash_date_and_time(self):
        t = "기업설명회(IR) 개최(안내공시) 1. 일시 2026-11-26 16:00 2. 장소 여의도 3. 대상자 기관투자자 4. 개최목적 2026년 3분기 경영실적 설명 5. 개최방법 컨퍼런스콜"
        self.assertEqual(I.parse_ir(t), {"date": "2026-11-26", "time": "16:00", "what": "2026년 3분기 경영실적 설명"})

    def test_korean_date(self):
        t = "1. 개최일시 2027년 1월 29일 (금) 14시 30분 2. 장소 본사 4. 개최 목적 : 2026년 연간 실적 및 사업 현황 안내 5. 방법"
        x = I.parse_ir(t)
        self.assertEqual((x["date"], x["time"]), ("2027-01-29", "14:30"))
        self.assertTrue(x["what"].startswith("2026년 연간 실적"))

    def test_range_takes_first_day(self):
        x = I.parse_ir("1. 일시 2026.12.01 ~ 2026.12.03 2. 장소 홍콩 4. 개최목적 해외 기관투자자 NDR 5. 방법 1:1 미팅")
        self.assertEqual(x["date"], "2026-12-01")
        self.assertNotIn("time", x)
        self.assertEqual(x["what"], "해외 기관투자자 NDR")

    def test_no_date_returns_empty(self):
        self.assertEqual(I.parse_ir("1. 일시 미정 2. 장소 미정"), {})
        self.assertEqual(I.parse_ir(""), {})

    def test_bad_date_returns_empty(self):
        self.assertEqual(I.parse_ir("1. 일시 2026-13-45 10:00"), {})


class Build(unittest.TestCase):
    RAW = [("20261120000111", "sec", "2026-11-20", "기업설명회(IR)개최(안내공시)", "https://dart/1", "card"),
           ("20261120000222", "skh", "2026-11-20", "단일판매ㆍ공급계약체결", "https://dart/2", "card"),
           ("20261120000333", "lge", "2026-11-20", "[기재정정]기업설명회(IR)개최", "https://dart/3", "pub")]

    def test_only_ir_titles_fetched_once(self):
        calls = []

        def fake(key, rcp):
            calls.append(rcp)
            return "1. 일시 2026-11-26 16:00 4. 개최목적 3분기 실적 5. 방법" if rcp.endswith("111") else "일시 미정"
        res, n, errs = I.build({}, self.RAW, "2026-11-22", key="k", sleep=0, fetch=fake)
        self.assertEqual(sorted(calls), ["20261120000111", "20261120000333"])
        self.assertEqual(res["rows"]["20261120000111"]["date"], "2026-11-26")
        self.assertEqual(res["rows"]["20261120000333"]["fail"], 1)
        res2, n2, _ = I.build(res, self.RAW, "2026-11-22", key="k", sleep=0, fetch=fake)
        self.assertEqual(n2, 0)                                  # 읽은 공시는 다시 받지 않는다

    def test_no_key_no_fetch(self):
        res, n, _ = I.build({}, self.RAW, "2026-11-22", key=None, sleep=0, fetch=lambda k, r: 1 / 0)
        self.assertEqual((n, res["rows"]), (0, {}))

    def test_old_events_dropped(self):
        old = {"rows": {"x": {"co": "sec", "date": "2026-09-01", "filed": "2026-08-25"}, "y": {"co": "sec", "date": "2026-11-10", "filed": "2026-11-01"}}}
        res, _, _ = I.build(old, [], "2026-11-22")
        self.assertEqual(list(res["rows"]), ["y"])


if __name__ == "__main__":
    unittest.main()
