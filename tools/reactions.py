"""호재·악재 표시 뒤 실제 주가 반응 → data/prices/reactions.json ('반응 괴리' 화면, 방향 표시 성적)

v2 (config/score_rules.json 의 react, 2026-11-21 고정)
  - 기준 시점: 사용자가 그 사실을 볼 수 있었던 때. 요약이 올라온 시각(window_to)이 그 시장 장 마감 전이면
    그날 종가, 뒤면 다음 거래일 종가. 시각이 없으면 사실 날짜 다음 거래일 종가(늦게 잡는 쪽).
    예전처럼 '사실 날짜 전날 종가'에서 재면 기사가 나오기 전에 이미 오른 몫까지 '맞힘'으로 들어가 부풀었다.
  - 거기서 5거래일 뒤(아직 5일이 안 됐으면 마지막 거래일)까지 종목 수익률 − 같은 기간 비교 지수 수익률 = 초과 수익률.
    20·60거래일도 함께 잰다(공급망 효과는 몇 주~몇 달에 걸쳐 나타난다).
  - 채점에서 빼는 것: 시장·증권사 의견 갈래(주가 등락·목표주가가 곧 사실), 'N% 올랐다'·목표주가 문장,
    제목만 확인·이미 공개된 일·같은 일의 재탕. (줄은 남기고 skip 사유를 적는다)
  - 사실 하나는 한 번만 센다: 이름이 나온 회사가 여럿이면 그 방향 회사들의 평균 하나.
  - 기준율: 같은 기간·같은 지수의 모든 종목 가운데 지수를 이긴(악재면 진) 비율의 평균.
    '호재 52% 맞힘'이 의미 있으려면 아무 종목이나 골랐을 때보다 높아야 한다.
  - stats_v1 은 예전 방식 그대로 함께 남긴다(바꾼 뒤 숫자가 어떻게 달라졌는지 보이려고).

  k = "weak"   호재인데 초과 수익률이 -3% 이하
      "strong" 악재인데 초과 수익률이 +3% 이상
      "hit"    방향대로 3% 넘게 움직임
      "flat"   3% 안쪽
성적(stats)은 5거래일이 다 지난 것만 센다. 주가 전망이 아니라 지난 반응의 기록이다.

  python tools/reactions.py
"""
import bisect
import datetime as dt
import json
import re
import sys
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:                                     # pragma: no cover
    ZoneInfo = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stats as S  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data/prices"
WIN = 5
EDGE = 3.0
HORIZONS = (5, 20, 60)
SKIP_KINDS = {"market", "view"}
SKIP_TEXT = re.compile(r"\d+(\.\d+)?\s*%\s*(대\s*)?(올랐|뛰었|급등|상승|내렸|빠졌|급락|하락)|목표\s*주가|상한가|하한가|신고가|신저가")

# 시장별 장 마감 (현지 시각). 통화로 시장을 가늠한다
CLOSE = {"KRW": ("Asia/Seoul", 15, 30), "JPY": ("Asia/Tokyo", 15, 0), "USD": ("America/New_York", 16, 0),
         "TWD": ("Asia/Taipei", 13, 30), "HKD": ("Asia/Hong_Kong", 16, 0), "CNY": ("Asia/Shanghai", 15, 0),
         "EUR": ("Europe/Berlin", 17, 30), "GBP": ("Europe/London", 16, 30), "CHF": ("Europe/Zurich", 17, 30)}


def local_day_after_close(iso, cur):
    """요약이 올라온 시각 → (그 시장의 날짜, 장 마감 뒤였나)"""
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None, None
    tz, hh, mm = CLOSE.get(cur or "KRW", CLOSE["KRW"])
    z = ZoneInfo(tz) if ZoneInfo else dt.timezone(dt.timedelta(hours=9))
    lt = t.astimezone(z)
    return lt.date().isoformat(), (lt.hour, lt.minute) >= (hh, mm)


def base_index(days, f, cur):
    """기준 종가의 자리: 사용자가 볼 수 있었던 뒤의 첫 종가"""
    w = f.get("window_to")
    if w:
        d, after = local_day_after_close(w, cur)
        if d:
            i = bisect.bisect_left(days, d)
            if i < len(days) and days[i] == d and after:
                i += 1
            return i
    d0 = f.get("date") or ""
    return bisect.bisect_right(days, d0) if d0 else None


def skip_reason(f, rules=None):
    rules = rules or {}
    kinds = set(rules.get("skip_kinds") or SKIP_KINDS)
    rx = re.compile(rules["skip_text"]) if rules.get("skip_text") else SKIP_TEXT
    if f.get("kind") in kinds:
        return "kind"
    if rx.search((f.get("text") or "") + " " + (f.get("why") or "")):
        return "price"
    if f.get("basis") == "title":
        return "title"
    if f.get("late"):
        return "late"
    if f.get("update_of"):
        return "repeat"
    return None


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def close_on_or_before(days, closes, day):
    i = bisect.bisect_right(days, day) - 1
    return (days[i], closes[i]) if i >= 0 else (None, None)


