"""tools/radar.py 테스트 (인터넷 없이 돈다)"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import lead as L  # noqa: E402
import radar as R  # noqa: E402

GRAPH = {
    "names": {"hhi": ["HD현대중공업"], "dsi": ["동성화인텍"], "kc": ["한국카본"], "shi": ["삼성중공업"], "ocean": ["한화오션"],
              "owners": ["글로벌 선주"]},
    "edges": [["dsi", "hhi", "LNG 보냉재", ["ship"]], ["kc", "hhi", "보냉재", ["ship"]], ["hhi", "owners", "LNG선", ["ship"]],
              ["kc", "shi", "보냉재", ["ship"]]],
    "peers": [{"ch": "ship", "t": "조선 3사", "m": ["hhi", "shi", "ocean"]}],
}


class Hits(unittest.TestCase):
    def test_levels(self):
        f = {"companies": ["hhi"], "impact": [{"co": "hhi", "dir": "up", "sup": "up", "peer": "down"}]}
        h = R.hits(L.Graph(GRAPH), f, "ship")
        self.assertEqual(h["hhi"], [0, "up", "", ""])
        self.assertEqual(h["dsi"], [1, "up", "hhi", "sup"])
        self.assertEqual(h["shi"], [1, "down", "hhi", "peer"])
        self.assertNotIn("owners", h)                      # 고객 쪽 방향을 안 적었으면 고객으로는 안 번진다

    def test_mixed_and_named_wins(self):
        f = {"companies": ["hhi", "shi"], "impact": [{"co": "hhi", "dir": "up", "sup": "up", "peer": "up"},
                                                     {"co": "shi", "dir": "down", "sup": "down"}]}
        h = R.hits(L.Graph(GRAPH), f, "ship")
        self.assertEqual(h["shi"], [0, "down", "", ""])    # 이름이 나온 회사는 자기 표시를 따른다
        self.assertEqual(h["kc"][1], "mixed")              # 두 회사의 공급사: 호재와 악재가 같이 닿음

    def test_tone_only(self):
        h = R.hits(L.Graph(GRAPH), {"companies": ["hhi"], "tone": "down"}, "ship")
        self.assertEqual(h, {"hhi": [0, "down", "", ""]})

    def test_build_window_and_names(self):
        now = dt.datetime(2026, 11, 13, 9, 0, tzinfo=dt.timezone.utc)
        dg = {"chains": {"ship": [
            {"id": "new", "window_to": "2026-11-13T08:00:00Z", "text": "새 소식", "companies": ["hhi"],
             "impact": [{"co": "hhi", "dir": "up", "sup": "up"}]},
            {"id": "old", "window_to": "2026-11-09T08:00:00Z", "text": "지난 소식", "companies": ["hhi"]},
            {"id": "none", "window_to": "2026-11-13T07:00:00Z", "text": "회사 없음", "companies": []}]}}
        out = R.build(dg, GRAPH, now, rules={})          # 규칙 없는 예전 계산
        self.assertEqual([i["id"] for i in out["items"]], ["new"])
        self.assertEqual(out["names"], {"dsi": "동성화인텍", "hhi": "HD현대중공업", "kc": "한국카본"})


if __name__ == "__main__":
    unittest.main()
