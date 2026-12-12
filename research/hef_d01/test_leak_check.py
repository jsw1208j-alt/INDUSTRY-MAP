"""누수 검사 시험 — 검사가 누수를 실제로 잡는지(음성·양성 대조)와 정의가 맞는지."""
import os
import shutil
import tempfile
import unittest

import duckdb

import final_sample_leak_check as L
import test_store


class TestLeakCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_store.TestStore.setUpClass()
        cls.ts = test_store.TestStore
        cls.t = "2020-05-01"
        cls.krx_acct = cls.ts.make_store("krx_acct.duckdb", acct=True, mixed=False, krx=cls.ts.krx)

    @classmethod
    def tearDownClass(cls):
        test_store.TestStore.tearDownClass()

    def test_clean_store_has_no_leaks(self):
        r = L.run_check(self.ts.store_krx, [self.t, "2020-07-01"], self.t)
        self.assertEqual(r["total_leaks"], 0, r["asof"])
        self.assertGreater(r["asof"][self.t]["pit_rows"], 0)

    def test_every_definition_and_item_present(self):
        names = {k for k, _, _ in L.PIT_ITEMS + L.QC_ITEMS}
        self.assertTrue({"leak_source_currency_inherited", "leak_pit_flag_active", "leak_holding_revenue_known_asof"} <= names)
        self.assertTrue({"leak_sample_selection_diff", "leak_currency_basis_global"} <= set(L.DEFINITIONS))
        self.assertTrue(all(L.DEFINITIONS[k] for k in L.DEFINITIONS))

    def test_positive_controls_detect_each_pit_item(self):
        r = L.run_check(self.ts.store_krx, [self.t], self.t)
        pc = r["positive_controls"]
        for k in ("leak_future_available_at", "leak_future_rcept_date", "leak_status_not_ok", "leak_u_grade", "leak_not_pit_eligible",
                  "leak_source_currency_inherited", "leak_not_listed_asof", "leak_sample_selection_diff"):
            self.assertIsInstance(pc[k], int, f"{k}: {pc[k]}")
            self.assertGreater(pc[k], 0, k)

    def test_positive_control_for_qc_ledger_items_when_ledger_present(self):
        r = L.run_check(self.krx_acct, [self.t], self.t)
        self.assertGreater(r["positive_controls"]["leak_qc_accounting"], 0)
        self.assertEqual(r["asof"][self.t]["leak_qc_accounting"], 0)

    def test_pit_sample_ignores_ex_post_ledger_but_qc_sample_applies_it(self):
        r = L.run_check(self.krx_acct, [self.t], self.t)["asof"][self.t]
        self.assertGreater(r["info_future_informed_exclusions"], 0)     # PIT 표본에는 남고 QC 표본에서만 빠지는 행
        self.assertEqual(r["qc_rows"], 0)

    def test_sabotaged_macro_is_caught(self):
        d = tempfile.mkdtemp()
        try:
            bad = os.path.join(d, "bad.duckdb")
            shutil.copy(self.ts.store_krx, bad)
            c = duckdb.connect(bad)
            body = c.execute("SELECT macro_definition FROM duckdb_functions() WHERE function_name='value_asof'").fetchone()[0]
            self.assertIn("(available_at < t)", body)
            c.execute("CREATE OR REPLACE MACRO value_asof(t) AS TABLE " + body.replace("(available_at < t)", "(true)").replace("pit_eligible AND", "true AND"))
            c.close()
            early = "2019-05-01"      # 이 시점 이후에 공시된 값이 저장소에 있어야 미래 누수가 보인다
            r = L.run_check(bad, [early], early)
            self.assertGreater(r["total_leaks"], 0)
            a = r["asof"][early]
            self.assertGreater(a["leak_future_available_at"], 0)
            self.assertGreater(a["leak_sample_selection_diff"], 0)
        finally:
            shutil.rmtree(d)

    def test_selection_diff(self):
        a = [(1,), (2,)]
        self.assertEqual(L.selection_diff(a, list(a)), 0)
        self.assertEqual(L.selection_diff(a, a + [(3,)]), 1)
        self.assertEqual(L.selection_diff(a, [(2,), (9,)]), 2)

    def test_IA_004_04_selection_diff_detects_duplicate_rows(self):
        # IA-004-04 독립감사 반례: 중복 행이 생겨도 set 비교는 0을 반환했으나 다중집합 비교는 1을 반환해야 한다.
        self.assertEqual(L.selection_diff([("기업A",)], [("기업A",), ("기업A",)]), 1)
        self.assertEqual(L.selection_diff([("기업A",), ("기업A",)], [("기업A",), ("기업A",)]), 0)

    def test_IA_004_05_skipped_controls_fail_passed_check(self):
        # IA-004-05 독립감사 반례: controls_skipped가 1건 이상이면 누수 0건이어도 통과(False)할 수 없다.
        self.assertTrue(L.passed({"total_leaks": 0, "controls_undetected": [], "controls_skipped": []}))
        self.assertFalse(L.passed({"total_leaks": 0, "controls_undetected": [], "controls_skipped": ["leak_pit_flag_active"]}))
        self.assertFalse(L.passed({"total_leaks": 0, "controls_undetected": ["leak_u_grade"], "controls_skipped": []}))
        self.assertFalse(L.passed({"total_leaks": 1, "controls_undetected": [], "controls_skipped": []}))


if __name__ == "__main__":
    unittest.main()
