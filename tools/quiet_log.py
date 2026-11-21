"""'아직 조용한 연결 종목' 목록을 날마다 남긴다 → data/quiet_hist.json

화면(v2.html 의 quietAgg)과 같은 계산을 파이썬으로 다시 해서, 그날의 후보를 모두 적는다.
몇 주 쌓인 뒤 '조용했던 종목이 실제로 공시·실적·주가로 이어졌는지'와 맞춰 보면
점수 기준값(0.4)·주가 기준(지수 대비 3%p)·새로움·확실함 가중치를 근거 있게 다시 정할 수 있다.

화면과 같은 규칙
  - 최근 7일 사실. 같은 일을 다시 실은 사실(markRepeats)은 한 번만
  - 기사에 이름이 나온 회사의 호재·악재를 공급망 지도 1단계(공급사·고객사·경쟁사)로 옮긴다 (spread.js 와 같은 규칙:
    tools/spreadrules.py · config/spread_rules.json. 방향이 붙은 곳만, '연결'만 된 곳은 빼고)
  - 한국 종목만, 정부·시장·고객군은 뺀다
  - 점수 = 새로움(2일 1 · 4일 0.7 · 7일 0.45) × 확실함((여러 언론 1.2) × (1 + 출처 수(최대 4) × 0.1))
           × 비중 무게(1 + min(공시·정기보고서 비중, 60) / 15), 호재 합 − 악재 합의 크기
  - 남기는 것: 점수 0.4 이상. quiet = 7일 동안 기사에 이름 없음 · 시끄럽지 않음 · 5거래일 지수 대비 3%p 넘게
    어느 쪽으로도 안 움직임 · 20거래일 −10%p / 60거래일 −20%p 넘게 반대로 가고 있지 않음 (v2: 떨어지는 칼 빼기)
  - quiet 가 아닌 후보(이미 움직임 moved, 반대로 움직임 against, 기사에 나옴 named, 시끄러움 hot)도 함께 남긴다 (비교용)
같은 날 여러 번 돌면 그날 기록을 새로 덮는다. 180일만 남긴다.

  python tools/quiet_log.py
"""
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead as L  # noqa: E402
import spreadrules as SR  # noqa: E402
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/quiet_hist.json"
KST = dt.timezone(dt.timedelta(hours=9))
DAYS, MOVE, MIN_SCORE, KEEP = 7, 3.0, 0.4, 180
AGAINST20, AGAINST60 = 10.0, 20.0                 # config/score_rules.json quiet 와 같은 값 (불러오면 덮어씀)


def load_rules():
    """채점 규칙 파일의 quiet 기준. 없으면 위 기본값"""
    q = ((W.load(ROOT / "config/score_rules.json", {}) or {}).get("quiet")) or {}
    return float(q.get("move_5d", MOVE)), float(q.get("against_20d", AGAINST20)), float(q.get("against_60d", AGAINST60))


def excess(px, bn, k):
    """지수 대비 초과 수익률(%p). 값이 없으면 None"""
    if not px or not bn or px.get(k) is None or bn.get(k) is None:
        return None
    return round(px[k] - bn[k], 2)


def move_flags(d, ex5, ex20, ex60, move=MOVE, a20=AGAINST20, a60=AGAINST60, a5=None):
    """조용함을 깨는 움직임. moved = 그 방향으로 이미 움직임, against = 반대로 크게 움직였거나 길게 역행 중(떨어지는 칼)
    방향을 곱해 '그 방향 기준' 값으로 바꾼 뒤 본다: 호재면 그대로, 악재면 부호를 뒤집는다"""
    s = 1 if d == "up" else -1
    out = []
    if ex5 is not None and ex5 * s >= move:
        out.append("moved")
    if (ex5 is not None and ex5 * s <= -(move if a5 is None else a5)) or (ex20 is not None and ex20 * s <= -a20) or \
            (ex60 is not None and ex60 * s <= -a60):
        out.append("against")
    return out


