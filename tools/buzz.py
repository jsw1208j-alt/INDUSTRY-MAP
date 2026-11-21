"""시끄러운 곳·떠오르는 낱말 → data/buzz.json, data/trends.json (기록: data/buzz_hist.json — 회사 90일, 낱말 35일)

뉴스(data/news.json)의 기사를 링크로 한 번씩만 세서 한국 날짜별로
  회사별 기사 수   → 오늘(최근 24시간) 기사가 평소(앞선 날들의 중앙값)보다 크게 많은 회사
  제목 낱말별 수  → 최근 48시간에 평소보다 크게 늘어난 낱말 (회사 이름은 뺀다)
을 찾는다. 날짜별 수는 buzz_hist.json 에 쌓아 두고(90일), 같은 날은 큰 값을 남긴다
(뉴스 파일은 며칠 치만 들고 있어서 지난 기사가 빠지기 때문).

  python tools/buzz.py              지금 뉴스 파일로 갱신
  python tools/buzz.py --backfill   git 기록에 남은 지난 뉴스 파일들로 기록을 먼저 채운다
"""
import datetime as dt
import json
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = dt.timezone(dt.timedelta(hours=9))
KEEP = 90
KEEP_TOK = 35   # 낱말 기록은 35일만 (떠오르는 낱말은 30일을 기준으로 본다)
BASE_DAYS = 14
STOP = set("""
속보 단독 종합 상보 특징주 오늘 내일 어제 올해 내년 지난해 전년 이번 최근 현재 관련 가능 전망 예상 기대 우려 확대 감소 증가 상승 하락 급등 급락
강세 약세 주가 주식 증시 시장 업계 기업 국내 해외 글로벌 세계 한국 미국 중국 일본 대만 유럽 정부 정책 발표 공개 추진 진행 계획 검토 결정 확정
신규 최대 최초 역대 사상 연속 기록 규모 수준 분기 실적 매출 영업이익 순이익 억원 조원 만원 달러 투자 사업 산업 제품 기술 개발 생산 공급 수요
협력 계약 체결 수주 기자 뉴스 사진 영상 인터뉴 인터뷰 칼럼 사설 포토 브리핑 리포트 분석 이유 때문 효과 영향 대응 위해 통해 대한 위한 가운데
개월 이후 이전 동안 대비 이상 이하 만에 첫날 하루 주간 이번주 다음주 지난주 the and for with from that this are has will new says said into its
최우수 우수 평가 등급 획득 수상 선정 인증 채용 기획전 캠페인 헌혈 봉사 기부 후원 esg 동반성장지수 명예기업 국가고객만족 ncsi 만족도
상승세 하락세 테마 부문 본사 잇는 수혜 수혜주 주목 훈풍 공모 대표이사 그룹 계열사 자회사 지주 올레드 한국판 국내외 본격 본격화 윤곽
짓는다 생명 회수 시상식 공표 공고 연다 열려 열린 막 오른다 받는다 따돌린 들썩
연속 건립 개통 행사 개최 참가 참여 전시회 박람회 이벤트 출시 오픈 할인 고객 소비자 회장 부회장 사장 대표 임원 인사 승진 선임 취임 신년사
inc corp co ltd plc stock stocks shares market markets news report reports year first more over after than amid up down
""".split())
JOSA = re.compile(r"(으로써|으로서|에서는|에게서|이라는|이라며|이라고|라는|라며|라고|에서|에게|으로|부터|까지|조차|마저|처럼|보다|하고|이며|이다|했다|한다|된다|되며|"
                  r"은|는|이|가|을|를|의|에|로|와|과|도|만|엔|서|며)$")


def kst_day(iso):
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    return t.astimezone(KST).date().isoformat()


