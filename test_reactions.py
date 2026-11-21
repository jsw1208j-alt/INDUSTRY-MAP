"""tools/reactions.py 테스트 (인터넷 없이 돈다). 주가는 가상이다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import reactions as R  # noqa: E402

D = ["2026-11-%02d" % i for i in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)]
UP = {"d": D, "c": [100, 100, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119], "b": "K", "u": "KRW"}   # 11/04 에 10% 뜀
BENCH = {"d": D, "c": [100] * len(D)}


def f(i, **kw):
    x = {"id": i, "date": "2026-11-04", "kind": "order", "text": "A사 수주", "impact": [{"co": "a", "dir": "up"}]}
    x.update(kw)
    return x


def run(facts, universe=None, extra=None):
    ser = dict({"a": UP, "_K": BENCH}, **(extra or {}))
    return R.build(facts, ser.get, lambda k: ser.get("_" + k) if k else None, universe=universe)


class Base(unittest.TestCase):
    def test_publish_time(self):
        # 장중(한국 10시)에 올라옴 → 그날(11/04) 종가 110 에서 잰다. 전날 종가(100)에서 재면 +10% 가 공짜로 들어간다
        r = run([f("a", window_to="2026-11-04T01:00:00Z")])["rows"][0]
        self.assertEqual(r["b"], "2026-11-04")
        # 장 마감 뒤(한국 18시) → 다음 거래일
        r = run([f("a", window_to="2026-11-04T09:00:00Z")])["rows"][0]
        self.assertEqual(r["b"], "2026-11-05")
        # 시각이 없으면 다음 거래일 (늦게 잡는 쪽)
        self.assertEqual(run([f("a")])["rows"][0]["b"], "2026-11-05")

    def test_v1_kept_for_comparison(self):
        res = run([f("a")])
        self.assertEqual(res["stats_v1"]["up"]["agree"], 1)        # 예전 방식: 전날 종가에서 → +10% '맞힘'

    def test_skips(self):
        self.assertEqual(R.skip_reason({"kind": "market"}), "kind")
        self.assertEqual(R.skip_reason({"kind": "earn", "text": "A사 주가 12% 급등"}), "price")
        self.assertEqual(R.skip_reason({"kind": "order", "text": "목표주가 상향"}), "price")
        self.assertEqual(R.skip_reason({"kind": "order", "basis": "title"}), "title")
        self.assertIsNone(R.skip_reason({"kind": "order", "text": "1조원 수주"}))
        res = run([f("a", kind="view")])
        self.assertEqual(res["rows"][0]["skip"], "kind")
        self.assertEqual(res["stats"]["up"]["h5"]["n"], 0)

    def test_one_sample_per_fact(self):
        two = dict(UP)
        res = run([f("a", impact=[{"co": "a", "dir": "up"}, {"co": "b", "dir": "up"}])], extra={"b": two})
        self.assertEqual(len(res["rows"]), 2)
        self.assertEqual(res["stats"]["up"]["h5"]["n"], 1)         # 회사가 둘이어도 사실 하나 = 표본 하나

    def test_base_rate(self):
        flat = {"d": D, "c": [100] * len(D), "b": "K"}
        extra = {"z%d" % i: flat for i in range(25)}
        res = run([f("a")], universe=["a"] + list(extra), extra=extra)
        vb = res["stats"]["up"]["h5"]["vs_base"]
        self.assertAlmostEqual(vb["base"], 100 / 26, places=1)     # 26곳 가운데 지수를 이긴 곳은 a 하나


if __name__ == "__main__":
    unittest.main()
