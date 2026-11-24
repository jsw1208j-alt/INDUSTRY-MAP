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

    def test_tier_and_state_attached(self):
        ok, _ = run(fact())
        self.assertEqual((ok[0]["tier"], ok[0]["state"]), (3, "single"))

    def test_wrong_unit_rejected(self):
        # 숫자 10 은 근거에 있지만 근거는 '10조', 문장은 '10억' → 단위 오류 (tools/trust.py)
        ok, err = run(fact(text="SK하이닉스의 3분기 영업이익이 10억원을 넘었다."))
        self.assertEqual(ok, [])
        self.assertTrue(any("단위" in e for e in err))

    def test_single_outlet_ceo_change_published_as_weak(self):
        ok, err = run(fact(text="SK하이닉스 대표가 10일 사임했다.", sources=[
            {"name": "연합뉴스", "url": "https://example.com/a", "evidence": "대표 10일 사임"}]))
        self.assertEqual(err, [])
        self.assertEqual(ok[0]["weak"], "leader")

    def test_gate_blocks_missing_fields(self):
        ok, _ = run(fact())
        new = D.publish(ok, {"from": "2026-11-08T20:00:00Z", "to": "2026-11-08T23:44:30Z"},
                        now=dt.datetime(2026, 11, 9, tzinfo=dt.timezone.utc))
        self.assertTrue(D.gate(new))
        new["chains"]["hbm"][0]["sources"] = []
        self.assertFalse(D.gate(new))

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

    def test_published_at_is_upload_time(self):
        # 수집 구간이 오래됐어도 올린 시각이 찍혀야 화면 '새 사실'과 알림에 바로 뜬다
        now = dt.datetime(2026, 11, 24, 9, 33, tzinfo=dt.timezone.utc)
        ok, _ = run(fact())
        win = {"from": "2026-11-23T04:50:00Z", "to": "2026-11-24T04:50:00Z"}
        out = D.publish(ok, win, None, now)
        self.assertEqual(out["chains"]["hbm"][0]["published_at"], "2026-11-24T09:33:00Z")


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


class Impact(unittest.TestCase):
    """호재·악재 표시 (tone · impact · why)"""

    def test_marks_pass_through(self):
        ok, err = run(fact(tone="up", why="분기 실적이 늘어 장비 발주가 이어진다",
                           impact=[{"co": "skh", "dir": "up", "sup": "up"}]))
        self.assertEqual(err, [])
        self.assertEqual(ok[0]["tone"], "up")
        self.assertEqual(ok[0]["impact"], [{"co": "skh", "dir": "up", "sup": "up"}])
        self.assertEqual(ok[0]["why"], "분기 실적이 늘어 장비 발주가 이어진다")

    def test_no_marks_is_fine(self):
        ok, err = run(fact())
        self.assertEqual(err, [])
        self.assertNotIn("tone", ok[0])
        self.assertNotIn("impact", ok[0])

    def test_bad_values_rejected(self):
        self.assertEqual(run(fact(tone="good", why="이유"))[0], [])
        self.assertEqual(run(fact(why="이유", impact=[{"co": "skh", "dir": "strong"}]))[0], [])
        self.assertEqual(run(fact(why="이유", impact=[{"co": "skh", "dir": "up", "sup": "mixed"}]))[0], [])

    def test_impact_company_must_be_named(self):
        ok, err = run(fact(why="이유", impact=[{"co": "sec", "dir": "up"}]))
        self.assertEqual(ok, [])
        self.assertTrue(any("companies" in e for e in err))

    def test_why_is_required_and_checked(self):
        self.assertEqual(run(fact(tone="up"))[0], [])                                  # 이유 없음
        self.assertEqual(run(fact(why="이유만 있음"))[0], [])                           # 표시 없이 이유만
        self.assertEqual(run(fact(tone="up", why="가" * 81))[0], [])                    # 너무 김
        self.assertEqual(run(fact(tone="up", why="영업이익이 25% 늘었다"))[0], [])       # 사실 문장에 없는 숫자
        self.assertEqual(run(fact(tone="up", why="실적이 좋아 매수 추천"))[0], [])       # 투자 권유로 읽힐 말
        self.assertEqual(len(run(fact(tone="up", why="3분기 영업이익이 10조원을 넘었다"))[0]), 1)

    def test_marks_survive_publish(self):
        now = dt.datetime(2026, 11, 9, 0, 0, tzinfo=dt.timezone.utc)
        ok, _ = run(fact(tone="down", why="이유", impact=[{"co": "skh", "dir": "down", "cust": "down"}]))
        out = D.publish(ok, {"from": "2026-11-08T20:00:00Z", "to": "2026-11-09T00:00:00Z"}, None, now)
        row = out["chains"]["hbm"][0]
        self.assertEqual(row["impact"][0]["cust"], "down")
        self.assertEqual(row["tone"], "down")


