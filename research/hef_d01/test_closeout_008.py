"""HEF-D01-G5A CLOSEOUT-008 independent re-verification: new counterexamples.

Prefix invariance (prefix_invariance.py) keeps company_info.json whole in both the full and the truncated build,
so a future change in that file can never show up as a diff there. These tests change company_info.json the way a
real future event would and check that past PIT answers stay the same.

  1. future stock-code change of an existing firm (KRX gives the new code a listing interval that starts later)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import polars as pl

import prefix_invariance as P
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

    def _build(self, tag, m1, krx):
        out = os.path.join(self.d, tag)
        os.makedirs(out, exist_ok=True)
        store = os.path.join(out, "store.duckdb")
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "build_store.py"), store,
                        self.l2, m1, self.g3, self.g4, self.fv, self.hold, self.guards, krx],
                       check=True, capture_output=True)
        return store, out

    def _copy(self, tag):
        root = os.path.join(self.d, tag + "_src")
        m1 = os.path.join(root, "m1")
        krx = os.path.join(root, "krx")
        shutil.copytree(self.m1, m1)
        shutil.copytree(self.ts.krx, krx)
        return m1, krx

    def test_C008_01_future_stock_code_change_does_not_change_past_pit(self):
        """A firm listed as 000001 until 2020-06-01 later trades as 000777 (a future event).
        company_info.json is a current snapshot, so after the change it carries 000777.
        The 2020-05-01 answers (before the change) must not change: not the entity's code, not its listed-universe membership."""
        m1_a, krx_a = self._copy("c008_base")
        base, base_out = self._build("c008_base", m1_a, krx_a)
        pa = P.dump(base, T_PAST, base_out, "base", require_listed=True)

        m1_b, krx_b = self._copy("c008_mut")
        p = os.path.join(m1_b, "company_info.json")
        ci = json.load(open(p, encoding="utf-8"))
        ci["aco"]["stock_code"] = "000777"
        json.dump(ci, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        k = os.path.join(krx_b, "krx_listing_intervals.csv")
        df = pl.read_csv(k, schema_overrides={"stock_code": pl.String, "start": pl.String, "end": pl.String})
        ex = pl.DataFrame({"stock_code": ["000777"], "start": ["2020-06-01"], "end": [None], "start_known": [True],
                           "end_kind": [None], "end_reason": [None], "name": ["가"]})
        pl.concat([df, ex], how="diagonal_relaxed").write_csv(k)
        mut, mut_out = self._build("c008_mut", m1_b, krx_b)
        pb = P.dump(mut, T_PAST, mut_out, "mut", require_listed=True)

        res = P.compare(pa, pb)
        self.assertGreater(res["strict_listed_value_asof"]["rows_full"], 0, "fixture must have a listed PIT row at T_PAST")
        self.assertEqual(P.diff_total(res), 0, json.dumps(
            {q: {kk: v[kk] for kk in ("only_full", "only_truncated", "examples")} for q, v in res.items() if v.get("only_full") or v.get("only_truncated")},
            ensure_ascii=False)[:3000])


if __name__ == "__main__":
    unittest.main()
