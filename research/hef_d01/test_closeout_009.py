"""CLOSEOUT-009 safety and liveness regression tests (synthetic only)."""
import unittest
from versioning import date_supported, classify_title, grade_version
from build_store import holding_statement_supported


class TestCloseout009(unittest.TestCase):
    def test_receipt_and_calendar_positive_negative(self):
        for rc, day, expected in [
            ("20240229000001", "20240229", True),
            ("20230229000001", "20230229", False),
            ("20240231000001", "20240231", False),
            ("2024022900000A", "20240229", False),
            ("20240229", "20240229", False),
            (None, "20240229", False),
            ("20210316001222", "20210317", True),
            ("20210316001222", "20210318", False),
        ]:
            with self.subTest(rc=rc, day=day):
                self.assertEqual(date_supported(rc, day), expected)

    def test_title_unknown_suffix_cannot_be_original(self):
        original = "사업보고서 (2018.12)"
        self.assertEqual(classify_title(original)[2], [])
        self.assertEqual(classify_title(original + " [철회]")[2], ["철회"])
        self.assertEqual(classify_title(original + " 확인필요")[2],
                         ["UNCLASSIFIED_TITLE_SUFFIX"])
        for title in (original + " [철회]", "[철회]" + original):
            g = grade_version("20190401000001",
                              [["20190401000001", "20190401", title]],
                              "2018", "11011")
            self.assertEqual(g["grade"], "U")

    def test_holding_subject_and_completed_status(self):
        cases = [
            ("당사는 지주회사로 전환함.", "지주회사로 전환함", True),
            ("당사는 지주회사입니다.", "지주회사입니다", True),
            ("당사는 2018사업연도 중 지주회사 전환 및 지분법이익 매출 포함을 완료하였습니다.",
             "지주회사 전환 및 지분법이익 매출 포함", True),
            ("정정공시 지주회사 근거: 당사는 지주회사로 전환함.",
             "정정공시 지주회사 근거", True),
            ("당사의 최대주주는 지주회사입니다.", "지주회사입니다", False),
            ("당사는 상표권을 보유하고 있습니다.", "상표권", False),
            ("당사는 향후 지주회사 전환을 검토 중입니다.", "지주회사 전환", False),
            ("당사는 지주회사가 아닙니다.", "지주회사", False),
            ("당사는 자회사가 지주회사입니다.", "지주회사입니다", False),
            ("당사는 일반기업입니다. 최대주주는 지주회사입니다.", "지주회사입니다", False),
        ]
        for doc, quote, expected in cases:
            with self.subTest(doc=doc):
                self.assertEqual(holding_statement_supported(doc, quote), expected)


if __name__ == "__main__":
    unittest.main()
