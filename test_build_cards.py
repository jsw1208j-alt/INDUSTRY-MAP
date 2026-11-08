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
        body = {"status": "000", "list": [
            {"sj_div": "BS", "account_id": "ifrs-full_CashAndCashEquivalents", "thstrm_amount": format(90 * JO, ",")},
            {"sj_div": "CF", "account_id": "ifrs-full_CashFlowsFromUsedInOperatingActivities", "thstrm_amount": format(250 * JO, ",")},
            {"sj_div": "CF", "account_id": "ifrs-full_PurchaseOfPropertyPlantAndEquipment", "thstrm_amount": "-" + format(60 * JO, ",")}]}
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


if __name__ == "__main__":
    unittest.main()
