"""versioning 회귀 시험 — 감사 G4-A01, A03, A04, A06."""
import unittest

from versioning import classify_title, compare_verdict, currency_unit, grade_version, grade_version_expost, tolerance

F = [["20190401000001", "20190401", "사업보고서 (2018.12)"],
     ["20190415000002", "20190415", "[기재정정]사업보고서 (2018.12)"],
     ["20190420000003", "20190420", "[첨부추가]사업보고서 (2018.12)"],
     ["20190310000009", "20190310", "사업보고서제출기한연장신고서 (2018.12)"]]


class TestTitles(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify_title("[기재정정]분기보고서 (2022.03)"), ("분기보고서", "2022.03", ["기재정정"]))
        self.assertIsNone(classify_title("사업보고서제출기한연장신고서 (2018.12)"))


class TestGrade(unittest.TestCase):
    def test_only_source_confirmed_publication_date_is_used(self):
        rc = "20210316001222"
        title = "사업보고서 (2020.12)"
        for day, grade in (("20210317", "A2"), ("20210318", "U")):
            result = grade_version(rc, [[rc, day, title]], "2020", "11011")
            self.assertEqual(result["grade"], grade)
            self.assertEqual(result["available_at"], day if grade == "A2" else None)

    def test_attachment_only_amendment_preserves_original_financial_body(self):
        original = F[0]
        attachment = ["20190401000002", original[1], "[첨부정정]사업보고서 (2018.12)"]
        result = grade_version(original[0], [original, attachment], "2018", "11011")
        self.assertIn(result["grade"], ("A2", "A2R"))

    def test_receipt_date_conflict_requires_source_review(self):
        later = ["20190414000002", "20190415", "[기재정정]사업보고서 (2018.12)"]
        for grader in (grade_version, grade_version_expost):
            result = grader(later[0], [F[0], later], "2018", "11011")
            self.assertEqual((result["grade"], result["available_at"], result["reason"]),
                             ("U", None, "RECEIPT_DATE_CONFLICT"))
        self.assertEqual(grade_version(F[0][0], [F[0], later], "2018", "11011")["grade"], "A2")

    def test_original_with_later_amendments(self):
        # 시점 판정: 원본 접수일까지는 정정이 없었다 → A2. 뒤 정정은 사후 등급(A2R)에만 남는다 (CLOSEOUT-002 의무 2)
        g = grade_version("20190401000001", F, "2018", "11011")
        self.assertEqual((g["grade"], g["available_at"], g["amend_tags"]), ("A2", "20190401", ""))
        x = grade_version_expost("20190401000001", F, "2018", "11011")
        self.assertEqual((x["grade"], x["available_at"], x["amend_tags"]), ("A2R", "20190401", "기재정정|첨부추가"))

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
        self.assertEqual(grade_version("20190814001267", F, "2019", "11012")["grade"], "A2")
        self.assertEqual(grade_version_expost("20190814001267", F, "2019", "11012")["grade"], "A2R")

    def test_multiple_originals_ambiguous(self):
        two = F[:1] + [["20190402000005", "20190402", "사업보고서 (2018.12)"]]
        # 두 번째 원공시가 나오기 전 첫 원공시 값은 그 시점에 모호하지 않았다 (뒤 공시는 value_asof 가 시점별로 막는다)
        self.assertEqual(grade_version("20190401000001", two, "2018", "11011")["grade"], "A2")
        self.assertEqual(grade_version_expost("20190401000001", two, "2018", "11011")["reason"], "MULTIPLE_ORIGINALS")
        # 두 번째 원공시 값은 그 시점에 이미 원공시가 둘 → U
        self.assertEqual(grade_version("20190402000005", two, "2018", "11011")["reason"], "MULTIPLE_ORIGINALS")
        same_day = F[:1] + [["20190401000005", "20190401", "사업보고서 (2018.12)"]]
        self.assertEqual(grade_version("20190401000001", same_day, "2018", "11011")["reason"], "MULTIPLE_ORIGINALS")

    def test_rcept_not_in_history_reason_kept(self):
        g = grade_version("20180101000001", F, "2018", "11011")       # 기간 이력보다 앞선, 이력에 없는 접수번호
        self.assertEqual((g["grade"], g["reason"]), ("U", "RCEPT_NOT_IN_PERIOD_HISTORY"))
        self.assertEqual(grade_version("20180101000001", [], "2018", "11011")["reason"], "NO_FILING_FOR_PERIOD")

    def test_extension_notice_not_counted(self):
        g = grade_version("20190401000001", [F[0], F[3]], "2018", "11011")
        self.assertEqual(g["grade"], "A2")


