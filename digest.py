"""2시간 팩트 요약 (개인판 초안)

구글 뉴스 RSS 로 모은 data/news.json 을 재료로, 산업·기업별로 '확인된 사실'만 짧게 정리한다.
요약은 사람이 아니라 Claude 가 쓴다. 이 파일은 Claude 앞뒤의 기계 작업만 맡는다.

  1) prep    : 지난 N시간(--since-last 면 지난 요약 뒤부터) 기사 묶음을 산업별로 골라 work/digest_input.json 에 쓴다 (Claude 가 읽을 재료)
               등급표에 없는 매체의 단독 기사는 DART 공시나 무게 있는 말이 있을 때만 살리고 "rescued" 로 표시한다
  2) (Claude): 재료의 기사를 열어 읽고, 사실만 골라 work/digest_draft.json 에 쓴다
  3) check   : 초안을 검사한다. 통과한 사실만 data/digest.json 에 싣는다 (--publish)

월간 요약 (--store month)
  2시간 요약은 48시간 뒤 사라진다. 한 달 동안 남길 섹터·기업별 주요 사실은 따로
  data/digest_month.json 에 둔다. 웹 검색으로 찾은 기사도 쓸 수 있어서 news.json 묶음과
  연결이 없어도 되지만, 대신 모든 출처에 근거 구절이 있어야 하고 사실마다 날짜(date)가 있어야 한다.

검사에서 떨어지는 것
  - 출처가 없거나, 출처 링크가 http(s) 가 아닌 사실
  - 문장에 나온 숫자가 근거(원문에서 옮겨 적은 짧은 구절)나 기사 제목에 없는 사실  → 지어낸 숫자 차단
  - 근거나 제목과 20자 넘게 똑같이 이어지는 문장                                  → 기사 문장 베끼기 차단
  - 모르는 산업 id, 모르는 종목 id
  - 2단계(tools/factcheck.py): 전망·계획·잠정·평가로 나온 숫자·사건을 끝난 사실처럼 씀, 전망의 주체가 없음,
    '파업 N일째'·'올해 N척째'가 지난 사실과 안 이어짐, 이미 실린 사실과 같음(update_of 없이),
    재보도 단서가 있는데 처음 공개된 날(event_date)이 없음, 원문 링크 없이 호재·악재 방향을 붙임
  - 3단계(tools/trust.py): 숫자는 같은데 단위(조·억·만)나 통화(원·달러…)가 근거와 다름
    (경영진 변경을 공식 원문 없이 언론 한 곳만 보도한 것은 떨어뜨리지 않고 weak='leader' 로 '근거 약함' 표시)
  - 저장 직전(gate): 모든 사실에 등급(tier)·상태(state)를 다시 붙이고 id·문장·출처·날짜·등급·상태가
    하나라도 빠지면 저장하지 않는다
근거(evidence)는 검사에만 쓰고 data/digest.json 에는 싣지 않는다.
실린 사실에 붙는 표시: dart(DART 공시로 확인) · basis(title=제목만 확인, expected=기대·관측 단계) ·
event_date(처음 공개된 날) · late(이미 공개된 일을 늦게 다룸) · update_of(이어 쓴 지난 사실 id).
basis·late 인 사실과 한 곳만 보도한 사실은 공급망으로 번지지 않는다 (config/spread_rules.json).

호재·악재 표시 (선택)
  사실마다 tone(산업 전체에 호재 up / 악재 down / 엇갈림 mixed), impact(이름이 나온 회사별 방향),
  why(그렇게 본 이유 한 줄)를 붙일 수 있다. 화면은 이것과 공급망 지도를 엮어 고객사·공급사·경쟁사로
  번지는 곳을 계산한다. 형식이 틀리면 그 사실은 떨어진다.
    impact: [{"co": 종목 id(그 사실의 companies 안), "dir": up|down|mixed,
              "sup": 공급사에 주는 영향 up|down, "cust": 고객사에 주는 영향, "peer": 경쟁사에 주는 영향}]

data/digest.json 은 구글 뉴스 재료로 만든 것이라 개인판 전용이다. 출시판 빌드에 들어가면 안 된다.

싣고 나면 (--publish)
  - 같은 id 의 사실이 다른 호재·악재 표시로 다시 실리면 data/corrections.json 에 남는다 (tools/fixes.py)
  - 재료(기사 제목)와 실린 사실·표시를 data/train/YYYY-MM.jsonl 에 한 줄씩 쌓는다 (근거 구절은 넣지 않는다)

  python digest.py prep  [--hours 2 | --since-last] [--per-chain 12] [--chains ai-chip,hbm]
  python digest.py check [--draft work/digest_draft.json] [--publish]
  python digest.py check --store month [--draft work/month_draft.json] [--publish]
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from kinds import KINDS, guess as kinds_guess  # noqa: E402
import factcheck  # noqa: E402  (2단계 검사: 재탕·전망을 사실처럼·누구 말인지·숫자 이어짐·원문 확인)
import trust  # noqa: E402  (3단계: 단위·통화, 경영진 변경 출처, 신뢰 등급·상태, 실린 사실 형식)
NEWS = os.path.join(ROOT, "data", "news.json")
CHAINS = os.path.join(ROOT, "config", "chains.json")
COMPANIES = os.path.join(ROOT, "config", "companies.json")
SOURCES = os.path.join(ROOT, "config", "sources.json")
DEALS = os.path.join(ROOT, "data", "deals.json")
WORK = os.path.join(ROOT, "work")
INPUT = os.path.join(WORK, "digest_input.json")
DRAFT = os.path.join(WORK, "digest_draft.json")
OUT = os.path.join(ROOT, "data", "digest.json")
MONTH_DRAFT = os.path.join(WORK, "month_draft.json")
MONTH_OUT = os.path.join(ROOT, "data", "digest_month.json")
TRAIN_DIR = os.path.join(ROOT, "data", "train")
MONTH_KEEP_DAYS = 120
MONTH_MAX_PER_CHAIN = 40

KEEP_HOURS = 48          # 화면에 남겨 두는 기간
MAX_PER_CHAIN = 8        # 산업별 최대 사실 수
TEXT_MIN, TEXT_MAX = 12, 140
EVIDENCE_MAX = 160       # 근거 구절 최대 길이 (기사를 통째로 옮겨 오지 못하게)
COPY_LIMIT = 20          # 이 글자 수 이상 똑같이 이어지면 베낀 것으로 본다
MAX_TIER = 4             # 5등급(출처 불분명) 단독 기사는 재료로 안 쓴다
DIRS = ("up", "down", "mixed")          # 호재 · 악재 · 엇갈림
SPREAD_DIRS = ("up", "down")            # 공급사·고객사·경쟁사로 번지는 방향
SPREAD_KEYS = ("sup", "cust", "peer")
WHY_MAX = 80             # 이유 한 줄 최대 길이
WHY_BANNED = ("매수", "매도", "추천")   # 이유는 사업에 주는 영향만 쓴다. 투자 권유로 읽힐 말은 안 쓴다


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def parse_ts(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── 1) 재료 고르기
# 기사가 하나뿐인 묶음은 1~4등급 언론사일 때만 쓴다. 등급표에 없는 매체(5등급)의 단독 기사라도
#   - 같은 회사의 DART 공시가 그 무렵(앞뒤 3일)에 있으면                       → rescued "dart"  (전문지만큼 앞에)
#   - 지도 회사 이름이 붙어 있고 제목에 수주·계약·인수 같은 무게 있는 말이 있으면 → rescued "weighty" (기타 일간만큼 앞에)
# 살린다. 블로그·번역·자동 시세 글(config/sources.json 의 no_rescue)과 5등급에 직접 적은 매체는 살리지 않는다.
WEIGHTY = re.compile(r"수주|공급\s*계약|계약\s*체결|단일판매|인수|합병|매각|증설|착공|준공|신규\s*공장|투자\s*확대|양산|"
                     r"승인|허가|품목허가|임상|기술\s*이전|라이선스|실적|영업이익|영업손실|매출|적자|흑자|가동\s*중단|파업|"
                     r"리콜|화재|사고|소송|제재|관세|IPO|상장|공모|유상증자|최대주주|파산|회생|감산|증산|단가|가격\s*인상|가격\s*인하")
RESCUE_TIER = {"dart": 3, "weighty": 4}
DART_DAYS = 3


def rescue_reason(c, block=(), deals=None):
    """5등급 단독 묶음을 살릴 까닭 ("dart" | "weighty" | "")"""
    src = re.sub(r"\s+", "", (c.get("source") or "")).lower()
    if src in block:
        return ""
    cos = c.get("companies") or []
    if not cos or len(cos) > 3:          # 회사가 여럿 붙은 묶음은 대개 시황·종목 모음 기사다
        return ""
    day = (c.get("published") or "")[:10]
    if deals and day:
        d0 = dt.date.fromisoformat(day)
        for co in cos:
            for d in deals.get(co, ()):
                if abs((dt.date.fromisoformat(d) - d0).days) <= DART_DAYS:
                    return "dart"
    return "weighty" if WEIGHTY.search(c.get("title") or "") else ""


def sources_block(sources):
    """살리지 않을 매체 이름 (no_rescue + 5등급에 직접 적은 곳)"""
    names = list((sources or {}).get("no_rescue") or []) + list((((sources or {}).get("tiers") or {}).get("5") or {}).get("names") or [])
    return {re.sub(r"\s+", "", n).lower() for n in names}


def deals_by_co(deals):
    out = {}
    for r in (deals or {}).get("rows") or []:
        if r.get("co") and r.get("date"):
            out.setdefault(r["co"], []).append(r["date"])
    return out


def since_last_hours(prev, now, lo=2, hi=24):
    """지난 요약 구간 끝부터 지금까지 몇 시간인지 (요약이 빠진 회차를 메우려고). lo~hi 시간 안으로."""
    try:
        last = parse_ts(prev["window"]["to"])
    except (TypeError, KeyError, ValueError):
        return lo
    h = (now - last).total_seconds() / 3600 + 0.25          # 15분 겹쳐서 경계의 기사를 놓치지 않는다
    return round(min(hi, max(lo, h)), 2)


def pick(news, hours=4, per_chain=8, only=None, now=None, block=(), deals=None):
    now = now or parse_ts(news["updated"])
    cut = now - dt.timedelta(hours=hours)
    out = {}
    for cid, items in news.get("chains", {}).items():
        if only and cid not in only:
            continue
        fresh, why = [], {}
        for c in items:
            if parse_ts(c["published"]) < cut:
                continue
            if (c.get("count") or 1) > 1 or (c.get("tier") or 5) <= MAX_TIER:
                fresh.append(c)
                continue
            r = rescue_reason(c, block, deals)
            if r:
                why[c["id"]] = r
                fresh.append(c)

        def rank_tier(c):
            return RESCUE_TIER.get(why.get(c["id"]), c.get("tier") or 5)
        fresh.sort(key=lambda c: (-(c.get("count") or 1), rank_tier(c), c["published"]))
        if not fresh:
            continue
        out[cid] = [dict({
            "cluster_id": c["id"],
            "published": c["published"],
            "count": c.get("count") or 1,
            "companies": c.get("companies") or [],
            "articles": [{"title": a.get("title"), "source": a.get("source"), "tier": a.get("tier"),
                          "link": a.get("link"), "published": a.get("published")}
                         for a in (c.get("articles") or [{"title": c["title"], "source": c.get("source"),
                                                          "tier": c.get("tier"), "link": c.get("link"),
                                                          "published": c["published"]}])],
        }, **({"rescued": why[c["id"]]} if c["id"] in why else {})) for c in fresh[:per_chain]]
    return {"window": {"from": iso(cut), "to": iso(now)}, "hours": hours, "chains": out}


# ── 3) 검사
NUM = re.compile(r"\d+(?:[.,]\d+)*")


def nums(s):
    return [n.replace(",", "") for n in NUM.findall(s or "")]


def longest_common(a, b):
    """두 문자열이 똑같이 이어지는 가장 긴 길이 (공백은 무시)."""
    a = re.sub(r"\s+", "", a or "")
    b = re.sub(r"\s+", "", b or "")
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def fact_id(chain, text):
    return hashlib.sha1((chain + "|" + text).encode("utf-8")).hexdigest()[:12]


DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_impact(f, companies=None):
    """사실 하나의 호재·악재 표시를 검사한다. (정리된 표시 dict, 오류 목록) 을 돌려준다.
    표시가 하나도 없으면 ({}, []) 이다. companies 를 주면 종목 id 도 확인한다."""
    errs, out = [], {}
    text = (f.get("text") or "")
    named = f.get("companies") or []
    tone = f.get("tone") or ""
    if tone:
        if tone in DIRS:
            out["tone"] = tone
        else:
            errs.append(f"tone 값이 이상함: {tone!r} (up·down·mixed)")
    raw = f.get("impact") or []
    if not isinstance(raw, list):
        errs.append("impact 는 목록이어야 함")
        raw = []
    rows, seen = [], set()
    for e in raw:
        if not isinstance(e, dict):
            errs.append("impact 항목이 이상함")
            continue
        co = e.get("co") or ""
        if co not in named:
            errs.append(f"impact 의 종목이 companies 에 없음: {co!r}")
            continue
        if companies is not None and co not in companies:
            errs.append(f"impact 의 모르는 종목 id: {co}")
            continue
        if co in seen:
            errs.append(f"impact 에 같은 종목이 두 번: {co}")
            continue
        seen.add(co)
        if e.get("dir") not in DIRS:
            errs.append(f"impact dir 값이 이상함 ({co}): {e.get('dir')!r}")
            continue
        row = {"co": co, "dir": e["dir"]}
        for k in SPREAD_KEYS:
            v = e.get(k) or ""
            if not v:
                continue
            if v not in SPREAD_DIRS:
                errs.append(f"impact {k} 값이 이상함 ({co}): {v!r} (up·down)")
                continue
            row[k] = v
        rows.append(row)
    if rows:
        out["impact"] = rows
    why = (f.get("why") or "").strip()
    if out and not why:
        errs.append("호재·악재 표시에 이유(why)가 없음")
    if why:
        if not out:
            errs.append("이유(why)만 있고 tone·impact 가 없음")
        if len(why) > WHY_MAX:
            errs.append(f"이유(why)가 {WHY_MAX}자를 넘음 ({len(why)}자)")
        have = set(nums(text))
        miss = [n for n in nums(why) if n not in have]
        if miss:
            errs.append("이유(why)에 사실 문장에 없는 숫자: " + ", ".join(miss))
        bad = [w for w in WHY_BANNED if w in why]
        if bad:
            errs.append("이유(why)에 쓰면 안 되는 말: " + ", ".join(bad))
        out["why"] = why
    return (out if not errs else {}), errs


def check(draft, news, chains, companies, monthly=False, ctx=None):
    """초안을 검사해 (통과한 사실 목록, 오류 목록) 을 돌려준다.
    monthly=True 이면 news.json 묶음 연결 대신 출처마다 근거 구절과 사실 날짜를 요구한다.
    ctx(tools/factcheck.context)를 주면 지난 사실·DART 장부와 맞춰 재탕·숫자 이어짐도 본다 (main 은 늘 준다)."""
    known_chain = {c["id"] for c in chains["chains"]}
    clusters = {}
    for cid, items in news.get("chains", {}).items():
        for c in items:
            clusters[c["id"]] = c
    ok, errors = [], []
    for chain, facts in (draft.get("chains") or {}).items():
        if chain not in known_chain:
            errors.append(f"{chain}: 모르는 산업 id")
            continue
        for i, f in enumerate(facts):
            where = f"{chain}[{i}]"
            if f.get("confirms"):                  # 이미 실린 단독 보도를 다른 언론이 확인: 새 사실 대신 출처만 더한다
                op, cerrs = confirm_op(f, chain, ctx)
                if cerrs:
                    errors.extend(f"{where} {m}" for m in cerrs)
                else:
                    ok.append(op)
                continue
            text = (f.get("text") or "").strip()
            errs = []
            if not (TEXT_MIN <= len(text) <= TEXT_MAX):
                errs.append(f"문장 길이 {len(text)}자 ({TEXT_MIN}~{TEXT_MAX}자)")
            srcs = f.get("sources") or []
            if not srcs:
                errs.append("출처 없음")
            for s in srcs:
                if not re.match(r"^https?://", s.get("url") or ""):
                    errs.append(f"출처 링크가 이상함: {s.get('url')!r}")
                if not (s.get("name") or "").strip():
                    errs.append("출처 이름 없음")
                if len(s.get("evidence") or "") > EVIDENCE_MAX:
                    errs.append(f"근거가 {EVIDENCE_MAX}자를 넘음 ({s.get('name')})")
            for co in f.get("companies") or []:
                if co not in companies:
                    errs.append(f"모르는 종목 id: {co}")
            linked = [clusters[x] for x in (f.get("cluster_ids") or []) if x in clusters]
            if monthly:
                if not DATE.match(f.get("date") or ""):
                    errs.append("날짜(date, YYYY-MM-DD) 없음")
                if any(len((s.get("evidence") or "").strip()) < 4 for s in srcs):
                    errs.append("근거 구절이 없는 출처가 있음")
            elif not linked:
                errs.append("news.json 의 기사 묶음과 연결 안 됨 (cluster_ids)")
            # 근거 = 원문에서 옮겨 적은 구절 + 연결된 기사 제목들
            titles = [a.get("title") or "" for c in linked for a in (c.get("articles") or [{"title": c.get("title")}])]
            evid = [s.get("evidence") or "" for s in srcs]
            pool = " ".join(evid + titles)
            have = set(nums(pool))
            missing = [n for n in nums(text) if n not in have]
            if missing:
                errs.append("근거에 없는 숫자: " + ", ".join(missing))
            for e in evid + titles:
                if longest_common(text, e) >= COPY_LIMIT:
                    errs.append(f"원문과 {COPY_LIMIT}자 넘게 같음: {e[:40]}…")
                    break
            marks, mark_errs = clean_impact(f, companies)
            errs.extend(mark_errs)
            fc_errs, fc_add = factcheck.check_fact(f, fact_id(chain, text), evid + titles, draft.get("window"), ctx)
            errs.extend(fc_errs)
            errs.extend(trust.unit_errors(text, evid + titles))
            if f.get("kind") and f["kind"] not in KINDS:
                errs.append(f"kind 는 {', '.join(KINDS)} 중 하나: {f['kind']!r}")
            if errs:
                errors.extend(f"{where} {m}" for m in errs)
                continue
            # '확인됨'은 이 사실의 출처로 직접 적은 언론이 둘 이상일 때만. 묶음에 있던 다른 기사는 세지 않는다
            names = {(s.get("name") or "").strip() for s in srcs}
            names.discard("")
            row = {
                "chain": chain,
                "id": fact_id(chain, text),
                "text": text,
                "companies": f.get("companies") or [],
                "status": "confirmed" if len(names) >= 2 else "single",
                "outlets": len(names),
                "sources": [{"name": s["name"].strip(), "url": s["url"]} for s in srcs],
            }
            if f.get("date"):
                row["date"] = f["date"]
            row["kind"] = f.get("kind") if f.get("kind") in KINDS else kinds_guess(text)   # 무엇에 관한 사실인가 (tools/kinds.py)
            if not row["kind"]:
                del row["kind"]
            row.update(marks)
            row.update(fc_add)            # dart · basis(title/expected) · event_date · late · update_of (화면과 번짐 계산이 쓴다)
            row.update(trust.annotate(row))   # tier(1 공식·2 시세·통계·3 보도) · state(denied·forecast·official·reported·single)
            ok.append(row)
    return ok, errors


def confirm_op(f, chain, ctx):
    """{"confirms": 지난 사실 id, "sources": [새 언론 출처(근거 구절 포함)]} 검사 → (작업, 오류)"""
    errs = []
    tid = f.get("confirms")
    srcs = f.get("sources") or []
    hist = {h.get("id"): h for h in ((ctx or {}).get("history") or [])}
    if ctx is not None and tid not in hist:
        errs.append(f"confirms 의 사실을 찾을 수 없음: {tid}")
    if not srcs:
        errs.append("confirms 에 새 출처가 없음")
    for s in srcs:
        if not re.match(r"^https?://", s.get("url") or "") or factcheck.GOOGLE.match(s.get("url") or ""):
            errs.append("confirms 의 출처는 언론사 원문 링크여야 함 (구글 뉴스 링크 안 됨)")
        if len((s.get("evidence") or "").strip()) < 4:
            errs.append("confirms 의 출처마다 같은 일을 다룬 근거 구절이 있어야 함")
        if not (s.get("name") or "").strip():
            errs.append("출처 이름 없음")
    return {"_confirm": tid, "chain": chain, "sources": [{"name": s.get("name", "").strip(), "url": s.get("url")} for s in srcs]}, errs


def apply_confirms(chains, ops, now):
    """confirms 작업을 실린 사실에 적용: 출처를 더하고, 언론이 둘 이상이면 confirmed 로 올린다"""
    by = {}
    for op in ops:
        by.setdefault(op["_confirm"], []).extend(op["sources"])
    n = 0
    for ch, rows in (chains or {}).items():
        for r in rows:
            add = by.get(r.get("id"))
            if not add:
                continue
            have = {s["name"] for s in r.get("sources") or []}
            r["sources"] = (r.get("sources") or []) + [s for s in add if s["name"] not in have]
            names = {s["name"] for s in r["sources"] if s.get("name")}
            r["outlets"] = len(names)
            if len(names) >= 2 and r.get("status") != "confirmed":
                r["status"] = "confirmed"
                r["confirmed_at"] = iso(now)
            n += 1
    return n


def publish(ok, window, prev=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    keep_from = now - dt.timedelta(hours=KEEP_HOURS)
    chains = {}
    for chain, facts in ((prev or {}).get("chains") or {}).items():
        chains[chain] = [dict(f) for f in facts if parse_ts(f.get("published_at") or f["window_to"]) >= keep_from]
    apply_confirms(chains, [f for f in ok if f.get("_confirm")], now)
    ok = [f for f in ok if not f.get("_confirm")]
    fresh = {}
    for f in ok:                                   # 초안에 적은 순서(중요한 것 먼저)를 지킨다
        row = {k: v for k, v in f.items() if k != "chain"}
        row["window_from"], row["window_to"] = window["from"], window["to"]
        row["published_at"] = iso(now)             # 화면 '새 사실'·알림은 올린 시각 기준 (수집 구간이 오래돼도 올리자마자 뜬다)
        fresh.setdefault(f["chain"], []).append(row)
    for chain, rows in fresh.items():
        new_ids = {r["id"] for r in rows}
        chains[chain] = rows + [x for x in chains.get(chain, []) if x["id"] not in new_ids]
    for chain in list(chains):
        chains[chain] = sorted(chains[chain], key=lambda x: x.get("published_at") or x["window_to"], reverse=True)[:MAX_PER_CHAIN]
        if not chains[chain]:
            del chains[chain]
    return {
        "updated": iso(now),
        "window": window,
        "note": "구글 뉴스로 모은 기사를 Claude 가 읽고 사실만 골라 다시 쓴 요약. 개인판 전용.",
        "chains": chains,
    }


def publish_month(ok, prev=None, now=None):
    """월간 요약: 날짜 기준으로 MONTH_KEEP_DAYS 일 남기고, 산업별 최신 MONTH_MAX_PER_CHAIN 개."""
    now = now or dt.datetime.now(dt.timezone.utc)
    keep_from = (now - dt.timedelta(days=MONTH_KEEP_DAYS)).strftime("%Y-%m-%d")
    chains = {}
    for chain, facts in ((prev or {}).get("chains") or {}).items():
        chains[chain] = [dict(f) for f in facts if f.get("date", "") >= keep_from]
    apply_confirms(chains, [f for f in ok if f.get("_confirm")], now)
    ok = [f for f in ok if not f.get("_confirm")]
    fresh = {}
    for f in ok:
        row = {k: v for k, v in f.items() if k != "chain"}
        fresh.setdefault(f["chain"], []).append(row)
    for chain, rows in fresh.items():
        new_ids = {r["id"] for r in rows}
        chains[chain] = rows + [x for x in chains.get(chain, []) if x["id"] not in new_ids]
    for chain in list(chains):
        # 날짜 최신순. 같은 날짜 안에서는 초안에 적은 순서(중요한 것 먼저)를 지킨다
        chains[chain] = sorted(chains[chain], key=lambda x: x.get("date", ""), reverse=True)[:MONTH_MAX_PER_CHAIN]
        if not chains[chain]:
            del chains[chain]
    return {
        "updated": iso(now),
        "keep_days": MONTH_KEEP_DAYS,
        "note": "섹터·기업별 주요 사실. 기사를 Claude 가 읽고 사실만 골라 다시 쓴 요약. 개인판 전용.",
        "chains": chains,
    }


# ── 학습 기록: 재료(기사 제목) → 실린 사실·표시 한 줄씩. data/train/YYYY-MM.jsonl 에 쌓는다.
# 나중에 표시 정확도를 재고(정정 기록·공시와 맞춰 보기), 요약 규칙을 고칠 때 쓴다. 근거 구절(evidence)은 넣지 않는다.
def train_rows(draft, ok, news, store, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    clusters = {c["id"]: c for items in (news or {}).get("chains", {}).values() for c in items}
    want = {f["id"]: f for f in ok if f.get("id")}
    rows = []
    for chain, facts in (draft.get("chains") or {}).items():
        for d in facts:
            fid = fact_id(chain, (d.get("text") or "").strip())
            f = want.pop(fid, None)
            if not f:
                continue
            inp = []
            for cid in d.get("cluster_ids") or []:
                c = clusters.get(cid)
                if not c:
                    continue
                for a in (c.get("articles") or [{"title": c.get("title"), "source": c.get("source"), "tier": c.get("tier")}])[:4]:
                    inp.append({"title": a.get("title"), "source": a.get("source"), "tier": a.get("tier")})
            out = {k: f[k] for k in ("text", "date", "companies", "tone", "impact", "why", "status", "outlets") if f.get(k) not in (None, "", [])}
            out["sources"] = [x["name"] for x in f.get("sources") or []]
            rows.append({"at": iso(now), "store": store, "id": fid, "chain": chain, "input": inp, "fact": out})
    return rows


def refresh_radar():
    """한 다리 알림 재료(data/radar.json)와 회사별 정리본(data/kb)을 새 요약에 맞춰 다시 만든다. 실패해도 요약 저장에는 영향 없음."""
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import radar
        radar.main([])
        import kb
        kb.main([])
    except Exception as e:  # noqa: BLE001
        print("한 다리 알림 재료 만들기 실패:", e)


def train_log(rows, now=None, folder=TRAIN_DIR):
    if not rows:
        return 0
    now = now or dt.datetime.now(dt.timezone.utc)
    path = os.path.join(folder, now.astimezone(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m") + ".jsonl")
    os.makedirs(folder, exist_ok=True)
    seen = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    seen.add(json.loads(line)["id"])
                except (ValueError, KeyError):
                    pass
    new = [r for r in rows if r["id"] not in seen]
    with open(path, "a", encoding="utf-8") as fh:
        for r in new:
            fh.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    return len(new)


def note_changes(prev, new, store):
    """같은 사실을 다른 호재·악재 표시로 다시 실으면 정정 기록(data/corrections.json)에 남긴다."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import fixes  # noqa: E402  (tools/fixes.py 가 digest 를 읽으므로 여기서 부른다)
    return fixes.append(fixes.mark_changes(prev, new, "다시 실으면서 표시를 바꿈", "digest " + store))


