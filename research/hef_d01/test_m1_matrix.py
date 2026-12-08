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
        c = X.classify_drop([ent("2020-03-31")], REC, lambda s, p, w: "2020-05-15")
        self.assertEqual(c, "PIT_KNOWN")

    def test_flag_after_origin_is_qc_only(self):
        c = X.classify_drop([ent("2020-03-31")], REC, lambda s, p, w: "2020-09-01")
        self.assertEqual(c, "INPUT_QC_ONLY")

    def test_no_pit_flag_is_qc_only(self):
        self.assertEqual(X.classify_drop([ent("2020-03-31")], REC, lambda s, p, w: None), "INPUT_QC_ONLY")

    def test_flag_on_origin_day_is_not_known(self):
        # 경계: flagged_from < t 만 알려진 것(가용 시점 < t 와 같은 경계). 같은 날이면 아직 모른다.
        self.assertEqual(X.classify_drop([ent("2020-03-31")], REC, lambda s, p, w: "2020-06-30"), "INPUT_QC_ONLY")

    def test_target_side_only(self):
        c = X.classify_drop([ent("2021-06-30")], REC, lambda s, p, w: "2020-01-01")
        self.assertEqual(c, "TARGET_SIDE")

    def test_priority_pit_known_over_others(self):
        c = X.classify_drop([ent("2021-06-30"), ent("2020-03-31"), ent("2019-12-31")], REC,
                            lambda s, p, w: "2020-01-01" if p == "2019-12-31" else None)
        self.assertEqual(c, "PIT_KNOWN")

    def test_unrelated_period_gives_none(self):
        self.assertIsNone(X.classify_drop([ent("2015-12-31")], REC, lambda s, p, w: None))

    def test_summarize_counts(self):
        base = {("A", "개발", 1): {("s", OI, OI, OI + 4), ("t", OI, OI, OI + 4), ("u", OI, OI, OI + 4)}}
        final = {("A", "개발", 1): {("u", OI, OI, OI + 4)}}
        ledger = [("s", "000001", "2020-03-31", "1분기보고서", "UNIT_OR_MAGNITUDE_REPORT"), ("t", "000002", "2021-06-30", "반기보고서", "ACCOUNTING_MISMATCH")]
        r = X.summarize(base, final, ledger, lambda s, p, w: "2020-01-01")[0]
        self.assertEqual((r["rows_base"], r["rows_qc"], r["dropped"]), (3, 1, 2))
        self.assertEqual((r["dropped_pit_known"], r["dropped_target_side"]), (1, 1))
        self.assertEqual(r["rows_pit_estimate"], 2)

    def test_identity_open_firm_drop_counted_separately(self):
        base = {("A", "개발", 1): {("s", OI, OI, OI + 4), ("t", OI, OI, OI + 4)}}
        r = X.summarize(base, {}, [], lambda s, p, w: None, {"s"})[0]
        self.assertEqual((r["dropped"], r["dropped_identity_open_firm"], r["dropped_no_cause_found"]), (2, 1, 1))
        self.assertEqual(r["rows_pit_estimate"], 2)


if __name__ == "__main__":
    unittest.main()
