"""조건 검색 재료 → data/screen.json (개인판 2 '조건 검색' 화면)

이미 모아 둔 자료만으로 종목마다 다섯 갈래 등급을 매긴다. 새로 받는 것은 없다.

  재무현황   기업 카드의 최근 분기 실적(DART·SEC): 영업이익 증감(전년 같은 분기), 흑자전환·적자, 영업이익률, 부채비율
  현재가치   주가 × 발행주식 수 ÷ 최근 4분기 순이익(PER)을 같은 산업 종목들의 PER 가운데값과 견준다
  업종 모멘텀 그 종목이 속한 산업(35개)의 최근 20거래일 등락 가운데값이 35개 산업 중 몇 번째인가
  주가 흐름   최근 20거래일 등락에서 같은 기간 비교 지수(코스피·코스닥·S&P500 등) 등락을 뺀 값
  공급망 신호 최근 30일 팩트 요약에서 그 회사에 붙은 호재·악재 표시(직접) + 최근 72시간 공급망으로 번져 온 방향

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


def signals(cos, now):
    """최근 30일 직접 표시 + 72시간 번짐: id → [호재, 악재, 번진 호재, 번진 악재]"""
    out = {}
    cut = (now - dt.timedelta(days=SIGNAL_DAYS)).strftime("%Y-%m-%d")
    seen = set()
    for path in ("data/digest.json", "data/digest_month.json"):
        d = load(ROOT / path, {}) or {}
        for facts in (d.get("chains") or {}).values():
            for f in facts:
                if f.get("id") in seen:
                    continue
                seen.add(f.get("id"))
                if (f.get("date") or (f.get("window_to") or "")[:10]) < cut or f.get("late") or f.get("state") == "denied":
                    continue
                for e in f.get("impact") or []:
                    co, dr = e.get("co"), e.get("dir")
                    if co in cos and dr in ("up", "down"):
                        s = out.setdefault(co, [0, 0, 0, 0])
                        s[0 if dr == "up" else 1] += 1
    rad = load(ROOT / "data" / "radar.json", {}) or {}
    for it in rad.get("items") or []:
        for co, h in (it.get("hits") or {}).items():
            if co in cos and h and h[0] == 1 and h[1] in ("up", "down"):
                s = out.setdefault(co, [0, 0, 0, 0])
                s[2 if h[1] == "up" else 3] += 1
    return out


def sig_grade(s):
    if not s:
        return 0
    up, dn = s[0] + 0.5 * s[2], s[1] + 0.5 * s[3]
    if up == dn == 0:
        return 0
    net = up - dn
    return 5 if net >= 2 else 4 if net > 0 else 3 if net == 0 else 2 if net > -2 else 1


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
    ch_r20 = {}
    for c in chains:
        v = [pcos[x]["r20"] for x in c.get("companies") or [] if x in pcos and pcos[x].get("r20") is not None]
        if len(v) >= 3:
            ch_r20[c["id"]] = statistics.median(v)
    ranked = sorted(ch_r20, key=lambda k: ch_r20[k])
    ch_grade = {k: 1 + min(4, i * 5 // max(1, len(ranked))) for i, k in enumerate(ranked)}

    sig = signals(cos, now)
    rows = {}
    for path in sorted(glob.glob(str(ROOT / "data" / "cards" / "*.json"))):
        card = load(path)
        if not isinstance(card, dict) or not card.get("id") or card["id"] not in cos:
            continue
        cid = card["id"]
        chs = member.get(cid, [])
        p = pcos.get(cid)
        r = {"mk": card.get("market") or "", "ch": chs}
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
        gs = [ch_grade[c] for c in chs if c in ch_grade]
        r["g_ind"] = round(sum(gs) / len(gs)) if gs else 0
        r["g_trend"] = grade_by_cuts(r["x20"], (-10, -3, 3, 10)) if r.get("x20") is not None else 0
        s = sig.get(cid)
        if s:
            r["sig"] = s
        r["g_sig"] = sig_grade(s)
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
        elif r.get("deficit"):
            r["g_val"] = 0
        else:
            r["g_val"] = 0

    for r in rows.values():
        have = {k: r["g_" + k] for k in WEIGHTS if r.get("g_" + k)}
        if len(have) >= 3:
            w = sum(WEIGHTS[k] for k in have)
            r["score"] = round(sum(WEIGHTS[k] * (g - 1) / 4 for k, g in have.items()) / w * 100)

    return {
        "updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prices_at": px.get("updated"),
        "weights": WEIGHTS,
        "chain_r20": {k: round(v, 1) for k, v in ch_r20.items()},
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
