"""공급망 번짐 계산 (spread.js 와 같은 규칙의 파이썬판)

레이더(tools/radar.py)·아직 조용한 연결 종목(tools/quiet_log.py)·공시보다 먼저(tools/lead.py)가 쓴다.
기준은 config/spread_rules.json 한 곳에 있다. 화면(spread.js)과 결과가 같아야 하므로 test_spread.py 가
같은 입력을 node 와 파이썬에 넣어 맞춰 본다. 규칙 설명은 spread.js 머리말을 본다.

    G = Graph(graph, rules=load_rules(), pair=pair_fn(weights, customers), direct=None)
    rows = spread(G, fact)   # [{id, dir, lv, why:[{via, rel, label, dir}], weak?, hold?, conflict?}]
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "config/spread_rules.json"

RX_MONEY = re.compile(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|(?:^|[^장])비용|결정|배당")   # '장비용'은 돈이 아니다
RX_STAKE = re.compile(r"최대주주|주주|지분|자회사|계열|투자|인수")
RX_TECH = re.compile(r"라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서")
NOT_RIVALS = re.compile(r"돈을 댄|투자한")
TODAY = __import__("datetime").date.today().isoformat()[:7]   # until(YYYY-MM)과 견준다


TYPES = ("trade", "stake", "tech", "money", "policy")


def rel_type(w, m=None):
    """관계 종류. tools/edge_types.py 가 graph.json 거래 정보(e[4]['t'])에 넣은 값이 먼저, 없을 때만 낱말로 짐작"""
    if isinstance(m, dict) and m.get("t") in TYPES:
        return m["t"]
    w = w or ""
    if RX_MONEY.search(w):
        return "money"
    if RX_STAKE.search(w):
        return "stake"
    if RX_TECH.search(w):
        return "tech"
    return "trade"


def load_rules(path=RULES):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


class Rules:
    def __init__(self, raw):
        self.raw = raw
        self.peer = raw.get("peer") or {}
        self.gate = raw.get("fact_gate") or {}
        self.weight = raw.get("weight") or {}
        self.scopes = [(s["id"], s["fam"], re.compile(s["fact"]), re.compile(s.get("edge") or s["fact"]))
                       for s in (raw.get("item") or {}).get("scopes") or []]
        self.cond = {k: re.compile(v) for k, v in (self.peer.get("cond_kinds") or {}).items()}
        self.sector = re.compile(self.peer["sector_words"]) if self.peer.get("sector_words") else None


def scopes_of(R, text, which="fact"):
    out = {}
    if not R:
        return out
    text = str(text or "")
    for sid, fam, fx, ex in R.scopes:
        if (ex if which == "edge" else fx).search(text):
            out.setdefault(fam, {})[sid] = 1
    return out


def item_ok(R, fact_scopes, label):
    if not R:
        return True
    es = scopes_of(R, label, "edge")
    for fam, ids in es.items():
        fs = fact_scopes.get(fam)
        if fs and not any(i in fs for i in ids):
            return False
    return True


def fact_text(f):
    return (f.get("text") or "") + " " + (f.get("why") or "")


def fact_hold(R, f):
    """번질 자격이 없는 까닭: denied | weak | late | expected | title | single | '' (spread.js factHold)"""
    if not R or f.get("assume"):
        return ""
    g = R.gate
    if (f.get("state") or "") in (g.get("hold_states") or []):
        return f["state"]
    for fl in g.get("hold_flags") or []:
        if f.get(fl):
            return fl
    if (f.get("basis") or "") in (g.get("hold_basis") or []):
        return f["basis"]
    need = g.get("need_status") or []
    if not need or (f.get("status") or "") in need:
        return ""
    if any(f.get(x) for x in g.get("or_flags") or []):
        return ""
    return "single"


class Partner(tuple):
    """(상대 id, 품목). grp: 묶음 고객군을 거쳐 잡혔으면 그 묶음 id (방향은 추정)"""
    def __new__(cls, t, grp=None):
        o = super().__new__(cls, t)
        o.grp = grp
        return o


class Graph:
    def __init__(self, graph, rules=None, pair=None, direct=None, is_ent=None):
        self.ins, self.outs, self.peers_of = {}, {}, {}
        self.R = Rules(rules) if rules else None
        self.pair, self.direct = pair, direct
        self.core = {}
        names = (graph or {}).get("names") or {}
        self.is_ent = is_ent or (lambda i: len(names.get(i) or ()) > 1 and names[i][1] == "—")
        for e in (graph or {}).get("edges") or []:
            if len(e) > 4 and isinstance(e[4], dict) and e[4].get("ended"):
                continue
            if len(e) > 4 and isinstance(e[4], dict) and e[4].get("rej"):     # 관계선 검수에서 기각 (spread.js 와 같게)
                continue
            if len(e) > 4 and isinstance(e[4], dict) and e[4].get("until") and str(e[4]["until"]) < TODAY:
                continue
            if len(e) > 4 and isinstance(e[4], dict) and e[4].get("core"):
                self.core[e[0] + ">" + e[1]] = e[4]["core"]
            self.outs.setdefault(e[0], []).append(e)
            self.ins.setdefault(e[1], []).append(e)
        # 묶음 고객군(config/entity_members.json → graph.json groups): spread.js build 와 같은 순서로 붙인다
        for g, members in ((graph or {}).get("groups") or {}).items():
            for m in members:
                for e in list(self.ins.get(g) or []):
                    if e[0] != m:
                        self.ins.setdefault(m, []).append([e[0], m, e[2], e[3], dict(e[4] if len(e) > 4 and isinstance(e[4], dict) else {}, grp=g)])
                for e in list(self.outs.get(g) or []):
                    if e[1] != m:
                        self.outs.setdefault(m, []).append([m, e[1], e[2], e[3], dict(e[4] if len(e) > 4 and isinstance(e[4], dict) else {}, grp=g)])
        for p in (graph or {}).get("peers") or []:
            if NOT_RIVALS.search(p.get("t") or ""):
                continue
            for i in p.get("m") or []:
                self.peers_of.setdefault(i, []).append(p)

    @staticmethod
    def _pick(lst, idx, chain, strict):
        typed = [e for e in (lst or []) if rel_type(e[2], e[4] if len(e) > 4 else None) == "trade"]
        use = [e for e in typed if chain in (e[3] or [])] if chain else typed
        if not use and not strict:
            use = typed
        seen, out = set(), []
        for e in use:
            if e[idx] in seen:
                continue
            seen.add(e[idx])
            out.append(Partner((e[idx], e[2]), (e[4] or {}).get("grp") if len(e) > 4 and isinstance(e[4], dict) else None))
        return out

    def partners(self, co, chain, strict=False):
        return {"sup": self._pick(self.ins.get(co), 0, chain, strict), "cust": self._pick(self.outs.get(co), 1, chain, strict)}

    def rivals(self, co, chain):
        groups = self.peers_of.get(co) or []
        use = [p for p in groups if p.get("ch") == chain] if chain else groups
        if not use:
            use = groups
        seen, out = {co}, []
        for p in use:
            for i in p.get("m") or []:
                if i in seen:
                    continue
                seen.add(i)
                out.append((i, p.get("t") or ""))
        return out

    # 예전 lead.Graph 와 같은 이름 (id 목록만)
    def sup(self, co, chain):
        return [i for i, _ in self.partners(co, chain)["sup"]]

    def cust(self, co, chain):
        return [i for i, _ in self.partners(co, chain)["cust"]]

    def rival_ids(self, co, chain):
        return [i for i, _ in self.rivals(co, chain)]


def strong(G, sup, cust):
    R = G.R
    if not R:
        return True
    if G.core.get(sup + ">" + cust):
        return True
    p = G.pair(sup, cust) if G.pair else None
    if not p:
        return False
    if R.weight.get("dart_any", True) and p.get("dart"):
        return True
    return (p.get("ratio") or 0) >= (R.weight.get("strong_ratio") or 0)


def sector_wide(G, f):
    R = G.R
    if (f.get("kind") or "") in (R.peer.get("same_dir_kinds") or []):
        return True
    if R.sector and R.sector.search(f.get("text") or ""):     # 이유(why)가 아니라 사실 문장으로만 판단
        return True
    by = {}
    for e in f.get("impact") or []:
        for p in G.peers_of.get(e.get("co")) or []:
            k = (p.get("ch"), p.get("t"), e.get("dir"))
            by[k] = by.get(k, 0) + 1
    return any(n >= 2 and k[2] != "mixed" for k, n in by.items())


def peer_ok(G, f, e):
    R = G.R
    if not R or f.get("assume"):
        return True
    if sector_wide(G, f):
        return e.get("peer") == e.get("dir")
    k = f.get("kind") or ""
    if k in (R.peer.get("allow_kinds") or []):
        return True
    rx = R.cond.get(k)
    return bool(rx and rx.search(f.get("text") or ""))


def spread(G, fact):
    """spread.js spread() 와 같은 결과"""
    R = G.R
    res, order = {}, []
    chain = fact.get("chain") or None
    hold = fact_hold(R, fact)
    fs = scopes_of(R, fact_text(fact), "fact")

    def put(i, d, lv, via, rel, label, est=False):
        r = res.get(i)
        if r and r["lv"] == 0:
            return
        est = bool(d and est)
        if not r:
            r = res[i] = {"id": i, "dir": d, "lv": lv, "why": []}
            if est:
                r["est"] = True
            order.append(r)
        else:
            if lv < r["lv"]:
                r["lv"] = lv
            if not d:
                pass
            elif not r["dir"]:
                r["dir"] = d
                if est:
                    r["est"] = True
                else:
                    r.pop("est", None)
            elif r["dir"] == d:
                if not est:
                    r.pop("est", None)
            elif r.get("est") and not est:
                r["dir"] = d
                r.pop("est", None)
            elif not r.get("est") and est:
                pass
            else:
                r["dir"] = "mixed"
        w = {"via": via, "rel": rel, "label": label or "", "dir": d}
        if est:
            w["est"] = True
        r["why"].append(w)

    marks = {e.get("co"): e for e in fact.get("impact") or []}
    for i in fact.get("companies") or []:
        if i in res:
            continue
        res[i] = {"id": i, "dir": marks[i].get("dir") if i in marks else "", "lv": 0, "why": []}
        order.append(res[i])
    for e in fact.get("impact") or []:
        co = e.get("co")
        if co not in res:
            continue
        if e.get("sup") or e.get("cust"):
            p = G.partners(co, chain, False)
            if e.get("sup"):
                for x in p["sup"]:
                    i, label = x
                    if not item_ok(R, fs, label):
                        continue
                    put(i, "" if hold else e["sup"], 1, co, "sup", label, bool(x.grp) or not strong(G, i, co))
            if e.get("cust"):
                for x in p["cust"]:
                    i, label = x
                    if not item_ok(R, fs, label):
                        continue
                    put(i, "" if hold else e["cust"], 1, co, "cust", label, bool(x.grp) or not strong(G, co, i))
        if e.get("peer") and not hold and peer_ok(G, fact, e):
            for i, label in G.rivals(co, chain):
                if fact.get("peer_only") is not None and i not in fact["peer_only"]:
                    continue
                if not item_ok(R, fs, label):
                    continue
                put(i, e["peer"], 1, co, "peer", label, bool(R))      # 경쟁사 번짐은 크기를 모르니 추정
    if hold:
        for r in order:
            if r["lv"] == 1:
                r["hold"] = hold
    if G.direct:
        for r in order:
            if r["lv"] != 1 or not r["dir"] or r["dir"] == "mixed":
                continue
            d = G.direct(r["id"], fact)
            if d in ("up", "down") and d != r["dir"]:
                r["conflict"] = d
                r["dir"] = ""
    for r in [x for x in order if x["lv"] == 1 and x["dir"] and not x.get("est")]:
        if G.is_ent(r["id"]):
            continue
        seen = set()
        for w in list(r["why"]):
            if w["rel"] not in ("sup", "cust") or not w["dir"] or w.get("est") or (w["rel"] + w["dir"]) in seen:
                continue
            seen.add(w["rel"] + w["dir"])
            p = G.partners(r["id"], chain, True)
            for i, label in (p["sup"] if w["rel"] == "sup" else p["cust"]):
                if not item_ok(R, fs, label):
                    continue
                if R and not (strong(G, i, r["id"]) if w["rel"] == "sup" else strong(G, r["id"], i)):
                    continue
                put(i, w["dir"], 2, r["id"], w["rel"] + "2", label)
    order.sort(key=lambda r: r["lv"])
    return order


def sure(r):
    """성적 계산(알림·조용한 종목·공시보다 먼저)에 쓰는 '확인된 방향'인가"""
    return bool(r.get("dir")) and not r.get("est")


def pair_fn(weights, customers=None, sec=None):
    """(공급하는 쪽, 받는 쪽) → {dart, ratio}. v2.html 의 spPair 와 같은 값.
    비중은 DART 공급계약(연환산), 정기보고서 주요 매출처(customers.json), SEC 10-K 주요 고객(customers_sec.json) 가운데 큰 값"""
    wp = (weights or {}).get("pairs") or {}
    cp = dict((sec or {}).get("pairs") or {})
    cp.update((customers or {}).get("pairs") or {})          # 같은 짝이면 정기보고서를 먼저

    def f(sup, cust):
        k = sup + ">" + cust
        p, c = wp.get(k), cp.get(k)
        c = c if c and (c.get("show") or c.get("aff")) else None
        if not p and not c:
            return None
        dart = bool(p and p.get("n"))
        ratio = max((p.get("ratio") or 0) if dart else 0, (c.get("ratio") or 0) if c else 0)
        return {"dart": dart, "ratio": float(ratio)}
    return f


def fact_day(f):
    import datetime as dt
    if f.get("date"):
        return f["date"]
    w = f.get("window_to")
    if not w:
        return ""
    return (dt.datetime.fromisoformat(w.replace("Z", "+00:00")) + dt.timedelta(hours=9)).date().isoformat()


def direct_fn(facts, days=1):
    """회사 id → 그 회사가 이름이 나온 사실의 직접 방향 (날짜별). 번진 방향과 반대면 번진 쪽을 지운다."""
    import datetime as dt
    by = {}
    for f in facts:
        d = fact_day(f)
        for e in f.get("impact") or []:
            if e.get("dir") in ("up", "down") and d:
                by.setdefault(e["co"], []).append((d, e["dir"], f.get("id")))

    def g(co, fact):
        d0 = fact_day(fact)
        if not d0:
            return ""
        t0 = dt.date.fromisoformat(d0)
        seen = set()
        for d, di, fid in by.get(co, ()):
            if fid == fact.get("id"):
                continue
            if abs((dt.date.fromisoformat(d) - t0).days) <= days:
                seen.add(di)
        return seen.pop() if len(seen) == 1 else ""
    return g


def make(graph, facts=(), weights=None, customers=None, rules=None, sec=None):
    """저장소 파일로 번짐 그래프를 만든다 (레이더·조용한 종목·공시보다 먼저가 같이 쓴다).
    facts 를 주면 '직접 증거 우선'(그 무렵 그 회사 자기 사실과 반대면 번진 방향을 지움)을 켠다."""
    def load(p):
        try:
            return json.loads((ROOT / p).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}
    rules = rules if rules is not None else load_rules()
    weights = weights if weights is not None else load("data/weights.json")
    customers = customers if customers is not None else load("data/customers.json")
    sec = sec if sec is not None else load("data/customers_sec.json")
    return Graph(graph, rules=rules, pair=pair_fn(weights, customers, sec), direct=direct_fn(list(facts)) if facts else None)


def apply_confirms(facts, conf=None):
    """data/confirm.json(tools/promote.py: 나중에 DART·다른 언론으로 확인된 단독 보도)을 사실에 덧입힌다. 새 목록을 돌려준다."""
    if conf is None:
        try:
            conf = json.loads((ROOT / "data/confirm.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            conf = {}
    rows = (conf or {}).get("rows") or {}
    out = []
    for f in facts:
        r = rows.get(f.get("id"))
        if r:
            f = dict(f, promoted=r.get("by"))
            if r.get("by") == "dart":
                f["dart"] = True
            else:
                f["status"] = "confirmed"
        out.append(f)
    return out
