"""출시판 뉴스 수집기.

출시판(공개용)에는 이용 조건이 확인된 자료만 싣는다. 지금 모으는 것은 둘이다.

  1. 공시: 금융감독원 전자공시(DART). 지도에 있는 한국 상장사의 주요 공시.
  2. 해외 기사: GDELT Project 의 기사 색인. 정해 둔 해외 언론의 영어 기사 제목과 링크만.

결과는 data/public_news.json 에 개인판 data/news.json 과 같은 모양으로 저장해서
화면(index·map·company)을 그대로 쓴다. 구글 뉴스는 쓰지 않는다.

개인판 수집기(collect.py)가 검색 사이에 쉬는 동안 같이 돌도록 만들었다.
그래서 GitHub Actions 사용 시간이 거의 늘지 않는다. 파이썬 표준 라이브러리만 쓴다.

실행:  python collect_public.py            (실제 수집)
       python collect_public.py --dry-run  (저장하지 않고 결과만 출력)
환경 변수: DART_API_KEY (없으면 공시는 건너뛴다)
"""

import argparse
import functools
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import collect as C   # 종목 태그·기사 묶기·저장 형식은 개인판 수집기와 같이 쓴다

OUT = C.DATA / "public_news.json"
STATUS = C.DATA / "public_status.json"

DART_LIST = "https://opendart.fss.or.kr/api/list.json"
DART_VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
DART_SITE = "https://dart.fss.or.kr"
DART_SOURCE = "DART 전자공시"
GDELT_DOC = "https://api.gdeltproject.org/api/v2/doc/doc"

KIND_DISCLOSURE = "공시"
KIND_OVERSEAS = "해외 기사"
LICENSE = {
    KIND_DISCLOSURE: "공시 · 금융감독원 DART",
    KIND_OVERSEAS: "제목·링크만 · 기사 목록 GDELT Project",
}
CREDITS = [
    {"name": "금융감독원 전자공시시스템(DART)", "url": "https://dart.fss.or.kr"},
    {"name": "GDELT Project", "url": "https://www.gdeltproject.org/"},
]


# ───────────────────────── 설정

def load_public_config():
    return C.load_json(C.CONFIG / "public_sources.json", {})


def english_names(map_html_path=C.ROOT / "map.html"):
    """지도(map.html)의 PROF 에서 회사별 영어 이름을 읽는다. {id: "Samsung Electronics"}"""
    try:
        with open(map_html_path, encoding="utf-8") as f:
            s = f.read()
    except FileNotFoundError:
        return {}
    m = re.search(r"^const PROF = (\{.*?\});\s*$", s, re.M)
    if not m:
        return {}
    try:
        prof = json.loads(m.group(1))
    except ValueError:
        return {}
    return {cid: v[0] for cid, v in prof.items() if isinstance(v, list) and v and isinstance(v[0], str)}


def english_tagger(names, extra_aliases, skip):
    """영어 제목용 종목 태그. 개인판의 Tagger 를 영어 이름으로 만든다."""
    table = {}
    for cid, name in names.items():
        if cid in skip:
            continue
        aliases = [name] + list(extra_aliases.get(cid, []))
        table[cid] = {"aliases": [a for a in aliases if len(a) >= 3]}
    for cid, extra in extra_aliases.items():
        if cid not in table and cid not in skip:
            table[cid] = {"aliases": [a for a in extra if len(a) >= 3]}
    return C.Tagger(table)


def kr_code_map(companies):
    """종목코드 6자리 -> 회사 id (한국 상장사만)"""
    out = {}
    for cid, c in companies.items():
        code = str(c.get("code", ""))
        if c.get("country") == "KR" and re.fullmatch(r"\d{6}", code):
            out.setdefault(code, cid)
    return out


def chains_of(chains):
    """회사 id -> 그 회사가 들어 있는 산업 id 목록"""
    out = {}
    for ch in chains:
        for cid in ch.get("companies", []):
            out.setdefault(cid, []).append(ch["id"])
    return out


