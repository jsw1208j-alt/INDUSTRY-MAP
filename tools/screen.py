"""조건 검색 재료 → data/screen.json (개인판 2 '조건 검색' 화면)

이미 모아 둔 자료만으로 종목마다 다섯 갈래 등급을 매긴다. 새로 받는 것은 없다.

  재무현황   기업 카드의 최근 분기 실적(DART·SEC): 영업이익 증감(전년 같은 분기), 흑자전환·적자, 영업이익률, 부채비율
             + (2026-11-24) 직전 분기보다도 늘었나(일회성 반짝 거르기), 영업현금흐름 ÷ 영업이익(이익의 질: 현금이 안 들어오면 감점)
  현재가치   주가 × 발행주식 수 ÷ 최근 4분기 순이익(PER)을 같은 산업 종목들의 PER 가운데값과 견준다
             + (2026-11-24) 가치 함정 보정: 그 산업 판가 지표가 5년 중 80% 이상 높은 곳(확장·둔화)이면 이익이 고점일 수 있어
               '저평가'를 '평범'으로 낮추고 trap 표시를 붙인다 (경기민감주는 이익 고점에서 PER 이 가장 싸 보인다)
  업종 모멘텀 그 종목이 속한 산업(35개)의 최근 20거래일 등락 가운데값이 35개 산업 중 몇 번째인가
             산업 안에서 20일 동안 오른 종목 비율(brd)과 60일 가운데값도 참고로 남긴다 (등급에는 안 씀)
  주가 흐름   최근 20거래일 등락에서 같은 기간 비교 지수(코스피·코스닥·S&P500 등) 등락을 뺀 값
             6개월 추세(6-1, m6)는 참고로만 남긴다
             ※ 2026-11-24 에 업종 20·60일 평균, 주가 6-1 추세로 바꿔 보았으나 tools/screen_eval.py 로 지난 1년을 재 보니
               예전 정의보다 나아지지 않아(6-1 은 오히려 거꾸로) 등급은 예전 정의로 되돌렸다. 성적표에 둘 다 보인다
  공급망 신호 최근 30일 팩트 요약에서 그 회사에 붙은 호재·악재 표시(직접) + 최근 72시간 공급망으로 번져 온 방향
             (2026-11-24) 오래된 표시는 약하게(반감기 10일), 여러 언론 확인·DART 확인은 한 곳 보도보다 무겁게,
             되풀이 보도는 한 번만. 마지막 호재 날짜(sd)와 그 뒤 지수 대비 등락(qs)·거래일 수(qd)를 남긴다 → '호재 받았는데 아직 조용'
  검증       tools/screen_eval.py 가 지난 주가로 갈래마다 상위·하위 등급의 다음 20거래일 차이를 잰다 (data/screen_eval.json)

등급은 5단계 (5 매우우수 … 1 매우저조). 자료가 없으면 그 갈래는 비운다 (0).
종합 점수(0~100)는 있는 갈래의 등급을 가중 평균한 것이다. 갈래가 셋 미만이면 매기지 않는다.
규칙으로 계산한 상태 표시이고 앞으로의 주가를 말하지 않는다. 투자 추천이 아니다.

  python tools/screen.py
"""
import datetime as dt
import glob
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "screen.json"
SIGNAL_DAYS = 30
WEIGHTS = {"fin": 0.30, "val": 0.20, "ind": 0.15, "trend": 0.15, "sig": 0.20}
UNIT = {"KRW": 1e8, "USD": 1e6}          # 기업 카드 분기 실적 단위: 원화 억원, 달러 백만달러
FIN_CHAINS = {"finance", "reit"}          # 금융·리츠는 부채비율로 매기지 않는다
STALE_Q_DAYS = 365                        # 최신 분기 끝이 이보다 오래되면 재무·가치 계산에서 뺀다 (아래 stale_quarters)


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def num(s):
    """'5,846,278,608' → 5846278608.0"""
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(s or ""))
    return float(m.group(0).replace(",", "")) if m else None


def shares_of(card):
    """보통주 발행주식 수 (기업 카드 '주식' 표에서). 없으면 None."""
    for row in (card.get("stock") or {}).get("rows") or []:
        if len(row) >= 2 and "발행주식" in row[0]:
            m = re.search(r"보통\s*([\d,]+)", row[1]) or re.search(r"([\d,]{5,})\s*주?", row[1])
            if m:
                return float(m.group(1).replace(",", ""))
    return None


