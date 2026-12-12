"""CLOSEOUT-002 종료 시험 — 미래 원천을 더해도 과거 시점 적격 표본이 바뀌지 않는다 (반례 시험).

  1. 미래 지주사 분류 추가 → 과거 시점 표본 변경 0
  2. 미래 미확인 태그 정정 공시 추가 → 과거 시점 표본 변경 0
  3. 미래 두 번째 원공시 추가 → 과거 시점 표본 변경 0
  4. 원천 절단 재생성(prefix_invariance) = 전체 저장소 시점 조회, 그리고 미래 이력을 쓰도록 망가뜨린 코드는 같은 시험이 잡아낸다(양성 대조)
"""
import argparse
import csv
from datetime import date
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import duckdb

import prefix_invariance as P
import test_store

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = "corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at, value, status, list_sort(grades), list_sort(rcepts)"


class TestPrefixInvariance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_store.TestStore.setUpClass()
        cls.ts = test_store.TestStore
        cls.d = tempfile.mkdtemp()
        cls.l2, cls.m1, cls.g3, cls.g4, cls.fv, cls.hold = cls.ts.args
        cls.guards = os.path.join(cls.ts.d, "guards_s.duckdb")
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        test_store.TestStore.tearDownClass()
        shutil.rmtree(cls.d)

    def test_truncation_requires_a_dated_receipt_before_cutoff(self):
        cutoff = date(2020, 1, 2)
        for receipt in (None, "", "201901", "20191301000001", "20200102000001"):
            with self.subTest(receipt=receipt):
                self.assertFalse(P._visible_receipt(receipt, {}, cutoff))
        receipt = "20200101000001"
        self.assertFalse(P._visible_receipt(receipt, {receipt: "20190101"}, cutoff))
        self.assertTrue(P._visible_receipt(receipt, {}, cutoff))

    # ---- 변형 원천으로 저장소를 만든다
    @classmethod
    def variant(cls, extra_filings=(), holding_rows=None, code=HERE):
        cls.n += 1
        v = os.path.join(cls.d, f"v{cls.n}")
        m1 = os.path.join(v, "m1")
        shutil.copytree(cls.m1, m1)
        with open(os.path.join(m1, "filings_periodic.json"), encoding="utf-8") as fh:
            fp = json.load(fh)
        for slug, row in extra_filings:
            fp.setdefault(slug, []).append(row)
        with open(os.path.join(m1, "filings_periodic.json"), "w", encoding="utf-8") as fh:
            json.dump(fp, fh, ensure_ascii=False)
        hold = os.path.join(v, "holding.csv")
        rows = holding_rows if holding_rows is not None else list(csv.DictReader(open(cls.hold, encoding="utf-8")))
        fieldnames = list(rows[0].keys()) if rows else ["stock_code", "holding_from_period", "holding_known_from"]
        with open(hold, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
        store = os.path.join(v, "store.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(code, "build_store.py"), store, cls.l2, m1, cls.g3, cls.g4, cls.fv, hold,
                        cls.guards], check=True, capture_output=True)
        return store, m1, hold

    @staticmethod
    def sample(store, t, macro="strict_value_asof"):
        c = duckdb.connect(store, read_only=True)
        try:
            return sorted(map(str, c.execute(f"SELECT {COLS} FROM {macro}('{t}')").fetchall()))
        finally:
            c.close()

    def assert_same_past(self, a, b, ts, macros=("value_asof", "strict_value_asof")):
        for t in ts:
            for m in macros:
                self.assertEqual(self.sample(a, t, m), self.sample(b, t, m), f"{m} @ {t}")

    # ---- 1. 미래 지주사 분류
    def test_future_holding_classification_does_not_change_past(self):
        base, _, _ = self.variant(holding_rows=[])
        # 근거 기간 2018-12 (보고서 접수 2019-04-01) 인 지주사 분류를 더한다 → 2019-04-01 까지의 시점 표본은 같아야 한다
        plus, _, _ = self.variant(holding_rows=[{"stock_code": "000004", "holding_from_period": "2018-12-31", "holding_known_from": "2019-04-30"}])
        self.assert_same_past(base, plus, ("2018-06-01", "2019-03-01", "2019-04-01"))
        # 알려진 뒤에는 근거 기간 이후 매출만 빠지고 그 이전(2017) 매출은 남는다
        rev = lambda s: [r for r in self.sample(s, "2019-06-01") if "ifrs-full_Revenue" in r and "00000004" in r]
        self.assertEqual(len(rev(base)), 2)
        self.assertEqual(len(rev(plus)), 1)
        self.assertIn("2017-12-31", rev(plus)[0])

    # ---- 2. 미래 미확인 태그 정정
    def test_future_unknown_tag_amendment_does_not_change_past(self):
        base, _, _ = self.variant()
        plus, _, _ = self.variant(extra_filings=[("hco", ["20200101000009", "20200101", "[미확인태그]사업보고서 (2017.12)"])])
        self.assert_same_past(base, plus, ("2018-06-01", "2019-06-01", "2020-01-01"))
        # 공시 뒤에는 그 기간 값이 시점별로 막힌다(BLOCKED) → strict 표본에서 빠진다
        after = [r for r in self.sample(plus, "2020-02-01") if "00000004" in r and "2017-12-31" in r]
        self.assertEqual(after, [])
        # 사후 QC 원장에는 기록된다
        c = duckdb.connect(plus, read_only=True)
        self.assertEqual(c.execute("SELECT reason FROM q_version_expost").fetchall(), [("UNKNOWN_AMEND_TAG",)])
        self.assertEqual(c.execute("SELECT count(*) FROM qc_strict_value_asof('2019-06-01') WHERE corp_key='00000004' AND period_end='2017-12-31'").fetchone()[0], 0)
        c.close()

    # ---- 3. 미래 두 번째 원공시
    def test_future_second_original_does_not_change_past(self):
        base, _, _ = self.variant()
        plus, _, _ = self.variant(extra_filings=[("hco", ["20200102000009", "20200102", "사업보고서 (2017.12)"])])
        self.assert_same_past(base, plus, ("2018-06-01", "2019-06-01", "2020-01-02"))

    # ---- 4. 원천 절단 재생성
    def _e2e(self, store, m1, hold, code, ts):
        ns = argparse.Namespace(l2=self.l2, m1=m1, g3=self.g3, g4=self.g4, fv=self.fv, hold=hold, guards=self.guards, krx=None)
        return P.run(code, store, os.path.join(self.d, f"work{self.n}"), ts, ns)

    def test_e2e_truncated_rebuild_equals_full_store(self):
        fut = [("hco", ["20200101000009", "20200101", "[미확인태그]사업보고서 (2017.12)"]),
               ("hco", ["20200301000009", "20200301", "[기재정정]사업보고서 (2018.12)"])]
        # IA-004-01: 근거 기간(2018-12-31)에 정정이 추가되므로 근거 공시 판본(20190401000100)을 명시 고정해 시점 불변성 검증
        pinned = [{"stock_code": "000004", "holding_from_period": "2018-12-31", "holding_known_from": "2019-04-30",
                   "evidence_rcept_no": "20190401000100"}]
        store, m1, hold = self.variant(extra_filings=fut, holding_rows=pinned)
        r = self._e2e(store, m1, hold, HERE, ["2018-06-01", "2019-04-01", "2019-06-01", "2020-01-02", "2021-06-01"])
        self.assertEqual(r["total_diff_rows"], 0, json.dumps({t: v["queries"] for t, v in r["asof"].items()}, ensure_ascii=False)[:2000])
        self.assertEqual(r["controls_undetected"], [])
        self.assertTrue(all(v["positive_control_diff"] == 1 for v in r["asof"].values() if isinstance(v["positive_control_diff"], int)))

    def test_e2e_catches_full_history_grading(self):
        """양성 대조: 판본 판정을 전체 이력으로 되돌린 코드(수정 전 결함)는 원천 절단 시험에서 차이가 난다."""
        bad = os.path.join(self.d, "badcode")
        shutil.copytree(HERE, bad, ignore=shutil.ignore_patterns("__pycache__", "out", "*.duckdb"))
        p = os.path.join(bad, "versioning.py")
        s = open(p, encoding="utf-8").read()
        old = 'g = _grade(rcept_no, [f for f in pf if f["date"] <= cut])'
        self.assertIn(old, s)
        s = s.replace(old, "g = _grade(rcept_no, pf)")
        open(p, "w", encoding="utf-8").write(s)
        fut = [("hco", ["20200101000009", "20200101", "[미확인태그]사업보고서 (2017.12)"])]
        store, m1, hold = self.variant(extra_filings=fut, code=bad)
        r = self._e2e(store, m1, hold, bad, ["2019-06-01"])
        self.assertGreater(r["total_diff_rows"], 0)

    def test_e2e_catches_blanket_holding_rule(self):
        """양성 대조: 지주사 목록 전체 기간 일괄 제외(수정 전 결함)를 흉내 낸 코드는 원천 절단 시험에서 차이가 난다."""
        bad = os.path.join(self.d, "badcode2")
        shutil.copytree(HERE, bad, ignore=shutil.ignore_patterns("__pycache__", "out", "*.duckdb"))
        p = os.path.join(bad, "build_store.py")
        s = open(p, encoding="utf-8").read()
        a = "                eligible, restriction = eligible0, restriction0\n"
        self.assertIn(a, s)
        s = s.replace(a, a + "                if c[\"stock_code\"] in set(hold[\"stock_code\"].to_list()) and item.endswith(\"_Revenue\"):\n"
                             "                    eligible, restriction = False, \"REVENUE_DEFINITION_UNVERIFIED_HOLDING\"\n")
        open(p, "w", encoding="utf-8").write(s)
        store, m1, hold = self.variant(code=bad)
        r = self._e2e(store, m1, hold, bad, ["2018-12-31"])   # 근거 기간(2018-12-31) 이 끝나기 전 시점: 잘린 원천에는 지주사 근거가 없다
        self.assertGreater(r["total_diff_rows"], 0)

    def test_e2e_unverified_receipt_conflict_prefix_invariant(self):
        """CLOSEOUT-004-D2: Unverified receipt-date conflict must not cause full vs truncated store divergence."""
        extra = [("aco", ["20200501000999", "20200502", "[기재정정]사업보고서 (2018.12)"]),
                 ("hco", ["20190320000999", "20190321", "사업보고서 (2018.12)"])]
        store, m1, hold = self.variant(extra_filings=extra)
        r = self._e2e(store, m1, hold, HERE, ["2019-04-01", "2019-06-01", "2020-06-01"])
        self.assertEqual(r["total_diff_rows"], 0, json.dumps({t: v["queries"] for t, v in r["asof"].items()}, ensure_ascii=False)[:2000])
        self.assertEqual(r["controls_undetected"], [])

    def test_IA_004_06_future_mutations_across_all_sources_preserve_past_pit(self):
        """IA-004-06: Mutating company_info, G3, G4, KRX, L2, guards, holding, and future filings must NOT alter past PIT queries."""
        import polars as pl
        t_past = "2019-06-01"
        base_dir = os.path.join(self.d, "ia004_06_base")
        mut_dir = os.path.join(self.d, "ia004_06_mut")
        os.makedirs(base_dir)
        os.makedirs(mut_dir)

        # Build baseline store with KRX
        base_store = os.path.join(base_dir, "store.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), base_store,
                        self.l2, self.m1, self.g3, self.g4, self.fv, self.hold, self.guards, self.ts.krx],
                       check=True, capture_output=True)

        # Create mutated copies of ALL non-truncated sources + future filings/holding
        m1_m = os.path.join(mut_dir, "m1")
        g3_m = os.path.join(mut_dir, "g3")
        g4_m = os.path.join(mut_dir, "g4")
        krx_m = os.path.join(mut_dir, "krx")
        l2_m = os.path.join(mut_dir, "l2")
        guards_m = os.path.join(mut_dir, "guards")
        shutil.copytree(self.m1, m1_m)
        shutil.copytree(self.g3, g3_m)
        shutil.copytree(self.g4, g4_m)
        shutil.copytree(self.ts.krx, krx_m)
        shutil.copytree(self.l2, l2_m)
        shutil.copytree(self.guards, guards_m)

        # 1) company_info.json: mutate current acc_mt, induty_code, corp_cls, corp_name + add future firm
        ci_p = os.path.join(m1_m, "company_info.json")
        ci = json.load(open(ci_p, encoding="utf-8"))
        ci["hco"].update({"acc_mt": "03", "induty_code": "649", "corp_cls": "K", "corp_name": "미래변경사명"})
        ci["futco"] = {"corp_code": "00000999", "stock_code": "000999", "acc_mt": "12"}
        json.dump(ci, open(ci_p, "w", encoding="utf-8"), ensure_ascii=False)

        # 2) filings_periodic.json: add future amendment (2020-03-01) and future firm filing (2021-03-30)
        fp_p = os.path.join(m1_m, "filings_periodic.json")
        fp = json.load(open(fp_p, encoding="utf-8"))
        fp["hco"].append(["20200301000009", "20200301", "[기재정정]사업보고서 (2017.12)"])
        fp["futco"] = [["20210330000001", "20210330", "사업보고서 (2020.12)"]]
        json.dump(fp, open(fp_p, "w", encoding="utf-8"), ensure_ascii=False)

        # 3) G3 corp_code_links.csv & G4 identity_grades.csv: mutate current names/grades + add future firm
        g3_df = pl.read_csv(os.path.join(g3_m, "corp_code_links.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
        g3_df = g3_df.with_columns(pl.lit("2026-09-30").alias("bulk_last_seen"), pl.lit("변경된현재명").alias("corp_name"))
        g3_df.write_csv(os.path.join(g3_m, "corp_code_links.csv"))
        g4_df = pl.read_csv(os.path.join(g4_m, "identity_grades.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
        g4_df = g4_df.with_columns(pl.lit("CONFLICT").alias("grade"))
        g4_df.write_csv(os.path.join(g4_m, "identity_grades.csv"))

        # 4) KRX: add future IPO (2020-01-01) and future delisting date change (2021-01-01, still > t_past)
        iv_df = pl.read_csv(os.path.join(krx_m, "krx_listing_intervals.csv"), schema_overrides={"stock_code": pl.String, "start": pl.String, "end": pl.String})
        iv_extra = pl.DataFrame({"stock_code": ["000999"], "start": ["2020-01-01"], "end": [None], "start_known": [True],
                                 "end_kind": [None], "end_reason": [None], "name": ["미래상장"]})
        pl.concat([iv_df, iv_extra], how="diagonal_relaxed").write_csv(os.path.join(krx_m, "krx_listing_intervals.csv"))

        # 5) L2 values: mutate bulk values (must not affect PIT queries)
        l2_p = os.path.join(l2_m, "values", "a.parquet")
        pl.read_parquet(l2_p).with_columns((pl.col("value_int") * 999).alias("value_int")).write_parquet(l2_p)

        # 6) Ex-post guards: inject future quarantine into accounting_quarantine.csv (QC only, must not affect PIT)
        pl.DataFrame({"stock_code": ["000004"], "scope": ["CFS"], "period_end": ["2017-12-31"], "currency": ["KRW"],
                      "kind": ["KRW_MATERIAL"]}).write_csv(os.path.join(guards_m, "accounting_quarantine.csv"))

        # 7) Holding CSV: add future holding conversion for aco (2020-12-31)
        hold_m = os.path.join(mut_dir, "holding.csv")
        rows = list(csv.DictReader(open(self.hold, encoding="utf-8")))
        rows.append({"stock_code": "000001", "holding_from_period": "2020-12-31", "holding_known_from": "2021-04-30"})
        with open(hold_m, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["stock_code", "holding_from_period", "holding_known_from"])
            w.writeheader()
            w.writerows(rows)

        mut_store = os.path.join(mut_dir, "store.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), mut_store,
                        l2_m, m1_m, g3_m, g4_m, self.fv, hold_m, guards_m, krx_m],
                       check=True, capture_output=True)

        pa = P.dump(base_store, t_past, base_dir, "base", require_listed=True)
        pb = P.dump(mut_store, t_past, mut_dir, "mut", require_listed=True)
        res = P.compare(pa, pb)
        self.assertEqual(P.diff_total(res), 0, json.dumps(res, ensure_ascii=False)[:2000])


if __name__ == "__main__":
    unittest.main()
