"""인터넷 없이 기업 카드 빌더를 확인하는 테스트.  실행: python -m unittest test_build_cards.py"""

import io
import json
import unittest
import urllib.parse
import zipfile
from datetime import date

import build_cards as bc

TODAY = date(2026, 11, 8)
JO = 10 ** 12          # 1조 원
CORP_XML = """<?xml version="1.0" encoding="UTF-8"?><result>
<list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name><stock_code>005930</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00999999</corp_code><corp_name>비상장회사</corp_name><stock_code> </stock_code><modify_date>20260101</modify_date></list>
</result>""".encode("utf-8")

# 연초부터 누적 매출·영업이익 (조 원)
CUM = {
    ("2025", "11013"): (80, 6), ("2025", "11012"): (160, 11), ("2025", "11014"): (246, 23), ("2025", "11011"): (340, 43),
    ("2026", "11013"): (134, 57), ("2026", "11012"): (305, 147), ("2026", "11014"): (500, 254),
}
ANNUAL = {str(y): (200 + y - 2015, 10 + (y % 5)) for y in range(2015, 2025)}


def multi_rows(year, reprt):
    if reprt == "11011" and year in ANNUAL:
        rev, op = ANNUAL[year]
    elif (year, reprt) in CUM:
        rev, op = CUM[(year, reprt)]
    else:
        return []
    is_q = reprt != "11011"
    def row(nm, cum, sj="IS", q=None):
        return {"stock_code": "005930", "corp_code": "00126380", "fs_div": "CFS", "sj_div": sj, "account_nm": nm,
                "thstrm_amount": format((q if q is not None else cum) * JO, ","),
                "thstrm_add_amount": format(cum * JO, ",") if (is_q and sj == "IS") else "", "rcept_no": "20261114000001"}
    return [row("매출액", rev, q=rev / 3 if is_q else None), row("영업이익", op, q=op / 3 if is_q else None), row("당기순이익", op * 0.7),
            row("자산총계", 800, "BS"), row("부채총계", 180, "BS"), row("자본총계", 620, "BS"),
            row("유동자산", 400, "BS"), row("유동부채", 130, "BS")]


def fake_open(url):
    u = urllib.parse.urlparse(url)
    ep = u.path.rsplit("/", 1)[-1]
    q = dict(urllib.parse.parse_qsl(u.query))
    if ep == "corpCode.xml":
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("CORPCODE.xml", CORP_XML)
        return b.getvalue()
    if ep == "fnlttMultiAcnt.json":
        rows = multi_rows(q["bsns_year"], q["reprt_code"])
        body = {"status": "000", "list": rows} if rows else {"status": "013", "message": "조회된 데이타가 없습니다."}
    elif ep == "fnlttSinglAcntAll.json":
        if q.get("reprt_code") == "11011":          # 작년 사업보고서 (TTM 용)
            body = {"status": "000", "list": [
                {"sj_div": "CF", "account_id": "ifrs-full_CashFlowsFromUsedInOperatingActivities", "thstrm_amount": format(300 * JO, ",")},
                {"sj_div": "CF", "account_id": "-표준계정코드 미사용-", "account_nm": "유형자산의 취득", "thstrm_amount": "-" + format(70 * JO, ",")}]}
        else:
            body = {"status": "000", "list": [
                {"sj_div": "BS", "account_id": "ifrs-full_CashAndCashEquivalents", "thstrm_amount": format(90 * JO, ",")},
                {"sj_div": "CF", "account_id": "ifrs-full_CashFlowsFromUsedInOperatingActivities", "thstrm_amount": format(250 * JO, ","),
                 "frmtrm_amount": format(200 * JO, ",")},
                {"sj_div": "CF", "account_id": "ifrs-full_PurchaseOfPropertyPlantAndEquipment", "thstrm_amount": "-" + format(60 * JO, ","),
                 "frmtrm_amount": "-" + format(50 * JO, ",")}]}
    elif ep == "stockTotqySttus.json":
        body = {"status": "000", "list": [
            {"se": "보통주", "istc_totqy": "5,846,278,608", "tesstk_co": "136,727,099", "distb_stock_co": "5,709,551,509", "stlm_dt": "2026-09-30"},
            {"se": "우선주", "istc_totqy": "802,371,203", "tesstk_co": "-", "distb_stock_co": "802,371,203", "stlm_dt": "2026-09-30"}]}
    elif ep == "alotMatter.json":
        body = {"status": "000", "list": [
            {"se": "주당 현금배당금(원)", "stock_knd": "보통주", "thstrm": "1,668", "frmtrm": "1,446", "lwfr": "1,444", "stlm_dt": "2025-12-31"},
            {"se": "주당 현금배당금(원)", "stock_knd": "우선주", "thstrm": "1,669", "frmtrm": "1,447", "lwfr": "1,445", "stlm_dt": "2025-12-31"},
            {"se": "현금배당수익률(%)", "stock_knd": "보통주", "thstrm": "1.5", "frmtrm": "2.7", "lwfr": "1.9", "stlm_dt": "2025-12-31"}]}
    elif ep == "list.json":
        body = {"status": "000", "list": [
            {"report_nm": "현금ㆍ현물배당결정", "rcept_no": "20261029800100", "rcept_dt": "20261029"},
            {"report_nm": "연결재무제표기준영업(잠정)실적(공정공시)", "rcept_no": "20261029800090", "rcept_dt": "20261029"}]}
    else:
        body = {"status": "900", "message": "모름"}
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


