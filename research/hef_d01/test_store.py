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
        # DB-024 시험 계약: 종목코드 연결은 관찰 시각(seen_at)부터만 알려진 것으로 본다(소급 금지). 이 시험 자료의 회사 기본정보는
        # 2015-01-01 에 관찰된 것으로 둔다 — 아래 시험들이 쓰는 모든 시점(2018~2021)보다 앞이라, 종목코드로 묻는 기존 시험의 뜻이 그대로다.
        seen = "2015-01-01T09:00:00+09:00"
        w(os.path.join(m1, "company_info.json"), {
            "aco": {"corp_code": "00000001", "stock_code": "000001", "acc_mt": "12", "seen_at": seen},
            "uco": {"corp_code": "00000002", "stock_code": "000002", "acc_mt": "12", "seen_at": seen},
            "hco": {"corp_code": "00000004", "stock_code": "000004", "acc_mt": "12", "seen_at": seen},
            "xco": {"corp_code": "00000005", "stock_code": "000005", "acc_mt": "12", "seen_at": seen}})
        w(os.path.join(m1, "filings_periodic.json"), {
            "aco": [["20190401000001", "20190401", "사업보고서 (2018.12)"],
                    ["20200416000002", "20200416", "[기재정정]사업보고서 (2018.12)"],
                    ["20210401000003", "20210401", "[기재정정]사업보고서 (2018.12)"]],  # 정정 공시는 나왔으나 복원된 값 없음 (A05)
            "uco": [["20190402000009", "20190402", "[첨부추가]사업보고서 (2018.12)"],
                    ["20190402000010", "20190402", "사업보고서 (2019.12)"]],
            "hco": [["20180402000099", "20180402", "사업보고서 (2017.12)"],
                    ["20190401000100", "20190401", "사업보고서 (2018.12)"]],
            "xco": [["20190403000200", "20190403", "사업보고서 (2018.12)"],
                    ["20200403000201", "20200403", "사업보고서 (2019.12)"]]})
        os.makedirs(os.path.join(m1, "fshist"))
        with gzip.open(os.path.join(m1, "fshist", "aco.json.gz"), "wt") as f:
            json.dump({"2018_11011": {"rcept_no": "20200416000002", "fs": "CFS", "cur": "KRW", "period_start": "2018-01-01",
                                      "std": {"CIS|ifrs-full_ProfitLoss": [100, None, None],
                                              "SCE|ifrs-full_ProfitLoss": [70, None, None]}}}, f)
        with gzip.open(os.path.join(m1, "fshist", "uco.json.gz"), "wt") as f:
            json.dump({"2018_11011": {"rcept_no": "20190402000009", "fs": "CFS", "cur": "USD", "period_start": "2018-01-01",
                                      "std": {"BS|ifrs-full_Assets": [5, None, None]}}}, f)
        with gzip.open(os.path.join(m1, "fshist", "hco.json.gz"), "wt") as f:
            json.dump({"2017_11011": {"rcept_no": "20180402000099", "fs": "CFS", "cur": "KRW", "period_start": "2017-01-01",
                                      "std": {"CIS|ifrs-full_Revenue": [400, None, None]}},
                       "2018_11011": {"rcept_no": "20190401000100", "fs": "CFS", "cur": "KRW",
                                      "std": {"CIS|ifrs-full_Revenue": [500, None, None]}}}, f)
        with gzip.open(os.path.join(m1, "fshist", "xco.json.gz"), "wt") as f:
            json.dump({"2018_11011": {"rcept_no": "20190403000200", "fs": "CFS", "cur": "KRW", "period_start": "2018-01-01", "std": {}},
                       "2019_11011": {"rcept_no": "20200403000201", "fs": "CFS", "cur": "USD", "std": {}}}, f)
        w(os.path.join(m1, "xbrl_restored.json"), {"aco|201812": {"rcept_no": "20190401000001", "period_start": "2018-01-01", "facts": {"CFS": {"op_q": 9}}},
                                                   "xco|201812": {"rcept_no": "20190403000200", "period_start": "2018-01-01", "facts": {"CFS": {"rev_c": 7}}}})
        os.makedirs(g3)
        pl.DataFrame({"stock_code": ["000001", "000002", "000003", "000004", "000005"],
                      "corp_code": ["00000001", "00000002", "00000099", "00000004", "00000005"],
                      "corp_name": ["가", "나", "다", "라", "마"], "bulk_latest_name": ["가", "나", "다", "라", "마"],
                      "bulk_last_seen": ["2018-12-31"] * 5}).write_csv(os.path.join(g3, "corp_code_links.csv"))
        os.makedirs(g4)
        pl.DataFrame({"stock_code": ["000001", "000002", "000003", "000004", "000005"],
                      "corp_code": ["00000001", "00000002", "00000099", "00000004", "00000005"],
                      "grade": ["VERIFIED_CURRENT_LINK", "VERIFIED_CURRENT_LINK", "CONFLICT", "VERIFIED_CURRENT_LINK",
                                "VERIFIED_CURRENT_LINK"], "types": ["", "", "x", "", ""]}
                     ).write_csv(os.path.join(g4, "identity_grades.csv"))
        import hashlib
        cls.hold = os.path.join(d, "holding.csv")
        cls.hold_doc = os.path.join(d, "evidence_000004_201812.html")
        doc_bytes = "<html><body><p>당사는 2018사업연도 중 지주회사 전환 및 지분법이익 매출 포함을 완료하였습니다.</p></body></html>".encode("utf-8")
        with open(cls.hold_doc, "wb") as fh:
            fh.write(doc_bytes)
        cls.hold_sha = hashlib.sha256(doc_bytes).hexdigest()
        pl.DataFrame({
            "stock_code": ["000004"],
            "holding_from_period": ["2018-12-31"],
            "holding_known_from": ["2019-04-30"],
            "evidence_rcept_no": ["20190401000100"],
            "evidence_corp_code": ["00000004"],
            "evidence_quote": ["지주회사 전환 및 지분법이익 매출 포함"],
            "evidence_sha256": [cls.hold_sha],
            "evidence_source_path": [os.path.basename(cls.hold_doc)],
            "evidence_filed_date": ["2019-04-01"],
        }).write_csv(cls.hold)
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
        cls.args = (l2, m1, g3, g4, os.path.join(d, "fv.json"), cls.hold)
        cls.store = cls.make_store("s.duckdb", acct=False, mixed=False)
        cls.store_acct = cls.make_store("acct.duckdb", acct=True, mixed=False)
        cls.store_mixed = cls.make_store("mixed.duckdb", acct=False, mixed=True)
        cls.store_unit = cls.make_store("unit.duckdb", acct=False, mixed=False, unit=True)
        cls.krx = os.path.join(d, "krx")
        os.makedirs(cls.krx)
        pl.DataFrame({"stock_code": ["000001"], "start": ["2015-01-01"], "end": ["2020-06-01"], "start_known": [False],
                      "end_kind": ["FORCED_OR_DISTRESS"], "end_reason": ["x"], "name": ["가"]}).write_csv(os.path.join(cls.krx, "krx_listing_intervals.csv"))
        pl.DataFrame({"stock_code": ["000001"], "krx_evidence_class": ["DELISTED_TERMINAL"], "n_intervals": [1],
                      "krx_first_start": ["2015-01-01"], "krx_last_end": ["2020-06-01"], "obs_after_delist": [False],
                      "obs_before_listing": [False], "name_mismatch_dart": [False]}).write_csv(os.path.join(cls.krx, "krx_identity_classes.csv"))
        rev = {"stock_code": ["000001"], "grade": ["PROVISIONAL"], "krx_proposed_grade": ["KRX_DELISTED_CONSISTENT"]}
        pl.DataFrame(rev).write_csv(os.path.join(cls.krx, "krx_identity_review.csv"))
        cls.store_krx = cls.make_store("krx.duckdb", acct=False, mixed=False, krx=True)
        cls.krx_open = os.path.join(d, "krx_open")
        shutil.copytree(cls.krx, cls.krx_open)
        pl.DataFrame(dict(rev, grade=["UNRESOLVED"])).write_csv(os.path.join(cls.krx_open, "krx_identity_review.csv"))
        cls.store_krx_open = cls.make_store("krx_open.duckdb", acct=False, mixed=False, krx=cls.krx_open)
        cls.con = duckdb.connect(cls.store, read_only=True)

    @classmethod
    def make_store(cls, name, acct, mixed, krx=False, unit=False, mag=False):
        g = os.path.join(cls.d, "guards_" + name)
        os.makedirs(g)
        pl.DataFrame({"stock_code": ["000001"] if acct else [], "scope": ["CFS"] if acct else [],
                      "period_end": ["2018-12-31"] if acct else [], "currency": ["KRW"] if acct else [],
                      "kind": ["KRW_MATERIAL"] if acct else []},
                     schema={"stock_code": pl.String, "scope": pl.String, "period_end": pl.String, "currency": pl.String,
                             "kind": pl.String}).write_csv(os.path.join(g, "accounting_quarantine.csv"))
        pl.DataFrame({"stock_code": ["000001"] if unit else [], "scope": ["CFS"] if unit else [], "currency": ["KRW"] if unit else [],
                      "period_end": ["2018-12-31"] if unit else [],
                      "report_type": ["사업보고서"] if unit else [], "decision": ["QUARANTINE"] if unit else []},
                     schema={"stock_code": pl.String, "scope": pl.String, "currency": pl.String, "period_end": pl.String,
                             "report_type": pl.String, "decision": pl.String}).write_csv(os.path.join(g, "unit_scan_quarantine.csv"))
        pl.DataFrame({"stock_code": ["000001"] if mag else [], "period_end": ["2018-12-31"] if mag else [], "report_type": ["사업보고서"] if mag else []},
                     schema={"stock_code": pl.String, "period_end": pl.String, "report_type": pl.String}).write_csv(os.path.join(g, "magnitude_report_quarantine.csv"))
        pl.DataFrame({"stock_code": ["000001", "000001"], "period_end": ["2018-12-31", "2017-12-31"],
                      "scope_mixed": [bool(mixed), False]}).write_parquet(os.path.join(g, "core_strict_flags.parquet"))
        target = os.path.join(cls.d, name)
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target, *cls.args, g] + ([krx if isinstance(krx, str) else cls.krx] if krx else []),
                       check=True, capture_output=True)
        return target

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
        # XBRL 원본 값은 통화·단위가 원천에서 확인되지 않아 조회에서 제외된다(값은 저장소에 남되 pit_eligible=false).
        before = self.q("select value, grades from value_asof('2019-05-01') where corp_key='00000001' and item_std='dart_OperatingIncomeLoss'")
        self.assertEqual(before, [])
        kept = self.q("select value, pit_eligible, use_restriction from fact_version where corp_key='00000001' and item_std='dart_OperatingIncomeLoss' and source='xbrl_original'")
        self.assertEqual(kept, [(9, False, "CURRENCY_NOT_IN_SOURCE")])
        after = self.q("select value, grades from value_asof('2020-05-01') where corp_key='00000001' and item_std='ifrs-full_ProfitLoss' and value_kind='cur_cum'")
        self.assertEqual(after, [(100, ["B"])])

    def test_A05_unrestored_amendment_blocks_old_value(self):
        # 2021-04-01 에 정정 공시가 나왔지만 그 판의 값은 없다 → 2020-04-16 판 값(B)을 2021-06-01 에 내주지 않는다
        r = self.q("select status, value from value_asof('2021-06-01') where corp_key='00000001' and item_std='ifrs-full_ProfitLoss' and value_kind='cur_cum'")
        self.assertEqual(r, [("BLOCKED_AMENDMENT_NOT_RESTORED", None)])
        # 공시 전에는 그대로 나온다
        r = self.q("select status, value from value_asof('2021-03-01') where corp_key='00000001' and item_std='ifrs-full_ProfitLoss' and value_kind='cur_cum'")
        self.assertEqual(r, [("OK", 100)])

    def test_A05_attachment_only_filing_does_not_block(self):
        # uco 의 첨부추가 공시는 값을 바꾸지 않는다 (그 기간은 U 라서 값 자체는 없지만 filing 표 성격은 확인)
        self.assertEqual(self.q("select value_bearing from filing where rcept_no='20190402000009'"), [(False,)])
        self.assertEqual(self.q("select value_bearing from filing where rcept_no='20210401000003'"), [(True,)])

    def test_holding_revenue_not_blanket_ineligible(self):
        # CLOSEOUT-002 의무 1: 전체 기간 지주사 목록으로 저장 단계에서 매출을 일괄 비적격 처리하지 않는다
        r = self.q("select period_end, pit_eligible, use_restriction from fact_version where corp_key='00000004' order by 1")
        self.assertEqual(r, [("2017-12-31", True, None), ("2018-12-31", True, None)])
        self.assertEqual(self.q("select count(*) from fact_version where use_restriction='REVENUE_DEFINITION_UNVERIFIED_HOLDING'"), [(0,)])

    def test_holding_known_from_is_actual_filing_date(self):
        r = self.q("select holding_from_period, holding_known_from, holding_known_basis, holding_known_from_rule from entity where stock_code='000004'")
        self.assertEqual(r, [("2018-12-31", "2019-04-01", "VERIFIED_EVIDENCE_RECEIPT", "2019-04-30")])

    def test_holding_revenue_pit_by_period_and_known_from(self):
        rev = lambda m, t: sorted(x[0] for x in self.q(f"select period_end from {m}('{t}') where corp_key='00000004' and item_std='ifrs-full_Revenue'"))
        # 근거 공시(2019-04-01) 이전: 근거 기간(2018) 매출 값 자체가 아직 공시 전이라 2017 만 있다
        self.assertEqual(rev("strict_value_asof", "2019-04-01"), ["2017-12-31"])
        # 근거 공시 이후: 근거 기간 이후 매출만 빠지고 근거 기간 이전(일반 기업 기간) 매출은 남는다
        self.assertEqual(rev("value_asof", "2019-06-01"), ["2017-12-31", "2018-12-31"])
        self.assertEqual(rev("strict_value_asof", "2019-06-01"), ["2017-12-31"])
        self.assertEqual(rev("qc_strict_value_asof", "2019-06-01"), ["2017-12-31"])

    def test_currency_guard_catches_null_basis(self):
        import build_store
        c = duckdb.connect()
        c.execute("create table fact_version(pit_eligible boolean, currency varchar, currency_basis varchar)")
        c.execute("insert into fact_version values (true, 'KRW', NULL), (true, 'KRW', 'fshist.cur'), (false, NULL, NULL)")
        self.assertEqual(c.execute(build_store.CURRENCY_GUARD_SQL).fetchone()[0], 1)
        old = "SELECT count(*) FROM fact_version WHERE pit_eligible AND (currency IS NULL OR currency_basis <> 'fshist.cur')"
        self.assertEqual(c.execute(old).fetchone()[0], 0)   # 이전 검사는 NULL 근거를 놓쳤다
        c.close()

    def test_A03_xbrl_currency_not_inherited_for_multi_currency_firm(self):
        r = self.q("select currency, pit_eligible, use_restriction from fact_version where source='xbrl_original' and corp_key='00000005'")
        self.assertEqual(r, [(None, False, "CURRENCY_NOT_IN_SOURCE")])

    def test_A08_historical_identity_status_explicit(self):
        r = dict(self.q("select stock_code, historical_identity_status from entity where stock_code in ('000001','000003')"))
        self.assertEqual(r, {"000001": "FSHIST_CORP_CODE", "000003": "CURRENT_LINK_ONLY"})

    def strict(self, store, t="2020-05-01", macro="strict_value_asof"):
        con = duckdb.connect(store, read_only=True)
        try:
            # 일반 조회는 status OK 인 값만 비교 대상으로 센다 (정정 미복원 차단은 별도 시험)
            return con.execute(f"select count(*) from {macro}('{t}') where corp_key='00000001'").fetchone()[0], \
                   con.execute(f"select count(*) from value_asof('{t}') where corp_key='00000001' and status='OK'").fetchone()[0]
        finally:
            con.close()

    def test_strict_macro_passes_clean_values(self):
        strict, plain = self.strict(self.store)
        self.assertGreater(plain, 0)
        self.assertEqual(strict, plain)

    def test_A12_strict_macro_blocks_accounting_quarantine(self):
        # 사후 원장은 사후 QC 조회에만 연결된다. 시점 조회(PIT)는 이 원장을 쓰지 않는다.
        strict, plain = self.strict(self.store_acct, macro="qc_strict_value_asof")
        self.assertGreater(plain, 0)   # 일반 조회에는 값이 있지만
        self.assertEqual(strict, 0)    # QC 조회에는 나오지 않는다
        self.assertEqual(self.strict(self.store_acct)[0], plain)

    def test_A07_strict_macro_blocks_scope_mixed_period(self):
        strict, plain = self.strict(self.store_mixed, macro="qc_strict_value_asof")
        self.assertGreater(plain, 0)
        self.assertEqual(strict, 0)

    def test_unit_scan_report_blocked_in_strict_macro(self):
        strict, plain = self.strict(self.store_unit, macro="qc_strict_value_asof")
        self.assertGreater(plain, 0)
        self.assertEqual(strict, 0)

    def test_strict_macro_blocks_unrestored_amendment(self):
        strict, plain = self.strict(self.store, "2021-06-01")  # 정정 공시는 나왔으나 값 없음
        self.assertEqual(strict, 0)

    def test_A08_listed_asof_and_strict_listed(self):
        c = duckdb.connect(self.store_krx, read_only=True)
        q = lambda sql: c.execute(sql).fetchall()
        self.assertEqual(q("select stock_code from listed_asof('2020-05-31')"), [("000001",)])
        self.assertEqual(q("select stock_code from listed_asof('2020-06-01')"), [])        # 폐지일 당일은 상장 아님
        plain = q("select count(*) from strict_value_asof('2020-05-01') v join entity e on e.corp_code=v.corp_key where e.stock_code='000001'")[0][0]
        self.assertGreater(plain, 0)
        self.assertEqual(q("select count(*) from strict_listed_value_asof('2020-05-01')")[0][0], plain)
        # 폐지 뒤에는 강제 조회가 값을 갖고 있어도 상장 유니버스 조회는 비어 있다
        self.assertGreater(q("select count(*) from strict_value_asof('2020-07-01')")[0][0], 0)
        self.assertEqual(q("select count(*) from strict_listed_value_asof('2020-07-01')")[0][0], 0)
        self.assertEqual(q("select krx_included from store_meta"), [(True,)])
        c.close()

    def test_identity_open_firm_blocked_in_strict_macro(self):
        # 식별 미확정(IDENTITY_OPEN)이면 값이 있어도 강제 조회·상장 유니버스 조회에서 나오지 않는다. 근거 보강(SUPPORTED)이면 나온다.
        c = duckdb.connect(self.store_krx_open, read_only=True)
        q = lambda sql: c.execute(sql).fetchall()[0][0]
        self.assertGreater(q("select count(*) from value_asof('2020-05-01') where corp_key='00000001'"), 0)
        self.assertEqual(q("select count(*) from qc_strict_value_asof('2020-05-01') where corp_key='00000001'"), 0)
        self.assertEqual(q("select count(*) from qc_strict_listed_value_asof('2020-05-01')"), 0)
        self.assertEqual(q("select count(*) from q_identity_open"), 1)
        c.close()
        c = duckdb.connect(self.store_krx, read_only=True)
        self.assertEqual(c.execute("select count(*) from q_identity_open").fetchone()[0], 0)
        c.close()

    def test_ledger_wiring_covers_every_guard_file_and_macro_uses_table(self):
        """모든 격리 원장 파일이 연결표에 있고, QC 로 선언된 테이블은 실제 qc_strict_value_asof 정의에 쓰인다."""
        import build_store, quarantine_guards
        self.assertEqual({w[0] for w in build_store.LEDGER_WIRING}, set(quarantine_guards.LEDGER_FILES))
        macro = self.con.execute("select macro_definition from duckdb_functions() where function_name='qc_strict_value_asof'").fetchone()[0]
        strict = self.con.execute("select macro_definition from duckdb_functions() where function_name='strict_value_asof'").fetchone()[0]
        self.assertIn("pit_flag_history", strict)
        for f, t, m, kind, why in build_store.LEDGER_WIRING:
            self.assertTrue(why, f)
            if kind == "QC":
                self.assertIn(t, macro, f"{f} → {t} 가 qc_strict_value_asof 에 연결되지 않음")
                self.assertEqual(m, "qc_strict_value_asof")
            else:
                self.assertIsNone(t)
        self.assertIn("q_identity_open", macro)
        rows = dict(self.con.execute("select ledger_file, rows from ledger_wiring where kind='QC'").fetchall())
        self.assertEqual(set(rows), {"accounting_quarantine.csv", "core_strict_flags.parquet", "unit_scan_quarantine.csv", "magnitude_report_quarantine.csv"})

    def test_magnitude_report_ledger_blocks_in_qc_macro(self):
        """크기 이상 보고서 원장 격리가 실제로 QC 조회에서 값을 빼는지(이전에는 원장이 어디에도 연결되지 않았다)."""
        tmp = self.make_store("mag.duckdb", acct=False, mixed=False, mag=True)
        c = duckdb.connect(tmp, read_only=True)
        try:
            plain = c.execute("select count(*) from strict_value_asof('2020-05-01') where corp_key='00000001'").fetchone()[0]
            qc = c.execute("select count(*) from qc_strict_value_asof('2020-05-01') where corp_key='00000001'").fetchone()[0]
            self.assertGreater(plain, 0)
            self.assertEqual(qc, 0)
        finally:
            c.close()

    def test_holding_reconcile_identities(self):
        import holding_reconcile
        cols, rows, checks = holding_reconcile.reconcile(self.con, self.args[0], ("2019-04-01", "2019-06-01"))
        self.assertTrue(all(ok for _, ok in checks), checks)
        ids = {r[0]: r[4] for r in rows}
        self.assertEqual((ids["STORE_ALL"], ids["STORE_POST_HOLDING"], ids["STORE_PRE_HOLDING"], ids["STORE_OLD_BLANKET_CODE"]), (2, 1, 1, 0))
        self.assertEqual((ids["PIT_KNOWN@2019-06-01"], ids["PIT_NOT_YET_KNOWN@2019-06-01"]), (1, 0))
        self.assertEqual(ids["ENTITY_KNOWN_FROM_FILING"], 1)

    def test_krx_macros_absent_without_krx_dir(self):
        with self.assertRaises(duckdb.Error):
            self.con.execute("select * from listed_asof('2020-05-31')").fetchall()
        self.assertEqual(self.con.execute("select krx_included from store_meta").fetchall(), [(False,)])

    def test_A04_entity_class_known_only_after_known_from(self):
        pre = self.q("select screening_class from entity_class_asof('2019-04-01') where stock_code='000004'")
        post = self.q("select screening_class from entity_class_asof('2019-06-01') where stock_code='000004'")
        other = self.q("select screening_class from entity_class_asof('2019-06-01') where stock_code='000001'")
        self.assertEqual((pre, post, other), ([("UNCONFIRMED",)], [("HOLDING",)], [("UNCONFIRMED",)]))

    def test_holding_dates_hidden_until_day_after_filing(self):
        for date, expected in [
            ("2018-04-03", (None, None)),
            ("2019-04-01", (None, None)),
            ("2019-04-02", ("2018-12-31", "2019-04-01")),
        ]:
            with self.subTest(date=date):
                rows = self.con.execute(
                    "SELECT holding_from_period, holding_known_from "
                    "FROM entity_class_asof(?) WHERE stock_code='000004'", [date]
                ).fetchall()
                self.assertEqual(rows, [expected])

    def test_strict_values_survive_withholding_current_bulk_links(self):
        path = os.path.join(self.args[2], "corp_code_links.csv")
        with open(path, "rb") as f:
            original = f.read()
        try:
            with open(path, "wb") as f:
                f.write(original.splitlines(keepends=True)[0])
            alt = self.make_store("without_current_links.duckdb", acct=False, mixed=False)
            with duckdb.connect(alt, read_only=True) as con:
                for view in ("strict_value_asof", "entity_class_asof"):
                    sql = f"select * from {view}('2019-06-01') order by all"
                    self.assertTrue(self.q(sql))
                    self.assertEqual(con.execute(sql).fetchall(), self.q(sql))
        finally:
            with open(path, "wb") as f:
                f.write(original)

    def test_later_fiscal_month_cannot_remove_prior_receipt(self):
        source = os.path.join(self.args[1], "company_info.json")
        with open(source, encoding="utf-8") as fh:
            before = json.load(fh)
        changed = {**before, "hco": {**before["hco"], "acc_mt": "03"}}
        try:
            w(source, changed)
            alt = self.make_store("changed_fiscal_month.duckdb", acct=False, mixed=False)
            with duckdb.connect(alt, read_only=True) as con:
                sql = "select * from strict_value_asof('2019-06-01') where corp_key='00000004' order by period_end"
                self.assertTrue(self.q(sql))
                self.assertEqual(con.execute(sql).fetchall(), self.q(sql))
        finally:
            w(source, before)

    def test_accounting_indicator_does_not_certify_legal_status(self):
        self.assertEqual(self.q("select entity_class, screening_class, class_receipt from entity_class_asof('2019-06-01') where stock_code='000004'"), [("UNCONFIRMED", "HOLDING", None)])

    def test_entity_membership_requires_a_prior_filing(self):
        for cutoff in ("2018-01-01", "2018-04-02"):
            self.assertEqual(self.q(f"select stock_code from entity_class_asof('{cutoff}')"), [])
        self.assertEqual(self.q("select stock_code from entity_class_asof('2018-04-03')"), [("000004",)])
        self.assertEqual(self.q("select stock_code from entity_class_asof('2022-01-01') where stock_code='000003'"), [])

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
            r = subprocess.run([sys.executable, os.path.join(HERE, "build_store.py"), target, l2, "b", "c", "d", "e", "h", "g"],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Revenue quarantine partitions", r.stderr)
            self.assertFalse(os.path.exists(target))
        finally:
            os.rename(q + ".hold", q)

    def test_store_not_overwritten(self):
        r = subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), self.store, "a", "b", "c", "d", "e", "h", "g"],
                           capture_output=True)
        self.assertNotEqual(r.returncode, 0)

    def test_short_fiscal_period_and_non_dec_interim_quarantined(self):
        """CLOSEOUT-004-D1: FY-end change transitional annual (<12m) and non-Dec interim reports are causally quarantined."""
        m1 = os.path.join(self.d, "m1_short_fy")
        shutil.copytree(self.args[1], m1)
        fp_path = os.path.join(m1, "filings_periodic.json")
        with open(fp_path, encoding="utf-8") as fh:
            fp = json.load(fh)
        # hco files a 2018.06 annual report before its 2018.12 annual report (6-month short FY)
        # and a 2019.06 interim after a 2019.03 annual report (non-Dec interim)
        fp["hco"] = [
            ["20180402000099", "20180402", "사업보고서 (2017.12)"],
            ["20180928000100", "20180928", "사업보고서 (2018.06)"],
            ["20190401000101", "20190401", "사업보고서 (2018.12)"],
            ["20200330000102", "20200330", "사업보고서 (2019.12)"],
            ["20200628000103", "20200628", "사업보고서 (2020.03)"],
            ["20200814000104", "20200814", "반기보고서 (2020.06)"],
        ]
        w(fp_path, fp)
        with gzip.open(os.path.join(m1, "fshist", "hco.json.gz"), "wt") as fh:
            json.dump({
                "2017_11011": {"rcept_no": "20180402000099", "fs": "CFS", "cur": "KRW", "period_start": "2017-01-01", "std": {"CIS|ifrs-full_Revenue": [400, None, None]}},
                "2018_11011": {"rcept_no": "20190401000101", "fs": "CFS", "cur": "KRW", "std": {"CIS|ifrs-full_Revenue": [250, None, None]}},
                "2019_11011": {"rcept_no": "20200330000102", "fs": "CFS", "cur": "KRW", "std": {"CIS|ifrs-full_Revenue": [600, None, None]}},
                "2020_11012": {"rcept_no": "20200814000104", "fs": "CFS", "cur": "KRW", "std": {"CIS|ifrs-full_Revenue": [150, None, None]}},
            }, fh)
        target = os.path.join(self.d, "short_fy.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], self.args[5],
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target, read_only=True) as con:
            rows = dict((r[0], (r[1], r[2], r[3])) for r in con.execute(
                "SELECT rcept_no, grade, grade_reason, pit_eligible FROM fact_version WHERE corp_key='00000004'").fetchall())
            self.assertEqual(rows["20180402000099"], ("A2", None, True))
            self.assertEqual(rows["20190401000101"], ("U", "SHORT_FISCAL_PERIOD", False))
            self.assertEqual(rows["20200330000102"], ("A2", None, True))
            self.assertEqual(rows["20200814000104"], ("U", "NON_DEC_FISCAL_YEAR_INTERIM", False))

    def test_unverified_receipt_date_conflict_does_not_poison_value_asof_or_holding(self):
        """CLOSEOUT-004-D2: Unverified receipt-date conflict must not block valid versions in value_asof or alter holding_known_from."""
        m1 = os.path.join(self.d, "m1_unverified_conflict")
        shutil.copytree(self.args[1], m1)
        fp_path = os.path.join(m1, "filings_periodic.json")
        with open(fp_path, encoding="utf-8") as fh:
            fp = json.load(fh)
        # Unverified receipt-date conflict filed before valid 2019-04-01 original and another after 2020-04-16 amendment
        fp["hco"].append(["20190320000999", "20190321", "사업보고서 (2018.12)"])
        fp["aco"].append(["20200501000999", "20200502", "[기재정정]사업보고서 (2018.12)"])
        w(fp_path, fp)
        target = os.path.join(self.d, "unverified_conflict.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], self.args[5],
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target, read_only=True) as con:
            # holding_known_from must still be the verified 2019-04-01 filing, not unverified 2019-03-21
            self.assertEqual(con.execute("SELECT holding_known_from FROM entity WHERE stock_code='000004'").fetchone()[0], "2019-04-01")
            # aco 2018.12 value at 2020-06-01 must still be OK (not blocked by unverified 2020-05-02 conflict)
            st = con.execute("SELECT status, value FROM value_asof('2020-06-01') WHERE corp_key='00000001' AND item_std='ifrs-full_ProfitLoss' AND value_kind='cur_cum'").fetchall()
            self.assertEqual(st, [("OK", 100)])

    def test_qc_strict_preserves_m1_firm_missing_from_g3_links(self):
        """CLOSEOUT-004-D3: M1-561 firm absent from G3 corp_code_links (entity.corp_code IS NULL) is preserved in qc_strict_value_asof."""
        g3 = os.path.join(self.d, "g3_missing_aco")
        shutil.copytree(self.args[2], g3)
        df = pl.read_csv(os.path.join(g3, "corp_code_links.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
        df.filter(pl.col("stock_code") != "000001").write_csv(os.path.join(g3, "corp_code_links.csv"))
        target = os.path.join(self.d, "missing_g3_link.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target,
                        self.args[0], self.args[1], g3, self.args[3], self.args[4], self.args[5],
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target, read_only=True) as con:
            self.assertEqual(con.execute("SELECT corp_code, corp_code_561 FROM entity WHERE stock_code='000001'").fetchall(), [(None, "00000001")])
            self.assertGreater(con.execute("SELECT count(*) FROM qc_strict_value_asof('2020-05-01') WHERE corp_key='00000001'").fetchone()[0], 0)

    def test_IA_004_01_amended_holding_evidence_period_not_assigned_first_filing(self):
        """IA-004-01 + CLOSEOUT-006 1항: Unpinned bulk holding stays UNVERSIONED_BULK_UNCONFIRMED/UNCONFIRMED; only full primary evidence pins known_from."""
        m1 = os.path.join(self.d, "m1_ia004_01")
        shutil.copytree(self.args[1], m1)
        fp_path = os.path.join(m1, "filings_periodic.json")
        with open(fp_path, encoding="utf-8") as fh:
            fp = json.load(fh)
        fp["hco"].append(["20190615000200", "20190615", "[기재정정]사업보고서 (2018.12)"])
        w(fp_path, fp)
        # Case 1: unversioned bulk holding.csv -> holding_known_from NULL, screening_class UNCONFIRMED
        hold_unpinned = os.path.join(self.d, "hold_unpinned.csv")
        pl.DataFrame({"stock_code": ["000004"], "holding_from_period": ["2018-12-31"],
                      "holding_known_from": ["2019-04-30"]}).write_csv(hold_unpinned)
        target1 = os.path.join(self.d, "ia004_01_unpinned.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target1,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], hold_unpinned,
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target1, read_only=True) as con:
            self.assertEqual(con.execute("SELECT holding_known_from, holding_known_basis FROM entity WHERE stock_code='000004'").fetchall(),
                             [(None, "UNVERSIONED_BULK_UNCONFIRMED")])
            self.assertEqual(con.execute("SELECT screening_class FROM entity_class_asof('2019-05-01') WHERE stock_code='000004'").fetchall(),
                             [("UNCONFIRMED",)])
        # Case 2: verified primary evidence pinned to 2019-06-15 amendment (real file + real SHA-256 + verbatim quote) -> known only after 2019-06-15
        import hashlib
        am_doc = os.path.join(self.d, "evidence_000004_amend_20190615.html")
        am_bytes = "<html><body>정정공시 지주회사 근거: 당사는 지주회사로 전환함.</body></html>".encode("utf-8")
        with open(am_doc, "wb") as fh:
            fh.write(am_bytes)
        am_sha = hashlib.sha256(am_bytes).hexdigest()
        hold_pinned = os.path.join(self.d, "hold_pinned.csv")
        pl.DataFrame({
            "stock_code": ["000004"], "holding_from_period": ["2018-12-31"], "holding_known_from": ["2019-04-30"],
            "evidence_rcept_no": ["20190615000200"], "evidence_corp_code": ["00000004"],
            "evidence_quote": ["정정공시 지주회사 근거"], "evidence_sha256": [am_sha],
            "evidence_source_path": [os.path.basename(am_doc)], "evidence_filed_date": ["2019-06-15"],
        }).write_csv(hold_pinned)
        target2 = os.path.join(self.d, "ia004_01_pinned.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target2,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], hold_pinned,
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target2, read_only=True) as con:
            self.assertEqual(con.execute("SELECT holding_known_from, holding_known_basis, holding_verification_status FROM entity WHERE stock_code='000004'").fetchall(),
                             [("2019-06-15", "VERIFIED_EVIDENCE_RECEIPT", "VERIFIED")])
            self.assertEqual(con.execute("SELECT screening_class FROM entity_class_asof('2019-05-01') WHERE stock_code='000004'").fetchall(),
                             [("UNCONFIRMED",)])
            self.assertEqual(con.execute("SELECT screening_class, screening_receipt, screening_source_sha256 FROM entity_class_asof('2019-06-16') WHERE stock_code='000004'").fetchall(),
                             [("HOLDING", "20190615000200", am_sha)])

    def test_IA_004_02_initial_annual_without_prior_quarantined(self):
        """IA-004-02 + P1-02: Initial annual report without prior annual report is quarantined if short (source period_start) or unconfirmed length."""
        m1 = os.path.join(self.d, "m1_ia004_02")
        shutil.copytree(self.args[1], m1)
        ci_path = os.path.join(m1, "company_info.json")
        ci = json.load(open(ci_path, encoding="utf-8"))
        ci["newco1"] = {"corp_code": "00000011", "stock_code": "000011", "acc_mt": "12"}
        ci["newco2"] = {"corp_code": "00000012", "stock_code": "000012", "acc_mt": "12"}
        w(ci_path, ci)
        fp_path = os.path.join(m1, "filings_periodic.json")
        fp = json.load(open(fp_path, encoding="utf-8"))
        fp["newco1"] = [["20210330000001", "20210330", "사업보고서 (2020.12)"]]
        fp["newco2"] = [["20210330000002", "20210330", "사업보고서 (2020.12)"]]
        w(fp_path, fp)
        with gzip.open(os.path.join(m1, "fshist", "newco1.json.gz"), "wt") as fh:
            json.dump({"2020_11011": {"rcept_no": "20210330000001", "fs": "CFS", "cur": "KRW", "period_start": "2020-10-01",
                                      "std": {"CIS|ifrs-full_Revenue": [100, None, None]}}}, fh)
        with gzip.open(os.path.join(m1, "fshist", "newco2.json.gz"), "wt") as fh:
            json.dump({"2020_11011": {"rcept_no": "20210330000002", "fs": "CFS", "cur": "KRW", "std": {"CIS|ifrs-full_Revenue": [200, None, None]}}}, fh)
        target = os.path.join(self.d, "ia004_02.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], self.args[5],
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target, read_only=True) as con:
            r1 = con.execute("SELECT grade, grade_reason, pit_eligible FROM fact_version WHERE corp_key='00000011'").fetchall()
            r2 = con.execute("SELECT grade, grade_reason, pit_eligible FROM fact_version WHERE corp_key='00000012'").fetchall()
            self.assertEqual(r1, [("U", "SHORT_FISCAL_PERIOD", False)])
            self.assertEqual(r2, [("U", "UNCONFIRMED_INITIAL_FISCAL_LENGTH", False)])

    def test_CLOSEOUT_006_verified_holding_requires_all_evidence_fields(self):
        """CLOSEOUT-006 1항 + P0-01: Missing file, bad SHA-256, missing quote, wrong corp_code, or wrong period_end is rejected."""
        base_row = {
            "stock_code": "000004", "holding_from_period": "2018-12-31", "holding_known_from": "2019-04-30",
            "evidence_rcept_no": "20190401000100", "evidence_corp_code": "00000004",
            "evidence_quote": "지주회사 전환 및 지분법이익 매출 포함", "evidence_sha256": self.hold_sha,
            "evidence_source_path": os.path.basename(self.hold_doc), "evidence_filed_date": "2019-04-01",
        }
        bad_cases = [
            ("empty_quote", {**base_row, "evidence_quote": ""}, "QUOTE_NOT_FOUND"),
            ("bad_sha", {**base_row, "evidence_sha256": "not-a-sha"}, "SHA256_MISMATCH"),
            ("wrong_corp", {**base_row, "evidence_corp_code": "99999999"}, "FILING_METADATA_MISMATCH"),
            ("wrong_period", {**base_row, "holding_from_period": "2017-12-31"}, "FILING_METADATA_MISMATCH"),
            ("wrong_filed_date", {**base_row, "evidence_filed_date": "2019-04-02"}, "FILING_METADATA_MISMATCH"),
        ]
        for label, row, exp_status in bad_cases:
            with self.subTest(case=label):
                hp = os.path.join(self.d, f"hold_bad_{label}.csv")
                pl.DataFrame([row]).write_csv(hp)
                tg = os.path.join(self.d, f"bad_hold_{label}.duckdb")
                subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), tg,
                                self.args[0], self.args[1], self.args[2], self.args[3], self.args[4], hp,
                                os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
                with duckdb.connect(tg, read_only=True) as con:
                    self.assertEqual(con.execute("SELECT holding_known_from, holding_known_basis, holding_verification_status FROM entity WHERE stock_code='000004'").fetchall(),
                                     [(None, "UNVERIFIED_EVIDENCE_RECEIPT", exp_status)])

    def test_CLOSEOUT_006_same_year_q1_and_abnormal_fiscal_periods_quarantined(self):
        """CLOSEOUT-006 2항 반례(CE2 수정 전 A2 → 수정 후 U): 동년 1분기 존재만으로 12개월 확정 금지 + 분할/합병/장기공백 격리."""
        m1 = os.path.join(self.d, "m1_c006_fy")
        shutil.copytree(self.args[1], m1)
        ci_p = os.path.join(m1, "company_info.json")
        ci = json.load(open(ci_p, encoding="utf-8"))
        ci["q1only"] = {"corp_code": "00000021", "stock_code": "000021", "acc_mt": "12"}
        ci["spinoff"] = {"corp_code": "00000022", "stock_code": "000022", "acc_mt": "12"}
        ci["gapco"] = {"corp_code": "00000023", "stock_code": "000023", "acc_mt": "12"}
        w(ci_p, ci)
        fp_p = os.path.join(m1, "filings_periodic.json")
        fp = json.load(open(fp_p, encoding="utf-8"))
        # q1only: has 2020.03 Q1 + 2020.12 annual, NO prior annual and NO period_start -> must be quarantined!
        fp["q1only"] = [["20200515000001", "20200515", "분기보고서 (2020.03)"], ["20210330000002", "20210330", "사업보고서 (2020.12)"]]
        # spinoff: source filing reports period_start 2020-07-01 (6-month short spin-off FY) -> SHORT_FISCAL_PERIOD
        fp["spinoff"] = [["20210330000003", "20210330", "사업보고서 (2020.12)"]]
        # gapco: 2017.12 -> 2019.12 (24m gap, missing 2018.12, no period_start) -> ABNORMAL_FISCAL_PERIOD_GAP
        fp["gapco"] = [["20180330000004", "20180330", "사업보고서 (2017.12)"], ["20200330000005", "20200330", "사업보고서 (2019.12)"]]
        w(fp_p, fp)
        with gzip.open(os.path.join(m1, "fshist", "q1only.json.gz"), "wt") as fh:
            json.dump({"2020_11011": {"rcept_no": "20210330000002", "fs": "CFS", "cur": "KRW", "std": {"CIS|ifrs-full_Revenue": [100, None, None]}}}, fh)
        with gzip.open(os.path.join(m1, "fshist", "spinoff.json.gz"), "wt") as fh:
            json.dump({"2020_11011": {"rcept_no": "20210330000003", "fs": "CFS", "cur": "KRW", "period_start": "2020-07-01", "std": {"CIS|ifrs-full_Revenue": [100, None, None]}}}, fh)
        with gzip.open(os.path.join(m1, "fshist", "gapco.json.gz"), "wt") as fh:
            json.dump({"2019_11011": {"rcept_no": "20200330000005", "fs": "CFS", "cur": "KRW", "std": {"CIS|ifrs-full_Revenue": [100, None, None]}}}, fh)
        target = os.path.join(self.d, "c006_fy.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), target,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], self.args[5],
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(target, read_only=True) as con:
            self.assertEqual(con.execute("SELECT grade, grade_reason, pit_eligible FROM fact_version WHERE corp_key='00000021'").fetchall(),
                             [("U", "UNCONFIRMED_INITIAL_FISCAL_LENGTH", False)])
            self.assertEqual(con.execute("SELECT grade, grade_reason, pit_eligible FROM fact_version WHERE corp_key='00000022'").fetchall(),
                             [("U", "SHORT_FISCAL_PERIOD", False)])
            self.assertEqual(con.execute("SELECT grade, grade_reason, pit_eligible FROM fact_version WHERE corp_key='00000023'").fetchall(),
                             [("U", "ABNORMAL_FISCAL_PERIOD_GAP", False)])

    def test_P0_01_fake_hash_fake_quote_and_negation_rejected(self):
        """CLOSEOUT-007 P0-01: Well-formed fake SHA-256, absent file, hash mismatch, absent quote, and negated quote are all rejected."""
        import hashlib
        neg_doc = os.path.join(self.d, "evidence_negated.html")
        neg_bytes = "<html><body>당사는 독점규제법상 지주회사가 아니다. 일반 제조업을 영위한다.</body></html>".encode("utf-8")
        with open(neg_doc, "wb") as fh:
            fh.write(neg_bytes)
        neg_sha = hashlib.sha256(neg_bytes).hexdigest()

        non_hold_doc = os.path.join(self.d, "evidence_non_holding.html")
        nh_bytes = "<html><body>당사는 2018사업연도 정기주주총회를 개최하였습니다.</body></html>".encode("utf-8")
        with open(non_hold_doc, "wb") as fh:
            fh.write(nh_bytes)
        nh_sha = hashlib.sha256(nh_bytes).hexdigest()

        base = {
            "stock_code": "000004", "holding_from_period": "2018-12-31", "holding_known_from": "2019-04-30",
            "evidence_rcept_no": "20190401000100", "evidence_corp_code": "00000004",
            "evidence_filed_date": "2019-04-01",
        }
        cases = [
            ("fake_hash_no_file", {**base, "evidence_quote": "가짜 지주회사 근거", "evidence_sha256": "a" * 64, "evidence_source_path": ""}, "MISSING_SOURCE_FILE"),
            ("nonexistent_file", {**base, "evidence_quote": "지주회사 전환", "evidence_sha256": "a" * 64, "evidence_source_path": "missing.html"}, "MISSING_SOURCE_FILE"),
            ("real_file_fake_hash", {**base, "evidence_quote": "지주회사 전환 및 지분법이익 매출 포함", "evidence_sha256": "f" * 64, "evidence_source_path": os.path.basename(self.hold_doc)}, "SHA256_MISMATCH"),
            ("quote_absent_in_doc", {**base, "evidence_quote": "원문에 없는 지주회사 문구", "evidence_sha256": self.hold_sha, "evidence_source_path": os.path.basename(self.hold_doc)}, "QUOTE_NOT_FOUND"),
            ("negated_quote", {**base, "evidence_quote": "지주회사가 아니다", "evidence_sha256": neg_sha, "evidence_source_path": os.path.basename(neg_doc)}, "QUOTE_SEMANTIC_REJECTED"),
            ("non_holding_quote", {**base, "evidence_quote": "정기주주총회를 개최하였습니다", "evidence_sha256": nh_sha, "evidence_source_path": os.path.basename(non_hold_doc)}, "QUOTE_SEMANTIC_REJECTED"),
        ]
        for label, row, exp_status in cases:
            with self.subTest(case=label):
                hp = os.path.join(self.d, f"p001_{label}.csv")
                pl.DataFrame([row]).write_csv(hp)
                tg = os.path.join(self.d, f"p001_{label}.duckdb")
                subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), tg,
                                self.args[0], self.args[1], self.args[2], self.args[3], self.args[4], hp,
                                os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
                with duckdb.connect(tg, read_only=True) as con:
                    got = con.execute("SELECT holding_known_from, holding_known_basis, holding_verification_status FROM entity WHERE stock_code='000004'").fetchall()
                    self.assertEqual(got, [(None, "UNVERIFIED_EVIDENCE_RECEIPT", exp_status)])

    def test_P0_02_pit_vs_research_eligible_revenue_separation(self):
        """CLOSEOUT-007 P0-02: Raw PIT preserves unconfirmed revenue, while research_eligible_value_asof excludes unconfirmed revenue without using ex-post holding list."""
        # At 2019-06-01, hco (00000004) has verified holding_known_from=2019-04-01 -> HOLDING_EXCLUDED;
        # At 2019-03-01, hco has 2017-12-31 revenue with entity_class='UNCONFIRMED' -> kept in strict_value_asof, NOT auto-approved in research_eligible_value_asof.
        self.assertEqual(
            self.q("SELECT count(*) FROM strict_value_asof('2019-03-01') WHERE corp_key='00000004' AND item_std='ifrs-full_Revenue'"),
            [(1,)],
        )
        self.assertEqual(
            self.q("SELECT count(*) FROM research_eligible_value_asof('2019-03-01') WHERE corp_key='00000004' AND item_std='ifrs-full_Revenue'"),
            [(0,)],
        )
        # Non-revenue item (ProfitLoss) for aco (00000001) remains in research_eligible_value_asof even when entity_class is UNCONFIRMED
        self.assertGreater(
            self.q("SELECT count(*) FROM research_eligible_value_asof('2020-06-01') WHERE corp_key='00000001' AND item_std='ifrs-full_ProfitLoss'")[0][0],
            0,
        )
        # When a verified legal_observation confirms GENERAL before t, revenue IS research-eligible
        target = os.path.join(self.d, "p002_general.duckdb")
        shutil.copy2(self.store, target)
        with duckdb.connect(target) as con:
            con.execute("INSERT INTO legal_observation VALUES ('00000004', '20180402000099', '2018-04-02', '2018-04-02', 'GENERAL', 'e' || repeat('0', 63))")
            # At 2019-03-01 (before holding_known_from 2019-04-01), 00000004 is CONFIRMED_OPERATING -> revenue approved!
            self.assertEqual(
                con.execute("SELECT revenue_comparability_status FROM entity_class_asof('2019-03-01') WHERE corp_code='00000004'").fetchall(),
                [("CONFIRMED_OPERATING",)],
            )
            self.assertEqual(
                con.execute("SELECT count(*) FROM research_eligible_value_asof('2019-03-01') WHERE corp_key='00000004' AND item_std='ifrs-full_Revenue'").fetchall(),
                [(1,)],
            )
            # At 2019-06-01 (after holding_known_from 2019-04-01), holding takes precedence -> HOLDING_EXCLUDED!
            self.assertEqual(
                con.execute("SELECT revenue_comparability_status FROM entity_class_asof('2019-06-01') WHERE corp_code='00000004'").fetchall(),
                [("HOLDING_EXCLUDED",)],
            )
            self.assertEqual(
                con.execute("SELECT count(*) FROM research_eligible_value_asof('2019-06-01') WHERE corp_key='00000004' AND item_std='ifrs-full_Revenue'").fetchall(),
                [(0,)],
            )

    def test_P1_02_company_info_est_dt_mutation_and_period_length_basis(self):
        """CLOSEOUT-007 P1-02: Mutating latest company_info.est_dt does NOT affect past PIT; DIRECT_SOURCE_PERIOD is separated from PRIOR_ANNUAL_12M_INTERVAL."""
        # 1. Verify period_length_basis distinguishes DIRECT_SOURCE_PERIOD (2017 with period_start) vs PRIOR_ANNUAL_12M_INTERVAL (2018 without period_start)
        bases = dict(self.q("SELECT period_end, period_length_basis FROM fact_version WHERE corp_key='00000004' AND source='api_latest'"))
        self.assertEqual(bases["2017-12-31"], "DIRECT_SOURCE_PERIOD")
        self.assertEqual(bases["2018-12-31"], "PRIOR_ANNUAL_12M_INTERVAL")
        # 2. Mutate latest company_info.json est_dt -> must NOT change past fact_version / strict_value_asof!
        m1 = os.path.join(self.d, "m1_p102_est")
        shutil.copytree(self.args[1], m1)
        ci_p = os.path.join(m1, "company_info.json")
        ci = json.load(open(ci_p, encoding="utf-8"))
        ci["hco"]["est_dt"] = "20180601"
        w(ci_p, ci)
        tg = os.path.join(self.d, "p102_est.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), tg,
                        self.args[0], m1, self.args[2], self.args[3], self.args[4], self.args[5],
                        os.path.join(self.d, "guards_s.duckdb")], check=True, capture_output=True)
        with duckdb.connect(tg, read_only=True) as con:
            got = con.execute("SELECT period_end, grade, pit_eligible, period_length_basis FROM fact_version WHERE corp_key='00000004' AND source='api_latest' ORDER BY period_end").fetchall()
            self.assertEqual(got, [
                ("2017-12-31", "A2", True, "DIRECT_SOURCE_PERIOD"),
                ("2018-12-31", "A2", True, "PRIOR_ANNUAL_12M_INTERVAL"),
            ])

    def test_P1_01_exact_store_reproducibility_verifier_and_positive_controls(self):
        """CLOSEOUT-007 P1-01: Exact typed EXCEPT ALL verifier passes on identical builds, resumes from checkpoints, and detects value/NULL/dup/macro diffs."""
        import verify_store_reproducibility as V
        s_b = self.make_store("p101_b.duckdb", acct=False, mixed=False)
        st_dir = os.path.join(self.d, "p101_state")
        res1 = V.verify_stores(self.store, s_b, state_dir=st_dir, large_threshold=5)
        self.assertTrue(res1["passed"], res1)
        self.assertEqual(res1["total_diff_rows"], 0)
        self.assertTrue(res1["views_match"] and res1["macros_match"])
        # Resume from saved checkpoints
        res2 = V.verify_stores(self.store, s_b, state_dir=st_dir, large_threshold=5)
        self.assertTrue(res2["passed"])
        # Positive controls: value diff, NULL diff, duplicate row, macro diff
        for ctl in ("value", "null", "dup", "macro"):
            with self.subTest(control=ctl):
                mut = os.path.join(self.d, f"p101_ctl_{ctl}.duckdb")
                shutil.copy2(s_b, mut)
                with duckdb.connect(mut) as con:
                    if ctl == "value":
                        con.execute("UPDATE fact_version SET value = value + 1 WHERE corp_key='00000004' AND period_end='2017-12-31'")
                    elif ctl == "null":
                        con.execute("UPDATE fact_version SET amend_tags = NULL WHERE corp_key='00000004' AND period_end='2017-12-31'")
                    elif ctl == "dup":
                        con.execute("INSERT INTO filing SELECT * FROM filing LIMIT 1")
                    elif ctl == "macro":
                        con.execute("DROP MACRO research_eligible_value_asof")
                r = V.verify_stores(self.store, mut, large_threshold=5)
                self.assertFalse(r["passed"], f"Positive control {ctl} was not detected!")


if __name__ == "__main__":
    unittest.main()
