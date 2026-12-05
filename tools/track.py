"""추정 성적표 T+14 / 30 / 90 → data/track.json ('성적표' 화면, 메인 화면 4번째 칸)

한다리가 공급망 지도로 계산한 '수혜 가능·피해 가능'(Tier 4 추정, 번지는 곳 1단계)이 그 뒤 실제로 어땠는지 채점한다.
규칙은 config/score_rules.json 의 track (결과를 보기 전에 고정. 바꾸면 version 을 올린다).

  - 대상: 기사에 이름이 없는데 공급망 1단계로 방향이 붙은 회사(번지는 곳). 정부·고객군 묶음은 뺀다.
    거래 크기가 확인된 연결(sure)과 크기를 몰라 방향을 짐작한 연결(est)은 따로 센다.
    비교용으로 기사에 이름이 나온 회사(direct)도 같은 잣대로 잰다.
  - 기준 시점: 사용자가 그 사실을 볼 수 있었던 뒤의 첫 종가 (반응 괴리와 같다: tools/reactions.py base_index).
  - T+N: 기준일 + N일(달력) 이전 마지막 종가. 그 날이 아직 안 왔으면 '채점 전'.
  - 결과: 지수 대비 초과 수익률을 방향에 맞춰(호재 그대로, 악재 부호 뒤집기) 잰다.
    +edge 이상 맞음 · −edge 이하 틀림 · 그 사이 보합. 주가가 없으면 '채점 불가'(사유 남김).
  - 사실 하나 = 표본 하나: 한 사실이 여러 회사로 번지면 그 방향 회사들의 평균 하나. 표본이 부풀지 않게.
  - 기준율: 같은 기간·같은 지수의 모든 종목 가운데 지수를 이긴(악재면 진) 비율 = 아무거나 골랐을 때.
  - 틀린 까닭(T+30 기준, 규칙으로 붙임. 여러 개 가능):
      own   그 회사 자기 소식이 그 기간에 반대 방향으로 나옴
      est   거래 크기를 모르는 연결이었음
      small 확인된 거래지만 그 회사 매출·매입의 2% 미만
      priced 기준일 전 5거래일에 이미 예상 방향으로 3%p 넘게 움직였음 (선반영)
      market 같은 기간 지수 자체가 예상 반대로 5% 넘게 움직였음 (초과 수익률로 걸러도 흔들릴 수 있다)
      (없으면 unknown — 원인 미상)
  - replay / live: 고정일(fixed) 전에 화면에 나온 사실은 '지난 기록 채점'(규칙을 정한 뒤 과거에 대어 본 것)이라 판정과 따로 보인다.
  - 그날 기준 (HEF-T01 F-011, 2026-12-02): 사실 하나의 번짐 대상은 '그 사실 날짜에 알 수 있었던 것'으로만 정한다.
      · 공급망 그래프: DART 계약 비중은 그날까지 공시된 계약으로 다시 계산(weights.build(today=그날)),
        정기보고서 주요 고객은 공시일이 그날 전, SEC 10-K 주요 고객은 회계기간 말일 + 120일(제출 기한 여유) 전, 핵심 거래는 확인한 날이 그날 전
        → 나중에 생긴 근거로 '확인된 연결(sure)'이 되는 일이 없다. 지도에만 있는 관계는 '추정(est)'으로 남는다 (CEO 결정 2026-12-02: 빼지 않고 따로 셈)
      · 직접 증거 우선: 그날까지 나온 그 회사 자기 사실만 (다음 날 반대 사실이 과거 번짐을 지우지 않게)
      · 단독 보도 승격(confirm.json): 승격된 날(at) 전에는 승격 전 상태로 채점하고, 승격 뒤 번진 대상은 승격 시각 기준의 새 표본(ev=promo)
      · live 표본은 처음 채점할 때의 대상을 data/track.json 에서 이어받아 고정한다 (나중 자료가 지난 예측을 바꾸지 않게)

  python tools/track.py
  python -m unittest test_track.py
"""
import bisect
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead as L  # noqa: E402
import reactions as RX  # noqa: E402
import spreadrules as SR  # noqa: E402
import stats as S  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "track.json"
DEF = {"horizons": [14, 30, 90], "main": 30, "edge": 2.0, "min_n": 30, "small": 2.0, "priced": 3.0, "market": 5.0}
GROUPS = ("sure", "est", "direct")
HOLD_EST = "보류 (공개 시점 미입증 관계 — 연구용)"


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def exit_index(days, i0, n):
    """기준일 + n일(달력) 이전 마지막 거래일. 그 날이 마지막 주가보다 뒤면 None (채점 전)"""
    target = (dt.date.fromisoformat(days[i0]) + dt.timedelta(days=n)).isoformat()
    if target > days[-1]:
        return None
    return bisect.bisect_right(days, target) - 1


