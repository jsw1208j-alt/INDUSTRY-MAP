"""신뢰 등급·사건 상태·발행 전 검사 테스트 (인터넷 없이 돈다)

  python -m unittest test_trust.py
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import trust  # noqa: E402

NEWS = [{"name": "연합뉴스", "url": "https://www.yna.co.kr/view/1"}]
TWO = NEWS + [{"name": "한국경제", "url": "https://www.hankyung.com/article/2"}]


def fact(text, **kw):
    f = {"id": "0123456789ab", "text": text, "companies": [], "sources": NEWS, "status": "single",
         "window_to": "2026-11-21T06:00:00Z"}
    f.update(kw)
    return f


class Tier(unittest.TestCase):
    def test_official_link_is_tier1(self):
        sec = [{"name": "SEC", "url": "https://www.sec.gov/Archives/edgar/data/1045810/x.htm"}]
        self.assertEqual(trust.tier_of(fact("엔비디아가 CEO 교체를 발표했다.", sources=NEWS + sec)), 1)
        gov = [{"name": "산업부", "url": "https://www.motir.go.kr/kor/article/1"}]
        self.assertEqual(trust.tier_of(fact("9월 반도체 수출이 603억달러였다.", sources=gov)), 1)

    def test_dart_ledger_is_tier1(self):
        self.assertEqual(trust.tier_of(fact("대한전선이 2717억원어치 케이블을 공급한다.", dart=True)), 1)

    def test_report_about_filing_stays_tier3(self):
        # 기사가 '공시했다'고 써도 원문 링크·장부 확인이 없으면 보도다
        self.assertEqual(trust.tier_of(fact("삼성전자가 1조원 규모 공급계약을 공시했다.", kind="order")), 3)

    def test_market_numbers_are_tier2(self):
        self.assertEqual(trust.tier_of(fact("코스피가 3.59% 내린 5100.50에 마감했다.", kind="market")), 2)
        self.assertEqual(trust.tier_of(fact("브렌트유 선물이 배럴당 92.57달러로 마감했다.", kind="market")), 2)

    def test_market_forecast_or_other_kind_is_tier3(self):
        self.assertEqual(trust.tier_of(fact("트렌드포스는 4분기 D램 고정거래가격이 5% 오를 것으로 전망했다.", kind="market")), 3)
        self.assertEqual(trust.tier_of(fact("올해 한국을 찾은 외국인 관광객이 2000만명을 넘었다.", kind="market")), 3)
        self.assertEqual(trust.tier_of(fact("코스피 5000 돌파를 앞두고 증권사 실적이 늘었다.", kind="earn")), 3)


class State(unittest.TestCase):
    def test_denied(self):
        t = "디인포메이션은 소프트뱅크가 SK하이닉스 인수 자금을 문의했다고 보도했다. 소프트뱅크는 더 이상 적극 검토하지 않는다고 밝혔다."
        self.assertEqual(trust.state_of(fact(t, status="confirmed")), "denied")
        self.assertEqual(trust.state_of(fact("엔비디아는 젠슨 황 CEO 퇴진설을 일축했다.")), "denied")
        self.assertEqual(trust.state_of(fact("TSMC는 생산설을 공식 부인했다.")), "denied")

    def test_policy_no_plan_is_not_denial(self):
        self.assertNotEqual(trust.state_of(fact("재무장관이 H200 판매 허용 정책을 바꿀 계획이 없다고 말했다.")), "denied")

    def test_forecast(self):
        self.assertEqual(trust.state_of(fact("DS투자증권은 SK하이닉스 영업이익이 내년 443조8000억원에 이를 것으로 전망했다.")), "forecast")
        self.assertEqual(trust.state_of(fact("목표가를 올렸다.", kind="view")), "forecast")
        self.assertEqual(trust.state_of(fact("증설을 검토한다.", basis="expected")), "forecast")

    def test_official_reported_single(self):
        self.assertEqual(trust.state_of(fact("HD현대중공업이 LPG선 4척을 수주했다.", dart=True)), "official")
        self.assertEqual(trust.state_of(fact("HD현대중공업이 LPG선 4척을 수주했다.", status="confirmed")), "reported")
        self.assertEqual(trust.state_of(fact("HD현대중공업이 LPG선 4척을 수주했다.")), "single")


class Units(unittest.TestCase):
    def test_magnitude_mismatch(self):
        e = trust.unit_errors("영업이익이 443조8000억원에 이를 것으로 전망했다.", ["영업이익 443억8000만원 전망"])
        self.assertTrue(any("443" in x and "단위" in x for x in e))

    def test_same_units_pass(self):
        self.assertEqual(trust.unit_errors("영업이익 443조8000억원", ["443조 8,000억 원으로 제시"]), [])
        self.assertEqual(trust.unit_errors("외국인이 10조4427억원어치 순매도했다.", ["10조4427억원어치를 순매도"]), [])

    def test_currency_mismatch_against_english(self):
        self.assertTrue(trust.unit_errors("약 1조원에 사들일 자금", ["about $1 trillion to buy SK Hynix"]))
        self.assertEqual(trust.unit_errors("약 1조달러에 사들일 자금", ["about $1 trillion to buy SK Hynix"]), [])

    def test_number_without_unit_in_source_is_not_judged(self):
        # 근거에 그 숫자의 단위가 없으면(표·제목 등) 단위 검사는 하지 않는다 — 숫자 자체는 digest.py 1단계가 본다
        self.assertEqual(trust.unit_errors("수주액은 2721억원이다.", ["계약금액 2721 (단위: 억원)"]), [])

    def test_counts_are_not_money(self):
        self.assertEqual(trust.unit_errors("관광객이 2000만명을 넘었다.", ["2000만 명을 돌파"]), [])

    def test_yen_not_confused_with_company_name(self):
        self.assertEqual(trust.unit_errors("시총 5조 엔비디아", ["5조원"]), [])


class Leader(unittest.TestCase):
    def test_single_outlet_ceo_change_is_weak(self):
        f = fact("진에어가 이진호 부사장을 새 대표로 내정했다.")
        self.assertTrue(trust.leader_weak(f))
        self.assertEqual(trust.annotate(f).get("weak"), "leader")

    def test_two_outlets_or_official_not_weak(self):
        self.assertFalse(trust.leader_weak(fact("진에어가 이진호 부사장을 새 대표로 내정했다.", sources=TWO)))
        sec = [{"name": "SEC", "url": "https://www.sec.gov/x"}]
        self.assertFalse(trust.leader_weak(fact("젠슨 황이 CEO에서 물러났다.", sources=sec)))

    def test_rumor_or_denial_not_judged_here(self):
        # 후보 거론·퇴진설 일축은 경영진 변경 '사실'이 아니라 전망·부인 상태로 따로 표시된다
        self.assertFalse(trust.leader_weak(fact("리사 수 AMD CEO도 후임 후보로 거론된다.")))

    def test_non_leader_not_weak(self):
        self.assertFalse(trust.leader_weak(fact("삼성전자가 HBM4를 양산한다.")))

    def test_weak_mark_clears_when_confirmed(self):
        store = {"chains": {"air": [fact("진에어가 이진호 부사장을 새 대표로 내정했다.")]}}
        trust.stamp(store)
        self.assertEqual(store["chains"]["air"][0].get("weak"), "leader")
        store["chains"]["air"][0]["sources"] = TWO
        trust.stamp(store)
        self.assertNotIn("weak", store["chains"]["air"][0])


class Schema(unittest.TestCase):
    def test_stamped_fact_passes(self):
        f = fact("HD현대중공업이 LPG선 4척을 수주했다.")
        f.update(trust.annotate(f))
        self.assertEqual(trust.schema_errors(f), [])

    def test_missing_fields_blocked(self):
        f = fact("HD현대중공업이 LPG선 4척을 수주했다.")
        e = trust.schema_errors(f)
        self.assertTrue(any("등급" in x for x in e) and any("상태" in x for x in e))
        f.update(trust.annotate(f))
        self.assertTrue(trust.schema_errors(dict(f, sources=[])))
        self.assertTrue(trust.schema_errors(dict(f, sources=[{"name": "x", "url": "ftp://a"}])))
        self.assertTrue(trust.schema_errors(dict(f, id="")))
        self.assertTrue(trust.schema_errors(dict(f, date=None), monthly=True))

    def test_stamp_whole_store(self):
        store = {"chains": {"hbm": [fact("코스피가 3.59% 내린 5100.50에 마감했다.", kind="market"),
                                    fact("TSMC는 생산설을 부인했다.")]}}
        trust.stamp(store)
        rows = store["chains"]["hbm"]
        self.assertEqual((rows[0]["tier"], rows[1]["state"]), (2, "denied"))
        self.assertEqual(trust.store_errors(store), [])


if __name__ == "__main__":
    unittest.main()
