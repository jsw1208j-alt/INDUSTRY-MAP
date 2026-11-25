"""사건 도서관 → data/events/ (v2.html #lib 화면, #ev=사건)

세 단계를 한 번에 돈다.

1) 영구 장부 (data/events/archive/YYYY-MM.json)
   팩트 요약(digest·digest_month)과 DART 공시(수주 3년치 contracts_old, contracts, deals, holdings)를
   한 줄씩 '기록'으로 옮겨 적는다. 원래 파일들은 오래된 것을 지우지만(30~120일) 이 장부는 지우지 않는다.
   같은 기록이 다시 오면 새 값으로 바꾼다(부인·확인 상태가 바뀔 수 있다). 기록마다 출처 꼬리표(src)를 단다:
     news:google_rss  팩트 요약 (Google 뉴스 RSS 로 찾은 기사를 요약한 것 — 공개판 전환 때 걷어낼 대상)
     dart             DART 공시
   기사 본문은 저장하지 않는다. 우리가 쓴 한두 줄 요약과 원문 링크만.

2) 사건 묶기 (data/events/lib/YYYY-MM.json, data/events/index.json)
   같은 사건의 기록을 하나로 묶는다(합집합 찾기). 묶는 규칙 — 넓게 묶지 않는다:
     ① 팩트의 update_of (요약할 때 '같은 사건의 후속'이라고 적은 것)
     ② 팩트에 dart_rcp 가 있으면 그 공시와
     ③ 보도 ↔ 공시: 같은 회사, 같은 갈래(수주끼리·투자끼리…), 공시일 기준 −3일 ~ +7일, 그리고
        금액이 거의 같고(보도 금액이 공시 금액의 ±3%) 날짜가 3일 안이거나, 계약 상대의 고유한 이름이 보도에 나오고 금액도 ±15% 안일 때.
        '아프리카 소재 선사'처럼 이름을 숨긴 상대는 고유한 이름으로 치지 않는다.
        공시 하나에는 가장 잘 맞는 보도 하나만 붙인다(한 보도가 여러 공시를 빨아들여 큰 덩어리가 되지 않게).
     ④ 보도 ↔ 보도: 첫 회사가 같고, 같은 갈래, 5일 안, 문장이 많이 겹칠 때(글자 두 개씩 묶은 조각 겹침 0.3 이상).
        시장·가격(market)·전망(view) 사실은 날마다 새로 생기는 것이라 묶지 않는다.
   2026-11-25 첫 판(±15%·상대 이름 앞 여섯 글자)은 사람이 31쌍을 보고 11쌍이 틀렸다(정밀도 65%) → 위처럼 좁혔다.
     ⑤ 공시 ↔ 공시: 같은 회사·같은 종류·같은 금액·같은 품목(또는 같은 상대)이 60일 안에 다시 나오면 정정 공시로 보고 묶는다.
   단계: 보도 → 해명·부인 → 공시 확인. 이슈(data/issues.json)에 든 팩트면 이슈를 붙인다.
   정확도: tools/event_lib.py --audit 가 묶음 표본을 뽑아 data/events/audit.json 에 남긴다(사람이 맞다·틀리다 표시).
   update_of 로 이어진 짝(사람이 같은 사건이라고 적은 것)을 ③·④ 규칙만으로 다시 찾는 비율(재현율)도 잰다.

3) 닮은 과거 + 그 뒤 기록
   사건마다 같은 갈래의 더 이른 사건 중 닮은 것 3개: 같은 회사(+3) · 같은 산업(+2) · 같은 크기(매출 대비, +1) · 거래로 이어진 회사(+1).
   2점 이상만, 점수 높은 순 → 날짜 가까운 순. (첫 판은 거래로 이어진 회사에 +2를 줘서 현대모비스 수주에 납품사들의 수주가 '닮은 과거'로 붙었다)
   그 뒤 기록: 사건 다음 거래일 종가 → 5·20거래일 뒤, 첫 회사의 비교 지수 대비 등락. 신호가 아니라 '그 뒤 어떻게 됐나' 기록이다.
   (지금 공급망 지도로 과거 사건의 '거래로 이어진 회사'를 찾는다 — 그 관계가 그때 공개됐는지는 아직 따지지 않는다. 화면에 적는다)

  python tools/event_lib.py            # 장부 갱신 + 묶기 + 닮은 과거 + 그 뒤 기록
  python tools/event_lib.py --no-prices  # 주가 없이 (뉴스 수집 때 2시간마다 — 요약 파일에서 내려가기 전에 장부에 옮겨 적는 게 목적)
  python tools/event_lib.py --audit    # 묶음 정확도 표본 (data/events/audit.json)
"""
import datetime as dt
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prices as PR  # noqa: E402

