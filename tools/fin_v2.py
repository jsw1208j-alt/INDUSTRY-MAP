"""조건 검색 재무 v2 — 재무 체력 · 가치 위치 (설계안: 프로젝트 문서 '한다리_재무가치갈래_v2_설계안', 보고서 8~10쪽)

v1(tools/screen.py finance·valuation)을 그대로 두고 옆에 같이 계산한다. 화면이 바꿔 쓰기 전까지는 비교용이다.

무엇이 다른가
  · 업종 공통 컷(+50%, 15%, 부채비율 100/300%, CFO/OP 0.5, PER 0.8/1.25 …) 대신 '같은 템플릿·같은 산업 안 백분위'
  · 템플릿: 일반(G) · 수주형(O, 선수금·계약자산이 큰 회사) · 금융(F) · 리츠(R) · 적자 성장형(L)
    업종 이름이 아니라 재무제표 숫자로 나눈다 (조선·건설·방산·플랜트가 같은 구조라서)
  · 횡단면(CS: 같은 템플릿·산업 안 순위) + 시계열(TS: 자기 최근 12개 TTM 값 안 순위)
  · 소표본 보정: 산업 안 같은 템플릿이 n곳이면 CS = (n·산업 순위 + k·템플릿 전체 순위)/(n + k)
  · 흑자전환·적자·기저효과·영업외 손익 큼·변동 큼 은 점수가 아니라 표시(flags)
  · 모든 값은 최근 4분기 합(TTM). 4분기가 이어지지 않으면 만들지 않는다
  · 가치 위치: PER 대신 이익수익률 E/P(적자도 음수로 순위에 들어옴) + 경기조정 E/P + FCF 수익률,
    금융은 ROE 대비 P/B 잔차. 시가총액은 유통주식(자사주 제외), 우선주는 이익을 주식 수 비율로 나눠 보통주 몫만 쓴다

남은 숫자(RULES)는 결과를 보기 전에 정한 잠정값이다. screen_eval v2 검증을 통과하기 전에는 바꾸지 않는다.
규칙으로 계산한 상태 표시이고 앞으로의 주가를 말하지 않는다. 투자 추천이 아니다.
"""
import ast
import bisect
import datetime as dt
import math
import re
import statistics

RULES = {
    "version": "v2-2026-11-28",
    "k_shrink": 8,            # 소표본 보정 세기
    "min_group": 10,          # 템플릿 전체에 이만큼 없으면 그 지표는 순위를 매기지 않는다
    "ts_window": 12,          # 시계열 비교에 쓰는 자기 TTM 값 수
    "ts_min": 8,              # 이보다 적으면 시계열 없음
    "w_level": 0.5,           # 재무 체력 = 수준(횡단면) 0.5 + 개선 0.5  (동일 가중에서 시작)
    "order_ratio": 0.08,      # 수주형(O): 계약자산(미청구공사) / TTM 매출. 2026-11-28 첫 수집 750곳 분포(로그 밀도)의 골짜기 0.07~0.10 에서.
                              #   계약부채(선수금)까지 더해 보니 구독 소프트웨어·항공사(선수 수익)가 대거 들어와 계약자산만 쓴다
    "base_min": 0.02,         # 기저효과 표시: 1년 전 TTM 영업이익 절댓값 < 1년 전 TTM 매출 × 이 값
    "oneoff": 0.05,           # 영업외 손익 큼: |순이익 − 영업이익×(1−세율)| / 매출 > 이 값
    "sigma": 2.0,             # 변동 큼: 이번 분기 영업이익률이 자기 최근 12분기 평균 ± 이 배수 σ 밖
    "unexpl_min": 0.01,       #   그리고 평균과 1%p 넘게 다를 때만 (아주 안정적인 회사의 작은 흔들림은 빼려고)
    "stale_days": 365,        # 최신 분기 끝이 이보다 오래되면 계산하지 않는다
    "tax_fallback": {"KRW": 0.24, "USD": 0.21},   # 실효세율을 못 구할 때만 쓰는 근사 법정세율
    "ep_cycle_min_q": 12, "ep_cycle_max_q": 20,  # 경기조정 E/P: 최근 12~20분기 평균 순이익
    "runway_cap": 40,         # 현금 런웨이 상한(분기). FCF 가 플러스면 이 값
}
UNIT = {"KRW": 1e8, "USD": 1e6}