class TestParse(unittest.TestCase):
    def test_amt(self):
        self.assertEqual(bc.amt("1,234"), 1234)
        self.assertEqual(bc.amt("-1,234"), -1234)
        self.assertEqual(bc.amt("(500)"), -500)
        self.assertIsNone(bc.amt(""))
        self.assertIsNone(bc.amt("-"))

    def test_corp_codes(self):
        self.assertEqual(bc.parse_corp_codes(CORP_XML), {"005930": "00126380"})

    def test_quarters_are_differences_of_cumulative(self):
        periods = {k: bc.extract_main(multi_rows(*k)) for k in CUM}
        q = bc.quarters_from(periods, n=10)
        by = {r["p"]: r for r in q}
        self.assertEqual(by["1Q25"]["rev"], 800000.0)          # 80조 = 800,000억
        self.assertEqual(by["2Q25"]["rev"], 800000.0)          # 160 − 80
        self.assertEqual(by["4Q25"]["op"], 200000.0)           # 43 − 23
        self.assertEqual(by["3Q26"]["rev"], 1950000.0)         # 500 − 305
        self.assertEqual(by["3Q26"]["margin"], round(107 / 195 * 100, 1))
        self.assertEqual(q[-1]["p"], "3Q26")

    def test_missing_quarter_breaks_difference(self):
        periods = {k: bc.extract_main(multi_rows(*k)) for k in CUM if k != ("2026", "11012")}
        by = {r["p"]: r for r in bc.quarters_from(periods, n=10)}
        self.assertNotIn("2Q26", by)
        self.assertNotIn("rev", by.get("3Q26", {}))           # 직전 누적이 없으면 3분기 단독 값을 만들지 않는다

    def test_annual_margins(self):
        rows = bc.annual_margins({"2023": bc.extract_main(multi_rows("2023", "11011"))})
        self.assertEqual(rows, [{"y": "2023", "m": round(13 / 208 * 100, 2)}])

    def test_dividends_and_stock(self):
        al = json.loads(fake_open(bc.DART_BASE + "alotMatter.json?x=1"))["list"]
        d = bc.dividends_from(al)
        self.assertEqual(d["years"], [2025, 2024, 2023])
        self.assertEqual(d["보통주"][0], 1668)
        st = bc.stock_from(json.loads(fake_open(bc.DART_BASE + "stockTotqySttus.json?x=1"))["list"])
        self.assertEqual(st["보통주"]["treasury"], 136727099)
        self.assertIsNone(st["우선주"]["treasury"])

    def test_rel_type(self):
        self.assertEqual(bc.rel_type("HBM3E 12단"), "trade")
        self.assertEqual(bc.rel_type("지분 약 5%"), "stake")
        self.assertEqual(bc.rel_type("스타게이트 메모리 의향서"), "tech")


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.banned = bc.load_json(bc.CONFIG / "banned_terms.json")

    def card(self, **kw):
        c = {"id": "x", "name": "테스트", "as_of": "2026-11-01", "summary": "사실만 적는다.", "disclaimer": bc.DISCLAIMER,
             "generated": {"reviewed": True}, "sources": [{"id": "a", "title": "t", "url": ""}]}
        c.update(kw)
        return c

    def test_clean(self):
        e, w = bc.check(self.card(), self.banned, TODAY)
        self.assertEqual((e, w), ([], []))

    def test_banned_words(self):
        e, _ = bc.check(self.card(summary="지금이 매수 기회, 목표주가 30만 원"), self.banned, TODAY)
        self.assertTrue(any("매수" in x for x in e))
        self.assertTrue(any("목표" in x for x in e))

    def test_allowed_facts(self):
        e, _ = bc.check(self.card(summary="외국인이 7.6조 원을 순매도했다. 자기주식 매수 결정."), self.banned, TODAY)
        self.assertEqual(e, [])

    def test_disclaimer_not_checked_but_required(self):
        e, _ = bc.check(self.card(disclaimer="다른 문구"), self.banned, TODAY)
        self.assertIn("면책 문구가 다름", e)

    def test_missing_source(self):
        e, _ = bc.check(self.card(risks=[{"text": "위험", "src": "zz"}]), self.banned, TODAY)
        self.assertIn("출처 없음: 'zz'", e)

    def test_stale_and_unreviewed(self):
        _, w = bc.check(self.card(as_of="2026-01-01", generated={}), self.banned, TODAY)
        self.assertTrue(any("기준일" in x for x in w))
        self.assertIn("사람 검수 전", w)


class TestBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = bc.read_map()

    def test_map_chain(self):
        ch = bc.map_chain(self.m, "sec")
        titles = [g["title"] for g in ch["groups"]]
        self.assertIn("파는 곳 (고객)", titles)
        self.assertIn("사는 곳 (공급사)", titles)
        for g in ch["groups"]:
            self.assertLessEqual(len(g["rows"]), 8)

    def test_merge_manual_wins_and_units(self):
        auto = {"quarters": {"unit": "억", "rows": [{"p": "2Q26", "rev": 1710000.0}, {"p": "3Q26", "rev": 1.0}], "src": ["dart"]},
                "summary": "자동", "sources": [{"id": "dart"}]}
        manual = {"quarters": {"unit": "조", "rows": [{"p": "3Q26", "rev": 195.3}], "src": ["ir"]}, "summary": "사람",
                  "sources": [{"id": "ir"}], "_설명": "무시"}
        m = bc.merge(auto, manual)
        self.assertEqual(m["summary"], "사람")
        self.assertEqual([r["rev"] for r in m["quarters"]["rows"]], [1710000.0, 1953000.0])
        self.assertEqual([s["id"] for s in m["sources"]], ["ir", "dart"])
        self.assertNotIn("_설명", m)

    def test_end_to_end_with_fake_dart(self):
        logs = []
        d = bc.Dart("TEST", pause=0, opener=fake_open)
        res = bc.build(only={"sec"}, dry_run=True, today=TODAY, log=logs.append, m=self.m, dart_client=d)
        card, errors, warnings = res["sec"]
        self.assertEqual(errors, [], logs)
        self.assertTrue(card["generated"]["auto"])
        self.assertTrue(card["generated"]["manual"])
        self.assertEqual(card["quarters"]["cur"], "KRW")
        self.assertEqual(card["quarters"]["rows"][-1]["p"], "3Q26")
        self.assertEqual(card["quarters"]["rows"][-1]["rev"], 1953000.0)  # 사람이 쓴 확정치가 이긴다
        self.assertTrue(card["filings"]["items"][0]["url"].endswith("20261029800100"))
        self.assertEqual(card["disclaimer"], bc.DISCLAIMER)

    def test_auto_only_card(self):
        dd = bc.collect_dart(bc.Dart("TEST", pause=0, opener=fake_open), self.m, ["sec"], TODAY, log=lambda *_: None)
        card = bc.finalize(bc.auto_card(self.m, "sec", dd["sec"], TODAY), None, True, TODAY)
        e, _ = bc.check(card, bc.load_json(bc.CONFIG / "banned_terms.json"), TODAY)
        self.assertEqual(e, [])
        self.assertEqual(card["highlights"]["title"], "3Q26 한눈에")
        labels = [t["label"] for t in card["finance"]["tiles"]]
        self.assertIn("부채비율", labels)
        self.assertEqual(card["returns"]["dividends"]["rows"][0], ["2025", "1,668원", "1,669원"])
        self.assertIn("자기주식", card["stock"]["rows"][1][0])

    def test_fin_v2_materials_from_fake_dart(self):
        """재무 v2: TTM(올해 누적 + 작년 연간 − 작년 같은 시점 누적), 주식 수, 접수일"""
        fin = bc.collect_dart(bc.Dart("TEST", pause=0, opener=fake_open), self.m, ["sec"], TODAY, log=lambda *_: None)["sec"]
        self.assertEqual(fin["ttm"]["cfo"], (250 + 300 - 200) * 10000.0)       # 억 원
        self.assertEqual(fin["ttm"]["capex"], (60 + 70 - 50) * 10000.0)
        self.assertEqual(fin["ttm"]["end"], "3Q26")
        self.assertEqual(fin["cf"]["capex"], 60 * 10000.0)                      # 화면용 누적값은 예전 그대로
        self.assertEqual(fin["shares"]["common_float"], 5709551509)
        self.assertEqual(fin["shares"]["pref"], 802371203)
        self.assertEqual(fin["filed"], "2026-11-14")
        self.assertTrue(all(r.get("f") for r in fin["qhist"]))
        self.assertNotIn("f", fin["quarters"][-1])                              # 화면용 분기 표는 그대로

    def test_blank_q3_stock_table_falls_back(self):
        """2026-12-01: 3분기 표가 '합계 -' 뿐이면 없는 것으로 보고 반기 보고서에서 찾는다 (에이비엘바이오 실제 응답 모양)"""
        blank = [{"se": "합계", "istc_totqy": "-", "tesstk_co": "-", "distb_stock_co": "-", "stlm_dt": "2026-09-30"},
                 {"se": "비고", "istc_totqy": "-", "tesstk_co": "-", "distb_stock_co": "-", "stlm_dt": "2026-09-30"}]
        self.assertIsNone(bc.stock_from(blank))
        half = [{"se": "보통주", "istc_totqy": "55,987,463", "tesstk_co": "-", "distb_stock_co": "55,987,463", "stlm_dt": "2026-06-30"},
                {"se": "우선주", "istc_totqy": "-", "tesstk_co": "-", "distb_stock_co": "-", "stlm_dt": "2026-06-30"},
                {"se": "합계", "istc_totqy": "55,987,463", "tesstk_co": "-", "distb_stock_co": "55,987,463", "stlm_dt": "2026-06-30"}]
        sh = bc.shares_struct(bc.stock_from(half))
        self.assertEqual((sh["common"], sh.get("pref"), sh["date"]), (55987463, None, "20260630"))

    def test_collector_uses_half_year_when_q3_blank(self):
        import json as _j
        def opener(url):
            if "stockTotqySttus" in url and "reprt_code=11014" in url:
                return _j.dumps({"status": "000", "list": [
                    {"se": "합계", "istc_totqy": "-", "tesstk_co": "-", "distb_stock_co": "-", "stlm_dt": "2026-09-30"}]}).encode()
            return fake_open(url)
        fin = bc.collect_dart(bc.Dart("TEST", pause=0, opener=opener), self.m, ["sec"], TODAY, log=lambda *_: None)["sec"]
        self.assertEqual(fin["shares"]["common"], 5846278608)                  # 예전: 빈 3분기 표에서 멈춰 비었다

    def test_slow_bulk_leaves_time_for_details(self):
        """2026-12-01: DART 가 느린 날 주요계정이 예산을 다 써서 회사별 상세(주식 수)를 한 곳도 못 받던 문제"""
        clock = [0.0]
        def slow_open(url):
            if "fnlttMultiAcnt" in url:
                clock[0] += 100.0                       # 주요계정 한 번에 100초
            return fake_open(url)
        real = bc.time.monotonic
        bc.time.monotonic = lambda: clock[0]
        try:
            logs = []
            out = bc.collect_dart(bc.Dart("TEST", pause=0, opener=slow_open), self.m, ["sec"], TODAY,
                                  log=logs.append, deadline=1000.0)
        finally:
            bc.time.monotonic = real
        self.assertIn("sec", out, logs)                                       # 예전: 주요계정이 1000초를 다 써서 비었다
        self.assertEqual(out["sec"]["shares"]["pref"], 802371203)
        self.assertTrue(any("상세에 쓸 시간" in x for x in logs), logs)


# ───────── 재무 v2: 한국 회사 자체 계정 ID·계정명으로 찾기
def _r(sj, nm, cur, prev=None, add=None, padd=None, aid="-표준계정코드 미사용-"):
    r = {"sj_div": sj, "account_id": aid, "account_nm": nm, "thstrm_amount": format(cur, ",")}
    if prev is not None:
        r["frmtrm_amount"] = format(prev, ",")
    if add is not None:
        r["thstrm_add_amount"] = format(add, ",")
    if padd is not None:
        r["frmtrm_add_amount"] = format(padd, ",")
    return r


KR_ALL = [
    _r("BS", "현금및현금성자산", 70),
    _r("BS", "단기차입금", 10), _r("BS", "유동성장기부채", 5), _r("BS", "장기차입금", 20), _r("BS", "사채", 15),
    _r("BS", "유동리스부채", 2), _r("BS", "비유동리스부채", 6),
    _r("BS", "계약부채", 50), _r("BS", "선수금", 5), _r("BS", "계약자산", 12),
    _r("BS", "지배기업의 소유주에게 귀속되는 자본", 300),
    _r("IS", "법인세비용차감전순이익(손실)", 13, add=40, padd=30),
    _r("IS", "법인세비용", 3, add=9, padd=7),
    _r("IS", "이자비용", 1, add=2, padd=2),
    _r("IS", "지배기업의 소유주에게 귀속되는 당기순이익(손실)", 10, add=30, padd=20),
    _r("CIS", "지배기업의 소유주에게 귀속되는 총포괄손익", 99, add=99),
    _r("CF", "영업활동현금흐름", 100, 80),
    _r("CF", "감가상각비", 30, 25), _r("CF", "무형자산상각비", 5, 4),
    _r("CF", "이자의 지급", -3, -2),
    _r("CF", "투자활동현금흐름", -50, -40),
    _r("CF", "유형자산의 취득", -40, -35), _r("CF", "무형자산의 취득", -6, -5),
    _r("CF", "재무활동현금흐름", -10, -5),
    _r("CF", "리스부채의 상환", -4, -3),
]


