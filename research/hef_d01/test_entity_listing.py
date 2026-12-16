"""DB-024 후속(DB024-02 선택 '날짜 있는 근거'): 법인 상장 시장 시점 근거(XBRL DEI) 시험 E01~E12. 모두 합성 자료다(실데이터 아님).

법인 상장 시장 관찰은 종목코드가 없는 법인 단위 근거다. security_link 를 만들지 않고, t 이전에 알려진 증권 연결 근거가 하나도 없는
법인의 상장 여부를 판단하는 데만 쓴다. 관찰은 접수일 다음 날부터 보이고(known_at < t), 나이 MAX_AGE_DAYS 를 넘으면 쓰지 않는다.
  E01 접수일 당일은 안 보이고 다음 날부터 보임, 종목코드는 붙지 않음, 판단 근거 ENTITY_XBRL_DEI
  E02 나이 한도 당일까지 쓰고 하루 넘으면 안 씀
  E03 나중 관찰이 기타법인이면 상장 아님, 그 전 시점은 상장
  E04 같은 날 서로 다른 시장 관찰 → CONFLICT, 상장 아님
  E05 증권 연결 근거가 알려진 법인은 KRX 경로만(KRX 폐지를 법인 관찰로 되살리지 않음)
  E06 보류(HELD) 법인은 법인 관찰이 있어도 상장 아님
  E07 형식이 어긋난 원장 행(접수번호 날짜 불일치 등)은 적재 때 거절, 쓰지 않음
  E08 원장 없음 = 빈 원장 = 기존 동작(모든 PIT 조회 행 동일)
  E09 원천 절단(원장을 t 로 자름) 저장소와 전체 저장소의 t 시점 조회 동일
  E10 누수 검사: 법인 경로 표본 누수 0, 법인 경로 양성 대조 모두 감지, 음성 대조 미감지
  E11 XBRL 읽기는 대상 태그만(개인 연락처 태그 값은 결과에 없음), 고유번호 불일치 거절
  E12 국문·영문 시장 구분 불일치 → UNKNOWN
"""
import argparse
import csv
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta

import duckdb

import entity_listing_evidence as elx
import final_sample_leak_check as L
import prefix_invariance as P
import test_db024
import test_store
from test_db024 import DEFAULT_KRX, doc

HERE = os.path.dirname(os.path.abspath(__file__))
T = "2019-06-01"
CORP = "00000004"


def day(t, k):
    return (date.fromisoformat(t) - timedelta(days=k)).isoformat()


def obs(corp, known, mc, i=0, reject="", rcept=None):
    r = {c: "" for c in elx.LEDGER_COLS}
    r.update(corp_code=corp, market_class=mc, known_at=known, rcept_no=rcept or known.replace("-", "") + f"{i:06d}",
             observed_period_end="", report_kind="합성", evidence_type=elx.EVIDENCE_TYPE,
             evidence_ref=f"synthetic:{corp}:{known}:{i}", evidence_sha256=test_db024.SHA, reject_reason=reject)
    return r


