"""조건 검색 갈래별 변별력 성적표 → data/screen_eval.json (조건 검색 화면의 '성적표' 줄, #cases)

지난 날짜로 돌아가 그날 알 수 있었던 자료만으로 등급을 다시 매기고, 다음 20거래일 지수 대비 수익률을 잰다.
  날짜      : 비교 지수(코스피) 거래일 10일 간격. 다음 거래일 종가에 사서 20거래일 뒤 종가까지 (그날 종가에는 못 산다)
  갈래      : 주가 흐름(지금: 20일 지수 대비 / 시험: 6-1 추세), 업종 모멘텀(지금: 20일 순위 / 시험: 20·60일 순위 평균),
              현재가치(PER 업종 대비 — 분기 실적은 분기 끝나고 45일(4분기 90일) 뒤부터 안 것으로 친다)
  재무현황  : 기업 카드 _fin.qhist(최대 16분기, build_cards.py)가 있으면 그날까지 나온 분기로 다시 매긴다(현금 질은 그날 값을 몰라 뺀다).
  못 재는 것: 공급망 신호(팩트 요약 보관이 30일뿐) — '기록 부족'으로 그대로 보인다
  잰 값     : 날짜마다 상위(4·5등급) 평균 − 하위(1·2등급) 평균 (스프레드), 등급과 수익률의 순위 상관(IC)
  판정      : 날짜 12개 미만이면 '판단 보류'. 스프레드 평균이 양수이고 날짜의 2/3 이상에서 양수면 '변별력 있음',
              음수로 같은 조건이면 '거꾸로', 아니면 '구별 안 됨'. 기준은 결과를 보기 전에 정했다.
  주의      : 10일 간격 날짜의 20일 구간은 서로 겹친다(독립 표본이 아니다). 같은 기간(최근 1년 남짓) 한 번의 장세다.

  python tools/screen_eval.py
"""
import datetime as dt
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fin_ledger as FL  # noqa: E402
import pit_shares as PS  # noqa: E402
import screen  # noqa: E402

OUT = ROOT / "data" / "screen_eval.json"
STEP = 10
LISTING_MEASURED = ('측정(2026-12-04, DART 거래소공시·SEC Form 25/15): 회원사 규모 이상·같은 업종 상장사 중 2023-07 이후 퇴출은 한국 44/1,447곳(3.0%, 부실 9곳), 미국 14/472곳(3.0%, 모두 인수합병). 20일 스프레드 영향은 가정 기반 민감도 추정 약 ±0.06%p(인수 프리미엄 +30%·부실 −70%·한쪽 등급 몰림 가정)이며 검증된 상한이 아님 — 실제 퇴출 기업 수익률·당시 모집단·등급 배분은 복원하지 못함 (HEF-T01 PIT-LISTING-UNIVERSE, 재감사 v1.2 지적 반영, 연구 브랜치 research/t02/out/delist*.json)')
FWD = 20
MIN_DATES = 12


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def q_available(p):
    """'3Q26' → 실적을 알 수 있게 된 날 (분기 끝 + 45일, 4분기는 + 90일)"""
    try:
        qn, yy = int(p[0]), 2000 + int(p[2:4])
    except (ValueError, IndexError, TypeError):
        return None
    end = dt.date(yy, qn * 3, 30 if qn in (2, 3) else 31)
    return (end + dt.timedelta(days=90 if qn == 4 else 45)).isoformat()


def known_by(r, day):
    """그날(day) 종가 때 이 분기 값을 알 수 있었나 (HEF-T01 F-007).
    f(그 값이 실린 공시의 접수일)가 있으면 f 다음 날부터. 없으면 모른다 — 쓰지 않는다.
    예전 v1 은 f 가 있어도 분기 끝 + 45일(4분기 90일)을 써서, 정정·늦은 공시 값이 접수일보다 먼저 들어갈 수 있었다."""
    if not isinstance(r, dict):
        return False
    f = r.get("f")
    if not f or f >= day:
        return False
    s = r.get("s")                    # 같은 접수일로 값이 나중에 바뀐 경우: 그 값을 처음 본 날 다음부터 (F-007 보완)
    return not s or s < day


def qrows(card):
    """분기 실적: 긴 기록(_fin.qhist, build_cards.py QHIST)이 있으면 그것, 없으면 화면용 5분기"""
    h = screen.pyval((card.get("_fin") or {}).get("qhist"))
    if isinstance(h, list) and len(h) > len((card.get("quarters") or {}).get("rows") or []):
        return h
    return (card.get("quarters") or {}).get("rows") or []


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a, b):
    if len(a) < 10:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = statistics.fmean(ra), statistics.fmean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
    return num / den if den else None