def pyval(s):
    """_fin 안의 문자열로 저장된 파이썬 값을 안전하게 읽는다 (리터럴만)."""
    if not isinstance(s, str):
        return s
    import ast
    try:
        return ast.literal_eval(s)
    except (ValueError, SyntaxError):
        return None


def pct(a, b):
    return None if a is None or b is None or b == 0 else (a - b) / abs(b) * 100


def q_end(p):
    """'3Q26' → 그 분기 마지막 날. 모르는 모양이면 None"""
    m = re.match(r"^([1-4])Q(\d\d)$", str(p or ""))
    if not m:
        return None
    qn, yy = int(m.group(1)), 2000 + int(m.group(2))
    return dt.date(yy, qn * 3, 30 if qn in (2, 3) else 31)


def stale_quarters(q, day):
    """분기 목록 q 의 마지막 분기가 day 기준 STALE_Q_DAYS 보다 오래됐으면 그 분기 이름, 아니면 None.

    SEC 숫자 수집이 어떤 회사에서 옛 분기에 멈추면(2026-11 JPM 4Q14, MS 1Q18 등) 옛 순이익과 오늘 주가로
    PER 이 나와 조건 검색에 섞였다 (JPM PER 39.6). 그런 카드는 재무·가치 등급을 매기지 않는다.
    분기 이름을 못 읽으면 예전처럼 계산한다."""
    if not q:
        return None
    last = q[-1].get("p")
    end = q_end(last)
    if end is None:
        return None
    if isinstance(day, str):
        day = dt.date.fromisoformat(day[:10])
    elif isinstance(day, dt.datetime):
        day = day.date()
    return last if (day - end).days > STALE_Q_DAYS else None


def finance(card, chains):
    """재무 갈래: (등급, 세부값)"""
    q = ((card.get("quarters") or {}).get("rows")) or []
    if len(q) < 5:
        return 0, {}
    cur, prev = q[-1], q[-5]
    op, op0 = cur.get("op"), prev.get("op")
    rev, rev0 = cur.get("rev"), prev.get("rev")
    d = {"q": cur.get("p")}
    pts = 0
    if op is None:
        return 0, d
    d["gy"] = round(pct(rev, rev0), 1) if pct(rev, rev0) is not None else None
    if op0 is not None and op0 <= 0 < op:
        d["turn"] = 1
        pts += 2
    elif op <= 0:
        d["loss"] = 1
        pts -= 2 if (op0 is None or op0 <= 0 or op < op0) else 1
    elif op0 and op0 > 0:
        oy = pct(op, op0)
        d["oy"] = round(oy, 1)
        pts += 2 if oy >= 50 else 1 if oy >= 10 else -2 if oy <= -30 else -1 if oy < 0 else 0
    prev = q[-2]
    if op is not None and prev.get("op") is not None and prev["op"] > 0 and op > 0:
        qq = pct(op, prev["op"])
        d["qq"] = round(qq, 1)
        if d.get("oy") is not None and d["oy"] > 0 and qq > 0:
            pts += 1                                         # 전년 대비도, 직전 분기 대비도 늘었다 (반짝이 아님)
        elif qq <= -30:
            pts -= 1                                         # 직전 분기보다 30% 넘게 꺾였다
    cfq = cash_quality(card, q)
    if cfq is not None:
        d["cfq"] = cfq
        if cfq < 0.5:
            pts -= 1                                         # 이익만큼 현금이 들어오지 않는다
    if rev and op is not None and rev > 0:
        om = op / rev * 100
        d["om"] = round(om, 1)
        if om >= 15:
            pts += 1
    debt = None
    for t in (card.get("finance") or {}).get("tiles") or []:
        if t.get("label") == "부채비율":
            debt = num(t.get("value"))
    if debt is not None:
        d["debt"] = round(debt)
        if not (set(chains) & FIN_CHAINS):
            pts += 1 if debt <= 100 else -1 if debt >= 300 else 0
    grade = 5 if pts >= 3 else 4 if pts == 2 else 3 if pts >= 0 else 2 if pts >= -2 else 1
    return grade, d


