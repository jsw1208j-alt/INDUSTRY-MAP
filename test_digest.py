"""digest.py 검사기 테스트 (인터넷 없이 돈다)"""
import datetime as dt
import unittest

import digest as D

NEWS = {
    "updated": "2026-11-08T23:44:30Z",
    "chains": {
        "hbm": [
            {"id": "aaa111", "published": "2026-11-08T22:00:00Z", "count": 2, "tier": 1, "companies": ["skh"],
             "title": "SK하이닉스, 3분기 영업이익 10조 돌파", "source": "연합뉴스",
             "articles": [{"title": "SK하이닉스, 3분기 영업이익 10조 돌파", "source": "연합뉴스", "tier": 1,
                           "link": "https://example.com/a", "published": "2026-11-08T22:00:00Z"},
                          {"title": "하이닉스 3분기 영업익 10조", "source": "한국경제", "tier": 1,
                           "link": "https://example.com/b", "published": "2026-11-08T22:05:00Z"}]},
            {"id": "old999", "published": "2026-11-07T01:00:00Z", "count": 1, "tier": 1, "companies": [],
             "title": "오래된 기사", "source": "연합뉴스", "articles": []},
            {"id": "t5only", "published": "2026-11-08T23:00:00Z", "count": 1, "tier": 5, "companies": [],
             "title": "출처 불분명 단독", "source": "어딘가", "articles": []},
        ]
    },
}
CHAINS = {"chains": [{"id": "hbm"}, {"id": "ai-chip"}]}
COS = {"skh": {"name": "SK하이닉스"}}


def fact(**kw):
    f = {"text": "SK하이닉스의 3분기 영업이익이 10조원을 넘었다.", "companies": ["skh"], "cluster_ids": ["aaa111"],
         "sources": [{"name": "연합뉴스", "url": "https://example.com/a", "evidence": "3분기 영업이익 10조 돌파"}]}
    f.update(kw)
    return f


def run(*facts, chain="hbm"):
    return D.check({"chains": {chain: list(facts)}}, NEWS, CHAINS, COS)


class Pick(unittest.TestCase):
    def test_window_and_tier(self):
        res = D.pick(NEWS, hours=4)
        ids = [c["cluster_id"] for c in res["chains"]["hbm"]]
        self.assertEqual(ids, ["aaa111"])           # 4시간 밖 기사, 5등급 단독 기사는 빠진다
        self.assertEqual(res["window"]["to"], "2026-11-08T23:44:30Z")


class Check(unittest.TestCase):
    def test_good_fact_passes(self):
        ok, err = run(fact())
        self.assertEqual(err, [])
        self.assertEqual(ok[0]["status"], "single")
        self.assertNotIn("evidence", ok[0]["sources"][0])   # 근거는 공개 파일에 안 실린다

    def test_two_outlets_confirmed(self):
        ok, _ = run(fact(sources=[{"name": "연합뉴스", "url": "https://example.com/a", "evidence": "10조 돌파"},
                                  {"name": "한국경제", "url": "https://example.com/b", "evidence": "영업익 10조"}]))
        self.assertEqual(ok[0]["status"], "confirmed")

    def test_made_up_number_rejected(self):
        ok, err = run(fact(text="SK하이닉스의 3분기 영업이익이 12조원을 넘었다."))
        self.assertEqual(ok, [])
        self.assertTrue(any("12" in e for e in err))

    def test_copied_sentence_rejected(self):
        long_title = "SK하이닉스가 올해 3분기 사상 최대 영업이익을 기록하며 시장 기대를 크게 웃돌았다"
        news = {"updated": NEWS["updated"], "chains": {"hbm": [dict(NEWS["chains"]["hbm"][0], articles=[
            {"title": long_title, "source": "연합뉴스", "link": "https://example.com/a"}])]}}
        ok, err = D.check({"chains": {"hbm": [fact(text=long_title, sources=[
            {"name": "연합뉴스", "url": "https://example.com/a", "evidence": "3분기"}])]}}, news, CHAINS, COS)
        self.assertEqual(ok, [])
        self.assertTrue(any("같음" in e for e in err))

    def test_needs_source_and_cluster(self):
        self.assertEqual(run(fact(sources=[]))[0], [])
        self.assertEqual(run(fact(cluster_ids=["nope"]))[0], [])
        self.assertEqual(run(fact(sources=[{"name": "x", "url": "javascript:alert(1)", "evidence": "3분기 10조"}]))[0], [])

    def test_unknown_ids_rejected(self):
        self.assertEqual(run(fact(companies=["zzz"]))[0], [])
        ok, err = run(fact(), chain="nope")
        self.assertEqual(ok, [])
        self.assertTrue(err)

    def test_long_evidence_rejected(self):
        self.assertEqual(run(fact(sources=[{"name": "연합뉴스", "url": "https://example.com/a",
                                            "evidence": "3분기 10조 " + "가" * 200}]))[0], [])


