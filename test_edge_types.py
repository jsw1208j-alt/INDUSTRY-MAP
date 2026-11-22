"""tools/edge_types.py (관계 종류·표준 품목) 와 edge_evidence 양쪽 비중 테스트. 인터넷 없이 돈다.

  python -m unittest test_edge_types.py
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
import edge_types as ET  # noqa: E402
import edge_evidence as EV  # noqa: E402
import spreadrules as SR  # noqa: E402
import lead as L  # noqa: E402


class Types(unittest.TestCase):
    def test_equipment_is_not_cost(self):
        # '장비용'의 '비용' 때문에 돈 관계가 되던 것 (2026-11-22 점검)
        self.assertEqual(ET.auto_type("식각 장비용 실리콘 부품"), "trade")
        self.assertEqual(SR.rel_type("식각 장비용 실리콘 부품"), "trade")
        self.assertTrue(L.is_trade("장비용 LM 가이드"))
        self.assertEqual(ET.auto_type("데이터센터 용량 비용 약 230억 달러 전가"), "money")

    def test_plus_label_uses_first_part(self):
        self.assertEqual(ET.auto_type("양극재 + 지분 약 80%"), "trade")
        self.assertEqual(ET.auto_type("20억 달러 투자 + 구매 약정"), "stake")

    def test_policy(self):
        for w in ("자동차 관세 15%", "45X 생산세액공제", "GLP-1 약가 협상", "전기요금 결정", "FDA 승인 심사"):
            self.assertEqual(ET.auto_type(w), "policy", w)
        self.assertEqual(ET.auto_type("T-50 공동개발·미 해군 훈련기 공동 입찰"), "tech")

    def test_override_and_meta_win(self):
        M = {("a", "b", "조지아 합작 공장 셀"): {"t": "trade", "until": "2025-12"}}
        info = ET.classify([["a", "b", "조지아 합작 공장 셀", "", "battery"]], M, ET.load_items())
        self.assertEqual(info[0]["t"], "trade")
        self.assertEqual(info[0]["until"], "2025-12")
        self.assertEqual(info[0]["it"], "cell")
        # 거래 정보가 붙은 선은 모든 쪽이 그 값을 따른다
        self.assertEqual(SR.rel_type("조지아 합작 공장 셀", {"t": "trade"}), "trade")
        self.assertTrue(L.is_trade("조지아 합작 공장 셀", {"t": "trade"}))
        self.assertFalse(L.is_trade("부품", {"t": "stake"}))

    def test_items(self):
        items = ET.load_items()
        for label, it in (("HBM3E · HBM4", "hbm"), ("조선용 후판", "ship_parts"), ("웨이퍼 패턴 검사장비", "inspect"),
                          ("데이터센터 비상발전기", "gen_backup"), ("HVDC 전력케이블", "cable"), ("LNG 화물창 보냉재", "ship_parts"),
                          ("K2 전차 변속기", "land_arms"), ("하이니켈·LFP 양극재", "cathode")):
            self.assertEqual(ET.item_of(items, label), it, label)

    def test_map_has_type_for_every_edge(self):
        s = (ROOT / "map.html").read_text(encoding="utf-8")
        E = json.loads(re.search(r"^const E = (\[.*?\]);$", s, re.M).group(1))
        T = json.loads(re.search(r"^const ETYPE = (\{.*?\});$", s, re.M).group(1))
        missing = [e[:3] for e in E if ET.key(e) not in T]
        self.assertEqual(missing, [], "map.html 을 고친 뒤 python tools/edge_types.py 를 돌릴 것")

    def test_meta_file_points_to_real_edges(self):
        s = (ROOT / "map.html").read_text(encoding="utf-8")
        E = json.loads(re.search(r"^const E = (\[.*?\]);$", s, re.M).group(1))
        have = {(e[0], e[1], e[2]) for e in E} | {(e[0], e[1], None) for e in E}
        bad = [k for k in ET.load_meta() if k not in have]
        self.assertEqual(bad, [], "config/edge_meta.json 에 지도에 없는 선")


class Sides(unittest.TestCase):
    def test_two_sided_weight(self):
        cards = {"s": {"quarters": {"cur": "KRW", "rows": [{"rev": 100}] * 4}},
                 "c": {"quarters": {"cur": "KRW", "rows": [{"rev": 10000}] * 4}}}
        w = {"pairs": {"s>c": {"n": 2, "ratio": 40.0, "first": "2026-03-01", "ids": ["1"]}}}
        out = EV.build([["s", "c", "장비", ["semi"], {"t": "trade"}]], w, {}, {}, {}, "2026-11-22", lambda i: cards.get(i))
        o = out["s>c"]
        self.assertEqual(o["sr"], 40.0)                     # 공급사 매출의 40%
        self.assertEqual(o["cr"], 0.4)                      # 고객사 매출로 보면 0.4% (짐작)
        self.assertEqual(o["cr_est"], 1)
        self.assertEqual(o["first"], "2026-03-01")

    def test_until_past_is_ended(self):
        out = EV.build([["s", "c", "장비", ["semi"], {"t": "trade", "until": "2025-06"}]], {}, {}, {},
                       {"edges": [{"sup": "s", "cust": "c", "src": "https://x", "checked": "2026-01-01"}]}, "2026-11-22")
        self.assertEqual(out["s>c"]["ended"], 1)


if __name__ == "__main__":
    unittest.main()