def cash_quality(card, q):
    """올해 영업현금흐름(연초부터 누적) ÷ 같은 기간 영업이익. 영업이익이 0 이하거나 자료가 없으면 None"""
    cf = pyval((card.get("_fin") or {}).get("cf")) or {}
    cfo = cf.get("cfo")
    if cfo is None or not q:
        return None
    m = re.search(r"(\d)Q(\d\d)$", str(q[-1].get("p") or ""))
    if not m:
        return None
    yr = m.group(2)
    ops = [r.get("op") for r in q if str(r.get("p") or "").endswith("Q" + yr)]
    if any(o is None for o in ops) or len(ops) != int(m.group(1)):
        return None
    tot = sum(ops)
    if tot <= 0:
        return None
    return round(cfo / tot, 2)


def valuation(card, px):
    """PER·PBR·배당수익률 (원화·달러 종목만, 발행주식 수가 있을 때)"""
    q = ((card.get("quarters") or {}).get("rows")) or []
    cur = (card.get("quarters") or {}).get("cur")
    sh = shares_of(card)
    out = {}
    if not px or px.get("u") != cur or cur not in UNIT:
        return out
    price = px.get("c")
    fin = card.get("_fin") or {}
    div = pyval(fin.get("div")) or {}
    rows = (div.get("rows") or {}).get("보통주") or []
    if rows and rows[0] and price and div.get("unit") in ("원", "달러", "USD"):
        dy = rows[0] / price * 100
        if dy <= 30:                                        # 그보다 크면 자료 오류로 보고 뺀다 (특별배당은 남는다)
            out["dy"] = round(dy, 2)
    if not sh or not price:
        return out
    mcap = price * sh                                       # 원 또는 달러
    out["mcap"] = round(mcap / UNIT[cur])                   # 카드와 같은 단위 (억원·백만달러)
    if len(q) >= 4 and all(r.get("ni") is not None for r in q[-4:]):
        ttm = sum(r["ni"] for r in q[-4:]) * UNIT[cur]
        if ttm > 0 and mcap / ttm >= 1:                     # PER 1 미만은 단위·주식 수 오류일 가능성이 커서 뺀다
            out["per"] = round(mcap / ttm, 1)
        else:
            out["deficit"] = 1
    bs = pyval(fin.get("bs")) or {}
    eq = bs.get("equity")
    if eq and eq > 0:
        out["pbr"] = round(mcap / (eq * UNIT[cur]), 2)
    return out


def grade_by_cuts(x, cuts):
    """cuts 오름차순 4개 → 1..5 (작을수록 1)"""
    return 1 + sum(1 for c in cuts if x > c)


HALF_LIFE = 10.0          # 공급망 신호: 10일 지나면 무게 절반


def fact_weight(f, now):
    """사실 하나의 무게: 신선도(반감기 10일) × 확인 정도(DART·여러 언론 1, 한 곳 보도 0.5)"""
    d = f.get("date") or (f.get("window_to") or "")[:10]
    try:
        age = (now.date() - dt.date.fromisoformat(d)).days
    except ValueError:
        return 0.0, d
    sure = 1.0 if (f.get("dart") or f.get("status") == "confirmed") else 0.5
    return sure * 0.5 ** (max(0, age) / HALF_LIFE), d


