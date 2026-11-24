"""닮은 과거 사례 장부 → data/cases.json (연쇄 카드의 1·2·3차 순서와 조건 검색 '닮은 과거'의 근거)

공식으로 점수를 만들지 않고, 실제로 있었던 일에서 잰다.
  사건  : DART 단일판매·공급계약(수주) 공시 (data/contracts_old.json 3년치 + data/contracts.json).
          같은 회사·같은 금액이 60일 안에 또 나오면(정정 공시) 처음 것 하나만 센다.
  누가  : 수주한 회사(0차) + 공급망 지도에서 그 회사에 물건을 대는 공급사(1차) → 그 공급사의 공급사(2차) → 한 다리 더(3차).
          수주는 위쪽(공급사 방향)으로 번진다. 정부·고객군 같은 묶음 칸은 거치지 않는다.
  공시 직후 반응(pre): 공시일 전 마지막 종가 → 다음 거래일 종가. 시장이 이미 바로 반영했는지 본다.
  잰 값 : 공시 다음 거래일 종가(사용자가 실제로 살 수 있었던 가장 이른 값)에서 1·5·20거래일 뒤까지 비교 지수 대비 초과 수익률.
          같은 회사·같은 단계는 20거래일 안에 한 번만 센다(같은 소식으로 표본이 부풀지 않게).
  기준선: 같은 기간 모든 종목의 아무 날 20거래일 초과 수익률 (아무 종목이나 골랐을 때).

나누는 기준 (사전에 정한 것만 — 결과를 보고 고르지 않는다)
  단계(hop 0~3) × 근거(경로의 모든 선이 A·B 등급인가, C가 섞였나) × 수주 크기(매출 대비 <5%, 5~20%, 20%+)
  품목 맞음/어긋남: 수주 품목과 거래 품목이 같은 갈래에서 어긋나는 경로(번짐 계산이 막는 것)가 정말 덜 반응하는지

판정: n<30 이면 '판단 보류'. 95% 구간이 기준선보다 위면 '반응 있음', 아래면 '역반응', 겹치면 '기준선과 구별 안 됨'.
연쇄 카드는 이 판정을 그대로 보여 주고(숨기지 않는다), 순서를 정할 때 사례 수로 줄인 평균(shrink)을 약하게 쓴다.

주가는 data/prices/long(약 3년, 주 1회) 앞에 data/prices/c(최근 1년, 하루 두 번)를 이어 붙인 것. 긴 기록이 아직 없으면 1년치만. 투자 추천이 아니다.

  python tools/cases.py
"""
import datetime as dt
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import spreadrules  # noqa: E402
import prices as PR  # noqa: E402

OUT = ROOT / "data" / "cases.json"
HORIZONS = (1, 5, 20)
MAIN = 20
LAG_DAYS = 20
DEDUPE = 20          # 같은 회사·같은 단계는 20거래일에 한 번
MIN_N = 30
SHRINK = 30          # 사례가 적으면 평균을 0 쪽으로 당기는 세기 (n/(n+30))
MAX_HOP = 3
SIZE_CUTS = ((5, "s"), (20, "m"))      # 매출 대비 % : <5 s, 5~20 m, 20+ l
SIZE_TEXT = {"s": "매출 대비 5% 미만", "m": "매출 대비 5~20%", "l": "매출 대비 20% 이상"}


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Prices:
    """종목별 날짜→종가, 비교 지수 대비 초과 수익률"""

    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.cache = {}

    def series(self, cid):
        if cid not in self.cache:
            self.cache[cid] = PR.load_series(cid, self.root)      # 긴 기록(long/, 약 3년) + 최근(c/)
        return self.cache[cid]

    def bench(self, key):
        return self.series("_" + key) if key else None

    def path(self, cid, day, n=LAG_DAYS):
        """day(YYYY-MM-DD) 다음 거래일 종가에서 1..n 거래일 뒤까지의 초과 수익률(%) 목록. 모자라면 있는 만큼."""
        p = self.series(cid)
        if not p:
            return None
        b = self.bench(p.get("b"))
        if not b:
            return None
        bmap = dict(zip(b["d"], b["c"]))
        d, c = p["d"], p["c"]
        i0 = next((i for i, x in enumerate(d) if x > day), None)
        if i0 is None or d[i0] not in bmap or not c[i0]:
            return None
        b0 = bmap[d[i0]]
        pre = None                                         # 공시 직후 반응: 공시일 전 마지막 종가 → 진입 종가
        j = i0 - 1
        while j >= 0 and d[j] >= day:
            j -= 1
        if j >= 0 and d[j] in bmap and c[j] and bmap[d[j]]:
            pre = round(((c[i0] / c[j]) - (b0 / bmap[d[j]])) * 100, 3)
        out = []
        for k in range(1, n + 1):
            i = i0 + k
            if i >= len(d) or d[i] not in bmap or not c[i] or not b0:
                break
            out.append(round(((c[i] / c[i0]) - (bmap[d[i]] / b0)) * 100, 3))
        return {"entry": d[i0], "idx": i0, "x": out, "pre": pre}


