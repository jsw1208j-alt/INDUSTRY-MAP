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


def build(facts, G, series_of, bench_of, today, rules=None, fixed="", universe=None, is_ent=lambda i: False):
    R = dict(DEF, **(rules or {}))
    H = [int(h) for h in R["horizons"]]
    base = RX.Base(universe or [], series_of, bench_of) if universe else None
    own = own_dirs_fn(facts)
    rows, seen = [], set()
    for f in sorted(facts, key=lambda x: (SR.fact_day(x), x.get("id") or "")):
        if RX.skip_reason(f):
            continue
        day = SR.fact_day(f)
        mode = "live" if fixed and day >= fixed else "replay"
        for cid, d, grp, w in targets(G, f, is_ent):
            key = (cid, d, day)
            if key in seen:
                continue
            seen.add(key)
            row = {"f": f["id"], "co": cid, "dir": d, "g": grp, "d0": day, "m": mode}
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


def main():
    cfg = load(ROOT / "config/score_rules.json", {}) or {}
    rules = dict(cfg.get("track") or {})
    fixed = (cfg.get("track") or {}).get("fixed") or cfg.get("fixed") or ""
    month, digest = load(ROOT / "data/digest_month.json", {}), load(ROOT / "data/digest.json", {})
    facts = SR.apply_confirms([dict(f, chain=ch) for ch, f in L.fact_list(month, digest)])
    graph = load(ROOT / "data/graph.json", {}) or {}
    G = SR.make(graph, facts)
    is_ent = G.is_ent
    cache = {}

    def series_of(cid):
        if cid not in cache:
            cache[cid] = load(RX.PRICES / "c" / ("%s.json" % cid))
        return cache[cid]

    def bench_of(key):
        return series_of("_" + key) if key else None
    universe = [p.stem for p in (RX.PRICES / "c").glob("*.json") if not p.stem.startswith("_")]
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    res = build(facts, G, series_of, bench_of, today, rules, fixed, universe, is_ent)
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    m = res["main"]
    for mode in ("live", "replay"):
        for grp in GROUPS:
            h = res["stats"][mode][grp]["h%d" % m]
            v = h["vs_base"]
            print("%s %s T+%d: 표본 %d · 맞음 %d 틀림 %d 보합 %d · 평균 %s%%p %s · 이긴 비율 %s%% (기준 %s%%) %s · 채점 전 %d" % (
                mode, grp, m, h["n"], h["hit"], h["miss"], h["flat"], h["mean"], h["verdict"], v["rate"], v["base"], v["verdict"],
                res["stats"][mode][grp]["pending"]))
    print("틀린 까닭:", res["tags"], "· 채점 불가:", res["unscored"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
