"""인터넷 없이 수집기 논리를 확인하는 테스트.  실행: python -m unittest test_collect.py"""

import unittest
from datetime import datetime, timezone

import collect

NOW = datetime(2026, 11, 5, 13, 0, tzinfo=timezone.utc)   # 한국 시각 11월 5일 22시

SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>"HBM" - Google 뉴스</title>
<item><title>SK하이닉스, HBM4 엔비디아 공급 확대 - 글로벌이코노믹</title>
<link>https://news.google.com/rss/articles/AAA</link><pubDate>Wed, 05 Nov 2026 09:10:00 GMT</pubDate>
<source url="https://www.g-enews.com">글로벌이코노믹</source></item>
<item><title>SK하이닉스 HBM4, 엔비디아 공급 확대한다 - 한국경제</title>
<link>https://news.google.com/rss/articles/BBB</link><pubDate>Wed, 05 Nov 2026 09:40:00 GMT</pubDate>
<source url="https://www.hankyung.com">한국경제</source></item>
<item><title>[포토] HBM 웨이퍼 들어보이는 직원 - 연합뉴스</title>
<link>https://news.google.com/rss/articles/CCC</link><pubDate>Wed, 05 Nov 2026 08:00:00 GMT</pubDate>
<source url="https://www.yna.co.kr">연합뉴스</source></item>
<item><title>마이크론, 메모리 가격 인상 통보 &amp; 공급 부족 - 전자신문</title>
<link>https://news.google.com/rss/articles/DDD</link><pubDate>Wed, 05 Nov 2026 07:00:00 GMT</pubDate>
<source url="https://www.etnews.com">전자신문</source></item>
<item><title>지난주 HBM 시장 정리 - 오래된신문</title>
<link>https://news.google.com/rss/articles/EEE</link><pubDate>Fri, 31 Oct 2026 07:00:00 GMT</pubDate>
<source url="https://old.example.com">오래된신문</source></item>
<item><title>가을 단풍 명소 추천 - 여행신문</title>
<link>https://news.google.com/rss/articles/FFF</link><pubDate>Wed, 05 Nov 2026 10:00:00 GMT</pubDate>
<source url="https://travel.example.com">여행신문</source></item>
</channel></rss>""".encode("utf-8")


class TestParse(unittest.TestCase):
    def test_rss(self):
        items = collect.parse_rss(SAMPLE)
        self.assertEqual(len(items), 6)
        self.assertEqual(items[0]["title"], "SK하이닉스, HBM4 엔비디아 공급 확대")
        self.assertEqual(items[0]["source"], "글로벌이코노믹")
        self.assertEqual(items[0]["published"], datetime(2026, 11, 5, 9, 10, tzinfo=timezone.utc))
        self.assertIn("&", items[3]["title"])

    def test_query(self):
        self.assertEqual(collect.build_query(["AI 설비투자", "HBM"]), '"AI 설비투자" OR HBM')
        self.assertIn("when%3A1d", collect.rss_url("HBM"))


class TestTagger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, companies, _ = collect.load_config()
        cls.t = collect.Tagger(companies)

    def tags(self, s):
        return self.t.tag(s)

    def test_longest_first(self):
        self.assertEqual(self.tags("LG에너지솔루션, ESS 수주"), ["lgensol"])

    def test_both(self):
        self.assertEqual(sorted(self.tags("현대차·기아 10월 판매 증가")), ["hmc", "kia"])

    def test_english_boundary(self):
        self.assertEqual(self.tags("KTX 운행 재개"), [])
        self.assertEqual(self.tags("KT, AI 데이터센터 착공"), ["kt"])

    def test_short_korean(self):
        self.assertNotIn("dell", self.tags("새 모델 출시"))

    def test_block_after(self):
        self.assertEqual(self.tags("메타버스 플랫폼 재편"), [])
        self.assertEqual(self.tags("LG트윈스 우승"), [])
        self.assertEqual(self.tags("메타, AI 투자 확대"), ["meta"])
        self.assertEqual(self.tags("일론 머스크 발언"), [])

    def test_alias(self):
        self.assertEqual(self.tags("하이닉스 HBM4 양산"), ["skh"])
        self.assertEqual(self.tags("엔비디아·AMD 신제품"), ["nvda", "amd"])

    # 2026-11-22 정밀도 점검 (config/tag_gold.json, tools/tag_eval.py)
    def test_source_tail(self):
        self.assertEqual(self.tags("람보르기니 신차 공개 : 네이버 블로그"), [])

    def test_korean_inside_word(self):
        self.assertEqual(self.tags("日 펫파라다이스, 반려견 침대 출시"), [])
        self.assertEqual(self.tags("[위클리오늘] 산업일반 소식"), [])

    def test_group_word_with_affiliate(self):
        self.assertEqual(self.tags('LG전자 CEO "협력사 경쟁력이 곧 LG 경쟁력"'), ["lge"])
        self.assertEqual(self.tags("LG, 지주사 배당 확대"), ["lg"])

    def test_report_author(self):
        self.assertEqual(self.tags("[리포트 브리핑]한세실업, 목표가 8,600원 - NH투자증권"), ["hansae"])

    def test_short_names(self):
        self.assertEqual(sorted(self.tags("SKT·효성중공업, 전력설비 맞손")), ["hyosung", "sktel"])
        self.assertEqual(self.tags("삼성D, QD-OLED 모니터"), ["sdc"])
        self.assertNotIn("sdc", self.tags("삼성D램 가격 상승"))

    def test_english_exact_case(self):
        self.assertIn("avgo", self.tags("Broadcom backstops Anthropic leases"))
        self.assertNotIn("avgo", self.tags("broadcom chip"))


class TestCollect(unittest.TestCase):
    def test_collect_and_merge(self):
        chains, companies, filters = collect.load_config()
        hbm = [c for c in chains if c["id"] == "hbm"]
        results, errors = collect.collect(hbm, companies, filters,
                                          fetcher=lambda url: SAMPLE, now=NOW, sleep=0, log=lambda *a: None)
        self.assertEqual(errors, [])
        titles = [e["title"] for e in results["hbm"]]
        self.assertNotIn("[포토] HBM 웨이퍼 들어보이는 직원", titles)     # 꼬리표로 제외
        self.assertNotIn("지난주 HBM 시장 정리", titles)                  # 36시간 넘음
        self.assertNotIn("가을 단풍 명소 추천", titles)                   # 제목에 산업 관련어 없음
        self.assertIn("마이크론, 메모리 가격 인상 통보 & 공급 부족", titles)  # 산업 종목(마이크론)이 제목에 있음

        store = {}
        added = collect.merge(store, "hbm", results["hbm"], NOW, 7, 60)
        self.assertEqual(added, 2)                       # 하이닉스 두 기사는 하나로 묶임
        top = [it for it in store["hbm"] if "SK하이닉스" in it["title"]][0]
        self.assertEqual(top["count"], 2)
        self.assertEqual(top["source"], "한국경제")        # 늦게 나왔어도 1등급 언론 제목이 대표
        self.assertEqual(top["title"], "SK하이닉스 HBM4, 엔비디아 공급 확대한다")
        self.assertEqual(top["tier"], 1)
        self.assertEqual(top["published"], "2026-11-05T09:10:00Z")   # 시각은 첫 보도 기준
        self.assertEqual([a["source"] for a in top["articles"]], ["한국경제", "글로벌이코노믹"])
        self.assertEqual(top["also"], ["글로벌이코노믹"])
        self.assertEqual(sorted(top["companies"]), ["nvda", "skh"])

        again = collect.merge(store, "hbm", results["hbm"], NOW, 7, 60)
        self.assertEqual(again, 0)                       # 다시 돌려도 중복으로 쌓이지 않음
        self.assertEqual(top["count"], 2)


class TestTiers(unittest.TestCase):
    def test_lookup(self):
        _, _, filters = collect.load_config()
        t = collect.Tiers(filters["_sources"])
        self.assertEqual(t("한국경제", "https://www.hankyung.com"), 1)
        self.assertEqual(t("연합인포맥스", "https://news.einfomax.co.kr"), 1)
        self.assertEqual(t("조선비즈", "https://biz.chosun.com"), 2)
        self.assertEqual(t("전자신문", ""), 3)                        # 주소 없이 이름만으로도
        self.assertEqual(t("아시아경제", "https://www.asiae.co.kr"), 4)
        self.assertEqual(t("글로벌이코노믹", "https://www.g-enews.com"), 5)
        self.assertEqual(t("처음보는신문", "https://unknown.example"), 5)

    def test_retier(self):
        _, _, filters = collect.load_config()
        t = collect.Tiers(filters["_sources"])
        store = {"hbm": [{"id": "x1", "title": "A", "link": "https://a/1", "source": "글로벌이코노믹", "tier": 1,
                          "published": "2026-11-05T08:00:00Z", "first_seen": "2026-11-05T08:00:00Z", "companies": [], "count": 2,
                          "articles": [
                              {"title": "A", "link": "https://a/1", "source": "글로벌이코노믹", "site": "", "tier": 1, "published": "2026-11-05T08:00:00Z"},
                              {"title": "B", "link": "https://b/2", "source": "전자신문", "site": "", "tier": 2, "published": "2026-11-05T09:00:00Z"}]}]}
        collect.retier(store, t)                                       # 예전 등급(1·2)이 잘못 붙어 있어도
        self.assertEqual(store["hbm"][0]["source"], "전자신문")        # 새 등급표로 다시 매겨 대표가 바뀜
        self.assertEqual([a["tier"] for a in store["hbm"][0]["articles"]], [3, 5])

    def test_old_format_upgrade(self):
        old = {"hbm": [{"id": "x1", "title": "HBM 가격 상승", "link": "https://a/1", "source": "어딘가",
                        "published": "2026-11-05T08:00:00Z", "first_seen": "2026-11-05T08:00:00Z",
                        "companies": [], "count": 1}]}
        new = [{"title": "HBM 가격 상승 지속", "link": "https://b/2", "source": "연합뉴스", "tier": 1,
                "published": datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc), "companies": ["skh"]}]
        collect.merge(old, "hbm", new, NOW, 7, 60)
        self.assertEqual(len(old["hbm"]), 1)
        self.assertEqual(old["hbm"][0]["source"], "연합뉴스")
        self.assertEqual(old["hbm"][0]["count"], 2)


if __name__ == "__main__":
    unittest.main()
