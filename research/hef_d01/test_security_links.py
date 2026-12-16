"""DB-024 법인-증권 연결 근거(security_links.py) 단위 시험 — 표준 라이브러리만 쓴다(저장소 없이 실행 가능)."""
import csv
import json
import os
import shutil
import tempfile
import unittest

import security_links as S

SHA = "a" * 64


def doc(corp, stock, vf, known, vt="", role="PRIMARY", ref="doc#1"):
    return {"corp_code": corp, "stock_code": stock, "security_role": role, "valid_from": vf, "valid_to": vt, "known_at": known,
            "acquired_at": "", "evidence_type": "DATED_DOCUMENT", "evidence_ref": ref, "evidence_sha256": SHA}


class TestSecurityLinks(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_kst_date_requires_offset(self):
        self.assertEqual(S.kst_date("2026-12-01T17:42:02+09:00"), "2026-12-01")
        self.assertEqual(S.kst_date("2026-12-01T16:00:00+00:00"), "2026-12-02")  # UTC 16시 = KST 다음 날 01시
        self.assertIsNone(S.kst_date("2026-12-01T17:42:02"))                    # 시간대 없음 → 근거 아님
        self.assertIsNone(S.kst_date(None))
        self.assertIsNone(S.kst_date("not-a-time"))

    def test_snapshot_rows_never_backdate(self):
        ci = {"a": {"corp_code": "00000001", "stock_code": "000001", "seen_at": "2026-12-01T17:42:02+09:00"},
              "b": {"corp_code": "00000002", "stock_code": "000002"},          # seen_at 없음
              "c": {"corp_code": "00000003", "stock_code": ""}}                  # 비상장(종목코드 없음)
        rows, rej = S.snapshot_rows(ci)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["valid_from"], r["known_at"], r["valid_to"]), ("2026-12-01", "2026-12-01", ""))
        self.assertEqual(r["evidence_ref"], "company_info.json#a")
        self.assertIsNone(S.validate(r))
        self.assertEqual([x["reason"] for x in rej], ["SNAPSHOT_WITHOUT_OBSERVATION_TIME"])

    def test_row_fingerprint_independent_of_other_rows(self):
        a = {"a": {"corp_code": "00000001", "stock_code": "000001", "seen_at": "2026-12-01T17:42:02+09:00"}}
        b = dict(a, z={"corp_code": "00000009", "stock_code": "000009", "seen_at": "2026-12-01T17:42:02+09:00"})
        self.assertEqual(S.snapshot_rows(a)[0][0]["evidence_sha256"], S.snapshot_rows(b)[0][0]["evidence_sha256"])

    def test_validate_rejects_bad_rows(self):
        ok = doc("00000001", "000001", "2015-01-01", "2015-01-01")
        self.assertIsNone(S.validate(ok))
        cases = {
            "BAD_CORP_CODE": dict(ok, corp_code="1"), "BAD_STOCK_CODE": dict(ok, stock_code="1"),
            "BAD_SECURITY_ROLE": dict(ok, security_role="X"), "BAD_EVIDENCE_TYPE": dict(ok, evidence_type="GUESS"),
            "MISSING_EVIDENCE_REF": dict(ok, evidence_ref=" "), "MISSING_EVIDENCE_SHA256": dict(ok, evidence_sha256=""),
            "BAD_DATE": dict(ok, valid_from="2015-13-01"), "EMPTY_OR_REVERSED_INTERVAL": dict(ok, valid_to="2015-01-01"),
            "SNAPSHOT_BACKDATED_OR_BOUNDED": dict(ok, evidence_type="CURRENT_SNAPSHOT", valid_from="2010-01-01"),
        }
        for why, row in cases.items():
            with self.subTest(why=why):
                self.assertEqual(S.validate(row), why)

    def test_episodes_chain_transfer_but_split_relisting(self):
        krx = [{"stock_code": "A00001", "start": "2010-01-01", "end": "2015-05-01"},   # 이전상장: 끝 == 다음 시작 → 한 episode
               {"stock_code": "A00001", "start": "2015-05-01", "end": ""},
               {"stock_code": "B00002", "start": "2010-01-01", "end": "2016-05-09"},   # 폐지 후 재상장 → 별개 episode
               {"stock_code": "B00002", "start": "2024-03-13", "end": ""}]
        eps = S.krx_episodes(krx)
        self.assertEqual(eps["A00001"], [("2010-01-01", None)])
        self.assertEqual(eps["B00002"], [("2010-01-01", "2016-05-09"), ("2024-03-13", None)])

    def test_resolve_clips_to_episode_and_flags_conflict_known_at_publication(self):
        eps = S.krx_episodes([{"stock_code": "000004", "start": "2010-01-01", "end": "2020-01-01"},
                              {"stock_code": "000004", "start": "2021-01-01", "end": ""}])
        rows = S.resolve([doc("00000004", "000004", "2010-01-01", "2010-01-01", ref="d1"),                     # 열린 끝 → 폐지일로 닫힘
                          doc("00000004", "000004", "2012-01-01", "2012-01-01", vt="2022-01-01", ref="d2"),    # 공개 뒤 폐지 → 충돌 아님
                          doc("00000004", "000004", "2015-01-01", "2021-06-01", vt="2022-01-01", ref="d3")],   # 이미 끝난 구간을 넘는 주장
                         eps)
        by = {r["evidence_ref"]: r for r in rows}
        self.assertEqual((by["d1"]["valid_to"], by["d1"]["valid_to_basis"], by["d1"]["interval_conflict"]), ("2020-01-01", "KRX_EPISODE_END", False))
        self.assertEqual((by["d2"]["valid_to"], by["d2"]["interval_conflict"]), ("2020-01-01", False))
        self.assertEqual((by["d3"]["valid_to"], by["d3"]["interval_conflict"]), ("2020-01-01", True))

    def test_resolve_later_snapshot_supersedes_earlier(self):
        snap = lambda corp, stock, day, ref: dict(doc(corp, stock, day, day, ref=ref), evidence_type="CURRENT_SNAPSHOT")
        rows = S.resolve([snap("00000001", "000001", "2015-01-01", "s1"), snap("00000001", "000777", "2020-06-02", "s2"),
                          snap("00000009", "000002", "2015-01-01", "s3"), snap("00000010", "000002", "2021-01-02", "s4")], {})
        by = {r["evidence_ref"]: r for r in rows}
        # 후속 관찰은 known_at < t 일 때부터 쓰이므로, 이전 연결은 관찰 다음 날 닫힌다(관찰 당일에 닫으면 당일 경계 누수·1일 공백).
        self.assertEqual((by["s1"]["valid_to"], by["s1"]["valid_to_basis"]), ("2020-06-03", "SUPERSEDED_BY_LATER_SNAPSHOT"))
        self.assertIsNone(by["s2"]["valid_to"])
        self.assertEqual(by["s3"]["valid_to"], "2021-01-03")                     # 같은 코드를 다른 법인이 나중에 가져감(코드 재사용)
        self.assertIsNone(by["s4"]["valid_to"])

    def test_resolve_is_order_independent_and_dedupes(self):
        rows = [doc("00000001", "000001", "2010-01-01", "2010-01-01", ref="x"), doc("00000002", "000002", "2011-01-01", "2011-01-01", ref="y")]
        a = S.resolve(rows + rows[:1], {})
        b = S.resolve(list(reversed(rows)), {})
        self.assertEqual(a, b)
        self.assertEqual(len(a), 2)

    def test_append_snapshot_is_append_only_and_idempotent(self):
        ci = os.path.join(self.d, "company_info.json")
        led = os.path.join(self.d, "ledger.csv")
        json.dump({"a": {"corp_code": "00000001", "stock_code": "000001", "seen_at": "2015-01-01T09:00:00+09:00"}}, open(ci, "w"))
        self.assertEqual(S.append_snapshot(led, ci)["appended"], 1)
        first = open(led, "rb").read()
        self.assertEqual(S.append_snapshot(led, ci)["appended"], 0)              # 같은 관찰은 다시 넣지 않는다
        self.assertEqual(open(led, "rb").read(), first)
        json.dump({"a": {"corp_code": "00000001", "stock_code": "000777", "seen_at": "2020-06-02T09:00:00+09:00"}}, open(ci, "w"))
        self.assertEqual(S.append_snapshot(led, ci)["appended"], 1)
        after = open(led, "rb").read()
        self.assertTrue(after.startswith(first))
        rows, bad = S.load_ledger(led)
        self.assertEqual(([r["stock_code"] for r in rows], bad), (["000001", "000777"], []))

    def test_load_ledger_rejects_and_keeps_reason(self):
        led = os.path.join(self.d, "ledger.csv")
        with open(led, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=S.LEDGER_COLS)
            w.writeheader()
            w.writerow(doc("00000001", "000001", "2010-01-01", "2010-01-01"))
            w.writerow(dict(doc("00000002", "000002", "2010-01-01", "2010-01-01"), evidence_sha256=""))
        rows, bad = S.load_ledger(led)
        self.assertEqual(len(rows), 1)
        self.assertEqual([(b["line"], b["reason"]) for b in bad], [(3, "MISSING_EVIDENCE_SHA256")])


if __name__ == "__main__":
    unittest.main()
