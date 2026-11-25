"""tools/customers.py 테스트 (인터넷 없이 돈다). 회사 이름은 가상이다."""
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import customers as C  # noqa: E402
import weights as W  # noqa: E402

XML = """<DOCUMENT><BODY>
<TITLE>II. 사업의 내용</TITLE>
<P>4. 매출 및 수주상황</P>
<P>가. 주요 매출처</P>
<P>당사의 주요 매출처는 한빛전자(38.2%), 가온모빌리티(12.5%) 및 Northwind Inc.(7.1%) 등이며, 상위 3개사가 전체 매출의 57.8%를 차지합니다.</P>
<TABLE><TR><TD>매출처</TD><TD>매출액</TD><TD>비중(%)</TD></TR>
<TR><TD>한빛전자</TD><TD>1,234</TD><TD>38.2</TD></TR>
<TR><TD>바다통신</TD><TD>300</TD><TD>9.3</TD></TR>
<TR><TD>기타</TD><TD>1,500</TD><TD>42.0</TD></TR>
<TR><TD>합계</TD><TD>3,230</TD><TD>100.0</TD></TR></TABLE>
<P>나. 주요 원재료 매입처</P>
<P>주요 원재료 매입처는 대한소재 41.0%, A사 9.3%로 구성되어 있습니다.</P>
<TITLE>III. 재무에 관한 사항</TITLE>
<TABLE><TR><TD>구분</TD><TD>비율</TD></TR><TR><TD>부채비율</TD><TD>55.0</TD></TR></TABLE>
<P>전년 대비 매출은 12.0% 증가하였습니다.</P>
</BODY></DOCUMENT>"""

COMPANIES = {
    "me": {"name": "새벽부품", "code": "000001", "country": "KR"},
    "hanbit": {"name": "한빛전자", "code": "000002", "country": "KR"},
    "gaon": {"name": "가온모빌리티", "code": "000003", "country": "KR"},
    "bada": {"name": "바다통신", "code": "000004", "country": "KR"},
    "daehan": {"name": "대한소재", "code": "000005", "country": "KR", "aliases": ["대한소재㈜"]},
}


class Extract(unittest.TestCase):
    def setUp(self):
        self.c = C.extract(XML)
        self.by = {(n, s): p for n, p, s, _ in self.c}

    def test_sentence_and_table(self):
        self.assertEqual(self.by[("한빛전자", "revenue")], 38.2)
        self.assertEqual(self.by[("가온모빌리티", "revenue")], 12.5)
        self.assertEqual(self.by[("Northwind Inc.", "revenue")], 7.1)
        self.assertEqual(self.by[("바다통신", "revenue")], 9.3)      # 표에서만 나온 회사
        self.assertEqual(self.by[("대한소재", "cost")], 41.0)

    def test_junk_is_dropped(self):
        names = {n for n, _, _, _ in self.c}
        for bad in ("기타", "합계", "전체", "부채비율"):
            self.assertNotIn(bad, names)
        self.assertFalse(any("전년" in n or "매출" in n for n in names))

    def test_table_after_other_title_is_ignored(self):
        self.assertNotIn(("부채비율", "revenue"), self.by)

    def test_quote_is_short(self):
        self.assertTrue(all(len(q) <= 200 for _, _, _, q in self.c))


class Pairs(unittest.TestCase):
    def test_resolve_and_direction(self):
        resolve = W.Resolver(COMPANIES, {}, {})
        pairs, unmatched, anon = C.pairs_of("me", C.extract(XML), resolve, "20260320000001", "2026-03-20", "사업보고서 (2025.12)")
        self.assertEqual(pairs["me>hanbit"]["ratio"], 38.2)
        self.assertEqual(pairs["me>hanbit"]["of"], "sup_rev")
        self.assertEqual(pairs["daehan>me"]["of"], "cust_cost")    # 매입처는 상대방이 파는 쪽
        self.assertEqual(pairs["daehan>me"]["ratio"], 41.0)
        self.assertIn("Northwind Inc.", unmatched)                 # 지도에 없는 회사
        self.assertEqual(anon, 1)                                   # A사