class Px:
    def __init__(self, ids):
        self.p, self.idx = {}, {}
        for cid in ids:
            s = screen.series(cid)
            if s:
                self.p[cid] = s
                self.idx[cid] = {d: i for i, d in enumerate(s["d"])}
        self.b = {}

    def bench(self, key):
        if key not in self.b:
            self.b[key] = screen.series("_" + key)
        return self.b[key]

    def at(self, cid, day):
        """day 에 그 종목 거래일 인덱스 (없으면 그 전 마지막 거래일)"""
        s = self.p.get(cid)
        if not s:
            return None
        i = self.idx[cid].get(day)
        if i is not None:
            return i
        lo = [k for k, d in enumerate(s["d"]) if d <= day]
        return lo[-1] if lo else None

    def ret(self, cid, i0, i1):
        s = self.p[cid]
        if i0 < 0 or i1 >= len(s["c"]) or not s["c"][i0]:
            return None
        return (s["c"][i1] / s["c"][i0] - 1) * 100

    def excess(self, cid, i0, i1):
        s = self.p[cid]
        b = self.bench(s.get("b"))
        if not b or i0 < 0 or i1 >= len(s["d"]):
            return None
        return screen.excess_between(s, b, i0, i1)


FIN_HOLD = {}  # 분기 손익 판본을 그날 기준으로 못 고른 (종목×날짜) — PIT_REVISION_MISSING / PIT_REVISION_CONFLICT
HOLD = {}      # 가치 축 보류 사유별 (종목×날짜) 수 — PIT_SHARES_UNAVAILABLE / _STALE / PIT_PRICE_BASIS_UNPROVEN


IND_HOLD = {}   # 산업 소속을 그날 기준으로 증명 못 해 뺀 (종목×산업×날짜) 수


def chains_at(chains, day, pit=None):
    """HEF-T01 F-011 (PLN-001 §3.3): 산업 소속은 구성 판본 원장에서 그날 전에 있던 것만 (STRICT_OPERATIONAL).
    지금 소속으로 과거 업종 등급·재무 업종 비교를 매기면 미래 정보다. 원장에 없는 소속은 쓰지 않는다"""
    import cfg_ledger as CFG  # noqa: E402
    pit = pit if pit is not None else CFG.book_cached()
    out = []
    for c in chains:
        keep = [co for co in c.get("companies") or [] if c.get("id") in CFG.industry_at(pit, co, day)]
        n = len(c.get("companies") or []) - len(keep)
        if n:
            IND_HOLD["PIT_INDUSTRY_UNKNOWN"] = IND_HOLD.get("PIT_INDUSTRY_UNKNOWN", 0) + n
        out.append(dict(c, companies=keep))
    return out


def grades_at(day, P, cos, chains, cards):
    """day 종가까지 알 수 있었던 것으로 갈래별 등급: {갈래: {종목: 등급}}"""
    out = {"trend_new": {}, "trend_old": {}, "ind_new": {}, "ind_old": {}, "val": {}, "fin": {}}
    r20, r60, per = {}, {}, {}
    for cid in cos:
        i = P.at(cid, day)
        if i is None or i < 20:
            continue
        s = P.p[cid]
        b = P.bench(s.get("b"))
        if not b:
            continue
        x20 = P.excess(cid, i - 20, i)
        if x20 is not None:
            out["trend_old"][cid] = screen.trend_grade(None, x20)
        m6 = screen.momentum(s, b, end=i) if i >= 120 else None
        if m6 is not None:
            out["trend_new"][cid] = screen.trend_grade(m6, None)
        r20[cid] = P.ret(cid, i - 20, i)
        if i >= 60:
            r60[cid] = P.ret(cid, i - 60, i)
        card = cards.get(cid)
        if card:
            # HEF-T01 F-007: 카드 qhist(최신 값으로 덮임)가 아니라 판본 원장에서 그날 알 수 있었던 판본만 (data/pit/fin_versions.json)
            q = FL.as_of(FL.book_cached(), cid, day, why=FIN_HOLD)
            if screen.stale_quarters(q, day):                 # 그날 기준으로도 옛 분기뿐이면 화면처럼 재무·가치를 매기지 않는다
                q = []
            if len(q) >= 5:                                   # 재무: 그날까지 나온 분기로 (현금 질은 그날 값을 몰라 뺀다)
                c5 = dict(card, quarters=dict(card.get("quarters") or {}, rows=q), _fin=dict(card.get("_fin") or {}, cf=None))
                chs = [c["id"] for c in chains if cid in (c.get("companies") or [])]
                g, _ = screen.finance(c5, chs)
                if g:
                    out["fin"][cid] = g
            if len(q) >= 4:
                b = PS.at(cid, day, adj=s["c"][i])            # HEF-T01 F-003: 그날 발행주식 × 가격 기준 계수 (지금 주식 수는 안 씀)
                if not b["ok"]:
                    HOLD[b["why"]] = HOLD.get(b["why"], 0) + 1
                    continue
                c2 = dict(card, quarters=dict(card.get("quarters") or {}, rows=q),
                          stock={"rows": [["발행주식", "보통 %d주" % round(b["issued"])]]})
                v = screen.valuation(c2, {"c": s["c"][i], "u": s.get("u")})
                if v.get("per"):
                    per[cid] = v["per"]
    # 업종: 예전 = 20일 가운데값 순위, 새 = 20·60일 순위 평균 (screen.ind_grades 와 같은 계산)
    pc = {c: {"r20": r20.get(c), "r60": r60.get(c)} for c in cos}
    g_new, _, _ = screen.ind_grades(chains, pc, keys=("r20", "r60"))
    g_old, _, _ = screen.ind_grades(chains, pc)
    member = {}
    for c in chains:
        for co in c.get("companies") or []:
            member.setdefault(co, []).append(c["id"])
    for cid, chs in member.items():
        if cid not in r20:
            continue
        for key, g in (("ind_new", g_new), ("ind_old", g_old)):
            gs = [g[c] for c in chs if c in g]
            if gs:
                out[key][cid] = round(sum(gs) / len(gs))
    # 가치: 같은 산업 PER 가운데값 대비 (screen.build 와 같은 기준)
    by_ch = {}
    for cid, v in per.items():
        for c in member.get(cid, []):
            by_ch.setdefault(c, []).append(v)
    allv = list(per.values())
    for cid, v in per.items():
        meds = [statistics.median(by_ch[c]) for c in member.get(cid, []) if len(by_ch.get(c, [])) >= 5]
        base = statistics.median(meds) if meds else (statistics.median(allv) if allv else v)
        ratio = v / base
        out["val"][cid] = 5 if ratio <= 0.5 else 4 if ratio <= 0.8 else 3 if ratio <= 1.25 else 2 if ratio <= 2 else 1
    return out


