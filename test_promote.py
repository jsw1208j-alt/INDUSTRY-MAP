"""단독 보도 자동 승격 테스트 (tools/promote.py, digest.py confirms, spreadrules.apply_confirms) — 인터넷 없이 돈다"""
import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import promote as P  # noqa: E402
import spreadrules as S  # noqa: E402
import digest as D  # noqa: E402

NOW = "2026-11-21T01:00:00Z"


def fact(i, text, cos, day, names, status="single"):
    return {"id": i, "text": text, "companies": cos, "date": day, "status": status, "chain": "ship",
            "sources": [{"name": n, "url": "https://example.com/" + n} for n in names]}


class Promote(unittest.TestCase):
    def test_dart_after_report(self):
        f = fact("a", "한화오션이 VLCC 2척을 3642억원에 수주했다.", ["ocean"], "2026-11-18", ["단독일보"])
        rows = {"r1": {"co": "ocean", "kind": "수주", "date": "2026-11-20", "amt": 364200000000}}
        out = P.run([f], rows, {}, NOW)
        self.assertEqual(out["rows"]["a"]["by"], "dart")
        self.assertEqual(out["rows"]["a"]["rcp"], "r1")

    def test_dart_too_late_or_other_amount(self):
        f = fact("a", "한화오션이 VLCC 2척을 3642억원에 수주했다.", ["ocean"], "2026-11-01", ["단독일보"])
        rows = {"r1": {"co": "ocean", "kind": "수주", "date": "2026-11-20", "amt": 364200000000},
                "r2": {"co": "ocean", "kind": "수주", "date": "2026-11-02", "amt": 500000000000}}
        self.assertEqual(P.run([f], rows, {}, NOW)["rows"], {})

    def test_other_outlet_later(self):
        a = fact("a", "SK하이닉스가 청주 M15X 증설에 2조5130억원을 더 쓴다.", ["skh"], "2026-11-10", ["단독일보"])
        b = fact("b", "SK하이닉스, 청주 M15X에 2조5130억원 추가 투자", ["skh"], "2026-11-12", ["연합뉴스"])
        out = P.run([a, b], {}, {}, NOW)
        self.assertEqual(out["rows"]["a"], {"by": "outlets", "with": "b", "at": NOW})

    def test_same_outlet_does_not_count(self):
        a = fact("a", "SK하이닉스가 청주 M15X 증설에 2조5130억원을 더 쓴다.", ["skh"], "2026-11-10", ["단독일보"])
        b = fact("b", "SK하이닉스, 청주 M15X에 2조5130억원 추가 투자", ["skh"], "2026-11-12", ["단독일보"])
        self.assertEqual(P.run([a, b], {}, {}, NOW)["rows"], {})

    def test_dropped_fact_forgotten(self):
        prev = {"rows": {"gone": {"by": "dart"}}}
        self.assertEqual(P.run([], {}, prev, NOW)["rows"], {})

    def test_apply_confirms_lets_it_spread(self):
        f = fact("a", "한화오션 LNG운반선 수주", ["ocean"], "2026-11-18", ["단독일보"])
        f["impact"] = [{"co": "ocean", "dir": "up", "sup": "up"}]
        g = {"names": {}, "edges": [["kc", "ocean", "화물창 보냉재", ["ship"]]], "peers": []}
        G = S.Graph(g, rules=S.load_rules(), pair=lambda s, c: {"dart": True, "ratio": 10})
        self.assertEqual({r["id"]: r for r in S.spread(G, f)}["kc"]["hold"], "single")
        f2 = S.apply_confirms([f], {"rows": {"a": {"by": "outlets"}}})[0]
        self.assertEqual({r["id"]: r for r in S.spread(G, f2)}["kc"]["dir"], "up")


class Confirms(unittest.TestCase):
    NEWS = {"updated": "2026-11-21T00:00:00Z", "chains": {}}
    CHAINS = {"chains": [{"id": "hbm"}]}

    def test_confirms_adds_outlet_and_promotes(self):
        prev = {"chains": {"hbm": [{"id": "old1", "text": "SK하이닉스 이천 공장 증설", "companies": ["skh"], "status": "single",
                                    "outlets": 1, "sources": [{"name": "단독일보", "url": "https://a.example/1"}],
                                    "window_from": "2026-11-20T00:00:00Z", "window_to": "2026-11-20T02:00:00Z"}]}}
        ctx = {"history": [{"id": "old1", "text": "SK하이닉스 이천 공장 증설", "companies": ["skh"], "day": "2026-11-20"}], "contracts": {}, "rules": {}}
        draft = {"chains": {"hbm": [{"confirms": "old1", "sources": [{"name": "연합뉴스", "url": "https://yna.example/2", "evidence": "이천 공장 증설"}]}]}}
        ok, err = D.check(draft, self.NEWS, self.CHAINS, {"skh": {}}, ctx=ctx)
        self.assertEqual(err, [])
        new = D.publish(ok, {"from": "2026-11-21T00:00:00Z", "to": "2026-11-21T02:00:00Z"}, prev,
                        now=dt.datetime(2026, 11, 21, 2, tzinfo=dt.timezone.utc))
        r = new["chains"]["hbm"][0]
        self.assertEqual((r["id"], r["status"], r["outlets"]), ("old1", "confirmed", 2))
        self.assertEqual(len(new["chains"]["hbm"]), 1)                   # 새 사실은 생기지 않는다

    def test_confirms_needs_original_link(self):
        ctx = {"history": [{"id": "old1", "text": "x", "companies": [], "day": "2026-11-20"}], "contracts": {}, "rules": {}}
        draft = {"chains": {"hbm": [{"confirms": "old1", "sources": [{"name": "구글", "url": "https://news.google.com/rss/a", "evidence": "같은 일"}]}]}}
        ok, err = D.check(draft, self.NEWS, self.CHAINS, {}, ctx=ctx)
        self.assertEqual(ok, [])
        self.assertTrue(any("원문" in e for e in err))


if __name__ == "__main__":
    unittest.main()
