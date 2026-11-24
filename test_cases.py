"""닮은 과거 장부(tools/cases.py) 테스트 (인터넷 없이, 임시 폴더의 작은 자료로)

  - 진입가는 공시 다음 거래일 종가 (공시 당일 종가는 쓰지 않는다)
  - 정정 공시(같은 회사·같은 금액 60일 안)는 한 번만 센다
  - 공급망 위쪽으로 1·2차를 찾고, 묶음 칸은 거치지 않는다
  - 사례 30건 미만이면 판정을 '보류'한다

  python -m unittest test_cases.py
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
import cases  # noqa: E402


def days(n, start="2026-01-01"):
    d0, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d0.weekday() < 5:
            out.append(d0.isoformat())
        d0 += dt.timedelta(days=1)
    return out


class Cases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = Path(self.tmp.name)
        (r / "data" / "prices" / "c").mkdir(parents=True)
        (r / "config").mkdir()
        D = days(80)
        flat = [100.0] * 80
        up = [100.0 * (1.01 ** i) for i in range(80)]            # 매일 1% 오름
        for cid, c in (("_KOSPI", flat), ("a", up), ("b", flat), ("c2", up), ("gov", flat)):
            (r / "data" / "prices" / "c" / (cid + ".json")).write_text(json.dumps({"id": cid, "b": "KOSPI", "d": D, "c": c}))
        graph = {"names": {"gov": ["정부", "—", "KR", ""]},
                 "edges": [["b", "a", "부품", ["x"], {"t": "trade"}], ["c2", "b", "소재", ["x"], {"t": "trade"}],
                           ["gov", "a", "보조금", ["x"], {"t": "trade"}]], "peers": []}
        (r / "data" / "graph.json").write_text(json.dumps(graph))
        (r / "data" / "edge_evidence.json").write_text(json.dumps({"edges": {"b>a": {"g": "A"}}}))
        rows = {"1": {"co": "a", "date": D[5], "kind": "수주", "amt": 10, "ratio": 25, "what": "부품"},
                "2": {"co": "a", "date": D[7], "kind": "수주", "amt": 10, "ratio": 25, "what": "부품"}}   # 정정 공시
        (r / "data" / "contracts_old.json").write_text(json.dumps({"rows": rows}))
        self.root, self.D = r, D

    def tearDown(self):
        self.tmp.cleanup()

    def test_entry_next_day(self):
        P = cases.Prices(self.root)
        p = P.path("a", self.D[5])
        self.assertEqual(p["entry"], self.D[6])
        self.assertAlmostEqual(p["x"][0], 1.0, places=2)         # 하루 1% (지수 0%)
        self.assertAlmostEqual(p["pre"], 2.01, places=2)         # 공시 전날 종가 → 다음 날 종가 (공시일 + 다음 날 두 번 1%)

    def test_build(self):
        res = cases.build(self.root)
        self.assertEqual(res["events"]["all"], 1)                 # 정정 공시는 하나로
        g = res["groups"]
        self.assertEqual(g["h0"]["n"], 1)
        self.assertEqual(g["h1"]["n"], 1)                         # b (공급사)
        self.assertEqual(g["h2"]["n"], 1)                         # c2 (공급사의 공급사)
        self.assertNotIn("h3", g)
        self.assertEqual(g["h1|AB"]["n"], 1)
        self.assertEqual(g["h2|C"]["n"], 1)                       # c2>b 는 근거 없음
        self.assertEqual(g["h0"]["v"], "hold")                    # 30건 미만

    def test_paths_skip_entities(self):
        graph = json.loads((self.root / "data" / "graph.json").read_text())
        ch = cases.Chain(graph, {}, None)
        ids = [p[1] for p in ch.paths("a", "부품")]
        self.assertIn("b", ids)
        self.assertNotIn("gov", ids)


if __name__ == "__main__":
    unittest.main()