class Rules(unittest.TestCase):
    def test_multi_name_cell_is_skipped(self):
        tbl = "<TABLE><TR><TD>품목</TD><TD>매입처</TD><TD>비중</TD></TR><TR><TD>철근</TD><TD>현대제철㈜, 동국제강㈜</TD><TD>36.1</TD></TR></TABLE>"
        self.assertEqual(C.from_table(tbl, "cost"), [])

    def test_customer_column_beats_company_column(self):
        tbl = ("<TABLE><TR><TD>회사명</TD><TD>주요 매출처</TD><TD>비중</TD></TR>"
               "<TR><TD>새벽머티리얼즈</TD><TD>한빛전자</TD><TD>15%</TD></TR></TABLE>")
        self.assertEqual([(n, p) for n, p, _, _ in C.from_table(tbl, "revenue")], [("한빛전자", 15.0)])

    def test_prefix_match_is_not_used(self):
        resolve = W.Resolver(COMPANIES, {}, {})
        pairs, unmatched, _ = C.pairs_of("me", [("한빛전자 베트남법인", 20.0, "revenue", "q")], resolve, "r", "d", "k")
        self.assertEqual(pairs, {})
        self.assertIn("한빛전자 베트남법인", unmatched)

    def test_holding(self):
        self.assertTrue(C.is_holding("<P>당사는 독점규제 및 공정거래에 관한 법률상 지주회사로서 자회사 관리를 합니다.</P>"))
        self.assertFalse(C.is_holding(XML))

    def test_judge_show_rules(self):
        comp = dict(COMPANIES, skx={"name": "SK새벽", "country": "KR"}, sky={"name": "에스케이한빛", "country": "KR"})
        graph = {"edges": [["me", "hanbit", "부품", []], ["daehan", "me", "원재료", []], ["skx", "sky", "소재", []],
                           ["me", "gaon", "최대주주", []]]}
        pairs = {"me>hanbit": {"by": "me"}, "daehan>me": {"by": "me"}, "me>bada": {"by": "me"},
                 "skx>sky": {"by": "skx"}, "me>gaon": {"by": "me"}}
        C.judge(pairs, comp, graph, {"me": 0, "skx": 0})
        self.assertTrue(pairs["me>hanbit"]["show"])
        self.assertTrue(pairs["daehan>me"]["show"])
        self.assertFalse(pairs["me>bada"]["show"])      # 지도에 없는 거래 → 검토 목록
        self.assertEqual(pairs["me>bada"]["edge"], 0)
        self.assertFalse(pairs["skx>sky"]["show"])      # 같은 그룹 (SK = 에스케이)
        self.assertEqual(pairs["skx>sky"]["aff"], 1)
        self.assertEqual(pairs["me>gaon"]["edge"], 2)    # 지분 관계는 거래가 아님
        self.assertFalse(pairs["me>gaon"]["show"])
        C.judge(pairs, comp, graph, {"me": 1})
        self.assertFalse(pairs["me>hanbit"]["show"])    # 지주회사 보고서


class Run(unittest.TestCase):
    def test_run_with_fake_dart(self):
        def zbytes(name, data):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                z.writestr(name, data)
            return b.getvalue()
        corp = "<result><list><corp_code>00000001</corp_code><stock_code>000001</stock_code></list></result>"

        def fetch(path, key, **q):
            if path == "corpCode.xml":
                return zbytes("CORPCODE.xml", corp)
            return json.dumps({"status": "000", "list": [
                {"report_nm": "분기보고서 (2026.09)", "rcept_no": "20261114000001", "rcept_dt": "20261114"},
                {"report_nm": "사업보고서 (2025.12)", "rcept_no": "20260320000001", "rcept_dt": "20260320"}]}).encode()
        resolve = W.Resolver(COMPANIES, {}, {})
        old = {"pairs": {"me>bada": {"ratio": 50, "by": "me"}}, "seen": {}}
        pairs, seen, um, anon, st = C.run("k", COMPANIES, resolve, old, "2026-11-19", fetch=fetch,
                                          fetch_doc=lambda k, r: XML, sleep=0, log=lambda *a: None)
        self.assertEqual(seen["me"], "20261114000001")            # 가장 최근 정기보고서
        self.assertEqual(pairs["me>bada"]["ratio"], 9.3)            # 지난 값은 새 보고서로 바뀜
        self.assertEqual(st["docs"], 1)
        again = C.run("k", COMPANIES, resolve, {"pairs": pairs, "seen": seen}, "2026-11-19", fetch=fetch,
                      fetch_doc=lambda k, r: XML, sleep=0, log=lambda *a: None)
        self.assertEqual(again[4]["docs"], 0)                       # 같은 보고서는 다시 읽지 않음