# ───────────────────────── 공시 (DART)

def dart_url(key, ty, bgn, end, page):
    return DART_LIST + "?" + urllib.parse.urlencode({
        "crtfc_key": key, "bgn_de": bgn, "end_de": end, "pblntf_ty": ty,
        "page_no": page, "page_count": 100, "sort": "date", "sort_mth": "desc"})


def parse_dart(raw):
    """DART 목록 응답 -> (공시 목록, 전체 쪽수). 데이터 없음(013)은 빈 목록."""
    data = json.loads(raw)
    status = str(data.get("status", ""))
    if status == "013":
        return [], 0
    if status != "000":
        raise RuntimeError("DART %s %s" % (status, data.get("message", "")))
    return data.get("list", []) or [], int(data.get("total_page", 1) or 1)


def dart_published(rcept_dt, now):
    """접수일만 있으므로: 오늘 접수분은 처음 본 시각, 지난 날짜는 그날 18시(한국 시각)."""
    try:
        d = datetime.strptime(rcept_dt, "%Y%m%d")
    except (TypeError, ValueError):
        return now
    if d.date() == now.astimezone(C.KST).date():
        return now
    return d.replace(hour=18, tzinfo=C.KST).astimezone(timezone.utc)


def dart_items(rows, code_map, cfg, now):
    """DART 목록 행 -> 기사 형식. 지도에 있는 회사의 고른 공시만, 같은 날 같은 공시는 한 번만."""
    include = re.compile(cfg.get("include", "$^"))
    exclude = re.compile(cfg.get("exclude", "$^"))
    out, seen = [], set()
    for r in rows:
        cid = code_map.get((r.get("stock_code") or "").strip())
        if not cid:
            continue
        name = re.sub(r"\s+", " ", r.get("report_nm") or "").strip()
        rno = (r.get("rcept_no") or "").strip()
        if not name or not rno or exclude.search(name):
            continue
        if r.get("_ty") != "B" and not include.search(name):   # 주요사항보고서(B)는 모두, 나머지는 고른 것만
            continue
        dedup = (cid, name, r.get("rcept_dt"))
        if rno in seen or dedup in seen:
            continue
        seen.update([rno, dedup])
        corp = (r.get("corp_name") or "").strip()
        out.append({
            "title": "%s · %s" % (corp, name) if corp else name,
            "link": DART_VIEW + rno,
            "published": dart_published(r.get("rcept_dt"), now),
            "source": DART_SOURCE, "source_url": DART_SITE,
            "companies": [cid], "kind": KIND_DISCLOSURE,
        })
    return out


def collect_dart(key, cfg, code_map, now, fetcher, log, sleep=0.3, day=None):
    """오늘(새벽에는 어제부터) 공시를 유형별로 받는다. day(YYYYMMDD)를 주면 그날만(시험용)."""
    kst = now.astimezone(C.KST)
    end = day or kst.strftime("%Y%m%d")
    bgn = day or ((kst - timedelta(days=1)).strftime("%Y%m%d") if kst.hour < 8 else end)
    rows, errors, calls = [], [], 0
    for ty, max_pages in (cfg.get("types") or {"B": 3, "I": 10}).items():
        page, total = 1, 1
        while page <= min(total, int(max_pages)):
            try:
                lst, total = parse_dart(fetcher(dart_url(key, ty, bgn, end, page)))
            except Exception as e:
                errors.append({"source": "dart", "type": ty, "page": page, "error": str(e)[:200]})
                log("  ! DART %s %d쪽 실패: %s" % (ty, page, e))
                break
            calls += 1
            for r in lst:
                r["_ty"] = ty
            rows.extend(lst)
            page += 1
            if sleep:
                time.sleep(sleep)
    items = dart_items(rows, code_map, cfg, now)
    log("DART      공시 %d건 중 %d건 (요청 %d번)" % (len(rows), len(items), calls))
    return items, errors