def react(series, bench, d0, win=WIN):
    """series·bench: {"d": [...], "c": [...]}. d0 = 사실 날짜. → dict 또는 None"""
    days, closes = series.get("d") or [], series.get("c") or []
    i0 = bisect.bisect_left(days, d0) - 1          # 사실 날짜 전 마지막 거래일
    if i0 < 0 or i0 + 1 >= len(days):
        return None
    i1 = min(i0 + win, len(days) - 1)
    b_day, e_day = days[i0], days[i1]
    r = (closes[i1] / closes[i0] - 1) * 100
    br = 0.0
    if bench and bench.get("d"):
        _, b0 = close_on_or_before(bench["d"], bench["c"], b_day)
        _, b1 = close_on_or_before(bench["d"], bench["c"], e_day)
        if b0 and b1:
            br = (b1 / b0 - 1) * 100
    return {"b": b_day, "e": e_day, "n": i1 - i0, "r": round(r, 2), "br": round(br, 2), "ex": round(r - br, 2)}


def ret_between(series, bench, i0, i1):
    days, closes = series["d"], series["c"]
    if not closes[i0]:
        return None
    r = (closes[i1] / closes[i0] - 1) * 100
    _, b0 = close_on_or_before(bench["d"], bench["c"], days[i0])
    _, b1 = close_on_or_before(bench["d"], bench["c"], days[i1])
    br = (b1 / b0 - 1) * 100 if b0 and b1 else 0.0
    return r, br


def react_from(series, bench, i0, win=WIN):
    days = series.get("d") or []
    if i0 is None or i0 < 0 or i0 >= len(days) or i0 + 1 >= len(days):
        return None
    i1 = min(i0 + win, len(days) - 1)
    x = ret_between(series, bench, i0, i1)
    if not x:
        return None
    r, br = x
    out = {"b": days[i0], "e": days[i1], "n": i1 - i0, "r": round(r, 2), "br": round(br, 2), "ex": round(r - br, 2)}
    for h in HORIZONS[1:]:
        if i0 + h < len(days):
            y = ret_between(series, bench, i0, i0 + h)
            if y:
                out["ex%d" % h] = round(y[0] - y[1], 2)
    return out


class Base:
    """같은 지수에 묶인 모든 종목으로 '아무거나 골랐을 때' 지수를 이길 확률을 잰다"""

    def __init__(self, universe, series_of, bench_of):
        self.by, self.series_of, self.bench_of, self.memo = {}, series_of, bench_of, {}
        for cid in universe:
            s = series_of(cid)
            if s and s.get("b") and s.get("d"):
                self.by.setdefault(s["b"], []).append(cid)

    def rate(self, bkey, d0, d1):
        k = (bkey, d0, d1)
        if k in self.memo:
            return self.memo[k]
        bs = self.bench_of(bkey)
        if not bs or not bs.get("d"):
            return None
        _, b0 = close_on_or_before(bs["d"], bs["c"], d0)
        _, b1 = close_on_or_before(bs["d"], bs["c"], d1)
        if not b0 or not b1:
            return None
        br = (b1 / b0 - 1) * 100
        up = n = 0
        tot = 0.0
        for cid in self.by.get(bkey, []):
            s = self.series_of(cid)
            ds = s["d"]
            i0, i1 = bisect.bisect_left(ds, d0), bisect.bisect_left(ds, d1)
            if i0 >= len(ds) or i1 >= len(ds) or ds[i0] != d0 or ds[i1] != d1 or not s["c"][i0]:
                continue
            ex = (s["c"][i1] / s["c"][i0] - 1) * 100 - br
            n += 1
            up += ex > 0
            tot += ex
        self.memo[k] = (up / n, tot / n) if n >= 20 else None   # (지수를 이긴 비율, 평균 초과 수익률)
        return self.memo[k]


def kind(direction, ex):
    if direction == "up":
        return "weak" if ex <= -EDGE else ("hit" if ex >= EDGE else "flat")
    return "strong" if ex >= EDGE else ("hit" if ex <= -EDGE else "flat")


def stats_v1(facts, series_of, bench_of, win=WIN):
    """예전 방식 (사실 날짜 전날 종가 · 회사마다 한 번 · 빼는 것 없음) — 비교용으로만 남긴다"""
    rows, seen = [], set()
    for f in facts:
        d0 = f.get("date") or (f.get("window_to") or "")[:10]
        for e in f.get("impact") or [] if d0 else []:
            if e.get("dir") not in ("up", "down") or (e["co"], d0, e["dir"]) in seen:
                continue
            s = series_of(e["co"])
            bs = bench_of(s.get("b")) if s else None
            x = react(s, bs, d0, win) if bs and bs.get("d") else None
            if x:
                seen.add((e["co"], d0, e["dir"]))
                rows.append(dict(x, dir=e["dir"]))
    out = {}
    for d in ("up", "down"):
        done = [r for r in rows if r["dir"] == d and r["n"] >= win]
        hit = [r for r in done if (r["ex"] > 0 if d == "up" else r["ex"] < 0)]
        out[d] = {"n": len(done), "agree": len(hit),
                  "avg": round(sum(r["ex"] for r in done) / len(done), 2) if done else None}
    return out


