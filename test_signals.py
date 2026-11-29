"""tools/filings.py · tools/buzz.py 테스트"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import buzz as B  # noqa: E402
import deep_check as D  # noqa: E402
import filings as F  # noqa: E402


class Classify(unittest.TestCase):
    def test_kinds(self):
        c = lambda t: F.classify(t)[1]  # noqa: E731
        self.assertEqual(c("단일판매ㆍ공급계약체결"), "수주")
        self.assertEqual(c("[기재정정]단일판매ㆍ공급계약체결(자율공시)"), "수주")
        self.assertEqual(c("단일판매ㆍ공급계약해지"), "수주 해지")
        self.assertIsNone(c("주권매매거래정지 (단일판매공급계약)"))
        self.assertEqual(c("신규시설투자등"), "시설투자")
        self.assertEqual(c("주요사항보고서(자기주식취득결정)"), "자사주 매입")
        self.assertEqual(c("주요사항보고서(자기주식취득신탁계약체결결정)"), "자사주 신탁")
        self.assertEqual(c("주요사항보고서(자기주식취득신탁계약해지결정)"), "자사주 신탁 해지")
        self.assertEqual(c("자기주식처분결과보고서"), "자사주 결과")
        self.assertEqual(c("주식소각결정"), "자사주 소각")
        self.assertEqual(c("최대주주등소유주식변동신고서"), "최대주주 지분")
        self.assertEqual(c("최대주주변경을수반하는주식담보제공계약체결"), "주식 담보")
        self.assertEqual(c("주요사항보고서(전환사채권발행결정)"), "전환사채")
        self.assertEqual(c("전환사채(해외전환사채포함)발행후만기전사채취득"), "사채 조기 매입")
        self.assertEqual(c("현금ㆍ현물배당결정 (분기배당)"), "배당")
        self.assertIsNone(c("반기보고서 (2026.06)"))
        self.assertEqual(F.rcp_of("https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261002800002"), "20261002800002")

    def test_parse_supply(self):
        t = ("1. 판매ㆍ공급계약 내용 데이터센터용 변압기 공급 2. 계약내역 조건부 계약여부 미해당 확정 계약금액 "
             "계약금액 총액(원) 123,456,789,000 최근 매출액(원) 1,000,000,000,000 매출액 대비(%) 12.35 "
             "3. 계약상대방 Acme Power Inc. - 최근 매출액(원) - 회사와의 관계 - 4. 판매ㆍ공급지역 미국 "
             "5. 계약기간 시작일 2026-11-10 종료일 2028-06-30")
        x = F.parse_doc(t, "수주")
        self.assertEqual(x["amt"], 123456789000)
        self.assertEqual(x["sales"], 1000000000000)
        self.assertEqual(x["ratio"], 12.35)
        self.assertEqual(x["party"], "Acme Power Inc.")
        self.assertEqual((x["start"], x["end"]), ("2026-11-10", "2028-06-30"))

    def test_cancel_reads_original_counterparty_and_effective_date(self):
        notice = ("3. 계약상대 OCI 주식회사 - 회사와의 관계 없음 4. 계약기간 시작일 2014-08-18 "
                  "종료일 2027-03-28 5. 해지일자 2026-09-29 6. 기타 최초 공시일자 2015.01.05 "
                  "해지 발효일 2027.03.28")
        self.assertEqual(F.parse_doc(notice, "수주 해지"),
                         {"party": "OCI 주식회사", "original_date": "2015-01-05", "cut_on": "2027-03-28"})

    def test_cancel_does_not_use_notice_date_when_termination_is_delayed(self):
        text = "해지일자 2026-09-29 해지통보일로부터 6개월 후 해지 효력 발생"
        self.assertNotIn("cut_on", F.parse_doc(text, "수주 해지"))
        self.assertNotIn("cut_on", F.parse_doc("해지일자 2026-02-31", "수주 해지"))

    def test_collect_fetches_legacy_termination_without_document(self):
        rcp = "20261102000001"
        raw = [(rcp, "a", "2026-11-02", "단일판매ㆍ공급계약해지", "u", "card")]
        old = {"rows": [{"id": rcp, "date": "2026-11-02", "co": "a"}]}
        deals, _, count, errors = F.build(old, {}, raw, "2026-11-11", key="K", sleep=0,
                                         fetch=lambda key, receipt: "해지일자 2026-11-02")
        self.assertEqual((deals[0]["x"], count, errors), ({"cut_on": "2026-11-02"}, 1, []))

    def test_clean(self):
        x = F.clean_x("수주", {"amt": 450077619000, "sales": 3363905605791, "ratio": 319336219003, "party": "가나 조합 1. 발행회사"})
        self.assertEqual(x["ratio"], 13.38)
        self.assertEqual(x["party"], "가나 조합")
        self.assertNotIn("amt", F.clean_x("자사주 소각", {"amt": 23100}))
        self.assertEqual(F.clean_x("지분 투자", {"ratio": 5e9}), {})
        self.assertEqual(F.clean_x("지분 투자", {"party": "HMG AI 팩토리 HMG AI 팩토리"})["party"], "HMG AI 팩토리")

    def test_parse_missing_is_blank(self):
        self.assertEqual(F.parse_doc("내용 없음", "수주"), {})

    def test_parse_buyback(self):
        t = "1. 취득예정주식(주) 보통주식 1,000,000 2. 취득예정금액(원) 보통주식 50,000,000,000 3. 취득목적 주주가치 제고 4. 취득방법 장내매수"
        x = F.parse_doc(t, "자사주 매입")
        self.assertEqual((x["amt"], x["shares"], x["why"]), (50000000000, 1000000, "주주가치 제고"))

    def test_build_keeps_parsed_and_window(self):
        raw = [("20261101000001", "a", "2026-11-01", "단일판매ㆍ공급계약체결", "u1", "card"),
               ("20260101000001", "a", "2026-01-01", "단일판매ㆍ공급계약체결", "u2", "card"),
               ("20261102000001", "b", "2026-11-02", "주식소각결정", "u3", "card")]
        calls = []

        def fake(key, rcp):
            calls.append(rcp)
            return "계약금액 총액(원) 5,000,000,000 매출액 대비(%) 3.2"
        d, h, n, e = F.build({}, {}, raw, "2026-11-11", key="K", fetch=fake, sleep=0)
        self.assertEqual([r["id"] for r in d], ["20261101000001"])
        self.assertEqual(d[0]["x"], {"amt": 5000000000, "ratio": 3.2})
        self.assertEqual(len(h), 1)
        d2, h2, n2, _ = F.build({"rows": d}, {"rows": h}, raw, "2026-11-11", key="K", fetch=fake, sleep=0)
        self.assertEqual(calls.count("20261101000001"), 1)     # 한 번 읽은 원문은 다시 받지 않는다


class Buzz(unittest.TestCase):
    def test_tokens(self):
        names = B.name_words({"x": {"name": "IPARK현대산업개발", "aliases": ["안랩"]}})
        self.assertIn("ipark", names)
        tk = B.tokens("[특징주] 안랩, 금융보안원 해킹에 보안주 급등…11% 상승 - 한국경제", names)
        self.assertIn("금융보안원", tk)
        self.assertIn("보안주", tk)
        self.assertIn("해킹", tk)
        self.assertNotIn("안랩", tk)
        self.assertNotIn("급등", tk)
        self.assertFalse(any(w.isdigit() for w in tk))

    def test_share_baseline_skips_thin_days(self):
        H = {"2026-11-01": {"_all": 50, "a": 5}, "2026-11-02": {"_all": 1000, "a": 10}, "2026-11-03": {"_all": 1000, "a": 30}}
        vals, n = B.base_of(H, "a", "2026-11-04")
        self.assertEqual(n, 2)
        self.assertEqual(vals, [0.01, 0.03])

    def test_merge_keeps_max(self):
        h = {}
        B.merge_hist(h, {"2026-11-10": {"a": 3}}, {}, "2026-11-11")
        B.merge_hist(h, {"2026-11-10": {"a": 2}}, {}, "2026-11-11")
        self.assertEqual(h["co"]["2026-11-10"]["a"], 3)

    def test_hot(self):
        now = dt.datetime(2026, 11, 11, 9, tzinfo=dt.timezone.utc)
        pub = "2026-11-11T08:00:00Z"
        arts = {"l%d" % i: (["a"] if i < 6 else ["b"], "제목 %d" % i, "s%d" % (i % 4), pub, {"x"}, "c%d" % i) for i in range(200)}
        hist = {"co": {"2026-11-0%d" % d: {"_all": 1000, "a": 1, "b": 600} for d in range(1, 8)}}
        hot, most, _ = B.hot_companies(arts, hist, now, {"a": {}, "b": {}})
        self.assertEqual([r["co"] for r in hot], ["a"])        # a: 평소 0.1% → 오늘 3%,  b: 평소 60% → 97% (1.6배)
        self.assertGreaterEqual(hot[0]["x"], 3)


class DeepCheck(unittest.TestCase):
    def test_track(self):
        tr = {"chains": {"hbm": {"bull": ["a", "b"], "bear": ["b", "z"]}, "nope": {"bull": []}}}
        th = {"themes": [{"id": "t", "name": "T", "why": "w", "kw": ["k"], "roles": [["r", ["x", "y"]]]}, {"id": "t"}]}
        errs, gone = D.check(tr, th, {"out": {"hbm": {}}}, {"a": "hbm", "b": "semi"}, {"x": {}})
        txt = "\n".join(errs)
        self.assertIn("전망에 없는 산업: nope", txt)
        self.assertIn("양쪽에 동시에", txt)
        self.assertIn("b 는 semi", txt)
        self.assertIn("저장소에 없는 사실 z", txt)
        self.assertIn("없는 id y", txt)
        self.assertIn("겹침", txt)
        self.assertEqual(gone, 1)

    def test_drop(self):
        tr = {"chains": {"hbm": {"bull": ["a", "gone"], "bear": []}}}
        errs, gone = D.check(tr, {"themes": []}, {"out": {"hbm": {}}}, {"a": "hbm"}, {}, drop=True)
        self.assertEqual((errs, gone, tr["chains"]["hbm"]["bull"]), ([], 1, ["a"]))


if __name__ == "__main__":
    unittest.main()
