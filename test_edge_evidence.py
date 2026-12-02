"""거래 선 근거·확인 등급·마지막 확인일 테스트

  python -m unittest test_edge_evidence.py
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import edge_evidence as E  # noqa: E402

EDGES = [["a", "b", "장비", ["semi"]], ["c", "d", "소재", ["semi"]], ["e", "f", "부품", ["semi"]],
         ["g", "h", "모듈", ["semi"], {"ended": 1}], ["x", "y", "칩", ["semi"]]]
W = {"pairs": {"a>b": {"n": 2, "seen": "2026-11-10", "last": "2026-10-01", "ids": ["20261110000001"]},
               "x>y": {"n": 0, "cut": 1}}}
CU = {"pairs": {"c>d": {"ratio": 15.0, "of": "sup_rev", "rcp": "20260814000002", "date": "2026-06-30", "doc": "반기보고서", "show": True},
                "x>y": {"ratio": 3.0, "show": False}}}
SEC = {"pairs": {}}
CORE = {"edges": [{"sup": "e", "cust": "f", "src": "https://v.daum.net/v/1", "checked": "2024-01-02", "note": "보도"}]}


class Build(unittest.TestCase):
    def setUp(self):
        self.o = E.build(EDGES, W, CU, SEC, CORE, "2026-11-22")

    def test_dart_contract_is_A(self):
        a = self.o["a>b"]
        self.assertEqual((a["g"], a["last"]), ("A", "2026-11-10"))
        self.assertIn("rcpNo=20261110000001", a["ev"][0]["u"])

    def test_report_is_A_with_report_date(self):
        self.assertEqual((self.o["c>d"]["g"], self.o["c>d"]["last"]), ("A", "2026-06-30"))

    def test_press_core_is_B_and_stale(self):
        e = self.o["e>f"]
        self.assertEqual((e["g"], e.get("old")), ("B", 1))               # 1년 넘게 다시 안 봄

    def test_no_evidence_left_out_but_ended_kept(self):
        self.assertNotIn("x>y", self.o)                                 # 지난 계약(n=0)·숨긴 보고서는 근거로 안 센다 → C
        self.assertEqual(self.o["g>h"], {"g": "C", "ended": 1})

    def test_official_core_url_is_A(self):
        o = E.build([["e", "f", "부품", []]], {}, {}, {}, {"edges": [{"sup": "e", "cust": "f", "src": "https://dart.fss.or.kr/x", "checked": "2026-11-01"}]}, "2026-11-22")
        self.assertEqual(o["e>f"]["g"], "A")


class GradeCounts(unittest.TestCase):
    """HEF-T01 F-013: 등급 합은 한 분모(관계선)로 맞고, 쌍 기준은 따로"""

    def test_counts_single_denominator(self):
        edges = [["a", "b", "품목1", [], {}], ["a", "b", "품목2", [], {}], ["c", "d", "x", [], {}], ["e", "f", "y", [], {}]]
        rows = {"a>b": {"g": "A"}, "e>f": {"g": "X"}}
        n, p = E.counts(edges, rows)
        self.assertEqual(n, {"A": 2, "B": 0, "C": 1, "X": 1})
        self.assertEqual(sum(n.values()), len(edges))
        self.assertEqual(p, {"A": 1, "B": 0, "C": 1, "X": 1, "total": 3})

    def test_readme_has_no_hand_written_denominator(self):
        """HEF-T01 F-008: README 에 옛 분모(1,474)를 손으로 적지 않는다"""
        text = (Path(__file__).resolve().parent / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("1,474개 중", text)


if __name__ == "__main__":
    unittest.main()
