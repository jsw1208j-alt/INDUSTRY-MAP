"""DB-024 (= C008-01 / IA009-03) 법인-증권 연결 시점 복원 시험 A01~A09 + 합성 원천 절단 비교. 모두 합성 자료다(실데이터 아님).

법인(corp_code)·상장 증권·거래소 종목코드를 구분한다. 재무 사실은 법인에만 붙고, 종목코드 연결은 효력 구간과 알려진 날(known_at)을
따로 가진 근거로만 쓴다. 현재 스냅샷을 과거로 채우지 않는다.
  A01 정상 법인 1개 + 유효 증권 1개 → 정확히 한 번 연결
  A02 미래에 같은 종목코드를 다른 법인이 재사용해도 과거 법인·재무가 그대로
  A03 효력 시작·끝 경계 전/당일/후, 알려진 날 경계, KRX 상장 구간 끝 경계
  A04 한 법인의 보통주·우선주 → 재무 중복 0
  A05 as-of 이후에 나온 근거는 과거 연결을 보류(없음)로 둔다
  A06 유효 후보가 둘 이상이면 격리(임의 선택 없음), 구간 충돌 근거는 연결로 쓰이지 않음
  A07 미래 정정·철회·재제출이 과거 판본·표본·제외 사유를 바꾸지 않음
  A08 임시 사본에 '현재 종목코드 강제 주입'을 되살리면 새 시험이 정확한 이유(000777)로 실패
  A09 원천 순서를 바꾼 두 번의 깨끗한 생성이 정렬된 논리 행·키별 지문이 같음
"""
import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import duckdb

import final_sample_leak_check as L
import prefix_invariance as P
import security_links
import test_store

HERE = os.path.dirname(os.path.abspath(__file__))
SHA = hashlib.sha256(b"synthetic-db024-evidence").hexdigest()
KRX_COLS = ["stock_code", "start", "end", "start_known", "end_kind", "end_reason", "name"]
DEFAULT_KRX = [("000001", "2015-01-01", "2020-06-01"), ("000002", "2010-01-01", ""), ("000004", "2010-01-01", ""),
               ("000005", "2010-01-01", "")]
T_PAST = "2020-05-01"


def doc(corp, stock, vf, known, vt="", role="PRIMARY", ref=None):
    return {"corp_code": corp, "stock_code": stock, "security_role": role, "valid_from": vf, "valid_to": vt, "known_at": known,
            "acquired_at": "", "evidence_type": "DATED_DOCUMENT", "evidence_ref": ref or f"synthetic:{corp}:{stock}:{vf}:{known}",
            "evidence_sha256": SHA}


