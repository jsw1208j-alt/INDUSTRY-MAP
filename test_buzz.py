"""tools/buzz.py 시끄러움 계산 테스트 (인터넷 없이 돈다). 기사는 가상이다."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import buzz as B  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 3, 0, tzinfo=dt.timezone.utc)
PUB = "2026-11-20T01:00:00Z"
HIST = {"co": {"2026-11-%02d" % d: {"_all": 1000, "x": 1} for d in range(5, 20)}}


def arts(titles, co="x"):
    return {"u%d" % i: ([co], t, "언론%d" % i, PUB, ["semi"], "") for i, t in enumerate(titles)}


class Hot(unittest.TestCase):
    def test_pr_excluded(self):
        a = arts(["X사, 올해의 브랜드 대상 수상"] * 8 + ["X사 공장 증설 착수"])
        hot, most, _ = B.hot_companies(a, HIST, NOW, {"x": {}})
        row = [r for r in most if r["co"] == "x"][0]
        self.assertEqual((row["n"], row["pr"]), (1, 8))
        self.assertEqual(hot, [])

    def test_one_story_not_hot(self):
        a = arts(["X사, 美 업체와 1조원 공급 계약"] * 6)
        hot, _, _ = B.hot_companies(a, HIST, NOW, {"x": {}})
        self.assertEqual(hot, [])                                    # 같은 이야기 하나를 여러 곳이 옮긴 것

    def test_many_stories_hot(self):
        a = arts(["X사 1조원 공급 계약", "X사 주가 급등 이유는", "X사 증설 검토", "X사 노조 파업 예고", "X사 신임 대표 선임", "X사 실적 발표"])
        hot, _, _ = B.hot_companies(a, HIST, NOW, {"x": {}})
        self.assertEqual([r["co"] for r in hot], ["x"])

    def test_stories(self):
        self.assertEqual(B.stories(["[단독] X사, 1조 수주", "X사, 1조 수주", "Y사 증설"]), 2)


if __name__ == "__main__":
    unittest.main()