# ───────────────────────── 해외 기사 (GDELT)

class RateLimited(Exception):
    pass


def dart_fetch(url):
    return C.fetch(url, retries=1, timeout=10)


def gdelt_fetch(url):
    """GDELT 는 느리거나 막힐 때가 있어 한 번만, 짧게 기다린다 (시간 한도 안에서 다음 산업으로 넘어가게)."""
    return C.fetch(url, retries=0, timeout=15)


def gdelt_query(terms):
    """["AI capex", "Nvidia"] -> '("AI capex" OR Nvidia) sourcelang:english'"""
    parts = ['"%s"' % t if re.search(r"[\s\-&]", t) else t for t in terms]
    q = " OR ".join(parts)
    if len(parts) > 1:
        q = "(%s)" % q
    return q + " sourcelang:english"


def gdelt_url(terms, timespan="6h", maxrecords=75):
    return GDELT_DOC + "?" + urllib.parse.urlencode({
        "query": gdelt_query(terms), "mode": "artlist", "format": "json",
        "maxrecords": maxrecords, "timespan": timespan, "sort": "datedesc"})


def parse_gdelt(raw):
    text = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else str(raw).strip()
    if not text:
        return []                                   # 결과 없음
    if not text.startswith("{"):
        if "limit requests" in text.lower():
            raise RateLimited(text[:120])
        raise ValueError(text[:200])
    return json.loads(text, strict=False).get("articles", []) or []


def host_of(url):
    h = urllib.parse.urlparse(url or "").netloc.lower()
    return h[4:] if h.startswith("www.") else h


def allowed_name(host, domains):
    """허용 목록에 있는 사이트면 화면에 보일 이름, 아니면 None. 하위 도메인도 인정(edition.cnn.com)."""
    best = None
    for d, name in domains.items():
        if host == d or host.endswith("." + d):
            if best is None or len(d) > len(best[0]):
                best = (d, name)
    return best


def clean_title(title, source):
    t = re.sub(r"\s+", " ", title or "").strip()
    for sep in (" - ", " | ", " – ", " — "):
        if source and t.lower().endswith((sep + source).lower()):
            t = t[: -len(sep + source)].strip()
    return t