def signals(cos, now):
    """최근 30일 직접 표시 + 72시간 번짐: id → [호재, 악재, 번진 호재, 번진 악재] (건수)와
    무게를 단 값 id → {"w": [호재 무게, 악재 무게, 번진 호재, 번진 악재], "sd": 마지막 호재 날짜}"""
    out, wt = {}, {}
    cut = (now - dt.timedelta(days=SIGNAL_DAYS)).strftime("%Y-%m-%d")
    seen, sigs = set(), set()
    for path in ("data/digest.json", "data/digest_month.json"):
        d = load(ROOT / path, {}) or {}
        for facts in (d.get("chains") or {}).values():
            for f in facts:
                if f.get("id") in seen:
                    continue
                seen.add(f.get("id"))
                if (f.get("date") or (f.get("window_to") or "")[:10]) < cut or f.get("late") or f.get("state") == "denied":
                    continue
                w, day = fact_weight(f, now)
                for e in f.get("impact") or []:
                    co, dr = e.get("co"), e.get("dir")
                    if co in cos and dr in ("up", "down"):
                        s = out.setdefault(co, [0, 0, 0, 0])
                        s[0 if dr == "up" else 1] += 1
                        key = (co, dr, re.sub(r"\d", "", (f.get("text") or "")[:24]))      # 같은 소식 되풀이는 한 번만
                        if key in sigs:
                            continue
                        sigs.add(key)
                        x = wt.setdefault(co, {"w": [0.0, 0.0, 0.0, 0.0], "sd": ""})
                        x["w"][0 if dr == "up" else 1] += w
                        if dr == "up" and day > x["sd"]:
                            x["sd"] = day
    rad = load(ROOT / "data" / "radar.json", {}) or {}
    for it in rad.get("items") or []:
        for co, h in (it.get("hits") or {}).items():
            if co in cos and h and h[0] == 1 and h[1] in ("up", "down"):
                s = out.setdefault(co, [0, 0, 0, 0])
                s[2 if h[1] == "up" else 3] += 1
                x = wt.setdefault(co, {"w": [0.0, 0.0, 0.0, 0.0], "sd": ""})
                x["w"][2 if h[1] == "up" else 3] += 1.0
    return out, wt


def sig_grade(s, w=None):
    """w(무게)가 있으면 무게로, 없으면 건수로 (예전 방식)"""
    if w:                                                    # 방금 나온 확인된 사실 하나 = 1
        up, dn = w[0] + 0.5 * w[2], w[1] + 0.5 * w[3]
        if up + dn < 0.15:
            return 0                                         # 다 바랬다 (신호 없음)
        net = up - dn
        return 5 if net >= 1.0 else 4 if net > 0.15 else 3 if net >= -0.15 else 2 if net > -1.0 else 1
    if not s:
        return 0
    up, dn = s[0] + 0.5 * s[2], s[1] + 0.5 * s[3]
    if up == dn == 0:
        return 0
    net = up - dn
    return 5 if net >= 2 else 4 if net > 0 else 3 if net == 0 else 2 if net > -2 else 1