def f_key(f):
    if f.get("date"):
        return f["date"]
    w = f.get("window_to")
    if not w:
        return ""
    return (dt.datetime.fromisoformat(w.replace("Z", "+00:00")) + dt.timedelta(hours=9)).date().isoformat()


def bigrams(t):
    t = re.sub(r"\s+", "", str(t or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}


def big_nums(t):
    return {n for n in re.findall(r"\d{3,}", str(t or "").replace(",", "")) if not re.fullmatch(r"20\d\d", n)}


def mark_repeats(facts):
    """v2.html markRepeats 와 같다: 같은 산업·나흘 안·같은 회사와 방향·문장이 비슷하거나 큰 숫자가 같으면 다시 실은 것"""
    kept, rep = {}, set()
    for f in sorted(facts, key=f_key, reverse=True):
        if not f.get("impact"):
            continue
        me = {"f": f, "bg": bigrams(f.get("text")), "nums": big_nums(f.get("text")),
              "sig": {"%s:%s" % (e.get("co"), e.get("dir")) for e in f["impact"]}}
        lst = kept.setdefault(f.get("_chain"), [])

        def dup(k):
            if not (me["sig"] & k["sig"]):
                return False
            if abs((dt.date.fromisoformat(f_key(f)) - dt.date.fromisoformat(f_key(k["f"]))).days) > 4:
                return False
            n = len(me["bg"] & k["bg"])
            return n / ((len(me["bg"]) + len(k["bg"]) - n) or 1) >= 0.4 or bool(me["nums"] & k["nums"])
        if any(dup(k) for k in lst):
            rep.add(f["id"])
        else:
            lst.append(me)
    return rep


def spread1(G, f):
    """spread.js 의 1단계 가운데 방향이 붙은 곳: [(id, dir, via, rel)]. 이름이 나온 회사는 빼고, 방향이 갈리면 mixed"""
    out = []
    for r in SR.spread(G, dict(f, chain=f.get("_chain"))):
        if r["lv"] == 1 and SR.sure(r):                    # 조용한 종목은 확인된 방향만 (추정은 3개월 채점 뒤)
            w = r["why"][0]
            out.append((r["id"], r["dir"], w["via"], w["rel"]))
    return out


def weight_ratio(wt, cu, rid, via, rel):
    """번진 줄의 짝 비중: via 의 공급사면 rid>via, 고객사면 via>rid (v2.html wOfSpread·wBig)"""
    k = rid + ">" + via if rel == "sup" else via + ">" + rid if rel == "cust" else None
    if not k:
        return 0.0
    p, c = (wt.get("pairs") or {}).get(k), (cu.get("pairs") or {}).get(k)
    r = max(p.get("ratio") or 0 if p and p.get("n") else 0, c.get("ratio") or 0 if c and c.get("show") else 0)
    return float(r)


def compute(facts, graph, companies, prices, buzz, wt, cu, today, rules=None, qrule=None):
    move, a20, a60, a5 = (tuple(qrule or (MOVE, AGAINST20, AGAINST60)) + (None,))[:4]   # a5: 5일 반대 기준 (없으면 move)
    names = graph.get("names") or {}

    def info(i):
        if i in companies:
            return companies[i]
        g = names.get(i)
        return {"name": g[0], "code": g[1], "country": g[2], "ent": g[1] == "—"} if g else None

    def is_kr(i):
        c = info(i)
        return bool(c) and c.get("country") == "KR"

    def is_ent(i):
        c = info(i)
        return not c or bool(c.get("ent"))
    G = SR.make(graph, facts, wt, cu, rules=rules)
    t0 = dt.date.fromisoformat(today)
    frm = (t0 - dt.timedelta(days=DAYS)).isoformat()
    rep = mark_repeats(facts)
    named = {c for f in facts if f_key(f) >= frm for c in f.get("companies") or []}
    hot = {r.get("co") for r in (buzz or {}).get("hot") or []}
    agg = {}
    for f in facts:
        if f["id"] in rep or f_key(f) < frm:
            continue
        age = (t0 - dt.date.fromisoformat(f_key(f))).days
        fresh = 1 if age <= 2 else 0.7 if age <= 4 else 0.45
        sure = (1.2 if f.get("status") == "confirmed" else 1) * (1 + min(len(f.get("sources") or []), 4) * 0.1)
        for rid, d, via, rel in spread1(G, f):
            if d not in ("up", "down") or not is_kr(rid) or is_ent(rid):
                continue
            ratio = weight_ratio(wt, cu, rid, via, rel)
            w = 1 + min(ratio, 60) / 15 if ratio > 0 else 1
            a = agg.setdefault(rid, {"co": rid, "up": 0.0, "down": 0.0, "n": 0, "w": 0.0, "f": []})
            a[d] += fresh * sure * w
            a["n"] += 1
            a["w"] = max(a["w"], ratio)
            if f["id"] not in a["f"]:
                a["f"].append(f["id"])
    bench = (prices or {}).get("bench") or {}
    out = []
    for k, a in agg.items():
        d = "up" if a["up"] >= a["down"] else "down"
        score = abs(a["up"] - a["down"])
        if score < MIN_SCORE:
            continue
        px = ((prices or {}).get("cos") or {}).get(k)
        bn = bench.get(px.get("b")) if px else None
        ex, ex20, ex60 = excess(px, bn, "r5"), excess(px, bn, "r20"), excess(px, bn, "r60")
        mv = move_flags(d, ex, ex20, ex60, move, a20, a60, a5)
        row = {"co": k, "dir": d, "score": round(score, 3), "ex": ex, "ex20": ex20, "ex60": ex60, "w": round(a["w"], 2),
               "n": a["n"], "f": a["f"][:5], "c": px.get("c") if px else None}
        flags = [x for x, on in (("named", k in named), ("hot", k in hot), ("moved", "moved" in mv),
                                 ("against", "against" in mv), ("nopx", ex is None)) if on]
        row["quiet"] = not flags
        if flags:
            row["why"] = flags
        out.append(row)
    def lag(r):                                   # 점수가 같으면 그 방향으로 덜 움직인 곳 먼저 (화면과 같은 순서)
        return 99 if r["ex"] is None else r["ex"] if r["dir"] == "up" else -r["ex"]
    out.sort(key=lambda r: (-r["score"], lag(r), (info(r["co"]) or {}).get("name") or r["co"]))
    return out


def main(argv):
    now = dt.datetime.now(KST)
    today = now.date().isoformat()
    month = W.load(ROOT / "data/digest_month.json", {}) or {}
    digest = W.load(ROOT / "data/digest.json", {}) or {}
    facts = []
    for ch, f in L.fact_list(month, digest):
        if f_key(f):
            facts.append(dict(f, _chain=ch))
    facts = SR.apply_confirms(facts)                       # 나중에 확인된 단독 보도
    rows = compute(facts, W.load(ROOT / "data/graph.json", {}) or {}, W.load(ROOT / "config/companies.json", {}) or {},
                   W.load(ROOT / "data/prices/index.json", {}) or {}, W.load(ROOT / "data/buzz.json", {}) or {},
                   W.load(ROOT / "data/weights.json", {}) or {}, W.load(ROOT / "data/customers.json", {}) or {}, today,
                   qrule=load_rules())
    hist = W.load(OUT, {}) or {}
    days = dict(hist.get("days") or {})
    days[today] = {"at": now.strftime("%H:%M"), "v": 2, "rows": rows}
    cut = (now.date() - dt.timedelta(days=KEEP)).isoformat()
    days = {k: v for k, v in sorted(days.items()) if k >= cut}
    W.save(OUT, {"updated": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "rule": dict(zip(("move", "against_20d", "against_60d"), load_rules()), days=DAYS, min_score=MIN_SCORE, v=2), "days": days})
    q = [r for r in rows if r["quiet"]]
    print("조용한 종목 기록 %s: 후보 %d곳 · 조용함 %d곳 (호재 %d · 악재 %d)" % (
        today, len(rows), len(q), sum(r["dir"] == "up" for r in q), sum(r["dir"] == "down" for r in q)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