class TestPrefixInvariance(unittest.TestCase):
    """CLOSEOUT-002 의무 2: 어떤 값의 시점 등급도 그 값 공시 이후의 공시 추가로 바뀌지 않는다."""

    def test_future_filings_never_change_grade(self):
        base = [["20190401000001", "20190401", "사업보고서 (2018.12)"],
                ["20190415000002", "20190415", "[기재정정]사업보고서 (2018.12)"]]
        futures = [["20200101000009", "20200101", "[미확인태그]사업보고서 (2018.12)"],
                   ["20200102000009", "20200102", "사업보고서 (2018.12)"],
                   ["20200103000009", "20200103", "[기재정정]사업보고서 (2018.12)"],
                   ["20200104000009", "20200104", "[첨부정정]사업보고서 (2018.12)"]]
        for rc in ("20190401000001", "20190415000002"):
            ref = grade_version(rc, base, "2018", "11011")
            for fut in futures:
                self.assertEqual(grade_version(rc, base + [fut], "2018", "11011"), ref, (rc, fut))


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


class TestG5AuditInputs(unittest.TestCase):
    """G5-AUDIT-002 A01·A02 — 알 수 없는 입력은 고쳐 읽지 않고 격리한다."""

    def test_A01_unknown_tag_not_amendment(self):
        F = [["20200331000001", "20200331", "사업보고서 (2019.12)"],
             ["20200401000002", "20200401", "[미확인태그]사업보고서 (2019.12)"]]
        for rc in ("20200331000001", "20200401000002"):
            g = grade_version_expost(rc, F, "2019", "11011")
            self.assertEqual((g["grade"], g["reason"]), ("U", "UNKNOWN_AMEND_TAG"))
            self.assertIn("미확인태그", g["amend_tags"])
        # 시점 판정: 미확인 태그 공시 이전의 원본 값은 그 시점에 적격(A2). 미확인 태그 공시 자체의 값은 U.
        self.assertEqual(grade_version("20200331000001", F, "2019", "11011")["grade"], "A2")
        self.assertEqual(grade_version("20200401000002", F, "2019", "11011")["reason"], "UNKNOWN_AMEND_TAG")
        # 미확인 태그가 원본보다 먼저 나왔다면 원본 시점에도 이미 알 수 있었다 → U
        G = [["20200330000001", "20200330", "[미확인태그]사업보고서 (2019.12)"], F[0]]
        self.assertEqual(grade_version("20200331000001", G, "2019", "11011")["reason"], "UNKNOWN_AMEND_TAG")

    def test_A01_known_tags_unchanged(self):
        F = [["20200331000001", "20200331", "사업보고서 (2019.12)"],
             ["20200401000002", "20200401", "[기재정정]사업보고서 (2019.12)"],
             ["20200402000003", "20200402", "[첨부추가]사업보고서 (2019.12)"]]
        self.assertEqual(grade_version("20200331000001", F, "2019", "11011")["grade"], "A2")
        self.assertEqual(grade_version_expost("20200331000001", F, "2019", "11011")["grade"], "A2R")
        self.assertEqual(grade_version("20200401000002", F, "2019", "11011")["grade"], "B")

    def test_A02_currency_validation(self):
        for bad in (None, "", " ", "UNKNOWN", "krw", " KRW", "KRW ", "KR", "ABC", 410, "원"):
            self.assertEqual(currency_unit(bad), (None, "UNCONFIRMED", "CURRENCY_UNCONFIRMED"), repr(bad))
        for good in ("KRW", "USD", "JPY", "CNY", "GBP", "HKD"):
            self.assertEqual(currency_unit(good), (good, f"{good}_base_unit", None))


if __name__ == "__main__":
    unittest.main()