class TestEntityListing(unittest.TestCase):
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

    src = test_db024.TestDB024.src
    q = staticmethod(test_db024.TestDB024.q)
    n = test_db024.TestDB024.n

    def ledger(self, s, rows, name="entity_listing_ledger.csv"):
        p = os.path.join(s["root"], name)
        elx.write_ledger(rows, p)
        return p

    def build(self, s, eledger=None, name="store.duckdb"):
        store = os.path.join(s["root"], name)
        cmd = [sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), store, self.l2, s["m1"], self.g3, self.g4,
               self.fv, self.hold, self.guards, s["krx"], s["ledger"]] + ([eledger] if eledger else [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return store

    def basis(self, st, corp, t):
        return self.q(st, "SELECT listing_basis, market_class FROM listed_entities_asof(?) WHERE corp_code=?", [t, corp])

    def listed_n(self, st, corp, t):
        return self.n(st, "strict_listed_value_asof", corp, t)

    def test_E01_visible_only_after_receipt_day(self):
        known = "2019-01-10"
        s = self.src("e01", strip_seen=True)
        st = self.build(s, self.ledger(s, [obs(CORP, known, "KOSPI")]))
        self.assertEqual(self.basis(st, CORP, known), [])
        nxt = "2019-01-11"
        self.assertEqual(self.basis(st, CORP, nxt), [("ENTITY_XBRL_DEI", "KOSPI")])
        self.assertEqual(self.q(st, "SELECT stock_code, security_link_status FROM filing_entities_asof(?) WHERE corp_code=?", [nxt, CORP]),
                         [(None, "NO_LINK_EVIDENCE_AT_ASOF")])
        self.assertEqual(self.listed_n(st, CORP, known), 0)
        self.assertEqual(self.listed_n(st, CORP, nxt), self.n(st, "strict_value_asof", CORP, nxt))
        self.assertEqual(self.n(st, "research_eligible_listed_value_asof", CORP, nxt), self.n(st, "research_eligible_value_asof", CORP, nxt))
        self.assertEqual(self.q(st, "SELECT entity_listing_mode LIKE 'XBRL_DEI_LEDGER:%', entity_listing_max_age_days FROM store_meta"),
                         [(True, elx.MAX_AGE_DAYS)])

    def test_E02_staleness_boundary(self):
        s = self.src("e02", strip_seen=True)
        st = self.build(s, self.ledger(s, [obs(CORP, day(T, elx.MAX_AGE_DAYS), "KOSDAQ")]))
        self.assertEqual(self.basis(st, CORP, T), [("ENTITY_XBRL_DEI", "KOSDAQ")])
        nxt = (date.fromisoformat(T) + timedelta(days=1)).isoformat()
        self.assertEqual(self.basis(st, CORP, nxt), [])
        self.assertGreater(self.listed_n(st, CORP, T), 0)
        self.assertEqual(self.listed_n(st, CORP, nxt), 0)

    def test_E03_later_other_overrides(self):
        s = self.src("e03", strip_seen=True)
        st = self.build(s, self.ledger(s, [obs(CORP, "2018-08-14", "KOSPI"), obs(CORP, "2019-03-29", "OTHER", 1)]))
        self.assertEqual(self.basis(st, CORP, "2019-03-29"), [("ENTITY_XBRL_DEI", "KOSPI")])
        self.assertEqual(self.basis(st, CORP, "2019-03-30"), [])
        self.assertEqual(self.q(st, "SELECT market_class FROM entity_listing_asof(?) WHERE corp_code=?", ["2019-03-30", CORP]), [("OTHER",)])
        self.assertEqual(self.listed_n(st, CORP, T), 0)

    def test_E04_same_day_conflict(self):
        s = self.src("e04", strip_seen=True)
        st = self.build(s, self.ledger(s, [obs(CORP, "2019-03-29", "KOSPI"), obs(CORP, "2019-03-29", "KOSDAQ", 1)]))
        self.assertEqual(self.q(st, "SELECT market_class, evidence_rows FROM entity_listing_asof(?) WHERE corp_code=?", [T, CORP]), [("CONFLICT", 2)])
        self.assertEqual(self.basis(st, CORP, T), [])

    def test_E05_security_evidence_takes_precedence(self):
        krx = [("000001", "2015-01-01", "2020-06-01"), ("000002", "2010-01-01", ""), ("000004", "2010-01-01", "2019-05-01"),
               ("000005", "2010-01-01", "")]
        s = self.src("e05", strip_seen=True, krx=krx, ledger_rows=[doc(CORP, "000004", "2010-01-01", "2010-01-01")])
        st = self.build(s, self.ledger(s, [obs(CORP, "2019-05-20", "KOSPI"), obs("00000005", "2019-05-20", "KOSPI")]))
        self.assertEqual(self.basis(st, CORP, "2019-04-30"), [("SECURITY_KRX", None)])
        self.assertEqual(self.basis(st, CORP, T), [])            # KRX 폐지 확인된 증권을 법인 관찰로 되살리지 않음
        self.assertEqual(self.listed_n(st, CORP, T), 0)
        self.assertEqual(self.basis(st, "00000005", T), [("ENTITY_XBRL_DEI", "KOSPI")])   # 증권 근거 없는 법인만 법인 경로

    def test_E06_held_stays_out(self):
        s = self.src("e06", strip_seen=True, ledger_rows=[
            doc(CORP, "000004", "2010-01-01", "2010-01-01"), doc("00000005", "000004", "2010-01-01", "2010-01-01")])
        st = self.build(s, self.ledger(s, [obs(CORP, "2019-05-20", "KOSPI"), obs("00000005", "2019-05-20", "KOSDAQ")]))
        for corp in (CORP, "00000005"):
            self.assertEqual(self.q(st, "SELECT security_link_status FROM filing_entities_asof(?) WHERE corp_code=?", [T, corp]), [("HELD",)])
            self.assertEqual(self.basis(st, corp, T), [])
            self.assertEqual(self.listed_n(st, corp, T), 0)

    def test_E07_malformed_rows_rejected_at_load(self):
        s = self.src("e07", strip_seen=True)
        rows = [obs(CORP, "2019-05-20", "KOSPI", rcept="20190517000001"),          # 접수번호 날짜 ≠ known_at
                obs("00000005", "2019-05-20", "KOSPI", reject="CORP_CODE_MISMATCH"),  # 추출 때 거절
                obs("00000002", "2019-05-20", "NYSE")]                              # 모르는 구분
        st = self.build(s, self.ledger(s, rows))
        self.assertEqual(self.q(st, "SELECT entity_listing_load_rejects FROM store_meta"), [(2,)])
        self.assertEqual(self.q(st, "SELECT count(*) FROM entity_listing_observation WHERE reject_reason IS NULL"), [(0,)])
        self.assertEqual(self.q(st, "SELECT count(*) FROM entity_listing_asof(?)", [T]), [(0,)])
        self.assertEqual(self.q(st, "SELECT count(*) FROM listed_entities_asof(?) WHERE listing_basis='ENTITY_XBRL_DEI'", [T]), [(0,)])

    def test_E08_absent_equals_empty_equals_legacy(self):
        s = self.src("e08", ledger_rows=[doc(CORP, "000004", "2010-01-01", "2010-01-01")])
        a = self.build(s, None, "none.duckdb")
        b = self.build(s, self.ledger(s, []), "empty.duckdb")
        self.assertEqual(self.q(a, "SELECT entity_listing_mode FROM store_meta"), [("NONE",)])
        for t in ("2019-06-01", "2027-01-05"):
            res = test_db024.TestDB024.diff(self, a, b, t, "e08")
            self.assertEqual(P.diff_total(res), 0, res)
            self.assertEqual(self.q(a, "SELECT DISTINCT listing_basis FROM listed_entities_asof(?) ORDER BY 1", [t]),
                             self.q(a, "SELECT 'SECURITY_KRX' FROM listed_corps_asof(?) LIMIT 1", [t]))

    def test_E09_prefix_truncation(self):
        s = self.src("e09", strip_seen=True)
        rows = [obs(CORP, "2018-08-14", "KOSPI"), obs(CORP, "2019-03-29", "KOSPI", 1), obs(CORP, "2019-08-14", "OTHER", 2),
                obs("00000005", "2019-06-01", "KOSDAQ"), obs("00000005", "2019-06-02", "KOSDAQ", 1)]
        led = self.ledger(s, rows)
        full = self.build(s, led)
        ns = argparse.Namespace(l2=self.l2, m1=s["m1"], g3=self.g3, g4=self.g4, fv=self.fv, hold=self.hold, guards=self.guards,
                                krx=s["krx"], link_ledger=s["ledger"], entity_ledger=led)
        res = P.run(HERE, full, os.path.join(s["root"], "prefix"), ["2019-06-01", "2019-06-02", "2019-08-15"], ns)
        self.assertEqual(res["total_diff_rows"], 0, res)
        self.assertEqual(res["controls_undetected"], [])
        st = res["asof"]["2019-06-01"]["source_truncation"]["entity_ledger"]
        self.assertEqual(st, [5, 2])
        self.assertGreater(res["asof"]["2019-06-01"]["queries"]["listed_entities_asof"]["rows_full"], 0)

    def test_E10_leak_check_entity_path(self):
        s = self.src("e10", strip_seen=True)
        st = self.build(s, self.ledger(s, [obs(CORP, "2019-03-29", "KOSPI"), obs("00000005", "2019-03-29", "KOSDAQ")]))
        res = L.run_check(st, [T, "2019-03-29"], ctl_t=T)
        self.assertEqual(res["total_leaks"], 0, res["asof"])
        self.assertGreater(res["asof"][T]["pit_rows"], 0)
        pc = res["positive_controls"]
        ent = {k: v for k, v in pc.items() if "__entity_" in k or k.startswith("entity_path_")}
        self.assertEqual(len(ent), 12, ent)
        self.assertTrue(all(v == 1 for v in ent.values()), ent)
        self.assertEqual(res["controls_undetected"], [])
        # 합성 자료에 비어 있는 사후 원장 때문에 생략되는 대조(QC·격리 이력)는 이 시험의 대상이 아니다. 연결·상장 관련 대조는 생략되면 안 된다.
        self.assertFalse([k for k in res["controls_skipped"] if k in ("leak_not_listed_asof", "leak_link_not_known_asof") or "__entity_" in k or k.startswith("entity_path_")], res["controls_skipped"])
        # 누수를 일부러 만든 저장소(법인 관찰이 t 당일)에서는 실제 표본 검사가 잡는다: 매크로 경계를 하루 당긴 사본
        bad = os.path.join(s["root"], "bad.duckdb")
        shutil.copy2(st, bad)
        with duckdb.connect(bad) as con:
            con.execute("UPDATE entity_listing_observation SET known_at = ?, rcept_no = ? WHERE corp_code = ?", [T, T.replace("-", "") + "000000", CORP])
            d = con.execute("SELECT macro_definition FROM duckdb_functions() WHERE function_name='entity_listing_asof'").fetchone()[0]
            con.execute("DROP MACRO TABLE entity_listing_asof")
            con.execute("CREATE MACRO entity_listing_asof(t) AS TABLE " + d.replace("(known_at < t)", "(known_at <= t)"))
        res_bad = L.run_check(bad, [T], ctl_t=T)
        self.assertGreater(res_bad["asof"][T]["leak_not_listed_asof"], 0)

    def test_E11_reads_only_whitelisted_tags(self):
        x = ('<xbrli:xbrl><dart-gcd:EntityCentralIndexKey contextRef="c">00000004</dart-gcd:EntityCentralIndexKey>'
             '<dart-gcd:DomesticExchange xml:lang="ko" contextRef="c">유가증권시장상장법인</dart-gcd:DomesticExchange>'
             '<dart-gcd:DomesticExchange xml:lang="en" contextRef="c">Listed Company on KRX Stock Market</dart-gcd:DomesticExchange>'
             '<dart-gcd:ContactPersonnelEmail contextRef="c">synthetic-should-not-appear@example.invalid</dart-gcd:ContactPersonnelEmail>'
             '</xbrli:xbrl>')
        dei = elx.parse_dei(x)
        self.assertEqual(sorted(dei), sorted(elx.TAGS))
        self.assertNotIn("synthetic-should-not-appear", repr(dei))
        ok = elx.observation(CORP, "20190329000001", "20190329", "2018.12", "사업보고서", "r", "h", dei)
        self.assertEqual((ok["market_class"], ok["reject_reason"], ok["known_at"]), ("KOSPI", "", "2019-03-29"))
        self.assertNotIn("synthetic-should-not-appear", repr(ok))
        bad = elx.observation("00000005", "20190329000001", "20190329", "2018.12", "사업보고서", "r", "h", dei)
        self.assertEqual((bad["market_class"], bad["reject_reason"]), ("UNKNOWN", "CORP_CODE_MISMATCH"))
        late = elx.observation(CORP, "20190329000001", "20190401", "2018.12", "사업보고서", "r", "h", dei)
        self.assertEqual(late["reject_reason"], "RECEIPT_DATE_MISMATCH")
        none = elx.observation(CORP, "20190329000001", "20190329", "2018.12", "사업보고서", "r", "h", None)
        self.assertEqual(none["reject_reason"], "NO_XBRL_INSTANCE")

    def test_E12_ko_en_disagreement_unknown(self):
        self.assertEqual(elx.market_class("코스닥시장상장법인", "Listed Company on KRX Stock Market"), "UNKNOWN")
        self.assertEqual(elx.market_class("기타법인", "Unlisted Company"), "OTHER")
        self.assertEqual(elx.market_class("코넥스시장상장법인", "Listed Company on KONEX Market"), "KONEX")
        self.assertEqual(elx.market_class("", "Listed Company on KOSDAQ Market"), "KOSDAQ")
        self.assertNotIn("KONEX", elx.LISTED_CLASSES)


if __name__ == "__main__":
    unittest.main()