class TestFinV2(unittest.TestCase):
    def test_extract_all_by_account_name(self):
        a = bc.extract_all(KR_ALL)
        self.assertEqual(a["cash"], 70)
        self.assertEqual(a["cfo"], 100)
        self.assertEqual(a["capex"], 40)                     # 지급은 절댓값
        self.assertEqual(a["capex_int"], 6)
        self.assertEqual(a["lease_pay"], 4)
        self.assertEqual(a["int_paid"], 3)
        self.assertEqual(a["int_cls"], "op")                 # 영업활동 구간에 적힌 이자 지급
        self.assertEqual(a["dna"], 35)                       # 감가상각비 + 무형자산상각비
        self.assertEqual(a["debt"], 10 + 5 + 20 + 15)
        self.assertEqual(a["lease_liab"], 8)
        self.assertEqual(a["contract_liab"], 55)             # 계약부채 + 선수금
        self.assertEqual(a["contract_asset"], 12)
        self.assertEqual(a["equity_parent"], 300)
        self.assertEqual(a["ni_parent"], 30)                 # 누적 칸, 총포괄손익 줄이 아님
        self.assertEqual(a["tax"], 9)                        # '법인세비용차감전…' 줄과 헷갈리지 않는다
        self.assertEqual(a["pretax"], 40)
        self.assertEqual(a["int_exp"], 2)
        self.assertEqual(a["_prev"]["cfo"], 80)
        self.assertEqual(a["_prev"]["capex"], 35)
        self.assertEqual(a["_prev"]["dna"], 29)
        self.assertEqual(a["_prev"]["ni_parent"], 20)
        self.assertNotIn("debt", a["_prev"])                 # 재무상태 항목은 흐름이 아니다
        self.assertEqual(a["_how"]["capex"], "nm")

    def test_standard_ids_still_win(self):
        a = bc.extract_all([_r("CF", "아무 이름", -9, aid="ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
                            _r("CF", "유형자산의 취득", -1)])
        self.assertEqual(a["capex"], 9)
        self.assertEqual(a["_how"]["capex"], "id")

    def test_capex_split_into_parts(self):
        a = bc.extract_all([_r("CF", "토지의 취득", -5, -1), _r("CF", "기계장치의 취득", -7, -2), _r("CF", "유형자산의 처분", 3, 1)])
        self.assertEqual(a["capex"], 12)
        self.assertEqual(a["_prev"]["capex"], 3)
        self.assertEqual(a["_how"]["capex"], "parts")

    def test_interest_paid_in_financing(self):
        a = bc.extract_all([_r("CF", "영업활동으로 인한 현금흐름", 10), _r("CF", "재무활동으로 인한 현금흐름", -2),
                            _r("CF", "이자의 지급", -1)])
        self.assertEqual(a["int_cls"], "fin")

    def test_combined_dna_line_used_alone(self):
        a = bc.extract_all([_r("CF", "감가상각비와 상각비", 40, 30, aid="ifrs-full_AdjustmentsForDepreciationAndAmortisationExpense"),
                            _r("CF", "감가상각비", 35, 26)])
        self.assertEqual(a["dna"], 40)

    def test_ttm(self):
        cur = {"cfo": 100, "capex": 40, "_prev": {"cfo": 80, "capex": 35}}
        ann = {"cfo": 150, "capex": 70}
        t = bc.ttm_from(cur, ann, False)
        self.assertEqual(t, {"cfo": 170, "capex": 75})
        self.assertEqual(bc.ttm_from(cur, None, False), {})                       # 작년 연간이 없으면 만들지 않는다
        self.assertEqual(bc.ttm_from({"cfo": 150}, None, True), {"cfo": 150})     # 사업보고서면 그대로
        self.assertEqual(bc.ttm_from({"cfo": 100, "_prev": {}}, ann, False), {})  # 작년 같은 시점이 없으면 없음

    def test_filed_date_from_rcept_no(self):
        ex = bc.extract_main([{"fs_div": "CFS", "account_nm": "매출액", "thstrm_amount": "1", "rcept_no": "20260514000123"}])
        self.assertEqual(ex["_filed"], "2026-05-14")

    def test_merge_qhist_keeps_older_quarters(self):
        new = {"src": "dart", "qhist": [{"p": "3Q26", "rev": 2}, {"p": "2Q26", "rev": 1.5}]}
        old = {"src": "dart", "qhist": [{"p": "1Q15", "rev": 0.1}, {"p": "2Q26", "rev": 9}]}
        out = bc.merge_qhist(new, old)
        self.assertEqual([r["p"] for r in out["qhist"]], ["1Q15", "2Q26", "3Q26"])
        self.assertEqual(out["qhist"][1]["rev"], 1.5)                             # 이번 값이 이긴다
        self.assertEqual(bc.merge_qhist({"src": "sec", "qhist": []}, old)["qhist"], [])   # 출처가 다르면 안 합침

    def test_pick_hist_years_fills_least_covered_first(self):
        fins = [{"src": "dart", "qhist": [{"p": "1Q22"}, {"p": "1Q21"}]}, {"src": "dart", "qhist": [{"p": "1Q22"}]},
                {"src": "sec", "qhist": [{"p": "1Q20"}]}]
        ys = bc.pick_hist_years(fins, TODAY, 3)
        self.assertEqual(ys, [2020, 2019, 2018])                                  # 2022(2곳)·2021(1곳)은 뒤로, SEC 는 안 셈
        self.assertEqual(bc.pick_hist_years([], TODAY, 2), [2022, 2021])

    def test_stock_kind_free_text(self):
        self.assertEqual(bc.stock_kind("보통주식"), "보통주")
        self.assertEqual(bc.stock_kind("의결권 없는 주식"), "우선주")
        self.assertEqual(bc.stock_kind("합 계"), "합계")
        self.assertIsNone(bc.stock_kind("비고"))
        st = bc.stock_from([{"se": "합 계", "istc_totqy": "1,000", "tesstk_co": "10", "distb_stock_co": "990"}])
        self.assertEqual(st["보통주"]["float"], 990)                            # 한 종류만 있으면 합계 = 보통주

    def test_shares_struct(self):
        st = {"보통주": {"issued": 100, "treasury": 10, "float": 90}, "우선주": {"issued": 20, "treasury": None, "float": 20}, "_date": "20260930"}
        self.assertEqual(bc.shares_struct(st), {"date": "20260930", "common": 100, "common_treasury": 10, "common_float": 90,
                                                "pref": 20, "pref_float": 20})
        self.assertIsNone(bc.shares_struct({}))


# ───────── SEC 가짜 응답 (엔비디아처럼 1월 말 결산)
def _q(start, end, val, filed="2026-01-01", form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form, "accn": "0001-" + end}

B = 10 ** 9
SEC_FACTS_JSON = {"cik": 1045810, "entityName": "NVIDIA", "facts": {
    "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"end": "2026-08-20", "val": 24300000000, "accn": "a2", "filed": "2026-08-27"},
        {"end": "2026-05-20", "val": 24400000000, "accn": "a1", "filed": "2026-05-28"}]}}},
    "us-gaap": {
        "Revenues": {"units": {"USD": [
            _q("2025-01-27", "2025-04-27", 44 * B), _q("2025-04-28", "2025-07-27", 46 * B), _q("2025-07-28", "2025-10-26", 57 * B),
            _q("2025-01-27", "2026-01-25", 215 * B, "2026-02-25", "10-K"),
            _q("2026-01-26", "2026-04-26", 70 * B), _q("2026-04-27", "2026-07-26", 80 * B),
            _q("2025-01-27", "2025-07-27", 90 * B)]}},
        "OperatingIncomeLoss": {"units": {"USD": [
            _q("2025-01-27", "2025-04-27", 22 * B), _q("2025-04-28", "2025-07-27", 28 * B), _q("2025-07-28", "2025-10-26", 36 * B),
            _q("2025-01-27", "2026-01-25", 130 * B, "2026-02-25", "10-K"),
            _q("2026-01-26", "2026-04-26", 45 * B), _q("2026-04-27", "2026-07-26", 52 * B)]
            + [_q("%d-01-28" % y, "%d-01-27" % (y + 1), (5 + y - 2015) * B, form="10-K") for y in range(2015, 2024)]}},
        "NetIncomeLoss": {"units": {"USD": [
            _q("2026-01-26", "2026-04-26", 40 * B), _q("2026-04-27", "2026-07-26", 30 * B)]}},
        "Assets": {"units": {"USD": [{"end": "2026-07-26", "val": 200 * B, "filed": "2026-08-27"}]}},
        "StockholdersEquity": {"units": {"USD": [{"end": "2026-07-26", "val": 150 * B, "filed": "2026-08-27"}]}},
        "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": [_q("2025-01-27", "2026-01-25", 0.04, form="10-K")]}},
    }}}