def build(facts, series_of, bench_of, now=None, win=WIN, rules=None, universe=None):
    rules = rules or {}
    win = int(rules.get("win") or win)
    rows, seen = [], set()
    facts = sorted(facts, key=lambda x: (x.get("date") or "", x.get("id") or ""))
    base = Base(universe or [], series_of, bench_of) if universe else None
    for f in facts:
        d0 = f.get("date") or (f.get("window_to") or "")[:10]
        if not d0:
            continue
        why = skip_reason(f, rules)
        for e in f.get("impact") or []:
            if e.get("dir") not in ("up", "down"):
                continue
            key = (e["co"], d0, e["dir"])            # 같은 회사·같은 날·같은 방향은 한 줄 (같은 일이 두 사실로 실려도 한 번)
            if key in seen:
                continue
            s = series_of(e["co"])
            if not s:
                continue
            bs = bench_of(s.get("b"))
            if not bs or not bs.get("d"):                # 비교 지수가 없으면 '지수 대비'를 잴 수 없으니 넣지 않는다
                continue
            x = react_from(s, bs, base_index(s["d"], f, s.get("u")), win)
            if not x:
                continue
            seen.add(key)
            x.update({"f": f["id"], "co": e["co"], "dir": e["dir"], "d0": d0, "k": kind(e["dir"], x["ex"]), "bk": s.get("b")})
            if why:
                x["skip"] = why
            rows.append(x)
    # 사실 하나 = 표본 하나 (그 방향 회사들의 평균)
    per = {}
    for r in rows:
        if r.get("skip"):
            continue
        per.setdefault((r["f"], r["dir"]), []).append(r)
    stats = {}
    for d in ("up", "down"):
        sg = 1 if d == "up" else -1
        out = {}
        for h in [win] + [x for x in HORIZONS if x > win]:
            k = "ex" if h == win else "ex%d" % h
            xs, bases, adj = [], [], []
            for (fid, dd), rs in per.items():
                if dd != d:
                    continue
                done = [r for r in rs if (r["n"] >= win if h == win else r.get(k) is not None)]
                if not done:
                    continue
                x = sg * sum(r[k] for r in done) / len(done)
                xs.append(x)
                if base and h == win:
                    br = [base.rate(r["bk"], r["b"], r["e"]) for r in done]
                    br = [b for b in br if b is not None]
                    if br:
                        p_up = sum(b[0] for b in br) / len(br)
                        bases.append(p_up if d == "up" else 1 - p_up)
                        adj.append(x - sg * sum(b[1] for b in br) / len(br))
            sm = S.summary(xs)
            if h == win:
                k_hit = sum(1 for x in xs if x > 0)
                sm["vs_base"] = S.rate_vs_base(k_hit, len(xs), sum(bases) / len(bases) if bases else None)
                sm["vs_all"] = S.summary(adj)     # 같은 기간·같은 지수 '아무 종목 평균'보다 나았나
            out["h%d" % h] = sm
        stats[d] = out
    skipped = {}
    for r in rows:
        if r.get("skip"):
            skipped[r["skip"]] = skipped.get(r["skip"], 0) + 1
    rows.sort(key=lambda r: (r["d0"], r["f"]), reverse=True)
    return {"updated": (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rules_v": 2, "win": win, "edge": EDGE, "rows": rows, "stats": stats, "skipped": skipped,
            "stats_v1": stats_v1(facts, series_of, bench_of, win)}


def main():
    facts, seen = [], set()
    for n in ("data/digest.json", "data/digest_month.json"):
        for v in ((load(ROOT / n, {}) or {}).get("chains") or {}).values():
            for f in v:
                if f["id"] not in seen:
                    seen.add(f["id"])
                    facts.append(f)
    cache = {}

    def series_of(cid):
        if cid not in cache:
            cache[cid] = load(PRICES / "c" / ("%s.json" % cid))
        return cache[cid]

    def bench_of(key):
        return series_of("_" + key) if key else None
    rules = (load(ROOT / "config/score_rules.json", {}) or {}).get("react") or {}
    universe = [p.stem for p in (PRICES / "c").glob("*.json") if not p.stem.startswith("_")]
    res = build(facts, series_of, bench_of, rules=rules, universe=universe)
    (PRICES).mkdir(parents=True, exist_ok=True)
    (PRICES / "reactions.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    for d, nm in (("up", "호재"), ("down", "악재")):
        h = res["stats"][d]["h%d" % res["win"]]
        v = h["vs_base"]
        o = res["stats_v1"][d]
        a = h["vs_all"]
        print("%s 표시: 사실 %d개 · 맞힘 %s%% (구간 %s) · 기준율 %s%% · %s | 아무 종목 대비 평균 %s%%p %s %s | 예전 방식 %d건 중 %d건"
              % (nm, h["n"], v["rate"], v["ci"], v["base"], v["verdict"], a["mean"], a["ci"], a["verdict"], o["n"], o["agree"]))
    print("채점 제외:", res["skipped"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