# 템플릿별 축과 지표 (방향 +1 = 클수록 좋음, −1 = 작을수록 좋음)
AXES = {
    "G": {"prof": [("opm", 1), ("roic", 1)], "cash": [("fcfm", 1), ("accr", -1)],
          "safe": [("ndebitda", -1), ("icov", 1)], "grow": [("revg", 1), ("opd", 1)]},
    "O": {"prof": [("opm_min", 1)], "cash": [("fcfm", 1)],
          "safe": [("debt_xadv", -1), ("ncash", 1)], "grow": [("revg", 1), ("opd", 1)]},
    "F": {"prof": [("roe", 1)], "safe": [("capr", 1)], "grow": [("nid", 1)]},
    "R": {"prof": [("ffom", 1)], "safe": [("ltv", -1)], "grow": [("revg", 1)]},
    "L": {"cash": [("runway", 1)], "grow": [("revg", 1), ("opd", 1)]},      # opd: 적자가 줄어드는 속도
}
TS_METRIC = {"G": "opm", "O": "opm", "R": "opm", "F": "ni", "L": "op"}     # 자기 과거와 비교하는 값
VAL = {"G": [("ep", 1), ("ep_cyc", 1), ("fcfy", 1)], "O": [("ep", 1), ("ep_cyc", 1), ("fcfy", 1)],
       "F": [("pbroe", 1), ("ep", 1)], "R": [("ep", 1), ("ffoy", 1)], "L": []}
LEVEL_AXES = ("prof", "cash", "safe")
TPL_NAME = {"G": "일반", "O": "수주형", "F": "금융", "R": "리츠", "L": "적자 성장형"}
FLAG_TEXT = {"turn": "흑자전환", "loss_turn": "적자전환", "loss": "영업손실(최근 4분기 합)", "base": "기저효과 주의",
             "oneoff": "영업외 손익 큼", "unexpl": "이번 분기 이익률 변동 큼(원인 확인)", "qold": "재무 숫자가 오래됨",
             "sh_issued": "발행주식 수로 계산(자사주 미반영)", "ni_total": "비지배지분 포함 순이익으로 계산",
             "lease_miss": "리스 상환액 못 찾음(FCF 과대 가능)", "ttm_mis": "현금흐름 TTM 기간이 실적과 다름",
             "ts_short": "자기 과거 비교 기록 부족", "ebitda_neg": "EBITDA 마이너스"}


def pyval(s):
    if not isinstance(s, str):
        return s
    try:
        return ast.literal_eval(s)
    except (ValueError, SyntaxError):
        return None


def qkey(p):
    m = re.fullmatch(r"([1-4])Q(\d\d)", str(p or ""))
    return (2000 + int(m.group(2)), int(m.group(1))) if m else None


def qend(p):
    k = qkey(p)
    if not k:
        return None
    return dt.date(k[0], k[1] * 3, 30 if k[1] in (2, 3) else 31)


def _next(k):
    return (k[0], k[1] + 1) if k[1] < 4 else (k[0] + 1, 1)


def quarters(card):
    """분기 실적: 긴 기록(_fin.qhist)이 화면용 5분기보다 길면 그것. 분기 이름 순서로 정렬, 같은 분기는 뒤의 것"""
    fin = pyval(card.get("_fin")) or {}
    h = pyval(fin.get("qhist"))
    q = ((card.get("quarters") or {}).get("rows")) or []
    rows = h if isinstance(h, list) and len(h) > len(q) else q
    by = {}
    for r in rows:
        if isinstance(r, dict) and qkey(r.get("p")):
            by[r["p"]] = r
    return sorted(by.values(), key=lambda r: qkey(r["p"]))


