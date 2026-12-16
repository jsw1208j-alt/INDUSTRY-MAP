"""HEF-D01-G5A CLOSEOUT-008 independent re-verification: new counterexamples.

Prefix invariance (prefix_invariance.py) keeps company_info.json whole in both the full and the truncated build,
so a future change in that file can never show up as a diff there. These tests change company_info.json the way a
real future event would and check that past PIT answers stay the same.

  1. future stock-code change of an existing firm (KRX gives the new code a listing interval that starts later)

DB-024 (2026-12-16) test-contract note — needs independent review:
  The original form of test 1 changed company_info.json with no observation time and passed no dated history. Under the C009
  frozen rule ("기존 스냅샷을 과거로 소급 금지") an undated current snapshot is not evidence for any past date, so that form can
  only pass by back-dating. Test 1 now models the real operating flow: the collector stamps each snapshot with seen_at, and every
  observation is appended to an append-only security-link ledger (security_links.py). The undated / falsified forms are kept as
  companion tests (1b, 1c) that assert the safe outcome: the past link is held or absent, never the future code, and the firm's
  financial facts stay.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import duckdb
import polars as pl

import prefix_invariance as P
import security_links
import test_store

HERE = os.path.dirname(os.path.abspath(__file__))
T_PAST = "2020-05-01"


class TestCloseout008(unittest.TestCase):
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

    def _build(self, tag, m1, krx, ledger=None):
        out = os.path.join(self.d, tag)
        os.makedirs(out, exist_ok=True)
        store = os.path.join(out, "store.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), store,
                        self.l2, m1, self.g3, self.g4, self.fv, self.hold, self.guards, krx] + ([ledger] if ledger else []),
                       check=True, capture_output=True)
        return store, out

    def _copy(self, tag):
        root = os.path.join(self.d, tag + "_src")
        m1 = os.path.join(root, "m1")
        krx = os.path.join(root, "krx")
        shutil.copytree(self.m1, m1)
        shutil.copytree(self.ts.krx, krx)
        return m1, krx

    def _mutate_to_777(self, m1, krx, seen_at=None):
        p = os.path.join(m1, "company_info.json")
        ci = json.load(open(p, encoding="utf-8"))
        ci["aco"]["stock_code"] = "000777"
        if seen_at is not None:
            ci["aco"]["seen_at"] = seen_at
        json.dump(ci, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        k = os.path.join(krx, "krx_listing_intervals.csv")
        df = pl.read_csv(k, schema_overrides={"stock_code": pl.String, "start": pl.String, "end": pl.String})
        ex = pl.DataFrame({"stock_code": ["000777"], "start": ["2020-06-01"], "end": [None], "start_known": [True],
                           "end_kind": [None], "end_reason": [None], "name": ["가"]})
        pl.concat([df, ex], how="diagonal_relaxed").write_csv(k)
        return p

    def _diff_msg(self, res):
        return json.dumps({q: {kk: v[kk] for kk in ("only_full", "only_truncated", "examples")} for q, v in res.items()
                           if v.get("only_full") or v.get("only_truncated")}, ensure_ascii=False)[:3000]

    def test_C008_01_future_stock_code_change_does_not_change_past_pit(self):
        """A firm listed as 000001 until 2020-06-01 later trades as 000777 (a future event).
        company_info.json is a current snapshot, so after the change it carries 000777, stamped with the time it was observed
        (2020-06-02). Every observation is appended to the security-link ledger, so the 2015 observation of 000001 survives.
        The 2020-05-01 answers (before the change) must not change: not the entity's code, not its listed-universe membership."""
        m1_a, krx_a = self._copy("c008_base")
        ledger_a = os.path.join(self.d, "c008_base_src", "security_link_ledger.csv")
        security_links.append_snapshot(ledger_a, os.path.join(m1_a, "company_info.json"))
        base, base_out = self._build("c008_base", m1_a, krx_a, ledger_a)
        pa = P.dump(base, T_PAST, base_out, "base", require_listed=True)

        m1_b, krx_b = self._copy("c008_mut")
        ci_b = self._mutate_to_777(m1_b, krx_b, seen_at="2020-06-02T09:00:00+09:00")
        ledger_b = os.path.join(self.d, "c008_mut_src", "security_link_ledger.csv")
        shutil.copy2(ledger_a, ledger_b)
        before = open(ledger_b, "rb").read()
        r = security_links.append_snapshot(ledger_b, ci_b)
        self.assertEqual(r["appended"], 1)
        self.assertTrue(open(ledger_b, "rb").read().startswith(before), "ledger must be append-only")
        mut, mut_out = self._build("c008_mut", m1_b, krx_b, ledger_b)
        pb = P.dump(mut, T_PAST, mut_out, "mut", require_listed=True)

        res = P.compare(pa, pb)
        self.assertGreater(res["strict_listed_value_asof"]["rows_full"], 0, "fixture must have a listed PIT row at T_PAST")
        self.assertEqual(P.diff_total(res), 0, self._diff_msg(res))
        with duckdb.connect(mut, read_only=True) as con:
            q = "SELECT stock_code, security_link_status FROM filing_entities_asof(?) WHERE corp_code='00000001'"
            self.assertEqual(con.execute(q, [T_PAST]).fetchall(), [("000001", "LINKED")])
            # the new code is used only after it was observed
            self.assertEqual(con.execute(q, ["2020-06-02"]).fetchall(), [(None, "NO_LINK_EVIDENCE_AT_ASOF")])
            self.assertEqual(con.execute(q, ["2020-06-03"]).fetchall(), [("000777", "LINKED")])

    def test_C008_01b_unstamped_overwrite_is_held_never_relinked(self):
        """Companion: the snapshot is overwritten with 000777 but keeps the old observation time (falsified history: it claims
        000777 was already observed in 2015). With the ledger, the firm then has two primary-code candidates known before
        T_PAST → held with a reason; no arbitrary pick, never 000777 before it existed, financial facts kept."""
        m1_a, krx_a = self._copy("c008b_base")
        ledger = os.path.join(self.d, "c008b_base_src", "security_link_ledger.csv")
        security_links.append_snapshot(ledger, os.path.join(m1_a, "company_info.json"))
        m1_b, krx_b = self._copy("c008b_mut")
        self._mutate_to_777(m1_b, krx_b)
        mut, _ = self._build("c008b_mut", m1_b, krx_b, ledger)
        with duckdb.connect(mut, read_only=True) as con:
            self.assertEqual(con.execute("SELECT stock_code, security_link_status, security_hold_reason FROM filing_entities_asof(?) "
                                         "WHERE corp_code='00000001'", [T_PAST]).fetchall(), [(None, "HELD", "MULTIPLE_PRIMARY_CANDIDATES")])
            self.assertEqual(con.execute("SELECT count(*) FROM strict_listed_value_asof(?) WHERE corp_key='00000001'", [T_PAST]).fetchone()[0], 0)
            self.assertGreater(con.execute("SELECT count(*) FROM strict_value_asof(?) WHERE corp_key='00000001'", [T_PAST]).fetchone()[0], 0)

    def test_C008_01c_undated_snapshot_without_ledger_blocks_not_backdates(self):
        """Companion: the original C008 form — no observation time anywhere, no ledger. There is no dated evidence for any
        past link, so the firm has no link at T_PAST (blocked, reason recorded); the current code is never back-filled and
        the firm's financial facts stay in strict_value_asof."""
        m1_b, krx_b = self._copy("c008c_mut")
        p = self._mutate_to_777(m1_b, krx_b)
        ci = json.load(open(p, encoding="utf-8"))
        for c in ci.values():
            c.pop("seen_at", None)
        json.dump(ci, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        mut, _ = self._build("c008c_mut", m1_b, krx_b)
        with duckdb.connect(mut, read_only=True) as con:
            self.assertEqual(con.execute("SELECT stock_code, security_link_status, security_hold_reason FROM filing_entities_asof(?) "
                                         "WHERE corp_code='00000001'", [T_PAST]).fetchall(),
                             [(None, "NO_LINK_EVIDENCE_AT_ASOF", "NO_LINK_EVIDENCE_AT_ASOF")])
            self.assertEqual(con.execute("SELECT count(*) FROM strict_listed_value_asof(?)", [T_PAST]).fetchone()[0], 0)
            self.assertGreater(con.execute("SELECT count(*) FROM strict_value_asof(?) WHERE corp_key='00000001'", [T_PAST]).fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT count(*) FROM security_link").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT DISTINCT reason FROM security_link_rejected").fetchall(), [("SNAPSHOT_WITHOUT_OBSERVATION_TIME",)])


if __name__ == "__main__":
    unittest.main()