class Precision(unittest.TestCase):
    """2026-11-22 정밀도 점검에서 나온 오류들"""
    def test_group_share_is_not_one_company(self):
        t = "에너지소재사업부문은 Ultium Cells, LG에너지솔루션, 삼성SDI, SK온 등 53.7% 입니다. 내화물은 ㈜포스코 외 2개사 14.5%"
        self.assertEqual(C.from_sentence(t, "revenue"), [])

    def test_side_follows_nearest_keyword(self):
        t = "주요 매출처는 한빛전자(38.2%)이며, 주요 원재료 매입처는 한빛소재(12.0%) 입니다."
        got = {(n, sd) for n, _, sd, _ in C.from_sentence(t, "revenue")}
        self.assertEqual(got, {("한빛전자", "revenue"), ("한빛소재", "cost")})

    def test_quote_shows_name_and_number(self):
        t = "가" * 300 + " 주요 매출처는 한빛전자(38.2%) 입니다."
        q = C.from_sentence(t, "revenue")[0][3]
        self.assertIn("한빛전자", q)
        self.assertIn("38.2", q)

    def test_other_bucket_dropped(self):
        t = "주요 매출처 비중은 ㈜포스코 13%, 한국가스공사 12%, 기타거래처 64%"
        self.assertEqual([n for n, *_ in C.from_sentence(t, "revenue")], ["포스코", "한국가스공사"])


class RulesV2(unittest.TestCase):
    """읽기 규칙 2판: 실제 보고서에서 짝을 놓치던 경우 (data/customers.json unmatched 에서 가져온 모양, 회사는 가상)"""
    COS = {"me": {"name": "새벽부품", "code": "000001", "country": "KR"},
           "disp": {"name": "한빛디스플레이", "code": "000006", "country": "KR"},
           "pay": {"name": "가온페이", "code": "000007", "country": "KR"},
           "sdi": {"name": "한빛SDI", "code": "000008", "country": "KR"},
           "lmt": {"name": "Northwind Martin", "code": "LMTX", "country": "US"}}

    def resolver(self):
        return W.Resolver(self.COS, {}, {})

    def pairs(self, text):
        return C.pairs_of("me", C.from_sentence(text, "revenue"), self.resolver(), "r", "2026-11-25", "분기보고서")

    def test_name_ending_in_i_ga_is_kept(self):
        p, um, _ = self.pairs("당사의 주요 매출처는 한빛디스플레이(31.2%), 가온페이 12.0% 입니다.")
        self.assertEqual(p["me>disp"]["ratio"], 31.2)          # '한빛디스플레' 로 잘리지 않는다
        self.assertEqual(p["me>pay"]["ratio"], 12.0)

    def test_latin_name_with_sa(self):
        p, _, _ = self.pairs("주요 고객은 Northwind Martin사(22.5%)입니다.")
        self.assertEqual(p["me>lmt"]["ratio"], 22.5)

    def test_spelled_out_english(self):
        p, _, _ = self.pairs("주요 매출처는 한빛에스디아이(18.0%)입니다.")
        self.assertEqual(p["me>sdi"]["ratio"], 18.0)

    def test_far_percent_is_not_a_customer(self):
        t = "주요 매출처는 한빛디스플레이(31.2%)입니다. " + "가" * 220 + " 세계 시장은 2030년까지 연평균 12.3% 성장할 전망입니다."
        names = [n for n, *_ in C.from_sentence(t, "revenue")]
        self.assertEqual(names, ["한빛디스플레이"])

    def test_sentence_fragments_dropped(self):
        for t in ("주요 고객사 설비의 가동률 85.2%를 기록했습니다.",
                  "주요 매출처 관련 글로벌 방산 수출은 2027년까지 연평균 7.5% 늘어납니다.",
                  "주요 매출처의 경우 3분기 누적 기준으로 Compact Equipment 제품군에서 가동률 91.0%"):
            self.assertEqual(C.from_sentence(t, "revenue"), [], t)

    def test_more_anonymous_forms(self):
        _, um, anon = self.pairs("주요 매출처는 A 계열(40.1%), 기업 B 20.0%, C사(社) 10.0% 입니다.")
        self.assertEqual(anon, 3)
        self.assertEqual(um, [])

    def test_variants(self):
        v = C.variants("주식회사 한빛에스디아이")
        self.assertIn("한빛SDI", v)
        self.assertEqual(v[0], "주식회사 한빛에스디아이")
        self.assertIn("가온페이", C.variants("가온페이"))
        self.assertIn("가온페", C.variants("가온페이"))      # 조사 '이' 를 뗀 것도 뒤에서 맞춰 본다

    def test_sub_match_still_not_used(self):
        p, um, _ = self.pairs("주요 매출처는 한빛디스플레이 베트남법인(30.0%)입니다.")
        self.assertEqual(p, {})


if __name__ == "__main__":
    unittest.main()