def ttm_series(q, field):
    """[(끝 분기 이름, 4분기 합)] — 4분기가 빈틈없이 이어지고 값이 다 있을 때만"""
    out = []
    for i in range(3, len(q)):
        w = q[i - 3:i + 1]
        ks = [qkey(r["p"]) for r in w]
        if any(_next(ks[j]) != ks[j + 1] for j in range(3)):
            continue
        vs = [r.get(field) for r in w]
        if any(v is None for v in vs):
            continue
        out.append((w[-1]["p"], sum(vs)))
    return out


def _at(series, p):
    return next((v for k, v in series if k == p), None)


def _ago(p, n=4):
    k = qkey(p)
    if not k:
        return None
    y, qq = k
    for _ in range(n):
        y, qq = (y, qq - 1) if qq > 1 else (y - 1, 4)
    return "%dQ%02d" % (qq, y % 100)


def _div(a, b):
    return None if a is None or b in (None, 0) else a / b


def own_pct(hist, cur):
    """자기 과거 값들(hist, cur 포함) 안에서 cur 의 순위 백분위 (0~100)"""
    if cur is None or len(hist) < 1:
        return None
    lo = sum(1 for x in hist if x < cur)
    eq = sum(1 for x in hist if x == cur)
    return (lo + 0.5 * eq) / len(hist) * 100


def shares_used(fin, card):
    """(보통주 수, 보통주 몫 비율, 표시) — 유통주식 우선. 없으면 기업 카드 발행주식 수(v1 방식)"""
    sh = pyval(fin.get("shares")) or {}
    if sh.get("common"):
        if sh.get("outstanding"):                       # SEC: 이미 자사주를 뺀 유통 주식
            c = sh["common"]
        elif sh.get("common_float"):
            c = sh["common_float"]
        else:
            c = sh["common"] - (sh.get("common_treasury") or 0)
        p = sh.get("pref_float") or sh.get("pref") or 0
        return c, (c / (c + p) if c + p else 1.0), None
    for row in (card.get("stock") or {}).get("rows") or []:
        if len(row) >= 2 and "발행주식" in row[0]:
            m = re.search(r"보통\s*([\d,]+)", row[1]) or re.search(r"([\d,]{5,})\s*주?", row[1])
            if m:
                return float(m.group(1).replace(",", "")), 1.0, "sh_issued"
    return None, None, None


