"""출시판 수집기 테스트. 인터넷 없이 돈다.  python -m unittest test_collect_public.py"""

import json
import re
import unittest
from datetime import datetime, timedelta, timezone

import collect as C
import collect_public as P

NOW = datetime(2026, 11, 8, 3, 0, tzinfo=timezone.utc)          # 한국 12시
TODAY = "20261108"

CHAINS = [
    {"id": "hbm", "title": "HBM·메모리", "queries": [["HBM"]], "companies": ["skh", "sec", "mu"]},
    {"id": "auto", "title": "자동차", "queries": [["자동차"]], "companies": ["hmc", "sec"]},
    {"id": "ship", "title": "조선", "queries": [["조선"]], "companies": ["hhi"]},
]
COMPANIES = {
    "skh": {"name": "SK하이닉스", "code": "000660", "country": "KR", "aliases": ["SK하이닉스"]},
    "sec": {"name": "삼성전자", "code": "005930", "country": "KR", "aliases": ["삼성전자"]},
    "hmc": {"name": "현대차", "code": "005380", "country": "KR", "aliases": ["현대차"]},
    "hhi": {"name": "HD현대중공업", "code": "329180", "country": "KR", "aliases": ["HD현대중공업"]},
    "mu": {"name": "마이크론", "code": "MU", "country": "US", "aliases": ["마이크론"]},
}
NAMES = {"skh": "SK hynix", "sec": "Samsung Electronics", "mu": "Micron Technology", "hmc": "Hyundai Motor Company",
         "hhi": "HD Hyundai Heavy Industries"}
PCFG = {
    "dart": {"types": {"B": 2, "I": 2},
             "include": "잠정|공급계약|배당|조회공시",
             "exclude": "특정증권등소유상황보고서|자기주식취득결과보고서$"},
    "gdelt": {"per_run": 2, "timespan": "6h", "maxrecords": 50, "budget_seconds": 60,
              "queries": {"hbm": ["high bandwidth memory", "HBM4", "Micron"], "ship": ["shipbuilding", "LNG carrier"]},
              "domains": {"reuters.com": "Reuters", "nikkei.com": "Nikkei", "asia.nikkei.com": "Nikkei Asia"}},
    "en_aliases": {"skh": ["SK Hynix", "Hynix"], "sec": ["Samsung"]},
    "en_skip": [],
}
FILTERS = {"_sources": {"default_tier": 5, "tiers": {"1": {"names": [], "domains": ["reuters.com", "nikkei.com"]}}}}


def dart_row(code, corp, name, rno, dt=TODAY):
    return {"stock_code": code, "corp_name": corp, "report_nm": name, "rcept_no": rno, "rcept_dt": dt}


def dart_page(rows, total_page=1):
    return json.dumps({"status": "000", "message": "정상", "total_page": total_page, "list": rows}).encode()


def gdelt_page(arts):
    return json.dumps({"articles": arts}).encode()


def art(url, title, seendate="20261108T020000Z"):
    return {"url": url, "title": title, "seendate": seendate, "domain": "", "language": "English"}


class FakeFetcher:
    def __init__(self, dart=None, gdelt=None):
        self.dart = dart or {}        # pblntf_ty -> [응답 바이트, ...] (쪽 순서)
        self.gdelt = gdelt or []      # 차례대로 돌려줄 응답
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        q = dict(re.findall(r"([a-z_]+)=([^&]*)", url))
        if url.startswith(P.DART_LIST):
            pages = self.dart.get(q["pblntf_ty"], [])
            i = int(q["page_no"]) - 1
            return pages[i] if i < len(pages) else json.dumps({"status": "013"}).encode()
        if url.startswith(P.GDELT_DOC):
            r = self.gdelt.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        raise AssertionError(url)


