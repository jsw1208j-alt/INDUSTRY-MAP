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

  python tools/lead.py
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOOKBACK = 30
KST = dt.timezone(dt.timedelta(hours=9))

# spread.js 와 같은 거래 구분
RX_MONEY = re.compile(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|비용|결정|배당")
RX_STAKE = re.compile(r"최대주주|주주|지분|자회사|계열|투자|인수")
RX_TECH = re.compile(r"라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서")
NOT_RIVALS = re.compile(r"돈을 댄|투자한")


def is_trade(w):
    w = w or ""
    return not (RX_MONEY.search(w) or RX_STAKE.search(w) or RX_TECH.search(w))


class Graph:
    def __init__(self, graph):
        self.ins, self.outs, self.peers = {}, {}, {}
        for e in graph.get("edges") or []:
            self.outs.setdefault(e[0], []).append(e)
            self.ins.setdefault(e[1], []).append(e)
        for p in graph.get("peers") or []:
            if NOT_RIVALS.search(p.get("t") or ""):
                continue
            for i in p.get("m") or []:
                self.peers.setdefault(i, []).append(p)

    @staticmethod
    def _pick(lst, idx, chain):
        typed = [e for e in (lst or []) if is_trade(e[2])]
        use = [e for e in typed if chain in (e[3] or [])] if chain else typed
        if not use:
            use = typed
        out = []
        for e in use:
            if e[idx] not in out:
                out.append(e[idx])
        return out

    def sup(self, co, chain):
        return self._pick(self.ins.get(co), 0, chain)

    def cust(self, co, chain):
        return self._pick(self.outs.get(co), 1, chain)

    def rivals(self, co, chain):
        groups = self.peers.get(co) or []
        use = [p for p in groups if p.get("ch") == chain] if chain else groups
        if not use:
            use = groups
        out = []
        for p in use:
            for i in p.get("m") or []:
                if i != co and i not in out:
                    out.append(i)
        return out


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
    """사실 하나가 '호재 가능'으로 가리킨 회사 → (방법, 출발 회사, 관계)"""
    out = {}
    marks = {e.get("co"): e for e in f.get("impact") or []}
    named = set(f.get("companies") or [])
    for c in named:
        e = marks.get(c)
        if (e and e.get("dir") == "up") or (not e and f.get("tone") == "up"):
            out[c] = ("직접", c, "")
    for e in f.get("impact") or []:
        co = e.get("co")
        if co not in named:
            continue
        # 경쟁사로 번진 것은 세지 않는다: '경쟁사의 악재는 기회'는 아무 수주에나 맞아 기록을 부풀린다
        for rel, ids in (("sup", G.sup(co, chain) if e.get("sup") == "up" else []),
                         ("cust", G.cust(co, chain) if e.get("cust") == "up" else [])):
            for i in ids:
                if i not in named and i not in out:
                    out[i] = ("공급망", co, rel)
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
    old = W.load(ROOT / "data/lead.json", {}) or {}
    rows = dict(old.get("rows") or {})
    new, start = judge(ledger, facts, Graph(graph), W.Resolver(companies, graph.get("names") or {}, alias), set(rows), today)
    rows.update(new)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    st = stats(rows)
    W.save(ROOT / "data/lead.json", {"updated": now, "lookback": LOOKBACK, "since": old.get("since") or start,
                                     "stats": st, "rows": rows})
    print("공시보다 먼저: 판정 %d건 (이번 %d) · 먼저 짚음 %d (공급망 %d, 상대방 일치 %d, 직접 %d) · 중간 %s일 먼저"
          % (st["n"], len(new), st["hit"], st["chain"], st["same"], st["direct"], st["median_days"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
