"""사건 도서관(tools/event_lib.py) 테스트 (인터넷 없이, 임시 폴더의 작은 자료로)

  - 장부는 지우지 않는다: 요약 파일에서 사실이 내려가도 장부에는 남는다
  - 출처 꼬리표: 팩트 요약 news:google_rss, 공시 dart
  - 보도 ↔ 공시: 금액 ±3%·3일 안이면 묶고, 금액만 비슷한데 7일 떨어지면 안 묶는다
    '아프리카 소재 선사'처럼 이름을 숨긴 상대는 고유한 이름으로 치지 않는다
  - 공시 하나에는 가장 잘 맞는 보도 하나만
  - 시장·가격 사실은 날이 달라도 같은 문장 꼴이라 묶지 않는다
  - 정정 공시(같은 회사·종류·금액·품목, 60일 안)는 하나로
  - 닮은 과거: 같은 회사가 같은 산업보다 앞, 더 이른 사건만

  python -m unittest test_event_lib.py
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import event_lib as E  # noqa: E402


def fact(fid, d, co, text, kind="order", **kw):
    f = {"id": fid, "date": d, "companies": co, "text": text, "kind": kind, "status": "single", "state": "reported",
         "sources": [{"name": "신문", "url": "https://example.com/" + fid}], "outlets": 1}
    f.update(kw)
    return f


class Events(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = Path(self.tmp.name)
        (r / "data").mkdir()
        (r / "config").mkdir()
        (r / "config" / "companies.json").write_text(json.dumps({"a": {"name": "에이조선"}, "b": {"name": "비전자"}, "c": {"name": "씨부품"}}))
        (r / "config" / "chains.json").write_text(json.dumps({"chains": [{"id": "ship", "companies": ["a"]}, {"id": "semi", "companies": ["b", "c"]}]}))
        (r / "data" / "graph.json").write_text(json.dumps({"names": {}, "edges": [["c", "b", "부품", ["semi"], {"t": "trade"}]], "peers": []}))
        self.root = r
        self.write_digest([
            fact("n1", "2026-11-09", ["a"], "에이조선이 LNG 운반선 2척을 6629억원에 수주했다."),
            fact("n2", "2026-11-20", ["a"], "에이조선이 컨테이너선 4척을 6400억원에 수주했다."),
            fact("m1", "2026-11-16", ["b"], "코스피가 3.59% 내린 5100에 마감했다. 비전자가 크게 떨어졌다.", kind="market"),
            fact("m2", "2026-11-17", ["b"], "코스피가 2.59% 내린 4968에 마감했다. 비전자가 크게 떨어졌다.", kind="market"),
            fact("e1", "2026-10-01", ["b"], "비전자 3분기 영업이익이 늘었다.", kind="earn"),
            fact("e2", "2026-11-01", ["b"], "비전자 4분기 전망이 밝다고 회사가 밝혔다.", kind="earn"),
            fact("e3", "2026-11-02", ["c"], "씨부품 3분기 실적이 좋았다.", kind="earn"),
        ])
        rows = {
            "D1": {"co": "a", "date": "2026-11-09", "kind": "수주", "amt": 662900000000, "ratio": 3.8, "what": "LNGC 2척", "party": "아프리카 소재 선사"},
            "D2": {"co": "a", "date": "2026-11-13", "kind": "수주", "amt": 630100000000, "ratio": 3.6, "what": "VLAC 4척", "party": "아프리카 소재 선사"},
            "D3": {"co": "a", "date": "2026-11-27", "kind": "수주", "amt": 662900000000, "ratio": 3.8, "what": "LNGC 2척", "party": "아프리카 소재 선사"},
        }
        (r / "data" / "contracts_old.json").write_text(json.dumps({"rows": rows}))

    def tearDown(self):
        self.tmp.cleanup()

    def write_digest(self, facts):
        (self.root / "data" / "digest_month.json").write_text(json.dumps({"chains": {"ship": [f for f in facts if f["companies"][0] == "a"],
                                                                                   "semi": [f for f in facts if f["companies"][0] != "a"]}}, ensure_ascii=False))

    def lib(self):
        ev = {}
        for p in (self.root / "data" / "events" / "lib").glob("*.json"):
            for e in json.loads(p.read_text())["events"]:
                ev[e["id"]] = e
        return ev

    def group_of(self, ev, rid):
        return next(e for e in ev.values() if rid in e["recs"])

    def test_archive_keeps_and_tags(self):
        E.build(self.root, prices=False)
        self.write_digest([])                                      # 요약 파일이 비어도
        r = E.build(self.root, prices=False)
        self.assertEqual(r["records"], 10)                         # 사실 7 + 공시 3 그대로 남는다
        arc = json.loads((self.root / "data" / "events" / "archive" / "2026-11.json").read_text())["items"]
        src = {x["id"]: x["src"] for x in arc}
        self.assertEqual(src["f:n1"], "news:google_rss")
        self.assertEqual(src["d:D1"], "dart")

    def test_news_dart_rules(self):
        E.build(self.root, prices=False)
        ev = self.lib()
        g = self.group_of(ev, "f:n1")
        self.assertIn("d:D1", g["recs"])                           # 금액 같고 같은 날
        self.assertEqual(g["stage"], "filed")
        self.assertNotIn("d:D2", g["recs"])                        # 금액 5% 차이 + 이름 숨긴 상대 → 안 묶음
        self.assertNotIn("f:n2", g["recs"])
        g2 = self.group_of(ev, "f:n2")
        self.assertNotIn("d:D2", g2["recs"])                       # 6400억 vs 6301억(1.6%)이지만 7일 차이 → 금액만으로는 안 묶음

    def test_dart_fix_merged(self):
        E.build(self.root, prices=False)
        g = self.group_of(self.lib(), "d:D3")
        self.assertIn("d:D1", g["recs"])                           # 같은 금액·품목 18일 뒤 = 정정 공시

    def test_market_not_merged(self):
        E.build(self.root, prices=False)
        ev = self.lib()
        self.assertNotEqual(self.group_of(ev, "f:m1")["id"], self.group_of(ev, "f:m2")["id"])

    def test_similar_order(self):
        E.build(self.root, prices=False)
        ev = self.lib()
        g = self.group_of(ev, "f:e2")
        sims = [s["id"] for s in g.get("sim", [])]
        self.assertEqual(sims[0], self.group_of(ev, "f:e1")["id"])  # 같은 회사가 먼저
        self.assertNotIn(self.group_of(ev, "f:e3")["id"], sims)     # 더 늦은 사건은 '과거'가 아님

    def test_party_names(self):
        self.assertEqual(E.party_names("아프리카 소재 선사"), [])
        self.assertIn("싱가포르 전력청", E.party_names("싱가포르 전력청 (SP POWERASSETS LIMITED)"))
        self.assertEqual(E.amounts("2조2646억원과 787억원"), [2.2646e12, 787e8])


if __name__ == "__main__":
    unittest.main()