class Rescue(unittest.TestCase):
    def news(self, **kw):
        c = {"id": "r1", "published": "2026-11-08T22:30:00Z", "count": 1, "tier": 5, "companies": ["skh"],
             "title": "SK하이닉스, 새 공장 착공", "source": "작은매체", "articles": []}
        c.update(kw)
        n = {"updated": "2026-11-08T23:44:30Z", "chains": {"hbm": [c]}}
        return n

    def test_weighty(self):
        res = D.pick(self.news(), hours=4)
        self.assertEqual(res["chains"]["hbm"][0]["rescued"], "weighty")

    def test_plain_dropped(self):
        self.assertEqual(D.pick(self.news(title="SK하이닉스 대표 인터뷰"), hours=4)["chains"], {})

    def test_no_company_dropped(self):
        self.assertEqual(D.pick(self.news(companies=[]), hours=4)["chains"], {})

    def test_roundup_dropped(self):
        self.assertEqual(D.pick(self.news(companies=["a", "b", "c", "d"]), hours=4)["chains"], {})

    def test_block(self):
        blk = D.sources_block({"no_rescue": ["작은 매체"], "tiers": {"5": {"names": ["글로벌이코노믹"]}}})
        self.assertEqual(blk, {"작은매체", "글로벌이코노믹"})
        self.assertEqual(D.pick(self.news(), hours=4, block=blk)["chains"], {})

    def test_dart(self):
        deals = D.deals_by_co({"rows": [{"co": "skh", "date": "2026-11-10"}, {"co": "sec", "date": "2026-11-08"}]})
        res = D.pick(self.news(title="SK하이닉스 대표 인터뷰"), hours=4, deals=deals)
        self.assertEqual(res["chains"]["hbm"][0]["rescued"], "dart")       # 이틀 뒤 공시
        far = D.deals_by_co({"rows": [{"co": "skh", "date": "2026-11-20"}]})
        self.assertEqual(D.pick(self.news(title="SK하이닉스 대표 인터뷰"), hours=4, deals=far)["chains"], {})

    def test_rank(self):
        n = self.news()
        n["chains"]["hbm"].append({"id": "t4", "published": "2026-11-08T22:00:00Z", "count": 1, "tier": 4, "companies": [],
                                   "title": "다른 기사", "source": "아시아경제", "articles": []})
        n["chains"]["hbm"].append({"id": "t5", "published": "2026-11-08T22:00:00Z", "count": 1, "tier": 3, "companies": [],
                                   "title": "전문지 기사", "source": "전자신문", "articles": []})
        ids = [c["cluster_id"] for c in D.pick(n, hours=4)["chains"]["hbm"]]
        self.assertEqual(ids, ["t5", "t4", "r1"])                           # 살린 것은 기타 일간 다음

    def test_since_last(self):
        now = dt.datetime(2026, 11, 13, 6, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(D.since_last_hours({"window": {"to": "2026-11-13T00:00:00Z"}}, now), 6.25)
        self.assertEqual(D.since_last_hours({"window": {"to": "2026-11-13T05:30:00Z"}}, now), 2)
        self.assertEqual(D.since_last_hours({"window": {"to": "2026-11-10T00:00:00Z"}}, now), 24)
        self.assertEqual(D.since_last_hours(None, now), 2)


if __name__ == "__main__":
    unittest.main()
