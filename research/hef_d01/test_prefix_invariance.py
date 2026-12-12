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
        # 근거 기간 2018-12 (검증된 1차 보고서 원문 파일·해시·문구 일치, 접수 2019-04-01) 인 지주사 분류를 더한다 → 2019-04-01 까지의 시점 표본은 같아야 한다
        plus, _, _ = self.variant(holding_rows=[{
            "stock_code": "000004", "holding_from_period": "2018-12-31", "holding_known_from": "2019-04-30",
            "evidence_rcept_no": "20190401000100", "evidence_corp_code": "00000004",
            "evidence_quote": "지주회사 전환 및 지분법이익 매출 포함", "evidence_sha256": self.ts.hold_sha,
            "evidence_source_path": self.ts.hold_doc, "evidence_filed_date": "2019-04-01",
        }])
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
        store, m1, hold = self.variant(extra_filings=fut)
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

    def test_CLOSEOUT_006_unpinned_holding_plus_future_amendment_is_prefix_invariant(self):
        """CLOSEOUT-006 1항 반례(수정 전 diff_rows=3 → 수정 후 0): 근거 접수번호 없는 일괄 지주사에 미래 정정 추가 시 과거 불변."""
        unpinned = [{"stock_code": "000004", "holding_from_period": "2018-12-31", "holding_known_from": "2019-04-30"}]
        fut = [("hco", ["20200301000009", "20200301", "[기재정정]사업보고서 (2018.12)"])]
        store, m1, hold = self.variant(extra_filings=fut, holding_rows=unpinned)
        r = self._e2e(store, m1, hold, HERE, ["2019-06-01"])
        self.assertEqual(r["total_diff_rows"], 0, json.dumps(r["asof"]["2019-06-01"]["queries"], ensure_ascii=False)[:2000])
        with duckdb.connect(store, read_only=True) as con:
            self.assertEqual(con.execute("SELECT screening_class FROM entity_class_asof('2019-06-01') WHERE stock_code='000004'").fetchall(),
                             [("UNCONFIRMED",)])

    def _build_with_sources(self, tag, *, l2=None, m1=None, g3=None, g4=None, hold=None, guards=None, krx=None):
        out_dir = os.path.join(self.d, tag)
        os.makedirs(out_dir, exist_ok=True)
        store = os.path.join(out_dir, "store.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), store,
                        l2 or self.l2, m1 or self.m1, g3 or self.g3, g4 or self.g4, self.fv,
                        hold or self.hold, guards or self.guards, krx or self.ts.krx],
                       check=True, capture_output=True)
        return store, out_dir

    def test_IA_004_06_future_mutations_across_all_sources_preserve_past_pit(self):
        """IA-004-06 + CLOSEOUT-006 3항: 원천별 독립 변이, 복합 변이, 및 양성 대조군으로 비절단 원천의 PIT 독립성 증명."""
        import polars as pl
        t_past = "2019-06-01"
        base_store, base_dir = self._build_with_sources("ia006_base")
        pa = P.dump(base_store, t_past, base_dir, "base", require_listed=True)

        def make_mut_sources(root):
            m1_m = os.path.join(root, "m1"); shutil.copytree(self.m1, m1_m)
            g3_m = os.path.join(root, "g3"); shutil.copytree(self.g3, g3_m)
            g4_m = os.path.join(root, "g4"); shutil.copytree(self.g4, g4_m)
            krx_m = os.path.join(root, "krx"); shutil.copytree(self.ts.krx, krx_m)
            l2_m = os.path.join(root, "l2"); shutil.copytree(self.l2, l2_m)
            guards_m = os.path.join(root, "guards"); shutil.copytree(self.guards, guards_m)
            hold_m = os.path.join(root, "holding.csv"); shutil.copy2(self.hold, hold_m)
            shutil.copy2(self.ts.hold_doc, os.path.join(root, os.path.basename(self.ts.hold_doc)))
            return dict(m1=m1_m, g3=g3_m, g4=g4_m, krx=krx_m, l2=l2_m, guards=guards_m, hold=hold_m)

        def apply_mutation(kind, s):
            if kind == "company_info":
                p = os.path.join(s["m1"], "company_info.json")
                ci = json.load(open(p, encoding="utf-8"))
                ci["hco"].update({"acc_mt": "03", "est_dt": "20180601", "induty_code": "649", "corp_cls": "K", "corp_name": "미래변경사명"})
                ci["futco"] = {"corp_code": "00000999", "stock_code": "000999", "acc_mt": "12"}
                json.dump(ci, open(p, "w", encoding="utf-8"), ensure_ascii=False)
            elif kind == "filings":
                p = os.path.join(s["m1"], "filings_periodic.json")
                fp = json.load(open(p, encoding="utf-8"))
                fp["hco"].append(["20200301000009", "20200301", "[기재정정]사업보고서 (2017.12)"])
                json.dump(fp, open(p, "w", encoding="utf-8"), ensure_ascii=False)
            elif kind == "g3":
                p = os.path.join(s["g3"], "corp_code_links.csv")
                pl.read_csv(p, schema_overrides={"stock_code": pl.String, "corp_code": pl.String}).with_columns(
                    pl.lit("2026-09-30").alias("bulk_last_seen"), pl.lit("변경현재명").alias("corp_name")).write_csv(p)
            elif kind == "g4":
                p = os.path.join(s["g4"], "identity_grades.csv")
                pl.read_csv(p, schema_overrides={"stock_code": pl.String, "corp_code": pl.String}).with_columns(
                    pl.lit("CONFLICT").alias("grade")).write_csv(p)
            elif kind == "krx":
                p = os.path.join(s["krx"], "krx_listing_intervals.csv")
                df = pl.read_csv(p, schema_overrides={"stock_code": pl.String, "start": pl.String, "end": pl.String})
                ex = pl.DataFrame({"stock_code": ["000999"], "start": ["2020-01-01"], "end": [None],
                                   "start_known": [True], "end_kind": [None], "end_reason": [None], "name": ["미래상장"]})
                pl.concat([df, ex], how="diagonal_relaxed").write_csv(p)
            elif kind == "l2":
                p = os.path.join(s["l2"], "values", "a.parquet")
                pl.read_parquet(p).with_columns((pl.col("value_int") * 999).alias("value_int")).write_parquet(p)
            elif kind == "guards":
                pl.DataFrame({"stock_code": ["000004"], "scope": ["CFS"], "period_end": ["2017-12-31"],
                              "currency": ["KRW"], "kind": ["KRW_MATERIAL"]}).write_csv(os.path.join(s["guards"], "accounting_quarantine.csv"))
            elif kind == "holding":
                rows = list(csv.DictReader(open(s["hold"], encoding="utf-8")))
                rows.append({"stock_code": "000001", "holding_from_period": "2020-12-31", "holding_known_from": "2021-04-30",
                             "evidence_rcept_no": "", "evidence_corp_code": "", "evidence_quote": "", "evidence_sha256": "",
                             "evidence_source_path": "", "evidence_filed_date": ""})
                with open(s["hold"], "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                    w.writeheader(); w.writerows(rows)

        kinds = ("company_info", "filings", "g3", "g4", "krx", "l2", "guards", "holding")
        # 1) 원천별 독립 변이 시험
        for kind in kinds:
            with self.subTest(independent_source=kind):
                root = os.path.join(self.d, f"ia006_ind_{kind}")
                os.makedirs(root)
                s = make_mut_sources(root)
                apply_mutation(kind, s)
                st, od = self._build_with_sources(f"ia006_ind_{kind}_st", **s)
                pb = P.dump(st, t_past, od, f"mut_{kind}", require_listed=True)
                self.assertEqual(P.diff_total(P.compare(pa, pb)), 0, f"independent mutation leaked: {kind}")

        # 2) 복합 변이 시험 (8종 동시)
        root_all = os.path.join(self.d, "ia006_combined")
        os.makedirs(root_all)
        s_all = make_mut_sources(root_all)
        for kind in kinds:
            apply_mutation(kind, s_all)
        st_all, od_all = self._build_with_sources("ia006_combined_st", **s_all)
        pb_all = P.dump(st_all, t_past, od_all, "mut_all", require_listed=True)
        self.assertEqual(P.diff_total(P.compare(pa, pb_all)), 0, "combined mutation leaked")

        # 3) 원천별 양성 대조군 (t 이전 데이터 변이 시 비교기가 실제로 차이를 탐지해야 함)
        for ctl_kind in ("filings_past", "krx_past", "holding_past"):
            with self.subTest(positive_control=ctl_kind):
                root_c = os.path.join(self.d, f"ia006_ctl_{ctl_kind}")
                os.makedirs(root_c)
                sc = make_mut_sources(root_c)
                if ctl_kind == "filings_past":
                    p = os.path.join(sc["m1"], "filings_periodic.json")
                    fp = json.load(open(p, encoding="utf-8"))
                    fp["hco"].append(["20190501000099", "20190501", "[기재정정]사업보고서 (2017.12)"])
                    json.dump(fp, open(p, "w", encoding="utf-8"), ensure_ascii=False)
                elif ctl_kind == "krx_past":
                    p = os.path.join(sc["krx"], "krx_listing_intervals.csv")
                    df = pl.read_csv(p, schema_overrides={"stock_code": pl.String, "start": pl.String, "end": pl.String})
                    ex = pl.DataFrame({"stock_code": ["000004"], "start": ["2015-01-01"], "end": [None],
                                       "start_known": [True], "end_kind": [None], "end_reason": [None], "name": ["지주과거상장"]})
                    pl.concat([df, ex], how="diagonal_relaxed").write_csv(p)
                elif ctl_kind == "holding_past":
                    rows = list(csv.DictReader(open(sc["hold"], encoding="utf-8")))
                    rows = []  # 기존 검증 지주사 제거 → 2019-06-01 에 차이 발생해야 함
                    with open(sc["hold"], "w", newline="", encoding="utf-8") as fh:
                        w = csv.DictWriter(fh, fieldnames=["stock_code", "holding_from_period", "holding_known_from",
                                                           "evidence_rcept_no", "evidence_corp_code", "evidence_quote", "evidence_sha256"])
                        w.writeheader(); w.writerows(rows)
                st_c, od_c = self._build_with_sources(f"ia006_ctl_{ctl_kind}_st", **sc)
                pb_c = P.dump(st_c, t_past, od_c, f"ctl_{ctl_kind}", require_listed=True)
                self.assertGreater(P.diff_total(P.compare(pa, pb_c)), 0, f"positive control not detected: {ctl_kind}")


if __name__ == "__main__":
    unittest.main()
