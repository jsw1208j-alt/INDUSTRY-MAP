"""조건 검색 재무 v2 검증: v2(tools/fin_v2.py)가 v1 보다 나은가 → data/screen_eval_v2.json

screen_eval.py 와 같은 날짜·같은 수익률(다음 거래일 종가에 사서 20거래일 뒤, 지수 대비)로 v1·v2 등급을 나란히 잰다.

과거로 돌아가 다시 만들 수 있는 것만 잰다 (그날 알 수 있었던 자료만)
  · 분기 손익(_fin.qhist): 그 값의 공시 접수일(f)이 그날보다 앞선 분기만. f 가 없으면 쓰지 않는다
    (HEF-T01 F-007: 예전엔 분기 끝 + 45일로 짐작했는데, 늦게 낸 공시·정정 값이 과거로 들어갈 수 있었다)
  · 지금 시점 값 하나뿐인 것은 지운다: 현금흐름 TTM(FCF·발생액), 차입금·선수금(bs_x), 재무상태(bs)
    → v2 재무 체력은 '수익성 + 개선(자기 과거 대비·성장)' 부분, 수주형 판별은 못 함(일반으로)
    → v2 가치 위치는 E/P·경기조정 E/P. 주식 수는 지금 값이라 그 사이 자사주 소각·증자만큼 오차가 있다
  · 현금흐름·재무상태 부분은 tools/fin_snap.py 가 매주 쌓는 기록이 몇 달 차면 같은 방식으로 잰다

잰 값 (기준은 결과를 보기 전에 정했다)
  · 스프레드: 상위(4·5등급) 평균 − 하위(1·2등급) 평균 / IC: 등급과 수익률의 순위 상관 — screen_eval 과 같음
  · 업종 중립 IC: 수익률에서 그 회사 산업들의 그날 가운데값을 빼고 잰 IC (업종 장세가 섞이지 않게)
  · 겹치지 않는 날짜(20거래일 간격)만의 평균 IC 와 t 값, 그 표본으로 '우연과 구별되는 최소 IC'(2σ/√n)
  · 블록 부트스트랩(2개 날짜 = 20거래일 묶음, 2,000번) 95% 구간 — 겹치는 표본을 독립으로 세지 않게
  · 단조성: 등급 1→5 평균이 올라가는 단계 수 (0~4)
  · v2 − v1: 같은 날짜, 둘 다 등급이 있는 같은 종목들만으로 잰 업종 중립 IC 의 차이 평균과 그 95% 구간
    (v1·v2 가 등급을 매기는 회사 수가 달라서, 따로 잰 IC 를 그대로 빼면 공정하지 않다)

판정 (v2 를 화면에 쓸지)
  · 'v2 가 낫다 (확인)'     : 차이 구간 아래끝 > 0
  · 'v2 가 v1 이상 (증명 전)': 차이 평균 ≥ 0, 단조성 단계 v2 ≥ v1, v2 가 '거꾸로' 아님
  · 'v2 가 v1 보다 못함'     : 그 밖
  3년치(겹치지 않는 날짜 30여 개)로는 작은 차이를 증명할 수 없다. 기록이 쌓이면 같은 규칙으로 다시 잰다.
규칙으로 계산한 과거 기록이고 앞으로의 수익을 말하지 않는다. 투자 추천이 아니다.

  python tools/screen_eval_v2.py
"""
import datetime as dt
import json
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fin_v2  # noqa: E402
import pit_shares as PS  # noqa: E402
import screen  # noqa: E402
import screen_eval as E  # noqa: E402

OUT = ROOT / "data" / "screen_eval_v2.json"
BOOT = 2000
BLOCK = 2                     # 20거래일 수익률 구간이 10거래일 간격 날짜 2개와 겹친다
GROUPS = {"fin_v1": "재무 체력 v1 (현금 질 빼고, 지금 쓰는 것)", "fin_v2": "재무 체력 v2 (손익 부분)",
          "val_v1": "가치 v1 · PER 업종 대비 (지금 쓰는 것)", "val_v2": "가치 위치 v2 · E/P·경기조정 E/P"}
PAIRS = (("fin_v2", "fin_v1"), ("val_v2", "val_v1"))


HOLD = {}      # 가치 축 보류 사유별 (종목×날짜) 수


