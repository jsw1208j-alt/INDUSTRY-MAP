"""tools/weights.py · tools/contracts_backfill.py 테스트 (인터넷 없이 돈다)"""
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import contracts_backfill as B  # noqa: E402
import weights as W  # noqa: E402

COS = {
    "kepco": {"name": "한국전력", "aliases": ["한국전력", "한전"], "country": "KR", "code": "015760"},
    "kai": {"name": "한국항공우주(KAI)", "aliases": ["한국항공우주", "KAI"], "country": "KR", "code": "047810"},
    "lselec": {"name": "LS일렉트릭", "aliases": ["LS ELECTRIC", "LS일렉"], "country": "KR", "code": "010120"},
    "lguplus": {"name": "LG유플러스", "aliases": ["LG유플러스"], "country": "KR", "code": "032640"},
    "kal": {"name": "대한항공", "aliases": ["대한항공"], "country": "KR", "code": "003490"},
    "alstom": {"name": "알스톰", "aliases": ["알스톰"], "country": "FR", "code": "ALO"},
    "di": {"name": "디아이", "aliases": ["디아이"], "country": "KR", "code": "003160"},
    "bats": {"name": "BAT", "aliases": ["BAT"], "country": "GB", "code": "BATS"},
    "hj": {"name": "HJ중공업", "aliases": [], "country": "KR", "code": "097230"},
    "tes": {"name": "테스", "aliases": [], "country": "KR", "code": "095610"},
    "skh": {"name": "SK하이닉스", "aliases": ["하이닉스"], "country": "KR", "code": "000660"},
    "harimh": {"name": "하림지주", "aliases": [], "country": "KR", "code": "003380"},
    "panocean": {"name": "팬오션", "aliases": [], "country": "KR", "code": "028670"},
}
NAMES = {"owners": ["글로벌 선주·해운사", "—", "GL", "배를 사는 쪽"], "dapa": ["한국 방위사업청", "—", "KR", "국내 무기 구매"]}
ALIAS = json.loads((Path(__file__).resolve().parent / "config/party_alias.json").read_text(encoding="utf-8"))


def R():
    return W.Resolver(COS, NAMES, ALIAS)


