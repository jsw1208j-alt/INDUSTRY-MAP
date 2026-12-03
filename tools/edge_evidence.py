"""거래 관계(공급망 지도의 선)마다 근거·확인 등급·마지막 확인일 → data/edge_evidence.json

지도 선 하나("공급사>고객사")에 무엇이 근거로 붙어 있는지 모은다. 손으로 고치지 않는다 — 매번 아래 자료에서 다시 계산한다.
  공시   : data/weights.json  짝(DART 단일판매·공급계약, 진행 중이거나 1년 안)        → 접수번호 링크, 마지막 공시일
  보고서 : data/customers.json · customers_sec.json (정기보고서·10-K 주요 매출처/매입처) → 원문 링크, 보고서 기준일
  출처   : config/core_edges.json (사람이 출처를 보고 지정한 핵심 거래)                  → 출처 링크, 확인한 날(checked)
  검수   : config/edge_review.json (2주차 관계선 검수, tools/edge_review.py)              → 원문 링크·구절, 검수한 날(at)
           기각된 선은 g="X", rej=1 로 남고 data/graph.json 거래 정보에 rej=1 을 붙여 번짐에서 뺀다

확인 등급 g
  A 공시 확인   : 공시·정기보고서로 이 거래가 확인됨 (또는 core 출처가 DART·SEC·정부 원문)
  B 출처 확인   : 보도 같은 출처 링크가 붙어 있음 (core)
  C 근거 미첨부 : 지도에만 있고 붙은 근거가 없음 — 틀렸다는 뜻이 아니다. 지우지 않고 그대로 보이되 등급을 붙인다
마지막 확인일 last 가 365일보다 오래면 old=1 (다시 확인할 것). 지도에 '끝난 거래'로 적힌 선은 ended=1.

양쪽 비중 (2026-11-22 추가) — 같은 거래도 공급사와 고객사에게 무게가 다르다
  sr : 공급사 매출 중 이 고객 비중 %.  정기보고서 매출처 > 사람이 지정한 핵심 거래 > 공시 계약 연환산 순
  cr : 고객사 쪽 무게 %.  정기보고서 매입처·사람이 적은 cc 가 있으면 그 값(고객 매입 중 %),
       없으면 공시 계약 연환산 금액 ÷ 고객사 최근 4분기 매출 (cr_est=1, 매입이 아니라 매출로 나눈 짐작)
  first : 이 거래가 처음 확인된 날 (공시 계약 첫 날). 사람이 적은 since 가 있으면 그 값
  until : 사람이 적은 끝난 날 (config/edge_meta.json)

  python tools/edge_evidence.py
  python -m unittest test_edge_evidence.py
"""
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import trust  # noqa: E402
import edge_review  # noqa: E402

OUT = ROOT / "data" / "edge_evidence.json"
STALE_DAYS = 365
GRADE = {"A": "공시 확인", "B": "출처 확인", "C": "근거 미첨부", "X": "검수에서 기각"}


def dart(rcp):
    return "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + rcp


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def evidence(key, weights, cus, sec, core, rev=None):
    """한 선의 근거 목록: [{k: 공시|보고서|출처|검수, d: 날짜, u: 링크, t: 짧은 설명, off: 공식 원문인가}]"""
    ev = []
    r = (rev or {}).get(key)
    if r:
        g = edge_review.grade_of(r)
        ev.append({"k": "검수", "d": r.get("at") or "", "u": r.get("src") or "",
                   "t": (r.get("kind") or "") + " · " + (r.get("quote") or "")[:120], "off": 1 if g == "A" else 0})
    p = (weights.get("pairs") or {}).get(key)
    if p and p.get("n"):
        ids = p.get("ids") or []
        ev.append({"k": "공시", "d": p.get("seen") or p.get("last") or "", "u": dart(ids[0]) if ids else "",
                   "t": "DART 공급계약 %d건" % p["n"], "off": 1})
    for src, name in ((cus, "정기보고서"), (sec, "10-K")):
        c = (src.get("pairs") or {}).get(key)
        if c and c.get("show"):
            u = c.get("url") or (dart(c["rcp"]) if c.get("rcp") else "")
            ev.append({"k": "보고서", "d": c.get("date") or "", "u": u,
                       "t": "%s 주요 %s %s%%" % (c.get("doc") or name, "매출처" if c.get("of") == "sup_rev" else "매입처", c.get("ratio")),
                       "off": 1})
    c = core.get(key)
    if c:
        ev.append({"k": "출처", "d": c.get("checked") or "", "u": c.get("src") or "", "t": c.get("note") or "핵심 거래 지정",
                   "off": 1 if trust.is_official(c.get("src") or "") else 0})
    return ev


def grade(ev):
    if any(e["off"] for e in ev):
        return "A"
    return "B" if ev else "C"


def rev4q(card):
    """기업 카드의 최근 4분기 매출 합 (억 원). 원화 카드만"""
    q = (card or {}).get("quarters") or {}
    rows = [r.get("rev") for r in (q.get("rows") or [])[-4:] if isinstance(r.get("rev"), (int, float))]
    if q.get("cur") != "KRW" or len(rows) < 4:
        return None
    return sum(rows)


def card_of(cid):
    return load(ROOT / "data" / "cards" / (cid + ".json"))