def size_key(ratio):
    r = ratio or 0
    for cut, k in SIZE_CUTS:
        if r < cut:
            return k
    return "l"


def events(rows):
    """수주 공시 → 정정 공시를 걸러낸 사건 목록 (날짜순)"""
    ev = []
    for rcp, r in rows.items():
        if r.get("kind") != "수주" or not r.get("co") or not r.get("date"):
            continue
        ev.append(dict(r, rcp=rcp))
    ev.sort(key=lambda r: (r["date"], r["rcp"]))
    out, last = [], {}
    for r in ev:
        k = (r["co"], r.get("amt"))
        d = dt.date.fromisoformat(r["date"])
        if k in last and (d - last[k]).days <= 60:
            continue
        last[k] = d
        out.append(r)
    return out


class Chain:
    """공급망 지도에서 위쪽(공급사)으로 올라가는 경로"""

    def __init__(self, graph, evidence, rules):
        self.names = graph.get("names") or {}
        self.R = spreadrules.Rules(rules) if rules else None
        ev = (evidence or {}).get("edges") or {}
        self.ins = {}
        for e in graph.get("edges") or []:
            m = e[4] if len(e) > 4 and isinstance(e[4], dict) else {}
            if spreadrules.rel_type(e[2], m) != "trade" or m.get("ended"):
                continue
            if self.is_ent(e[0]) or self.is_ent(e[1]):
                continue
            g = (ev.get(e[0] + ">" + e[1]) or {}).get("g") or "C"
            self.ins.setdefault(e[1], []).append((e[0], e[2], g, tuple(e[3] if len(e) > 3 and isinstance(e[3], list) else [])))

    def is_ent(self, cid):
        n = self.names.get(cid)
        return bool(n) and n[1] == "—"

    def paths(self, co, what):
        """co 에서 위쪽으로 MAX_HOP 단계까지: [(hop, 회사, 근거 'AB'|'C', 품목 'ok'|'off', 거친 회사들)]"""
        fs = spreadrules.scopes_of(self.R, what or "", "fact") if self.R else {}
        out, best = [], {co: 0}
        frontier = [(co, "AB", "ok", (co,), None)]
        for hop in range(1, MAX_HOP + 1):
            nxt = []
            for node, grade, item, trail, chs in frontier:
                for sup, label, g, ech in self.ins.get(node, ()):
                    if sup in trail:
                        continue
                    if chs is not None and ech and not (set(ech) & set(chs)):
                        continue                             # 2차부터는 같은 산업 지도 안에서만 (번짐 계산과 같은 규칙)
                    gr = "AB" if grade == "AB" and g in ("A", "B") else "C"
                    it = item if (not self.R or spreadrules.item_ok(self.R, fs, label)) else "off"
                    if sup in best and best[sup] < hop:
                        continue
                    best[sup] = hop
                    rec = (hop, sup, gr, it, trail + (sup,))
                    out.append(rec)
                    nxt.append((sup, gr, it, trail + (sup,), set(ech) if ech else chs))
            frontier = nxt
        return out


def stat(xs):
    n = len(xs)
    if not n:
        return {"n": 0}
    m = statistics.fmean(xs)
    sd = statistics.stdev(xs) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else 0.0
    return {"n": n, "mean": round(m, 2), "med": round(statistics.median(xs), 2),
            "hit": round(sum(1 for x in xs if x > 0) / n * 100, 1),
            "lo": round(m - 1.96 * se, 2), "hi": round(m + 1.96 * se, 2),
            "shrunk": round(m * n / (n + SHRINK), 2)}


def verdict(s, base):
    if s.get("n", 0) < MIN_N:
        return "hold"
    b = base.get("mean", 0.0)
    if s["lo"] > b:
        return "up"
    if s["hi"] < b:
        return "down"
    return "same"


VERDICT_TEXT = {"hold": "판단 보류 (사례 30건 미만)", "up": "반응 있음 (기준선보다 높음)",
                "down": "역반응 (기준선보다 낮음)", "same": "기준선과 구별 안 됨"}