class TestDart(unittest.TestCase):
    def setUp(self):
        self.codes = P.kr_code_map(COMPANIES)

    def items(self, rows, ty="I"):
        for r in rows:
            r["_ty"] = ty
        return P.dart_items(rows, self.codes, PCFG["dart"], NOW)

    def test_only_map_companies_and_chosen_filings(self):
        out = self.items([
            dart_row("005930", "삼성전자", "현금ㆍ현물배당결정", "20261108000001"),
            dart_row("999999", "모르는회사", "현금ㆍ현물배당결정", "20261108000002"),     # 지도에 없음
            dart_row("000660", "SK하이닉스", "임원ㆍ주요주주특정증권등소유상황보고서", "20261108000003"),  # 반복 공시
            dart_row("000660", "SK하이닉스", "기업설명회(IR)개최", "20261108000004"),       # include 에 없음
        ])
        self.assertEqual([i["title"] for i in out], ["삼성전자 · 현금ㆍ현물배당결정"])
        self.assertEqual(out[0]["link"], P.DART_VIEW + "20261108000001")
        self.assertEqual(out[0]["companies"], ["sec"])
        self.assertEqual(out[0]["kind"], P.KIND_DISCLOSURE)
        self.assertEqual(out[0]["source"], P.DART_SOURCE)

    def test_major_reports_all_kept(self):
        out = self.items([dart_row("005380", "현대자동차", "주요사항보고서(자기주식취득결정)", "20261108000010")], ty="B")
        self.assertEqual(len(out), 1)

    def test_same_filing_same_day_once(self):
        out = self.items([
            dart_row("005930", "삼성전자", "단일판매ㆍ공급계약체결", "20261108000020"),
            dart_row("005930", "삼성전자", "단일판매ㆍ공급계약체결", "20261108000021"),
        ])
        self.assertEqual(len(out), 1)

    def test_published_today_vs_past(self):
        self.assertEqual(P.dart_published(TODAY, NOW), NOW)
        past = P.dart_published("20261106", NOW)
        self.assertEqual(past.astimezone(C.KST).strftime("%Y-%m-%d %H"), "2026-11-06 18")

    def test_api_error_and_no_data(self):
        self.assertEqual(P.parse_dart(json.dumps({"status": "013"}).encode()), ([], 0))
        with self.assertRaises(RuntimeError):
            P.parse_dart(json.dumps({"status": "020", "message": "한도 초과"}).encode())

    def test_collect_pages_until_total(self):
        f = FakeFetcher(dart={
            "B": [dart_page([dart_row("329180", "HD현대중공업", "주요사항보고서(유상증자결정)", "20261108000030")])],
            "I": [dart_page([dart_row("005930", "삼성전자", "연결재무제표기준영업(잠정)실적(공정공시)", "20261108000031")], 2),
                  dart_page([dart_row("000660", "SK하이닉스", "조회공시요구(풍문또는보도)에대한답변", "20261108000032")], 2)],
        })
        items, errors = P.collect_dart("KEY", PCFG["dart"], self.codes, NOW, f, lambda *a: None, sleep=0)
        self.assertEqual(errors, [])
        self.assertEqual(len(items), 3)
        self.assertEqual(sum(u.startswith(P.DART_LIST) for u in f.urls), 3)
        self.assertIn("bgn_de=20261108", f.urls[0])              # 낮에는 오늘만

    def test_early_morning_includes_yesterday(self):
        f = FakeFetcher()
        P.collect_dart("KEY", PCFG["dart"], self.codes, datetime(2026, 11, 7, 20, 0, tzinfo=timezone.utc), f,
                       lambda *a: None, sleep=0)
        self.assertIn("bgn_de=20261107", f.urls[0])
        self.assertIn("end_de=20261108", f.urls[0])