def outcome(sx, edge):
    return "hit" if sx >= edge else "miss" if sx <= -edge else "flat"


def miss_tags(r, own_dirs, series, bench, i0, i1, R):
    tags = []
    if any(d and d != r["dir"] for d in own_dirs):
        tags.append("own")
    if r.get("est"):
        tags.append("est")
    elif r.get("w") is not None and r["w"] < R["small"]:
        tags.append("small")
    sg = 1 if r["dir"] == "up" else -1
    if i0 >= 5:
        x = RX.ret_between(series, bench, i0 - 5, i0)
        if x and sg * (x[0] - x[1]) >= R["priced"]:
            tags.append("priced")
    _, b0 = RX.close_on_or_before(bench["d"], bench["c"], series["d"][i0])
    _, b1 = RX.close_on_or_before(bench["d"], bench["c"], series["d"][i1])
    if b0 and b1 and sg * (b1 / b0 - 1) * 100 <= -R["market"]:
        tags.append("market")
    return tags or ["unknown"]


def targets(G, f, is_ent):
    """사실 하나 → [(회사, 방향, 묶음, 비중)] : 번진 1단계(sure/est)와 이름 나온 회사(direct)"""
    out = []
    for r in SR.spread(G, f):
        d = r.get("dir")
        if d not in ("up", "down") or is_ent(r["id"]):
            continue
        if r["lv"] == 0:
            out.append((r["id"], d, "direct", None))
        elif r["lv"] == 1:
            w = None
            why = (r.get("why") or [{}])[0]
            rel = str(why.get("rel", "")).replace("2", "")
            if rel in ("sup", "cust") and G.pair:
                p = G.pair(r["id"], why["via"]) if rel == "sup" else G.pair(why["via"], r["id"])
                w = p["ratio"] if p and p.get("ratio") else None
            out.append((r["id"], d, "est" if r.get("est") else "sure", w))
    return out


def own_dirs_fn(facts):
    """회사 → [(날짜, 방향)] : 그 회사 이름이 나온 사실의 직접 방향"""
    by = {}
    for f in facts:
        day = SR.fact_day(f)
        for e in f.get("impact") or []:
            if e.get("dir") in ("up", "down"):
                by.setdefault(e["co"], []).append((day, e["dir"]))
    return by


def events_of(f, conf):
    """사실 하나 → [(기준일, 그날 상태의 사실, 종류)]. conf 가 None 이면 예전처럼 주어진 사실 하나 (승격 반영된 그대로)."""
    day = SR.fact_day(f)
    if conf is None:
        return [(day, f, "")]
    out = [(day, SR.apply_confirms([f], conf, as_of=day)[0], "")]
    r = ((conf or {}).get("rows") or {}).get(f.get("id"))
    pd = SR.promo_day(r)
    if r and pd and pd > day:                           # 승격이 사실 날짜 뒤 → 승격 시각 기준 새 표본
        g = SR.apply_confirms([f], conf)[0]
        out.append((pd, dict(g, window_to=r["at"]), "promo"))
    return out


def build(facts, G, series_of, bench_of, today, rules=None, fixed="", universe=None, is_ent=lambda i: False,
          conf=None, frozen=None):
    """G: 번짐 그래프, 또는 '그날 → 그날 기준 그래프' 함수 (F-011). conf: confirm.json (주면 승격을 그날 기준으로).
    frozen: {(사실 id, 기준일): [(회사, 방향, 묶음, 비중)]} — live 표본을 처음 채점한 대상으로 고정"""
    R = dict(DEF, **(rules or {}))
    H = [int(h) for h in R["horizons"]]
    base = RX.Base(universe or [], series_of, bench_of) if universe else None
    own = own_dirs_fn(facts)
    G_at = G if (callable(G) and not hasattr(G, "outs")) else (lambda _day: G)
    frozen = frozen or {}
    rows, seen = [], set()
    for f0 in sorted(facts, key=lambda x: (SR.fact_day(x), x.get("id") or "")):
        if RX.skip_reason(f0):
            continue
        for day, f, ev in events_of(f0, conf):
            mode = "live" if fixed and day >= fixed else "replay"
            fz = frozen.get((f["id"], day)) if mode == "live" else None
            tg = fz if fz is not None else targets(G_at(day), f, is_ent)
            for cid, d, grp, w in tg:
                if any((cid, d, dd) in seen for dd in (day, SR.fact_day(f0))):
                    continue                                    # 같은 사실이 먼저 같은 회사·방향으로 채점됨 (승격 전)
                seen.add((cid, d, day))
                row = {"f": f["id"], "co": cid, "dir": d, "g": grp, "d0": day, "m": mode}
                if ev:
                    row["ev"] = ev
                if fz is not None:
                    row["fz"] = 1                               # 처음 채점한 대상 그대로 (고정)
                if w is not None:
                    row["w"] = round(w, 1)
                s = series_of(cid)
                bs = bench_of(s.get("b")) if s else None
                if not s or not s.get("d") or not bs or not bs.get("d"):
                    row["un"] = "no_price" if not s else "no_bench"
                    rows.append(row)
                    continue
                i0 = RX.base_index(s["d"], f, s.get("u"))
                if i0 is None or i0 >= len(s["d"]):
                    row["un"] = "pending"
                    rows.append(row)
                    continue
                row["b"], row["bk"] = s["d"][i0], s.get("b")
                sg = 1 if d == "up" else -1
                for h in H:
                    i1 = exit_index(s["d"], i0, h)
                    if i1 is None or i1 <= i0:
                        continue
                    x = RX.ret_between(s, bs, i0, i1)
                    if not x:
                        continue
                    sx = round(sg * (x[0] - x[1]), 2)
                    row["x%d" % h] = sx
                    row["o%d" % h] = outcome(sx, R["edge"])
                    row["e%d" % h] = s["d"][i1]
                    if h == R["main"] and row["o%d" % h] == "miss":
                        near = [dd for (dday, dd) in own.get(cid, []) if day <= dday <= s["d"][i1]]
                        row["why"] = miss_tags(dict(row, est=(grp == "est")), near, s, bs, i0, i1, R)
                rows.append(row)
    return {"updated": today, "rules_v": R.get("v"), "fixed": fixed, "horizons": H, "main": R["main"], "edge": R["edge"],
            "stats": stats(rows, H, R, base), "tags": tag_counts(rows, R["main"]), "unscored": unscored(rows),
            "rows": sorted(rows, key=lambda r: (r["d0"], r["f"]), reverse=True)[:600]}


