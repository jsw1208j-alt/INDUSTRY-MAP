"""HEF-T01 F-007: 분기 손익 판본 원장 (T02 PIT-004·005·006·007, 같은 시각 충돌, 기준 섞임, 추가 전용)"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import fin_ledger as FL  # noqa: E402


def fin(rows, src="dart", scope="연결", cur="KRW"):
    return {"src": src, "fs_word": scope, "cur": cur, "qhist": rows}


def q(p, f, ni, rev=1000.0, src=True):
    """src=True: 값을 실은 공시 식별자가 붙은 행 (build_cards 새 형식). False: 식별자 없는 옛 행"""
    r = {"p": p, "f": f, "ni": ni, "rev": rev}
    if src:
        r["src"] = ["dart:%s000001" % f.replace("-", "")]
    return r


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
        v = dict(self.b["cos"]["a"][0], content_hash="zzz", revision_id="other", x={"ni": 999, "rev": 1.0}, n=1)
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
                if v["basis"] == "published":
                    self.assertTrue(v["pinned"], cid)          # 식별자 없이 공시일 기준을 주장하지 않는다
                self.assertEqual(b["schema"], 2)
                self.assertNotIn(v["revision_id"], ids, cid)
                ids.add(v["revision_id"])



class SchemaTwo(unittest.TestCase):
    """HEF-T01 v1.3 FAIL 007-return-to-original · 007-first-seen, CEO 조건 3·5"""
    def setUp(self):
        self.b = {"schema": FL.SCHEMA, "cos": {}}

    def test_return_to_original_unique_ids(self):
        for d, ni in (("2026-05-20", 200), ("2026-06-01", 120), ("2026-07-01", 200)):
            FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", ni)]), d)
        vs = self.b["cos"]["a"]
        self.assertEqual(len({v["revision_id"] for v in vs}), 3)
        self.assertEqual(vs[0]["content_hash"], vs[2]["content_hash"])      # 내용은 같아도
        self.assertNotEqual(vs[0]["revision_id"], vs[2]["revision_id"])    # 판본은 다르다
        self.assertEqual(vs[2]["supersedes"], vs[1]["revision_id"])

    def test_first_seen_after_filing_not_backdated(self):
        """v1.3 반례: f=2025-03-20, 처음 본 날 s=2025-05-01 → 2025-04-01 공개 조회에 값이 나오면 안 된다"""
        r = dict(q("4Q24", "2025-03-20", 120), s="2025-05-01")
        FL.record(self.b, "a", fin([r]), "2025-05-01")
        self.assertEqual(FL.as_of(self.b, "a", "2025-04-01"), [])
        self.assertEqual(FL.as_of(self.b, "a", "2025-05-02")[0]["ni"], 120)

    def test_unpinned_first_version_is_first_seen(self):
        """식별자 없는 행은 공시일로 소급하지 않는다. 공시일은 evidence_at(연구 모드)에만"""
        FL.record(self.b, "a", fin([q("4Q24", "2025-03-20", 120, src=False)]), "2026-11-28")
        v = self.b["cos"]["a"][0]
        self.assertEqual((v["basis"], v["available_at"], v.get("evidence_at")), ("first_seen", "2026-11-28", "2025-03-20"))
        self.assertEqual(FL.as_of(self.b, "a", "2025-04-01"), [])
        self.assertEqual(FL.as_of(self.b, "a", "2025-04-01", mode="evidence")[0]["ni"], 120)

    def test_source_date_mismatch_excluded(self):
        r = q("1Q26", "2026-05-14", 200)
        r["src"] = ["dart:20260301000001"]                         # 접수일보다 이른 공시만 → 날짜와 원천 불일치
        FL.record(self.b, "a", fin([r]), "2026-05-20")
        why = {}
        self.assertEqual(FL.as_of(self.b, "a", "2026-06-01", why=why), [])
        self.assertEqual(why, {"SOURCE_DATE_MISMATCH": 1})

    def test_later_corrected_prior_report_moves_publication(self):
        """2Q 단독 = 반기 누적 − 1Q 누적. 1Q 보고서가 2Q 뒤에 정정됐으면 그 값은 정정일부터"""
        r = q("2Q26", "2026-08-14", 300)
        r["src"] = ["dart:20260814000001", "dart:20260920000001"]
        FL.record(self.b, "a", fin([r]), "2026-09-25")
        v = self.b["cos"]["a"][0]
        self.assertEqual((v["published_at"], v["basis"]), ("2026-09-20", "published"))
        self.assertEqual(FL.as_of(self.b, "a", "2026-09-01"), [])

    def test_scope_mixed_and_period_mismatch(self):
        r = dict(q("2Q26", "2026-08-14", 300), fs="혼합", per="2026/11012")
        r2 = dict(q("3Q26", "2026-11-14", 300), per="2026/11012")    # 반기 보고서인데 3분기로 붙음
        FL.record(self.b, "a", fin([r]), "2026-08-20")
        FL.record(self.b, "b", fin([r2]), "2026-11-20")
        self.assertEqual(self.b["cos"]["a"][0]["chk"], ["ACCOUNTING_SCOPE_MISMATCH"])
        self.assertEqual(self.b["cos"]["b"][0]["chk"], ["PERIOD_MISMATCH"])
        why = {}
        self.assertEqual(FL.as_of(self.b, "b", "2026-12-01", why=why), [])
        self.assertEqual(why, {"PERIOD_MISMATCH": 1})

    def test_sec_period_and_source(self):
        r = {"p": "3Q25", "f": "2025-10-30", "ni": 1, "rev": 2, "end": "2025-09-27",
             "src": ["sec:0000320193-25-000079@2025-10-30"]}
        FL.record(self.b, "a", fin([r], src="sec", cur="USD"), "2025-11-01")
        v = self.b["cos"]["a"][0]
        self.assertEqual((v["pinned"], v["chk"], v["basis"]), (True, [], "published"))

    def test_restore_vs_future_injection(self):
        """CEO 조건 5: 미래 공시 주입은 어느 모드도 못 바꾸고, 원본 복원은 public 만 바꾼다(operational 불변)"""
        FL.record(self.b, "a", fin([q("1Q26", "2026-08-01", 150)]), "2026-08-05")       # 정정본만 있음
        day = "2026-06-01"
        base = {m: FL.as_of(self.b, "a", day, mode=m) for m in FL.MODES}
        fut = {"schema": FL.SCHEMA, "cos": copy.deepcopy(self.b["cos"])}
        FL.record(fut, "a", fin([q("1Q26", "2026-09-01", 151), q("2Q26", "2026-08-14", 9)]), "2026-09-02")
        for m in FL.MODES:
            self.assertEqual(FL.as_of(fut, "a", day, mode=m), base[m], m)
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200)]), "2026-12-01", change="restore")
        self.assertEqual(FL.as_of(self.b, "a", day)[0]["ni"], 200)                         # public: 복원된 원본
        self.assertEqual(FL.as_of(self.b, "a", day, mode="operational"), base["operational"])
        self.assertEqual(FL.as_of(self.b, "a", "2026-08-02")[0]["ni"], 150)              # 정정 뒤는 정정값 그대로
        n = len(self.b["cos"]["a"])
        FL.record(self.b, "a", fin([q("1Q26", "2026-05-14", 200, src=False)]), "2026-12-02", change="restore")
        self.assertEqual(len(self.b["cos"]["a"]), n)                                       # 식별자 없는 복원은 거부

    def test_migrate_v1(self):
        old = {"schema": 1, "cos": {"a": [
            {"p": "1Q26", "key": "dart|연결|KRW", "published_at": "2026-05-14", "ingested_at": "2026-11-28",
             "available_at": "2026-05-14", "basis": "published", "h": "aaa", "revision_id": "1Q26|dart|연결|KRW|aaa",
             "supersedes": None, "x": {"ni": 1}, "origin": "git", "n": 0},
            {"p": "1Q26", "key": "dart|연결|KRW", "published_at": "2026-05-14", "ingested_at": "2026-11-29",
             "available_at": "2026-11-29", "basis": "first_seen", "h": "bbb", "revision_id": "1Q26|dart|연결|KRW|bbb",
             "supersedes": "1Q26|dart|연결|KRW|aaa", "x": {"ni": 2}, "origin": "git", "n": 1}]}}
        new = FL.migrate(old)
        a, b = new["cos"]["a"]
        self.assertEqual((a["available_at"], a["evidence_at"], a["old_id"], a["pinned"]),
                         ("2026-11-28", "2026-05-14", "1Q26|dart|연결|KRW|aaa", False))
        self.assertEqual(b["supersedes"], a["revision_id"])
        self.assertNotIn("evidence_at", b)


if __name__ == "__main__":
    unittest.main()
