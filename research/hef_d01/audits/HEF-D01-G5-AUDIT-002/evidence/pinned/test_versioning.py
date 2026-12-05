"""versioning 회귀 시험 — 감사 G4-A01, A03, A04, A06."""
import unittest

from versioning import classify_title, compare_verdict, currency_unit, grade_version, tolerance

F = [["20190401000001", "20190401", "사업보고서 (2018.12)"],
     ["20190415000002", "20190415", "[기재정정]사업보고서 (2018.12)"],
     ["20190420000003", "20190420", "[첨부추가]사업보고서 (2018.12)"],
     ["20190310000009", "20190310", "사업보고서제출기한연장신고서 (2018.12)"]]


class TestTitles(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify_title("[기재정정]분기보고서 (2022.03)"), ("분기보고서", "2022.03", ["기재정정"]))
        self.assertIsNone(classify_title("사업보고서제출기한연장신고서 (2018.12)"))


class TestGrade(unittest.TestCase):
    def test_original_with_later_amendments(self):
        g = grade_version("20190401000001", F, "2018", "11011")
        self.assertEqual((g["grade"], g["available_at"], g["amend_tags"]), ("A2R", "20190401", "기재정정|첨부추가"))

    def test_amendment_value(self):
        g = grade_version("20190415000002", F, "2018", "11011")
        self.assertEqual((g["grade"], g["available_at"]), ("B", "20190415"))

    def test_A03_earliest_is_not_assumed_original(self):
        # 이력에 원본이 없고 정정본만 있으면 가장 이른 것을 원본으로 보지 않는다
        only_amend = [["20190415000002", "20190415", "[기재정정]사업보고서 (2018.12)"]]
        g = grade_version("20190415000002", only_amend, "2018", "11011")
        self.assertEqual((g["grade"], g["reason"]), ("U", "NO_ORIGINAL_IN_HISTORY"))

    def test_same_day_amendment_original_not_graded(self):
        """G5 증거 058630·084870: 최초와 기재정정이 같은 접수일 → 원본 등급(A2/A2R) 금지, 정정본은 B."""
        F = [["20190814001267", "20190814", "반기보고서 (2019.06)"],
             ["20190814002112", "20190814", "[기재정정]반기보고서 (2019.06)"]]
        o = grade_version("20190814001267", F, "2019", "11012")
        self.assertEqual((o["grade"], o["reason"], o["available_at"]), ("U", "SAME_DAY_AMENDMENT", None))
        b = grade_version("20190814002112", F, "2019", "11012")
        self.assertEqual((b["grade"], b["available_at"]), ("B", "20190814"))

    def test_next_day_amendment_still_A2R(self):
        F = [["20190814001267", "20190814", "반기보고서 (2019.06)"],
             ["20190815000001", "20190815", "[기재정정]반기보고서 (2019.06)"]]
        self.assertEqual(grade_version("20190814001267", F, "2019", "11012")["grade"], "A2R")

    def test_multiple_originals_ambiguous(self):
        two = F[:1] + [["20190402000005", "20190402", "사업보고서 (2018.12)"]]
        self.assertEqual(grade_version("20190401000001", two, "2018", "11011")["reason"], "MULTIPLE_ORIGINALS")

    def test_extension_notice_not_counted(self):
        g = grade_version("20190401000001", [F[0], F[3]], "2018", "11011")
        self.assertEqual(g["grade"], "A2")


class TestCompare(unittest.TestCase):
    def test_A04_multi_candidate_not_exact(self):
        self.assertEqual(compare_verdict(100, [100, 200], "KRW"), "MULTI_CANDIDATE")
        self.assertEqual(compare_verdict(100, [100, 100], "KRW"), "EXACT")

    def test_A06_non_krw_no_won_tolerance(self):
        self.assertEqual(compare_verdict(100, [101], "KRW"), "NEAR")
        self.assertEqual(compare_verdict(100, [101], "USD"), "DIFF")
        self.assertIsNone(tolerance("USD", 10**9))
        self.assertIsNone(tolerance(None, 10**9))

    def test_only_sides(self):
        self.assertEqual(compare_verdict(None, [5]), "ONLY_NEW")
        self.assertEqual(compare_verdict(5, []), "ONLY_OLD")


class TestCurrency(unittest.TestCase):
    def test_A01_currency_kept(self):
        self.assertEqual(currency_unit("USD")[:2], ("USD", "USD_base_unit"))
        self.assertEqual(currency_unit(None)[2], "CURRENCY_UNCONFIRMED")


if __name__ == "__main__":
    unittest.main()
