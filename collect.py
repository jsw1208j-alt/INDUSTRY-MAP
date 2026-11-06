"""공급망 뉴스 수집기.

매시간 실행되어 산업별 검색어로 구글 뉴스 RSS를 훑고,
기사에 나온 종목을 태그하고, 같은 사건을 다룬 기사를 묶어
data/news.json 에 저장한다. 파이썬 표준 라이브러리만 쓴다.

실행:  python collect.py            (실제 수집)
       python collect.py --dry-run  (저장하지 않고 결과만 출력)
"""

import argparse
import email.utils
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; supply-news-collector/1.0)"


# ───────────────────────── 설정 읽기

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def load_config():
    chains = load_json(CONFIG / "chains.json")["chains"]
    companies = load_json(CONFIG / "companies.json")
    filters = load_json(CONFIG / "filters.json", {})
    filters["_sources"] = load_json(CONFIG / "sources.json", {})
    return chains, companies, filters


# ───────────────────────── 검색

def build_query(terms):
    """["AI 설비투자", "HBM"] -> '"AI 설비투자" OR HBM'"""
    parts = ['"%s"' % t if " " in t else t for t in terms]
    return " OR ".join(parts)


def rss_url(query, window="1d"):
    q = "%s when:%s" % (query, window)
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})


def fetch(url, retries=2, timeout=20):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # 네트워크 오류는 잠깐 쉬고 다시
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def parse_rss(xml_bytes):
    """RSS 바이트 -> [{title, link, published(datetime UTC), source, source_url}]"""
    out = []
    root = ET.fromstring(xml_bytes)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None and src_el.text else ""
        source_url = src_el.get("url", "") if src_el is not None else ""
        if not title or not link:
            continue
        try:
            published = email.utils.parsedate_to_datetime(pub).astimezone(timezone.utc) if pub else None
        except (TypeError, ValueError):
            published = None
        title = html.unescape(title)
        # 구글 뉴스 제목은 "제목 - 언론사" 꼴이라 뒤의 언론사 이름을 뗀다
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)].strip()
        out.append({"title": title, "link": link, "published": published,
                    "source": source, "source_url": source_url})
    return out


# ───────────────────────── 종목 태그

HANGUL = re.compile(r"[가-힣]")
LATIN_OR_DIGIT = re.compile(r"[A-Za-z0-9]")


class Tagger:
    """기사 제목에서 종목 이름을 찾는다.

    - 긴 이름부터 맞춘다: 'LG에너지솔루션'이 잡히면 그 안의 'LG'는 따로 잡지 않는다.
    - 영문 이름은 앞뒤가 영문·숫자가 아닐 때만 인정한다: 'KT'는 'KTX'에서 안 잡힌다.
    - 두 글자 이하 한글 이름은 앞 글자가 한글이 아닐 때만 인정한다: '델'은 '모델'에서 안 잡힌다.
    - block_after: 이름 바로 뒤에 이 글자가 오면 무시한다: '메타버스', 'LG트윈스'.
    """

    def __init__(self, companies):
        self.entries = []
        for cid, c in companies.items():
            for a in c.get("aliases", []):
                if a:
                    self.entries.append((a, cid, c.get("block_after", [])))
        self.entries.sort(key=lambda e: -len(e[0]))

    def tag(self, text):
        taken = [False] * len(text)
        found = []
        low = text.lower()
        for alias, cid, block_after in self.entries:
            a = alias.lower()
            start = 0
            while True:
                i = low.find(a, start)
                if i < 0:
                    break
                j = i + len(a)
                start = i + 1
                if any(taken[i:j]):
                    continue
                before = text[i - 1] if i > 0 else ""
                after = text[j:]
                if not HANGUL.search(alias):
                    if (before and LATIN_OR_DIGIT.match(before)) or (after and LATIN_OR_DIGIT.match(after[0])):
                        continue
                elif len(alias) <= 2 and before and HANGUL.match(before):
                    continue
                if any(after.startswith(b) for b in block_after):
                    continue
                for k in range(i, j):
                    taken[k] = True
                if cid not in found:
                    found.append(cid)
        return found


# ───────────────────────── 언론사 등급

