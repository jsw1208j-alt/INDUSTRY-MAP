import unittest

from parse_bulk import parse_member, parse_member_name, parse_number


class TestNumbers(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(parse_number("28,752,831,462"), (28752831462, "OK"))
        self.assertEqual(parse_number("-1,234"), (-1234, "OK"))
        self.assertEqual(parse_number("(1,234)"), (-1234, "OK"))

    def test_missing_is_not_zero(self):
        self.assertEqual(parse_number(""), (None, "EMPTY"))
        self.assertEqual(parse_number("  "), (None, "EMPTY"))
        self.assertEqual(parse_number("-"), (None, "DASH"))
        self.assertEqual(parse_number("abc")[1], "NOT_NUMERIC")


class TestMember(unittest.TestCase):
    def test_member_name(self):
        m = parse_member_name("2026_3분기보고서_05_자본변동표_은행_연결_20261205.txt")
        self.assertEqual(m["member_scope"], "CFS")
        self.assertEqual(m["industry_variant"], "은행")
        m = parse_member_name("2022_1분기보고서_01_재무상태표_20230718.txt")
        self.assertEqual((m["member_scope"], m["industry_variant"]), ("OFS", "일반"))

    def _raw(self, kind):
        h = "재무제표종류\t종목코드\t회사명\t시장구분\t업종\t업종명\t결산월\t결산기준일\t보고서종류\t통화\t항목코드\t항목명\t당기\t\t전기\t"
        r = f"{kind}\t[060310]\t3S\t코스닥\t262\t전자\t03\t2022-06-30\t1분기보고서\tKRW\tifrs-full_CurrentAssets\t   유동자산\t1,000\t\t\t"
        return (h + "\n" + r + "\n").encode("cp949")

    def test_parse_row_and_empty(self):
        meta = {"member_scope": "OFS", "industry_variant": "일반"}
        res = parse_member(self._raw("재무상태표-별도재무제표"), meta)
        self.assertEqual(len(res.rows), 1)  # 빈 '전기'는 행 없음
        row = res.rows[0]
        self.assertEqual((row["stock_code"], row["value"], row["item_name"]), ("060310", 1000.0, "유동자산"))
        self.assertEqual(row["scope_status"], "OK")

    def test_scope_conflict(self):
        meta = {"member_scope": "CFS", "industry_variant": "일반"}
        res = parse_member(self._raw("재무상태표-별도재무제표"), meta)
        self.assertEqual(res.rows[0]["scope_status"], "SCOPE_CONFLICT")


if __name__ == "__main__":
    unittest.main()