class Names(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(W.norm("㈜대한항공"), "대한항공")
        self.assertEqual(W.norm("한국동서발전(주)"), "한국동서발전")
        self.assertEqual(W.norm("주식회사 엘지유플러스"), "lg유플러스")
        self.assertEqual(W.norm("LS ELECTRIC AMERICA Inc."), "lselectricamerica")
        self.assertEqual(W.norm("Netflix Worldwide Entertainment, LLC"), "netflixworldwideentertainment")
        self.assertEqual(W.norm("Chengdu BOE Display Technology Co., Ltd."), "chengduboedisplaytechnology")
        self.assertEqual(W.norm("조달청 (수요기관 : 부산광역시 건설본부)"), "조달청")
        self.assertEqual(W.norm("KT&G"), "ktg")
        self.assertEqual(W.norm(""), "")

    def test_resolve(self):
        r = R()
        self.assertEqual(r("㈜대한항공"), ("kal", "exact"))
        self.assertEqual(r("한국전력공사"), ("kepco", "alias"))
        self.assertEqual(r("한국동서발전㈜"), ("kepco", "sub"))           # 발전 자회사 → 한전
        self.assertEqual(r("한국서부발전주식회사"), ("kepco", "sub"))
        self.assertEqual(r("한국항공우주산업(주)"), ("kai", "alias"))
        self.assertEqual(r("LS ELECTRIC AMERICA Inc."), ("lselec", "sub"))
        self.assertEqual(r("주식회사 엘지유플러스"), ("lguplus", "alias"))
        self.assertEqual(r("방위사업청"), ("dapa", "alias"))
        self.assertEqual(r("알스톰 이스라엘"), ("alstom", "sub"))       # 낱말 경계에서 끝나는 앞부분
        self.assertEqual(r("아프리카 소재 선사"), ("owners", "group"))

    def test_resolve_refuses(self):
        r = R()
        self.assertEqual(r("한국항공우주연구원"), (None, "public"))     # 한국항공우주 + 연구원 ≠ KAI
        self.assertEqual(r("주식회사 디아이씨"), (None, "none"))        # 세 글자 앞부분은 맞추지 않는다
        self.assertEqual(r("Battery Pack 생산 기업"), (None, "hidden"))  # BAT 아님
        self.assertEqual(r("글로벌 제약사"), (None, "hidden"))
        self.assertEqual(r(", 판매 공급지역에 관해서는 유보기한 종료 후 공시할 예정입니다."), (None, "hidden"))
        self.assertEqual(r("영통2구역 주택재건축정비사업조합"), (None, "skip"))
        self.assertEqual(r("개인"), (None, "skip"))
        self.assertEqual(r("국가철도공단"), (None, "public"))
        self.assertEqual(r("Umicore SA"), (None, "none"))
        self.assertEqual(r(None), (None, "unnamed"))

    def test_paren_english(self):
        cos = dict(COS, glovis={"name": "현대글로비스", "aliases": [], "country": "KR", "code": "086280"})
        r = W.Resolver(cos, NAMES, ALIAS)
        self.assertEqual(r("현대글로비스(HYUNDAI GLOVIS Co., LTD.)"), ("glovis", "exact"))

    def test_ambiguous_exact_dropped(self):
        cos = {"a": {"name": "머크", "aliases": []}, "b": {"name": "머크", "aliases": []}}
        self.assertEqual(W.Resolver(cos, {}, {})("머크"), (None, "none"))


def deal(i, co, date, party, amt, ratio, kind="수주", title="단일판매ㆍ공급계약체결", what=None, fix=None, start=None, end=None):
    x = {"party": party, "amt": amt, "ratio": ratio}
    if what:
        x["what"] = what
    if start:
        x["start"] = start
    if end:
        x["end"] = end
    r = {"id": i, "co": co, "date": date, "kind": kind, "title": title, "x": x}
    if fix:
        r["fix"] = 1
    return r


class Ledger(unittest.TestCase):
    def test_merge_keeps_and_fills(self):
        led = {"rows": {"1": {"co": "tes", "date": "2026-01-01", "kind": "수주", "party": "SK하이닉스"}}}
        rows, added = W.merge_ledger(led, [deal("1", "tes", "2026-01-01", "SK하이닉스", 100, 5.0),
                                           deal("2", "tes", "2026-02-01", "SK하이닉스", 50, 2.0),
                                           {"id": "3", "co": "tes", "date": "2026-02-01", "kind": "지분 투자"}], "2026-03-01")
        self.assertEqual(added, 1)
        self.assertEqual(rows["1"]["amt"], 100)          # 빈칸만 채움
        self.assertNotIn("3", rows)                       # 수주만

    def test_merge_drops_old(self):
        led = {"rows": {"1": {"co": "tes", "date": "2020-01-01", "kind": "수주"}}}
        rows, _ = W.merge_ledger(led, [], "2026-03-01")
        self.assertEqual(rows, {})

    def test_slim_flags(self):
        o = W.slim(deal("1", "harimh", "2026-01-01", "Vale", 1, 1.0, title="단일판매ㆍ공급계약체결(자회사의 주요경영사항)", fix=1))
        self.assertEqual(o["via"], "자회사")
        self.assertEqual(o["fix"], 1)


class Weights(unittest.TestCase):
    def setUp(self):
        self.edges = [["tes", "skh", "장비", []], ["kepco", "hj", "x", []]]

    def build(self, deals, today="2026-11-13"):
        rows, _ = W.merge_ledger({}, deals, today)
        return W.build(rows, R(), self.edges, today)

    def test_pair_sums(self):
        w = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, 13.5, what="장비 A"),
                        deal("2", "tes", "2026-11-01", "SK하이닉스", 50, 20.0, what="장비 B"),
                        deal("3", "tes", "2025-01-01", "SK하이닉스", 999, 99.0)])   # 1년 넘음
        p = w["pairs"]["tes>skh"]
        self.assertEqual((p["n"], p["amt"], p["ratio"], p["max"]), (2, 150, 33.5, 20.0))
        self.assertEqual((p["first"], p["last"], p["lv"], p["edge"]), ("2026-10-01", "2026-11-01", 3, 1))
        self.assertEqual(p["ids"], ["2", "1"])
        self.assertEqual(w["by_cust"]["skh"], ["tes"])
        self.assertEqual(w["by_co"]["tes"]["top"], ["skh"])
        self.assertEqual(w["new_pairs"], [])

    def test_new_and_reverse_pairs(self):
        w = self.build([deal("1", "hj", "2026-10-01", "한국전력공사", 100, 5.0),
                        deal("2", "panocean", "2026-10-02", "방위사업청", 10, 1.0)])
        self.assertEqual(w["pairs"]["hj>kepco"]["edge"], -1)          # 지도에는 반대 방향만 있다
        self.assertEqual(w["new_pairs"], ["panocean>dapa"])

    def test_new_pairs_order(self):
        w = self.build([deal("1", "hj", "2026-11-01", "방위사업청", 10, 2.0),
                        deal("2", "tes", "2026-09-01", "방위사업청", 10, 45.0),
                        deal("3", "panocean", "2026-10-01", "방위사업청", 10, 3.0)])
        self.assertEqual(w["new_pairs"], ["tes>dapa", "hj>dapa", "panocean>dapa"])   # 비중 큰 묶음 먼저, 그다음 최근

    def test_hidden_and_public_counted(self):
        w = self.build([deal("1", "hj", "2026-10-01", "글로벌 대형기업", 100, 5.0),
                        deal("2", "hj", "2026-10-02", "국가철도공단", 10, 1.0),
                        deal("3", "hj", "2026-10-03", "Umicore SA", 10, 1.0)])
        b = w["by_co"]["hj"]
        self.assertEqual((b["n"], b["named"], b["public"], b["hidden"], b.get("other")), (3, 0, 1, 1, 1))
        self.assertEqual(w["unmatched"], [["Umicore SA", 1]])
        self.assertEqual(w["pairs"], {})

    def test_holding_duplicate(self):
        sub = "단일판매ㆍ공급계약체결(자회사의 주요경영사항)"
        w = self.build([deal("1", "panocean", "2026-10-22", "SK하이닉스", 2117, 3.9),
                        deal("2", "harimh", "2026-10-22", "SK하이닉스", 2117, 3.9, title=sub),
                        deal("3", "harimh", "2026-10-25", "LS ELECTRIC", 500, 9.0, title=sub)])
        self.assertIn("panocean>skh", w["pairs"])
        self.assertNotIn("harimh>skh", w["pairs"])                    # 같은 계약을 다시 낸 것
        p = w["pairs"]["harimh>lselec"]
        self.assertEqual((p["n"], p["ratio"], p["via"]), (1, 0.0, "자회사"))   # 비율은 자회사 매출 기준이라 뺀다
        self.assertNotIn("harimh>lselec", w["new_pairs"])             # 지도에서는 자회사 칸과 이어야 한다

    def test_correction_supersedes(self):
        w = self.build([deal("1", "hj", "2026-08-01", "LS ELECTRIC", 100, 5.0, what="변전소 공사"),
                        deal("2", "hj", "2026-11-01", "LS ELECTRIC", 140, 7.0, what="변전소 공사", fix=1,
                             start="2026-07-30")])
        p = w["pairs"]["hj>lselec"]
        self.assertEqual((p["n"], p["amt"], p["ratio"]), (1, 140, 7.0))
        self.assertEqual(p["last"], "2026-07-30")                     # 정정은 계약 시작일로 본다
        self.assertEqual(p["seen"], "2026-11-01")                     # 화면에는 최근 공시일
        self.assertNotIn("new", p)                                    # 새 계약 공시는 아니다
        self.assertEqual(w["how"]["superseded"], 1)

    def test_cancel_removes_only_matched_contract_on_effective_day(self):
        original = deal("1", "hj", "2026-08-01", "LS ELECTRIC", 100, 5.0, what="변전소")
        notice = deal("2", "hj", "2026-10-01", "LS ELECTRIC", None, None, kind="수주 해지")
        notice["x"].update(original_date="2026-08-01", cut_on="2026-11-13")
        other = deal("3", "hj", "2026-09-01", "LS ELECTRIC", 60, 3.0, what="시험 장비")
        for today, expected in (("2026-09-30", (2, 160, 8.0)),
                                ("2026-11-12", (2, 160, 8.0)),
                                ("2026-11-13", (1, 60, 3.0))):
            with self.subTest(today=today):
                w = self.build([original, notice, other], today)
                p = w["pairs"]["hj>lselec"]
                self.assertEqual((p["n"], p["amt"], p["ratio"]), expected)
                self.assertEqual(w["by_co"]["hj"]["amt"], expected[1])
        self.assertEqual(self.build([original, notice])["pairs"], {})

    def test_later_correction_does_not_revive_terminated_contract(self):
        original = deal("1", "hj", "2026-08-01", "LS ELECTRIC", 100, 5.0, what="변전소")
        notice = deal("2", "hj", "2026-10-01", "LS ELECTRIC", None, None, kind="수주 해지")
        notice["x"].update(original_date="2026-08-01", cut_on="2026-09-15")
        correction = deal("3", "hj", "2026-11-01", "LS ELECTRIC", 120, 6.0, what="변전소", fix=1)
        self.assertIn("hj>lselec", self.build([original, notice, correction], "2026-09-30")["pairs"])
        self.assertEqual(self.build([original, notice, correction], "2026-10-01")["pairs"], {})
        self.assertEqual(self.build([original, notice, correction])["pairs"], {})

    def test_cancel_without_effective_date_cuts_on_disclosure(self):
        """원계약과 이어졌는데 효력일을 못 읽은 해지: 해지 공시일부터 뺀다 (예전엔 계속 셌다)"""
        original = deal("1", "hj", "2026-08-01", "LS ELECTRIC", 100, 5.0, what="변전소")
        notice = deal("2", "hj", "2026-10-01", "LS ELECTRIC", None, None, kind="수주 해지")
        notice["x"].update(original_date="2026-08-01")
        self.assertIn("hj>lselec", self.build([original, notice], "2026-09-30")["pairs"])
        self.assertEqual(self.build([original, notice], "2026-10-01")["pairs"], {})
        rows, _ = W.merge_ledger({}, [original, notice], "2026-11-13")
        st = W.status(rows, "2026-11-13")
        self.assertEqual((st["1"]["st"], st["1"]["cut_basis"], st["1"]["excluded_on"]), ("해지됨", "공시일", "2026-10-01"))

    def test_holding_dup_only_same_group(self):
        """실사 ⑤: 지주회사 재공시(같은 날·같은 금액)만 지운다. 다른 그룹·다른 상대방의 우연히 같은 금액 계약은 남긴다"""
        ds = [deal("1", "tes", "2026-10-01", "SK하이닉스", 500, 3.0),
              deal("2", "hj", "2026-10-01", "LS ELECTRIC", 500, 4.0, title="단일판매ㆍ공급계약체결(자회사의 주요경영사항)")]
        rows, _ = W.merge_ledger({}, ds, "2026-11-13")
        same = W.build(rows, R(), self.edges, "2026-11-13", aff=lambda a, b: True)
        other = W.build(rows, R(), self.edges, "2026-11-13", aff=lambda a, b: False)
        self.assertNotIn("hj>lselec", same["pairs"])
        self.assertEqual(other["pairs"]["hj>lselec"]["n"], 1)
        ds[1]["x"]["party"] = "SK하이닉스"                                   # 상대방까지 같으면 그룹을 몰라도 재공시
        rows, _ = W.merge_ledger({}, ds, "2026-11-13")
        self.assertNotIn("hj>skh", W.build(rows, R(), self.edges, "2026-11-13", aff=lambda a, b: False)["pairs"])

    def test_joint_counterparties(self):
        """실사 ⑥: '및'으로 묶인 상대방을 모두 잇고 비율을 나눈다"""
        ds = [deal("1", "tes", "2026-10-01", "SK하이닉스 및 대한항공 주식회사", 100, 10.0)]
        p = self.build(ds)["pairs"]
        self.assertEqual((p["tes>skh"]["ratio"], p["tes>kal"]["ratio"]), (5.0, 5.0))
        self.assertEqual((p["tes>skh"]["joint"], p["tes>kal"]["joint"]), (1, 1))
        self.assertEqual(R()("SK하이닉스 및 대한항공 주식회사")[0], "skh")
        self.assertEqual([x[0] for x in R().all("LG유플러스 및 계약상대방의 자회사")], ["lguplus", None])

    def test_missing_ratio_is_not_zero(self):
        """HEF-T01 F-012: 비율 칸이 없는 계약은 0% 로 세지 않고 미상(rs/rn)으로 남긴다"""
        miss = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, None)])["pairs"]["tes>skh"]
        zero = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, 0)])["pairs"]["tes>skh"]
        self.assertEqual((miss["rs"], miss["rn"], miss["ratio"], miss["lv"]), ("missing", 1, None, None))   # 0 이 아니라 모름
        self.assertEqual((zero["rs"], zero.get("rn")), ("known", None))          # 공시에 0 이라고 적힌 것과 구별
        part = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, 3.0),
                           deal("2", "tes", "2026-11-01", "SK하이닉스", 50, None)])["pairs"]["tes>skh"]
        self.assertEqual((part["rs"], part["rn"], part["ratio"], part["n"]), ("partial", 1, 3.0, 2))
        bad = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, "-")])["pairs"]["tes>skh"]
        self.assertEqual((bad["rs"], bad["ratio"]), ("missing", None))
        w = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, None)])
        self.assertEqual(w["by_co"]["tes"].get("rn"), 1)

    def test_ratio_state_via_and_joint(self):
        via = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, 7.0, title="단일판매ㆍ공급계약체결(자회사의 주요경영사항)")])["pairs"]["tes>skh"]
        self.assertEqual((via["rs"], via["ratio"]), ("via", 0.0))          # 자회사 공시: 이 회사 비율 칸이 원래 없음 (결측과 구별)
        joint = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스 및 대한항공 주식회사", 100, 10.0)])["pairs"]["tes>skh"]
        self.assertEqual((joint["rs"], joint["joint"], joint["ratio"]), ("known", 1, 5.0))

    def test_two_percent_boundary_unchanged(self):
        """2% 경계(앱 표시 기준)는 F-012 뒤에도 같은 값으로 계산된다"""
        for r in (1.99, 2.0, 2.01):
            p = self.build([deal("1", "tes", "2026-10-01", "SK하이닉스", 100, r)])["pairs"]["tes>skh"]
            self.assertEqual((p["ratio"], p["rs"]), (r, "known"))

    def test_future_rows_ignored(self):
        w = self.build([deal("1", "tes", "2026-12-01", "SK하이닉스", 100, 10.0)], today="2026-11-13")
        self.assertNotIn("tes>skh", w["pairs"])

    def test_merge_rows_fills_blanks(self):
        old = {"c": {"co": "a", "date": "2026-06-01", "kind": "수주 해지", "party": "Y", "original_date": "2026-02-02"}}
        new = {"c": {"co": "a", "date": "2026-06-01", "kind": "수주 해지", "party": None}, "d": {"co": "b"}}
        m = W.merge_rows(old, new)
        self.assertEqual((m["c"]["party"], m["c"]["original_date"]), ("Y", "2026-02-02"))
        self.assertIn("d", m)

    def test_cancel_same_day_unique_fallback(self):
        """원계약 상대방을 못 읽었거나 묶음 표기면, 그날 그 회사의 새 계약이 하나일 때만 잇는다. 상대방이 서로 다르면 잇지 않는다"""
        def rows_with(orig_party, notice_party, extra=False):
            rows = {"1": {"co": "a", "date": "2025-07-08", "kind": "수주", "party": orig_party},
                    "c": {"co": "a", "date": "2026-04-27", "kind": "수주 해지", "party": notice_party, "original_date": "2025-07-08"}}
            if extra:
                rows["2"] = {"co": "a", "date": "2025-07-08", "kind": "수주", "party": None}
            return rows
        st = W.status(rows_with(None, "Orsted Hornsea Project Four Limited"), "2026-12-01")
        self.assertEqual((st["c"].get("orig"), st["c"].get("m"), st["1"]["st"]), ("1", "공시일 유일", "해지됨"))
        st = W.status(rows_with("각 수요기관(서울교통공사,경기도부천시)", "서울교통공사"), "2026-12-01")
        self.assertEqual(st["c"].get("orig"), "1")                                   # 묶음 표기 안에 들어 있음
        self.assertNotIn("orig", W.status(rows_with("한국토지주택공사(LH)", "(주)금양"), "2026-12-01")["c"])   # 서로 다름
        self.assertNotIn("orig", W.status(rows_with(None, "Orsted", extra=True), "2026-12-01")["c"])       # 그날 계약 둘

    def test_original_filing_date_real_wording(self):
        """2026-12-01: 실제 해지 공시 원문 표기 (main 의 '최초 공시일자' 라벨은 90건 중 0건에 있었다)"""
        import filings as F
        # 효성 20250429800893 끝부분 관련공시 목록
        self.assertEqual(F.original_filing_date("6. 해지일자는 당사와 신탁회사 간 정산 합의서 체결일임. 관련공시 2022-06-27 "
                                                "단일판매ㆍ공급계약체결 2024-12-20 채무인수결정"), "2022-06-27")
        # LS 20260427800995 본문
        self.assertEqual(F.original_filing_date("상기 해지 건은 2025년 7월 8일에 최초 공시한 '단일판매 공급계약 체결'에 "
                                                "대한 해지 공시입니다."), "2025-07-08")
        # 계약 체결일은 공시일이 아니다
        self.assertIsNone(F.original_filing_date("본 건은 2024년 6월 28일 최초 공사도급계약 체결하였고, 기 출자한 당사 지분"))
        self.assertIsNone(F.original_filing_date("계약 체결일(2024년 10월 14일) 기준 배터리 판가"))
        # 계약이 둘이면 못 정한다, 정정 공시는 원공시가 아니다
        self.assertIsNone(F.original_filing_date("관련공시 2024-04-01 단일판매ㆍ공급계약체결 2024-05-01 단일판매ㆍ공급계약체결"))
        self.assertEqual(F.original_filing_date("관련공시 2024-04-01 단일판매ㆍ공급계약체결 2024-06-03 [기재정정]단일판매ㆍ공급계약체결"),
                         "2024-04-01")
        x = F.parse_doc("계약상대 주식회사 온천동디에이 회사와의 관계 - 6. 해지일자 2025-04-28 관련공시 2022-06-27 "
                        "단일판매ㆍ공급계약체결", "수주 해지")
        self.assertEqual((x.get("original_date"), x.get("cut_on")), ("2022-06-27", "2025-04-28"))

    def test_multi_year_contract_is_annualized(self):
        # 4년짜리 계약 134%는 1년치로 약 34%. 원래 값은 raw 에 남는다 (유비쿼스>LG유플러스 같은 경우)
        w = self.build([deal("1", "tes", "2026-09-29", "SK하이닉스", 1794, 134.18, what="가입자망용 EPON/스위치 단가계약", fix=1,
                             start="2023-10-11", end="2027-09-30")])
        p = w["pairs"]["tes>skh"]
        self.assertAlmostEqual(p["ratio"], round(134.18 * 365 / 1450, 2), places=2)
        self.assertEqual((p["raw"], p["est"], p["yr"], p["live"]), (134.18, 1, 1, 1))
        self.assertEqual(p["first"], "2023-10-11")                    # 정정은 원래 계약 시작일
        self.assertNotIn("new", p)

    def test_expired_contract_revived_by_correction_not_counted(self):
        # 2022~2026.1 계약을 2025.12 에 정정 공시해도, 오늘(2026-11-13) 이미 끝난 계약은 세지 않는다 (동성화인텍>삼성중공업 같은 경우)
        w = self.build([deal("1", "tes", "2025-12-30", "SK하이닉스", 2577, 70.6, what="A", fix=1, start="2022-07-29", end="2026-01-02"),
                        deal("2", "tes", "2026-06-25", "SK하이닉스", 1513, 20.39, what="B", start="2026-06-24", end="2029-05-30")])
        p = w["pairs"]["tes>skh"]
        self.assertEqual(p["n"], 1)
        self.assertAlmostEqual(p["ratio"], round(20.39 * 365 / 1071, 2), places=2)
        self.assertLess(p["ratio"], 100)

    def test_affiliate_flag(self):
        rows, _ = W.merge_ledger({}, [deal("1", "tes", "2026-10-01", "SK하이닉스", 100, 5.0)], "2026-11-13")
        w = W.build(rows, R(), self.edges, "2026-11-13", aff=lambda s, c: True)
        self.assertEqual(w["pairs"]["tes>skh"]["aff"], 1)

    def test_real_files_shape(self):
        root = Path(__file__).resolve().parent
        w = json.loads((root / "data/weights.json").read_text(encoding="utf-8"))
        for k in ("pairs", "by_co", "by_cust", "new_pairs", "unmatched", "since"):
            self.assertIn(k, w)
        for k, p in w["pairs"].items():
            self.assertEqual(k, p["sup"] + ">" + p["cust"])
            if p.get("rs") == "missing":          # F-012b: 매출 비율 원천이 없으면 수준을 매기지 않음 (0 대신 빈값)
                self.assertIsNone(p["lv"], k)
                self.assertIsNone(p.get("ratio"), k)
            else:
                self.assertIn(p["lv"], (1, 2, 3), k)


