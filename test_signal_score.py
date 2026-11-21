"""tools/signal_score.py · tools/stats.py 테스트 (인터넷 없이 돈다). 주가는 가상이다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import signal_score as SS  # noqa: E402
import stats as S  # noqa: E402

DAYS = ["2026-01-%02d" % i for i in range(1, 31)]
SER = {"a": {"d": DAYS, "c": [100 + i for i in range(30)], "b": "K"},        # 날마다 1씩 오름
       "b": {"d": DAYS, "c": [100] * 30, "b": "K"},
       "_K": {"d": DAYS, "c": [100] * 30}}


def px():
    return SS.Prices(index={"cos": {"a": {"b": "K"}, "b": {"b": "K"}}}, loader=lambda k: SER.get(k))


class Score(unittest.TestCase):
    def test_entry_is_next_day(self):
        p = px()
        # 1/03 기록 → 1/04 종가 103 에서 사서 5일 뒤 1/09 종가 108
        self.assertAlmostEqual(p.fwd("a", "2026-01-03", 5), (108 / 103 - 1) * 100)
        self.assertIsNone(p.fwd("a", "2026-01-28", 5))           # 아직 날이 안 참

    def test_dedupe_and_direction(self):
        days = {d: {"rows": [{"co": "a", "dir": "up", "quiet": True}, {"co": "a", "dir": "down", "why": ["moved"]},
                             {"co": "b", "dir": "up", "why": ["nopx"]}]} for d in DAYS[:5]}
        vals, pend, n = SS.score(days, px(), {"horizons": [5], "dedupe_days": 20})
        self.assertEqual(n["quiet"], 1)                           # 닷새 기록이어도 20거래일에 한 번
        self.assertEqual(len(vals["quiet"][5]), 1)
        self.assertLess(vals["other"][5][0], 0)                   # 악재로 표시했는데 올랐으면 마이너스
        self.assertEqual(sum(len(v) for g in vals.values() for v in g.values()), 2)   # 주가 없는 줄은 뺀다

    def test_stats(self):
        self.assertEqual(S.summary([1.0] * 5, 30)["verdict"], "표본 부족")
        self.assertEqual(S.summary([1.0 + (i % 3) * 0.1 for i in range(40)], 30)["verdict"], "플러스")
        self.assertEqual(S.summary([(-1) ** i for i in range(40)], 30)["verdict"], "구별 안 됨")
        lo, hi = S.wilson(52, 100)
        self.assertTrue(0.41 < lo < 0.43 and 0.61 < hi < 0.63)
        self.assertEqual(S.rate_vs_base(40, 100, 0.33)["verdict"], "기준과 구별 안 됨")
        self.assertEqual(S.rate_vs_base(60, 100, 0.33)["verdict"], "기준보다 높음")


if __name__ == "__main__":
    unittest.main()
