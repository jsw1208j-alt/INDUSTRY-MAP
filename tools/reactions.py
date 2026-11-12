"""호재·악재 표시 뒤 실제 주가 반응 → data/prices/reactions.json ('반응 괴리' 화면, 방향 표시 성적)

사실 날짜 전 마지막 거래일 종가를 기준으로 5거래일 뒤(아직 5일이 안 됐으면 마지막 거래일)까지
종목 수익률에서 같은 기간 비교 지수 수익률을 뺀 '초과 수익률'을 잰다. 사실에 이름이 나오고
호재(up)·악재(down) 표시가 붙은 종목만 본다. 같은 종목·같은 날·같은 방향은 한 번만 센다.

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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data/prices"
WIN = 5
EDGE = 3.0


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


def kind(direction, ex):
    if direction == "up":
        return "weak" if ex <= -EDGE else ("hit" if ex >= EDGE else "flat")
    return "strong" if ex >= EDGE else ("hit" if ex <= -EDGE else "flat")


def build(facts, series_of, bench_of, now=None, win=WIN):
    rows, seen = [], set()
    for f in sorted(facts, key=lambda x: (x.get("date") or "", x.get("id") or "")):
        d0 = f.get("date") or (f.get("window_to") or "")[:10]
        if not d0:
            continue
        for e in f.get("impact") or []:
            if e.get("dir") not in ("up", "down"):
                continue
            key = (e["co"], d0, e["dir"])
            if key in seen:
                continue
            s = series_of(e["co"])
            if not s:
                continue
            bs = bench_of(s.get("b"))
            if not bs or not bs.get("d"):                # 비교 지수가 없으면 '지수 대비'를 잴 수 없으니 넣지 않는다
                continue
            x = react(s, bs, d0, win)
            if not x:
                continue
            seen.add(key)
            x.update({"f": f["id"], "co": e["co"], "dir": e["dir"], "d0": d0, "k": kind(e["dir"], x["ex"])})
            rows.append(x)
    stats = {}
    for d in ("up", "down"):
        done = [r for r in rows if r["dir"] == d and r["n"] >= win]
        hit = [r for r in done if (r["ex"] > 0 if d == "up" else r["ex"] < 0)]
        stats[d] = {"n": len(done), "agree": len(hit),
                    "avg": round(sum(r["ex"] for r in done) / len(done), 2) if done else None}
    rows.sort(key=lambda r: (r["d0"], r["f"]), reverse=True)
    return {"updated": (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "win": win, "edge": EDGE, "rows": rows, "stats": stats}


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
    res = build(facts, series_of, bench_of)
    (PRICES).mkdir(parents=True, exist_ok=True)
    (PRICES / "reactions.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    s = res["stats"]
    print("반응: %d건 · 호재 표시 %d건 중 %d건이 지수보다 나음 · 악재 표시 %d건 중 %d건이 지수보다 못함"
          % (len(res["rows"]), s["up"]["n"], s["up"]["agree"], s["down"]["n"], s["down"]["agree"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