def metrics(card, chains, px, now=None, cid=None, cfg=None):
    """한 회사의 v2 재료: {"tpl", "m": 지표, "ts": 시계열 백분위, "v": 가치 지표, "flags", "p": 기준 분기}"""
    now = now or dt.date.today()
    if isinstance(now, dt.datetime):
        now = now.date()
    fin = pyval(card.get("_fin")) or {}
    cur = (card.get("quarters") or {}).get("cur") or fin.get("cur")
    q = quarters(card)
    out = {"flags": [], "m": {}, "ts": {}, "v": {}}
    if len(q) < 4:
        return None
    last = q[-1]["p"]
    end = qend(last)
    if end and (now - end).days > RULES["stale_days"]:
        out["flags"].append("qold")
        out["p"] = last
        return out
    out["p"] = last
    S = {f: ttm_series(q, f) for f in ("rev", "op", "ni")}
    rev, op, ni = (_at(S[f], last) for f in ("rev", "op", "ni"))
    if rev is None and op is None:
        return None
    a4 = _ago(last)
    rev4, op4, ni4 = (_at(S[f], a4) for f in ("rev", "op", "ni"))
    bs = pyval(fin.get("bs")) or {}
    bx = pyval(fin.get("bs_x")) or {}
    tt = pyval(fin.get("ttm")) or {}
    if tt and tt.get("end") != last:
        out["flags"].append("ttm_mis")
        tt = {}
    assets, liab, equity, cash_v = bs.get("assets"), bs.get("liab"), bs.get("equity"), bs.get("cash")
    cash = cash_v or 0
    debt, lease = bx.get("debt"), bx.get("lease_liab") or 0
    cl, ca = bx.get("contract_liab") or 0, bx.get("contract_asset") or 0
    m = out["m"]

    # 템플릿
    cfg = cfg or {}
    tpl = "G"
    if "reit" in chains or cid in (cfg.get("R") or []):
        tpl = "R"
    if tpl == "G":
        fl = cfg.get("F") or {}
        groups = fl.items() if isinstance(fl, dict) else [(None, fl)]
        for g, ids in groups:                           # 은행·보험·증권·카드 (config/fin_v2.json)
            if cid in ids:
                tpl = "F"
                if g:
                    out["grp"] = g                      # 순위는 이 하위 묶음 안에서 먼저
                break
    if tpl == "G" and rev and rev > 0 and ca / rev >= RULES["order_ratio"]:
        tpl = "O"
    if tpl == "G":
        ops = [v for _, v in S["op"]][-4:]
        if len(ops) >= 2 and all(v < 0 for v in ops):
            tpl = "L"
    out["tpl"] = tpl
    if rev and rev > 0:
        m["ord"] = round(ca / rev, 4)                   # 수주형 기준값을 정할 분포 재료

    # 세율
    t = None
    if tt.get("tax") is not None and tt.get("pretax") and tt["pretax"] > 0:
        t = min(0.4, max(0.0, tt["tax"] / tt["pretax"]))
    if t is None:
        t = RULES["tax_fallback"].get(cur, 0.25)

    # 수익성·성장
    if rev and rev > 0 and op is not None:
        m["opm"] = op / rev
    if rev4 and rev4 > 0:
        if rev is not None:
            m["revg"] = rev / rev4 - 1
        if op is not None and op4 is not None:
            m["opd"] = (op - op4) / rev4                # 영업이익 변화 ÷ 1년 전 매출 (기저효과 없음)
            if abs(op4) < RULES["base_min"] * rev4:
                out["flags"].append("base")
    eq_all = equity if equity and equity > 0 else None
    if op is not None and debt is not None and eq_all:
        ic = eq_all + debt + lease - cash
        if ic > 0:
            m["roic"] = op * (1 - t) / ic
    dna = tt.get("dna")
    if debt is not None and op is not None and dna is not None:
        ebitda = op + dna
        if ebitda > 0:
            m["ndebitda"] = (debt + lease - cash) / ebitda
        else:
            out["flags"].append("ebitda_neg")
    ie = tt.get("int_exp") if tt.get("int_exp") and tt["int_exp"] > 0 else tt.get("int_paid")
    if op is not None and ie and ie > 0:
        m["icov"] = op / ie                             # 이자비용 줄이 없으면(한국 다수) 이자 지급액으로

    # 현금
    fcf = None
    if tt.get("cfo") is not None and tt.get("capex") is not None:
        fcf = tt["cfo"] - tt["capex"] - (tt.get("capex_int") or 0) - (tt.get("lease_pay") or 0)
        if tt.get("int_cls") == "fin":
            fcf -= tt.get("int_paid") or 0              # 이자를 재무활동에 둔 회사는 빼서 영업 기준으로 맞춘다
        if tt.get("lease_pay") is None and lease > 0 and fin.get("src") == "dart":   # 미국 운용리스는 원래 영업현금흐름 안
            out["flags"].append("lease_miss")
        if rev and rev > 0:
            m["fcfm"] = fcf / rev
        m["fcf"] = fcf
    if ni is not None and tt.get("cfo") is not None and assets:
        m["accr"] = (ni - tt["cfo"]) / assets
    if fcf is not None and cash_v is not None:
        m["runway"] = RULES["runway_cap"] if fcf >= 0 else min(RULES["runway_cap"], cash_v / (-fcf / 4))

    # 수주형·금융·리츠
    if tpl == "O":
        r8 = q[-8:]
        s_op = sum(r.get("op") or 0 for r in r8)
        s_rev = sum(r.get("rev") or 0 for r in r8)
        if len(r8) == 8 and s_rev > 0 and m.get("opm") is not None:
            m["opm_min"] = min(m["opm"], s_op / s_rev)  # 공정률 착시 방지: TTM 과 2년 평균 중 낮은 쪽
        elif m.get("opm") is not None:
            m["opm_min"] = m["opm"]
        if liab is not None and eq_all:
            m["debt_xadv"] = (liab - cl) / eq_all       # 선수금(계약부채)을 뺀 부채비율
        if debt is not None and assets:
            m["ncash"] = (cash - debt) / assets
    ni_p = tt.get("ni_parent")
    if ni_p is None:
        ni_p = ni
        if ni is not None and fin.get("src") == "dart":
            out["flags"].append("ni_total")
    eq_p = bx.get("equity_parent") or eq_all
    if ni_p is not None and eq_p and eq_p > 0:
        m["roe"] = ni_p / eq_p
    if equity is not None and assets:
        m["capr"] = equity / assets
    if ni is not None and ni4 is not None and eq_p and eq_p > 0:
        m["nid"] = (ni - ni4) / eq_p
    if ni is not None and dna is not None and rev and rev > 0:
        m["ffom"] = (ni + dna) / rev
    if debt is not None and assets:
        m["ltv"] = debt / assets

    # 표시(flags)
    qs = {r["p"]: r for r in q}
    yq = qs.get(_ago(last))
    lop, yop = q[-1].get("op"), (yq or {}).get("op")
    if lop is not None and yop is not None:
        if lop > 0 >= yop:
            out["flags"].append("turn")
        elif lop < 0 < yop:
            out["flags"].append("loss_turn")
    if op is not None and op < 0:
        out["flags"].append("loss")
    if ni is not None and op is not None and rev and rev > 0 and abs(ni - op * (1 - t)) / rev > RULES["oneoff"]:
        out["flags"].append("oneoff")
    qm = [r["op"] / r["rev"] for r in q[-13:-1] if r.get("op") is not None and r.get("rev") and r["rev"] > 0]
    if len(qm) >= RULES["ts_min"] and q[-1].get("rev") and q[-1]["rev"] > 0 and q[-1].get("op") is not None:
        mu, sd = statistics.fmean(qm), statistics.pstdev(qm)
        x = q[-1]["op"] / q[-1]["rev"]
        if abs(x - mu) > max(RULES["sigma"] * sd, RULES["unexpl_min"]):
            out["flags"].append("unexpl")

    # 시계열: 자기 최근 12개 TTM 값 안 순위
    key = TS_METRIC[tpl]
    if key == "opm":
        hist = [o / _at(S["rev"], p) for p, o in S["op"] if _at(S["rev"], p) and _at(S["rev"], p) > 0]
        curv = m.get("opm")
    else:
        hist = [v for _, v in S[key]]
        curv = {"ni": ni, "op": op}[key]
    hist = hist[-RULES["ts_window"]:]
    if len(hist) >= RULES["ts_min"] and curv is not None:
        out["ts"][key] = own_pct(hist, curv)
    else:
        out["flags"].append("ts_short")

    # 가치 위치
    price = (px or {}).get("c")
    if price and (px or {}).get("u") == cur and cur in UNIT:
        c, frac, how = shares_used(fin, card)
        if c:
            if how:
                out["flags"].append(how)
            mcap = price * c / UNIT[cur]               # 카드 단위 (억원·백만달러), 보통주만
            v = out["v"]
            v["mcap"] = round(mcap)
            out["frac"] = round(frac, 4)
            if ni_p is not None:
                v["ep"] = ni_p * frac / mcap
            nq = [r.get("ni") for r in q[-RULES["ep_cycle_max_q"]:]]
            nq = [x for x in nq if x is not None]
            if len(nq) >= RULES["ep_cycle_min_q"]:
                v["ep_cyc"] = statistics.fmean(nq) * 4 * frac / mcap
                v["ep_cyc_q"] = len(nq)
            if fcf is not None:
                v["fcfy"] = fcf * frac / mcap
            if ni is not None and dna is not None:
                v["ffoy"] = (ni + dna) * frac / mcap
            if eq_p and eq_p > 0:
                v["pb"] = mcap / (eq_p * frac)
    return out


