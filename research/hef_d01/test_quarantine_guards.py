"""격리 원장·누출 검증 회귀 시험 (합성 입력)."""
import os
import subprocess
import sys
import tempfile
import unittest

import polars as pl

from quarantine_guards import accounting_keys, scope_windows

HERE = os.path.dirname(os.path.abspath(__file__))


def wide(rows):
    return pl.DataFrame([dict(stock_code=c, scope="CFS", fy_end_month="12", period_end="2020-12-31", report_type="사업보고서",
                              currency=cur, assets__cur_balance=a, liabilities__cur_balance=l, equity__cur_balance=e)
                         for c, cur, a, l, e in rows])


class TestAccounting(unittest.TestCase):
    def test_material_gap_rule(self):
        W = wide([("000001", "KRW", 10_000_000_000, 6_000_000_000, 4_000_000_000),      # 일치
                  ("000002", "KRW", 10_000_000_000, 6_000_000_000, 3_000_000_000),      # 차이 10억 > 0.1% → 격리
                  ("000003", "KRW", 10_000_000_000, 6_000_000_000, 3_999_500_000),      # 차이 50만원 ≤ 100만원 → 통과
                  ("000004", "KRW", 10_000_000_000_000, 6_000_000_000_000, 3_998_500_000_000),  # 15억, 0.015% → 통과
                  ("000005", "USD", 1000, 600, 399)])                                   # 비원화는 정확 일치만
        got = accounting_keys(W)
        self.assertEqual(sorted(zip(got["stock_code"], got["kind"])), [("000002", "KRW_MATERIAL"), ("000005", "NONKRW_EXACT")])


class TestScopeWindow(unittest.TestCase):
    def test_window_is_switch_through_one_year(self):
        periods = ["2018-12-31", "2019-03-31", "2019-12-31", "2020-03-31", "2020-12-31"]
        S = pl.DataFrame([dict(stock_code="000001", fy_end_month="12", period_end=p, report_type="r") for p in periods]
                         + [dict(stock_code="000002", fy_end_month="12", period_end=p, report_type="r") for p in periods])
        SW = pl.DataFrame([dict(stock_code="000001", fy_end_month="12", period_end="2019-03-31", report_type="r",
                                scope_selected="OFS", prev_scope="CFS")])
        got = scope_windows(S, SW).sort("period_end")
        # 2019-03-31 이상 2020-03-31 미만 → 2019-03-31, 2019-12-31 (2020-03-31 은 전년동기가 같은 범위)
        self.assertEqual(got["period_end"].to_list(), ["2019-03-31", "2019-12-31"])
        self.assertEqual(set(got["stock_code"]), {"000001"})


class TestEndToEnd(unittest.TestCase):
    def test_cli_and_antijoin(self):
        d = tempfile.mkdtemp()
        l1, l2, out = (os.path.join(d, x) for x in ("l1", "l2", "out"))
        os.makedirs(os.path.join(l1, "values")); os.makedirs(os.path.join(l2, "values"))
        base = dict(src_sha256="a" * 64, member="m.txt", col_index=9, stock_code="000009", corp_name="x", scope="CFS",
                    period_end="2020-12-31", report_type="사업보고서", statement="PL", item_code="ifrs-full_Revenue", role="cur_cum")
        pl.DataFrame([dict(base, line_no=2, flags="MAGNITUDE_SUSPECT"), dict(base, line_no=3, flags="")]).write_parquet(
            os.path.join(l1, "values", "a.parquet"))
        # 같은 보고서의 나머지 행(line_no=3)이 L2 에 남아 있다 → 보고서 단위 누출로 잡혀야 한다
        pl.DataFrame({"l1_refs": ["aaaaaaaaaaaaaaaa|m.txt|3|9"], "stock_code": ["000009"], "period_end": ["2020-12-31"],
                      "report_type": ["사업보고서"]}).write_parquet(os.path.join(l2, "values", "a.parquet"))
        W = wide([("000002", "KRW", 10_000_000_000, 6_000_000_000, 3_000_000_000)])
        W.write_parquet(os.path.join(l2, "l2_core_wide.parquet"))
        sel = dict(scope="CFS", fy_end_month="12", report_type="사업보고서", currency="KRW", metric="assets", role="cur_balance", value_int=1)
        SEL = pl.DataFrame([dict(sel, stock_code="000002", period_end="2020-12-31"),
                            dict(sel, stock_code="000003", period_end="2020-12-31")])
        SEL.write_parquet(os.path.join(l2, "core_selected.parquet"))
        SEL.write_parquet(os.path.join(l2, "core_long.parquet"))     # 단위 오류 탐색은 core_long(범위·통화별)을 읽는다
        pl.DataFrame({"stock_code": ["000003"], "fy_end_month": ["12"], "period_end": ["2020-12-31"], "report_type": ["사업보고서"],
                      "scope_selected": ["CFS"], "prev_scope": ["OFS"]}).write_parquet(os.path.join(l2, "scope_switches.parquet"))
        r = subprocess.run([sys.executable, os.path.join(HERE, "quarantine_guards.py"), l1, l2, out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        import json
        c = json.load(open(os.path.join(out, "leak_antijoin.json"), encoding="utf-8"))
        self.assertEqual((c["strict_rows"], c["strict_acct_antijoin_leak"], c["strict_scope_mixed_antijoin_leak"]), (0, 0, 0))
        self.assertEqual((c["magnitude_values_all_roles"], c["magnitude_values_present_in_l2"]), (1, 0))
        self.assertEqual((c["magnitude_reports"], c["magnitude_report_rows_present_in_l2_values"]), (1, 1))
        # L2 에서 그 보고서를 빼면 누출 0
        pl.DataFrame({"l1_refs": ["bbbbbbbbbbbbbbbb|m.txt|3|9"], "stock_code": ["000010"], "period_end": ["2020-12-31"],
                      "report_type": ["사업보고서"]}).write_parquet(os.path.join(l2, "values", "a.parquet"))
        r = subprocess.run([sys.executable, os.path.join(HERE, "quarantine_guards.py"), l1, l2, out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        c = json.load(open(os.path.join(out, "leak_antijoin.json"), encoding="utf-8"))
        self.assertEqual((c["magnitude_report_rows_present_in_l2_values"], c["magnitude_report_keys_present_in_core_selected"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