def series(cid):
    """주가 시계열 {d, c, b, ...} 또는 None. 긴 기록(data/prices/long, 약 3년)이 있으면 앞에 이어 붙인다 (tools/prices.py load_series)"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import prices as PR
    return PR.load_series(cid, ROOT)


def excess_between(p, b, i0, i1):
    """p·b(비교 지수) 의 i0 → i1 구간 초과 수익률 (%). 날짜를 맞춘다"""
    bm = dict(zip(b["d"], b["c"]))
    d0, d1 = p["d"][i0], p["d"][i1]
    if d0 not in bm or d1 not in bm or not p["c"][i0] or not bm[d0]:
        return None
    return ((p["c"][i1] / p["c"][i0]) - (bm[d1] / bm[d0])) * 100


def momentum(p, b, end=None, long=120, skip=20):
    """6-1 추세: end 기준 long 거래일 전 → skip 거래일 전 구간의 지수 대비 초과 수익률"""
    n = len(p["d"]) if end is None else end + 1
    if n <= long:
        return None
    return excess_between(p, b, n - 1 - long, n - 1 - skip)


def trend_grade(m6=None, x20=None):
    if m6 is not None:
        return grade_by_cuts(m6, (-20, -7, 7, 20))
    if x20 is not None:
        return grade_by_cuts(x20, (-10, -3, 3, 10))
    return 0


def since(p, b, day):
    """day 다음 거래일 종가 → 마지막 종가 지수 대비 등락(%)과 거래일 수"""
    i0 = next((i for i, x in enumerate(p["d"]) if x > day), None)
    if i0 is None:
        return None, None
    n = len(p["d"]) - 1 - i0
    if n <= 0:
        return 0.0, 0
    x = excess_between(p, b, i0, len(p["d"]) - 1)
    return (round(x, 1) if x is not None else None), n


def cycle_peaks(chains_ids):
    """산업 id → 판가 지표가 5년 중 높은 곳(80% 이상, 확장·둔화)에 있는 지표 이름 (가치 함정 보정)"""
    cy = load(ROOT / "data" / "cycle.json", {}) or {}
    out = {}
    for ind in (cy.get("ind") or {}).values():
        if not isinstance(ind, dict):
            continue
        if ind.get("pct") is None or ind["pct"] < 80 or ind.get("phase") not in ("확장", "둔화"):
            continue
        for ch, role in (ind.get("chains") or {}).items():
            if role == "price" and ch in chains_ids:
                out.setdefault(ch, []).append(ind.get("name") or "")
    return out


def ind_grades(chains, pcos, keys=("r20",)):
    """산업 모멘텀: keys(기본 20거래일) 등락 가운데값의 순위(여럿이면 평균) → 5등급, 산업별 가운데값, 20일 상승 종목 비율"""
    med, breadth = {}, {}
    for key in ("r20", "r60"):
        for c in chains:
            v = [pcos[x][key] for x in c.get("companies") or [] if x in pcos and pcos[x].get(key) is not None]
            if len(v) >= 3:
                med.setdefault(c["id"], {})[key] = statistics.median(v)
                if key == "r20":
                    breadth[c["id"]] = round(sum(1 for y in v if y > 0) / len(v) * 100)
    rank = {}
    for key in keys:
        have = [k for k in med if key in med[k]]
        order = sorted(have, key=lambda k: med[k][key])
        for i, k in enumerate(order):
            rank.setdefault(k, []).append(i / max(1, len(order) - 1))
    if keys == ("r20",):                                     # 예전과 똑같은 나눔 (35개 중 순위)
        order = sorted((k for k in med if "r20" in med[k]), key=lambda k: med[k]["r20"])
        grade = {k: 1 + min(4, i * 5 // max(1, len(order))) for i, k in enumerate(order)}
    else:
        grade = {k: 1 + min(4, int(statistics.fmean(v) * 5)) for k, v in rank.items()}
    return grade, {k: {kk: round(vv, 1) for kk, vv in v.items()} for k, v in med.items()}, breadth


def build(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    cos = load(ROOT / "config" / "companies.json", {})
    chains = (load(ROOT / "config" / "chains.json", {}) or {}).get("chains") or []
    px = (load(ROOT / "data" / "prices" / "index.json", {}) or {})
    pcos, bench = px.get("cos") or {}, px.get("bench") or {}
    member = {}
    for c in chains:
        for co in c.get("companies") or []:
            member.setdefault(co, []).append(c["id"])

    # 산업 모멘텀: 산업별 20거래일 등락 가운데값 → 35개 중 순위로 5등급
    ch_grade, ch_med, ch_breadth = ind_grades(chains, pcos)
    ch_r20 = {k: v["r20"] for k, v in ch_med.items() if "r20" in v}
    peaks = cycle_peaks({c["id"] for c in chains})

    sig, sigw = signals(cos, now)
    rows = {}
    for path in sorted(glob.glob(str(ROOT / "data" / "cards" / "*.json"))):
        card = load(path)
        if not isinstance(card, dict) or not card.get("id") or card["id"] not in cos:
            continue
        cid = card["id"]
        chs = member.get(cid, [])
        p = pcos.get(cid)
        r = {"mk": card.get("market") or "", "ch": chs}
        old = stale_quarters(((card.get("quarters") or {}).get("rows")) or [], now)
        if old:
            r["qold"] = old                                  # 재무 숫자가 옛 분기에 멈춤 → 재무·가치 등급 없음 (화면이 '자료 오래됨'으로 쓸 수 있게)
            r["g_fin"] = 0
        else:
            fg, fd = finance(card, chs)
            r.update(fd)
            r["g_fin"] = fg
            r.update(valuation(card, p))
        if p:
            r.update({"c": p.get("c"), "u": p.get("u"), "r5": p.get("r5"), "r20": p.get("r20"), "r60": p.get("r60")})
            hi, lo, c = p.get("hi"), p.get("lo"), p.get("c")
            if hi and lo and c and hi > lo:
                r["p52"] = round((c - lo) / (hi - lo) * 100)
                r["dh"] = round((c - hi) / hi * 100, 1)
            b = bench.get(p.get("b") or "")
            if b and p.get("r20") is not None and b.get("r20") is not None:
                r["x20"] = round(p["r20"] - b["r20"], 1)
        ps = series(cid) if p else None
        bs = series("_" + ps["b"]) if ps and ps.get("b") else None
        if ps and bs:
            m6 = momentum(ps, bs)
            if m6 is not None:
                r["m6"] = round(m6, 1)
        gs = [ch_grade[c] for c in chs if c in ch_grade]
        r["g_ind"] = round(sum(gs) / len(gs)) if gs else 0
        br = [ch_breadth[c] for c in chs if c in ch_breadth]
        if br:
            r["brd"] = round(sum(br) / len(br))
        r["g_trend"] = trend_grade(None, r.get("x20"))     # 6-1 추세(m6)는 성적표에서 나아지지 않아 참고로만
        s = sig.get(cid)
        if s:
            r["sig"] = s
        w = sigw.get(cid)
        r["g_sig"] = sig_grade(s, w["w"] if w else None)
        if w and w.get("sd"):
            r["sd"] = w["sd"]
            if ps and bs:
                qs, qd = since(ps, bs, w["sd"])
                if qs is not None:
                    r["qs"], r["qd"] = qs, qd
        pk = sorted({n for c in chs for n in peaks.get(c, [])})
        if pk:
            r["peak"] = pk[:2]
        rows[cid] = r

    # 현재가치: 같은 산업 PER 가운데값 대비 (산업에 PER 있는 종목이 5개 미만이면 같은 통화 시장 전체 가운데값)
    per_by_ch, per_by_u = {}, {}
    for cid, r in rows.items():
        if r.get("per"):
            per_by_u.setdefault(r.get("u"), []).append(r["per"])
            for c in r["ch"]:
                per_by_ch.setdefault(c, []).append(r["per"])
    for cid, r in rows.items():
        if r.get("per"):
            meds = [statistics.median(per_by_ch[c]) for c in r["ch"] if len(per_by_ch.get(c, [])) >= 5]
            base = statistics.median(meds) if meds else statistics.median(per_by_u.get(r.get("u")) or [r["per"]])
            ratio = r["per"] / base
            r["perx"] = round(ratio, 2)
            r["g_val"] = 5 if ratio <= 0.5 else 4 if ratio <= 0.8 else 3 if ratio <= 1.25 else 2 if ratio <= 2 else 1
            if r["g_val"] >= 4 and r.get("peak"):
                r["g_val"] = 3                              # 가치 함정 보정: 판가 고점권 산업의 낮은 PER
                r["trap"] = 1
        elif r.get("deficit"):
            r["g_val"] = 0
        else:
            r["g_val"] = 0

    for r in rows.values():
        have = {k: r["g_" + k] for k in WEIGHTS if r.get("g_" + k)}
        if len(have) >= 3:
            w = sum(WEIGHTS[k] for k in have)
            r["score"] = round(sum(WEIGHTS[k] * (g - 1) / 4 for k, g in have.items()) / w * 100)

    # 재무 v2 (tools/fin_v2.py): 템플릿별 재무 체력·가치 위치를 v1 옆에 나란히 둔다 (화면은 아직 v1)
    v2meta = None
    try:
        import fin_v2
        v2cards = {}
        for path in glob.glob(str(ROOT / "data" / "cards" / "*.json")):
            c = load(path)
            if isinstance(c, dict) and c.get("id") in rows:
                v2cards[c["id"]] = c
        v2, v2meta = fin_v2.build(v2cards, member, pcos, now, cfg=load(ROOT / "config" / "fin_v2.json", {}))
        for cid, x in v2.items():
            rows[cid]["v2"] = x
    except Exception as e:                                   # v2 가 실패해도 v1 조건 검색은 그대로 나간다
        print("재무 v2 계산 실패: %s" % e, file=sys.stderr)

    return {
        "v2": v2meta,
        "updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prices_at": px.get("updated"),
        "weights": WEIGHTS,
        "chain_r20": {k: round(v, 1) for k, v in ch_r20.items()},
        "chain_med": ch_med,
        "chain_breadth": ch_breadth,
        "rules": "2026-11-24",
        "rows": rows,
    }


def main(argv=None):
    res = build()
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, separators=(",", ":"))
    n = len(res["rows"])
    sc = sum(1 for r in res["rows"].values() if "score" in r)
    print(f"조건 검색 재료: {n}종목 (종합 점수 {sc}) → {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