def pit_card(card, day, adj=None):
    """day 종가 때 알 수 있었던 분기만 남기고, 지금 시점 값(현금흐름 TTM·차입금·재무상태)은 지운다.
    adj: day 의 수정주가 (시점 가격 원장 경로용)"""
    q = E.FL.as_of(E.FL.book_cached(), card.get("id"), day, why=E.FIN_HOLD)   # HEF-T01 F-007: 판본 원장에서 그날 판본만
    fin = dict(screen.pyval(card.get("_fin")) or {}, qhist=q, ttm=None, bs_x=None, bs=None)
    # HEF-T01 F-003: 주식 수는 그날까지 공시된 값 × 가격 기준 계수 (pit_shares.basis). 입증 못 하면 지워서 가치 위치를 매기지 않음.
    # 카드 '주식' 표(stock.rows, 지금 발행주식 수)로 대신 채우는 길도 막는다
    b = PS.at(card.get("id"), day, adj=adj)
    if not b["ok"]:
        fin["shares"] = None
        HOLD[b["why"]] = HOLD.get(b["why"], 0) + 1
    else:
        # 주식 종류는 그날까지 공시된 주식 수 이력(shares_hist 의 그 행)만 본다. 지금 카드의 우선주 여부로 판정하지 않는다
        # (재감사 v1.3 003-future-preferred: 나중에 우선주가 생기면 과거 적격성이 바뀌었다). 이력에 종류 정보가 없으면 보류.
        pref = b.get("pref")
        if pref is None:
            fin["shares"] = None
            HOLD["PIT_SHARE_CLASS_UNAVAILABLE"] = HOLD.get("PIT_SHARE_CLASS_UNAVAILABLE", 0) + 1
        else:
            fin["shares"] = {"common": b["n"], "outstanding": True, "pref": pref}
    return dict(card, quarters=dict(card.get("quarters") or {}, rows=q[-5:]), _fin=fin, stock=None)


def routed_ids(member, cfg):
    """리츠(산업 'reit' 소속)·금융(config/fin_v2.json F·R 목록) 회사. fin_v2 가 지금 소속으로 템플릿(R·F)을 정하는데
    과거 소속 이력이 없어(chains.json 은 2026-11-05 부터) 과거 검증에서는 템플릿을 증명할 수 없다 → 전용 모형 승인 전 보류.
    (T01 PIT-INDUSTRY-ROUTING: 지금 업종을 주면 과거 템플릿이 G↔R 로 바뀌었다)"""
    out = {c for c, chs in member.items() if "reit" in chs}
    out |= set(cfg.get("R") or [])
    fl = cfg.get("F") or {}
    for ids in (fl.values() if isinstance(fl, dict) else [fl]):
        out |= set(ids or [])
    return out


def v2_grades(day, P, cards, member, cfg):
    """{fin_v2: {종목: 등급}, val_v2: {…}}"""
    pc, px = {}, {}
    routed = routed_ids(member, cfg)
    for cid, card in cards.items():
        i = P.at(cid, day)
        if i is None:
            continue
        if cid in routed:                                   # HEF-T01 C09 · T02 ROUTED_PENDING: 업종 소속으로 템플릿이 갈리는 회사
            HOLD["ROUTED_PENDING_INDUSTRY"] = HOLD.get("ROUTED_PENDING_INDUSTRY", 0) + 1
            continue
        s = P.p[cid]
        pc[cid] = pit_card(card, day, adj=s["c"][i])
        px[cid] = {"c": s["c"][i], "u": s.get("u")}
    out, _ = fin_v2.build(pc, member, px, now=dt.date.fromisoformat(day), cfg=cfg, need_axes=1)
    return {"fin_v2": {c: x["g_fin"] for c, x in out.items() if x.get("g_fin")},
            "val_v2": {c: x["g_val"] for c, x in out.items() if x.get("g_val")}}


def neutral(fwd, member):
    """{종목: 수익률} → 그 회사 산업들의 가운데값을 뺀 수익률"""
    by = {}
    for cid, f in fwd.items():
        for c in member.get(cid, []):
            by.setdefault(c, []).append(f)
    med = {c: statistics.median(v) for c, v in by.items() if len(v) >= 3}
    out = {}
    for cid, f in fwd.items():
        ms = [med[c] for c in member.get(cid, []) if c in med]
        if ms:
            out[cid] = f - statistics.fmean(ms)
    return out