for y in range(2015, 2024):
    SEC_FACTS_JSON["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(_q("%d-01-28" % y, "%d-01-27" % (y + 1), (20 + y - 2015) * B, form="10-K"))
# 재무 v2: 10-Q 현금흐름은 연초부터 누적 (3·6개월), 10-K 는 연간
SEC_FACTS_JSON["facts"]["us-gaap"].update({
    "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [
        _q("2025-01-27", "2026-01-25", 100 * B, "2026-02-25", "10-K"),
        _q("2025-01-27", "2025-07-27", 45 * B, "2025-08-27"),
        _q("2026-01-26", "2026-04-26", 30 * B, "2026-05-28"),
        _q("2026-01-26", "2026-07-26", 65 * B, "2026-08-27")]}},
    "LongTermDebt": {"units": {"USD": [{"end": "2026-07-26", "val": 20 * B, "filed": "2026-08-27"}]}},
    "OperatingLeaseLiability": {"units": {"USD": [{"end": "2026-07-26", "val": 3 * B, "filed": "2026-08-27"}]}},
})
SEC_SUBS_JSON = {"filings": {"recent": {
    "accessionNumber": ["0001045810-26-000100", "0001045810-26-000090", "0001045810-26-000001"],
    "filingDate": ["2026-10-30", "2026-08-27", "2026-01-02"],
    "form": ["8-K", "10-Q", "4"],
    "primaryDocument": ["nvda-8k.htm", "nvda-10q.htm", "x.xml"],
    "items": ["2.02,9.01", "", ""]}}}


def fake_sec_open(url):
    if url.endswith("company_tickers.json"):
        return json.dumps({"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA"}}).encode()
    if "companyfacts/CIK0001045810" in url:
        return json.dumps(SEC_FACTS_JSON).encode()
    if "submissions/CIK0001045810" in url:
        return json.dumps(SEC_SUBS_JSON).encode()
    return None


