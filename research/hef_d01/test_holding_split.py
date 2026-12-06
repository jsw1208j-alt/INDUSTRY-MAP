"""지주회사 분리 목록 회귀 시험 (합성 입력)."""
import os
import tempfile
import unittest

import polars as pl

from holding_split import build


def row(code, ind, item_code="ifrs-full_Revenue", name="매출액", period="2024-12-31"):
    return dict(stock_code=code, corp_name=f"c{code}", ind_code=ind, statement="PL", item_code=item_code,
                item_name=name, period_end=period, value_int=1)


class TestHolding(unittest.TestCase):
    def run_build(self, rows):
        d = tempfile.mkdtemp()
        pl.DataFrame(rows).write_parquet(os.path.join(d, "a.parquet"))
        return build(os.path.join(d, "*.parquet"))

    def test_evidence_split(self):
        df = self.run_build([
            row("000001", "715"),                                   # E1 만
            row("000002", "649", name="매출액 및 지분법손익"),        # E2 만
            row("000003", "715", name="매출 및 지 분 법 손익"),       # 둘 다
            row("000004", "649"),                                   # 일반 기업
            row("000005", "649", item_code="dart_EquityMethodIncome", name="지분법이익"),  # 매출 태그 아님 → 제외
            row("00000A", "715", period="2020-12-31"),
            row("null", "715"),                                     # 형식 불량 코드 → 제외
        ])
        got = {r["stock_code"]: (r["e1_ind715"], r["e2_revenue_equity_method"]) for r in df.iter_rows(named=True)}
        self.assertEqual(got, {"000001": (True, False), "000002": (False, True), "000003": (True, True),
                               "00000A": (True, False)})
        self.assertEqual(set(df["entity_class"]), {"HOLDING"})

    def test_A04_known_from_is_after_first_evidence(self):
        df = self.run_build([row("000001", "715", period="2022-12-31"), row("000001", "715", period="2016-12-31")])
        self.assertEqual(df["holding_from_period"][0], "2016-12-31")
        self.assertEqual(df["holding_known_from"][0], "2017-04-30")  # 2016-12-31 + 120일

    def test_period_range_kept_across_files(self):
        d = tempfile.mkdtemp()
        pl.DataFrame([row("000001", "715", period="2016-12-31")]).write_parquet(os.path.join(d, "a.parquet"))
        pl.DataFrame([row("000001", "715", period="2024-12-31")]).write_parquet(os.path.join(d, "b.parquet"))
        df = build(os.path.join(d, "*.parquet"))
        self.assertEqual((df["e1_from"][0], df["e1_to"][0]), ("2016-12-31", "2024-12-31"))


if __name__ == "__main__":
    unittest.main()
