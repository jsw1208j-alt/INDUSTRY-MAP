"""HEF-T01 F-007: 분기 손익 판본 원장 (T02 PIT-004·005·006·007, 같은 시각 충돌, 기준 섞임, 추가 전용)"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import fin_ledger as FL  # noqa: E402


def fin(rows, src="dart", scope="연결", cur="KRW"):
    return {"src": src, "fs_word": scope, "cur": cur, "qhist": rows}


def q(p, f, ni, rev=1000.0):
    return {"p": p, "f": f, "ni": ni, "rev": rev}


class Ledger(unittest.TestCase):
    def setUp(self):
        self.b = {"schema": FL.SCHEMA, "cos": {}}

    def test_first_version_published(self):
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-05-20")
        v = self.b["cos"]["a"][0]
        self.assertEqual((v["published_at"], v["available_at"], v["basis"], v["ingested_at"]),
                         ("2026-05-14", "2026-05-14", "published", "2026-05-20"))

    def test_pit004_future_restatement_keeps_original(self):
        """감사 반례 F-007: 최초 200, 같은 접수일로 나중에 120 → 과거 조회는 200 그대로 (예전엔 [] 로 사라짐)"""
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-05-20")
        before = FL.as_of(self.b, "a", "2026-06-01")
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 120)]), "2026-07-03")
        self.assertEqual(FL.as_of(self.b, "a", "2026-06-01"), before)
        self.assertEqual(before[0]["ni"], 200)
        later = FL.as_of(self.b, "a", "2026-07-04")
        self.assertEqual(later[0]["ni"], 120)                       # 처음 본 날 다음부터 새 값
        v2 = self.b["cos"]["a"][1]
        self.assertEqual((v2["basis"], v2["available_at"], v2["supersedes"]), ("first_seen", "2026-07-03", self.b["cos"]["a"][0]["revision_id"]))

    def test_restatement_new_filing_date(self):
        """정정공시(접수일이 늦음): 그 접수일부터 새 값, 그 전엔 원래 값"""
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-05-20")
        FL.record(self.b, "a", fin([q("1Q26", "2026-08-01", 150)]), "2026-08-05")
        self.assertEqual(FL.as_of(self.b, "a", "2026-07-01")[0]["ni"], 200)
        self.assertEqual(FL.as_of(self.b, "a", "2026-08-02")[0]["ni"], 150)
        self.assertEqual(self.b["cos"]["a"][1]["basis"], "published")

    def test_pit005_original_missing_holds(self):
        """처음 공시 값이 원장에 없고 정정값만 있으면, 정정 전 날짜에는 정정값을 대신 쓰지 않는다 (HOLD)"""
        FL.record(self.b, "a", fin([q("1Q26", "2026-08-01", 150)]), "2026-08-05")
        why = {}
        self.assertEqual(FL.as_of(self.b, "a", "2026-07-01", why=why), [])
        self.assertEqual(why, {"PIT_REVISION_MISSING": 1})

    def test_pit006_no_filing_date_not_recorded(self):
        n = FL.record(self.b, "a", fin([{"p": "1Q26", "ni": 1}]), "2026-05-20")
        self.assertEqual(n, 0)
        self.assertEqual(FL.as_of(self.b, "a", "2027-01-01"), [])

    def test_pit007_same_day_excluded(self):
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-05-20")
        self.assertEqual(FL.as_of(self.b, "a", "2026-05-14"), [])
        self.assertEqual(len(FL.as_of(self.b, "a", "2026-05-15")), 1)

    def test_append_only(self):
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-05-20")
        snap = copy.deepcopy(self.b["cos"]["a"][0])
        for d, ni in (("2026-06-01", 120), ("2026-07-01", 200), ("2026-08-01", 90)):
            FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", ni)]), d)
        self.assertEqual(self.b["cos"]["a"][0], snap)
        self.assertEqual(len(self.b["cos"]["a"]), 4)               # 200→120→200(되돌아감도 새 판본)→90
        self.assertEqual(FL.as_of(self.b, "a", "2026-07-02")[0]["ni"], 200)
        self.assertEqual(FL.as_of(self.b, "a", "2026-06-15")[0]["ni"], 120)
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 90)]), "2026-09-01")
        self.assertEqual(len(self.b["cos"]["a"]), 4)               # 지금 값과 같으면 덧붙이지 않음

    def test_same_time_conflict_holds(self):
        self.b["cos"]["a"] = []
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-05-20")
        v = dict(self.b["cos"]["a"][0], h="zzz", x={"ni": 999, "rev": 1.0}, n=1)
        self.b["cos"]["a"].append(v)
        why = {}
        self.assertEqual(FL.as_of(self.b, "a", "2026-06-01", why=why), [])
        self.assertEqual(why.get("PIT_REVISION_CONFLICT"), 1)

    def test_scope_not_mixed(self):
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)], scope="별도"), "2026-05-20")
        FL.record(self.b, "a", fin([q("2Q26", "2026-08-14", 300)], scope="연결"), "2026-08-20")
        rows = FL.as_of(self.b, "a", "2026-09-01")
        self.assertEqual([r["p"] for r in rows], ["2Q26"])         # 그날 최신 기준(연결)만
        self.assertEqual([r["p"] for r in FL.as_of(self.b, "a", "2026-06-01")], ["1Q26"])

    def test_operational_mode_uses_ingest(self):
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-09-01")      # 오늘 복원한 옛 공시
        self.assertEqual(len(FL.as_of(self.b, "a", "2026-06-01")), 1)                   # PUBLIC_PIT 연구용
        self.assertEqual(FL.as_of(self.b, "a", "2026-06-01", mode="operational"), [])   # 그때 운영 예측으로는 못 씀

    def test_order_and_duplicates_invariant(self):
        a = {"schema": FL.SCHEMA, "cos": {}}
        rows = [q("1Q26", "2026-05-14", 200), q("2Q26", "2026-08-14", 210)]
        FL.record(a, "a", fin(rows), "2026-09-01")
        b = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(b, "a", fin(list(reversed(rows)) + rows), "2026-09-01")
        for d in ("2026-06-01", "2026-09-02"):
            self.assertEqual(FL.as_of(a, "a", d), FL.as_of(b, "a", d))

    def test_real_ledger_shape(self):
        b = FL.load()
        if not b["cos"]:
            self.skipTest("원장 없음")
        for cid, vs in b["cos"].items():
            ids = set()
            for v in vs:
                self.assertLessEqual(v["published_at"], v["available_at"], cid)
                self.assertIn(v["basis"], ("published", "first_seen"))
                self.assertNotIn(v["revision_id"], ids, cid)
                ids.add(v["revision_id"])


if __name__ == "__main__":
    unittest.main()
