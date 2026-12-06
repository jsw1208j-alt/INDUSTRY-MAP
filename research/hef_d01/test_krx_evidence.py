"""krx_evidence 시험: 코드 복원, 폐지 사유 분류, 상장 구간(이전상장·스팩합병·재상장), 시점별 상장 여부, 근거 분류."""
import unittest

import pandas as pd

import krx_evidence as k


def nl(rows):
    return pd.DataFrame(rows, columns=["stock_code", "회사명", "상장일", "상장유형"])


def li(rows):
    return pd.DataFrame(rows, columns=["stock_code", "회사명", "상장일"])


def de(rows):
    d = pd.DataFrame(rows, columns=["stock_code", "회사명", "폐지일자", "폐지사유"])
    d["delist_kind"] = d["폐지사유"].map(k.delist_kind)
    return d


class TestKrx(unittest.TestCase):
    def test_code_restore(self):
        self.assertEqual((k.norm_code("81940"), k.norm_code("0231Y0"), k.norm_code(" 7 ")), ("081940", "0231Y0", "000007"))

    def test_delist_kind(self):
        self.assertEqual(k.delist_kind("코스닥시장 이전상장"), "MARKET_TRANSFER")
        self.assertEqual(k.delist_kind("유가증권시장 상장"), "MARKET_TRANSFER")
        self.assertEqual(k.delist_kind("피흡수합병(스팩소멸합병)"), "MERGED_AWAY")
        self.assertEqual(k.delist_kind("감사의견 거절(감사범위 제한)"), "FORCED_OR_DISTRESS")
        self.assertEqual(k.delist_kind("지주회사(최대주주등)의 완전자회사"), "BECAME_WHOLLY_OWNED")

    def test_transfer_does_not_end_listing(self):
        iv = k.build_intervals(nl([("000001", "가", "2018-05-02", "이전상장")]), li([("000001", "가", "2018-05-02")]),
                               de([("000001", "가", "2018-05-02", "코스닥시장 이전상장")]))
        self.assertEqual(len(iv), 1)
        self.assertFalse(iv.start_known.iloc[0])           # 목록의 상장일은 이전일이다 → 최초 상장일 아님
        self.assertEqual(k.listed_at(iv, "2016-01-01"), {"000001"})
        self.assertEqual(k.listed_at(iv, "2026-01-01"), {"000001"})

    def test_delist_boundary_and_pre_window_start(self):
        iv = k.build_intervals(nl([]), li([]), de([("000002", "나", "2020-08-11", "감사의견 거절")]))
        self.assertEqual(k.listed_at(iv, "2020-08-10"), {"000002"})
        self.assertEqual(k.listed_at(iv, "2020-08-11"), set())   # 폐지일 당일은 상장 아님
        self.assertEqual(k.listed_at(iv, "2015-02-01"), {"000002"})   # 자료 시작 전부터 상장

    def test_same_day_end_and_start_is_continuous(self):
        # 스팩소멸합병: 같은 날 기존 상장 종료, 새 상장 시작 (오늘 상장법인목록 2,771 대 2,771 일치를 만든 경우)
        iv = k.build_intervals(nl([("000003", "다", "2023-05-16", "신규상장")]), li([("000003", "다", "2025-12-29")]),
                               de([("000003", "다", "2025-12-29", "스팩소멸합병")]))
        self.assertEqual(len(iv), 2)
        for t in ("2025-12-28", "2025-12-29", "2026-06-01"):
            self.assertEqual(k.listed_at(iv, t), {"000003"}, t)

    def test_relist_after_gap(self):
        iv = k.build_intervals(nl([("000004", "라", "2025-03-28", "재상장")]), li([("000004", "라", "2025-03-28")]),
                               de([("000004", "라", "2015-03-17", "최종부도")]))
        self.assertEqual(k.listed_at(iv, "2016-01-01"), set())
        self.assertEqual(k.listed_at(iv, "2026-01-01"), {"000004"})

    def test_classify(self):
        iv = k.build_intervals(nl([("000005", "마", "2019-01-01", "신규상장"), ("000004", "라", "2025-03-28", "재상장"),
                                   ("000006", "바", "2026-08-25", "신규상장")]),
                               li([("000005", "마", "2019-01-01"), ("000004", "라", "2025-03-28"), ("000006", "바", "2026-08-25")]),
                               de([("000007", "사", "2020-01-01", "해산"), ("000004", "라", "2015-03-17", "최종부도")]))
        sp = pd.DataFrame({"stock_code": ["000005", "000004", "000006", "000007", "000008"],
                           "first_pe": ["2019-03-31", "2016-12-31", "2016-12-31", "2016-12-31", "2023-09-30"],
                           "last_pe": ["2026-09-30", "2026-09-30", "2026-09-30", "2019-12-31", "2026-09-30"]})
        names = {"000005": "마", "000004": "라", "000006": "바", "000007": "사"}
        c = k.classify(sp, iv, names, {"000005": "마", "000004": "라"}).set_index("stock_code")
        self.assertEqual(c.krx_evidence_class.to_dict(), {
            "000005": "LISTED_CONTINUOUS", "000004": "RELISTED_WITH_GAP", "000006": "LISTED_AFTER_FIRST_OBS",
            "000007": "DELISTED_TERMINAL", "000008": "NOT_LISTED_IN_KRX_WINDOW"})
        self.assertTrue(c.loc["000006", "obs_before_listing"])
        self.assertFalse(c.loc["000007", "obs_after_delist"])

    def test_post_delist_observation_flagged(self):
        iv = k.build_intervals(nl([]), li([]), de([("000009", "아", "2020-01-01", "신청에 의한 상장폐지")]))
        sp = pd.DataFrame({"stock_code": ["000009"], "first_pe": ["2016-12-31"], "last_pe": ["2022-12-31"]})
        self.assertTrue(k.classify(sp, iv, {}, {}).obs_after_delist.iloc[0])

    def test_missing_delisted_excludes_transfer_and_still_listed(self):
        iv = k.build_intervals(nl([("000003", "다", "2023-05-16", "신규상장")]), li([("000003", "다", "2025-12-29")]),
                               de([("000003", "다", "2025-12-29", "스팩소멸합병"), ("000010", "하나1호스팩", "2024-02-01", "해산"),
                                   ("000011", "차", "2024-02-01", "코스닥시장 이전상장"), ("000012", "카", "2024-03-01", "감사의견 거절")]))
        names = {"000010": "하나1호스팩", "000012": "카"}
        md = k.missing_delisted(iv, names, {"000012"}, None)
        self.assertEqual(md.stock_code.tolist(), ["000010"])     # 000012 는 L1 에 있고 000003 은 아직 상장 중, 000011 은 시장 이전
        self.assertTrue(md.is_spac.iloc[0])

    def test_review_candidates_proposals(self):
        cand = pd.DataFrame({"stock_code": ["1", "2", "3"], "grade": ["CONFLICT"] * 3})
        cl = pd.DataFrame({"stock_code": ["1", "2", "3"], "krx_evidence_class": ["LISTED_CONTINUOUS", "DELISTED_TERMINAL", "NOT_LISTED_IN_KRX_WINDOW"],
                           "name_mismatch_dart": [False] * 3, "obs_after_delist": [False, True, False]})
        r = k.review_candidates(cand, cl).krx_proposed_grade.tolist()
        self.assertEqual(r, ["KRX_CONTINUITY_SUPPORTED", "KRX_DELISTED_WITH_POST_OBS", "UNRESOLVED_NOT_LISTED"])

    def test_coverage_counts_later_delisted(self):
        iv = pd.DataFrame({"stock_code": ["A", "B"], "start": ["2015-01-01", "2015-01-01"], "end": [None, "2018-01-01"],
                           "start_known": [False, False], "end_kind": [None, "OTHER"], "end_reason": [None, "x"]})
        pe = pd.DataFrame({"stock_code": ["A"], "period_end": [pd.Timestamp("2016-12-31").date()]})
        c = k.coverage_by_quarter(iv, pe, {}, start="2016-12-31", end="2016-12-31")
        r = c[c.group == "all"].iloc[0]
        self.assertEqual((r.krx_listed, r.listed_with_L1, r.later_delisted, r.later_delisted_with_L1, r.survivors_with_L1), (2, 1, 1, 0, 1))


if __name__ == "__main__":
    unittest.main()