class TestDB024(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_store.TestStore.setUpClass()
        cls.ts = test_store.TestStore
        cls.d = tempfile.mkdtemp()
        cls.l2, cls.m1, cls.g3, cls.g4, cls.fv, cls.hold = cls.ts.args
        cls.guards = os.path.join(cls.ts.d, "guards_s.duckdb")

    @classmethod
    def tearDownClass(cls):
        test_store.TestStore.tearDownClass()
        shutil.rmtree(cls.d)

    # ---- 합성 원천 만들기
    def src(self, tag, *, ci_edit=None, strip_seen=False, krx=DEFAULT_KRX, ledger_rows=(), append_ci=True, fp_edit=None, base=None):
        root = os.path.join(self.d, tag)
        m1 = os.path.join(root, "m1")
        shutil.copytree(base["m1"] if base else self.m1, m1)
        cip = os.path.join(m1, "company_info.json")
        ci = json.load(open(cip, encoding="utf-8"))
        if strip_seen:
            for c in ci.values():
                c.pop("seen_at", None)
        if ci_edit:
            ci_edit(ci)
        json.dump(ci, open(cip, "w", encoding="utf-8"), ensure_ascii=False)
        if fp_edit:
            fpp = os.path.join(m1, "filings_periodic.json")
            fp = json.load(open(fpp, encoding="utf-8"))
            fp_edit(fp)
            json.dump(fp, open(fpp, "w", encoding="utf-8"), ensure_ascii=False)
        kd = os.path.join(root, "krx")
        os.makedirs(kd)
        for f in ("krx_identity_classes.csv", "krx_identity_review.csv"):
            shutil.copy2(os.path.join(self.ts.krx, f), os.path.join(kd, f))
        with open(os.path.join(kd, "krx_listing_intervals.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(KRX_COLS)
            for code, s, e in krx:
                w.writerow([code, s, e, "True", "OTHER" if e else "", "x" if e else "", "합성"])
        led = os.path.join(root, "security_link_ledger.csv")
        if base:
            shutil.copy2(base["ledger"], led)
        else:
            with open(led, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=security_links.LEDGER_COLS, lineterminator="\n")
                w.writeheader()
        if ledger_rows:
            with open(led, "a", newline="", encoding="utf-8") as fh:
                csv.DictWriter(fh, fieldnames=security_links.LEDGER_COLS, lineterminator="\n").writerows(ledger_rows)
        if append_ci:
            security_links.append_snapshot(led, cip)
        return {"m1": m1, "krx": kd, "ledger": led, "root": root}

    def build(self, s, code=HERE, name="store.duckdb"):
        store = os.path.join(s["root"], name)
        r = subprocess.run([sys.executable, "-W", "ignore", os.path.join(code, "build_store.py"), store, self.l2, s["m1"], self.g3, self.g4,
                            self.fv, self.hold, self.guards, s["krx"], s["ledger"]], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return store

    @staticmethod
    def q(store, sql, params=None):
        with duckdb.connect(store, read_only=True) as con:
            return con.execute(sql, params or []).fetchall()

    def status(self, store, corp, t):
        return self.q(store, "SELECT stock_code, security_link_status, security_hold_reason FROM filing_entities_asof(?) WHERE corp_code=?", [t, corp])

    def n(self, store, macro, corp, t):
        return self.q(store, f"SELECT count(*) FROM {macro}(?) WHERE corp_key=?", [t, corp])[0][0]

    def assert_no_dup(self, store, macro, t):
        k = "corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at"
        a = self.q(store, f"SELECT count(*), count(DISTINCT ({k})) FROM {macro}(?)", [t])[0]
        self.assertEqual(a[0], a[1], f"{macro}@{t} duplicated rows")

    def diff(self, sa, sb, t, tag):
        out = os.path.join(self.d, f"cmp_{tag}_{t}")
        os.makedirs(out, exist_ok=True)
        return P.compare(P.dump(sa, t, out, "a", require_listed=True), P.dump(sb, t, out, "b", require_listed=True))

    # ---- A01
    def test_A01_one_entity_one_security_linked_once(self):
        s = self.src("a01", strip_seen=True, ledger_rows=[doc("00000004", "000004", "2010-01-01", "2010-01-01")])
        st = self.build(s)
        t = "2019-06-01"
        self.assertEqual(self.q(st, "SELECT stock_code, security_role, hold_reason FROM security_link_asof(?) WHERE corp_code='00000004'", [t]),
                         [("000004", "PRIMARY", None)])
        self.assertEqual(self.status(st, "00000004", t), [("000004", "LINKED", None)])
        self.assertEqual(self.q(st, "SELECT count(*) FROM entity_class_asof(?) WHERE corp_code='00000004'", [t]), [(1,)])
        n_strict = self.n(st, "strict_value_asof", "00000004", t)
        self.assertGreater(n_strict, 0)
        self.assertEqual(self.n(st, "strict_listed_value_asof", "00000004", t), n_strict)
        self.assert_no_dup(st, "strict_listed_value_asof", t)
        # 근거가 없는 다른 법인은 재무가 남고 상장 표본에서만 보류된다
        self.assertEqual(self.status(st, "00000001", t), [(None, "NO_LINK_EVIDENCE_AT_ASOF", "NO_LINK_EVIDENCE_AT_ASOF")])
        self.assertGreater(self.n(st, "value_asof", "00000001", "2020-05-01"), 0)   # aco 의 첫 값은 2020-04-16 정정 공시
        self.assertEqual(self.status(st, "00000001", "2020-05-01"), [(None, "NO_LINK_EVIDENCE_AT_ASOF", "NO_LINK_EVIDENCE_AT_ASOF")])
        self.assertEqual(self.q(st, "SELECT link_evidence_mode FROM store_meta"), [("LEDGER+SNAPSHOT",)])

    # ---- A02
    def test_A02_future_code_reuse_leaves_past_entity_and_facts(self):
        krx = [("000001", "2015-01-01", "2020-06-01"), ("000002", "2010-01-01", ""), ("000004", "2010-01-01", "2020-01-01"),
               ("000005", "2010-01-01", "")]
        base = self.src("a02_base", krx=krx, ledger_rows=[doc("00000004", "000004", "2010-01-01", "2010-01-01")])
        sb = self.build(base)

        def reuse(ci):
            ci["hco"]["stock_code"] = ""                                  # 폐지된 법인은 현재 스냅샷에서 종목코드가 빠진다
            ci["newco"] = {"corp_code": "00000777", "stock_code": "000004", "acc_mt": "12", "seen_at": "2021-01-02T09:00:00+09:00"}
        mut = self.src("a02_mut", ci_edit=reuse, krx=krx + [("000004", "2021-01-01", "")], base=base)
        sm = self.build(mut)
        for t in ("2019-06-01", "2019-12-31"):
            res = self.diff(sb, sm, t, "a02")
            self.assertEqual(P.diff_total(res), 0, json.dumps({q: v.get("examples") for q, v in res.items()}, ensure_ascii=False)[:2000])
        self.assertEqual(self.status(sm, "00000004", "2019-06-01"), [("000004", "LINKED", None)])
        # 재사용 뒤: 000004 는 새 법인에만 연결, 옛 법인은 연결 없음. 옛 법인 재무는 삭제되지 않는다
        self.assertEqual(self.q(sm, "SELECT corp_code FROM security_link_asof('2021-06-01') WHERE stock_code='000004'"), [("00000777",)])
        self.assertEqual(self.status(sm, "00000004", "2021-06-01"), [(None, "NO_LINK_EVIDENCE_AT_ASOF", "NO_LINK_EVIDENCE_AT_ASOF")])
        q = "SELECT * FROM strict_value_asof('2021-06-01') WHERE corp_key='00000004' ORDER BY ALL"
        self.assertTrue(self.q(sb, q))
        self.assertEqual(self.q(sb, q), self.q(sm, q))

    # ---- A03
    def test_A03_interval_and_knowledge_boundaries(self):
        krx = [("000001", "2015-01-01", "2020-06-01"), ("000002", "2010-01-01", ""), ("000004", "2010-01-01", ""),
               ("000005", "2010-01-01", "2019-05-01")]
        s = self.src("a03", strip_seen=True, krx=krx, ledger_rows=[
            doc("00000004", "000004", "2019-03-01", "2019-02-01", vt="2019-09-01"),     # 효력 [2019-03-01, 2019-09-01)
            doc("00000002", "000002", "2019-01-01", "2019-03-01"),                      # 알려진 날 2019-03-01 (당일은 아직 모름)
            doc("00000005", "000005", "2010-01-01", "2010-01-01")])                     # KRX 상장 구간 끝 2019-05-01 에서 닫힘
        st = self.build(s)
        for t, exp in (("2019-02-28", "NO_LINK_EVIDENCE_AT_ASOF"), ("2019-03-01", "LINKED"), ("2019-08-31", "LINKED"),
                       ("2019-09-01", "NO_LINK_EVIDENCE_AT_ASOF"), ("2019-09-02", "NO_LINK_EVIDENCE_AT_ASOF")):
            with self.subTest(t=t):
                self.assertEqual(self.status(st, "00000004", t)[0][1], exp)
        cnt = lambda corp, t: self.q(st, "SELECT count(*) FROM security_link_asof(?) WHERE corp_code=?", [t, corp])[0][0]
        self.assertEqual((cnt("00000002", "2019-03-01"), cnt("00000002", "2019-03-02")), (0, 1))
        self.assertEqual((cnt("00000005", "2019-04-30"), cnt("00000005", "2019-05-01")), (1, 0))
        self.assertEqual(self.q(st, "SELECT valid_to, valid_to_basis FROM security_link WHERE corp_code='00000005'"), [("2019-05-01", "KRX_EPISODE_END")])

    # ---- A04
    def test_A04_common_and_preferred_no_duplicate_financials(self):
        krx = [("000001", "2015-01-01", "2020-06-01"), ("000002", "2010-01-01", ""), ("000004", "2010-01-01", "2019-05-01"),
               ("000045", "2010-01-01", ""), ("000005", "2010-01-01", "")]
        s = self.src("a04", strip_seen=True, krx=krx, ledger_rows=[
            doc("00000004", "000004", "2010-01-01", "2010-01-01"), doc("00000004", "000045", "2010-01-01", "2010-01-01", role="SECONDARY")])
        st = self.build(s)
        t = "2019-04-15"
        self.assertEqual(self.q(st, "SELECT stock_code, security_role, hold_reason FROM security_link_asof(?) WHERE corp_code='00000004' ORDER BY 1", [t]),
                         [("000004", "PRIMARY", None), ("000045", "SECONDARY", None)])
        self.assertEqual(self.status(st, "00000004", t), [("000004", "LINKED", None)])
        n_strict = self.n(st, "strict_value_asof", "00000004", t)
        self.assertGreater(n_strict, 0)
        self.assertEqual(self.n(st, "strict_listed_value_asof", "00000004", t), n_strict)   # 증권 2개여도 재무 행은 한 번
        self.assertEqual(self.n(st, "research_eligible_listed_value_asof", "00000004", t), self.n(st, "research_eligible_value_asof", "00000004", t))
        self.assert_no_dup(st, "strict_listed_value_asof", t)
        # 보통주 폐지 뒤 우선주만 남으면 주 증권이 없어 보류(임의로 우선주를 주 증권으로 삼지 않음). 재무는 남는다
        self.assertEqual(self.status(st, "00000004", "2019-06-01"), [(None, "HELD", "NO_PRIMARY_SECURITY")])
        self.assertEqual(self.n(st, "strict_listed_value_asof", "00000004", "2019-06-01"), 0)
        self.assertGreater(self.n(st, "strict_value_asof", "00000004", "2019-06-01"), 0)

    # ---- A05
    def test_A05_evidence_after_asof_keeps_past_link_on_hold(self):
        s = self.src("a05", strip_seen=True, ledger_rows=[doc("00000004", "000004", "2010-01-01", "2019-07-01")])
        st = self.build(s)
        self.assertEqual(self.status(st, "00000004", "2019-06-01"), [(None, "NO_LINK_EVIDENCE_AT_ASOF", "NO_LINK_EVIDENCE_AT_ASOF")])
        self.assertEqual(self.n(st, "strict_listed_value_asof", "00000004", "2019-06-01"), 0)
        self.assertGreater(self.n(st, "strict_value_asof", "00000004", "2019-06-01"), 0)
        self.assertEqual(self.status(st, "00000004", "2019-07-02"), [("000004", "LINKED", None)])
        self.assertGreater(self.n(st, "strict_listed_value_asof", "00000004", "2019-07-02"), 0)
        ns = argparse.Namespace(l2=self.l2, m1=s["m1"], g3=self.g3, g4=self.g4, fv=self.fv, hold=self.hold, guards=self.guards,
                                krx=s["krx"], link_ledger=s["ledger"])
        r = P.run(HERE, st, os.path.join(self.d, "a05_work"), ["2019-06-01", "2019-07-01", "2019-07-02"], ns)
        self.assertEqual(r["total_diff_rows"], 0, json.dumps({t: v["queries"] for t, v in r["asof"].items()}, ensure_ascii=False)[:2000])
        self.assertEqual(r["controls_undetected"], [])

    # ---- A06
    def test_A06_multiple_candidates_quarantined_no_pick(self):
        t = "2019-06-01"
        s1 = self.src("a06_two_codes", strip_seen=True, krx=DEFAULT_KRX + [("000044", "2010-01-01", "")], ledger_rows=[
            doc("00000004", "000004", "2010-01-01", "2010-01-01"), doc("00000004", "000044", "2010-01-01", "2010-01-01")])
        st1 = self.build(s1)
        self.assertEqual(self.status(st1, "00000004", t), [(None, "HELD", "MULTIPLE_PRIMARY_CANDIDATES")])
        self.assertEqual(self.n(st1, "strict_listed_value_asof", "00000004", t), 0)
        self.assertGreater(self.n(st1, "strict_value_asof", "00000004", t), 0)
        s2 = self.src("a06_two_corps", strip_seen=True, ledger_rows=[
            doc("00000004", "000004", "2010-01-01", "2010-01-01"), doc("00000005", "000004", "2010-01-01", "2010-01-01")])
        st2 = self.build(s2)
        for corp in ("00000004", "00000005"):
            self.assertEqual(self.status(st2, corp, t), [(None, "HELD", "SECURITY_CLAIMED_BY_MULTIPLE_CORPS")])
            self.assertEqual(self.n(st2, "strict_listed_value_asof", corp, t), 0)
        # 공개일에 이미 끝난 상장 구간을 넘는 주장(구간 충돌) → 근거 표에 표시되고, 어느 시점에도 연결로 쓰이지 않는다
        krx = [("000001", "2015-01-01", "2020-06-01"), ("000004", "2010-01-01", "2020-01-01")]
        s3 = self.src("a06_conflict", strip_seen=True, krx=krx, ledger_rows=[doc("00000004", "000004", "2015-01-01", "2021-06-01", vt="2022-01-01")])
        st3 = self.build(s3)
        self.assertEqual(self.q(st3, "SELECT interval_conflict, valid_to FROM security_link"), [(True, "2020-01-01")])
        for tt in ("2019-06-01", "2021-06-02", "2021-12-31", "2022-06-01"):
            self.assertEqual(self.status(st3, "00000004", tt)[0][1], "NO_LINK_EVIDENCE_AT_ASOF", tt)

    # ---- A07
    def test_A07_future_amend_withdraw_refile_keep_past(self):
        base = self.src("a07_base")
        sb = self.build(base)

        def fut(fp):
            fp["hco"] += [["20200301000009", "20200301", "[기재정정]사업보고서 (2018.12)"],
                          ["20200401000010", "20200401", "사업보고서 (2018.12) [철회]"],
                          ["20200501000011", "20200501", "사업보고서 (2018.12)"]]
            fp["aco"] += [["20210301000012", "20210301", "[미확인태그]사업보고서 (2018.12)"]]
        plus = self.src("a07_plus", fp_edit=fut)
        sp = self.build(plus)
        for t in ("2019-06-01", "2020-01-01", "2020-03-01"):
            res = self.diff(sb, sp, t, "a07")
            self.assertEqual(P.diff_total(res), 0, json.dumps({q: v.get("examples") for q, v in res.items()}, ensure_ascii=False)[:2000])
        q = "SELECT corp_key, period_end, scope, item_std, grade, grade_reason, pit_eligible FROM fact_version WHERE available_at < '2020-03-01' ORDER BY ALL"
        self.assertEqual(self.q(sb, q), self.q(sp, q))

    # ---- A08
    def test_A08_forced_current_code_injection_is_caught(self):
        bad = os.path.join(self.d, "a08_badcode")
        shutil.copytree(HERE, bad, ignore=shutil.ignore_patterns("__pycache__", "out", "*.duckdb"))
        p = os.path.join(bad, "build_store.py")
        code = open(p, encoding="utf-8").read()
        old = ("        SELECT corp_code, min(stock_code) AS stock_code FROM lk\n"
               "        WHERE security_role = 'PRIMARY' AND hold_reason IS NULL GROUP BY corp_code")
        self.assertIn(old, code)
        # 수정 전 결함 재현: 현재 스냅샷(entity) 의 종목코드를 과거 모든 시점에 강제로 붙인다
        open(p, "w", encoding="utf-8").write(code.replace(old, "        SELECT corp_code_561 AS corp_code, min(stock_code) AS stock_code FROM entity\n"
                                                               "        WHERE corp_code_561 IS NOT NULL GROUP BY corp_code_561"))

        def to777(ci):
            ci["aco"].update(stock_code="000777", seen_at="2020-06-02T09:00:00+09:00")
        krx = DEFAULT_KRX + [("000777", "2020-06-01", "")]
        for label, cd, expect_diff in (("good", HERE, False), ("bad", bad, True)):
            with self.subTest(code=label):
                base = self.src(f"a08_{label}_base", krx=krx)
                sb = self.build(base, code=cd)
                mut = self.src(f"a08_{label}_mut", ci_edit=to777, krx=krx, base=base)
                sm = self.build(mut, code=cd)
                res = self.diff(sb, sm, T_PAST, f"a08_{label}")
                if not expect_diff:
                    self.assertEqual(P.diff_total(res), 0)
                    continue
                self.assertGreater(P.diff_total(res), 0)
                ex = [e for q in ("filing_entities_asof", "entity_class_asof") for e in res[q]["examples"]]
                self.assertTrue(any(e[0] == "only_truncated" and "000777" in e for e in ex), ex)
                r = L.run_check(sm, [T_PAST], T_PAST)
                self.assertGreater(r["asof"][T_PAST]["leak_link_not_known_asof"], 0)

    # ---- A09
    def test_A09_reordered_sources_two_clean_builds_identical(self):
        rows = [doc("00000004", "000004", "2010-01-01", "2010-01-01"), doc("00000004", "000045", "2010-01-01", "2010-01-01", role="SECONDARY"),
                doc("00000002", "000002", "2012-01-01", "2016-01-01")]
        krx = DEFAULT_KRX + [("000045", "2010-01-01", "")]
        a = self.src("a09_a", krx=krx, ledger_rows=rows)

        def rev_ci(ci):
            items = list(ci.items())
            ci.clear()
            ci.update(reversed(items))

        def rev_fp(fp):
            items = [(k, list(reversed(v))) for k, v in fp.items()]
            fp.clear()
            fp.update(reversed(items))
        b = self.src("a09_b", krx=list(reversed(krx)), ledger_rows=list(reversed(rows)), ci_edit=rev_ci, fp_edit=rev_fp)
        sa, sb = self.build(a), self.build(b)
        sa2 = self.build(a, name="store2.duckdb")
        tables = [r[0] for r in self.q(sa, "SELECT table_name FROM duckdb_tables() ORDER BY 1") if r[0] != "store_meta"]
        self.assertIn("security_link", tables)

        def fp(store):
            out = {}
            with duckdb.connect(store, read_only=True) as con:
                for tb in tables:
                    rs = con.execute(f"SELECT * FROM {tb} ORDER BY ALL").fetchall()
                    out[tb] = (len(rs), hashlib.sha256(repr(rs).encode()).hexdigest())
                kf = {repr(r[:3]) + "|" + str(r[9]): hashlib.sha256(repr(r).encode()).hexdigest()
                      for r in con.execute("SELECT * FROM security_link ORDER BY ALL").fetchall()}
            return out, kf
        fa, fb, fa2 = fp(sa), fp(sb), fp(sa2)
        self.assertEqual(fa, fa2, "two clean builds of the same input differ")
        self.assertEqual(fa, fb, "reordered input changed logical rows")
        meta = "SELECT store_version, krx_included, link_evidence_mode FROM store_meta"
        self.assertEqual(self.q(sa, meta), self.q(sb, meta))
        for t in ("2019-06-01", "2020-12-31"):
            self.assertEqual(P.diff_total(self.diff(sa, sb, t, "a09")), 0)

    # ---- 합성 원천 절단 비교 (미래 사건 여러 개를 한 원천에 넣고, 시점별로 잘라 다시 만든 저장소와 비교)
    def test_prefix_truncated_rebuild_with_future_identity_events(self):
        krx = [("000001", "2015-01-01", "2020-06-01"), ("000777", "2020-06-01", ""), ("000002", "2010-01-01", ""),
               ("000004", "2010-01-01", "2020-01-01"), ("000004", "2021-01-01", ""), ("000005", "2010-01-01", "")]
        base = self.src("pfx_base", krx=krx, ledger_rows=[doc("00000005", "000005", "2010-01-01", "2019-07-01")])

        def events(ci):
            ci["aco"].update(stock_code="000777", seen_at="2020-06-02T09:00:00+09:00")
            ci["hco"]["stock_code"] = ""
            ci["newco"] = {"corp_code": "00000777", "stock_code": "000004", "acc_mt": "12", "seen_at": "2021-01-02T09:00:00+09:00"}

        def fut(fp):
            fp["hco"] += [["20200301000009", "20200301", "[기재정정]사업보고서 (2018.12)"]]
        full = self.src("pfx_full", ci_edit=events, fp_edit=fut, krx=krx, base=base)
        st = self.build(full)
        ns = argparse.Namespace(l2=self.l2, m1=full["m1"], g3=self.g3, g4=self.g4, fv=self.fv, hold=self.hold, guards=self.guards,
                                krx=full["krx"], link_ledger=full["ledger"])
        # 합성 자료의 첫 공시가 2018-04-02 라 그 이전 시점은 절단 원천이 비어 build_store 가 만들어지지 않는다(ISSUES DB024-OBS-02). 실데이터 4개 시점은 별도 실행.
        ts = ["2018-04-03", "2019-06-01", "2019-07-02", "2020-05-01", "2020-06-02", "2020-06-03", "2020-12-31", "2021-01-03", "2023-12-31", "2026-12-07"]
        r = P.run(HERE, st, os.path.join(self.d, "pfx_work"), ts, ns)
        self.assertEqual(r["total_diff_rows"], 0, json.dumps({t: {q: v.get("examples") for q, v in a["queries"].items()}
                                                              for t, a in r["asof"].items()}, ensure_ascii=False)[:3000])
        self.assertEqual(r["controls_undetected"], [])
        self.assertEqual(self.status(st, "00000001", "2020-05-01"), [("000001", "LINKED", None)])
        self.assertEqual(self.status(st, "00000001", "2020-06-03"), [("000777", "LINKED", None)])

    # ---- 후속 스냅샷 대체(SUPERSEDED_BY_LATER_SNAPSHOT)의 관찰 당일 경계
    #  KRX 상장 구간이 끝나지 않았는데 후속 스냅샷이 다른 종목코드를 D 에 관찰한 경우. 관찰은 known_at < t 일 때부터 쓰이므로
    #  t = D 당일에는 이전 연결이 그대로 보여야 하고(절단 저장소와 같음), t = D+1 부터 새 연결로 바뀌어야 한다(공백 없음).
    def test_supersede_same_day_boundary(self):
        krx = [("000001", "2015-01-01", ""), ("000777", "2020-06-01", ""), ("000002", "2010-01-01", ""),
               ("000004", "2010-01-01", ""), ("000005", "2010-01-01", "")]
        base = self.src("sup_base", krx=krx)

        def to777(ci):
            ci["aco"].update(stock_code="000777", seen_at="2020-06-02T09:00:00+09:00")
        full = self.src("sup_full", ci_edit=to777, krx=krx, base=base)
        st = self.build(full)
        ns = argparse.Namespace(l2=self.l2, m1=full["m1"], g3=self.g3, g4=self.g4, fv=self.fv, hold=self.hold, guards=self.guards,
                                krx=full["krx"], link_ledger=full["ledger"])
        ts = ["2020-06-01", "2020-06-02", "2020-06-03"]
        r = P.run(HERE, st, os.path.join(self.d, "sup_work"), ts, ns)
        self.assertEqual(r["total_diff_rows"], 0, json.dumps({t: {q: v.get("examples") for q, v in a["queries"].items()}
                                                              for t, a in r["asof"].items()}, ensure_ascii=False)[:3000])
        self.assertEqual(r["controls_undetected"], [])
        self.assertEqual(self.status(st, "00000001", "2020-06-02"), [("000001", "LINKED", None)])
        self.assertEqual(self.status(st, "00000001", "2020-06-03"), [("000777", "LINKED", None)])
        # 누수 검사: 고친 저장소는 0, 관찰 당일에 닫던 수정 전 코드로 만든 저장소는 1 이상. 대조(당일=1, 전날=0)도 확인.
        g = L.run_check(st, ["2020-06-02", "2020-06-03"], "2020-06-03")
        for t in ("2020-06-02", "2020-06-03"):
            self.assertEqual(g["asof"][t]["leak_link_closed_before_superseder_known"], 0)
        self.assertEqual(g["positive_controls"]["leak_link_closed_before_superseder_known__same_day"], 1)
        self.assertEqual(g["positive_controls"]["supersede_negative_day_before"], 1)
        bad = os.path.join(self.d, "sup_bad_code")
        shutil.copytree(HERE, bad, ignore=shutil.ignore_patterns("__pycache__", "out", "*.duckdb"))
        bp = os.path.join(bad, "security_links.py")
        code = open(bp, encoding="utf-8").read()
        old = 'closes = (date.fromisoformat(o["known_at"]) + timedelta(days=1)).isoformat()'
        self.assertIn(old, code)
        open(bp, "w", encoding="utf-8").write(code.replace(old, 'closes = o["known_at"]'))
        sb = self.build(full, code=bad, name="store_bad.duckdb")
        b = L.run_check(sb, ["2020-06-02"], "2020-06-02")
        self.assertGreater(b["asof"]["2020-06-02"]["leak_link_closed_before_superseder_known"], 0)


if __name__ == "__main__":
    unittest.main()
