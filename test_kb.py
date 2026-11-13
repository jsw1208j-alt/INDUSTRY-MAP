"""tools/kinds.py · tools/kb.py 테스트 (인터넷 없이 돈다)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import kb as KB  # noqa: E402
import kinds as K  # noqa: E402


class Kinds(unittest.TestCase):
    def test_guess(self):
        self.assertEqual(K.guess("HD한국조선해양이 LNG선 2척을 6000억원에 수주했다."), "order")
        self.assertEqual(K.guess("효성중공업 노조가 13일부터 전면 파업에 들어간다."), "labor")
        self.assertEqual(K.guess("삼성전자의 3분기 영업이익이 107조원이었다."), "earn")
        self.assertEqual(K.guess("NH투자증권이 기아 목표주가를 15만원으로 낮췄다."), "view")      # 회사 이름의 '투자'에 걸리지 않는다
        self.assertEqual(K.guess("삼성화재가 캐노피우스 지분을 더 사들인다."), "deal")             # '화재'는 사고가 아니다
        self.assertEqual(K.guess(""), "")

    def test_fill_keeps_given(self):
        doc = {"chains": {"x": [{"text": "공장을 짓는다", "kind": "legal"}, {"text": "공장을 짓는다"}]}}
        K.fill(doc)
        self.assertEqual([f["kind"] for f in doc["chains"]["x"]], ["legal", "invest"])


class Build(unittest.TestCase):
    def test_company(self):
        cos = {"a": {"name": "에이", "code": "000001", "country": "KR", "aliases": ["에이전자"]}, "b": {"name": "비", "code": "000002", "country": "KR"}}
        graph = {"names": {}, "edges": [["b", "a", "부품", ["semi"]], ["a", "b", "지분 투자", ["semi"]]], "peers": [{"ch": "semi", "t": "부품사", "m": ["a", "b"]}]}
        facts = [{"id": "f1", "chain": "semi", "date": "2026-11-12", "text": "에이가 공장을 짓는다.", "companies": ["a"], "impact": [{"co": "a", "dir": "up"}]}]
        kb, idx = KB.build(cos, [{"id": "semi", "title": "반도체"}], graph, {"pairs": {"b>a": {"n": 2, "ratio": 12.5}}}, facts,
                           {"rows": []}, {"rows": []}, {}, {}, {}, {"out": {"semi": {"toneText": "강세", "line": "좋다"}}},
                           {"nick": {"에전": "a"}}, lambda i: {"summary": "부품을 만든다"} if i == "a" else None, "2026-11-13")
        a = kb["a"]
        self.assertEqual(a["who"]["summary"], "부품을 만든다")
        self.assertEqual(a["rel"]["sup"], [{"id": "b", "name": "비", "item": "부품", "w": {"n": 2, "ratio": 12.5}}])
        self.assertEqual(a["rel"]["other"][0]["item"], "지분 투자")                      # 지분 관계는 거래와 따로
        self.assertEqual(a["rel"]["peers"][0]["ids"], ["b"])
        self.assertEqual(a["ev"]["facts"][0]["kind"], "invest")
        self.assertEqual(a["ev"]["facts"][0]["dir"], "up")
        self.assertEqual(a["view"]["outlook"]["line"], "좋다")
        self.assertIn(["에이전자", "a"], idx["names"])
        self.assertIn(["에전", "a"], idx["names"])


if __name__ == "__main__":
    unittest.main()