def lag(paths):
    """1..20거래일 평균 누적 초과 수익률과, 20일 값의 절반에 처음 닿은 날"""
    cum = []
    for k in range(LAG_DAYS):
        xs = [p[k] for p in paths if len(p) > k]
        if len(xs) < max(5, len(paths) // 2):
            break
        cum.append(round(statistics.fmean(xs), 2))
    half = None
    if cum and abs(cum[-1]) > 0.3:
        for i, v in enumerate(cum):
            if v * cum[-1] > 0 and abs(v) >= abs(cum[-1]) / 2:
                half = i + 1
                break
    return {"cum": cum, "half": half}


def baseline(prices, ids, start, h=MAIN):
    """같은 기간 모든 종목의 h거래일 초과 수익률 (5거래일 간격으로 뽑는다)"""
    xs = []
    for cid in ids:
        p = prices.series(cid)
        if not p:
            continue
        b = prices.bench(p.get("b"))
        if not b:
            continue
        bmap = dict(zip(b["d"], b["c"]))
        d, c = p["d"], p["c"]
        for i in range(0, len(d) - h, 5):
            if d[i] < start or d[i] not in bmap or d[i + h] not in bmap or not c[i] or not bmap[d[i]]:
                continue
            xs.append(((c[i + h] / c[i]) - (bmap[d[i + h]] / bmap[d[i]])) * 100)
    return stat(xs)


def build(root=ROOT, today=None):
    root = Path(root)
    graph = load(root / "data" / "graph.json", {}) or {}
    evid = load(root / "data" / "edge_evidence.json", {}) or {}
    rules = spreadrules.load_rules(root / "config" / "spread_rules.json")
    rows = dict((load(root / "data" / "contracts_old.json", {}) or {}).get("rows") or {})
    rows.update((load(root / "data" / "contracts.json", {}) or {}).get("rows") or {})
    prices = Prices(root)
    chain = Chain(graph, evid, rules)
    ev = events(rows)

    obs = {}           # 그룹 키 → [20일 값]
    pre = {}           # 그룹 키 → [공시 직후 반응]
    paths = {}         # 그룹 키 → [1..20 경로]
    seen = {}          # (회사, 단계) → 마지막으로 센 진입일 인덱스
    used = 0
    first_day = None
    examples = {}
    for r in ev:
        base0 = prices.path(r["co"], r["date"])
        if not base0:
            continue
        used += 1
        first_day = min(first_day or base0["entry"], base0["entry"])
        sz = size_key(r.get("ratio"))
        cand = [(0, r["co"], "AB", "ok", (r["co"],))] + chain.paths(r["co"], r.get("what"))
        for hop, cid, gr, it, trail in cand:
            pth = base0 if hop == 0 else prices.path(cid, r["date"])
            if not pth or len(pth["x"]) < MAIN:
                continue
            k0 = (cid, hop)
            if k0 in seen and pth["idx"] - seen[k0] < DEDUPE:
                continue
            seen[k0] = pth["idx"]
            v = pth["x"][MAIN - 1]
            keys = ["h%d" % hop, "h%d|%s" % (hop, gr), "h%d|%s" % (hop, sz), "h%d|%s|%s" % (hop, gr, sz)]
            if hop:
                keys.append("h%d|item_%s" % (hop, it))
            for k in keys:
                obs.setdefault(k, []).append(v)
                if pth.get("pre") is not None:
                    pre.setdefault(k, []).append(pth["pre"])
                paths.setdefault(k, []).append(pth["x"])
            if hop and gr == "AB" and it == "ok":
                ex = examples.setdefault("h%d" % hop, [])
                if len(ex) < 400:
                    ex.append({"d": r["date"], "co": r["co"], "via": list(trail), "x": round(v, 1),
                               "what": (r.get("what") or "")[:40], "ratio": r.get("ratio")})

    ids = sorted({p.stem for p in (root / "data" / "prices" / "c").glob("*.json") if not p.stem.startswith("_")} |
                 {p.stem for p in (root / "data" / "prices" / "long").glob("*.json") if not p.stem.startswith("_")})
    base = baseline(prices, ids, first_day or "0000")
    groups = {}
    for k in sorted(obs):
        s = stat(obs[k])
        s["v"] = verdict(s, base)
        if s["n"] >= 10:
            s["lag"] = lag(paths[k])
        if len(pre.get(k) or []) >= 10:
            p0 = stat(pre[k])
            s["pre"] = {x: p0[x] for x in ("n", "mean", "med", "hit", "lo", "hi")}
        groups[k] = s
    # 단계별 대표 사례: 20일 값이 큰 쪽·작은 쪽을 함께 (좋은 것만 고르지 않는다)
    ex_out = {}
    for k, xs in examples.items():
        xs.sort(key=lambda e: e["x"])
        pick = xs[-3:][::-1] + xs[:2] if len(xs) > 5 else xs
        ex_out[k] = pick
    now = (today or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "updated": now,
        "about": "DART 수주 공시 뒤 수주 회사(0차)와 공급망 위쪽 1·2·3차 공급사의 지수 대비 20거래일 초과 수익률. 공식이 아니라 실제 사례. 투자 추천이 아님.",
        "horizon": MAIN, "min_n": MIN_N, "shrink": SHRINK,
        "events": {"all": len(ev), "priced": used, "from": first_day},
        "base": base,
        "groups": groups,
        "text": {"v": VERDICT_TEXT, "size": SIZE_TEXT},
        "examples": ex_out,
    }


def main(argv=None):
    res = build()
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    g = res["groups"]
    print("닮은 과거 사례: 수주 %d건 중 주가 있는 %d건 · 기준선 %s" % (res["events"]["all"], res["events"]["priced"], res["base"]))
    for h in range(0, MAX_HOP + 1):
        s = g.get("h%d" % h, {"n": 0})
        print("  %d차: n=%s 평균 %s 중앙 %s 적중 %s%% [%s, %s] → %s" % (h, s.get("n"), s.get("mean"), s.get("med"), s.get("hit"),
                                                                 s.get("lo"), s.get("hi"), VERDICT_TEXT.get(s.get("v"), "-")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