def pct_map(pairs):
    """[(id, 값)] → {id: 순위 백분위 0~100} (같은 값은 가운데 순위)"""
    vals = sorted(v for _, v in pairs)
    n = len(vals)
    out = {}
    for cid, v in pairs:
        lo, hi = bisect.bisect_left(vals, v), bisect.bisect_right(vals, v)
        out[cid] = (lo + 0.5 * (hi - lo)) / n * 100
    return out


def cs_scores(items, member, metric, direction, tpl, source="m"):
    """템플릿 tpl 안에서 metric 의 횡단면 백분위 (소표본 보정). {id: 0~100}"""
    pairs = [(cid, it[source][metric]) for cid, it in items.items()
             if it.get("tpl") == tpl and it[source].get(metric) is not None and math.isfinite(it[source][metric])]
    if len(pairs) < RULES["min_group"]:
        return {}
    p_all = pct_map(pairs)
    val = dict(pairs)
    by_ch = {}
    for cid in val:
        for c in member.get(cid, []):
            by_ch.setdefault(c, []).append((cid, val[cid]))
    p_ch = {c: pct_map(v) for c, v in by_ch.items()}
    k = RULES["k_shrink"]
    out = {}
    for cid in val:
        xs = []
        for c in member.get(cid, []):
            n = len(by_ch.get(c, []))
            if n:
                xs.append((n * p_ch[c][cid] + k * p_all[cid]) / (n + k))
        s = statistics.fmean(xs) if xs else p_all[cid]
        out[cid] = s if direction > 0 else 100 - s
    return out