class Publish(unittest.TestCase):
    def test_merge_and_expire(self):
        now = dt.datetime(2026, 11, 9, 0, 0, tzinfo=dt.timezone.utc)
        ok, _ = run(fact())
        win = {"from": "2026-11-08T20:00:00Z", "to": "2026-11-09T00:00:00Z"}
        prev = {"chains": {"hbm": [{"id": "stale", "text": "x", "window_to": "2026-11-06T00:00:00Z"},
                                   {"id": "keep", "text": "y", "window_to": "2026-11-08T12:00:00Z"}]}}
        out = D.publish(ok, win, prev, now)
        ids = [f["id"] for f in out["chains"]["hbm"]]
        self.assertEqual(ids[0], ok[0]["id"])       # 새 사실이 맨 위
        self.assertIn("keep", ids)
        self.assertNotIn("stale", ids)              # 48시간 지난 것은 지운다
        again = D.publish(ok, win, out, now)        # 같은 사실을 또 올려도 하나만 남는다
        self.assertEqual(sum(1 for f in again["chains"]["hbm"] if f["id"] == ok[0]["id"]), 1)


class Month(unittest.TestCase):
    def mfact(self, **kw):
        f = {"text": "SK하이닉스의 3분기 영업이익이 10조원을 넘었다.", "companies": ["skh"], "date": "2026-11-03",
             "sources": [{"name": "연합뉴스", "url": "https://example.com/m", "evidence": "3분기 영업이익 10조 돌파"}]}
        f.update(kw)
        return D.check({"chains": {"hbm": [f]}}, NEWS, CHAINS, COS, monthly=True)

    def test_search_fact_without_cluster_ok(self):
        ok, err = self.mfact()
        self.assertEqual(err, [])
        self.assertEqual(ok[0]["date"], "2026-11-03")

    def test_needs_date_and_evidence(self):
        self.assertEqual(self.mfact(date="")[0], [])
        self.assertEqual(self.mfact(sources=[{"name": "x", "url": "https://e.com", "evidence": ""}])[0], [])

    def test_made_up_number_still_caught(self):
        self.assertEqual(self.mfact(text="SK하이닉스의 3분기 영업이익이 15조원을 넘었다.")[0], [])

    def test_publish_month_keeps_120_days(self):
        now = dt.datetime(2026, 11, 9, tzinfo=dt.timezone.utc)
        ok, _ = self.mfact()
        prev = {"chains": {"hbm": [{"id": "old", "text": "x", "date": "2026-07-01"},
                                   {"id": "keep", "text": "y", "date": "2026-10-20"}]}}
        out = D.publish_month(ok, prev, now)
        ids = [f["id"] for f in out["chains"]["hbm"]]
        self.assertEqual(ids[0], ok[0]["id"])
        self.assertIn("keep", ids)
        self.assertNotIn("old", ids)


if __name__ == "__main__":
    unittest.main()