class Tiers:
    """언론사 이름이나 사이트 주소로 등급(1이 가장 높음)을 정한다."""

    def __init__(self, cfg):
        cfg = cfg or {}
        self.default = int(cfg.get("default_tier", 5))
        self.names, self.domains = {}, []
        for tier, spec in (cfg.get("tiers") or {}).items():
            for n in spec.get("names", []):
                self.names[self.key(n)] = int(tier)
            for d in spec.get("domains", []):
                self.domains.append((d.lower().lstrip("."), int(tier)))
        self.domains.sort(key=lambda x: -len(x[0]))   # biz.chosun.com 이 chosun.com 보다 먼저

    @staticmethod
    def key(name):
        return re.sub(r"\s+", "", name or "").lower()

    def __call__(self, source, source_url=""):
        host = urllib.parse.urlparse(source_url or "").netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        for d, t in self.domains:
            if host == d or host.endswith("." + d):
                return t
        return self.names.get(self.key(source), self.default)


# ───────────────────────── 같은 사건 묶기

def norm(s):
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", s)        # [단독] (종합) 같은 꼬리표 제거
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower()


def bigrams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def similar(a, b, threshold=0.5):
    x, y = bigrams(a), bigrams(b)
    if not x or not y:
        return False
    return len(x & y) / len(x | y) >= threshold


# ───────────────────────── 저장소 병합

def item_id(link):
    return hashlib.sha1(link.encode("utf-8")).hexdigest()[:12]


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def title_matches_chain(title, terms, tags, chain_companies):
    """검색은 본문까지 훑으므로, 제목에 검색어나 이 산업 종목이 있는 기사만 남긴다."""
    t = norm(title)
    if any(norm(term) in t for term in terms):
        return True
    return any(c in chain_companies for c in tags)


MAX_ARTICLES = 12   # 한 묶음에 보관할 기사 수


def article_of(n):
    return {"title": n["title"], "link": n["link"], "source": n["source"], "site": n.get("source_url", ""),
            "tier": n.get("tier", 5), "published": iso(n["published"])}


def best_first(arts):
    """등급 높은 순, 같은 등급이면 먼저 나온 순."""
    return sorted(arts, key=lambda a: (a.get("tier", 5), a["published"]))


def refresh_cluster(it):
    """묶음 안 기사 중 가장 높은 등급 기사를 대표 제목으로 삼는다."""
    arts = best_first(it["articles"])
    it["articles"] = arts[:MAX_ARTICLES]
    top = arts[0]
    it["title"], it["link"], it["source"], it["tier"] = top["title"], top["link"], top["source"], top.get("tier", 5)
    it["published"] = min(a["published"] for a in arts)          # 이 일이 처음 보도된 시각
    it["count"] = max(it.get("count", 1), len(arts))
    it["also"] = [a["source"] for a in arts[1:] if a["source"] != top["source"]][:6]


def upgrade(it):
    """예전 형식(articles 없음)으로 저장된 항목을 새 형식으로 바꾼다."""
    if "articles" not in it:
        it["articles"] = [{"title": it["title"], "link": it["link"], "source": it["source"], "site": "",
                           "tier": it.get("tier", 5), "published": it["published"]}]
    return it


def retier(store_chains, tiers):
    """등급표(config/sources.json)가 바뀌었을 수 있으니 이미 모인 기사의 등급을 다시 매기고 대표 제목을 고른다."""
    for lst in store_chains.values():
        for it in lst:
            upgrade(it)
            for a in it["articles"]:
                a["tier"] = tiers(a.get("source", ""), a.get("site", ""))
            refresh_cluster(it)