def pb_roe_residual(items):
    """금융(F): log(P/B) 를 ROE 에 회귀한 선보다 얼마나 아래인가 (+ 클수록 상대적으로 쌈). v['pbroe'] 에 넣는다"""
    pts = [(cid, it["m"]["roe"], math.log(it["v"]["pb"])) for cid, it in items.items()
           if it.get("tpl") == "F" and it["m"].get("roe") is not None and (it["v"].get("pb") or 0) > 0]
    if len(pts) < RULES["min_group"]:
        return
    xs, ys = [p[1] for p in pts], [p[2] for p in pts]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    for cid, x, y in pts:
        items[cid]["v"]["pbroe"] = -(y - (a + b * x))


def grade_of(scores):
    """{id: 점수} → {id: 1~5} (전체 분포의 20/40/60/80 백분위)"""
    p = pct_map(list(scores.items()))
    return {cid: 1 + min(4, int(v / 20)) for cid, v in p.items()}


def score_all(items, member, need_axes=None):
    """items: {id: metrics()} → 각 항목에 fin(재무 체력 0~100)·val(가치 위치 0~100)·등급·축별 점수를 채운다.
    need_axes: 수준 점수에 필요한 축 수 (기본: 템플릿 축 중 2개). 과거 재현(screen_eval_v2)은 손익만 있어 1"""
    pb_roe_residual(items)
    member = {cid: ([it["grp"]] if it.get("grp") else member.get(cid, [])) for cid, it in items.items()}
    cs = {}
    for tpl, axes in AXES.items():
        for ax, mets in axes.items():
            for met, d in mets:
                for cid, s in cs_scores(items, member, met, d, tpl).items():
                    cs.setdefault(cid, {})[met] = s
    vcs = {}
    for tpl, mets in VAL.items():
        for met, d in mets:
            for cid, s in cs_scores(items, member, met, d, tpl, source="v").items():
                vcs.setdefault(cid, {})[met] = s
    fin_s, val_s = {}, {}
    for cid, it in items.items():
        tpl = it.get("tpl")
        if not tpl:
            continue
        c = cs.get(cid, {})
        axes = {}
        for ax, mets in AXES[tpl].items():
            xs = [c[mt] for mt, _ in mets if mt in c]
            if xs:
                axes[ax] = statistics.fmean(xs)
        it["axes"] = {k: round(v) for k, v in axes.items()}
        it["cs"] = {k: round(v) for k, v in c.items()}
        lv = [axes[a] for a in LEVEL_AXES if a in axes]
        need = need_axes or min(2, sum(1 for a in LEVEL_AXES if a in AXES[tpl]))
        level = statistics.fmean(lv) if len(lv) >= need and lv else None
        dparts = []
        if it["ts"]:
            dparts.append(statistics.fmean(it["ts"].values()))
        if "grow" in axes:
            dparts.append(axes["grow"])
        delta = statistics.fmean(dparts) if dparts else None
        if level is not None and delta is not None:
            fin_s[cid] = RULES["w_level"] * level + (1 - RULES["w_level"]) * delta
        elif level is not None:                         # 개선(시계열·성장)이 없으면 수준만, 표시를 붙인다
            fin_s[cid] = level
            it["partial"] = 1                           # 수준(축 2개 이상)이 없으면 점수를 매기지 않는다
        it["L"] = None if level is None else round(level)
        it["D"] = None if delta is None else round(delta)
        vc = vcs.get(cid, {})
        if vc:
            it["vcs"] = {k: round(v) for k, v in vc.items()}
            val_s[cid] = statistics.fmean(vc.values())
    fg, vg = grade_of(fin_s) if fin_s else {}, grade_of(val_s) if val_s else {}
    for cid, it in items.items():
        if cid in fin_s:
            it["fin"], it["g_fin"] = round(fin_s[cid]), fg[cid]
        if cid in val_s:
            it["val"], it["g_val"] = round(val_s[cid]), vg[cid]
    return items


