"""build_l2 회귀 시험: 식별 불가 격리, 별칭, 충돌 격리, 비-PIT 표시, 연결·별도 비합산."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import polars as pl

HERE = os.path.dirname(os.path.abspath(__file__))


def row(**kw):
    base = {"stock_code": "000001", "scope": "CFS", "fy_end_month": "12", "period_end": "2017-12-31",
            "report_type": "사업보고서", "statement": "PL", "item_code": "ifrs_Revenue", "item_name": "매출액", "role": "cur_cum",
            "value_int": 100, "currency": "KRW", "corp_name": "가", "market": "코스닥", "ind_code": "1",
            "industry_variant": "일반", "file_year": 2017, "file_q": 4, "file_generated": "20241115030423",
            "src_sha256": "x" * 64, "flags": "", "member": "m.txt", "line_no": 2, "col_index": 12,
            "parser_version": "hef-d01-bulk-0.2.0"}
    base.update(kw)
    return base


class TestL2(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "l1", "values"))

    def tearDown(self):
        shutil.rmtree(self.d)

    def build(self, rows):
        pl.DataFrame(rows, schema_overrides={"value_int": pl.Int64}).write_parquet(os.path.join(self.d, "l1", "values", "a.parquet"))
        out = os.path.join(self.d, "l2")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_l2.py"), os.path.join(self.d, "l1"), out],
                       check=True, capture_output=True)
        return out

    def test_identity_null_code_quarantined(self):
        out = self.build([row(), row(stock_code="null", corp_name="나"), row(stock_code="null", corp_name="다", value_int=5)])
        v = pl.read_parquet(os.path.join(out, "values", "a.parquet"))
        self.assertEqual(v["stock_code"].to_list(), ["000001"])
        u = pl.read_parquet(os.path.join(out, "identity_unresolved", "a.parquet"))
        self.assertEqual(u.height, 2)

    def test_alias_and_flags(self):
        out = self.build([row()])
        v = pl.read_parquet(os.path.join(out, "values", "a.parquet"))
        self.assertEqual(v["item_std"][0], "ifrs-full_Revenue")
        self.assertEqual(v["item_code"][0], "ifrs_Revenue")  # 원래 코드 보존
        self.assertFalse(v["pit_eligible"][0])
        self.assertEqual(v["source"][0], "bulk_latest")
        w = pl.read_parquet(os.path.join(out, "l2_core_wide.parquet"))
        self.assertEqual(w["revenue__cur_cum"][0], 100)

    def test_conflict_quarantined(self):
        out = self.build([row(), row(value_int=101, corp_name="가")])
        self.assertFalse(os.path.exists(os.path.join(out, "values", "a.parquet")) and
                         pl.read_parquet(os.path.join(out, "values", "a.parquet")).height > 0)
        c = pl.read_parquet(os.path.join(out, "conflicts", "a.parquet"))
        self.assertEqual(c.height, 1)

    def test_scopes_not_summed(self):
        out = self.build([row(), row(scope="OFS", value_int=40)])
        w = pl.read_parquet(os.path.join(out, "l2_core_wide.parquet")).sort("scope")
        self.assertEqual(w["revenue__cur_cum"].to_list(), [100, 40])

    def test_traceability_and_selection(self):
        out = self.build([row(), row(scope="OFS", value_int=40, line_no=3), row(item_code="ifrs-full_Revenue", line_no=4)])
        c = pl.read_parquet(os.path.join(out, "core_long.parquet")).sort("scope")
        self.assertEqual(c["value_int"].to_list(), [100, 40])  # ifrs_ 와 ifrs-full_ 같은 값 → 합침, 근거 둘 다
        self.assertIn("|m.txt|2|12", c["l1_refs"][0])
        self.assertIn("|m.txt|4|12", c["l1_refs"][0])
        s = pl.read_parquet(os.path.join(out, "core_selected.parquet"))
        self.assertEqual(s["scope_selected"].unique().to_list(), ["CFS"])
        self.assertEqual(s["scope_reason"][0], "RULE_CFS_FIRST:CFS_AVAILABLE")

    def test_alias_conflict_quarantined_not_first(self):
        out = self.build([row(), row(item_code="ifrs-full_Revenue", value_int=999, line_no=4)])
        cc = pl.read_parquet(os.path.join(out, "core_conflicts.parquet"))
        self.assertEqual(cc.height, 1)
        self.assertEqual(pl.read_parquet(os.path.join(out, "core_long.parquet")).height, 0)

    def test_magnitude_excluded(self):
        # 기준 초과 행이 있는 보고서는 나머지 행도 함께 격리된다 (같은 보고서 전체가 100만 배 부풀려져 있다)
        out = self.build([row(), row(item_code="ifrs_CostOfSales", value_int=3 * 10**15, flags="MAGNITUDE_SUSPECT")])
        v = pl.read_parquet(os.path.join(out, "values", "a.parquet"))
        self.assertEqual(v.height, 0)
        q = pl.read_parquet(os.path.join(out, "magnitude_report", "a.parquet"))
        self.assertEqual((q.height, q["quarantine_reason"][0], q["item_code"][0]), (1, "MAGNITUDE_REPORT_UNIT_SUSPECT", "ifrs_Revenue"))

    def test_magnitude_only_affects_same_report(self):
        # 같은 회사라도 다른 기간·다른 보고서종류, 다른 회사는 그대로 둔다
        out = self.build([row(), row(item_code="ifrs_CostOfSales", value_int=3 * 10**15, flags="MAGNITUDE_SUSPECT"),
                          row(period_end="2016-12-31"), row(report_type="반기보고서"), row(stock_code="000002", corp_name="나")])
        v = pl.read_parquet(os.path.join(out, "values", "a.parquet"))
        self.assertEqual(sorted(zip(v["stock_code"].to_list(), v["period_end"].to_list(), v["report_type"].to_list())),
                         [("000001", "2016-12-31", "사업보고서"), ("000001", "2017-12-31", "반기보고서"),
                          ("000002", "2017-12-31", "사업보고서")])


if __name__ == "__main__":
    unittest.main()
