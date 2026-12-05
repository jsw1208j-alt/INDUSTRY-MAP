"""build_store 회귀 시험 — 감사 G4-A01(통화), A02(조회 키), 종목코드 단독 병합 방지, SCE 문맥 분리, A03 원본 판정."""
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import duckdb
import polars as pl

HERE = os.path.dirname(os.path.abspath(__file__))


def w(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


class TestStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = cls.d = tempfile.mkdtemp()
        m1, g3, g4, l2 = (os.path.join(d, x) for x in ("m1", "g3", "g4", "l2"))
        w(os.path.join(m1, "company_info.json"), {
            "aco": {"corp_code": "00000001", "stock_code": "000001", "acc_mt": "12"},
            "uco": {"corp_code": "00000002", "stock_code": "000002", "acc_mt": "12"}})
        w(os.path.join(m1, "filings_periodic.json"), {
            "aco": [["20190401000001", "20190401", "사업보고서 (2018.12)"],
                    ["20200416000002", "20200416", "[기재정정]사업보고서 (2018.12)"]],
            "uco": [["20190402000009", "20190402", "[첨부추가]사업보고서 (2018.12)"],
                    ["20190402000010", "20190402", "사업보고서 (2019.12)"]]})
        os.makedirs(os.path.join(m1, "fshist"))
        with gzip.open(os.path.join(m1, "fshist", "aco.json.gz"), "wt") as f:
            json.dump({"2018_11011": {"rcept_no": "20200416000002", "fs": "CFS", "cur": "KRW",
                                      "std": {"CIS|ifrs-full_ProfitLoss": [100, None, None],
                                              "SCE|ifrs-full_ProfitLoss": [70, None, None]}}}, f)
        with gzip.open(os.path.join(m1, "fshist", "uco.json.gz"), "wt") as f:
            json.dump({"2018_11011": {"rcept_no": "20190402000009", "fs": "CFS", "cur": "USD",
                                      "std": {"BS|ifrs-full_Assets": [5, None, None]}}}, f)
        w(os.path.join(m1, "xbrl_restored.json"), {"aco|201812": {"rcept_no": "20190401000001", "facts": {"CFS": {"op_q": 9}}}})
        os.makedirs(g3)
        pl.DataFrame({"stock_code": ["000001", "000002", "000003"], "corp_code": ["00000001", "00000002", "00000099"],
                      "corp_name": ["가", "나", "다"], "bulk_latest_name": ["가", "나", "다"],
                      "bulk_last_seen": ["2018-12-31"] * 3}).write_csv(os.path.join(g3, "corp_code_links.csv"))
        os.makedirs(g4)
        pl.DataFrame({"stock_code": ["000001", "000002", "000003"], "corp_code": ["00000001", "00000002", "00000099"],
                      "grade": ["VERIFIED_CURRENT_LINK", "VERIFIED_CURRENT_LINK", "CONFLICT"], "types": ["", "", "x"]}
                     ).write_csv(os.path.join(g4, "identity_grades.csv"))
        w(os.path.join(d, "fv.json"), {"cos": {"aco": [{"key": "dart|연결|KRW", "p": "4Q18", "x": {"rev": 1.0},
                                                         "available_at": "2026-11-28", "revision_id": "r"}]}})
        os.makedirs(os.path.join(l2, "values"))
        os.makedirs(os.path.join(l2, "identity_unresolved"))
        os.makedirs(os.path.join(l2, "revenue_composite"))
        pl.DataFrame({"stock_code": ["000003"], "item_name": ["매출액 및 지분법손익"],
                      "quarantine_reason": ["REVENUE_EQUITY_METHOD_COMPOSITE"]}).write_parquet(
            os.path.join(l2, "revenue_composite", "a.parquet"))
        base = {"fy_end_month": "12", "period_end": "2018-12-31", "report_type": "사업보고서", "statement": "PL",
                "item_code": "ifrs-full_ProfitLoss", "item_std": "ifrs-full_ProfitLoss", "role": "cur_cum", "currency": "KRW",
                "scope": "CFS", "file_year": 2018, "file_q": 4, "rcept_no": "UNCONFIRMED", "pit_eligible": False,
                "use_restriction": "BULK_LATEST_NON_PIT", "value_version": "v", "src_sha256": "s", "l1_refs": "r",
                "parser_version": "p", "l2_version": "hef-d01-l2-0.2.1"}
        pl.DataFrame([dict(base, stock_code="000001", value_int=100), dict(base, stock_code="000003", value_int=555)],
                     schema_overrides={"value_int": pl.Int64}).write_parquet(os.path.join(l2, "values", "a.parquet"))
        pl.DataFrame({"x": [1]}).write_parquet(os.path.join(l2, "identity_unresolved", "a.parquet"))
        for n in ("core_conflicts", "scope_switches"):
            pl.DataFrame({"x": [1]}).write_parquet(os.path.join(l2, n + ".parquet"))
        cls.store = os.path.join(d, "s.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), cls.store, l2, m1, g3, g4,
                        os.path.join(d, "fv.json")], check=True, capture_output=True)
        cls.con = duckdb.connect(cls.store, read_only=True)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        shutil.rmtree(cls.d)

    def q(self, sql):
        return self.con.execute(sql).fetchall()

    def test_A01_currency_from_source(self):
        self.assertEqual(self.q("select currency, unit from fact_version where corp_key='00000002'"), [("USD", "USD_base_unit")])

    def test_A03_no_original_in_history_is_U(self):
        self.assertEqual(self.q("select grade, grade_reason, pit_eligible from fact_version where corp_key='00000002'"),
                         [("U", "NO_ORIGINAL_IN_HISTORY", False)])

    def test_sce_separate_context(self):
        r = self.q("select value_kind, value from fact_version where corp_key='00000001' and source='api_latest' order by value")
        self.assertEqual(r, [("sce_cur", 70), ("cur_cum", 100)])

    def test_unverified_code_not_merged(self):
        r = self.q("select corp_key from bulk_latest order by corp_key")
        self.assertEqual([x[0] for x in r], ["00000001", "UNRESOLVED:000003"])

    def test_A02_latest_view_key_and_agreement(self):
        r = self.q("select corp_key, currency, unit, status, sources from latest_view where corp_key='00000001' and value_kind='cur_cum'")
        self.assertEqual(r, [("00000001", "KRW", "KRW_base_unit", "OK", ["api_latest", "bulk_latest"])])

    def test_asof_original_then_amendment(self):
        before = self.q("select value, grades from value_asof('2019-05-01') where corp_key='00000001' and item_std='dart_OperatingIncomeLoss'")
        self.assertEqual(before, [(9, ["A1"])])
        after = self.q("select value, grades from value_asof('2020-05-01') where corp_key='00000001' and item_std='ifrs-full_ProfitLoss' and value_kind='cur_cum'")
        self.assertEqual(after, [(100, ["B"])])

    def test_revenue_quarantine_auditable(self):
        self.assertEqual(self.q("select stock_code, quarantine_reason from q_revenue_composite"),
                         [("000003", "REVENUE_EQUITY_METHOD_COMPOSITE")])
        self.assertEqual(self.q("select count(*) from bulk_latest where item_std='ifrs-full_Revenue'"), [(0,)])

    def test_store_rejects_missing_quarantine(self):
        l2 = os.path.join(self.d, "l2")
        q = os.path.join(l2, "revenue_composite")
        os.rename(q, q + ".hold")
        try:
            target = os.path.join(self.d, "unsafe.duckdb")
            r = subprocess.run([sys.executable, os.path.join(HERE, "build_store.py"), target, l2, "b", "c", "d", "e"],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Revenue quarantine partitions", r.stderr)
            self.assertFalse(os.path.exists(target))
        finally:
            os.rename(q + ".hold", q)

    def test_store_not_overwritten(self):
        r = subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), self.store, "a", "b", "c", "d", "e"],
                           capture_output=True)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