OUT = ROOT / "data" / "events"

# 사건 갈래: 팩트 kind 는 그대로, DART 공시 종류는 아래로
KIND_TEXT = {
    "order": "수주·계약", "cancel": "계약 해지", "invest": "투자·증설", "earn": "실적", "product": "제품·기술",
    "market": "시장·가격", "policy": "규제·정책", "legal": "소송·제재", "accident": "사고·화재", "labor": "노사",
    "people": "인사", "fund": "자금 조달", "return": "주주 환원", "deal": "지분·인수합병", "own": "지분 변동",
    "partner": "제휴", "view": "전망·분석", "other": "기타",
}
DART_KIND = {
    "수주": "order", "수주 해지": "cancel", "시설투자": "invest", "지분 투자": "deal",
    "유상증자": "fund", "전환사채": "fund", "무상증자": "fund", "사채 조기 매입": "fund",
    "자사주 소각": "return", "자사주 결과": "return", "자사주 처분": "return", "자사주 신탁": "return",
    "자사주 매입": "return", "자사주 신탁 해지": "return", "배당": "return",
    "최대주주 지분": "own", "주식 담보": "own", "임원·주요주주 매매": "own",
}
FAMILY = {"order": "order", "cancel": "order", "deal": "deal", "own": "deal"}   # 보도↔공시 짝을 볼 때 같은 갈래로 치는 것
STAGE_TEXT = {"reported": "보도", "denied": "해명·부인", "filed": "공시 확인", "confirmed": "여러 곳 확인"}
EST_DAYS = (-3, 7)
NEWS_DAYS = 5
SIM = 0.30
X_DAYS = (5, 20)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def won(v):
    if v is None:
        return ""
    v = float(v)
    if v >= 1e12:
        return "%.1f조원" % (v / 1e12)
    if v >= 1e8:
        return "%s억원" % format(round(v / 1e8), ",")
    return "%s원" % format(round(v), ",")


# ───────────────────────── 1) 영구 장부

def from_fact(f, chain):
    st = "denied" if f.get("state") == "denied" else ("confirmed" if f.get("status") == "confirmed" else "reported")
    rec = {"id": "f:" + f["id"], "d": f.get("event_date") or f.get("date"), "pub": f.get("date"), "src": "news:google_rss",
           "k": f.get("kind") if f.get("kind") in KIND_TEXT else "other", "t": f.get("text") or "",
           "co": list(f.get("companies") or []), "ch": [chain] if chain else [], "st": st,
           "links": [{"n": s.get("name"), "u": s.get("url")} for s in (f.get("sources") or [])[:4] if s.get("url")],
           "n_out": f.get("outlets")}
    for k_src, k in (("tone", "tone"), ("update_of", "upd"), ("dart_rcp", "rcp"), ("why", "why"), ("tier", "tier"),
                     ("impact", "imp"), ("state", "state")):          # 연쇄 계산 재료(impact)도 남긴다 — 요약 파일에서 내려간 뒤에도 연쇄 카드를 다시 만들 수 있게
        if f.get(k_src):
            rec[k] = f[k_src]
    return rec