def fake_zip(name, text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name, text)
    return b.getvalue()


class Status(unittest.TestCase):
    """정정·해지·원공시 칸"""

    def test_fix_links_original(self):
        rows = {
            "1": {"co": "a", "date": "2026-01-02", "kind": "수주", "party": "X", "what": "장비", "amt": 100},
            "2": {"co": "a", "date": "2026-03-02", "kind": "수주", "party": "X", "what": "장비", "amt": 120, "fix": 1},
            "3": {"co": "a", "date": "2026-05-02", "kind": "수주", "party": "X", "what": "장비", "amt": 130, "fix": 1},
        }
        st = W.status(rows)
        self.assertEqual(st["1"], {"st": "정정됨", "by": "2"})
        self.assertEqual(st["2"], {"st": "정정됨", "orig": "1", "by": "3"})      # 다시 고쳐지면 앞선 정정본도 정정됨
        self.assertEqual(st["3"], {"st": "정정본", "orig": "1"})

    def test_fix_without_original_left_blank(self):
        st = W.status({"9": {"co": "a", "date": "2026-03-02", "kind": "수주", "party": "X", "what": "장비", "fix": 1}})
        self.assertEqual(st["9"], {"st": "정정본"})                               # 장부에 원공시가 없으면 지어내지 않는다

    def test_cancel_requires_disclosed_original_date_and_counterparty(self):
        # OCI DNT 해지 공시를 전날 낸 인도네시아 질산 계약에 붙이지 않는다.
        rows = {
            "20260928800375": {"co": "huchems", "date": "2026-09-28", "kind": "수주",
                               "what": "질산 공급계약 체결", "start": "2029-03-31", "end": "2039-03-30"},
            "20260929800628": {"co": "huchems", "date": "2026-09-29", "kind": "수주 해지"},
        }
        self.assertEqual(W.status(rows), {"20260929800628": {"st": "해지 공시", "cand": 0}})
        rows["20260929800628"].update(party="OCI 주식회사", cut_on="2027-03-28")
        self.assertEqual(W.status(rows)["20260929800628"]["cand"], 0)

    def test_cancel_stays_unlinked_when_two_contracts_share_evidence(self):
        original = {"co": "a", "date": "2026-01-02", "kind": "수주", "party": "OCI"}
        rows = {
            "1": dict(original, what="장비"),
            "2": dict(original, what="부품"),
            "c": {"co": "a", "date": "2026-06-01", "kind": "수주 해지", "party": "OCI 주식회사",
                  "original_date": "2026-01-02", "cut_on": "2026-06-01"},
        }
        self.assertEqual(W.status(rows), {"c": {"st": "해지 공시", "cand": 2}})
        del rows["2"]
        self.assertEqual(W.status(rows, "2026-06-01")["1"]["st"], "해지됨")
        del rows["c"]["cut_on"]
        # 2026-12-01: 효력일을 못 읽어도 이어진 해지는 해지 공시일부터 뺀다 (예전엔 이어 놓고 계속 셌다)
        self.assertEqual(W.status(rows), {"c": {"st": "해지 공시", "orig": "1", "cut_basis": "공시일"},
                                          "1": {"st": "해지됨", "by": "c", "cut_basis": "공시일", "excluded_on": "2026-06-01"}})

    def test_rev_unknown_on_new_rows(self):
        o = W.slim({"co": "a", "date": "2026-01-02", "kind": "수주", "x": {"amt": 1}})
        self.assertEqual(o["rev"], "미확인")
        self.assertNotIn("rev", W.slim({"co": "a", "date": "2026-01-02", "kind": "수주 해지"}))