def merge(store, chain_id, new_items, now, keep_days, max_per_chain):
    """new_items 를 store[chain_id] 에 합친다. 같은 링크는 건너뛰고, 비슷한 제목은 한 묶음으로."""
    lst = [upgrade(it) for it in store.setdefault(chain_id, [])]
    store[chain_id] = lst
    known = set()                      # 이미 본 기사(묶음에 들어간 것 포함)의 id
    for it in lst:
        known.add(it["id"])
        known.update(it.get("dups", []))
        known.update(item_id(a["link"]) for a in it["articles"])
    added = 0
    for n in new_items:
        nid = item_id(n["link"])
        if nid in known:
            continue
        twin = next((it for it in lst
                     if abs((parse_iso(it["published"]) - n["published"]).total_seconds()) < 48 * 3600
                     and any(similar(a["title"], n["title"]) for a in it["articles"])), None)
        if twin:
            twin["articles"].append(article_of(n))
            twin["count"] = twin.get("count", 1) + 1
            twin.setdefault("dups", []).append(nid)
            for c in n["companies"]:
                if c not in twin["companies"]:
                    twin["companies"].append(c)
            refresh_cluster(twin)
            known.add(nid)
            continue
        it = {"id": nid, "first_seen": iso(now), "companies": list(n["companies"]),
              "count": 1, "articles": [article_of(n)]}
        refresh_cluster(it)
        lst.append(it)
        known.add(nid)
        added += 1
    cutoff = now - timedelta(days=keep_days)
    lst[:] = [it for it in lst if parse_iso(it["published"]) >= cutoff]
    lst.sort(key=lambda it: it["published"], reverse=True)
    del lst[max_per_chain:]
    return added


# ───────────────────────── 실행

def collect(chains, companies, filters, fetcher=fetch, now=None, sleep=1.0, log=print):
    now = now or datetime.now(timezone.utc)
    tagger = Tagger(companies)
    tiers = Tiers(filters.get("_sources"))
    exclude = [re.compile(p) for p in filters.get("exclude_title", [])]
    max_age = timedelta(hours=filters.get("max_age_hours", 36))
    results, errors = {}, []

    for ch in chains:
        terms = [t for q in ch["queries"] for t in q]
        chain_cos = set(ch.get("companies", []))
        picked, seen = [], set()
        for q in ch["queries"]:
            query = build_query(q)
            try:
                raw = fetcher(rss_url(query))
                entries = parse_rss(raw)
            except Exception as e:
                errors.append({"chain": ch["id"], "query": query, "error": str(e)[:200]})
                log("  ! %s 검색 실패: %s" % (ch["id"], e))
                continue
            for e in entries:
                if e["link"] in seen or not e["published"]:
                    continue
                if now - e["published"] > max_age or e["published"] > now + timedelta(hours=1):
                    continue
                if any(p.search(e["title"]) for p in exclude):
                    continue
                tags = tagger.tag(e["title"])
                if not title_matches_chain(e["title"], terms, tags, chain_cos):
                    continue
                e["companies"] = tags
                e["tier"] = tiers(e["source"], e.get("source_url", ""))
                picked.append(e)
                seen.add(e["link"])
            if sleep:
                time.sleep(sleep)
        picked.sort(key=lambda e: e["published"])   # 오래된 것부터 넣어야 묶음의 대표가 첫 보도가 된다
        results[ch["id"]] = picked
        log("%-9s %3d건" % (ch["id"], len(picked)))
    return results, errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="저장하지 않고 결과만 출력")
    args = ap.parse_args()

    chains, companies, filters = load_config()
    now = datetime.now(timezone.utc)
    results, errors = collect(chains, companies, filters, now=now)

    store_path = DATA / "news.json"
    store = load_json(store_path, {"chains": {}})
    retier(store["chains"], Tiers(filters.get("_sources")))
    added_total = 0
    for ch in chains:
        added_total += merge(store["chains"], ch["id"], results.get(ch["id"], []), now,
                             filters.get("keep_days", 7), filters.get("max_per_chain", 60))
    store["updated"] = iso(now)
    store["chain_titles"] = {c["id"]: c["title"] for c in chains}

    failed_all = len(errors) == sum(len(c["queries"]) for c in chains)
    status = {
        "last_run": iso(now),
        "last_run_kst": now.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
        "added": added_total,
        "errors": errors,
        "ok": not failed_all,
    }
    print("새 기사 %d건, 실패한 검색 %d개" % (added_total, len(errors)))

    if args.dry_run:
        print(json.dumps({k: v[:3] for k, v in store["chains"].items()}, ensure_ascii=False, indent=1)[:3000])
        return 0
    DATA.mkdir(exist_ok=True)
    with open(store_path, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=1)
    with open(DATA / "status.json", "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    return 1 if failed_all else 0


if __name__ == "__main__":
    sys.exit(main())