def stats(rows, H, R, base):
    out = {}
    for mode in ("live", "replay"):
        out[mode] = {}
        for grp in GROUPS:
            g = {}
            for h in H:
                k = "x%d" % h
                per = {}
                for r in rows:
                    if r["m"] == mode and r["g"] == grp and r.get(k) is not None:
                        per.setdefault((r["f"], r["dir"]), []).append(r)
                xs, bases, outs = [], [], {"hit": 0, "miss": 0, "flat": 0}
                for (fid, d), rs in per.items():
                    x = sum(r[k] for r in rs) / len(rs)
                    xs.append(x)
                    outs[outcome(x, R["edge"])] += 1
                    if base:
                        br = [base.rate(r["bk"], r["b"], r["e%d" % h]) for r in rs]
                        br = [b for b in br if b is not None]
                        if br:
                            p = sum(b[0] for b in br) / len(br)
                            bases.append(p if d == "up" else 1 - p)
                sm = S.summary(xs, R["min_n"])
                sm["vs_base"] = S.rate_vs_base(sum(1 for x in xs if x > 0), len(xs), sum(bases) / len(bases) if bases else None, R["min_n"])
                sm.update(outs)
                g["h%d" % h] = sm
            g["pending"] = len({(r["f"], r["dir"]) for r in rows if r["m"] == mode and r["g"] == grp and r.get("b") and r.get("x%d" % H[0]) is None})
            if mode == "replay" and grp == "est":
                # HEF-T01 F-011: 지난 기록을 다시 채점할 때 '추정'은 그때 공개됐는지 입증 못 한 지도 관계 → 엄격한 판정에서 보류
                # (CEO 결정 2026-12-02: 빼지 않고 따로 센다 — 숫자는 남기고 판정만 보류)
                for h in H:
                    sm = g.get("h%d" % h) or {}
                    if sm.get("n"):
                        sm["verdict"] = HOLD_EST
                        if sm.get("vs_base"):
                            sm["vs_base"]["verdict"] = HOLD_EST
                g["pit"] = "PIT_UNKNOWN_AVAILABILITY"
            out[mode][grp] = g
    return out


def tag_counts(rows, main):
    c = {}
    for r in rows:
        if r.get("o%d" % main) == "miss" and r["g"] != "direct":
            for t in r.get("why") or []:
                c[t] = c.get(t, 0) + 1
    return c


def unscored(rows):
    c = {}
    for r in rows:
        if r.get("un"):
            c[r["un"]] = c.get(r["un"], 0) + 1
    return c


SEC_LAG_DAYS = 120      # 10-K 주요 고객: 회계기간 말일 + 120일이 지나야 그날 알 수 있었던 것으로 본다 (제출 기한 60~90일 + 여유)
PIT_V = 1               # 그날 기준 규칙 판 (이 판으로 만든 track.json 의 live 표본만 다음 실행에서 고정해 이어받는다)