def sides(key, e, weights, cus, sec, core, cards, rev=None):
    """(sr, cr, cr_est, first)"""
    sup, cust = key.split(">")
    m = e[4] if len(e) > 4 and isinstance(e[4], dict) else {}
    sr = cr = first = None
    est = 0
    for src in (cus, sec):
        c = (src.get("pairs") or {}).get(key)
        if c and c.get("show") and c.get("ratio"):
            if c.get("of") == "cust_cost":
                cr = cr or c["ratio"]
            else:
                sr = sr or c["ratio"]
    c = core.get(key) or {}
    if c.get("ratio"):
        if c.get("of") == "cust_cost":
            cr = cr or c["ratio"]
        else:
            sr = sr or c["ratio"]
    r = (rev or {}).get(key) or {}
    if r.get("ratio"):
        if r.get("of") == "cust_cost":
            cr = cr or r["ratio"]
        else:
            sr = sr or r["ratio"]
    if m.get("cc"):
        cr = cr or m["cc"]
    p = (weights.get("pairs") or {}).get(key) or {}
    if p.get("n"):
        first = p.get("first")
        if not sr and p.get("ratio") and p["ratio"] <= 100:
            sr = p["ratio"]
        if not cr and p.get("ratio"):
            rs, rc = rev4q(cards(sup)), rev4q(cards(cust))
            if rs and rc and rc > 0:
                v = p["ratio"] / 100 * rs / rc * 100
                if 0 < v <= 100:
                    cr, est = round(v, 2), 1
    if m.get("since"):
        first = m["since"]
    return sr, cr, est, first


def build(edges, weights, cus, sec, core_cfg, today, cards=None, review=None):
    cards = cards or (lambda cid: {})
    review = review or {"ok": [], "rej": []}
    rev, rej = edge_review.approved(review), edge_review.rejected(review)
    core = {}
    for c in (core_cfg.get("edges") or []):
        core[c["sup"] + ">" + c["cust"]] = c
    cut = (dt.date.fromisoformat(today) - dt.timedelta(days=STALE_DAYS)).isoformat()
    out = {}
    for e in edges:
        key = e[0] + ">" + e[1]
        ev = evidence(key, weights, cus, sec, core, rev)
        o = {"g": grade(ev)}
        if key in rej:
            o = {"g": "X", "rej": 1, "why": rej[key].get("why") or "", "last": rej[key].get("at") or ""}
            out[key] = o
            continue
        if ev:
            o["ev"] = [{k: v for k, v in x.items() if v not in ("", None)} for x in sorted(ev, key=lambda x: x["d"], reverse=True)]
            o["last"] = max(x["d"] for x in ev) or None
            if o["last"] and o["last"] < cut:
                o["old"] = 1
            if not o["last"]:
                del o["last"]
        if len(e) > 4 and (e[4] or {}).get("ended"):
            o["ended"] = 1
        sr, cr, est, first = sides(key, e, weights, cus, sec, core, cards, rev)
        if sr:
            o["sr"] = sr
        if cr:
            o["cr"] = cr
            if est:
                o["cr_est"] = 1
        if first:
            o["first"] = first
        u = (e[4] or {}).get("until") if len(e) > 4 else None
        if u:
            o["until"] = u
            if str(u) < today[:7]:
                o["ended"] = 1
        if o == {"g": "C"}:
            continue                 # 근거 없는 선은 싣지 않는다(화면은 없으면 C 로 본다) — 파일을 작게
        out[key] = o
    return out


def counts(edges, rows):
    """등급 집계 (HEF-T01 F-013). count = 관계선(품목 줄) 하나하나의 등급 — 합이 관계선 수와 같다.
    pairs = 방향 쌍(공급→고객) 기준 등급 — 한 쌍에 품목 줄이 여럿이면 한 번만 센다.
    예전에는 A·B 를 쌍으로 세고 C 를 '관계선 수 − A − B' 로 빼서 두 분모가 섞였다."""
    n = Counter({"A": 0, "B": 0, "C": 0, "X": 0})
    seen = {}
    for e in edges:
        key = e[0] + ">" + e[1]
        g = (rows.get(key) or {}).get("g") or "C"
        n[g] += 1
        seen[key] = g
    p = Counter({"A": 0, "B": 0, "C": 0, "X": 0})
    for g in seen.values():
        p[g] += 1
    return dict(n), dict(p, total=len(seen))


def main():
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    graph = load(ROOT / "data/graph.json")
    edges = graph.get("edges") or []
    review = edge_review.load()
    rows = build(edges, load(ROOT / "data/weights.json"), load(ROOT / "data/customers.json"),
                 load(ROOT / "data/customers_sec.json"), load(ROOT / "config/core_edges.json"), today, card_of, review)
    n, pairs = counts(edges, rows)
    if graph and edge_review.flag_graph(graph, review):       # 기각 표시를 거래 정보에 반영 (번짐에서 빠짐)
        (ROOT / "data/graph.json").write_text(json.dumps(graph, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    import revcheck  # noqa: E402  (HEF-T01 F-006: 이 결과를 만든 입력 판)
    OUT.write_text(json.dumps({"updated": now, "inputs": revcheck.inputs_of(revcheck.GROUPS[1][1], ROOT),
                               "grades": GRADE, "stale_days": STALE_DAYS, "count": dict(n), "pairs": pairs, "edges": rows},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("거래 선 %d개 · 공시 확인 %d · 출처 확인 %d · 근거 미첨부 %d · 기각 %d (방향 쌍 %d개: A %d · B %d · C %d · X %d) · 오래됨 %d · 공급사 쪽 비중 %d · 고객사 쪽 비중 %d(짐작 %d)"
          % (len(edges), n["A"], n["B"], n["C"], n["X"], pairs["total"], pairs["A"], pairs["B"], pairs["C"], pairs["X"], sum(1 for v in rows.values() if v.get("old")),
             sum(1 for v in rows.values() if v.get("sr")), sum(1 for v in rows.values() if v.get("cr")),
             sum(1 for v in rows.values() if v.get("cr_est"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
