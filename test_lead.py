"""tools/lead.py 테스트 (인터넷 없이 돈다)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import lead as L  # noqa: E402
import weights as W  # noqa: E402

GRAPH = {
    "names": {},
    "edges": [["dsi", "hhi", "LNG 보냉재", ["ship"]], ["kc", "hhi", "보냉재", ["ship"]], ["hhi", "owners", "LNG선", ["ship"]],
              ["x", "hhi", "선박 대금", ["ship"]]],
    "peers": [{"ch": "ship", "t": "조선 3사", "m": ["hhi", "shi", "ocean"]}],
}
COS = {"hhi": {"name": "HD현대중공업", "aliases": []}, "dsi": {"name": "동성화인텍", "aliases": []},
       "kc": {"name": "한국카본", "aliases": []}, "shi": {"name": "삼성중공업", "aliases": []}}


def fact(i, day, cos, impact=None, tone=None, why="일감이 는다"):
    f = {"id": i, "date": day, "companies": cos, "window_to": day + "T05:00:00Z", "why": why}
    if impact:
        f["impact"] = impact
    if tone:
        f["tone"] = tone
    return f


class Pointers(unittest.TestCase):
    def test_spread(self):
        G = L.Graph(GRAPH)
        p = L.pointers(G, fact("a", "2026-10-01", ["hhi"], [{"co": "hhi", "dir": "up", "sup": "up", "peer": "down"}]), "ship")
        self.assertEqual(p["hhi"], ("직접", "hhi", ""))
        self.assertEqual(p["dsi"], ("공급망", "hhi", "sup"))
        self.assertIn("kc", p)
        self.assertNotIn("x", p)          # 대금은 거래가 아니다
        self.assertNotIn("shi", p)        # 경쟁사는 세지 않는다

    def test_peer_up_ignored(self):
        p = L.pointers(L.Graph(GRAPH), fact("a", "2026-10-01", ["hhi"], [{"co": "hhi", "dir": "down", "peer": "up"}]), "ship")
        self.assertEqual(p, {})

    def test_tone_direct(self):
        p = L.pointers(L.Graph(GRAPH), fact("a", "2026-10-01", ["shi"], tone="up"), "ship")
        self.assertEqual(p, {"shi": ("직접", "shi", "")})

    def test_shown_day_kst(self):
        self.assertEqual(L.shown_day({"window_to": "2026-10-01T16:00:00Z"}), "2026-10-02")
        self.assertEqual(L.shown_day({"date": "2026-10-01"}), "2026-10-01")


class Judge(unittest.TestCase):
    def setUp(self):
        self.G = L.Graph(GRAPH)
        self.R = W.Resolver(COS, {"owners": ["글로벌 선주·해운사", "—", "GL", ""]}, {})
        self.facts = [("ship", fact("old", "2026-09-01", ["shi"], tone="up")),
                      ("ship", fact("a", "2026-10-10", ["hhi"], [{"co": "hhi", "dir": "up", "sup": "up"}]))]

    def run_(self, rows, done=()):
        return L.judge(rows, self.facts, self.G, self.R, set(done), "2026-11-13")

    def test_hit_same_party(self):
        out, start = self.run_({"1": {"co": "dsi", "date": "2026-10-26", "kind": "수주", "party": "HD현대중공업(주)", "ratio": 26.0}})
        self.assertEqual(start, "2026-10-01")
        r = out["1"]
        self.assertEqual((r["hit"], r["kind"], r["via"], r["same"], r["days"], r["fact"]), (1, "공급망", "hhi", 1, 16, "a"))

    def test_same_day_not_counted(self):
        out, _ = self.run_({"1": {"co": "dsi", "date": "2026-10-10", "kind": "수주", "party": "HD현대중공업"}})
        self.assertEqual(out["1"]["hit"], 0)

    def test_outside_lookback(self):
        out, _ = self.run_({"1": {"co": "dsi", "date": "2026-11-12", "kind": "수주", "party": "x"}})
        self.assertEqual(out["1"]["hit"], 0)        # 33일 전 사실은 넘는다

    def test_skips(self):
        rows = {"1": {"co": "dsi", "date": "2026-09-20", "kind": "수주"},           # 판정 시작 전
                "2": {"co": "dsi", "date": "2026-10-20", "kind": "수주", "fix": 1},  # 정정
                "3": {"co": "dsi", "date": "2026-10-20", "kind": "수주", "via": "자회사"},
                "4": {"co": "dsi", "date": "2026-10-20", "kind": "수주 해지"},
                "5": {"co": "dsi", "date": "2026-10-20", "kind": "수주"}}
        out, _ = self.run_(rows, done={"5"})
        self.assertEqual(out, {})

    def test_miss_kept(self):
        out, _ = self.run_({"1": {"co": "zzz", "date": "2026-10-20", "kind": "수주", "party": "누군가"}})
        self.assertEqual(out["1"], {"co": "zzz", "date": "2026-10-20", "party": "누군가", "hit": 0})

    def test_stats(self):
        st = L.stats({"1": {"hit": 1, "kind": "공급망", "same": 1, "days": 16}, "2": {"hit": 1, "kind": "직접", "days": 3},
                      "3": {"hit": 0}})
        self.assertEqual(st, {"n": 3, "hit": 2, "chain": 1, "same": 1, "direct": 1, "median_days": 16})


class V2(unittest.TestCase):
    def test_kind_and_once_per_fact(self):
        G = L.Graph(GRAPH)
        up = [{"co": "hhi", "dir": "up", "sup": "up"}]
        facts = [("ship", dict(fact("earn", "2026-10-05", ["hhi"], up), kind="earn")),       # 실적 기사: v2 에서는 안 셈
                 ("ship", dict(fact("ord", "2026-10-06", ["hhi"], up), kind="order")),
                 ("ship", dict(fact("t", "2026-10-07", ["hhi"], up), kind="order", basis="title"))]
        rows = {"1": {"co": "dsi", "date": "2026-10-20"}, "2": {"co": "kc", "date": "2026-10-21"},
                "3": {"co": "zzz", "date": "2026-10-22"}}
        L.judge_v2(rows, facts, G, "2026-11-13")
        self.assertEqual(rows["1"]["v2"]["f"], ["ord"])
        self.assertAlmostEqual(rows["1"]["v2"]["base"], 2 / 3, places=3)    # 공시 낸 3곳 가운데 2곳(dsi·kc)이 이미 '호재 가능'
        st = L.stats_v2(rows, min_n=1)
        self.assertEqual((st["k"], st["n"], st["facts"]), (1, 3, 1))   # 사실 'ord' 하나로 두 공시를 맞힌 것으로 세지 않음

    def test_v2_kept(self):
        rows = {"1": {"co": "dsi", "date": "2026-10-20", "v2": {"f": ["x"], "base": 0.1}}}
        L.judge_v2(rows, [], L.Graph(GRAPH), "2026-11-13")
        self.assertEqual(rows["1"]["v2"]["f"], ["x"])                  # 한 번 붙인 v2 는 고치지 않는다


if __name__ == "__main__":
    unittest.main()