def articles(news):
    """news.json → {링크: (회사들, 제목, 출처, 발행, 산업들)}"""
    out = {}
    for ch, cl in (news.get("chains") or {}).items():
        for c in cl:
            for a in c.get("articles") or []:
                k = a.get("link") or a.get("title")
                if not k:
                    continue
                if k in out:
                    out[k][4].add(ch)
                    continue
                out[k] = (list(c.get("companies") or []), a.get("title") or "", a.get("source") or "", a.get("published") or "", {ch}, c.get("id"))
    return out


def name_words(cos):
    s = set()
    for c in cos.values():
        for n in [c.get("name")] + list(c.get("aliases") or []):
            for w in re.findall(r"[0-9a-z]+|[가-힣]+", (n or "").lower()):
                if len(w) >= 2:
                    s.add(w)
    return s


def tokens(title, names):
    title = re.sub(r"\[[^\]]*\]|\([^)]*\)|<[^>]*>", " ", title)
    title = re.split(r"\s[-|–]\s", title)[0]
    out = set()
    for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]+|[가-힣0-9]+", title):
        w = w.lower()
        if re.fullmatch(r"[가-힣0-9]+", w):
            w = JOSA.sub("", w) if len(w) > 2 else w
        if len(w) < 2 or w.isdigit() or re.fullmatch(r"\d+[가-힣%]*", w) or w in STOP or w in names:
            continue
        out.add(w)
    return out


def day_counts(arts, names):
    co = defaultdict(Counter)
    tok = defaultdict(Counter)
    for cos, title, src, pub, chs, _cid in arts.values():
        d = kst_day(pub)
        if not d:
            continue
        co[d]["_all"] += 1
        tok[d]["_all"] += 1
        for c in set(cos):
            co[d][c] += 1
        for w in tokens(title, names):
            tok[d][w] += 1
    return co, tok


def merge_hist(hist, co, tok, today):
    for key, src in (("co", co), ("tok", tok)):
        cut = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP if key == "co" else KEEP_TOK)).isoformat()
        H = hist.setdefault(key, {})
        for d, cnt in src.items():
            if d < cut or d > today:
                continue
            row = H.setdefault(d, {})
            for k, v in cnt.items():
                if v > row.get(k, 0):
                    row[k] = v
        for d in [d for d in H if d < cut]:
            del H[d]
    # 낱말 기록은 하루 2번 넘게 나온 것만 남긴다 (한 번 나온 낱말은 기준으로 쓸 일이 없고 파일만 키운다)
    for d, row in hist.get("tok", {}).items():
        hist["tok"][d] = {k: v for k, v in row.items() if v >= 2 or k == "_all"}
    return hist


MIN_DAY = 150   # 하루 기사(회사가 붙은 것)가 이보다 적은 날은 수집이 덜 된 날로 보고 기준에서 뺀다


def base_of(H, key, today, n=BASE_DAYS):
    """오늘 전 n일(수집이 충분했던 날만)의 하루 '비중' 목록. 비중 = 그 회사(낱말) 수 / 그날 전체 수"""
    days = [d for d in sorted(H) if d < today and H[d].get("_all", 0) >= MIN_DAY][-n:]
    return [H[d].get(key, 0) / H[d]["_all"] for d in days], len(days)


def _after(pub, since):
    try:
        return dt.datetime.fromisoformat(pub.replace("Z", "+00:00")) >= since
    except ValueError:
        return False


# 홍보·행사성 기사: 상·인증·기부·채용·전시·협약식 같은 것. 같은 보도자료가 수십 곳에 그대로 실려 '시끄러움'을
# 부풀린다(예: 수상 보도자료 하나로 평소의 34배). 사업 소식이 아니므로 시끄러움 계산에서 뺀다
PR = re.compile(r"수상|시상|선정|인증\s*(획득|취득)|기부|후원|봉사|캠페인|채용|박람회|전시회|협약식|업무협약|MOU|행사|기념|"
                r"이벤트|프로모션|할인|광고|사회공헌|ESG\s*(평가|등급)|브랜드\s*대상|고객만족|어워드|봉사활동|장학금|성금")


