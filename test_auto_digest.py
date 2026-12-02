"""tools/auto_digest.py 시험 (인터넷·API 없이)"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import auto_digest as ad  # noqa: E402


class Rules(unittest.TestCase):
    def test_rules_cut_session_steps(self):
        with open(ad.PROMPT, encoding="utf-8") as f:
            r = ad.rules_text(f.read())
        self.assertTrue(r.startswith("3. "))
        self.assertIn("호재·악재 표시", r)
        self.assertNotIn("git pull --rebase", r)     # 커밋 단계(10번)는 빠진다

    def test_system_has_draft_tag(self):
        self.assertIn("<draft>", ad.system_prompt("3. a\n7. b"))


class Batching(unittest.TestCase):
    def inp(self):
        cl = lambda n, c: [{"cluster_id": f"x{i}", "count": c, "articles": [{"title": "t", "link": "l"}] * 9} for i in range(n)]
        return {"chains": {"a": cl(20, 1), "b": cl(15, 5), "c": cl(8, 1), "d": []}}

    def test_size_and_order(self):
        bs = ad.batches(self.inp(), 30)
        self.assertEqual(list(bs[0]), ["b"])            # 기사 수가 많은 산업부터
        self.assertTrue(all(sum(len(v) for v in b.values()) <= 30 for b in bs))
        self.assertNotIn("d", [k for b in bs for k in b])

    def test_trim_articles(self):
        bs = ad.batches(self.inp(), 30)
        self.assertEqual(len(bs[0]["b"][0]["articles"]), ad.MAX_ARTICLES)


class Draft(unittest.TestCase):
    def test_extract(self):
        t = '읽었다.\n<draft>\n```json\n{"chains": {"hbm": [{"text": "a"}]}}\n```\n</draft>'
        self.assertEqual(ad.extract_draft(t)["chains"]["hbm"][0]["text"], "a")

    def test_extract_bad(self):
        self.assertIsNone(ad.extract_draft("no tag"))
        self.assertIsNone(ad.extract_draft("<draft>{broken</draft>"))
        self.assertIsNone(ad.extract_draft('<draft>{"x": 1}</draft>'))

    def test_merge_drops_unknown_chain(self):
        m = ad.merge([{"chains": {"hbm": [{"text": "a"}], "made-up": [{"text": "b"}]}},
                      {"chains": {"hbm": [{"text": "c"}, "junk"]}}], {"from": "f", "to": "t"}, {"hbm"})
        self.assertEqual([f["text"] for f in m["chains"]["hbm"]], ["a", "c"])
        self.assertNotIn("made-up", m["chains"])
        self.assertEqual(m["window"]["to"], "t")


class PauseTurn(unittest.TestCase):
    def test_continues_after_pause(self):
        calls = []

        def post(body):
            calls.append(body)
            if len(calls) == 1:
                return {"stop_reason": "pause_turn", "content": [{"type": "text", "text": "찾는 중"}]}
            return {"stop_reason": "end_turn", "content": [{"type": "text", "text": '<draft>{"chains": {}}</draft>'}]}

        out = ad.run_batch({"hbm": []}, {}, "sys", "k", "m", [], post=post)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["messages"][-1]["role"], "assistant")
        self.assertIsNotNone(ad.extract_draft(out))


class Health(unittest.TestCase):
    def test_count_published(self):
        a = {"chains": {"x": [{"id": "1"}]}}
        b = {"chains": {"x": [{"id": "1"}, {"id": "2"}], "y": [{"id": "3"}]}}
        self.assertEqual(ad.count_published(a, b), 2)
        self.assertEqual(ad.count_published(None, b), 3)

    def test_last24_and_trim(self):
        t = dt.datetime(2026, 11, 24, 12, tzinfo=dt.timezone.utc)
        h = {"runs": [{"at": (t - dt.timedelta(days=40)).isoformat(), "published": 99},
                      {"at": (t - dt.timedelta(hours=30)).isoformat(), "published": 50}]}
        h = ad.record_run(h, 12, 3, at=t - dt.timedelta(hours=2))
        h = ad.record_run(h, 20, 1, at=t)
        self.assertEqual(len(h["runs"]), 3)            # 30일 넘은 기록은 버린다
        self.assertEqual(ad.last24(h, at=t), 32)
        self.assertNotIn("daily_min", h)                # 하루 최소 건수 기준은 없앴다 (2026-11-25)

    def test_broken_only_on_failures(self):
        quiet = {"runs": [{"published": 0, "failed": 0}] * 5}          # 소식이 없어 0건 — 고장 아님
        self.assertFalse(ad.broken(quiet))
        bad = {"runs": [{"published": 3, "failed": 0}] + [{"published": 0, "failed": 2}] * 3}
        self.assertTrue(ad.broken(bad))
        mixed = {"runs": [{"published": 0, "failed": 2}, {"published": 1, "failed": 1}, {"published": 0, "failed": 2}]}
        self.assertFalse(ad.broken(mixed))
        self.assertFalse(ad.broken({"runs": [{"published": 0, "failed": 1}] * 2}))   # 3회차가 안 됨


class HealthAcceptance(unittest.TestCase):
    """HEF-T01 F-005 수용 시험: 웜업(3회차 이상) 뒤 하루 0·29·30·31건 어느 경우도 건수만으로는 실패하지 않는다.
    --health 의 종료 코드를 실제 main() 경로로 확인한다 (digest_health.json 위치만 임시 파일로 바꿈)."""

    def run_health(self, runs):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "digest_health.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"runs": runs}, f)
            old = ad.HEALTH
            ad.HEALTH = p
            try:
                return ad.main(["--health"])
            finally:
                ad.HEALTH = old

    def day(self, total, failed=0):
        """24시간에 12회차(2시간마다) — 실린 수 합이 total 이 되게 나눈다"""
        at = ad.now_utc()
        per = [total // 12 + (1 if i < total % 12 else 0) for i in range(12)]
        warm = [{"at": (at - dt.timedelta(hours=26 + 2 * k)).isoformat(timespec="seconds"),
                 "published": 0, "dropped": 0, "failed": 0} for k in (2, 1, 0)]   # 웜업: 24시간 넘은 기록
        return warm + [{"at": (at - dt.timedelta(hours=2 * (11 - i))).isoformat(timespec="seconds"),
                        "published": n, "dropped": 0, "failed": failed} for i, n in enumerate(per)]

    def test_counts_alone_never_fail(self):
        for total in (0, 29, 30, 31):
            with self.subTest(total=total):
                self.assertEqual(self.run_health(self.day(total)), 0)

    def test_old_records_without_failed_field(self):
        runs = [{"at": r["at"], "published": 0, "dropped": 0} for r in self.day(0)]   # 바뀌기 전 기록 모양
        self.assertEqual(self.run_health(runs), 0)

    def test_real_breakage_still_alerts(self):
        self.assertEqual(self.run_health(self.day(0, failed=2)), 1)
        runs = self.day(0, failed=2)
        runs[-1]["published"] = 1                     # 마지막 회차에 하나라도 실리면 고장 아님
        self.assertEqual(self.run_health(runs), 0)


if __name__ == "__main__":
    unittest.main()