def verdict(spreads):
    n = len(spreads)
    if n < MIN_DATES:
        return "hold"
    m = statistics.fmean(spreads)
    pos = sum(1 for x in spreads if x > 0) / n
    if m > 0 and pos >= 2 / 3:
        return "yes"
    if m < 0 and pos <= 1 / 3:
        return "reverse"
    return "no"


TEXT = {"hold": "판단 보류 (날짜 12개 미만)", "yes": "변별력 있음", "reverse": "거꾸로 (하위가 더 나음)", "no": "구별 안 됨", "none": "기록 부족"}
LABEL = {"trend_old": "주가 흐름 · 20일 지수 대비 (지금 쓰는 것)", "trend_new": "주가 흐름 · 6개월 추세 6-1 (시험해 봄, 안 씀)",
         "ind_old": "업종 모멘텀 · 20일 순위 (지금 쓰는 것)", "ind_new": "업종 모멘텀 · 20·60일 평균 (시험해 봄, 안 씀)",
         "val": "가치 위치 · PER 업종 대비 (지금 쓰는 것)", "fin": "재무현황 (현금 질 빼고)"}
USED = {"trend_old": "trend", "ind_old": "ind", "val": "val", "fin": "fin"}     # 화면 갈래와 짝


def build(today=None):
    cos = load(ROOT / "config" / "companies.json", {}) or {}
    chains = (load(ROOT / "config" / "chains.json", {}) or {}).get("chains") or []
    cards = {}
    for p in (ROOT / "data" / "cards").glob("*.json"):
        c = load(p)
        if isinstance(c, dict) and c.get("id") in cos:
            cards[c["id"]] = c
    P = Px(list(cos))
    cal = (screen.series("_KOSPI") or {}).get("d") or []
    dates = [cal[i] for i in range(20, len(cal) - FWD - 1, STEP)]
    per_date = {k: [] for k in LABEL}
    pooled = {k: {g: [] for g in range(1, 6)} for k in LABEL}
    for day in dates:
        G = grades_at(day, P, cos, chains_at(chains, day), cards)
        for key, gm in G.items():
            gx, fx = [], []
            by = {g: [] for g in range(1, 6)}
            for cid, g in gm.items():
                if not g:
                    continue
                i = P.at(cid, day)
                if i is None or P.p[cid]["d"][i] != day:
                    continue                                   # 그날 거래가 없던 종목(해외 휴장 등)은 뺀다
                f = P.excess(cid, i + 1, i + 1 + FWD)
                if f is None:
                    continue
                by[g].append(f)
                pooled[key][g].append(f)
                gx.append(g)
                fx.append(f)
            top, bot = by[4] + by[5], by[1] + by[2]
            if len(top) >= 5 and len(bot) >= 5:
                per_date[key].append({"d": day, "spread": round(statistics.fmean(top) - statistics.fmean(bot), 2),
                                      "ic": round(spearman(gx, fx), 3) if spearman(gx, fx) is not None else None, "n": len(gx)})
    res = {}
    for key in LABEL:
        rows = per_date[key]
        sp = [r["spread"] for r in rows]
        ics = [r["ic"] for r in rows if r["ic"] is not None]
        v = verdict(sp) if rows else "none"
        res[key] = {"label": LABEL[key], "dates": len(rows), "v": v, "text": TEXT[v], "used": USED.get(key),
                    "spread": round(statistics.fmean(sp), 2) if sp else None,
                    "pos": round(sum(1 for x in sp if x > 0) / len(sp) * 100) if sp else None,
                    "ic": round(statistics.fmean(ics), 3) if ics else None,
                    "by_grade": {str(g): {"n": len(x), "mean": round(statistics.fmean(x), 2)} for g, x in pooled[key].items() if x},
                    "from": rows[0]["d"] if rows else None, "to": rows[-1]["d"] if rows else None, "rows": rows}
    if FIN_HOLD:                                              # HEF-T01 F-007: 그날 판본을 못 고른 (종목×날짜)
        res["fin"]["hold"] = dict(sorted(FIN_HOLD.items()))
        res["fin"]["hold_note"] = "분기 손익은 판본 원장(data/pit/fin_versions.json)에서 그날 알 수 있었던 판본만 씀. 없거나 충돌하면 매기지 않음"
    if HOLD:                                                  # HEF-T01 F-003: 그날 주식 수를 확인 못 해 가치 축을 매기지 않은 (종목×날짜)
        res["val"]["hold"] = dict(sorted(HOLD.items()))
        res["val"]["hold_note"] = ("그날까지 공시된 주식 수 × 가격 기준 계수로 계산. 가격 기준(관측 종가 또는 감시 원장)이 그날과 보고서 기준일을 "
                                   "덮지 못하거나, 그 사이 가격 조정 사건이 있으면 매기지 않음 (data/pit/shares_hist.json·price_basis.json·price_obs.json)")
    if IND_HOLD:                                              # HEF-T01 F-011: 그날 산업 소속을 증명 못 해 업종 비교에서 뺀 수
        for key in ("ind_old", "ind_new"):
            res[key]["hold"] = dict(sorted(IND_HOLD.items()))
            res[key]["hold_note"] = "산업 소속은 구성 판본 원장(data/pit/cfg_versions.json)에서 그날 전에 있던 것만 (지금 소속은 미래 정보)"
    if not res["val"]["dates"]:
        res["val"]["text"] = TEXT["none"] + " — 그날 기준 주식 수 이력이 아직 모자람 (산정 보류)"
    if not res["fin"]["dates"]:
        res["fin"]["text"] = TEXT["none"] + (" — 그날 공개가 입증된 분기 손익 판본이 없음 (원천 식별자 재고정 전 보류, HEF-T01 F-007)"
                                             if FIN_HOLD else " — 분기 손익 판본 원장이 비어 있음 (python tools/fin_ledger.py)")
    for key in ("ind_old", "ind_new"):
        if not res[key]["dates"] and IND_HOLD:
            res[key]["text"] = TEXT["none"] + " — 그날 산업 소속 이력이 없음 (구성 원장은 2026-11 부터, HEF-T01 F-011)"
    res["sig"] = {"label": "공급망 신호", "used": "sig", "dates": 0, "v": "none", "text": TEXT["none"] + " — 팩트 요약 보관이 30일이라 20거래일 뒤를 잴 날짜가 모자람 (#track 성적표가 따로 잰다)"}
    now = (today or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"updated": now, "fwd": FWD, "step": STEP, "min_dates": MIN_DATES,
            "about": "지난 날짜에 그날 알던 자료로 등급을 다시 매겨, 상위(4·5)와 하위(1·2) 등급의 다음 20거래일 지수 대비 수익률 차이를 잰 것. 겹치는 구간, 최근 1년 남짓 한 장세. 투자 추천이 아님.",
            "bias_note": "모집단은 지금 상장 종목·지금 업종 소속 기준이라 기간 중 상장폐지 종목이 빠짐(생존 편향). "
                         "%s" % LISTING_MEASURED,
            "groups": res}


def main(argv=None):
    res = build()
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for k, g in res["groups"].items():
        print("%-28s 날짜 %2s · 스프레드 %6s%%p · 양수 %4s%% · IC %6s → %s" % (g["label"], g.get("dates"), g.get("spread"), g.get("pos"), g.get("ic"), g["text"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
