"""tools/quiet_log.py 테스트 (인터넷 없이 돈다). 회사·사실은 가상이다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import quiet_log as Q  # noqa: E402

GRAPH = {"names": {"gov": ["정부", "—", "KR", ""]},
         "edges": [["sup1", "big", "부품", ["semi"]], ["sup2", "big", "소재", ["semi"]], ["big", "gov", "납품", ["semi"]],
                   ["big", "cust1", "칩", ["semi"]]],
         "peers": [{"ch": "semi", "t": "메모리", "m": ["big", "rival"]}]}
COS = {k: {"name": n, "country": "KR", "code": "00000" + str(i)} for i, (k, n) in enumerate(
    [("big", "큰회사"), ("sup1", "공급일"), ("sup2", "공급이"), ("cust1", "고객일"), ("rival", "경쟁사")])}
PX = {"bench": {"K": {"r5": 1.0}}, "cos": {"sup1": {"r5": 1.5, "b": "K", "c": 100}, "sup2": {"r5": 6.0, "b": "K", "c": 50},
                                           "rival": {"r5": 0.0, "b": "K", "c": 10}}}


def fact(i, text, d, **kw):
    f = {"id": i, "text": text, "date": d, "companies": ["big"], "tone": "up", "status": "single", "sources": [{}], "_chain": "semi",
         "impact": [{"co": "big", "dir": "up", "sup": "up", "peer": "down"}]}
    f.update(kw)
    return f


class Quiet(unittest.TestCase):
    def test_flags_and_score(self):
        facts = [fact("a", "큰회사 대형 수주 1조2000억원", "2026-11-18")]
        rows = {r["co"]: r for r in Q.compute(facts, GRAPH, COS, PX, {"hot": []}, {}, {}, "2026-11-19", rules={})}
        self.assertTrue(rows["sup1"]["quiet"])                       # 0.5%p 움직임 → 조용함
        self.assertEqual(rows["sup2"]["why"], ["moved"])             # 지수보다 5%p 더 오름
        self.assertEqual(rows["rival"]["dir"], "down")               # 경쟁사 방향은 사실의 표시를 따른다
        self.assertNotIn("gov", rows)                                # 정부·고객군은 뺀다
        self.assertNotIn("cust1", rows)                              # 고객사 쪽 표시가 없으면 번지지 않는다
        self.assertAlmostEqual(rows["sup1"]["score"], 1.1)           # 새로움 1 × 확실함 1.1 × 무게 1

    def test_repeat_counts_once(self):
        facts = [fact("a", "큰회사 대형 수주 1조2000억원", "2026-11-18"), fact("b", "큰회사가 1조2000억원 규모 수주", "2026-11-17")]
        rows = {r["co"]: r for r in Q.compute(facts, GRAPH, COS, PX, {}, {}, {}, "2026-11-19", rules={})}
        self.assertEqual(rows["sup1"]["n"], 1)

    def test_weight_and_named(self):
        wt = {"pairs": {"sup1>big": {"n": 2, "ratio": 30}}}
        facts = [fact("a", "큰회사 수주", "2026-11-18"), fact("c", "공급일 신제품", "2026-11-15", companies=["sup1"], impact=[])]
        rows = {r["co"]: r for r in Q.compute(facts, GRAPH, COS, PX, {"hot": [{"co": "rival"}]}, wt, {}, "2026-11-19", rules={})}
        self.assertAlmostEqual(rows["sup1"]["score"], 1.1 * 3)       # 1 + 30/15 = 3배
        self.assertEqual(rows["sup1"]["why"], ["named"])             # 7일 안에 기사에 나옴
        self.assertIn("hot", rows["rival"]["why"])

    def test_falling_knife(self):
        """호재인데 20거래일 동안 지수보다 15%p 빠졌으면 조용한 게 아니라 '반대로 가는 중'"""
        px = {"bench": {"K": {"r5": 1.0, "r20": 2.0, "r60": 0.0}},
              "cos": {"sup1": {"r5": 0.0, "r20": -13.0, "r60": -5.0, "b": "K", "c": 100},
                      "sup2": {"r5": -3.5, "r20": 0.0, "r60": 0.0, "b": "K", "c": 50},
                      "rival": {"r5": 0.0, "r20": 25.0, "r60": 0.0, "b": "K", "c": 10}}}
        rows = {r["co"]: r for r in Q.compute([fact("a", "큰회사 대형 수주", "2026-11-18")], GRAPH, COS, px, {}, {}, {},
                                              "2026-11-19", rules={})}
        self.assertEqual(rows["sup1"]["why"], ["against"])           # 20일 −15%p
        self.assertEqual(rows["sup2"]["why"], ["against"])           # 5일 −4.5%p (반대 방향도 '움직임')
        self.assertEqual(rows["rival"]["why"], ["against"])          # 악재인데 20일 +23%p

    def test_move_flags(self):
        self.assertEqual(Q.move_flags("up", 3.2, 0, 0), ["moved"])
        self.assertEqual(Q.move_flags("down", 3.2, 0, 0), ["against"])
        self.assertEqual(Q.move_flags("up", 0, None, -25), ["against"])
        self.assertEqual(Q.move_flags("up", 1, -9, -19), [])

    def test_old_facts_dropped(self):
        rows = Q.compute([fact("a", "큰회사 수주", "2026-11-01")], GRAPH, COS, PX, {}, {}, {}, "2026-11-19", rules={})
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
