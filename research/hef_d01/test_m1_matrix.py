"""M1 행 단위 제외 분류 시험: 기점 시점에 알 수 있던 격리인지, 사후 정리인지, 결과(정답) 쪽 선택인지."""
import unittest

import m1_matrix as X

# 분기 번호: y*4+q-1.  기점 2020Q2 → 6월 30일.
OI = 2020 * 4 + 1
REC = {"oi": OI, "q": OI, "tq": OI + 4}          # 입력 최신분기 = 기점분기, 정답 = 1년 뒤


def ent(pe, why="UNIT_OR_MAGNITUDE_REPORT"):
    return ("s", "000001", pe, "사업보고서", why)


class TestClassify(unittest.TestCase):
    def test_origin_date(self):
        self.assertEqual(X.origin_date(OI), "2020-06-30")

    def test_period_index(self):
        self.assertEqual(X.qidx_of_period("2020-06-30"), OI)

    def test_known_before_origin_is_pit_known(self):
        c = X.classify_drop([ent("2020-03-31")], REC, lambda sl, s, p, w, t: "2020-05-15" < t)
        self.assertEqual(c, "PIT_KNOWN")

    def test_flag_after_origin_is_qc_only(self):
        c = X.classify_drop([ent("2020-03-31")], REC, lambda sl, s, p, w, t: "2020-09-01" < t)
        self.assertEqual(c, "INPUT_QC_ONLY")

    def test_no_pit_flag_is_qc_only(self):
        self.assertEqual(X.classify_drop([ent("2020-03-31")], REC, lambda sl, s, p, w, t: False), "INPUT_QC_ONLY")

    def test_flag_on_origin_day_is_not_known(self):
        # 경계: flagged_from < t 만 알려진 것(가용 시점 < t 와 같은 경계). 같은 날이면 아직 모른다.
        self.assertEqual(X.classify_drop([ent("2020-03-31")], REC, lambda sl, s, p, w, t: "2020-06-30" < t), "INPUT_QC_ONLY")

    def test_target_side_only(self):
        c = X.classify_drop([ent("2021-06-30")], REC, lambda sl, s, p, w, t: True)
        self.assertEqual(c, "TARGET_SIDE")

    def test_priority_pit_known_over_others(self):
        c = X.classify_drop([ent("2021-06-30"), ent("2020-03-31"), ent("2019-12-31")], REC,
                            lambda sl, s, p, w, t: p == "2019-12-31")
        self.assertEqual(c, "PIT_KNOWN")

    def test_unrelated_period_gives_none(self):
        self.assertIsNone(X.classify_drop([ent("2015-12-31")], REC, lambda sl, s, p, w, t: False))

    def test_summarize_counts(self):
        base = {("A", "개발", 1): {("s", OI, OI, OI + 4), ("t", OI, OI, OI + 4), ("u", OI, OI, OI + 4)}}
        final = {("A", "개발", 1): {("u", OI, OI, OI + 4)}}
        ledger = [("s", "000001", "2020-03-31", "1분기보고서", "UNIT_OR_MAGNITUDE_REPORT"), ("t", "000002", "2021-06-30", "반기보고서", "ACCOUNTING_MISMATCH")]
        r = X.summarize(base, final, ledger, lambda sl, s, p, w, t: True)[0]
        self.assertEqual((r["rows_base"], r["rows_qc"], r["dropped"]), (3, 1, 2))
        self.assertEqual((r["dropped_pit_known"], r["dropped_target_side"]), (1, 1))
        self.assertEqual((r["rows_pit_estimate_unconfirmed"], r["estimate_status"]), (2, "ESTIMATE_NOT_CONFIRMED"))

    def test_identity_open_firm_drop_counted_separately(self):
        base = {("A", "개발", 1): {("s", OI, OI, OI + 4), ("t", OI, OI, OI + 4)}}
        r = X.summarize(base, {}, [], lambda sl, s, p, w, t: False, {"s"})[0]
        self.assertEqual((r["dropped"], r["dropped_identity_open_firm"], r["dropped_no_cause_found"]), (2, 1, 1))
        self.assertEqual((r["rows_pit_estimate_unconfirmed"], r["estimate_status"]), (2, "ESTIMATE_NOT_CONFIRMED"))



class TestPitActive(unittest.TestCase):
    """CLOSEOUT-002 의무 7: 구간 끝(flagged_until)·범위·통화를 반영한다."""

    def setUp(self):
        flags = [("000001", "2020-03-31", "CFS", "KRW", "UNIT_SCAN", "2020-05-15", "2020-06-01"),   # 기점 전에 해제됨
                 ("000002", "2020-03-31", "OFS", "KRW", "ACCOUNTING_MISMATCH", "2020-05-15", None),  # 별도 범위만
                 ("000003", "2020-03-31", "CFS", "USD", "ACCOUNTING_MISMATCH", "2020-05-15", None),  # 달러만
                 ("000004", "2020-03-31", "*", "*", "MAGNITUDE", "2020-05-15", None),
                 ("000005", "2020-03-31", "CFS", "KRW", "UNIT_SCAN", "2020-05-15", "2020-06-30")]   # 기점 당일까지 활성
        ctx = {(s, "2020-03-31"): ("CFS", "KRW") for s in ("a", "b", "c", "d", "e")}
        hold = {"000009": ("2020-03-31", "2020-05-15"), "000008": ("2020-06-30", "2020-05-15"), "000007": ("2019-12-31", None)}
        self.f = X.make_pit_active(flags, hold, ctx)
        self.t0 = "2020-06-30"

    def test_released_interval_not_active(self):
        self.assertFalse(self.f("a", "000001", "2020-03-31", "UNIT_OR_MAGNITUDE_REPORT", self.t0))
        self.assertTrue(self.f("a", "000001", "2020-03-31", "UNIT_OR_MAGNITUDE_REPORT", "2020-05-20"))

    def test_until_boundary_inclusive(self):
        self.assertTrue(self.f("e", "000005", "2020-03-31", "UNIT_OR_MAGNITUDE_REPORT", self.t0))

    def test_scope_and_currency_must_match(self):
        self.assertFalse(self.f("b", "000002", "2020-03-31", "ACCOUNTING_MISMATCH", self.t0))
        self.assertFalse(self.f("c", "000003", "2020-03-31", "ACCOUNTING_MISMATCH", self.t0))
        self.assertTrue(self.f("d", "000004", "2020-03-31", "UNIT_OR_MAGNITUDE_REPORT", self.t0))

    def test_unknown_report_context_matches_only_wildcard(self):
        self.assertFalse(self.f("zz", "000005", "2020-03-31", "UNIT_OR_MAGNITUDE_REPORT", self.t0))
        self.assertTrue(self.f("zz", "000004", "2020-03-31", "UNIT_OR_MAGNITUDE_REPORT", self.t0))

    def test_holding_needs_period_after_evidence_and_known(self):
        self.assertTrue(self.f("x", "000009", "2020-03-31", "HOLDING_REVENUE_MISSING", self.t0))
        self.assertFalse(self.f("x", "000008", "2020-03-31", "HOLDING_REVENUE_MISSING", self.t0))   # 근거 기간 이전
        self.assertFalse(self.f("x", "000007", "2020-03-31", "HOLDING_REVENUE_MISSING", self.t0))   # 근거 공시일 없음
        self.assertFalse(self.f("x", "000009", "2020-03-31", "HOLDING_REVENUE_MISSING", "2020-05-15"))


if __name__ == "__main__":
    unittest.main()