class TestGdelt(unittest.TestCase):
    def setUp(self):
        self.tagger = P.english_tagger(NAMES, PCFG["en_aliases"], set())
        self.tiers = C.Tiers(FILTERS["_sources"])

    def test_query(self):
        self.assertEqual(P.gdelt_query(["high bandwidth memory", "HBM4", "K-pop"]),
                         '("high bandwidth memory" OR HBM4 OR "K-pop") sourcelang:english')
        self.assertEqual(P.gdelt_query(["Nvidia"]), "Nvidia sourcelang:english")

    def test_rate_limit_and_empty(self):
        with self.assertRaises(P.RateLimited):
            P.parse_gdelt(b"Please limit requests to one every 5 seconds or contact us.")
        self.assertEqual(P.parse_gdelt(b""), [])
        self.assertEqual(P.parse_gdelt(b'{"articles": [{"url": "x"}]}'), [{"url": "x"}])

    def test_filter_domains_title_and_tags(self):
        arts = [
            art("https://www.reuters.com/a", "SK Hynix to boost HBM4 output next year - Reuters"),
            art("https://spam.example.com/b", "SK Hynix to boost HBM4 output next year"),        # 허용 목록 밖
            art("https://asia.nikkei.com/c", "Samsung wins Nvidia nod for chips in new deal"),   # 산업 종목(sec) 태그로 통과
            art("https://www.reuters.com/d", "Weather turns cold across the region this week"), # 관련 없음
            art("https://www.reuters.com/e", "Micron sees record memory demand", "20261105T000000Z"),  # 너무 오래됨
        ]
        out = P.gdelt_items(arts, CHAINS[0], PCFG["gdelt"]["queries"]["hbm"], PCFG["gdelt"]["domains"],
                            self.tagger, self.tiers, NOW)
        titles = [o["title"] for o in out]
        self.assertEqual(titles, ["SK Hynix to boost HBM4 output next year", "Samsung wins Nvidia nod for chips in new deal"])
        self.assertEqual(out[0]["source"], "Reuters")
        self.assertEqual(out[0]["companies"], ["skh"])
        self.assertEqual(out[1]["source"], "Nikkei Asia")          # 더 긴 도메인이 이긴다
        self.assertEqual(out[1]["companies"], ["sec"])
        self.assertEqual(out[0]["tier"], 1)
        self.assertEqual(out[0]["kind"], P.KIND_OVERSEAS)

    def test_rotation_wraps(self):
        ids = ["a", "b", "c", "d", "e"]
        hour = datetime(2026, 11, 8, 0, 0, tzinfo=timezone.utc)
        seen = set()
        for h in range(5):
            seen.update(P.rotation(ids, 2, hour + timedelta(hours=h)))
        self.assertEqual(seen, set(ids))
        self.assertEqual(len(P.rotation(ids, 2, hour)), 2)
        self.assertEqual(P.rotation([], 2, hour), [])

    def test_retry_once_on_rate_limit(self):
        ok = gdelt_page([art("https://www.reuters.com/a", "Shipbuilding orders surge in Korea as LNG carrier demand grows")])
        f = FakeFetcher(gdelt=[b"Please limit requests to one every 5 seconds", ok])
        res, errors, done = P.collect_gdelt([CHAINS[2]], {**PCFG["gdelt"], "per_run": 1}, self.tagger, self.tiers,
                                            NOW, f, lambda *a: None, sleep=0)
        self.assertEqual(errors, [])
        self.assertEqual(done, ["ship"])
        self.assertEqual(len(res["ship"]), 1)

    def test_budget_stops_early(self):
        calls = []

        def clock():                     # 처음 잰 뒤로는 100초가 지난 것처럼
            calls.append(1)
            return 0 if len(calls) == 1 else 100
        f = FakeFetcher(gdelt=[gdelt_page([]), gdelt_page([])])
        res, errors, done = P.collect_gdelt(CHAINS, PCFG["gdelt"], self.tagger, self.tiers, NOW, f,
                                            lambda *a: None, sleep=1, clock=clock)
        self.assertEqual(len(done), 1)


class TestMerge(unittest.TestCase):
    def disc(self, rno, title, cid="sec"):
        return {"title": title, "link": P.DART_VIEW + rno, "published": NOW, "source": P.DART_SOURCE,
                "source_url": P.DART_SITE, "companies": [cid], "kind": P.KIND_DISCLOSURE, "tier": 5}

    def news(self, url, title, src="Reuters"):
        return {"title": title, "link": url, "published": NOW - timedelta(hours=1), "source": src,
                "source_url": "https://reuters.com", "companies": [], "kind": P.KIND_OVERSEAS, "tier": 1}

    def test_disclosures_not_grouped_news_grouped(self):
        store = {}
        added = P.merge_public(store, "hbm", [
            self.disc("1", "삼성전자 · 현금ㆍ현물배당결정"),
            self.disc("2", "삼성전자 · 현금ㆍ현물배당결정(자회사)"),      # 제목이 비슷해도 공시는 따로
            self.news("https://reuters.com/a", "SK Hynix to boost HBM4 output next year"),
            self.news("https://nikkei.com/b", "SK Hynix to boost HBM4 output next year, sources say", "Nikkei"),
        ], NOW, 7, 60)
        lst = store["hbm"]
        self.assertEqual(added, 3)
        kinds = sorted(it["kind"] for it in lst)
        self.assertEqual(kinds, [P.KIND_DISCLOSURE, P.KIND_DISCLOSURE, P.KIND_OVERSEAS])
        news = [it for it in lst if it["kind"] == P.KIND_OVERSEAS][0]
        self.assertEqual(news["count"], 2)
        self.assertEqual(news["license"], P.LICENSE[P.KIND_OVERSEAS])
        # 두 번째 실행: 같은 것은 다시 안 들어온다
        again = P.merge_public(store, "hbm", [self.disc("1", "삼성전자 · 현금ㆍ현물배당결정"),
                                              self.news("https://reuters.com/a", "SK Hynix to boost HBM4 output next year")],
                               NOW, 7, 60)
        self.assertEqual(again, 0)
        self.assertEqual(len(store["hbm"]), 3)

    def test_old_items_dropped_and_trimmed(self):
        store = {}
        old = self.disc("9", "삼성전자 · 오래된 공시")
        old["published"] = NOW - timedelta(days=10)
        P.merge_public(store, "hbm", [old] + [self.disc(str(i), "삼성전자 · 공시 %d" % i) for i in range(5)], NOW, 7, 3)
        self.assertEqual(len(store["hbm"]), 3)
        self.assertNotIn("삼성전자 · 오래된 공시", [it["title"] for it in store["hbm"]])