def block_boot(xs, reps=BOOT, block=BLOCK, seed=7):
    """평균의 95% 구간 (이어진 날짜 block 개씩 묶어 뽑는다)"""
    n = len(xs)
    if n < 2 * block:
        return None
    rnd = random.Random(seed)
    starts = list(range(n - block + 1))
    ms = []
    for _ in range(reps):
        s = []
        while len(s) < n:
            k = rnd.choice(starts)
            s.extend(xs[k:k + block])
        ms.append(statistics.fmean(s[:n]))
    ms.sort()
    return [round(ms[int(reps * 0.025)], 4), round(ms[int(reps * 0.975) - 1], 4)]


def mono_steps(by_grade):
    m = [by_grade.get(str(g), {}).get("mean") for g in range(1, 6)]
    return sum(1 for a, b in zip(m, m[1:]) if a is not None and b is not None and b > a)


def summarize(rows, pooled):
    sp = [r["spread"] for r in rows]
    ics = [r["ic"] for r in rows if r["ic"] is not None]
    nics = [r["nic"] for r in rows if r["nic"] is not None]
    ind = [r["nic"] for r in rows[::2] if r["nic"] is not None]       # 20거래일 간격 = 겹치지 않는 날짜
    by_grade = {str(g): {"n": len(x), "mean": round(statistics.fmean(x), 2)} for g, x in pooled.items() if x}
    v = E.verdict(sp) if rows else "none"
    out = {"dates": len(rows), "v": v, "text": E.TEXT[v],
           "spread": round(statistics.fmean(sp), 2) if sp else None,
           "pos": round(sum(1 for x in sp if x > 0) / len(sp) * 100) if sp else None,
           "ic": round(statistics.fmean(ics), 4) if ics else None,
           "nic": round(statistics.fmean(nics), 4) if nics else None,
           "nic_ci": block_boot(nics),
           "by_grade": by_grade, "mono": mono_steps(by_grade),
           "from": rows[0]["d"] if rows else None, "to": rows[-1]["d"] if rows else None}
    if len(ind) >= 3:
        sd = statistics.stdev(ind)
        out["indep"] = {"n": len(ind), "nic": round(statistics.fmean(ind), 4),
                        "t": round(statistics.fmean(ind) / (sd / len(ind) ** 0.5), 2) if sd else None,
                        "min_ic": round(2 * sd / len(ind) ** 0.5, 4) if sd else None}
    return out


def compare(a, b, rows):
    """v2(a) − v1(b): rows = 날짜마다 같은 종목들로 잰 (v2 IC, v1 IC)"""
    d = [x - y for x, y in rows]
    if not d:
        return {"text": "비교할 날짜 없음"}
    m = statistics.fmean(d)
    ci = block_boot(d)
    if ci and ci[0] > 0:
        txt, k = "v2 가 낫다 (확인)", "better"
    elif m >= 0 and a["mono"] >= b["mono"] and a["v"] != "reverse":
        txt, k = "v2 가 v1 이상 (증명 전)", "not_worse"
    else:
        txt, k = "v2 가 v1 보다 못함", "worse"
    return {"dates": len(d), "diff": round(m, 4), "ci": ci, "k": k, "text": txt,
            "nic": [round(statistics.fmean(x for x, _ in rows), 4), round(statistics.fmean(y for _, y in rows), 4)],
            "mono": [a["mono"], b["mono"]]}