def gdelt_items(articles, chain, terms, domains, tagger, tiers, now, max_age_hours=36):
    out, seen = [], set()
    chain_cos = set(chain.get("companies", []))
    for a in articles:
        url = (a.get("url") or "").strip()
        if not url.startswith("http") or url in seen:
            continue
        hit = allowed_name(host_of(url), domains)
        if not hit:
            continue
        d, name = hit
        try:
            pub = datetime.strptime(a.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if now - pub > timedelta(hours=max_age_hours) or pub > now + timedelta(hours=1):
            continue
        title = clean_title(a.get("title", ""), name)
        if len(title) < 15:
            continue
        tags = tagger.tag(title)
        if not C.title_matches_chain(title, terms, tags, chain_cos):
            continue
        site = "https://" + d
        seen.add(url)
        out.append({"title": title, "link": url, "published": pub, "source": name, "source_url": site,
                    "tier": tiers(name, site), "companies": tags, "kind": KIND_OVERSEAS})
    out.sort(key=lambda e: e["published"])
    return out


def rotation(chain_ids, per_run, now):
    """매시간 다른 산업 묶음을 고른다. 35개 산업, 한 번에 10개면 약 3.5시간마다 한 바퀴."""
    if not chain_ids:
        return []
    n = min(per_run, len(chain_ids))
    start = (int(now.timestamp() // 3600) * n) % len(chain_ids)
    return [chain_ids[(start + i) % len(chain_ids)] for i in range(n)]


def collect_gdelt(chains, cfg, tagger, tiers, now, fetcher, log, sleep=5.5, clock=time.monotonic):
    queries = cfg.get("queries", {})
    domains = cfg.get("domains", {})
    by_id = {c["id"]: c for c in chains}
    order = [c["id"] for c in chains if c["id"] in queries]
    picked = rotation(order, int(cfg.get("per_run", 10)), now)
    budget = float(cfg.get("budget_seconds", 60))
    started = clock()
    results, errors, done = {}, [], []
    for i, cid in enumerate(picked):
        if i and clock() - started + sleep > budget:
            log("  GDELT 시간 한도: %d개 산업만 검색" % i)
            break
        if i and sleep:
            time.sleep(sleep)
        terms = queries[cid]
        url = gdelt_url(terms, cfg.get("timespan", "6h"), cfg.get("maxrecords", 75))
        arts = None
        for attempt in range(2):
            t0 = clock()
            try:
                arts = parse_gdelt(fetcher(url))
                break
            except RateLimited as e:
                if attempt == 0:          # 한 번만 쉬었다가 다시
                    if sleep:
                        time.sleep(sleep)
                    continue
                errors.append({"source": "gdelt", "chain": cid, "error": "속도 제한: " + str(e)[:100]})
            except Exception as e:
                errors.append({"source": "gdelt", "chain": cid, "error": str(e)[:200]})
                break
        if arts is None:
            log("  ! GDELT %s 실패 (%.1f초): %s" % (cid, clock() - t0, errors[-1]["error"][:120] if errors else ""))
            continue
        items = gdelt_items(arts, by_id[cid], terms, domains, tagger, tiers, now)
        results[cid] = items
        done.append(cid)
        log("GDELT     %-9s 기사 %3d건 중 %2d건 (%.1f초)" % (cid, len(arts), len(items), clock() - t0))
    return results, errors, done


# ───────────────────────── 저장소 병합

def merge_public(store_chains, chain_id, new_items, now, keep_days, max_per_chain):
    """공시는 묶지 않고 접수번호로만 거르고, 해외 기사는 개인판처럼 비슷한 제목을 한 묶음으로."""
    lst = store_chains.get(chain_id, [])
    disc = [it for it in lst if it.get("kind") == KIND_DISCLOSURE]
    news = [it for it in lst if it.get("kind") != KIND_DISCLOSURE]
    known = {it["id"] for it in disc}
    added = 0
    for n in new_items:
        if n.get("kind") != KIND_DISCLOSURE:
            continue
        nid = C.item_id(n["link"])
        if nid in known:
            continue
        n.setdefault("tier", 5)
        it = {"id": nid, "first_seen": C.iso(now), "companies": list(n["companies"]), "count": 1,
              "kind": KIND_DISCLOSURE, "license": LICENSE[KIND_DISCLOSURE], "articles": [C.article_of(n)]}
        C.refresh_cluster(it)
        disc.append(it)
        known.add(nid)
        added += 1
    tmp = {"x": news}
    added += C.merge(tmp, "x", [n for n in new_items if n.get("kind") != KIND_DISCLOSURE],
                     now, keep_days, max_per_chain)
    for it in tmp["x"]:
        it["kind"] = KIND_OVERSEAS
        it["license"] = LICENSE[KIND_OVERSEAS]
    cutoff = now - timedelta(days=keep_days)
    disc = [it for it in disc if C.parse_iso(it["published"]) >= cutoff]
    both = disc + tmp["x"]
    both.sort(key=lambda it: it["published"], reverse=True)
    store_chains[chain_id] = both[:max_per_chain]
    return added


# ───────────────────────── 실행

def run(chains, companies, filters, pcfg, now, fetcher=None, log=functools.partial(print, flush=True),
        dart_key=None, dart_sleep=0.3, gdelt_sleep=5.5, names=None, dart_day=None):
    """fetcher 를 주면(테스트) 두 자료 모두 그것으로 받고, 안 주면 자료마다 정한 시간 제한으로 받는다."""
    results = {c["id"]: [] for c in chains}
    errors, stats = [], {}
    tiers = C.Tiers(filters.get("_sources"))
    member = chains_of(chains)

    if dart_key:
        items, errs = collect_dart(dart_key, pcfg.get("dart", {}), kr_code_map(companies), now,
                                   fetcher or dart_fetch, log, dart_sleep, dart_day)
        errors += errs
        for n in items:
            n["tier"] = tiers(n["source"], n["source_url"])
            for cid in member.get(n["companies"][0], []):
                results[cid].append(dict(n))
        stats["dart"] = len(items)
    else:
        errors.append({"source": "dart", "error": "DART_API_KEY 가 없어 공시를 건너뜀"})
        log("  ! DART_API_KEY 없음: 공시 건너뜀")

    tagger = english_tagger(names if names is not None else english_names(),
                            pcfg.get("en_aliases", {}), set(pcfg.get("en_skip", [])))
    g, errs, done = {}, [], []
    if (pcfg.get("gdelt") or {}).get("enabled", True):
        g, errs, done = collect_gdelt(chains, pcfg.get("gdelt", {}), tagger, tiers, now,
                                      fetcher or gdelt_fetch, log, gdelt_sleep)
    else:
        log("GDELT     꺼짐 (config/public_sources.json 의 gdelt.enabled)")
    errors += errs
    for cid, items in g.items():
        results[cid].extend(items)
    stats["gdelt"] = sum(len(v) for v in g.values())
    stats["gdelt_chains"] = done
    for cid in results:
        results[cid].sort(key=lambda e: e["published"])
    return results, errors, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="저장하지 않고 결과만 출력")
    ap.add_argument("--gdelt-all", action="store_true", help="시험용: 돌아가며 하지 않고 모든 산업을 한 번에 검색")
    ap.add_argument("--dart-date", help="시험용: 이날(YYYYMMDD) 공시만 받기")
    args = ap.parse_args()

    chains, companies, filters = C.load_config()
    pcfg = load_public_config()
    if args.gdelt_all:
        g = pcfg.setdefault("gdelt", {})
        g["per_run"] = len(g.get("queries", {}))
        g["budget_seconds"] = 420
    now = datetime.now(timezone.utc)
    results, errors, stats = run(chains, companies, filters, pcfg, now,
                                 dart_key=os.environ.get("DART_API_KEY", "").strip() or None, dart_day=args.dart_date)

    store = C.load_json(OUT, {"chains": {}})
    C.retier(store["chains"], C.Tiers(filters.get("_sources")))
    added = 0
    for ch in chains:
        added += merge_public(store["chains"], ch["id"], results.get(ch["id"], []), now,
                              filters.get("keep_days", 7), filters.get("max_per_chain", 60))
    store["updated"] = C.iso(now)
    store["chain_titles"] = {c["id"]: c["title"] for c in chains}
    store["credits"] = CREDITS

    status = {"last_run": C.iso(now), "last_run_kst": now.astimezone(C.KST).strftime("%Y-%m-%d %H:%M"),
              "added": added, "stats": stats, "errors": errors}
    print("출시판 새 항목 %d건 (공시 %s, 해외 %s), 오류 %d개"
          % (added, stats.get("dart", "-"), stats.get("gdelt", "-"), len(errors)))

    if args.dry_run:
        for e in errors[:10]:
            print("  오류:", e)
        sample = {k: [(it.get("kind"), it["source"], it["title"]) for it in v[:4]]
                  for k, v in store["chains"].items() if v}
        print(json.dumps(sample, ensure_ascii=False, indent=1)[:6000])
        return 0
    C.DATA.mkdir(exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=1)
    with open(STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    return 0   # 출시판 수집 실패가 개인판 저장을 막지 않도록 항상 0


if __name__ == "__main__":
    sys.exit(main())
