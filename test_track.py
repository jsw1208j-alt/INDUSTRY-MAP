"""추정 성적표 테스트 (인터넷 없이 돈다)

  python -m unittest test_track.py
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import spreadrules as SR  # noqa: E402
import track as T  # noqa: E402

GRAPH = {"names": {"skh": ["SK하이닉스", "000660", "KR", ""], "hanmi": ["한미반도체", "042700", "KR", ""],
                   "tsmc": ["TSMC", "2330", "TW", ""]},
         "edges": [["hanmi", "skh", "TC 본더", ["hbm"]], ["tsmc", "skh", "HBM4 베이스 다이 생산", ["hbm"]]]}
WT = {"pairs": {"hanmi>skh": {"n": 2, "ratio": 30.0}}}


def days(n, start="2026-08-03"):
    d, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


DAYS = days(120)


def series(step):            # 매일 step% 씩 오르는 주가
    c, v = [], 100.0
    for _ in DAYS:
        c.append(round(v, 4))
        v *= 1 + step / 100
    return {"d": DAYS, "c": c, "b": "KOSPI", "u": "KRW"}


PX = {"hanmi": series(0.3), "skh": series(0.1), "tsmc": series(-0.2), "_KOSPI": series(0.0)}


def G():
    return SR.make(GRAPH, [], weights=WT, customers={}, rules=SR.load_rules(), sec={})


def fact(**kw):
    f = {"id": "f1", "chain": "hbm", "text": "SK하이닉스 HBM 매출이 두 배로 늘었다.", "kind": "earn", "status": "confirmed",
         "companies": ["skh"], "impact": [{"co": "skh", "dir": "up", "sup": "up"}], "date": DAYS[5]}
    f.update(kw)
    return f


def run(facts, today=None, fixed=""):
    return T.build(facts, G(), lambda c: PX.get(c), lambda k: PX.get("_" + k), today or DAYS[-1], {}, fixed)


class Track(unittest.TestCase):
    def test_groups_and_hits(self):
        res = run([fact()])
        by = {(r["co"], r["g"]) for r in res["rows"]}
        self.assertIn(("hanmi", "sure"), by)          # 공시 30% 짝 → 크기 확인
        self.assertIn(("tsmc", "est"), by)            # 비중 모름 → 추정
        self.assertIn(("skh", "direct"), by)
        h = {r["co"]: r for r in res["rows"]}
        self.assertEqual(h["hanmi"]["o30"], "hit")
        self.assertEqual(h["tsmc"]["o30"], "miss")
        self.assertEqual(h["hanmi"]["w"], 30.0)
        self.assertIn("est", h["tsmc"]["why"])

    def test_horizon_is_calendar_days_and_pending(self):
        res = run([fact(date=DAYS[-15])])
        r = [x for x in res["rows"] if x["co"] == "hanmi"][0]
        self.assertIn("x14", r)
        self.assertNotIn("x30", r)                    # 30일이 아직 안 지남 → 채점 전
        self.assertEqual(res["stats"]["replay"]["sure"]["pending"], 0)
        b = dt.date.fromisoformat(r["b"])
        self.assertLessEqual(dt.date.fromisoformat(r["e14"]), b + dt.timedelta(days=14))

    def test_one_sample_per_fact(self):
        f2 = fact(id="f2", date=DAYS[6], text="SK하이닉스 HBM 증설 투자를 늘렸다.", kind="invest")
        res = run([fact(), f2])
        st = res["stats"]["replay"]["sure"]["h30"]
        self.assertEqual(st["n"], 2)                  # 사실 2개 = 표본 2개

    def test_live_vs_replay(self):
        res = run([fact(), fact(id="f3", date=DAYS[40], text="SK하이닉스 HBM 출하가 늘었다.")], fixed=DAYS[30])
        self.assertEqual({r["m"] for r in res["rows"] if r["f"] == "f1"}, {"replay"})
        self.assertEqual({r["m"] for r in res["rows"] if r["f"] == "f3"}, {"live"})

    def test_held_facts_not_scored(self):
        res = run([fact(status="single")])            # 한 곳 보도는 번지지 않는다 → 번진 회사 채점 없음
        self.assertFalse([r for r in res["rows"] if r["g"] != "direct"])
        res = run([fact(kind="view")])                # 증권사 의견 갈래는 채점하지 않는다
        self.assertEqual(res["rows"], [])

    def test_no_price_is_unscored(self):
        PX2 = dict(PX)
        del PX2["tsmc"]
        res = T.build([fact()], G(), lambda c: PX2.get(c), lambda k: PX2.get("_" + k), DAYS[-1], {}, "")
        self.assertEqual(res["unscored"].get("no_price"), 1)


if __name__ == "__main__":
    unittest.main()
