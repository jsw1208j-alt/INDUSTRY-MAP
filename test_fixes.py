"""tools/fixes.py · digest.py 학습 기록 테스트 (인터넷 없이 돈다)"""
import copy
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import digest as D  # noqa: E402
import fixes as X  # noqa: E402

COS = {"skh": {"name": "SK하이닉스"}, "sec": {"name": "삼성전자"}}
CHAINS = {"chains": [{"id": "hbm"}]}


def store():
    return {"chains": {"hbm": [
        {"id": "f1", "text": "SK하이닉스의 3분기 영업이익이 10조원을 넘었다.", "companies": ["skh"], "date": "2026-11-01",
         "status": "single", "outlets": 1, "sources": [{"name": "연합뉴스", "url": "https://e.com/a"}],
         "tone": "up", "why": "이익이 크게 늘었다", "impact": [{"co": "skh", "dir": "up", "sup": "up"}],
         "window_from": "2026-11-01T00:00:00Z", "window_to": "2026-11-01T02:00:00Z"},
        {"id": "f2", "text": "삼성전자가 새 공장을 짓기로 했다고 밝혔다.", "companies": ["sec"], "date": "2026-11-02",
         "status": "single", "outlets": 1, "sources": [{"name": "한국경제", "url": "https://e.com/b"}]}]}}


class Apply(unittest.TestCase):
    def test_retract(self):
        st = {"data/digest.json": store(), "data/digest_month.json": store()}
        log, errs = X.apply(st, [{"id": "f2", "action": "retract", "reason": "같은 일을 다룬 사실이 따로 있음"}], COS, CHAINS)
        self.assertEqual(errs, [])
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0]["action"], log[0]["before"]["text"]), ("retract", "삼성전자가 새 공장을 짓기로 했다고 밝혔다."))
        for s in st.values():
            self.assertEqual([f["id"] for f in s["chains"]["hbm"]], ["f1"])

    def test_edit_marks_keeps_id(self):
        st = {"data/digest.json": store()}
        log, errs = X.apply(st, [{"id": "f1", "action": "edit", "reason": "번지는 방향이 지나침",
                                  "set": {"impact": [{"co": "skh", "dir": "up"}]}}], COS, CHAINS)
        self.assertEqual(errs, [])
        f = st["data/digest.json"]["chains"]["hbm"][0]
        self.assertEqual((f["id"], f["impact"], f["tone"], f["window_to"]), ("f1", [{"co": "skh", "dir": "up"}], "up", "2026-11-01T02:00:00Z"))
        self.assertEqual(log[0]["before"]["impact"], [{"co": "skh", "dir": "up", "sup": "up"}])
        self.assertEqual(log[0]["after"]["impact"], [{"co": "skh", "dir": "up"}])

    def test_edit_text_needs_evidence(self):
        st = {"data/digest.json": store()}
        bad = [{"id": "f1", "action": "edit", "reason": "숫자 고침", "set": {"text": "SK하이닉스의 3분기 영업이익이 11조원을 넘었다."},
                "sources": [{"name": "연합뉴스", "url": "https://e.com/a", "evidence": "영업이익 10조 돌파"}]}]
        log, errs = X.apply(st, bad, COS, CHAINS)
        self.assertTrue(any("근거에 없는 숫자" in e for e in errs))
        self.assertEqual(log, [])
        self.assertEqual(st["data/digest.json"]["chains"]["hbm"][0]["text"], store()["chains"]["hbm"][0]["text"])   # 그대로

    def test_edit_text_ok(self):
        st = {"data/digest.json": store()}
        good = [{"id": "f1", "action": "edit", "reason": "숫자를 잘못 옮김", "set": {"text": "SK하이닉스의 3분기 영업이익이 11조원을 넘었다."},
                 "sources": [{"name": "연합뉴스", "url": "https://e.com/a", "evidence": "영업이익 11조 돌파"},
                             {"name": "한국경제", "url": "https://e.com/c", "evidence": "3분기 영업익 11조"}]}]
        log, errs = X.apply(st, good, COS, CHAINS)
        self.assertEqual(errs, [])
        f = st["data/digest.json"]["chains"]["hbm"][0]
        self.assertEqual((f["id"], f["status"], f["outlets"]), ("f1", "confirmed", 2))
        self.assertNotIn("evidence", json.dumps(f, ensure_ascii=False))

    def test_all_or_nothing(self):
        st = {"data/digest.json": store()}
        log, errs = X.apply(st, [{"id": "f2", "action": "retract", "reason": "중복"}, {"id": "nope", "action": "retract", "reason": "x"},
                                 {"id": "f1", "action": "edit"}], COS, CHAINS)
        self.assertEqual(len(errs), 2)
        self.assertEqual(log, [])
        self.assertEqual(len(st["data/digest.json"]["chains"]["hbm"]), 2)

    def test_mark_changes(self):
        a, b = store(), store()
        b["chains"]["hbm"][0]["tone"] = "mixed"
        b["chains"]["hbm"][1]["tone"] = "up"                  # 처음 붙인 표시는 고침이 아니다
        b["chains"]["hbm"][1]["why"] = "공장 투자"
        rows = X.mark_changes(a, b, "r", "test")
        self.assertEqual([r["id"] for r in rows], ["f1"])
        self.assertEqual((rows[0]["before"]["tone"], rows[0]["after"]["tone"]), ("up", "mixed"))

    def test_append(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            X.append([{"id": "a"}], p, at="2026-11-01T00:00:00Z")
            X.append([{"id": "b"}], p, at="2026-11-02T00:00:00Z")
            log = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual([r["id"] for r in log["rows"]], ["b", "a"])          # 최근 것 먼저
            self.assertEqual(X.append([], p), 0)


class Train(unittest.TestCase):
    def test_rows_and_log(self):
        text = "SK하이닉스의 3분기 영업이익이 10조원을 넘었다."
        draft = {"chains": {"hbm": [{"text": text, "cluster_ids": ["c1", "zz"]}, {"text": "떨어진 사실"}]}}
        ok = [{"chain": "hbm", "id": D.fact_id("hbm", text), "text": text, "companies": ["skh"], "status": "single", "outlets": 1,
               "sources": [{"name": "연합뉴스", "url": "https://e.com/a"}], "tone": "up"}]
        news = {"chains": {"hbm": [{"id": "c1", "articles": [{"title": "하이닉스 영업익 10조", "source": "연합뉴스", "tier": 1, "link": "x"}]}]}}
        now = dt.datetime(2026, 11, 30, 16, 0, tzinfo=dt.timezone.utc)      # 한국 시간 12월 1일
        rows = D.train_rows(draft, ok, news, "recent", now)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["input"], [{"title": "하이닉스 영업익 10조", "source": "연합뉴스", "tier": 1}])
        self.assertEqual(rows[0]["fact"]["sources"], ["연합뉴스"])
        self.assertNotIn("evidence", json.dumps(rows, ensure_ascii=False))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(D.train_log(rows, now, d), 1)
            self.assertEqual(D.train_log(copy.deepcopy(rows), now, d), 0)        # 같은 id 는 한 번만
            self.assertTrue((Path(d) / "2026-12.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
