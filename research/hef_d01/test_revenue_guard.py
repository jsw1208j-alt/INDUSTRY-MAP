"""Synthetic regressions for the Gate 5-A revenue definition guard."""
import os
import subprocess
import sys
import tempfile
import unittest

import polars as pl

from build_l2 import partition_composite_revenue, REVENUE_QUARANTINE_REASON

HERE = os.path.dirname(os.path.abspath(__file__))


def fixture():
    base = dict(stock_code="499790", scope="CFS", fy_end_month="12",
                period_end="2024-12-31", report_type="사업보고서", statement="PL",
                role="cur_cum", currency="KRW", corp_name="synthetic",
                market="코스닥시장상장법인", ind_code="00", industry_variant="general",
                file_year=2024, file_q=4, file_generated="2025-04-01",
                src_sha256="a" * 64, parser_version="fixture", flags="",
                member="source.txt", col_index=9)
    rows = [
        ("499790", "ifrs-full_Revenue", "매출액 및 지분법이익", 130, "PL"),
        ("487570", "ifrs-full_Revenue", "매출액 및 지분법손익", 220, "PL"),
        ("000001", "ifrs_Revenue", "매출액 및 지 분 법 손익", 90, "PL"),
        ("000002", "ifrs-full_Revenue", "Revenue and equity-method earnings", 80, "PL"),
        ("000003", "ifrs-full_Revenue", "매출액", 100, "PL"),
        ("000003", "ifrs-full_Revenue", "매출액 및 지분법손익", 110, "PL"),
        ("499790", "dart_OperatingIncomeLoss", "영업이익", 20, "PL"),
        ("000004", "dart_EquityMethodIncome", "지분법이익", 15, "PL"),
        ("000005", "ifrs-full_Revenue", "영업수익", 50, "PL"),
        ("000006", "ifrs-full_Revenue", "Revenue", 60, "PL"),
    ]
    return pl.DataFrame([dict(base, stock_code=c, item_code=tag, item_name=label,
                              value_int=v, statement=st, line_no=i+2)
                         for i, (c, tag, label, v, st) in enumerate(rows)])


class RevenueGuardTest(unittest.TestCase):
    def test_partition_conserves_and_keeps_source_coordinates(self):
        source = fixture()
        clean, q = partition_composite_revenue(source.lazy())
        clean, q = clean.collect(), q.collect()
        self.assertEqual(clean.height + q.height, source.height)
        self.assertEqual(q.height, 5)
        self.assertEqual(set(q["quarantine_reason"]), {REVENUE_QUARANTINE_REASON})
        self.assertEqual(set(q["line_no"]), {2, 3, 4, 5, 7})
        self.assertTrue(all(q["src_sha256"] == "a" * 64))
        self.assertEqual(clean.filter(pl.col("stock_code") == "000003")["value_int"].to_list(), [100])
        self.assertIn("dart_EquityMethodIncome", clean["item_code"].to_list())

    def test_full_l2_output(self):
        with tempfile.TemporaryDirectory() as d:
            l1, l2 = os.path.join(d, "l1"), os.path.join(d, "l2")
            os.makedirs(os.path.join(l1, "values"))
            fixture().write_parquet(os.path.join(l1, "values", "sample.parquet"))
            subprocess.run([sys.executable, os.path.join(HERE, "build_l2.py"), l1, l2],
                           check=True, capture_output=True)
            q = pl.read_parquet(os.path.join(l2, "revenue_composite", "sample.parquet"))
            values = pl.read_parquet(os.path.join(l2, "values", "sample.parquet"))
            core = pl.read_parquet(os.path.join(l2, "core_long.parquet"))
            self.assertEqual(q.height, 5)
            self.assertEqual(values.height, 5)
            rev = core.filter(pl.col("metric") == "revenue")
            self.assertEqual(dict(zip(rev["stock_code"], rev["value_int"])),
                             {"000003": 100, "000005": 50, "000006": 60})
            self.assertEqual(core.filter(pl.col("metric") == "op_income")["value_int"].to_list(), [20])
            self.assertEqual(pl.read_parquet(os.path.join(l2, "core_conflicts.parquet")).height, 0)


if __name__ == "__main__":
    unittest.main()