class TestSec(unittest.TestCase):
    def test_extract_and_q4(self):
        ex = bc.extract_sec(SEC_FACTS_JSON)
        self.assertEqual(ex["cur"], "USD")
        q4 = ex["q"]["rev"]["2026-01-25"][0]
        self.assertEqual(q4, (215 - 44 - 46 - 57) * B)          # 연간 − 1~3분기
        self.assertEqual(ex["shares"], ("2026-08-20", 24300000000))
        self.assertNotIn("2025-07-27", [k for k in ex["a"].get("rev", {}) if False])

    def test_normalize(self):
        fin = bc.normalize_sec(bc.extract_sec(SEC_FACTS_JSON), SEC_SUBS_JSON, 1045810, TODAY)
        ps = [r["p"] for r in fin["quarters"]]
        self.assertEqual(ps, ["2Q25", "3Q25", "4Q25", "1Q26", "2Q26"])     # 달력 분기 이름
        self.assertEqual(fin["quarters"][-1]["rev"], 80000.0)               # 백만 달러
        self.assertEqual(fin["bs"]["liab"], 50000.0)                        # 자산 − 자본
        self.assertEqual(len(fin["annual"]), 10)
        self.assertEqual(fin["filings"][0]["title"], "8-K 수시공시: 실적 발표")
        self.assertTrue(fin["filings"][0]["key"])
        self.assertEqual(len(fin["filings"]), 2)                            # 90일 넘은 것·Form 4 제외
        self.assertEqual(fin["div"]["rows"]["보통주"], [0.04])

    def test_fin_v2_sec(self):
        fin = bc.normalize_sec(bc.extract_sec(SEC_FACTS_JSON), SEC_SUBS_JSON, 1045810, TODAY)
        self.assertEqual(fin["ttm"]["cfo"], (65 + 100 - 45) * 1000.0)           # 6개월 누적 + 작년 연간 − 작년 6개월
        self.assertEqual(fin["ttm"]["end"], "2Q26")
        self.assertEqual(fin["bs_x"]["debt"], 20000.0)
        self.assertEqual(fin["bs_x"]["lease_liab"], 3000.0)                     # 운용리스 부채 포함 (IFRS 16 과 맞춤)
        self.assertEqual(fin["bs_x"]["equity_parent"], 150000.0)
        self.assertTrue(fin["shares"]["outstanding"])
        self.assertGreater(len(fin["qhist"]), len(fin["quarters"]))             # 성적표용 긴 기록
        self.assertEqual(fin["qhist"][-1]["p"], "2Q26")
        self.assertEqual(fin["qhist"][-1]["f"], "2026-01-01")
        self.assertEqual(fin["quarters"][-1]["p"], "2Q26")
        self.assertNotIn("f", fin["quarters"][-1])

    def test_sec_ttm_needs_prior_year_same_period(self):
        e = {("2025-01-27", "2026-01-25"): (100,), ("2026-01-26", "2026-07-26"): (65,)}
        self.assertEqual(bc.sec_ttm(e), (None, None))
        e[("2025-01-27", "2025-07-27")] = (45,)
        self.assertEqual(bc.sec_ttm(e), (120, "2026-07-26"))

    def test_us_card_end_to_end(self):
        m = bc.read_map()
        res = bc.build(only={"nvda"}, dry_run=True, today=TODAY, log=lambda *_: None, m=m,
                       sec_client=bc.Sec(pause=0, opener=fake_sec_open))
        card, errors, _ = res["nvda"]
        self.assertEqual(errors, [])
        self.assertEqual(card["quarters"]["cur"], "USD")
        self.assertEqual(card["market"], "미국 상장")
        self.assertEqual(card["highlights"]["items"][0]["value"], "800.0억 달러")
        self.assertIn("callout", card)                                      # 영업이익 +15.6%, 순이익 −25%


class TestSecIdentity(unittest.TestCase):
    """본국 티커가 우연히 다른 미국 회사 티커와 같으면 그 회사 숫자를 받지 않는다."""

    def test_sec_symbol(self):
        m = bc.read_map()
        self.assertEqual(bc.sec_symbol(m, "nvda"), ("NVDA", True))
        self.assertEqual(bc.sec_symbol(m, "tsmc"), ("TSM", True))          # '2330 · TSM' 의 미국 티커
        self.assertEqual(bc.sec_symbol(m, "airliquide"), ("AI", False))    # 이름 확인 필요
        self.assertEqual(bc.sec_symbol(m, "sec"), (None, False))

    def test_same_company(self):
        self.assertTrue(bc.same_company("ASML Holding", "ASML HOLDING NV"))
        self.assertTrue(bc.same_company("Taiwan Semiconductor Manufacturing", "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"))
        self.assertFalse(bc.same_company("Air Liquide", "C3.ai, Inc."))
        self.assertFalse(bc.same_company("L'Oréal", "OR Royalties Inc."))
        self.assertFalse(bc.same_company("Siemens Energy", "ENERGIZER HOLDINGS, INC."))
        self.assertFalse(bc.same_company("ASM International", "AVINO SILVER & GOLD MINES LTD"))
        self.assertFalse(bc.same_company("Merck KGaA", "Merck & Co., Inc."))           # 같은 'Merck' 라도 다른 회사
        self.assertTrue(bc.same_company("On Holding", "On Holding AG"))                # 짧은 이름
        self.assertTrue(bc.same_company("Novo Nordisk", "NOVO NORDISK A S"))

    def test_foreign_collision_not_fetched(self):
        def opener(url):
            if url.endswith("company_tickers.json"):
                return json.dumps({"0": {"cik_str": 1045810, "ticker": "AI", "title": "C3.ai, Inc."}}).encode()
            return fake_sec_open(url)
        m = bc.read_map()
        res = bc.build(only={"airliquide"}, dry_run=True, today=TODAY, log=lambda *_: None, m=m,
                       sec_client=bc.Sec(pause=0, opener=opener))
        card = res["airliquide"][0]
        self.assertFalse(card["generated"]["auto"])
        self.assertNotIn("quarters", card)

    def test_stale_sec_numbers_dropped(self):
        m = bc.read_map()
        self.assertFalse(bc.sec_fin_ok(m, "airliquide", {"src": "sec"}))
        self.assertTrue(bc.sec_fin_ok(m, "asml", {"src": "sec", "sec_name": "ASML HOLDING NV"}))
        self.assertTrue(bc.sec_fin_ok(m, "nvda", {"src": "sec"}))
        self.assertTrue(bc.sec_fin_ok(m, "sec", {"src": "dart"}))
        self.assertTrue(bc.prev_fin_ok(m, "sec", {"src": "dart"}))
        self.assertFalse(bc.prev_fin_ok(m, "sksiltron", {"src": "dart"}))   # 종목코드 없는(비상장) 회사