def from_dart(rcp, r, names):
    k = DART_KIND.get(r.get("kind"), "other")
    x = r.get("x") or {}
    amt = r.get("amt", x.get("amt"))
    ratio = r.get("ratio", x.get("ratio"))
    party = r.get("party", x.get("party"))
    what = r.get("what", x.get("what"))
    nm = (names.get(r.get("co")) or {}).get("name") or r.get("co")
    bits = [nm, r.get("kind") or r.get("title") or "공시"]
    if what:
        bits.append("· " + str(what)[:40])
    if party and len(str(party)) < 40:
        bits.append("· 상대 " + str(party))
    if amt:
        bits.append("· " + won(amt) + (" (매출의 %.1f%%)" % ratio if ratio else ""))
    rec = {"id": "d:" + rcp, "d": r.get("date"), "pub": r.get("date"), "src": "dart", "k": k, "t": " ".join(bits),
           "co": [r["co"]] if r.get("co") else [], "ch": [], "st": "filed",
           "links": [{"n": "DART", "u": r.get("url") or "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + rcp}], "rcp": rcp}
    if amt:
        rec["amt"] = amt
    if ratio is not None:
        rec["ratio"] = ratio
    if party:
        rec["party"] = str(party)[:60]
    if r.get("fix"):
        rec["fix"] = 1
    return rec


def gather(root=ROOT):
    """지금 원본 파일들에 있는 기록 전부 (id → 기록)"""
    root = Path(root)
    names = load(root / "config" / "companies.json", {}) or {}
    out = {}
    for path in ("data/digest_month.json", "data/digest.json"):            # digest.json 이 나중 → 최신 상태가 이긴다
        d = load(root / path, {}) or {}
        for chain, facts in (d.get("chains") or {}).items():
            for f in facts if isinstance(facts, list) else []:
                if f.get("id") and (f.get("date") or f.get("event_date")):
                    out["f:" + f["id"]] = from_fact(f, chain)
    rows = {}
    rows.update((load(root / "data" / "contracts_old.json", {}) or {}).get("rows") or {})
    rows.update((load(root / "data" / "contracts.json", {}) or {}).get("rows") or {})
    for path in ("data/deals.json", "data/holdings.json"):
        for r in (load(root / path, {}) or {}).get("rows") or []:
            if r.get("id"):
                rows[r["id"]] = dict(r)
    for rcp, r in rows.items():
        if r.get("date") and r.get("co"):
            out["d:" + rcp] = from_dart(rcp, r, names)
    return out


def archive(root=ROOT, today=None):
    """장부에 더한다. 지우지 않는다. 돌려주는 값: 장부 전체 (id → 기록)"""
    root = Path(root)
    adir = root / "data" / "events" / "archive"
    book = {}
    for p in sorted(adir.glob("*.json")):
        for r in (load(p, {}) or {}).get("items") or []:
            book[r["id"]] = r
    now = (today or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d")
    added = changed = 0
    for rid, r in gather(root).items():
        old = book.get(rid)
        if old is None:
            r["seen"] = now
            book[rid] = r
            added += 1
        else:
            keep = {k: old[k] for k in ("seen",) if k in old}
            new = dict(r, **keep)
            if {k: v for k, v in new.items() if k != "seen"} != {k: v for k, v in old.items() if k != "seen"}:
                changed += 1
            book[rid] = new
    by_m = {}
    for r in book.values():
        by_m.setdefault((r.get("d") or "0000-00")[:7], []).append(r)
    for m, items in by_m.items():
        items.sort(key=lambda r: (r.get("d") or "", r["id"]))
        save(adir / (m + ".json"), {"month": m, "items": items})
    return book, added, changed


# ───────────────────────── 2) 사건 묶기

class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b, why, log=None):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)
            if log is not None:
                log.append((a, b, why))


def bigrams(t):
    t = re.sub(r"[\s\d.,·()\[\]'\"“”‘’%~\-]+", "", t or "")
    return {t[i:i + 2] for i in range(len(t) - 1)}


def overlap(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


AMT_RX = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(조|억)\s*(\d[\d,]*)?\s*(억)?\s*원")


def amounts(text):
    """문장 속 원화 금액들 (원 단위)"""
    out = []
    for m in AMT_RX.finditer(text or ""):
        v = float(m.group(1).replace(",", ""))
        if m.group(2) == "조":
            v = v * 1e12 + (float(m.group(3).replace(",", "")) * 1e8 if m.group(3) else 0)
        else:
            v = v * 1e8
        out.append(v)
    return out


def days(a, b):
    try:
        return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return 9999


def fam(k):
    return FAMILY.get(k, k)


VAGUE_PARTY = re.compile(r"소재|선사|업체|고객|기업|회사|미확인|비공개|영업비밀|^-$|^\s*$")


def party_names(party):
    """계약 상대에서 보도에 나올 만한 고유한 이름들 (괄호 속 영문 이름 포함). 이름을 숨긴 상대면 빈 목록"""
    party = (party or "").strip()
    if VAGUE_PARTY.search(party):
        return []
    out = []
    for x in re.split(r"[()（）]", party):
        x = re.sub(r"\b(Co\.?,?\s*Ltd\.?|Limited|Corporation|Corp\.?|Inc\.?|LLC|주식회사|\(주\))", "", x).strip(" ,.")
        if len(x) >= 2:
            out.append(x[:12])
    return out


def match_score(n, d):
    """보도 n 과 공시 d 가 같은 사건이면 점수(클수록 확실), 아니면 0 (규칙 ③)"""
    if not n.get("co") or d["co"][0] not in n["co"] or fam(n["k"]) != fam(d["k"]):
        return 0
    gap = days(d["d"], n.get("d"))
    if not (EST_DAYS[0] <= gap <= EST_DAYS[1]):
        return 0
    text = n.get("t") or ""
    best = None
    if d.get("amt"):
        for v in amounts(text):
            r = abs(v - d["amt"]) / d["amt"]
            best = r if best is None else min(best, r)
    named = any(p in text for p in party_names(d.get("party")))
    if best is not None and best <= 0.03 and (named or abs(gap) <= 3):     # 금액만 맞으면 3일 안 (우연히 비슷한 금액 막기)
        return 3 - best - abs(gap) * 0.01 + (0.5 if named else 0)
    if named and (best is None or best <= 0.15):
        return 1.5 - abs(gap) * 0.01
    return 0


def link_news_dart(n, d):
    return match_score(n, d) > 0


NO_NEWS_MERGE = {"market", "view", "other"}


def link_news_news(a, b, grams):
    if not a.get("co") or not b.get("co") or a["co"][0] != b["co"][0] or a["k"] != b["k"] or a["k"] in NO_NEWS_MERGE:
        return False
    if abs(days(a["d"], b["d"])) > NEWS_DAYS:
        return False
    return overlap(grams[a["id"]], grams[b["id"]]) >= SIM


def group(book, use_explicit=True, log=None):
    """기록 → 묶음 (대표 id → [기록 id]) """
    uf = UF()
    recs = sorted(book.values(), key=lambda r: (r.get("d") or "", r["id"]))
    for r in recs:
        uf.find(r["id"])
    if use_explicit:
        for r in recs:
            if r["id"].startswith("f:") and r.get("upd") and ("f:" + r["upd"]) in book:
                uf.union(r["id"], "f:" + r["upd"], "update_of", log)
            if r["id"].startswith("f:") and r.get("rcp") and ("d:" + str(r["rcp"])) in book:
                uf.union(r["id"], "d:" + str(r["rcp"]), "dart_rcp", log)
    news = [r for r in recs if r["id"].startswith("f:")]
    dart_by_co = {}
    for r in recs:
        if r["id"].startswith("d:") and r.get("co"):
            dart_by_co.setdefault(r["co"][0], []).append(r)
    for c, ds in dart_by_co.items():
        cand_news = [n for n in news if c in (n.get("co") or [])]
        for d in ds:
            sc = [(match_score(n, d), n["id"]) for n in cand_news]
            sc = [x for x in sc if x[0] > 0]
            if sc:
                uf.union(max(sc)[1], d["id"], "news_dart", log)       # 공시 하나에 가장 잘 맞는 보도 하나
    for c, ds in dart_by_co.items():                                   # ⑤ 정정 공시
        ds = sorted(ds, key=lambda r: r.get("d") or "")
        for i, a in enumerate(ds):
            for b in ds[i + 1:]:
                if days(a["d"], b["d"]) > 60:
                    break
                if a["k"] == b["k"] and a.get("amt") and a.get("amt") == b.get("amt") and \
                        (a.get("t", "").split("·")[1:2] == b.get("t", "").split("·")[1:2] or (a.get("party") and a.get("party") == b.get("party"))):
                    uf.union(a["id"], b["id"], "dart_fix", log)
    grams = {r["id"]: bigrams(r.get("t")) for r in news}
    by_co = {}
    for r in news:
        if r.get("co"):
            by_co.setdefault(r["co"][0], []).append(r)
    for lst in by_co.values():
        for i, a in enumerate(lst):
            for b in lst[i + 1:]:
                if days(a["d"], b["d"]) > NEWS_DAYS:
                    break
                if link_news_news(a, b, grams):
                    uf.union(a["id"], b["id"], "news_news", log)
    groups = {}
    for r in recs:
        groups.setdefault(uf.find(r["id"]), []).append(r["id"])
    return groups


def stage_of(rs):
    if any(r["src"] == "dart" for r in rs):
        return "filed"
    if any(r.get("st") == "denied" for r in rs):
        return "denied"
    if any(r.get("st") == "confirmed" for r in rs):
        return "confirmed"
    return "reported"


def build_events(book, groups, issues, chains_of):
    fact_issue = {}
    items = issues.items() if isinstance(issues, dict) else [(it.get("id"), it) for it in issues or []]
    for iid, it in items:
        for fid in it.get("facts") or []:
            fact_issue["f:" + fid] = iid
    ev = {}
    for gid, ids in groups.items():
        rs = sorted((book[i] for i in ids), key=lambda r: (r.get("d") or "", r["id"]))
        # 대표 문장: 공시가 있으면 공시, 아니면 가장 최근 보도
        news = [r for r in rs if r["src"] != "dart"]
        title = (news[-1]["t"] if news else rs[0]["t"])
        cos = []
        for r in rs:
            for c in r.get("co") or []:
                if c not in cos:
                    cos.append(c)
        chs = []
        for r in rs:
            for c in (r.get("ch") or []) or chains_of.get((r.get("co") or [None])[0], [])[:2]:
                if c and c not in chs:
                    chs.append(c)
        kinds = [r["k"] for r in rs]
        k = max(set(kinds), key=lambda x: (kinds.count(x), x != "other"))
        e = {"id": "e" + rs[0]["id"].replace(":", "_"), "d": rs[0].get("d"), "d2": rs[-1].get("d"), "k": k,
             "title": title, "co": cos[:8], "ch": chs[:3], "stage": stage_of(rs), "recs": [r["id"] for r in rs],
             "srcs": sorted({r["src"].split(":")[0] for r in rs})}
        iss = next((fact_issue[r["id"]] for r in rs if r["id"] in fact_issue), None)
        if iss:
            e["issue"] = iss
        ratio = next((r.get("ratio") for r in rs if r.get("ratio") is not None), None)
        if ratio is not None:
            e["ratio"] = ratio
        amt = next((r.get("amt") for r in rs if r.get("amt")), None)
        if amt:
            e["amt"] = amt
        tone = next((r.get("tone") for r in rs if r.get("tone")), None)
        if tone:
            e["tone"] = tone
        ev[e["id"]] = e
    return ev


# ───────────────────────── 3) 그 뒤 기록 · 닮은 과거

def after(cid, day, root=ROOT, cache=None):
    """day 다음 거래일 종가 → 5·20거래일 뒤 비교 지수 대비 등락(%). 모자라면 없는 칸은 빼고"""
    cache = cache if cache is not None else {}
    if cid not in cache:
        s = PR.load_series(cid, root)
        b = PR.load_series("_" + s["b"], root) if s and s.get("b") else None
        cache[cid] = (s, b)
    s, b = cache[cid]
    if not s or not b:
        return None
    bm = dict(zip(b["d"], b["c"]))
    i0 = next((i for i, x in enumerate(s["d"]) if x > day), None)
    if i0 is None or s["d"][i0] not in bm or not s["c"][i0]:
        return None
    out = {}
    for h in X_DAYS:
        i = i0 + h
        if i < len(s["d"]) and s["d"][i] in bm and bm[s["d"][i0]]:
            out["x%d" % h] = round(((s["c"][i] / s["c"][i0]) - (bm[s["d"][i]] / bm[s["d"][i0]])) * 100, 1)
    return out or None


def size_key(r):
    if r is None:
        return None
    return "s" if r < 5 else "m" if r < 20 else "l"


def similar(ev, neighbors, chains_of, k=3):
    """사건마다 같은 갈래의 더 이른 사건 중 닮은 것 k개 (점수, 날짜 가까운 순)"""
    by_kind = {}
    for e in sorted(ev.values(), key=lambda e: e["d"] or ""):
        by_kind.setdefault(e["k"], []).append(e)
    idx_co, idx_ch = {}, {}
    for e in ev.values():
        for c in e["co"][:3]:
            idx_co.setdefault((e["k"], c), []).append(e)
        for c in e["ch"][:2]:
            idx_ch.setdefault((e["k"], c), []).append(e)
    for e in ev.values():
        if e["k"] == "other" or not e["co"]:
            continue
        main = e["co"][0]
        nb = neighbors.get(main, set())
        cand = {}
        for c in e["co"][:3]:
            for x in idx_co.get((e["k"], c), ()):
                cand[x["id"]] = x
        for c in list(nb)[:40]:
            for x in idx_co.get((e["k"], c), ()):
                cand[x["id"]] = x
        for c in e["ch"][:2]:
            for x in idx_ch.get((e["k"], c), ())[-400:]:
                cand[x["id"]] = x
        scored = []
        for x in cand.values():
            if x["id"] == e["id"] or not x["d"] or not e["d"] or x["d"] >= e["d"] or not x["co"]:
                continue
            s = 0
            if x["co"][0] == main:
                s += 3
            elif x["co"][0] in nb:
                s += 1
            if set(x["ch"]) & set(e["ch"]):
                s += 2
            if size_key(x.get("ratio")) and size_key(x.get("ratio")) == size_key(e.get("ratio")):
                s += 1
            if s >= 2:
                scored.append((s, x["d"], x["id"]))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)              # 점수 높은 순 → 최근 순
        if scored:
            e["sim"] = [[i, s] for s, _, i in scored[:k]]


def neighbors_of(graph):
    nb = {}
    for e in graph.get("edges") or []:
        m = e[4] if len(e) > 4 and isinstance(e[4], dict) else {}
        if m.get("t", "trade") != "trade" or m.get("rej"):
            continue
        nb.setdefault(e[0], set()).add(e[1])
        nb.setdefault(e[1], set()).add(e[0])
    return nb


def build(root=ROOT, today=None, prices=True):
    root = Path(root)
    book, added, changed = archive(root, today)
    groups = group(book)
    issues = (load(root / "data" / "issues.json", {}) or {}).get("issues") or {}
    chains_of = {}
    for c in (load(root / "config" / "chains.json", {}) or {}).get("chains") or []:
        for co in c.get("companies") or []:
            chains_of.setdefault(co, []).append(c["id"])
    ev = build_events(book, groups, issues, chains_of)
    graph = load(root / "data" / "graph.json", {}) or {}
    similar(ev, neighbors_of(graph), chains_of)
    if not prices:                                   # 주가 없이 돌 때는 지난번 '그 뒤 기록'을 이어 쓴다
        old = {}
        for p in (root / "data" / "events" / "lib").glob("*.json"):
            for x in (load(p, {}) or {}).get("events") or []:
                old[x["id"]] = {k: x[k] for k in ("x5", "x20") if k in x}
        for e in ev.values():
            e.update(old.get(e["id"], {}))
    if prices:
        cache = {}
        for e in ev.values():
            if e["co"] and e["d"]:
                a = after(e["co"][0], e["d"], root, cache)
                if a:
                    e.update(a)
    # 닮은 과거를 카드 하나에서 바로 보이게 요약을 붙인다 (다른 달 파일을 안 열어도 되게)
    for e in ev.values():
        if e.get("sim"):
            e["sim"] = [{"id": i, "s": sc, "d": ev[i]["d"], "t": ev[i]["title"][:90], "co": ev[i]["co"][:1],
                         **{k: ev[i][k] for k in ("x5", "x20", "ratio") if k in ev[i]}} for i, sc in e["sim"] if i in ev]
    # 화면용: 달마다 사건 전부(기록 포함), 그리고 가벼운 목록(index)
    by_m = {}
    for e in ev.values():
        by_m.setdefault((e["d"] or "0000-00")[:7], []).append(e)
    ldir = root / "data" / "events" / "lib"
    for p in ldir.glob("*.json"):
        if p.stem not in by_m:
            p.unlink()
    for m, items in by_m.items():
        items.sort(key=lambda e: (e["d"] or "", e["id"]), reverse=True)
        save(ldir / (m + ".json"), {"month": m, "events": items, "recs": {r: book[r] for e in items for r in e["recs"]}})
    rows = []
    for e in sorted(ev.values(), key=lambda e: (e["d"] or "", e["id"]), reverse=True):
        rows.append([e["id"], e["d"], e["k"], e["title"][:90], e["co"][:6], e["ch"][:2], e["stage"], len(e["recs"]),
                     "".join(s[0] for s in e["srcs"]), e.get("issue") or ""])
    now = (today or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kinds = {}
    for e in ev.values():
        kinds[e["k"]] = kinds.get(e["k"], 0) + 1
    index = {"updated": now, "cols": ["id", "d", "k", "title", "co", "ch", "stage", "n", "src", "issue"],
             "kinds": KIND_TEXT, "stages": STAGE_TEXT, "count": len(rows), "records": len(book),
             "kind_count": kinds, "months": sorted(by_m), "rows": rows,
             "about": "팩트 요약(보도)과 DART 공시를 날짜별로 모은 사건 도서관. 같은 사건의 보도·공시는 한 카드로 묶었다. 투자 추천이 아님."}
    prev = load(root / "data" / "events" / "index.json", {}) or {}
    if prev.get("rows") == index["rows"] and prev.get("records") == index["records"]:
        index["updated"] = prev.get("updated", now)          # 바뀐 게 없으면 파일을 그대로 둔다 (2시간마다 1MB 커밋 막기)
    save(root / "data" / "events" / "index.json", index)
    return {"records": len(book), "added": added, "changed": changed, "events": len(ev),
            "merged": sum(1 for g in groups.values() if len(g) > 1)}


# ───────────────────────── 정확도 표본

def audit(root=ROOT, n=40, seed=7):
    """묶음 표본(사람이 맞다·틀리다 표시) + update_of 짝 재현율"""
    import random
    root = Path(root)
    book = {}
    for p in sorted((root / "data" / "events" / "archive").glob("*.json")):
        for r in (load(p, {}) or {}).get("items") or []:
            book[r["id"]] = r
    log = []
    group(book, use_explicit=True, log=log)
    auto = [x for x in log if x[2] in ("news_dart", "news_news")]
    rnd = random.Random(seed)
    sample = rnd.sample(auto, min(n, len(auto)))
    # 재현율: update_of 짝을 규칙 ③·④ 만으로 다시 찾는가
    pairs = [(r["id"], "f:" + r["upd"]) for r in book.values() if r.get("upd") and ("f:" + r["upd"]) in book]
    g2 = group(book, use_explicit=False)
    root_of = {i: k for k, ids in g2.items() for i in ids}
    hit = sum(1 for a, b in pairs if root_of.get(a) == root_of.get(b))
    old = load(root / "data" / "events" / "audit.json", {}) or {}
    marks = {(m["a"], m["b"]): m.get("ok") for m in old.get("sample", []) if m.get("ok") is not None}
    res = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "rule_links": {w: sum(1 for x in log if x[2] == w) for w in ("update_of", "dart_rcp", "news_dart", "news_news", "dart_fix")},
           "recall_update_of": {"pairs": len(pairs), "found": hit},
           "sample": [{"a": a, "b": b, "why": w, "ta": book[a]["t"][:120], "tb": book[b]["t"][:120],
                       "da": book[a].get("d"), "db": book[b].get("d"), "ok": marks.get((a, b))} for a, b, w in sample],
           "note": "ok 칸에 true(같은 사건)·false(다른 사건)를 적으면 다음 --audit 때 정밀도를 계산한다"}
    if old.get("history"):
        res["history"] = old["history"]
    by = {(m["a"], m["b"]): m.get("by") for m in old.get("sample", []) if m.get("by")}
    for m in res["sample"]:
        if (m["a"], m["b"]) in by:
            m["by"] = by[(m["a"], m["b"])]
    judged = [m for m in res["sample"] if m["ok"] is not None]
    if judged:
        res["precision"] = {"judged": len(judged), "ok": sum(1 for m in judged if m["ok"])}
    save(root / "data" / "events" / "audit.json", res)
    return res


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--audit" in argv:
        r = audit()
        print("규칙별 묶음:", r["rule_links"], "· update_of 짝 재현:", r["recall_update_of"], "· 정밀도:", r.get("precision"))
        return 0
    r = build(prices="--no-prices" not in argv)
    print("사건 도서관: 기록 %(records)d (새로 %(added)d · 바뀜 %(changed)d) → 사건 %(events)d (두 기록 이상 묶인 것 %(merged)d)" % r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