class Backfill(unittest.TestCase):
    def test_run(self):
        corp = ("<result><list><corp_code>00000001</corp_code><corp_name>테스</corp_name><stock_code>095610</stock_code></list>"
                "<list><corp_code>00000002</corp_code><corp_name>비상장</corp_name><stock_code> </stock_code></list></result>")
        lists = {"00000001": {"status": "000", "total_page": 1, "list": [
            {"rcept_no": "20250101000001", "rcept_dt": "20250101", "report_nm": "단일판매ㆍ공급계약체결"},
            {"rcept_no": "20250102000002", "rcept_dt": "20250102", "report_nm": "[기재정정]단일판매ㆍ공급계약체결"},
            {"rcept_no": "20250103000003", "rcept_dt": "20250103", "report_nm": "분기보고서"},
            {"rcept_no": "20250104000004", "rcept_dt": "20250104", "report_nm": "단일판매ㆍ공급계약해지"},
            {"rcept_no": "20250105000005", "rcept_dt": "20250105", "report_nm": "단일판매ㆍ공급계약체결"}]}}

        def fetch(path, key, **q):
            if path == "corpCode.xml":
                return fake_zip("CORPCODE.xml", corp)
            return json.dumps(lists.get(q["corp_code"], {"status": "013"})).encode()

        doc = ("1. 판매ㆍ공급계약 내용 반도체 장비 2. 계약내역 계약금액 총액(원) 4,808,000,000 최근 매출액(원) 35,111,573,234 "
               "매출액 대비(%) 13.69 3. 계약상대 SK하이닉스 - 회사와의 관계 없음 시작일 2025-01-01 종료일 2025-12-31")
        new, st = B.run("k", COS, {"20250105000005"}, years=3, max_docs=10, today="2026-11-13", fetch=fetch,
                        fetch_doc=lambda k, r: doc, sleep=0, log=lambda *_: None)
        self.assertEqual(set(new), {"20250101000001", "20250102000002", "20250104000004"})
        a = new["20250101000001"]
        self.assertEqual((a["co"], a["date"], a["party"], a["amt"]), ("tes", "2025-01-01", "SK하이닉스", 4808000000))
        self.assertEqual(new["20250102000002"]["fix"], 1)
        self.assertEqual(new["20250104000004"]["kind"], "수주 해지")
        self.assertEqual((st["docs"], st["stop"]), (3, None))   # 해지 공시 원문도 읽는다

    def test_limit_stops(self):
        def fetch(path, key, **q):
            if path == "corpCode.xml":
                return fake_zip("C.xml", "<list><corp_code>00000001</corp_code><stock_code>095610</stock_code></list>")
            return json.dumps({"status": "020", "message": "요청 제한"}).encode()
        new, st = B.run("k", COS, set(), fetch=fetch, fetch_doc=lambda k, r: "", sleep=0, log=lambda *_: None,
                        today="2026-11-13")
        self.assertEqual(new, {})
        self.assertTrue(st["stop"].startswith("한도"))

    def test_doc_budget(self):
        corp = "<list><corp_code>00000001</corp_code><stock_code>095610</stock_code></list>"
        lst = {"status": "000", "total_page": 1, "list": [
            {"rcept_no": "2025010100000%d" % i, "rcept_dt": "20250101", "report_nm": "단일판매ㆍ공급계약체결"} for i in range(3)]}

        def fetch(path, key, **q):
            return fake_zip("C.xml", corp) if path == "corpCode.xml" else json.dumps(lst).encode()
        new, st = B.run("k", COS, set(), max_docs=1, fetch=fetch, fetch_doc=lambda k, r: "", sleep=0,
                        log=lambda *_: None, today="2026-11-13")
        self.assertEqual((len(new), st["docs"]), (1, 1))             # 원문을 못 받은 것은 다음 실행으로 미룬다


if __name__ == "__main__":
    unittest.main()