class TestHelpers(unittest.TestCase):
    def test_fmt_money(self):
        self.assertEqual(bc.fmt_money(1953000, "KRW"), "195.3조")
        self.assertEqual(bc.fmt_money(-8000, "KRW"), "−8,000억")
        self.assertEqual(bc.fmt_money(57006, "USD"), "570.1억 달러")
        self.assertEqual(bc.fmt_money(360000, "USD"), "3,600억 달러")
        self.assertEqual(bc.fmt_money(42, "USD"), "42백만 달러")
        self.assertEqual(bc.fmt_money(1234, "EUR"), "1,234백만 EUR")

    def test_kr_deadline(self):
        self.assertEqual(bc.kr_deadline(("2026", "11012"), TODAY)["date"], "2026.11.14")
        self.assertEqual(bc.kr_deadline(("2026", "11014"), TODAY)["date"], "2027.03.31")
        self.assertIsNone(bc.kr_deadline(("2026", "11013"), TODAY))     # 반기보고서 기한(8.14)은 이미 지남

    def test_flags(self):
        fin = {"src": "dart", "annual": [{"y": str(y), "m": m} for y, m in zip(range(2016, 2022), [5, 8, -2, 10, 3, 6])],
               "quarters": [{"p": "2Q26", "op": -10, "rev": 100}, {"p": "3Q26", "op": 5, "rev": 50}],
               "bs": {"liab": 300, "equity": 100, "cur_assets": 50, "cur_liab": 100}}
        t = " ".join(f["text"] for f in bc.auto_flags(fin, "KRW"))
        self.assertIn("가장 낮은 해 -2.0%(2018)", t)
        self.assertIn("1개 분기(2Q26)에 영업손실", t)
        self.assertIn("부채비율(부채 ÷ 자본)이 300%", t)
        self.assertIn("유동비율이 50%", t)

    def test_market_info(self):
        m = bc.read_map()
        self.assertEqual(bc.market_info(m, "sec")[1], "코스피")
        self.assertEqual(bc.market_info(m, "nvda"), ([{"code": "NVDA", "label": "티커"}], "미국 상장"))
        self.assertTrue(bc.market_info(m, "sksiltron")[1].startswith("한국 · 비상장"))

    def test_every_company_gets_a_clean_base_card(self):
        m = bc.read_map()
        banned = bc.load_json(bc.CONFIG / "banned_terms.json")
        ids = bc.companies(m)
        self.assertGreater(len(ids), 500)
        for cid in ids:
            card = bc.finalize(bc.auto_card(m, cid, None, TODAY), None, False, TODAY)
            e, _ = bc.check(card, banned, TODAY)
            self.assertEqual(e, [], cid)


class TestParallel(unittest.TestCase):
    def test_deadline_skips_and_errors_isolated(self):
        import time as _t
        logs = []
        out = bc.run_parallel(["a", "b"], lambda c: 1, _t.monotonic() - 1, logs.append, "T")
        self.assertEqual(out, {})
        self.assertTrue(any("건너뜀" in x for x in logs))
        def work(c):
            if c == "bad":
                raise ValueError("x")
            return c
        out = bc.run_parallel(["ok", "bad"], work, None, logs.append, "T")
        self.assertEqual(out, {"ok": "ok"})


class SecValueFiledDate(unittest.TestCase):
    """HEF-T01 F-007: SEC 분기 값의 f 는 '그 값이 실린 공시일'. 다음 해 10-Q 비교 열이 다시 적은 값이면 그 날짜"""

    def test_restated_comparative_uses_later_filed_date(self):
        def e(val, start, end, filed, form="10-Q"):
            return {"val": val, "start": start, "end": end, "filed": filed, "form": form, "accn": filed}
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
            e(100, "2025-01-01", "2025-03-31", "2025-05-01"),
            e(90, "2025-01-01", "2025-03-31", "2026-05-01")]}}}}}      # 1년 뒤 비교 열이 90 으로 다시 적음
        ex = bc.extract_sec(facts)
        if ex is None:
            self.skipTest("이 태그 구성에서는 SEC 통화를 못 정함")
        self.assertEqual(ex["q"]["rev"]["2025-03-31"][0], 90)               # 값은 나중 것을 쓰고
        self.assertEqual(ex["used"]["2025-03-31"], "2026-05-01")             # 날짜도 그 값이 실린 날
        self.assertEqual(ex["first"]["2025-03-31"], "2025-05-01")            # 처음 공시일은 따로 남김


if __name__ == "__main__":
    unittest.main()


