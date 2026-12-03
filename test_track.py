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


class PointInTime(unittest.TestCase):
    """HEF-T01 F-011 · T02 PIT-008/009/010: 사실 날짜 기준 그래프·승격·직접 증거. 미래 자료가 과거 채점 대상을 바꾸지 않는다"""

    def at(self, wt_first=None):
        """그날 기준 그래프 함수 흉내: hanmi>skh 계약이 wt_first 에 처음 공시"""
        def G_at(day):
            w = WT if (wt_first is None or wt_first < day) else {"pairs": {}}
            return SR.make(GRAPH, [], weights=w, customers={}, rules=SR.load_rules(), sec={}, as_of=day)
        return G_at

    def build(self, facts, G_at, conf=None, fixed="", frozen=None):
        return T.build(facts, G_at, lambda c: PX.get(c), lambda k: PX.get("_" + k), DAYS[-1], {}, fixed, conf=conf, frozen=frozen)

    def groups(self, res):
        return {(r["co"], r["dir"], r["g"]) for r in res["rows"]}

    def test_future_contract_does_not_upgrade_past_link(self):
        # 계약이 사실 뒤(DAYS[30])에 공시 → 사실 날(DAYS[5]) 기준으로는 hanmi→skh 가 '확인된 연결' 이 아니다
        late = self.groups(self.build([fact()], self.at(wt_first=DAYS[30])))
        early = self.groups(self.build([fact()], self.at(wt_first=DAYS[0])))
        self.assertIn(("hanmi", "up", "sure"), early)
        self.assertNotIn(("hanmi", "up", "sure"), late)

    def test_next_day_opposite_fact_keeps_past_targets(self):
        # PIT-008: D+1 에 hanmi 자기 악재가 나와도 D+0 번짐 대상(hanmi up)은 그대로
        f0 = fact()
        f1 = fact(id="f2", text="한미반도체 수주 취소", companies=["hanmi"], impact=[{"co": "hanmi", "dir": "down"}], date=DAYS[6])
        def G_at(day):
            return SR.make(GRAPH, [f0, f1], weights=WT, customers={}, rules=SR.load_rules(), sec={}, as_of=day)
        rows = [r for r in self.build([f0], G_at)["rows"] if r["f"] == "f1"]
        self.assertIn(("hanmi", "up"), {(r["co"], r["dir"]) for r in rows})
        # 지금 화면(as_of 없음)은 앞뒤 하루를 보므로 지운다 — 화면 동작은 그대로
        g_now = SR.make(GRAPH, [f0, f1], weights=WT, customers={}, rules=SR.load_rules(), sec={})
        self.assertNotIn(("hanmi", "up"), {(cid, d) for cid, d, _, _ in T.targets(g_now, f0, lambda i: False)})

    def test_later_promotion_is_new_sample_not_past(self):
        # PIT-009: 단독 보도가 D+5 에 승격 → D+0 기준으로는 번지지 않고, 승격 시각 기준 새 표본(ev=promo)
        single = fact(status="single")
        conf = {"rows": {"f1": {"by": "outlets", "at": DAYS[10] + "T01:00:00Z"}}}
        res = self.build([single], self.at(wt_first=DAYS[0]), conf=conf)
        spread = [r for r in res["rows"] if r["co"] != "skh"]
        self.assertTrue(spread)
        self.assertTrue(all(r.get("ev") == "promo" and r["d0"] == DAYS[10] for r in spread))
        # at 이 사실 날짜 전이면 처음부터 승격 상태
        conf2 = {"rows": {"f1": {"by": "outlets", "at": DAYS[1] + "T01:00:00Z"}}}
        res2 = self.build([single], self.at(wt_first=DAYS[0]), conf=conf2)
        self.assertTrue(all(not r.get("ev") for r in res2["rows"]))

    def test_future_termination_keeps_past_relation(self):
        # PIT-010: until(끝난 달)이 사실 뒤면 그날엔 관계가 있었다
        g = {"names": GRAPH["names"], "edges": [["hanmi", "skh", "TC 본더", ["hbm"], {"until": DAYS[60][:7]}],
                                                ["tsmc", "skh", "HBM4 베이스 다이 생산", ["hbm"]]]}
        G_past = SR.make(g, [], weights=WT, customers={}, rules=SR.load_rules(), sec={}, as_of=DAYS[5])
        self.assertIn("hanmi", {cid for cid, _, _, _ in T.targets(G_past, fact(), lambda i: False)})
        G_after = SR.make(g, [], weights=WT, customers={}, rules=SR.load_rules(), sec={}, as_of=DAYS[90])
        self.assertNotIn("hanmi", {cid for cid, _, _, _ in T.targets(G_after, fact(), lambda i: False)})

    def test_live_targets_frozen(self):
        # 운영 예측 고정: 지난 실행의 live 대상을 그대로 이어받는다 (그래프가 바뀌어도)
        frozen = {("f1", DAYS[5]): [("tsmc", "up", "est", None)]}
        res = self.build([fact()], self.at(wt_first=DAYS[0]), fixed=DAYS[0], frozen=frozen)
        self.assertEqual({(r["co"], r["dir"], r["g"]) for r in res["rows"]}, {("tsmc", "up", "est")})
        self.assertTrue(all(r.get("fz") for r in res["rows"]))
        self.assertEqual(T.frozen_from({"pit_v": 0, "rows": [{"m": "live", "f": "x", "d0": "d", "co": "a", "dir": "up", "g": "est"}]}), {})
