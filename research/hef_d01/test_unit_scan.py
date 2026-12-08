"""인접 기간 단위 오류 검사 회귀 시험 (합성 입력). 값은 고치지 않고 보고서 단위로 격리한다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import polars as pl

import unit_scan

HERE = os.path.dirname(os.path.abspath(__file__))
PER = [("2020-03-31", "1분기보고서"), ("2020-06-30", "반기보고서"), ("2020-09-30", "3분기보고서"), ("2020-12-31", "사업보고서"),
       ("2021-03-31", "1분기보고서"), ("2021-06-30", "반기보고서"), ("2021-09-30", "3분기보고서"), ("2021-12-31", "사업보고서")]


def sel(code, metric, role, vals, periods=PER, scope="CFS", cur="KRW"):
    return [dict(stock_code=code, scope=scope, currency=cur, scope_selected=scope, period_end=pe, report_type=rt, metric=metric, role=role, value_int=v)
            for (pe, rt), v in zip(periods, vals) if v is not None]


def run(rows):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "core_long.parquet")
    pl.DataFrame(rows).write_parquet(p)
    return unit_scan.scan(p), d, p


def keys(rows):
    return sorted((r["stock_code"], r["period_end"]) for r in rows)


class TestScan(unittest.TestCase):
    def test_x1000_up_isolated_all_metrics(self):
        a = [100e6] * 8; a[3] = 100e9
        rows = sel("000001", "assets", "cur_balance", a) + sel("000001", "liabilities", "cur_balance", [x / 2 for x in a])
        (q, r), _, _ = run(rows)
        self.assertEqual(keys(q), [("000001", "2020-12-31")])
        self.assertEqual(r, [])

    def test_x1e6_down_isolated(self):
        a = [5e12] * 8; a[2] = 5e6
        (q, _), _, _ = run(sel("000002", "assets", "cur_balance", a))
        self.assertEqual(keys(q), [("000002", "2020-09-30")])

    def test_organic_growth_and_seasonality_not_flagged(self):
        a = [100e6 * 1.5 ** i for i in range(8)]                    # 분기 50% 성장
        rv = [10e9, 40e9, 12e9, 55e9, 11e9, 41e9, 13e9, 58e9]       # 계절성 약 5배
        (q, r), _, _ = run(sel("000003", "assets", "cur_balance", a) + sel("000003", "revenue", "cur_3m", rv))
        self.assertEqual((q, r), ([], []))

    def test_series_end_edge_assets_isolated(self):
        a = [100e6] * 7 + [100e9]
        (q, _), _, _ = run(sel("000004", "assets", "cur_balance", a))
        self.assertEqual(keys(q), [("000004", "2021-12-31")])

    def test_two_consecutive_bad_reports_both_caught(self):
        a = [100e6] * 8; a[3] = a[4] = 100e9
        (q, _), _, _ = run(sel("000005", "assets", "cur_balance", a))
        self.assertEqual(keys(q), [("000005", "2020-12-31"), ("000005", "2021-03-31")])

    def test_revenue_only_band_goes_to_review_not_quarantine(self):
        rv = [10e9] * 8; rv[3] = 10e12
        (q, r), _, _ = run(sel("000006", "assets", "cur_balance", [100e9] * 8) + sel("000006", "revenue", "cur_3m", rv))
        self.assertEqual(q, [])
        self.assertEqual([x["decision"] for x in r], ["REVIEW"])

    def test_nonband_strong_asset_spike_isolated_weak_is_review(self):
        a = [100e6] * 8; a[3] = 100e6 * 150                           # 150배: 10^3 대역 아님, 100배 이상 양쪽
        (q, _), _, _ = run(sel("000007", "assets", "cur_balance", a))
        self.assertEqual(keys(q), [("000007", "2020-12-31")])
        l = [100e6] * 8; l[3] = 100e6 * 40                            # 40배 부채만: 격리하지 않고 검토
        (q2, r2), _, _ = run(sel("000008", "liabilities", "cur_balance", l))
        self.assertEqual((q2, len(r2)), ([], 1))

    def test_unstable_or_sparse_neighbors_do_not_decide(self):
        a = [100e6, 5e9, 100e6, 100e12, 100e6, 5e9, 100e6, 5e9]     # 이웃끼리 이미 요동 → 판정 불가
        (q, _), _, _ = run(sel("000009", "assets", "cur_balance", a))
        self.assertNotIn(("000009", "2020-12-31"), keys(q))
        far = [("2015-12-31", "사업보고서"), ("2018-12-31", "사업보고서"), ("2021-12-31", "사업보고서")]   # 이웃이 3분기 밖
        (q3, r3), _, _ = run(sel("000010", "assets", "cur_balance", [1e6, 1e9, 1e6], far))
        self.assertEqual((q3, r3), ([], []))

    def test_values_are_never_modified(self):
        a = [100e6] * 8; a[3] = 100e9
        rows = sel("000011", "assets", "cur_balance", a)
        _, _, p = run(rows)
        back = pl.read_parquet(p).filter(pl.col("period_end") == "2020-12-31")["value_int"].to_list()
        self.assertEqual(back, [int(100e9)])


class TestScopeCurrencySeries(unittest.TestCase):
    def test_scope_switch_level_change_is_not_a_unit_error(self):
        # 연결(CFS)과 별도(OFS) 값 수준이 1000배 달라도 범위별 시리즈로 나누면 단위 오류가 아니다.
        cfs = [100e9] * 8
        ofs = [100e6] * 8
        rows = sel("000001", "assets", "cur_balance", cfs, scope="CFS") + sel("000001", "assets", "cur_balance", ofs, scope="OFS")
        (q, r), _, _ = run(rows)
        self.assertEqual((q, r), ([], []))

    def test_error_in_one_scope_is_scoped_to_that_scope_and_currency(self):
        a = [100e6] * 8; a[3] = 100e9
        rows = (sel("000001", "assets", "cur_balance", a, scope="CFS") + sel("000001", "assets", "cur_balance", [100e6] * 8, scope="OFS")
                + sel("000001", "assets", "cur_balance", [5e6] * 8, scope="CFS", cur="USD"))
        (q, r), _, _ = run(rows)
        self.assertEqual([(x["scope"], x["currency"], x["period_end"]) for x in q], [("CFS", "KRW", "2020-12-31")])

    def test_mixed_currency_series_do_not_neighbor_each_other(self):
        # 같은 범위에서 통화가 바뀌면(KRW→USD) 값 수준이 달라도 이웃으로 비교하지 않는다
        rows = sel("000001", "assets", "cur_balance", [100e9] * 4 + [None] * 4, cur="KRW") + sel("000001", "assets", "cur_balance", [None] * 4 + [100e6] * 4, cur="USD")
        (q, r), _, _ = run(rows)
        self.assertEqual((q, r), ([], []))


class TestGuardsIntegration(unittest.TestCase):
    def test_strict_excludes_unit_scan_report_and_antijoin_zero(self):
        d = tempfile.mkdtemp()
        l1, l2, out = (os.path.join(d, x) for x in ("l1", "l2", "out"))
        os.makedirs(os.path.join(l1, "values")); os.makedirs(os.path.join(l2, "values"))
        pl.DataFrame({"src_sha256": ["a" * 64], "member": ["m"], "col_index": [1], "line_no": [1], "flags": [""], "stock_code": ["000001"],
                      "corp_name": ["x"], "scope": ["CFS"], "period_end": ["2020-12-31"], "report_type": ["사업보고서"], "statement": ["BS"],
                      "item_code": ["i"], "role": ["cur_balance"]}).write_parquet(os.path.join(l1, "values", "a.parquet"))
        pl.DataFrame({"l1_refs": ["x"], "stock_code": ["000001"], "period_end": ["2020-12-31"], "report_type": ["사업보고서"]}).write_parquet(os.path.join(l2, "values", "a.parquet"))
        pl.DataFrame({"stock_code": ["000001"], "scope": ["CFS"], "fy_end_month": ["12"], "period_end": ["2020-12-31"], "report_type": ["사업보고서"],
                      "currency": ["KRW"], "assets__cur_balance": [1], "liabilities__cur_balance": [1], "equity__cur_balance": [0]}).write_parquet(os.path.join(l2, "l2_core_wide.parquet"))
        a = [100e6] * 8; a[3] = 100e9
        rows = [dict(r, scope="CFS", fy_end_month="12", currency="KRW") for r in sel("000001", "assets", "cur_balance", a)]
        pl.DataFrame(rows).write_parquet(os.path.join(l2, "core_long.parquet"))
        pl.DataFrame(rows).write_parquet(os.path.join(l2, "core_selected.parquet"))
        pl.DataFrame({"stock_code": [], "fy_end_month": [], "period_end": [], "report_type": [], "scope_selected": [], "prev_scope": []},
                     schema={k: pl.String for k in ("stock_code", "fy_end_month", "period_end", "report_type", "scope_selected", "prev_scope")}).write_parquet(os.path.join(l2, "scope_switches.parquet"))
        r = subprocess.run([sys.executable, os.path.join(HERE, "quarantine_guards.py"), l1, l2, out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        c = json.load(open(os.path.join(out, "leak_antijoin.json"), encoding="utf-8"))
        self.assertEqual((c["unit_scan_quarantine_reports"], c["strict_rows_removed_unit_scan"], c["strict_unit_scan_antijoin_leak"]), (1, 1, 0))
        self.assertEqual(c["strict_rows"], 7)
        fl = pl.read_parquet(os.path.join(out, "core_strict_flags.parquet"))
        self.assertEqual(fl.filter(pl.col("unit_quarantined"))["period_end"].to_list(), ["2020-12-31"])


if __name__ == "__main__":
    unittest.main()
