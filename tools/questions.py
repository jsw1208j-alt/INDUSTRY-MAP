"""시장 질문 시나리오 → data/questions.json (개인판 2 '시장 질문' 카드·사건 탭·오늘 탭·내 종목)

질문 8개 · 시나리오 3개 · 조건 4개는 config/questions.json.
조건마다 지금 값을 읽어 ●(on 켜짐) ◐(part 일부) ○(off 아직) ?(unk 모름)을 매긴다.
  read   기사·보고서 값 data/q_readings.json (출처 링크 필수, ttl 이 지나면 '오래됨' → ?)
  cycle  사이클 지표 data/cycle.json (last · chg3m · pct · mom)
  bench  지수 data/prices/c/_<지수>.json (dd = 1년 고점 대비 %)
  calc   기사 값으로 계산 (rate_gap = 미국 기준금리 상단 − 한국 기준금리)
  count  다른 질문 시나리오의 켜진 조건 수 · top  다른 질문에서 가장 많이 켜진 시나리오
켜진 조건 수는 가능성이 아니다. 지금 숫자가 어느 쪽을 더 많이 가리키는지만 센다. 매수·매도 판단을 하지 않는다.
조건 상태가 바뀌면 log 에 날짜와 함께 남긴다 (앞 data/questions.json 과 비교).

  python tools/questions.py                 만들기 (cycle.yml 이 지표를 받은 뒤 돈다)
  python tools/questions.py todo            ? 인 조건과 곧 오래될 조건 (기사 값을 넣어야 할 것)
  python tools/questions.py set <key> <YYYY-MM-DD> <값|on|part|off> "<출처>" <URL> ["메모"]
                                            기사 값 넣기 (on·part·숫자는 URL 필수, off 는 메모 필수)
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "config/questions.json"
READ = ROOT / "data/q_readings.json"
CYCLE = ROOT / "data/cycle.json"
PRICES = ROOT / "data/prices/c"
CAL = ROOT / "config/calendar_fixed.json"
OUT = ROOT / "data/questions.json"
STATES = ("on", "part", "off", "unk")
# 근거의 종류 (config rules.tier). 가중치가 아니라, 켜진 근거가 공식 숫자인지 기사·전망인지 보여 주려는 표시
TIERS = ("공식", "공시", "시장", "조사", "보도", "전망", "연결")


def spec_problems(spec):
    """설정 점검: 근거 종류가 빠졌거나, 한 질문 안에서 같은 근거(같은 값·같은 기준)가 두 번 들어간 곳."""
    out = []
    for q in spec["q"]:
        seen = {}
        for s in q["s"]:
            for c in s["conds"]:
                fid = "%s.%s" % (q["id"], c["id"])
                if c.get("tier") not in TIERS:
                    out.append("%s: 근거 종류(tier)가 없거나 틀림 %r" % (fid, c.get("tier")))
                sig = json.dumps([c["src"], c.get("on")], sort_keys=True, ensure_ascii=False)
                if sig in seen:
                    out.append("%s: %s 와 같은 근거" % (fid, seen[sig]))
                seen.setdefault(sig, fid)
    return out
DEFAULT_TTL = 90
CALC_KEYS = {"rate_gap": ("fed_upper", "bok_rate")}
OPW = {">=": "이상", "<=": "이하", ">": "초과", "<": "미만"}


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p, obj, pretty=False):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(obj, ensure_ascii=False, indent=1) if pretty else json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    Path(p).write_text(txt + "\n", encoding="utf-8")


def save_readings(p, readings):
    """한 줄에 기사 값 하나 (사람이 고치고 비교하기 쉽게)"""
    rows = sorted(readings.get("rows") or [], key=lambda r: (r.get("key", ""), str(r.get("d", ""))))
    head = {k: v for k, v in readings.items() if k != "rows"}
    txt = "{\n" + "".join(" %s: %s,\n" % (json.dumps(k, ensure_ascii=False), json.dumps(v, ensure_ascii=False)) for k, v in head.items())
    txt += ' "rows": [\n' + ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in rows) + "\n ]\n}\n"
    Path(p).write_text(txt, encoding="utf-8")


def today_kst(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    return (now + dt.timedelta(hours=9)).date().isoformat()


def days(a, b):
    """b − a (일)"""
    return (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days


# ── 비교
def test(rule, v):
    if not rule or v is None:
        return False
    op, x = rule
    if op == "between":
        return x[0] <= v < x[1]                         # 아래는 포함, 위는 빼고 (1,300 이상 1,400 미만)
    return {">=": v >= x, "<=": v <= x, ">": v > x, "<": v < x}[op]


def judge(cond, v):
    if test(cond.get("on"), v):
        return "on"
    if test(cond.get("part"), v):
        return "part"
    return "off"


def num(x, u=""):
    if x is None:
        return ""
    if u == "원":
        s = "{:,.0f}".format(x) if abs(x) >= 1000 else ("%g" % x)
    elif abs(x - round(x)) < 1e-9:
        s = "{:,}".format(int(round(x)))
    else:
        s = ("%.2f" % x).rstrip("0").rstrip(".")
    return s + u


def ymd_short(d):
    return "%d/%d" % (int(d[5:7]), int(d[8:10]))


def rule_text(rule, u=""):
    if not rule:
        return ""
    op, x = rule
    if op == "between":
        return "%s 이상 %s 미만" % (num(x[0], u), num(x[1], u))
    return "%s %s" % (num(x, u), OPW[op])


# ── 기사 값
def latest(readings, key, since=None):
    rows = [r for r in (readings or {}).get("rows") or [] if r.get("key") == key and (not since or str(r.get("d", "")) >= since)]
    rows.sort(key=lambda r: str(r.get("d", "")))
    return rows[-1] if rows else None


def from_row(cond, r, today, ttl):
    out = {"d": r.get("d"), "src": r.get("src") or "", "url": r.get("url") or "", "note": r.get("note") or ""}
    if isinstance(r.get("v"), (int, float)):
        out["v"] = r["v"]
        out["vt"] = num(r["v"], cond.get("u", ""))
        s = judge(cond, r["v"]) if (cond.get("on") or cond.get("part")) else "unk"
    else:
        s = r.get("st") if r.get("st") in ("on", "part", "off") else "unk"
    if ttl and r.get("d") and days(r["d"], today) > ttl:
        out.update(s="unk", why="old", last=s)
    else:
        out["s"] = s
    return out


def eval_read(cond, ctx):
    src, ttl = cond["src"], cond.get("ttl", DEFAULT_TTL)
    since = src.get("since")
    r = latest(ctx["readings"], src["key"], since)
    if not r:
        old = latest(ctx["readings"], src["key"]) if since else None
        out = {"s": "unk", "why": "before" if since else "none"}
        if old:
            out["prev"] = {"d": old.get("d"), "vt": num(old["v"], cond.get("u", "")) if isinstance(old.get("v"), (int, float)) else ""}
        return out
    return from_row(cond, r, ctx["today"], ttl)


def eval_calc(cond, ctx):
    f = cond["src"]["f"]
    a, b = (latest(ctx["readings"], k) for k in CALC_KEYS[f])
    if not a or not b or not isinstance(a.get("v"), (int, float)) or not isinstance(b.get("v"), (int, float)):
        return {"s": "unk", "why": "none"}
    v = round(a["v"] - b["v"], 2)
    d = max(str(a["d"]), str(b["d"]))
    out = {"v": v, "vt": "%s (미국 상단 %s − 한국 %s)" % (num(v, "%p"), num(a["v"], "%"), num(b["v"], "%")), "d": d,
           "src": "계산 · %s · %s" % (a.get("src", ""), b.get("src", "")), "url": b.get("url") or a.get("url") or ""}
    ttl = cond.get("ttl", DEFAULT_TTL)
    s = judge(cond, v)
    if ttl and days(min(str(a["d"]), str(b["d"])), ctx["today"]) > ttl:
        out.update(s="unk", why="old", last=s)
    else:
        out["s"] = s
    return out


def mom(series):
    """월간 지표의 전달 대비 %. 마지막 두 값이 이어진 달일 때만"""
    if not series or len(series) < 2:
        return None, None
    (d0, v0), (d1, v1) = series[-2], series[-1]
    m0, m1 = dt.date.fromisoformat(d0), dt.date.fromisoformat(d1)
    if (m1.year * 12 + m1.month) - (m0.year * 12 + m0.month) != 1 or not v0:
        return None, d1
    return round((v1 / v0 - 1) * 100, 2), d1


def eval_cycle(cond, ctx):
    src = cond["src"]
    ind = ((ctx["cycle"] or {}).get("ind") or {}).get(src["ind"])
    if not ind or ind.get("last") is None:
        return {"s": "unk", "why": "fail", "note": (ind or {}).get("err") or "지표 없음"}
    f, u = src.get("f", "last"), cond.get("u", "")
    if f == "mom":
        v, d = mom(ind.get("s"))
        vt = "전달보다 %+.1f%%" % v if v is not None else ""
    elif f == "chg3m":
        v, d = ind.get("chg3m"), ind.get("asof")
        vt = "3달 %+.1f%%" % v if v is not None else ""
    elif f == "pct":
        v, d = ind.get("pct"), ind.get("asof")
        vt = "5년 가운데 아래에서 %s%% 자리" % num(v) if v is not None else ""
    else:
        v, d = ind.get("last"), ind.get("asof")
        vt = num(v, u)
    if v is None:
        return {"s": "unk", "why": "none", "d": d}
    out = {"v": v, "vt": vt, "d": d, "src": "사이클 지표 · " + (ind.get("name") or src["ind"]), "url": "#cycle"}
    s = judge(cond, v)
    ttl = cond.get("ttl", 7 if ind.get("freq") == "d" else 75)
    if ind.get("stale") or ind.get("err"):
        out["note"] = "이번에 받지 못해 이전 값"
    if d and days(d, ctx["today"]) > ttl:
        out.update(s="unk", why="old", last=s)
    else:
        out["s"] = s
    return out


def eval_bench(cond, ctx):
    src = cond["src"]
    p = load(Path(ctx["prices"]) / ("_%s.json" % src["id"]))
    if not p or not p.get("c"):
        return {"s": "unk", "why": "fail", "note": "지수 파일 없음"}
    ds, cs = p["d"], p["c"]
    cut = (dt.date.fromisoformat(ds[-1]) - dt.timedelta(days=365)).isoformat()
    win = [(d, c) for d, c in zip(ds, cs) if d >= cut and c]
    hi_d, hi = max(win, key=lambda x: x[1])
    v = round((cs[-1] / hi - 1) * 100, 1)
    out = {"v": v, "vt": "1년 고점(%s, %s)보다 %+.1f%%" % (num(round(hi)), ymd_short(hi_d), v), "d": ds[-1],
           "src": "주가 · " + (p.get("n") or src["id"]), "url": ""}
    s = judge(cond, v)
    if days(ds[-1], ctx["today"]) > cond.get("ttl", 7):
        out.update(s="unk", why="old", last=s)
    else:
        out["s"] = s
    return out


def eval_count(cond, ctx, res):
    src = cond["src"]
    sc = res.get(src["q"], {}).get(src["s"])
    if not sc:
        return {"s": "unk", "why": "none"}
    n = sum(1 for c in sc if c.get("s") == "on")
    return {"s": judge(cond, n), "v": n, "vt": "%d개 켜짐" % n, "link": "%s.%s" % (src["q"], src["s"])}


def tops(scen):
    """{시나리오 k: [조건 결과]} → 켜진 조건이 가장 많은 시나리오들 (0개뿐이면 없음)"""
    n = {k: sum(1 for c in cs if c.get("s") == "on") for k, cs in scen.items()}
    m = max(n.values()) if n else 0
    return [k for k in sorted(n) if n[k] == m] if m > 0 else []


def eval_top(cond, ctx, res):
    src = cond["src"]
    t = tops(res.get(src["q"], {}))
    if not t:
        return {"s": "unk", "why": "none", "link": src["q"]}
    hit = any(k in src["in"] for k in t)
    return {"s": "on" if hit else "off", "vt": "가장 많이 켜진 쪽: " + "·".join(k.upper() for k in t), "link": src["q"]}


EVAL = {"read": eval_read, "calc": eval_calc, "cycle": eval_cycle, "bench": eval_bench}
LINKS = {"count": eval_count, "top": eval_top}


def evaluate(spec, ctx):
    """{질문 id: {시나리오 k: [조건 결과]}}. 다른 질문을 보는 조건(count·top)은 값이 멈출 때까지 다시 센다"""
    res = {}
    for q in spec["q"]:
        res[q["id"]] = {}
        for s in q["s"]:
            res[q["id"]][s["k"]] = [EVAL[c["src"]["k"]](c, ctx) if c["src"]["k"] in EVAL else {"s": "unk", "why": "none"} for c in s["conds"]]
    for _ in range(4):
        changed = False
        for q in spec["q"]:
            for s in q["s"]:
                for i, c in enumerate(s["conds"]):
                    if c["src"]["k"] in LINKS:
                        r = LINKS[c["src"]["k"]](c, ctx, res)
                        if r != res[q["id"]][s["k"]][i]:
                            res[q["id"]][s["k"]][i], changed = r, True
        if not changed:
            break
    return res


def cal_dates(q, cal, today, n=4):
    out = []
    for e in (cal or {}).get("events") or []:
        if e.get("date", "") >= today and any(m in e.get("what", "") for m in q.get("cal") or []):
            out.append({k: e[k] for k in ("date", "what", "st", "src", "time", "approx") if e.get(k)})
    for e in q.get("dates") or []:
        if e.get("date", "") >= today:
            out.append(dict(e))
    out.sort(key=lambda e: e["date"])
    return out[:n]


def build(spec, readings, cycle, cal, old=None, today=None, prices=PRICES, now=None):
    today = today or today_kst(now)
    ctx = {"readings": readings, "cycle": cycle, "today": today, "prices": prices}
    res = evaluate(spec, ctx)
    oldc, oldlog = {}, list((old or {}).get("log") or [])
    for q in (old or {}).get("q") or []:
        for s in q.get("s") or []:
            for c in s.get("conds") or []:
                oldc["%s.%s" % (q["id"], c["id"])] = c
    log, out_q = [], []
    for q in spec["q"]:
        qs = []
        for s in q["s"]:
            conds = []
            for c, r in zip(s["conds"], res[q["id"]][s["k"]]):
                fid = "%s.%s" % (q["id"], c["id"])
                e = {k: c[k] for k in ("id", "t", "why", "u", "when") if c.get(k)}
                e["kind"] = c["src"]["k"]
                if c.get("tier"):
                    e["tier"] = c["tier"]
                if c.get("on"):
                    e["rule"] = rule_text(c["on"], c.get("u", ""))
                if c.get("part"):
                    e["rulep"] = rule_text(c["part"], c.get("u", ""))
                e.update(r)
                o = oldc.get(fid)
                if o and o.get("t") != e.get("t"):
                    o = None                                   # 조건 자체를 바꿨으면 바뀐 기록으로 세지 않고 새로 시작
                if o and o.get("s") == e["s"]:
                    e["since"] = o.get("since") or today
                else:
                    e["since"] = today
                    if o and o.get("s") in STATES:
                        log.append({"d": today, "q": q["id"], "c": c["id"], "from": o["s"], "to": e["s"]})
                conds.append(e)
            n = {k: sum(1 for c in conds if c["s"] == k) for k in STATES}
            qs.append(dict({k: s[k] for k in ("k", "name", "line", "hits", "checks") if k in s}, n=n, conds=conds))
        t = tops({s["k"]: s["conds"] for s in qs})
        out_q.append(dict({k: q[k] for k in ("id", "name", "q", "easy", "why", "now", "chains", "words", "mkt", "pivot", "links", "cal") if k in q},
                          top=t, dates=cal_dates(q, cal, today), s=qs))
    keep = [x for x in oldlog if days(x["d"], today) <= 120]
    return {"updated": (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"), "asof": today,
            "about": spec.get("about", ""), "q": out_q, "log": (keep + log)[-150:]}


# ── 기사 값 넣기 · 할 일
def read_keys(spec):
    ks = set()
    for q in spec["q"]:
        for s in q["s"]:
            for c in s["conds"]:
                if c["src"]["k"] == "read":
                    ks.add(c["src"]["key"])
                elif c["src"]["k"] == "calc":
                    ks.update(CALC_KEYS[c["src"]["f"]])
    return ks


def add_reading(readings, spec, key, d, val, src, url, note=""):
    if key not in read_keys(spec):
        raise ValueError("조건에 쓰지 않는 key: %s" % key)
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        raise ValueError("날짜는 YYYY-MM-DD")
    if not src:
        raise ValueError("출처 이름이 필요하다")
    row = {"key": key, "d": d, "src": src, "url": url or ""}
    if val in ("on", "part", "off"):
        row["st"] = val
    else:
        try:
            row["v"] = float(val) if "." in str(val) else int(val)
        except ValueError:
            raise ValueError("값은 숫자 또는 on/part/off")
    if (val != "off") and not re.match(r"^https?://", url or ""):
        raise ValueError("켜짐·일부·숫자는 원문 URL 이 필요하다")
    if "news.google.com" in (url or ""):
        raise ValueError("구글 뉴스 링크가 아니라 원문 URL")
    if val == "off" and not url and not note:
        raise ValueError("off 를 출처 없이 넣을 때는 메모(무엇을 확인했나)가 필요하다")
    if note:
        row["note"] = note
    rows = [r for r in readings.setdefault("rows", []) if not (r.get("key") == key and r.get("d") == d)]
    rows.append(row)
    readings["rows"] = rows
    return readings


def todo(out, spec, soon=7):
    lines = []
    ttl = {"%s.%s" % (q["id"], c["id"]): c.get("ttl", DEFAULT_TTL) for q in spec["q"] for s in q["s"] for c in s["conds"]}
    keys = {"%s.%s" % (q["id"], c["id"]): c["src"].get("key") or c["src"].get("f") or c["src"].get("ind") or c["src"].get("id") for q in spec["q"] for s in q["s"] for c in s["conds"]}
    for q in out["q"]:
        for s in q["s"]:
            for c in s["conds"]:
                fid = "%s.%s" % (q["id"], c["id"])
                if c["kind"] in ("count", "top"):
                    continue
                if c["s"] == "unk":
                    lines.append("?  %-11s %-16s %s%s" % (fid, keys[fid], c["t"], (" · " + c["when"]) if c.get("when") else (" · 오래됨" if c.get("why") == "old" else "")))
                elif c.get("d") and c["kind"] == "read" and days(c["d"], out["asof"]) > ttl[fid] - soon:
                    lines.append("곧 %-11s %-16s %s · %s 값" % (fid, keys[fid], c["t"], c["d"]))
    return lines


def main(argv):
    spec = load(SPEC)
    readings = load(READ, {"rows": []}) or {"rows": []}
    if argv[:1] == ["set"]:
        if len(argv) not in (6, 7):
            print(__doc__)
            return 2
        add_reading(readings, spec, *argv[1:7])
        save_readings(READ, readings)
        print("넣음:", argv[1:4])
        return 0
    for p in spec_problems(spec):
        print("설정 점검:", p)
    out = build(spec, readings, load(CYCLE, {}), load(CAL, {}), load(OUT, {}))
    if argv[:1] == ["todo"]:
        print("\n".join(todo(out, spec)) or "할 일 없음")
        return 0
    save(OUT, out)
    for q in out["q"]:
        print("%-8s %s" % (q["id"], "  ".join("%s %d●%d◐%d?" % (s["k"].upper(), s["n"]["on"], s["n"]["part"], s["n"]["unk"]) for s in q["s"])), "→", "·".join(q["top"]).upper() or "-")
    ch = [x for x in out["log"] if x["d"] == out["asof"]]
    print("바뀐 조건 %d개" % len(ch))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