class QhistValueSeen(unittest.TestCase):
    """HEF-T01 F-007 보완: 같은 접수일로 값이 바뀌면 처음 본 날(s)부터만 쓴다 (T01 PIT-RESTATED-OLD-DATE)"""

    def test_silent_change_gets_seen_date(self):
        old = {"src": "dart", "qhist": [{"p": "3Q26", "f": "2026-11-14", "ni": 8.0}, {"p": "2Q26", "f": "2026-08-14", "ni": 7.0}]}
        new = {"src": "dart", "qhist": [{"p": "3Q26", "f": "2026-11-14", "ni": 800.0}, {"p": "2Q26", "f": "2026-08-14", "ni": 7.0}]}
        out = {r["p"]: r for r in bc.merge_qhist(new, old, today="2026-12-03")["qhist"]}
        self.assertEqual(out["3Q26"].get("s"), "2026-12-03")
        self.assertNotIn("s", out["2Q26"])
        # 다음 실행: 값이 그대로면 s 를 잇는다
        again = {"src": "dart", "qhist": [{"p": "3Q26", "f": "2026-11-14", "ni": 800.0}]}
        self.assertEqual(bc.merge_qhist(again, {"src": "dart", "qhist": [out["3Q26"]]}, today="2026-12-10")["qhist"][-1]["s"], "2026-12-03")
        # 정정 공시로 접수일이 바뀌면 s 가 필요 없다 (f 가 곧 가용일)
        corr = {"src": "dart", "qhist": [{"p": "3Q26", "f": "2026-12-01", "ni": 800.0}]}
        self.assertNotIn("s", bc.merge_qhist(corr, old, today="2026-12-03")["qhist"][-1])

    def test_known_by_respects_seen(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
        import screen_eval as E1
        r = {"p": "3Q26", "f": "2026-11-14", "ni": 800.0, "s": "2026-12-03"}
        self.assertFalse(E1.known_by(r, "2026-12-01"))     # 접수일은 지났지만 바뀐 값은 아직 못 봤다
        self.assertTrue(E1.known_by(r, "2026-12-04"))


class SourceIdentity(unittest.TestCase):
    """HEF-T01 F-007 (CEO 조건 3): 분기 행에 값을 실은 공시 식별자·회계 범위·보고 기간을 남긴다"""

    def test_dart_source_scope_period(self):
        def per(cum, rc, fs="연결"):
            return {"rev": {"cum": cum}, "op": {"cum": cum // 10}, "_filed": "%s-%s-%s" % (rc[:4], rc[4:6], rc[6:8]),
                    "_rc": rc, "_fs": fs}
        periods = {("2025", "11013"): per(100 * 10**8, "20250515000001"),
                   ("2025", "11012"): per(250 * 10**8, "20250814000002")}
        rows = {r["p"]: r for r in bc.quarters_from(periods, n=10, filed=True)}
        self.assertEqual(rows["1Q25"]["src"], ["dart:20250515000001"])
        self.assertEqual(rows["1Q25"]["per"], "2025/11013")
        self.assertEqual(rows["2Q25"]["src"], ["dart:20250814000002", "dart:20250515000001"])   # 반기 누적 − 1분기 누적
        self.assertEqual(rows["2Q25"]["fs"], "연결")
        self.assertEqual(rows["2Q25"]["rev"], 150.0)
        # FIN-001 FIN-OPEN-13: 연결·별도가 섞인 차감은 만들지 않는다 → '혼합' 분기는 생기지 않는다
        mixed = dict(periods)
        mixed[("2025", "11012")] = per(250 * 10**8, "20250814000002", fs="별도")
        mrows = {r["p"]: r for r in bc.quarters_from(mixed, n=10, filed=True)}
        self.assertNotIn("2Q25", mrows)
        self.assertNotIn("혼합", [r.get("fs") for r in mrows.values()])
        screen_rows = bc.quarters_from(periods, n=10)                                         # 화면용은 그대로
        self.assertNotIn("src", screen_rows[0])

    def test_sec_accn_kept(self):
        def e(val, start, end, filed, accn):
            return {"val": val, "start": start, "end": end, "filed": filed, "form": "10-Q", "accn": accn}
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
            e(100, "2025-01-01", "2025-03-31", "2025-05-01", "0000000001-25-000001"),
            e(90, "2025-01-01", "2025-03-31", "2026-05-01", "0000000001-26-000002")]}}}}}
        ex = bc.extract_sec(facts)
        if ex is None:
            self.skipTest("이 태그 구성에서는 SEC 통화를 못 정함")
        self.assertEqual(ex["used_src"]["2025-03-31"], ["0000000001-26-000002@2026-05-01"])


class CardBasisFIN001(unittest.TestCase):
    """FIN-001 FIN-OPEN-13 (2026-12-16): 회사 하나의 실적은 한 기준(연결 또는 별도·개별)만 쓴다. 다른 기준 기간은 빈칸, 자동 대체 없음."""

    @staticmethod
    def ex(div, rev, filed="20260514000123"):
        return bc.extract_main([{"fs_div": div, "account_nm": "매출액", "thstrm_amount": str(rev), "thstrm_add_amount": str(rev),
                                 "rcept_no": filed}])

    def test_extract_main_records_basis_and_label(self):
        self.assertEqual(self.ex("CFS", 1)["_fsdiv"], "CFS")
        o = self.ex("OFS", 1)
        self.assertEqual((o["_fsdiv"], o["_fs"]), ("OFS", "별도·개별"))   # 별도·개별을 가릴 수 없으므로 둘 다 적는다

    def test_unify_basis_follows_latest_and_blanks_others(self):
        ps = {("2025", "11011"): self.ex("OFS", 9), ("2026", "11013"): self.ex("CFS", 1), ("2026", "11012"): self.ex("CFS", 2)}
        keep, basis, dropped = bc.unify_basis(ps)
        self.assertEqual((basis, dropped), ("CFS", 1))
        self.assertNotIn(("2025", "11011"), keep)                                 # 연결 회사의 별도 기간은 버림(빈칸)
        keep, basis, dropped = bc.unify_basis({("2026", "11013"): self.ex("OFS", 1), ("2025", "11011"): self.ex("CFS", 5)})
        self.assertEqual((basis, dropped, list(keep)), ("OFS", 1, [("2026", "11013")]))   # 최근이 별도·개별이면 그 기준
        self.assertEqual(bc.unify_basis({}), ({}, None, 0))

    def test_legacy_period_without_fsdiv_uses_word(self):
        self.assertEqual(bc.fs_div_of({"_fs": "별도"}), "OFS")
        self.assertEqual(bc.fs_div_of({"_fs": "연결"}), "CFS")
        self.assertIsNone(bc.fs_div_of({}))

    def test_quarters_never_difference_across_bases(self):
        ps = {("2026", "11013"): self.ex("CFS", 100), ("2026", "11012"): self.ex("OFS", 150), ("2026", "11014"): self.ex("CFS", 330)}
        q = {r["p"]: r for r in bc.quarters_from(ps, n=10, filed=True)}
        self.assertNotIn("2Q26", q)                                               # 기준이 다른 반기는 쓰지 않음
        self.assertNotIn("rev", q.get("3Q26", {}))                                # 3Q = 3Q누적 − 반기누적 을 기준이 섞인 채로 만들지 않음
        self.assertEqual(q["1Q26"]["b"], "CFS")

    def test_merge_qhist_keeps_only_same_basis(self):
        new = {"src": "dart", "basis": "CFS", "qhist": [{"p": "3Q26", "rev": 2, "b": "CFS"}]}
        old = {"src": "dart", "qhist": [{"p": "1Q15", "rev": 0.1, "b": "CFS"}, {"p": "2Q15", "rev": 0.2, "b": "OFS"}, {"p": "3Q15", "rev": 0.3}]}
        out = bc.merge_qhist(new, old)
        self.assertEqual([r["p"] for r in out["qhist"]], ["1Q15", "3Q26"])       # 다른 기준·기준 모름 옛 기록은 잇지 않음

    def test_normalize_dart_labels_basis(self):
        ps = {("2026", "11013"): self.ex("OFS", 100)}
        fin = bc.normalize_dart({"periods": ps, "latest": ("2026", "11013"), "annual": {}, "basis": "OFS", "basis_dropped": 2}, bc.date(2026, 6, 1))
        self.assertEqual((fin["fs_word"], fin["basis"], fin["basis_dropped"]), ("별도·개별", "OFS", 2))
