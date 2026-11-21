"""tools/factcheck.py 테스트 — 평가단(2026-11)이 찾은 실제 오류가 다시 통과하지 못하는지 (인터넷 없이 돈다)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import factcheck as F  # noqa: E402

WIN = {"from": "2026-11-19T06:00:00Z", "to": "2026-11-19T08:41:00Z"}
SRC = [{"name": "연합뉴스", "url": "https://www.yna.co.kr/view/AKR1", "evidence": ""}]


def ctx(history=(), contracts=None):
    return {"history": list(history), "contracts": contracts or {}, "rules": {}}


def run(text, evid, companies=("x",), c=None, **kw):
    f = {"text": text, "companies": list(companies), "sources": kw.pop("sources", SRC)}
    f.update(kw)
    return F.check_fact(f, "newid", list(evid), WIN, c)


class Modality(unittest.TestCase):
    def test_forecast_number_as_fact(self):        # 엔비디아 '75%'
        e, _ = run("엔비디아가 젠슨 황 퇴진 뒤 첫 실적에서 매출 75% 증가를 내걸었다.",
                   ["4분기 매출 가이던스 650억달러, 전년 대비 75% 증가 전망", "엔비디아 3분기 매출 1158억달러"])
        self.assertTrue(any("75" in x and "전망" in x for x in e), e)
        e, _ = run("엔비디아는 4분기 매출이 75% 늘 것이라는 전망(가이던스)을 내놨다.", ["4분기 매출 가이던스 전년 대비 75% 증가 전망"])
        self.assertEqual(e, [])

    def test_plan_as_done(self):                   # 앤트로픽 '상장했다'
        e, _ = run("앤트로픽이 나스닥에 상장했다. 공모가는 83달러다.", ["앤트로픽, 나스닥 상장 앞두고 공모가 83달러 확정"])
        self.assertTrue(any("상장" in x and "앞두고" in x for x in e), e)
        e, _ = run("앤트로픽이 나스닥 상장을 앞두고 공모가를 83달러로 정했다.", ["앤트로픽, 나스닥 상장 앞두고 공모가 83달러 확정"])
        self.assertEqual(e, [])

    def test_provisional_as_final(self):           # 리노공업 '단체협약을 맺었다'
        e, _ = run("리노공업 노사가 첫 단체협약을 맺었다.", ["리노공업 노조, 임단협 잠정합의안 가결"])
        self.assertTrue(any("잠정" in x for x in e), e)
        e, _ = run("리노공업 노조가 임단협 잠정합의안을 가결했다.", ["리노공업 노조, 임단협 잠정합의안 가결"])
        self.assertEqual(e, [])

    def test_valuation_as_profit(self):            # SKT '15.7배 수익을 냈다'
        e, _ = run("SK텔레콤이 앤트로픽 상장으로 투자 3년 만에 15.7배 수익을 냈다.", ["SKT, 앤트로픽 지분 가치 15.7배로 불어나"])
        self.assertTrue(any("평가" in x for x in e), e)
        e, _ = run("SK텔레콤의 앤트로픽 지분 평가가치가 투자 3년 만에 15.7배가 됐다.", ["SKT, 앤트로픽 지분 가치 15.7배로 불어나"])
        self.assertEqual(e, [])

    def test_plain_fact_passes(self):
        e, _ = run("한화오션이 VLCC 2척을 3642억원에 수주했다.", ["한화오션, VLCC 2척 3642억원 수주"])
        self.assertEqual(e, [])


class Attribution(unittest.TestCase):
    def test_who_said(self):
        e, _ = run("SK하이닉스의 내년 HBM 영업이익이 30% 늘 것이란 전망이 나왔다.", ["HBM 영업이익 30% 증가 전망"])
        self.assertTrue(any("주체" in x for x in e), e)
        e, _ = run("DS투자증권은 SK하이닉스의 내년 HBM 영업이익이 30% 늘 것으로 전망했다.", ["DS투자증권 HBM 영업이익 30% 증가 전망"])
        self.assertEqual(e, [])


class Counters(unittest.TestCase):
    def test_strike_days_must_follow_dates(self):  # 리노공업 50일(11.16) → 62일(11.19)
        h = [{"id": "a", "text": "리노공업 노조 파업이 50일째 이어졌다.", "companies": ["leeno"], "day": "2026-11-16"}]
        e, _ = run("리노공업 노조 파업이 62일째다.", ["파업 62일째"], ("leeno",), ctx(h), date="2026-11-19")
        self.assertTrue(any("이어지지" in x for x in e), e)
        e, _ = run("리노공업 노조 파업이 53일째다.", ["파업 53일째"], ("leeno",), ctx(h), date="2026-11-19")
        self.assertFalse(any("이어지지" in x for x in e), e)

    def test_ytd_count_not_decreasing(self):
        h = [{"id": "a", "text": "한화오션은 올해만 24척째 수주했다.", "companies": ["ocean"], "day": "2026-11-10"}]
        e, _ = run("한화오션이 VLCC 2척을 수주했다. 올해 22척째다.", ["VLCC 2척 수주 올해 22척째"], ("ocean",), ctx(h), date="2026-11-19")
        self.assertTrue(any("누적" in x for x in e), e)


class Repeat(unittest.TestCase):
    H = [{"id": "old1", "text": "HD건설기계가 PSI에 엔진 1600억원어치를 공급한다.", "companies": ["hdce"], "day": "2026-11-11"}]

    def test_same_fact_again_rejected(self):
        e, _ = run("HD건설기계가 PSI와 1600억원 규모 엔진 공급계약을 맺었다.", ["HD건설기계 PSI 엔진 1600억"], ("hdce",), ctx(self.H), date="2026-11-19")
        self.assertTrue(any("이미 실린" in x for x in e), e)

    def test_update_needs_new_point(self):
        e, add = run("HD건설기계가 PSI에 엔진 1600억원어치를 공급한다.", ["PSI 1600억"], ("hdce",), ctx(self.H), date="2026-11-19", update_of="old1")
        self.assertTrue(any("달라진" in x for x in e), e)
        e, add = run("HD건설기계의 PSI 엔진 공급 규모가 1600억원에서 2100억원으로 늘었다.", ["PSI 엔진 1600억 2100억"], ("hdce",),
                     ctx(self.H), date="2026-11-19", update_of="old1")
        self.assertEqual(e, [])
        self.assertEqual(add["update_of"], "old1")

    def test_dart_already_disclosed_is_late(self):  # HD건설기계 PSI (11.10 공시 1655억) 를 11.19 사실로
        rows = {"20261110000123": {"co": "hdce", "kind": "수주", "date": "2026-11-10", "amt": 165500000000}}
        e, add = run("HD건설기계가 PSI에 1600억원 규모 엔진을 공급한다.", ["HD건설기계 PSI 1600억"], ("hdce",), ctx((), rows), date="2026-11-19")
        self.assertEqual(e, [])
        self.assertTrue(add["late"])
        self.assertEqual(add["event_date"], "2026-11-10")
        self.assertTrue(add["dart"])

    def test_dart_same_week_confirms_not_late(self):
        rows = {"r": {"co": "ocean", "kind": "수주", "date": "2026-11-19", "amt": 364200000000}}
        e, add = run("한화오션이 VLCC 2척을 3642억원에 수주했다.", ["VLCC 2척 3642억원"], ("ocean",), ctx((), rows), date="2026-11-19")
        self.assertEqual(e, [])
        self.assertTrue(add["dart"])
        self.assertNotIn("late", add)

    def test_rerun_cue_needs_event_date(self):      # SK하이닉스 '3년치 물량' (10.28 컨콜)
        ev = ["SK하이닉스는 지난달 컨퍼런스콜에서 2029년까지 물량이 완판됐다고 밝혔다"]
        e, _ = run("SK하이닉스 이천 공장은 3년치 물량 주문이 가득 찼다고 밝혔다.", ev, ("skh",), ctx(), date="2026-11-19")
        self.assertTrue(any("event_date" in x for x in e), e)
        e, add = run("SK하이닉스 이천 공장은 3년치 물량 주문이 가득 찼다고 밝혔다.", ev, ("skh",), ctx(), date="2026-11-19",
                     event_date="2026-10-28")
        self.assertEqual(e, [])
        self.assertTrue(add["late"])


class Basis(unittest.TestCase):
    G = [{"name": "구글뉴스", "url": "https://news.google.com/rss/articles/abc", "evidence": ""}]

    def test_google_only_cannot_carry_direction(self):
        e, add = run("한화오션이 VLCC 2척을 수주했다.", ["한화오션 VLCC 2척 수주"], sources=self.G, tone="up")
        self.assertTrue(any("원문" in x for x in e), e)
        e, add = run("한화오션이 VLCC 2척을 수주했다.", ["한화오션 VLCC 2척 수주"], sources=self.G)
        self.assertEqual((e, add["basis"]), ([], "title"))

    def test_expected(self):
        _, add = run("대한항공이 중국 노선 확대를 검토한다는 관측이 나온다.", ["대한항공 중국 노선 확대 검토"])
        self.assertEqual(add["basis"], "expected")

    def test_dart_link(self):
        _, add = run("한화오션이 VLCC 2척을 수주했다.", ["VLCC 2척"], sources=[{"name": "DART", "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=1"}])
        self.assertTrue(add["dart"])


class Money(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(F.money("3642억원"), [364200000000.0])
        self.assertEqual(F.money("1조2000억원 규모"), [1200000000000.0])
        self.assertEqual(F.money("1조원"), [1e12])


if __name__ == "__main__":
    unittest.main()
