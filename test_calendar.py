"""캘린더 합치기 테스트 (인터넷 없이 돈다)

  python -m unittest test_calendar.py
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import cal_build as C  # noqa: E402  (표준 calendar 모듈과 겹치지 않게 cal_build)

FIXED = {"checked": "2026-11-22", "events": [
    {"date": "2027-05-13", "what": "한국 증시 휴장 · 부처님오신날", "cat": "market", "st": "확정", "region": "KR"},
    {"date": "2027-06-18", "what": "미국 증시 휴장 · 준틴스 데이(대체)", "cat": "market", "st": "확정", "region": "US"},
    {"date": "2027-08-16", "what": "한국 증시 휴장 · 광복절 대체휴일", "cat": "market", "st": "확정", "region": "KR"},
    {"date": "2027-01-06", "end": "2027-01-09", "what": "CES 2027", "cat": "event", "st": "확정"},
    {"date": "2025-01-01", "what": "지난 일", "cat": "event", "st": "확정"},
]}


class Rules(unittest.TestCase):
    def setUp(self):
        self.ev = C.build(FIXED, [], {}, "2026-11-22")["events"]

    def find(self, what, month):
        return [e["date"] for e in self.ev if e["what"].startswith(what) and e["date"].startswith(month)]

    def test_kr_expiry_second_thursday_and_holiday_shift(self):
        self.assertEqual(self.find("한국 선물·옵션 동시만기", "2026-12"), ["2026-12-10"])
        self.assertEqual(self.find("한국 옵션 만기", "2027-05"), ["2027-05-12"])     # 둘째 목요일 5/13 휴장 → 앞날

    def test_us_expiry_third_friday_and_holiday_shift(self):
        self.assertEqual(self.find("미국 옵션 만기", "2027-01"), ["2027-01-15"])
        self.assertEqual(self.find("미국 쿼드러플 위칭", "2027-06"), ["2027-06-17"])   # 6/18 휴장 → 목요일

    def test_report_due_moves_to_next_open_day(self):
        self.assertEqual(self.find("반기 보고서 제출 기한", "2027-08"), ["2027-08-17"])  # 8/14 토 → 8/16 휴일 → 8/17
        self.assertEqual(self.find("2026년 사업보고서 제출 기한", "2027-03"), ["2027-03-31"])

    def test_fixed_window(self):
        whats = [e["what"] for e in self.ev]
        self.assertIn("CES 2027", whats)
        self.assertNotIn("지난 일", whats)

    def test_ids_unique(self):
        ids = [e["id"] for e in self.ev]
        self.assertEqual(len(ids), len(set(ids)))


class Sources(unittest.TestCase):
    def test_contract_end_and_ir(self):
        rows = [{"id": "20261112000001", "co": "tes", "party": "SK하이닉스", "amt": 48080000000, "ratio": 13.69, "what": "반도체 제조장비", "start": "2026-11-11", "end": "2027-10-04"},
                {"id": "20250101000001", "co": "tes", "party": "x", "end": "2026-01-01"}]
        ir = {"rows": {"20261120000111": {"co": "sec", "date": "2026-11-26", "time": "16:00", "what": "3분기 실적", "url": "https://dart/1"},
                       "20261120000333": {"co": "lge", "fail": 1, "filed": "2026-11-20"}}}
        ev = C.build({"events": []}, rows, ir, "2026-11-22")["events"]
        c = [e for e in ev if e.get("rule") == "contract"]
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["date"], c[0]["cos"], c[0]["w"]), ("2027-10-04", ["tes"], 13.7))
        self.assertIn("481억원", c[0]["note"])
        i = [e for e in ev if e.get("rule") == "ir"]
        self.assertEqual([(e["date"], e["cos"], e["time"]) for e in i], [("2026-11-26", ["sec"], "16:00")])


if __name__ == "__main__":
    unittest.main()
