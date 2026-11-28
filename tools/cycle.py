"""산업 사이클 지표 → data/cycle.json (개인판 2 '사이클 지표' 화면, 산업 화면, 겹침 지도)

지표 목록과 각 지표가 어느 산업에 어떤 쪽으로 닿는지는 config/cycle.json.
  - fred    세인트루이스 연준 FRED 의 fredgraph.csv (키 없이)
  - sina    중국 상품선물 연속 월물 일봉 (시나 재경) · sinag 해외 선물 · sinafx 외환
  - bls     미국 노동통계국 공개 API (생산자물가, 키 없이)
  지표마다 alt 에 대신 받을 곳을 적어 두면, 앞 출처가 막힐 때 차례로 시도한다 (GitHub Actions 에서 FRED 가 자주 시간 초과)
  - manual  기사·보고서에서 읽은 값 data/cycle_readings.json (출처 링크 필수)
  - derived 다른 지표로 계산 (정제마진 = (휘발유 2 + 난방유 1 − 원유 3) / 3, 갤런 → 배럴 42)
받지 못한 지표는 이전 값을 그대로 두고 err 에 까닭을 적는다 (화면은 '갱신 실패'로 보인다).

지표마다 계산하는 것 (config/cycle.json 의 rule)
  last·asof        마지막 값과 날짜
  chg3m·chg1y      3달·1년 변화 (%; 금리처럼 diff 인 지표는 %p)
  pct              최근 5년(최소 2년) 가운데 지금 값의 위치(백분위, 0~100)
  phase            사이클 시계: 확장(위치≥50·3달 상승) 둔화(≥50·하락) 수축(<50·하락) 회복(<50·상승) 제자리(3달 변화가 작음)
                   기록이 2년보다 짧으면 phase 없음('기록 쌓는 중')
  s                그림용 값 (일간은 주마다 마지막 값, 5년치 / 월간은 10년치)

  python tools/cycle.py                      받기 (GitHub Actions 에서 돈다. 이 작업 공간에서는 바깥 사이트가 막혀 있다)
  python tools/cycle.py --offline            받지 않고 있는 값과 기사 값으로 다시 계산
  python tools/cycle.py add <지표 id> <YYYY-MM[-DD]> <값> "<출처 이름>" <URL>   기사에서 읽은 값 넣기
"""
import bisect
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF = ROOT / "config/cycle.json"
OUT = ROOT / "data/cycle.json"
READ = ROOT / "data/cycle_readings.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
PHASE = ("확장", "둔화", "수축", "회복", "제자리")
FETCH_TYPES = ("fred", "sina", "sinag", "sinafx", "bls")


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def get(url, hdr=None, tries=2, timeout=12, deadline=30):
    """deadline: 한 번 받는 데 쓰는 전체 시간 상한(초). 느리게 조금씩 흘러오는 응답에 묶이지 않게 조각으로 읽는다"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=dict({"User-Agent": UA, "Accept": "*/*"}, **(hdr or {})))
            t0, buf = time.time(), []
            with urllib.request.urlopen(req, timeout=timeout) as r:
                while True:
                    b = r.read(65536)
                    if not b:
                        break
                    buf.append(b)
                    if time.time() - t0 > deadline:
                        raise TimeoutError("%d초 안에 다 받지 못함" % deadline)
            return b"".join(buf).decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            if getattr(e, "code", 0) == 404:
                break
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(str(last)[:120])


# ── 받기
def parse_fred(text):
    rows = []
    for r in list(csv.reader(io.StringIO(text)))[1:]:
        if len(r) < 2 or not re.match(r"^\d{4}-\d{2}-\d{2}$", r[0]):
            continue
        try:
            rows.append((r[0], float(r[1])))
        except ValueError:                       # '.' = 값 없음
            continue
    return rows


def parse_sina(text):
    """중국 선물 {d, c} 와 해외 선물 {date, close} 둘 다 읽는다"""
    m = re.search(r"\((\[.*\])\)", text, re.S)
    if not m:
        return []
    rows = []
    for b in json.loads(m.group(1)):
        d = b.get("d") or b.get("date")
        try:
            v = float(b.get("c") if b.get("c") is not None else b.get("close"))
        except (TypeError, ValueError):
            continue
        if v > 0 and re.match(r"^\d{4}-\d{2}-\d{2}$", str(d)):
            rows.append((d, v))
    return sorted(dict(rows).items())


def parse_sinafx(text):
    """시나 외환 일봉: "날짜,시가,고가,저가,종가|..." 꼴의 문자열"""
    m = re.search(r'"([^"]+)"', text)
    rows = {}
    for part in (m.group(1) if m else "").split("|"):
        f = part.split(",")
        if len(f) >= 5 and re.match(r"^\d{4}-\d{2}-\d{2}$", f[0]):
            try:
                v = float(f[4])
            except ValueError:
                continue
            if v > 0:
                rows[f[0]] = v
    return sorted(rows.items())


def parse_bls(text):
    d = json.loads(text)
    rows = []
    for ser in ((d.get("Results") or {}).get("series") or []):
        for o in ser.get("data") or []:
            p = str(o.get("period") or "")
            if re.match(r"^M(0[1-9]|1[0-2])$", p):
                try:
                    rows.append(("%s-%s-01" % (o["year"], p[1:]), float(o["value"])))
                except (KeyError, ValueError):
                    continue
    return sorted(dict(rows).items())


def fetch(src):
    t = src.get("type")
    if t == "fred":
        start = (dt.date.today() - dt.timedelta(days=3653 + 120)).isoformat()      # 10년 남짓만 (파일을 작게)
        key = os.environ.get("FRED_API_KEY")
        if key:                                       # 키가 있으면 공식 API (csv 주소가 막힐 때를 대비)
            d = json.loads(get("https://api.stlouisfed.org/fred/series/observations?series_id=%s&api_key=%s&file_type=json&observation_start=%s"
                               % (src["sym"], key, start)))
            return [(o["date"], float(o["value"])) for o in d.get("observations") or [] if o.get("value") not in (".", "", None)]
        return parse_fred(get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=%s&cosd=%s" % (src["sym"], start)))
    if t == "sina":
        s = src["sym"]
        return parse_sina(get("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%%20_%s=/"
                              "InnerFuturesNewService.getDailyKLine?symbol=%s" % (s, s), {"Referer": "https://finance.sina.com.cn"}))
    if t == "sinag":                                  # 해외 선물 (브렌트 OIL, WTI CL, 옥수수 C, 밀 W, 면화 CT …)
        s = src["sym"]
        return parse_sina(get("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%%20_%s=/"
                              "GlobalFuturesService.getGlobalFuturesDailyKLine?symbol=%s" % (s, s), {"Referer": "https://finance.sina.com.cn"}))
    if t == "sinafx":
        s = src["sym"]
        return parse_sinafx(get("https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%%20_%s=/NewForexService.getDayKLine?symbol=%s"
                                % (s, s), {"Referer": "https://finance.sina.com.cn"}))
    if t == "bls":                                    # 미국 노동통계국 공개 API v1 (키 없이, 10년)
        y = dt.date.today().year
        body = json.dumps({"seriesid": [src["sym"]], "startyear": str(y - 9), "endyear": str(y)}).encode()
        req = urllib.request.Request("https://api.bls.gov/publicAPI/v1/timeseries/data/", data=body,
                                     headers={"User-Agent": UA, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return parse_bls(r.read().decode("utf-8", "replace"))
    raise ValueError("받을 수 없는 출처: %s" % t)


def manual_rows(readings, iid):
    out = {}
    for r in (readings or {}).get("rows") or []:
        if r.get("id") != iid:
            continue
        d = str(r.get("d") or "")
        if re.match(r"^\d{4}-\d{2}$", d):
            d += "-01"
        if re.match(r"^\d{4}-\d{2}-\d{2}$", d) and isinstance(r.get("v"), (int, float)):
            out[d] = float(r["v"])
    return sorted(out.items())


def derive_crack(g, h, w):
    """(휘발유 2 + 난방유 1) × 42 − 원유 3, 배럴당 → 3 으로 나눔. 세 값이 다 있는 날만"""
    gd, hd, wd = dict(g), dict(h), dict(w)
    return [(d, round((2 * gd[d] * 42 + hd[d] * 42 - 3 * wd[d]) / 3, 3)) for d in sorted(gd) if d in hd and d in wd]


# ── 계산
def thin(rows, freq, years):
    """그림용: 일간은 주마다 마지막 값(최근 years 년), 월간은 최근 10년"""
    if not rows:
        return []
    last = dt.date.fromisoformat(rows[-1][0])
    if freq == "m":
        cut = (last - dt.timedelta(days=3653)).isoformat()
        return [(d, v) for d, v in rows if d >= cut]
    cut = (last - dt.timedelta(days=int(365.25 * years) + 7)).isoformat()
    wk = {}
    for d, v in rows:
        if d < cut:
            continue
        y, w, _ = dt.date.fromisoformat(d).isocalendar()
        wk[(y, w)] = (d, v)
    out = [wk[k] for k in sorted(wk)]
    if out and out[-1][0] != rows[-1][0]:
        out[-1] = rows[-1]
    return out


def at_or_before(rows, day):
    i = bisect.bisect_right([d for d, _ in rows], day) - 1
    return rows[i] if i >= 0 else None


def change(rows, days, diff):
    if len(rows) < 2:
        return None
    d0 = (dt.date.fromisoformat(rows[-1][0]) - dt.timedelta(days=days)).isoformat()
    p = at_or_before(rows, d0)
    if not p or p[0] < (dt.date.fromisoformat(d0) - dt.timedelta(days=45)).isoformat():
        return None                                   # 그 무렵 값이 없다 (기록이 짧음)
    if diff:
        return round(rows[-1][1] - p[1], 3)
    return round((rows[-1][1] / p[1] - 1) * 100, 2) if p[1] else None


def position(rows, years, min_years):
    """최근 years 년 가운데 지금 값의 백분위. 기록이 min_years 보다 짧으면 None"""
    if not rows:
        return None, 0
    last = dt.date.fromisoformat(rows[-1][0])
    span = (last - dt.date.fromisoformat(rows[0][0])).days / 365.25
    if span < min_years:
        return None, round(span, 1)
    cut = (last - dt.timedelta(days=int(365.25 * years))).isoformat()
    vals = [v for d, v in rows if d >= cut]
    if len(vals) < 12:                                # 띄엄띄엄한 기사 값 몇 개로는 위치를 매기지 않는다
        return None, round(min(span, years), 1)
    x = rows[-1][1]
    return round(sum(1 for v in vals if v <= x) / len(vals) * 100, 1), round(min(span, years), 1)


def phase(pct, chg3, diff, rule):
    if pct is None or chg3 is None:
        return None
    band = rule.get("band_diff", 0.1) if diff else rule.get("band_pct", 2.0)
    if abs(chg3) < band:
        return "제자리"
    if pct >= 50:
        return "확장" if chg3 > 0 else "둔화"
    return "회복" if chg3 > 0 else "수축"


def stats(rows, ind, rule):
    diff = bool(ind.get("diff"))
    pct, span = position(rows, rule.get("years", 5), rule.get("min_years", 2))
    c3 = change(rows, 91, diff)
    return {"last": rows[-1][1], "asof": rows[-1][0], "chg3m": c3, "chg1y": change(rows, 365, diff),
            "pct": pct, "span": span, "phase": phase(pct, c3, diff, rule)}


def build(conf, raw, readings, old=None, errs=None, used=None, now=None):
    """raw: {지표 id: [(날짜, 값)] 전체 기록}. 받지 못한 지표(errs)는 old 의 값을 그대로 둔다.
    used: {지표 id: 실제로 받은 출처}. 대신 받은 출처(alt)면 그 단위·설명을 쓴다"""
    rule, out, old, errs, used = conf.get("rule") or {}, {}, (old or {}).get("ind") or {}, errs or {}, used or {}
    for ind in conf.get("ind") or []:
        iid, src = ind["id"], ind.get("src") or {}
        rows = raw.get(iid)
        if src.get("type") == "manual":
            rows = manual_rows(readings, iid)
        elif src.get("type") == "derived" and iid == "crack":
            g, h, w = raw.get("gasoline_ny"), raw.get("heating_ny"), raw.get("wti")
            rows = derive_crack(g, h, w) if g and h and w else None
        meta = {k: ind[k] for k in ("name", "unit", "freq", "chains", "why", "note", "hide", "diff", "rights") if k in ind}
        u = used.get(iid) or src
        meta["src"] = u.get("type")
        if u is not src:                              # 대신 받은 출처: 단위·빈도·설명이 다를 수 있다
            for k in ("unit", "freq"):
                if u.get(k):
                    meta[k] = u[k]
            if u.get("note"):
                meta["note"] = u["note"]
        if not rows:
            if iid in old and old[iid].get("s"):
                out[iid] = dict(old[iid], **meta, err=errs.get(iid) or "이번에 받지 못함", stale=True)
            else:
                out[iid] = dict(meta, err=errs.get(iid) or ("기사 값 없음" if src.get("type") == "manual" else "받지 못함"))
            continue
        e = dict(meta, **stats(rows, ind, rule))
        e["s"] = [[d, round(v, 4)] for d, v in thin(rows, ind.get("freq"), rule.get("years", 5))]
        if src.get("type") == "manual":
            e["refs"] = [r for r in (readings or {}).get("rows") or [] if r.get("id") == iid][-6:]
        out[iid] = e
    return {"updated": (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rule": rule, "ind": out}


# ── 기사 값 넣기
def add_reading(readings, conf, iid, d, v, src, url):
    ids = {i["id"]: i for i in conf.get("ind") or []}
    if iid not in ids or (ids[iid].get("src") or {}).get("type") != "manual":
        raise ValueError("기사 값을 넣을 수 있는 지표가 아님: %s (manual 인 것: %s)" % (
            iid, ", ".join(k for k, i in ids.items() if (i.get("src") or {}).get("type") == "manual")))
    if not re.match(r"^\d{4}-\d{2}(-\d{2})?$", d):
        raise ValueError("날짜는 YYYY-MM 또는 YYYY-MM-DD")
    if not re.match(r"^https?://", url or "") or "news.google.com" in url:
        raise ValueError("원문 URL 이 필요하다 (구글 뉴스 링크는 안 됨)")
    if not src:
        raise ValueError("출처 이름이 필요하다")
    v = float(v)
    rows = [r for r in readings.setdefault("rows", []) if not (r.get("id") == iid and r.get("d") == d)]
    rows.append({"id": iid, "d": d, "v": v, "src": src, "url": url})
    readings["rows"] = sorted(rows, key=lambda r: (r["id"], r["d"]))
    return readings


def main(argv):
    conf = load(CONF, {}) or {}
    readings = load(READ, {"rows": []}) or {"rows": []}
    if argv[:1] == ["add"]:
        if len(argv) != 6:
            print(__doc__)
            return 2
        add_reading(readings, conf, *argv[1:6])
        save(READ, readings)
        print("넣음:", argv[1:4])
        return 0
    old = load(OUT, {}) or {}
    raw, errs, dead, used = {}, {}, {}, {}
    if "--offline" not in argv:
        for ind in conf.get("ind") or []:
            cands = [c for c in [ind.get("src") or {}] + list(ind.get("alt") or []) if c.get("type") in FETCH_TYPES]
            for src in cands:                         # 첫 출처가 막히면 대신 받을 곳(alt)을 차례로
                if dead.get(src["type"], 0) >= 3:     # 한 출처가 연달아 3번 막히면 그 출처는 이번에 건너뛴다 (시간 초과로 전체가 멈추지 않게)
                    errs[ind["id"]] = "출처가 연달아 막혀 건너뜀"
                    continue
                try:
                    rows = fetch(src)
                    if len(rows) < 2:
                        raise RuntimeError("값이 너무 적음 (%d)" % len(rows))
                    raw[ind["id"]], used[ind["id"]] = rows, src
                    dead[src["type"]] = 0
                    errs.pop(ind["id"], None)
                    break
                except Exception as e:  # noqa: BLE001
                    errs[ind["id"]] = "%s: %s" % (src["type"], str(e)[:90])
                    dead[src["type"]] = dead.get(src["type"], 0) + 1
                finally:
                    time.sleep(0.4)
            if cands:
                print("  받음 %-14s %s" % (ind["id"], used[ind["id"]]) if ind["id"] in raw else "  실패 %-14s %s" % (ind["id"], errs.get(ind["id"])), flush=True)
    res = build(conf, raw, readings, old, errs, used)
    save(OUT, res)
    ok = [k for k, v in res["ind"].items() if not v.get("err")]
    print("사이클 지표: %d개 갱신 · 실패 %d개" % (len(ok), len(res["ind"]) - len(ok)))
    for k, v in res["ind"].items():
        print("  %-14s %s %s %s %s%s" % (k, v.get("asof"), v.get("last"), v.get("phase"), v.get("pct"),
                                          (" ← " + v["err"]) if v.get("err") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