class TestRun(unittest.TestCase):
    def test_end_to_end(self):
        f = FakeFetcher(
            dart={"B": [], "I": [dart_page([
                dart_row("005930", "삼성전자", "현금ㆍ현물배당결정", "20261108000001"),
                dart_row("329180", "HD현대중공업", "단일판매ㆍ공급계약체결", "20261108000002")])]},
            gdelt=[gdelt_page([art("https://www.reuters.com/a", "Micron flags HBM4 supply tightness through 2027")]),
                   gdelt_page([art("https://www.reuters.com/b", "Shipbuilding boom lifts LNG carrier prices to record")])])
        res, errors, stats = P.run(CHAINS, COMPANIES, FILTERS, PCFG, NOW, fetcher=f, log=lambda *a: None,
                                   dart_key="KEY", dart_sleep=0, gdelt_sleep=0, names=NAMES)
        self.assertEqual(errors, [])
        # 삼성전자 공시는 삼성전자가 들어 있는 두 산업(hbm, auto)에 모두 들어간다
        self.assertEqual([i["title"] for i in res["auto"]], ["삼성전자 · 현금ㆍ현물배당결정"])
        self.assertIn("삼성전자 · 현금ㆍ현물배당결정", [i["title"] for i in res["hbm"]])
        self.assertIn("HD현대중공업 · 단일판매ㆍ공급계약체결", [i["title"] for i in res["ship"]])
        self.assertEqual(stats["dart"], 2)
        self.assertEqual(stats["gdelt"], 2)

    def test_no_key_skips_dart(self):
        f = FakeFetcher(gdelt=[gdelt_page([]), gdelt_page([])])
        res, errors, stats = P.run(CHAINS, COMPANIES, FILTERS, PCFG, NOW, fetcher=f, log=lambda *a: None,
                                   dart_key=None, gdelt_sleep=0, names=NAMES)
        self.assertTrue(any(e["source"] == "dart" for e in errors))
        self.assertFalse(any(u.startswith(P.DART_LIST) for u in f.urls))


class TestConfig(unittest.TestCase):
    """실제 설정 파일이 서로 맞는지."""

    def test_public_sources_matches_chains_and_companies(self):
        chains, companies, _ = C.load_config()
        cfg = P.load_public_config()
        ids = {c["id"] for c in chains}
        self.assertTrue(set(cfg["gdelt"]["queries"]) <= ids, set(cfg["gdelt"]["queries"]) - ids)
        self.assertTrue(set(cfg["en_aliases"]) <= set(companies), set(cfg["en_aliases"]) - set(companies))
        re.compile(cfg["dart"]["include"])
        re.compile(cfg["dart"]["exclude"])
        for terms in cfg["gdelt"]["queries"].values():
            self.assertTrue(all(len(t) >= 3 for t in terms), terms)

    def test_english_names_from_map(self):
        names = P.english_names()
        self.assertGreater(len(names), 500)
        self.assertEqual(names.get("sec"), "Samsung Electronics")


if __name__ == "__main__":
    unittest.main()
