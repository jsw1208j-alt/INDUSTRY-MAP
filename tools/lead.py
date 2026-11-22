"""공시보다 먼저 짚은 기록 → data/lead.json

새 수주(단일판매ㆍ공급계약) 공시가 나오면, 그 회사가 공시 전날까지 이 앱 화면에 '호재 가능'으로 나왔는지 찾는다.
  직접   : 사실에 그 회사 이름이 나오고 호재 표시가 있었다
  공급망 : 사실에 이름은 없었지만, 이름이 나온 회사의 호재가 공급망 지도의 공급사·고객사 관계로 그 회사까지 번졌다
           (spread.js 1단계와 같은 계산. 경쟁사로 번진 것은 넣지 않는다)
           그때 번져 온 출발 회사가 공시의 계약 상대방이면 '상대방 일치'
'화면에 나온 때'는 그 사실을 담은 요약 구간의 끝(window_to, 한국 날짜)이다. 공시일보다 하루 이상 앞서야 센다.
며칠 먼저였는지만 적는다. 주가 수익률은 적지 않는다.

한 공시는 처음 볼 때 한 번 판정하고 고치지 않는다 (맞힌 것만 골라 남기지 않도록 못 맞힌 것도 남긴다).
판정은 사실 기록(data/digest_month.json)이 공시일보다 LOOKBACK 일 앞까지 있을 때만 한다.

v2 채점 (config/score_rules.json 의 lead, 2026-11-21 고정) — v1 기록은 그대로 두고 옆에 따로 적는다
  - 수주와 관련된 사실(수주·투자·협력·제품)만 '짚었다'로 센다. 실적 기사가 '호재'라서 맞힌 것처럼 보이던 것을 뺀다
  - 제목만 확인·이미 공개된 일(늦은 보도)·같은 일의 재탕은 세지 않는다
  - 사실 하나는 공시 하나에만 공을 준다 (사실 하나가 여러 공시를 '짚은' 것으로 4번씩 세지던 것을 막는다)
  - 기준율: 공시 전 LOOKBACK 일 동안 같은 규칙으로 '호재 가능'이 붙은 회사가, 수주 공시를 내는 회사들 가운데
    얼마나 되는지. 아무 회사나 골랐어도 그만큼은 맞는다. 맞힌 비율이 이 기준보다 확실히 높아야 쓸모가 있다

  python tools/lead.py
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weights as W  # noqa: E402
import spreadrules as SR  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOOKBACK = 30
KST = dt.timezone(dt.timedelta(hours=9))

# spread.js 와 같은 거래 구분
RX_MONEY = re.compile(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|(?:^|[^장])비용|결정|배당")
RX_STAKE = re.compile(r"최대주주|주주|지분|자회사|계열|투자|인수")
RX_TECH = re.compile(r"라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서")
NOT_RIVALS = re.compile(r"돈을 댄|투자한")


def is_trade(w, m=None):
    """거래인가. graph.json 거래 정보(e[4]['t'], tools/edge_types.py)가 있으면 그것을 따른다"""
    if isinstance(m, dict) and m.get("t"):
        return m["t"] == "trade"
    w = w or ""
    return not (RX_MONEY.search(w) or RX_STAKE.search(w) or RX_TECH.search(w))


# 번짐 그래프는 tools/spreadrules.py 하나만 쓴다 (규칙 없이 만들면 예전 계산 그대로)
Graph = SR.Graph


def shown_day(f):
    """사실이 화면에 나온 날 (요약 구간 끝, 한국 날짜)"""
    w = f.get("window_to")
    if w:
        try:
            return dt.datetime.fromisoformat(w.replace("Z", "+00:00")).astimezone(KST).date().isoformat()
        except ValueError:
            pass
    return f.get("date") or ""


def pointers(G, f, chain):
    """사실 하나가 '호재 가능'으로 가리킨 회사 → (방법, 출발 회사, 관계). 화면(spread.js)과 같은 규칙으로 번진 곳만."""
    out = {}
    marks = {e.get("co"): e for e in f.get("impact") or []}
    named = set(f.get("companies") or [])
    for c in named:
        e = marks.get(c)
        if (e and e.get("dir") == "up") or (not e and f.get("tone") == "up"):
            out[c] = ("직접", c, "")
    if not isinstance(G, SR.Graph):
        return out
    # 경쟁사로 번진 것은 세지 않는다: '경쟁사의 악재는 기회'는 아무 수주에나 맞아 기록을 부풀린다
    for r in SR.spread(G, dict(f, chain=chain)):
        if r["lv"] != 1 or r["dir"] != "up" or r.get("est") or r["id"] in named or r["id"] in out:
            continue
        w = next((w for w in r["why"] if w["rel"] in ("sup", "cust") and w["dir"] == "up" and not w.get("est")), None)
        if w:
            out[r["id"]] = ("공급망", w["via"], w["rel"])
    return out


def fact_list(month, digest):
    seen, out = set(), []
    for src in (digest, month):
        for ch, L in ((src or {}).get("chains") or {}).items():
            for f in L:
                if f.get("id") and f["id"] not in seen:
                    seen.add(f["id"])
                    out.append((ch, f))
    return out


V2_KINDS = {"order", "invest", "partner", "product"}


def v2_ok(f, kinds=V2_KINDS):
    """v2 에서 '짚었다'로 셀 수 있는 사실인가"""
    if f.get("kind") not in kinds:
        return False
    if f.get("basis") == "title" or f.get("late") or f.get("update_of"):
        return False
    return True


def judge_v2(rows, facts, G, today, lookback=LOOKBACK, kinds=V2_KINDS):
    """v2 표시가 없는 판정 기록에 v2 를 붙인다 (기록 자체의 v1 판정은 건드리지 않음).
    v2 = {hit 후보 사실 목록, base 기준율}. 같은 사실을 몇 번 썼는지는 stats_v2 가 센다"""
    idx, pointed = {}, []                         # pointed: (날짜, 회사) — 기준율 계산용
    for ch, f in facts:
        d = shown_day(f)
        if not d or not v2_ok(f, kinds):
            continue
        for co, why in pointers(G, f, ch).items():
            idx.setdefault(co, []).append((d, f.get("id")))
            pointed.append((d, co))
    universe = {r.get("co") for r in rows.values() if r.get("co")}
    n = 0
    for rcp, r in rows.items():
        if r.get("v2") is not None or not r.get("date"):
            continue
        d = r["date"]
        lo = (dt.date.fromisoformat(d) - dt.timedelta(days=lookback)).isoformat()
        cands = sorted({fid for sd, fid in idx.get(r.get("co"), []) if lo <= sd < d})
        on = {co for sd, co in pointed if lo <= sd < d and co in universe}
        r["v2"] = {"f": cands[:8], "base": round(len(on) / max(len(universe), 1), 4)}
        n += 1
    return n


def stats_v2(rows, min_n=30):
    """사실 하나는 공시 하나에만: 날짜순으로 보며, 아직 공을 받지 않은 사실이 있으면 맞힘"""
    import stats as S
    used, k, n, bases = set(), 0, 0, []
    for rcp, r in sorted(rows.items(), key=lambda x: (x[1].get("date") or "", x[0])):
        v = r.get("v2")
        if v is None:
            continue
        n += 1
        bases.append(v.get("base") or 0)
        free = [f for f in v.get("f") or [] if f not in used]
        if free:
            k += 1
            used.add(free[0])
    base = sum(bases) / len(bases) if bases else None
    return dict(S.rate_vs_base(k, n, base, min_n), facts=len(used))


def judge(rows, facts, G, resolve, done, today):
    """아직 판정하지 않은 공시를 판정한다 → {접수번호: 기록}"""
    days = [shown_day(f) for _, f in facts if shown_day(f)]
    if not days:
        return {}, None
    start = (dt.date.fromisoformat(min(days)) + dt.timedelta(days=LOOKBACK)).isoformat()
    idx = {}
    for ch, f in facts:
        d = shown_day(f)
        if not d:
            continue
        for co, why in pointers(G, f, ch).items():
            idx.setdefault(co, []).append((d, ch, f, why))
    out = {}
    for rcp, r in rows.items():
        if rcp in done or r.get("kind") != "수주" or r.get("fix") or r.get("via"):
            continue
        d = r.get("date") or ""
        if d < start or d > today:
            continue
        co = r.get("co")
        pid, how = resolve(r.get("party"))
        lo = (dt.date.fromisoformat(d) - dt.timedelta(days=LOOKBACK)).isoformat()
        cands = [x for x in idx.get(co, []) if lo <= x[0] < d]
        rec = {"co": co, "date": d, "party": r.get("party"), "hit": 0}
        if pid:
            rec["pid"] = pid
        if r.get("ratio"):
            rec["ratio"] = r["ratio"]
        if cands:
            # 상대방 일치 > 공급망 > 직접, 같으면 가장 이른 것
            def rank(x):
                kind, via, _ = x[3]
                return (0 if kind == "공급망" and via == pid else 1 if kind == "공급망" else 2, x[0])
            sd, ch, f, (kind, via, rel) = sorted(cands, key=rank)[0]
            rec.update({"hit": 1, "kind": kind, "shown": sd, "days": (dt.date.fromisoformat(d) - dt.date.fromisoformat(sd)).days,
                        "fact": f.get("id"), "chain": ch, "text": (f.get("why") or f.get("text") or "")[:90]})
            if kind == "공급망":
                rec.update({"via": via, "rel": rel})
                if via == pid:
                    rec["same"] = 1
            rec["n"] = len({x[2].get("id") for x in cands})
        out[rcp] = rec
    return out, start


def stats(rows):
    L = list(rows.values())
    hits = [r for r in L if r.get("hit")]
    ds = sorted(r["days"] for r in hits)
    med = ds[len(ds) // 2] if ds else None
    return {"n": len(L), "hit": len(hits), "chain": sum(1 for r in hits if r.get("kind") == "공급망"),
            "same": sum(1 for r in hits if r.get("same")), "direct": sum(1 for r in hits if r.get("kind") == "직접"),
            "median_days": med}


def main(argv):
    today = dt.datetime.now(KST).date().isoformat()
    graph = W.load(ROOT / "data/graph.json", {}) or {}
    companies = W.load(ROOT / "config/companies.json", {}) or {}
    alias = W.load(ROOT / "config/party_alias.json", {}) or {}
    ledger = (W.load(ROOT / "data/contracts.json", {}) or {}).get("rows") or {}
    facts = fact_list(W.load(ROOT / "data/digest_month.json", {}), W.load(ROOT / "data/digest.json", {}))
    facts = [(ch, f) for (ch, _), f in zip(facts, SR.apply_confirms([f for _, f in facts]))]   # 나중에 확인된 단독 보도
    old = W.load(ROOT / "data/lead.json", {}) or {}
    rows = dict(old.get("rows") or {})
    new, start = judge(ledger, facts, SR.make(graph, [f for _, f in facts]), W.Resolver(companies, graph.get("names") or {}, alias, graph.get("en")), set(rows), today)
    rows.update(new)
    G = SR.make(graph, [f for _, f in facts])
    sc = (W.load(ROOT / "config/score_rules.json", {}) or {}).get("lead") or {}
    judge_v2(rows, facts, G, today, int(sc.get("lookback") or LOOKBACK), set(sc.get("kinds") or V2_KINDS))
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    st = stats(rows)
    st2 = stats_v2(rows)
    W.save(ROOT / "data/lead.json", {"updated": now, "lookback": LOOKBACK, "since": old.get("since") or start,
                                     "stats": st, "stats_v2": st2, "rows": rows})
    print("v2 (수주 관련 사실만·사실 하나에 한 번): %d건 중 %d건 = %s%% · 기준율 %s%% · %s"
          % (st2["n"], st2["k"], st2["rate"], st2["base"], st2["verdict"]))
    print("공시보다 먼저: 판정 %d건 (이번 %d) · 먼저 짚음 %d (공급망 %d, 상대방 일치 %d, 직접 %d) · 중간 %s일 먼저"
          % (st["n"], len(new), st["hit"], st["chain"], st["same"], st["direct"], st["median_days"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