def build(today=None):
    cos = E.load(ROOT / "config" / "companies.json", {}) or {}
    chains = (E.load(ROOT / "config" / "chains.json", {}) or {}).get("chains") or []
    cfg = E.load(ROOT / "config" / "fin_v2.json", {}) or {}
    member = {}
    for c in chains:
        for co in c.get("companies") or []:
            member.setdefault(co, []).append(c["id"])
    cards = {}
    for p in (ROOT / "data" / "cards").glob("*.json"):
        c = E.load(p)
        if isinstance(c, dict) and c.get("id") in cos:
            cards[c["id"]] = c
    P = E.Px(list(cos))
    cal = (screen.series("_KOSPI") or {}).get("d") or []
    dates = [cal[i] for i in range(20, len(cal) - E.FWD - 1, E.STEP)]
    per_date = {k: [] for k in GROUPS}
    pooled = {k: {g: [] for g in range(1, 6)} for k in GROUPS}
    common = {a: [] for a, _ in PAIRS}
    for day in dates:
        ch_day = E.chains_at(chains, day)                   # HEF-T01 F-011: 그날 기준 산업 소속
        member = {}
        for c in ch_day:
            for co in c.get("companies") or []:
                member.setdefault(co, []).append(c["id"])
        g1 = E.grades_at(day, P, cos, ch_day, cards)
        G = {"fin_v1": g1["fin"], "val_v1": g1["val"]}
        G.update(v2_grades(day, P, cards, member, cfg))
        fwd = {}
        for cid in cos:
            i = P.at(cid, day)
            if i is None or P.p[cid]["d"][i] != day:
                continue                                    # 그날 거래가 없던 종목은 뺀다 (screen_eval 과 같음)
            f = P.excess(cid, i + 1, i + 1 + E.FWD)
            if f is not None:
                fwd[cid] = f
        nfw = neutral(fwd, member)
        for key, gm in G.items():
            gx, fx, ngx, nfx = [], [], [], []
            by = {g: [] for g in range(1, 6)}
            for cid, g in gm.items():
                if not g or cid not in fwd:
                    continue
                by[g].append(fwd[cid])
                pooled[key][g].append(fwd[cid])
                gx.append(g)
                fx.append(fwd[cid])
                if cid in nfw:
                    ngx.append(g)
                    nfx.append(nfw[cid])
            top, bot = by[4] + by[5], by[1] + by[2]
            if len(top) >= 5 and len(bot) >= 5:
                ic, nic = E.spearman(gx, fx), E.spearman(ngx, nfx)
                per_date[key].append({"d": day, "spread": round(statistics.fmean(top) - statistics.fmean(bot), 2),
                                      "ic": None if ic is None else round(ic, 4),
                                      "nic": None if nic is None else round(nic, 4), "n": len(gx)})
        for a, b in PAIRS:                                  # 둘 다 등급이 있는 종목만
            ids = [c for c in G[a] if G[a][c] and G[b].get(c) and c in nfw]
            if len(ids) >= 30:
                x = E.spearman([G[a][c] for c in ids], [nfw[c] for c in ids])
                y = E.spearman([G[b][c] for c in ids], [nfw[c] for c in ids])
                if x is not None and y is not None:
                    common[a].append((x, y))
    res = {k: dict(summarize(per_date[k], pooled[k]), label=GROUPS[k], rows=per_date[k]) for k in GROUPS}
    cmp_ = {a: compare(res[a], res[b], common[a]) for a, b in PAIRS}
    now = (today or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"updated": now, "fwd": E.FWD, "step": E.STEP, "boot": BOOT, "block": BLOCK, "rules": fin_v2.RULES["version"],
            "about": "v1·v2 등급을 지난 날짜에 그날 알던 자료로 다시 매겨 다음 20거래일 지수 대비 수익률로 비교. "
                     "v2 는 과거로 재현할 수 있는 손익·E/P 부분만. 최근 3년 한 장세. 투자 추천이 아님.",
            "groups": res, "compare": cmp_, "val_hold": dict(sorted(HOLD.items())), "fin_hold": dict(sorted(E.FIN_HOLD.items())),
            "val_hold_note": ("가치 위치(E/P)는 그날 관측 종가 × 그날까지 공시된 유통주식(종류별 이력)으로 계산, 입증 못 하면 매기지 않음 "
                              "(HEF-T01 F-003, data/pit/shares_hist.json·price_obs.json). 재무 판본은 원천 식별자로 공개 시각이 입증된 것만, "
                              "산업 소속은 그날 이력만 (F-007·F-011)"),
            "ind_hold": dict(sorted(E.IND_HOLD.items())),
            "bias_note": "모집단은 지금 상장 종목(config/companies.json)·지금 업종 소속 기준이라 기간 중 상장폐지 종목이 빠짐(생존 편향). "
                         + E.LISTING_MEASURED + " 리츠·금융(업종으로 템플릿이 갈림)은 과거 소속을 증명할 수 없어 v2 검증에서 뺌 (C09)"}


def main(argv=None):
    res = build()
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for k, g in res["groups"].items():
        ind = g.get("indep") or {}
        print("%-34s 날짜 %2s · 스프레드 %6s%%p · IC %7s · 업종중립 IC %7s %s · 독립 t %5s (최소 %s) · 단조 %s/4 → %s" % (
            g["label"], g["dates"], g["spread"], g["ic"], g["nic"], g["nic_ci"], ind.get("t"), ind.get("min_ic"),
            g["mono"], g["text"]))
    for k, c in res["compare"].items():
        print("%s: %s (같은 종목 IC v2/v1 %s, 차이 %s, 95%% %s, 날짜 %s, 단조 %s)" % (
            k, c["text"], c.get("nic"), c.get("diff"), c.get("ci"), c.get("dates"), c.get("mono")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