def compact(it):
    """screen.json 에 넣을 모양 (숫자는 짧게)"""
    def r4(x):
        return None if x is None else float("%.4g" % x)
    out = {k: it[k] for k in ("tpl", "p", "fin", "g_fin", "val", "g_val", "L", "D", "axes", "cs", "vcs", "partial", "frac")
           if it.get(k) is not None}
    if it.get("m"):
        out["m"] = {k: r4(v) for k, v in it["m"].items()}
    if it.get("v"):
        out["v"] = {k: (v if k in ("mcap", "ep_cyc_q") else r4(v)) for k, v in it["v"].items()}
    if it.get("ts"):
        out["ts"] = {k: round(v) for k, v in it["ts"].items()}
    if it.get("flags"):
        out["flags"] = it["flags"]
    return out


def dist(items):
    """잠정 기준값을 정할 분포: 수주형 판별 비율의 분위수"""
    xs = sorted(it["m"]["ord"] for it in items.values() if it and it.get("m", {}).get("ord") is not None)
    if len(xs) < 10:
        return {}
    qs = {str(p): round(xs[min(len(xs) - 1, int(len(xs) * p / 100))], 3) for p in (50, 75, 80, 85, 90, 95)}
    return {"ord": qs, "n": len(xs)}


def build(cards, member, prices, now=None, cfg=None, need_axes=None):
    """cards: {id: 카드}, member: {id: [산업]}, prices: {id: 가격 요약}, cfg: config/fin_v2.json → ({id: compact v2}, 요약)"""
    items = {}
    for cid, card in cards.items():
        it = metrics(card, member.get(cid, []), prices.get(cid), now, cid=cid, cfg=cfg)
        if it:
            items[cid] = it
    score_all({k: v for k, v in items.items() if v.get("tpl")}, member, need_axes)
    tc = {}
    for it in items.values():
        if it.get("tpl"):
            tc[it["tpl"]] = tc.get(it["tpl"], 0) + 1
    meta = {"rules": RULES, "templates": tc, "tpl_name": TPL_NAME, "flag_text": FLAG_TEXT, "dist": dist(items),
            "scored": sum(1 for it in items.values() if it.get("fin") is not None),
            "valued": sum(1 for it in items.values() if it.get("val") is not None)}
    return {cid: compact(it) for cid, it in items.items()}, meta