def pit_world(graph, facts, rules=None, pit=None, pit_mode="strict"):
    """'그날 → 그날 기준 번짐 그래프' 함수 (HEF-T01 F-011). 계약 비중은 weights.build(today=그날)로 다시 센다"""
    import customers as CU  # noqa: E402
    import weights as W  # noqa: E402
    companies = load(ROOT / "config/companies.json", {}) or {}
    alias = load(ROOT / "config/party_alias.json", {}) or {}
    deals = (load(ROOT / "data/deals.json", {}) or {}).get("rows") or []
    ledger = load(ROOT / "data/contracts.json", {}) or {}
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    rows, _ = W.merge_ledger(ledger, deals, today)
    old = (load(ROOT / "data/contracts_old.json", {}) or {}).get("rows") or {}
    all_rows = W.merge_rows(old, rows)
    resolve = W.Resolver(companies, graph.get("names") or {}, alias, graph.get("en"))
    gnames = graph.get("names") or {}

    def nm(i):
        return (companies.get(i) or {}).get("name") or (gnames.get(i) or [i])[0]

    def aff(a, b):
        ga, gb = CU.group_of(nm(a)), CU.group_of(nm(b))
        return bool(ga) and ga == gb
    cus = (load(ROOT / "data/customers.json", {}) or {}).get("pairs") or {}
    sec = (load(ROOT / "data/customers_sec.json", {}) or {}).get("pairs") or {}
    core_dates = {c["sup"] + ">" + c["cust"]: c.get("checked") or "" for c in
                  ((load(ROOT / "config/core_edges.json", {}) or {}).get("edges") or [])}
    rules = rules if rules is not None else SR.load_rules()
    cache = {}

    def at(day):
        if day not in cache:
            w = W.build(all_rows, resolve, graph.get("edges") or [], day, aff=aff)
            c = {k: v for k, v in cus.items() if (v.get("date") or "9999") < day}
            lag = (dt.date.fromisoformat(day) - dt.timedelta(days=SEC_LAG_DAYS)).isoformat()
            sc = {k: v for k, v in sec.items() if (v.get("date") or "9999") < lag}
            cache[day] = SR.make(graph, facts, weights=w, customers={"pairs": c}, rules=rules, sec={"pairs": sc},
                                 as_of=day, core_dates=core_dates, pit=pit, pit_mode=pit_mode)
        return cache[day]
    return at


def frozen_from(prev):
    """지난 track.json 의 live 표본 → {(사실 id, 기준일): [(회사, 방향, 묶음, 비중)]}. 같은 그날 기준 규칙 판일 때만"""
    if not prev or prev.get("pit_v") != PIT_V:
        return {}
    out = {}
    for r in prev.get("rows") or []:
        if r.get("m") == "live":
            out.setdefault((r["f"], r["d0"]), []).append((r["co"], r["dir"], r["g"], r.get("w")))
    return out


def main():
    cfg = load(ROOT / "config/score_rules.json", {}) or {}
    rules = dict(cfg.get("track") or {})
    fixed = (cfg.get("track") or {}).get("fixed") or cfg.get("fixed") or ""
    month, digest = load(ROOT / "data/digest_month.json", {}), load(ROOT / "data/digest.json", {})
    facts = [dict(f, chain=ch) for ch, f in L.fact_list(month, digest)]        # 승격은 그날 기준으로 build 안에서
    conf = load(ROOT / "data/confirm.json", {}) or {}
    graph = load(ROOT / "data/graph.json", {}) or {}
    G_at = pit_world(graph, facts)
    is_ent = SR.make(graph, []).is_ent
    cache = {}

    def series_of(cid):
        if cid not in cache:
            cache[cid] = load(RX.PRICES / "c" / ("%s.json" % cid))
        return cache[cid]

    def bench_of(key):
        return series_of("_" + key) if key else None
    universe = [p.stem for p in (RX.PRICES / "c").glob("*.json") if not p.stem.startswith("_")]
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    frozen = frozen_from(load(OUT, {}))
    res = build(facts, G_at, series_of, bench_of, today, rules, fixed, universe, is_ent, conf=conf, frozen=frozen)
    res["pit_v"] = PIT_V
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    m = res["main"]
    for mode in ("live", "replay"):
        for grp in GROUPS:
            h = res["stats"][mode][grp]["h%d" % m]
            v = h["vs_base"]
            print("%s %s T+%d: 표본 %d · 맞음 %d 틀림 %d 보합 %d · 평균 %s%%p %s · 이긴 비율 %s%% (기준 %s%%) %s · 채점 전 %d" % (
                mode, grp, m, h["n"], h["hit"], h["miss"], h["flat"], h["mean"], h["verdict"], v["rate"], v["base"], v["verdict"],
                res["stats"][mode][grp]["pending"]))
    print("틀린 까닭:", res["tags"], "· 채점 불가:", res["unscored"], "· 고정 이어받음:", len(frozen), "· 승격 표본:",
          sum(1 for r in res["rows"] if r.get("ev") == "promo"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
