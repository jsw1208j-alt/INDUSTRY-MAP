"""출시판 수집기 테스트. 인터넷 없이 돈다.  python -m unittest test_collect_public.py"""

import json
import re
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from datetime import datetime, timedelta, timezone

import collect as C
import collect_public as P

NOW = datetime(2026, 11, 8, 3, 0, tzinfo=timezone.utc)          # 한국 12시
TODAY = "20261108"

CHAINS = [
    {"id": "hbm", "title": "HBM·메모리", "queries": [["HBM"]], "companies": ["skh", "sec", "mu"]},
    {"id": "auto", "title": "자동차", "queries": [["자동차"]], "companies": ["hmc", "sec"]},
    {"id": "ship", "title": "조선", "queries": [["조선"]], "companies": ["hhi"]},
    {"id": "content", "title": "엔터·콘텐츠", "queries": [["K팝"]], "companies": []},
    {"id": "robot", "title": "로봇", "queries": [["휴머노이드"]], "companies": []},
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
    "press_terms": {"hbm": ["메모리", "HBM"], "auto": ["자동차"], "ship": ["조선", "LNG 운반선"], "robot": ["로봇"],
                    "content": ["콘텐츠"]},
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


PRESS_SRC = {"name": "산업통상부", "list_url": "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c",
             "board": "ATCL3f49a5a8c", "site": "https://www.motir.go.kr", "license": "공공누리 제1유형"}


def press_row(no, title, dept, date):
    """산업통상부 목록 화면의 한 줄 (2026-11-08 실제 모양을 줄인 것)"""
    return """
    <tr>
      <td class="num">%s</td>
      <td><span class="badge-category"><i>보도자료</i></span></td>
      <td class="ta-l"><div class="board-link">
        <a href="/kor/article/ATCL3f49a5a8c/%s/view?mno=&amp;pageIndex=1" onclick="article.view('%s'); return false;">
          <i>%s</i>
        </a>
        <span class="badge-new"><i><img src="/images/ico/ico_new01.png" alt="새글" /></i></span>
      </div></td>
      <td><i>%s</i></td>
      <td>%s</td>
      <td>255</td>
    </tr>""" % (no, no, no, title, dept, date)


def press_page(rows):
    return ("<html><body><table><thead><tr><th>번호</th><th>제목</th></tr></thead><tbody>%s</tbody></table></body></html>"
            % "".join(rows)).encode()


def atom_entry(form, name, cik, acc, updated, items=()):
    summary = "&lt;b&gt;Filed:&lt;/b&gt; 2026-11-06 &lt;b&gt;AccNo:&lt;/b&gt; %s" % acc + "".join(
        "&lt;br&gt;Item %s: something" % i for i in items)
    return """<entry>
  <title>%s - %s (%010d) (Filer)</title>
  <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/%d/%s-index.htm"/>
  <summary type="html">%s</summary>
  <updated>%s</updated>
  <category scheme="https://www.sec.gov/" label="form type" term="%s"/>
  <id>urn:tag:sec.gov,2008:accession-number=%s</id>
</entry>""" % (form, name, cik, cik, acc.replace("-", ""), summary, updated, form, acc)


def atom_page(entries):
    return ('<?xml version="1.0" encoding="ISO-8859-1" ?>\n<feed xmlns="http://www.w3.org/2005/Atom">'
            "<title>Latest Filings</title>%s</feed>" % "".join(entries)).encode("iso-8859-1")


EMPTY_ATOM = atom_page([])
CIKS = {1045810: "mu", 320193: "hhi"}     # 시험용 (실제 회사와 무관)


class FakeFetcher:
    def __init__(self, dart=None, gdelt=None, press=None, sec=None):
        self.dart = dart or {}        # pblntf_ty -> [응답 바이트, ...] (쪽 순서)
        self.gdelt = gdelt or []      # 차례대로 돌려줄 응답
        self.press = press            # 보도자료 목록 화면
        self.sec = sec or {}          # 서식(8-K/6-K) -> [쪽 응답, ...]
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        q = dict(re.findall(r"([a-z_]+)=([^&]*)", url))
        if url.startswith(P.DART_LIST):
            pages = self.dart.get(q["pblntf_ty"], [])
            i = int(q["page_no"]) - 1
            return pages[i] if i < len(pages) else json.dumps({"status": "013"}).encode()
        if url.startswith("https://www.sec.gov/cgi-bin/browse-edgar"):
            pages = self.sec.get(urllib.parse.unquote(q["type"]), [])
            i = int(q["start"]) // 100
            return pages[i] if i < len(pages) else EMPTY_ATOM
        if url.startswith("https://www.motir.go.kr"):
            return self.press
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


class TestPress(unittest.TestCase):
    def test_parse_list(self):
        rows = P.parse_press_list(press_page([
            press_row("172389", "한류 열기 타고 K-소비재,  대양주 시장 공략한다", "무역진흥과", "2026-11-08"),
            press_row("172388", "HBM 등 &quot;첨단 메모리&quot; 수출 역대 최대", "반도체과", "2026-11-06"),
        ]), PRESS_SRC)
        self.assertEqual([r["id"] for r in rows], ["172389", "172388"])
        self.assertEqual(rows[0]["title"], "한류 열기 타고 K-소비재, 대양주 시장 공략한다")
        self.assertEqual(rows[1]["title"], 'HBM 등 "첨단 메모리" 수출 역대 최대')
        self.assertEqual(rows[0]["dept"], "무역진흥과")
        self.assertEqual(rows[0]["link"],
                         "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172389/view?mno=&pageIndex=1")

    def test_items_go_to_matching_chains_only(self):
        rows = [{"id": "1", "title": "HBM 등 첨단 메모리 수출 역대 최대", "date": "2026-11-08", "link": "https://x/1", "dept": "반도체과"},
                {"id": "2", "title": "여성공학인의 도전과 성장을 지원한다", "date": "2026-11-08", "link": "https://x/2", "dept": ""},
                {"id": "3", "title": "HBM 수출 지원 대책", "date": "2026-10-20", "link": "https://x/3", "dept": ""}]   # 너무 오래됨
        out = P.press_items(rows, PRESS_SRC, CHAINS, C.Tagger(COMPANIES), NOW, PCFG["press_terms"])
        self.assertEqual(list(out), ["hbm"])
        self.assertEqual(out["hbm"][0]["source"], "산업통상부")
        self.assertEqual(out["hbm"][0]["license"], "공공누리 제1유형")
        self.assertEqual(out["hbm"][0]["kind"], P.KIND_PRESS)
        self.assertEqual(out["hbm"][0]["published"], NOW)

    def test_press_terms_not_news_queries(self):
        """'K팝'은 콘텐츠 뉴스 검색어지만 보도자료 분류에는 쓰지 않는다 (실제 사례)."""
        rows = [{"id": "1", "title": "K팝 추고 태권도 품새까지…킨텍스 달군 K-로봇", "date": "2026-11-08", "link": "https://x/1"}]
        out = P.press_items(rows, PRESS_SRC, CHAINS, C.Tagger(COMPANIES), NOW, PCFG["press_terms"])
        self.assertEqual(list(out), ["robot"])

    def test_parse_rss(self):
        """과기정통부 RSS 모양 (2026-11-09 실제 응답을 줄인 것)"""
        raw = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>보도자료</title>
<item><title><![CDATA[한-네덜란드, 첫 과학기술공동위 개최 첨단 과학기술 협력 본격화]]></title>
<link><![CDATA[https://www.msit.go.kr/bbs/view.do?sCode=user&bbsSeqNo=94&nttSeqNo=3187932]]></link>
<content:encoded><![CDATA[]]></content:encoded><pubDate><![CDATA[2026.11.06]]></pubDate></item>
<item><title><![CDATA[과기정통부, 자율형 인공지능 이용 환경 인증 안내서 발간]]></title>
<link><![CDATA[https://www.msit.go.kr/bbs/view.do?sCode=user&bbsSeqNo=94&nttSeqNo=3187929]]></link>
<pubDate><![CDATA[2026.11.5]]></pubDate></item>
</channel></rss>""".encode()
        src = {"name": "과학기술정보통신부", "type": "rss", "list_url": "https://www.msit.go.kr/user/rss/rss.do?bbsSeqNo=94",
               "site": "https://www.msit.go.kr", "license": "공공누리 제1유형"}
        rows = P.parse_press_rss(raw, src)
        self.assertEqual([r["id"] for r in rows], ["3187932", "3187929"])
        self.assertEqual(rows[1]["date"], "2026-11-05")
        self.assertTrue(rows[0]["link"].startswith("https://www.msit.go.kr/bbs/view.do"))
        f = FakeFetcher(press=raw)
        f.__class__ = type("F", (FakeFetcher,), {"__call__": lambda self, url: raw})
        res, errors, used = P.collect_press([src], CHAINS + [{"id": "software", "title": "소프트웨어", "companies": []}],
                                            C.Tagger(COMPANIES), NOW, f, lambda *a: None, {"software": ["인공지능"]})
        self.assertEqual(errors, [])
        self.assertEqual([i["title"] for i in res["software"]], ["과기정통부, 자율형 인공지능 이용 환경 인증 안내서 발간"])

    def test_company_name_does_not_spread_release(self):
        """종목 이름은 칩으로만: 삼성전자가 hbm·auto 두 산업에 있어도 '메모리'가 있는 hbm 에만 들어간다."""
        rows = [{"id": "1", "title": "삼성전자와 차세대 메모리 공동연구", "date": "2026-11-08", "link": "https://x/1"}]
        out = P.press_items(rows, PRESS_SRC, CHAINS, C.Tagger(COMPANIES), NOW, PCFG["press_terms"])
        self.assertEqual(list(out), ["hbm"])
        self.assertEqual(out["hbm"][0]["companies"], ["sec"])

    def test_layout_change_is_reported(self):
        f = FakeFetcher(press=b"<html><body>\xec\xa0\x90\xea\xb2\x80</body></html>")
        res, errors, used = P.collect_press([PRESS_SRC], CHAINS, C.Tagger(COMPANIES), NOW, f, lambda *a: None,
                                            PCFG["press_terms"])
        self.assertEqual(used, [])
        self.assertIn("모양", errors[0]["error"])


class TestSec(unittest.TestCase):
    def test_parse_atom_and_titles(self):
        rows = P.parse_sec_atom(atom_page([
            atom_entry("8-K", "MICRON TECHNOLOGY INC", 1045810, "0001045810-26-000001", "2026-11-07T21:05:00-05:00",
                       ["2.02", "9.01"]),
            atom_entry("8-K", "MICRON TECHNOLOGY INC", 1045810, "0001045810-26-000001", "2026-11-07T21:05:00-05:00",
                       ["2.02", "9.01"]),          # 같은 접수번호(공동 제출자 줄)는 한 번만
            atom_entry("6-K", "TAIWAN SEMICONDUCTOR", 1046179, "0001046179-26-000002", "2026-11-07T20:00:00-05:00"),
        ]))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["cik"], 1045810)
        self.assertEqual(rows[0]["items"], ["2.02", "9.01"])
        self.assertEqual(rows[0]["updated"], datetime(2026, 11, 8, 2, 5, tzinfo=timezone.utc))
        self.assertEqual(P.sec_title("8-K", ["2.02", "9.01"]), "8-K 실적 발표")
        self.assertEqual(P.sec_title("8-K/A", ["5.02"]), "8-K 정정 경영진·이사 변경")
        self.assertEqual(P.sec_title("6-K", []), "6-K 해외 발행사 보고")
        self.assertEqual(P.sec_title("8-K", []), "8-K 수시공시")

    def test_only_card_companies_and_skip_exhibit_only(self):
        rows = P.parse_sec_atom(atom_page([
            atom_entry("8-K", "MICRON", 1045810, "a-1", "2026-11-08T01:00:00+00:00", ["1.01"]),
            atom_entry("8-K", "MICRON", 1045810, "a-2", "2026-11-08T01:10:00+00:00", ["9.01"]),   # 첨부서류만
            atom_entry("8-K", "SOMEONE ELSE", 999, "a-3", "2026-11-08T01:20:00+00:00", ["2.02"]),  # 카드에 없는 회사
        ]))
        out = P.sec_items(rows, CIKS, COMPANIES, {})
        self.assertEqual([o["title"] for o in out], ["마이크론 · 8-K 중요 계약 체결"])
        self.assertEqual(out[0]["companies"], ["mu"])
        self.assertEqual(out[0]["source"], "SEC EDGAR")
        self.assertEqual(out[0]["kind"], P.KIND_DISCLOSURE)

    def test_paging_stops_at_lookback(self):
        new = [atom_entry("8-K", "MICRON", 1045810, "n-%d" % i, "2026-11-08T02:%02d:00+00:00" % i, ["8.01"]) for i in range(3)]
        old = [atom_entry("8-K", "MICRON", 1045810, "o-1", "2026-11-07T10:00:00+00:00", ["8.01"])]
        f = FakeFetcher(sec={"8-K": [atom_page(new + old), atom_page(new)]})
        items, errors = P.collect_sec({"forms": {"8-K": 4}, "lookback_hours": 6}, CIKS, COMPANIES, NOW, f,
                                      lambda *a: None, sleep=0)
        self.assertEqual(errors, [])
        self.assertEqual(len(items), 3)                      # 6시간보다 오래된 것은 뺀다
        self.assertEqual(sum("browse-edgar" in u for u in f.urls), 1)   # 오래된 공시가 나와서 다음 쪽은 안 받음

    def test_cik_map_from_cards(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "mu.json").write_text(json.dumps({"id": "mu", "_fin": {"src": "sec", "filings": [
                {"url": "https://www.sec.gov/Archives/edgar/data/723125/000072312526000001/x.htm"}]}}))
            (d / "sec.json").write_text(json.dumps({"id": "sec", "_fin": {"src": "dart", "filings": []}}))
            (d / "index.json").write_text("{}")
            self.assertEqual(P.sec_cik_map(d), {723125: "mu"})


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
                   gdelt_page([art("https://www.reuters.com/b", "Shipbuilding boom lifts LNG carrier prices to record")])],
            sec={"8-K": [atom_page([atom_entry("8-K", "MICRON", 1045810, "s-1", "2026-11-08T02:00:00+00:00", ["2.02"])])]})
        res, errors, stats = P.run(CHAINS, COMPANIES, FILTERS, PCFG, NOW, fetcher=f, log=lambda *a: None,
                                   dart_key="KEY", dart_sleep=0, gdelt_sleep=0, names=NAMES, cik_map=CIKS, sec_sleep=0)
        self.assertEqual(errors, [])
        # 삼성전자 공시는 삼성전자가 들어 있는 두 산업(hbm, auto)에 모두 들어간다
        self.assertEqual([i["title"] for i in res["auto"]], ["삼성전자 · 현금ㆍ현물배당결정"])
        self.assertIn("삼성전자 · 현금ㆍ현물배당결정", [i["title"] for i in res["hbm"]])
        self.assertIn("HD현대중공업 · 단일판매ㆍ공급계약체결", [i["title"] for i in res["ship"]])
        self.assertEqual(stats["dart"], 2)
        self.assertEqual(stats["gdelt"], 2)
        self.assertEqual(stats["sec"], 1)
        self.assertIn("마이크론 · 8-K 실적 발표", [i["title"] for i in res["hbm"]])

    def test_press_and_credits(self):
        cfg = dict(PCFG, press=[PRESS_SRC], gdelt=dict(PCFG["gdelt"], enabled=False))
        f = FakeFetcher(dart={"B": [], "I": []},
                        press=press_page([press_row("9", "조선업 LNG 운반선 수주 지원", "조선해양플랜트과", "2026-11-08")]))
        res, errors, stats = P.run(CHAINS, COMPANIES, FILTERS, cfg, NOW, fetcher=f, log=lambda *a: None,
                                   dart_key="KEY", dart_sleep=0, gdelt_sleep=0, names=NAMES, cik_map=CIKS, sec_sleep=0)
        self.assertEqual(errors, [])
        self.assertEqual([i["title"] for i in res["ship"]], ["조선업 LNG 운반선 수주 지원"])
        self.assertEqual(stats["press"], 1)
        self.assertEqual([c["name"] for c in stats["credits"]],
                         ["금융감독원 전자공시시스템(DART)", "미국 SEC EDGAR", "산업통상부 보도자료 (공공누리 제1유형)"])
        self.assertFalse(any(u.startswith(P.GDELT_DOC) for u in f.urls))
        store = {}
        P.merge_public(store, "ship", res["ship"] * 2, NOW, 7, 60)       # 같은 보도자료는 한 번만
        self.assertEqual(len(store["ship"]), 1)
        self.assertEqual(store["ship"][0]["kind"], P.KIND_PRESS)
        self.assertEqual(store["ship"][0]["license"], "공공누리 제1유형")

    def test_no_key_skips_dart(self):
        f = FakeFetcher(gdelt=[gdelt_page([]), gdelt_page([])])
        res, errors, stats = P.run(CHAINS, COMPANIES, FILTERS, PCFG, NOW, fetcher=f, log=lambda *a: None,
                                   dart_key=None, gdelt_sleep=0, names=NAMES, cik_map=CIKS, sec_sleep=0)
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
        self.assertTrue(set(cfg["press_terms"]) <= ids, set(cfg["press_terms"]) - ids)
        re.compile(cfg["dart"]["include"])
        re.compile(cfg["dart"]["exclude"])
        for terms in cfg["gdelt"]["queries"].values():
            self.assertTrue(all(len(t) >= 3 for t in terms), terms)
        for p in cfg.get("press", []):
            need = {"name", "list_url", "site", "license"} | (set() if p.get("type") == "rss" else {"board"})
            self.assertTrue(need <= set(p), p)
            self.assertIn("공공누리 제1유형", p["license"])

    def test_english_names_from_map(self):
        names = P.english_names()
        self.assertGreater(len(names), 500)
        self.assertEqual(names.get("sec"), "Samsung Electronics")


if __name__ == "__main__":
    unittest.main()