def gate(new, monthly=False):
    """저장 직전 마지막 문: 모든 사실(지난 것 포함)에 등급·상태를 다시 붙이고, 형식이 하나라도 빠지면 저장하지 않는다."""
    trust.stamp(new)
    bad = trust.store_errors(new, monthly)
    for e in bad[:30]:
        print("✗ 발행 차단:", e)
    if bad:
        print(f"✗ 형식 오류 {len(bad)}건 — 저장하지 않음 (지난 저장본 그대로)")
    return not bad


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prep")
    p.add_argument("--hours", type=float, default=2)
    p.add_argument("--since-last", action="store_true", help="지난 요약 구간 끝부터 지금까지 (2~24시간)")
    p.add_argument("--per-chain", type=int, default=12)
    p.add_argument("--chains", default="")
    c = sub.add_parser("check")
    c.add_argument("--draft", default=None)
    c.add_argument("--store", choices=["recent", "month"], default="recent")
    c.add_argument("--publish", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "prep":
        only = {x for x in a.chains.split(",") if x} or None
        news = load(NEWS)
        hours = a.hours
        if a.since_last:
            hours = since_last_hours(load(OUT) if os.path.exists(OUT) else None, parse_ts(news["updated"]))
        src = load(SOURCES) if os.path.exists(SOURCES) else {}
        deals = deals_by_co(load(DEALS)) if os.path.exists(DEALS) else {}
        res = pick(news, hours, a.per_chain, only, block=sources_block(src), deals=deals)
        save(INPUT, res)
        n = sum(len(v) for v in res["chains"].values())
        r = sum(1 for v in res["chains"].values() for c in v if c.get("rescued"))
        print(f"재료: 최근 {hours}시간, {len(res['chains'])}개 산업, 기사 묶음 {n}개 (등급 없는 단독 기사 살림 {r}) → {os.path.relpath(INPUT, ROOT)}")
        return 0

    monthly = a.store == "month"
    draft = load(a.draft or (MONTH_DRAFT if monthly else DRAFT))
    ok, errors = check(draft, load(NEWS), load(CHAINS), load(COMPANIES), monthly=monthly, ctx=factcheck.context(ROOT))
    for e in errors:
        print("✗", e)
    print(f"통과 {len(ok)}개, 탈락 {len({e.split(' ')[0] for e in errors})}개")
    if a.publish and monthly:
        prev = load(MONTH_OUT) if os.path.exists(MONTH_OUT) else None
        new = publish_month(ok, prev)
        if not gate(new, monthly=True):
            return 3
        save(MONTH_OUT, new)
        print(f"저장 → {os.path.relpath(MONTH_OUT, ROOT)}")
        n = note_changes(prev, new, "month")
        t = train_log(train_rows(draft, ok, load(NEWS) if os.path.exists(NEWS) else {}, "month"))
        print(f"정정 기록 {n}건 · 학습 기록 {t}줄")
        return 0
    if a.publish:
        window = draft.get("window") or {}
        if not window.get("from") or not window.get("to"):
            print("✗ 초안에 window(from/to) 가 없음")
            return 2
        prev = load(OUT) if os.path.exists(OUT) else None
        new = publish(ok, window, prev)
        if not gate(new):
            return 3
        save(OUT, new)
        print(f"저장 → {os.path.relpath(OUT, ROOT)}")
        n = note_changes(prev, new, "recent")
        t = train_log(train_rows(draft, ok, load(NEWS), "recent"))
        print(f"정정 기록 {n}건 · 학습 기록 {t}줄")
        refresh_radar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