def is_pr(title):
    return bool(PR.search(str(title or "")))


def _bg(t):
    t = re.sub(r"[\s\[\]\(\)'\"‘’“”·…,.!?]+", "", str(t or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}


def stories(titles, th=0.5):
    """제목이 거의 같은 기사(같은 보도자료를 옮겨 실은 것)를 한 묶음으로 보고 묶음 수를 센다"""
    reps = []
    for t in titles:
        b = _bg(t)
        if not any(len(b & r) / (len(b | r) or 1) >= th for r in reps):
            reps.append(b)
    return len(reps)


def hot_companies(arts, hist, now, cos):
    today = now.astimezone(KST).date().isoformat()
    since = now - dt.timedelta(hours=24)
    recent = defaultdict(list)
    for link, (cs, title, src, pub, chs, _cid) in arts.items():
        try:
            t = dt.datetime.fromisoformat(pub.replace("Z", "+00:00"))
        except ValueError:
            continue
        if t >= since:
            for c in set(cs):
                recent[c].append((pub, title, src, link, chs))
    H = hist.get("co", {})
    total = sum(1 for a in arts.values() if _after(a[3], since))
    rows = []
    for c, arr in recent.items():
        if c not in cos:
            continue
        vals, nd = base_of(H, c, today)
        pr = sum(1 for a in arr if is_pr(a[1]))
        arr = [a for a in arr if not is_pr(a[1])]           # 홍보·행사성 기사는 빼고 센다
        if not arr:
            continue
        n = len(arr)
        share = n / max(total, 1)
        base = statistics.median(vals) if vals else 0
        # 평소 비중이 0이면 '하루 1건' 비중을 바닥으로 둔다 (0으로 나누기 방지, 과장 방지)
        floor = 1 / max(statistics.median([H[d]["_all"] for d in H if d < today and H[d].get("_all", 0) >= MIN_DAY] or [total]), 1)
        x = round(share / max(base, floor), 1) if nd else None
        base = round(base * total, 1)        # 화면용: 오늘 기사 수 규모로 환산한 '평소라면' 기사 수
        arr.sort(reverse=True)
        chains = Counter(ch for a in arr for ch in a[4])
        rows.append({"co": c, "n": n, "base": base, "x": x, "days": nd, "src": len({a[2] for a in arr}),
                     "st": stories([a[1] for a in arr]), "pr": pr,
                     "chains": [k for k, _ in chains.most_common(3)],
                     "top": [{"t": a[1][:90], "s": a[2], "u": a[3], "p": a[0]} for a in arr[:3]]})
    # 시끄러움: 평소의 3배 이상 · 5건 이상 · 언론 3곳 이상 · 서로 다른 이야기 2개 이상 (보도자료 하나를 옮겨 실은 것만으로는 안 됨)
    hot = [r for r in rows if r["x"] is not None and r["n"] >= 5 and r["src"] >= 3 and r["x"] >= 3 and r["st"] >= 2]
    hot.sort(key=lambda r: (-r["x"], -r["n"]))
    most = sorted(rows, key=lambda r: -r["n"])[:20]
    return hot[:30], most, today


def rising_words(arts, hist, now, names, cos):
    today = now.astimezone(KST).date().isoformat()
    since = now - dt.timedelta(hours=48)
    rec = defaultdict(list)
    for link, (cs, title, src, pub, chs, cid) in arts.items():
        try:
            t = dt.datetime.fromisoformat(pub.replace("Z", "+00:00"))
        except ValueError:
            continue
        if t >= since:
            for w in tokens(title, names):
                rec[w].append((pub, title, src, link, cs, chs, cid))
    H = hist.get("tok", {})
    start = (now - dt.timedelta(hours=48)).astimezone(KST).date().isoformat()
    old_days = [d for d in sorted(H) if d < start and H[d].get("_all", 0) >= MIN_DAY][-30:]
    if not old_days:
        return []
    total = sum(1 for a in arts.values() if _after(a[3], since))
    out = []
    for w, arr in rec.items():
        n = len(arr)
        srcs = {a[2] for a in arr}
        coc = Counter(c for a in arr for c in set(a[4]) if c in cos)
        stories = {a[6] for a in arr}
        if n < 6 or len(srcs) < 3 or len(coc) < 2 or len(stories) < 3:
            continue
        base = sum(H[d].get(w, 0) / H[d]["_all"] for d in old_days) / len(old_days)
        share = n / max(total, 1)
        floor = 0.5 / statistics.median([H[d]["_all"] for d in old_days])
        x = round(share / max(base, floor), 1)
        if x < 3:
            continue
        base = round(base * total, 1)
        chs = Counter(ch for a in arr for ch in a[5])
        arr.sort(reverse=True)
        uniq, seen_st = [], set()
        for a in arr:                    # 대표 기사는 서로 다른 기사 묶음에서 고른다
            if a[6] not in seen_st:
                seen_st.add(a[6])
                uniq.append(a)
        arr = uniq + [a for a in arr if a not in uniq]
        out.append({"w": w, "n": n, "base": round(base, 1), "x": x, "days": len(old_days), "src": len(srcs), "st": len(stories),
                    "cos": [k for k, _ in coc.most_common(6)], "chains": [k for k, _ in chs.most_common(3)],
                    "top": [{"t": a[1][:90], "s": a[2], "u": a[3], "p": a[0]} for a in arr[:3]]})
    out.sort(key=lambda r: (-r["x"] * min(r["st"], 10), -r["n"]))
    # 같은 기사 묶음에서 나온 낱말은 하나로 (대표 기사 3개가 모두 같으면 뒤의 것을 뺀다)
    kept, seen = [], []
    for r in out:
        key = {t["u"] for t in r["top"]}
        if any(len(key & s) >= 2 for s in seen):
            continue
        seen.append(key)
        kept.append(r)
    return kept[:25]


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def backfill(hist, names, today):
    revs = subprocess.run(["git", "log", "--format=%H", "--", "data/news.json"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    for h in reversed(revs):
        body = subprocess.run(["git", "show", "%s:data/news.json" % h], cwd=ROOT, capture_output=True).stdout
        try:
            news = json.loads(body)
        except ValueError:
            continue
        co, tok = day_counts(articles(news), names)
        merge_hist(hist, co, tok, today)
    return len(revs)


def main(argv):
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(KST).date().isoformat()
    cos = load(ROOT / "config/companies.json", {})
    names = name_words(cos)
    hist = load(ROOT / "data/buzz_hist.json", {}) or {}
    if "--backfill" in argv:
        print("기록 채움: 뉴스 파일 %d개" % backfill(hist, names, today))
    news = load(ROOT / "data/news.json", {}) or {}
    arts = articles(news)
    co, tok = day_counts(arts, names)
    # 오늘 낱말 기록은 오늘 것만 덮어쓰고, 비교 기준은 '이전 날들'만 쓴다
    merge_hist(hist, co, tok, today)
    hot, most, _ = hot_companies(arts, hist, now, cos)
    words = rising_words(arts, hist, now, names, cos)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    ndays = len([d for d, v in hist.get("co", {}).items() if d < today and v.get("_all", 0) >= MIN_DAY])
    save(ROOT / "data/buzz_hist.json", hist)
    save(ROOT / "data/buzz.json", {"updated": stamp, "base_days": ndays, "hot": hot, "most": most})
    save(ROOT / "data/trends.json", {"updated": stamp, "base_days": ndays, "words": words})
    print("시끄러운 곳 %d곳 · 떠오르는 낱말 %d개 · 기준 %d일" % (len(hot), len(words), ndays))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
