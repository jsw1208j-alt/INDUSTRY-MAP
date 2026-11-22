"""캘린더 재료 합치기 → data/calendar.json (화면의 캘린더·내 종목 캘린더가 읽는다)

  1) config/calendar_fixed.json : 직접 확인한 고정 일정 (금리 결정·물가·고용·휴장·산업 행사·관행상 실적 시기). 출처 링크 포함
  2) 규칙 일정                   : 한국 옵션 만기(매달 둘째 목요일, 3·6·9·12월 동시만기), 미국 옵션 만기(셋째 금요일, 분기 쿼드러플 위칭),
                                  수출입동향(매달 1일), 관세청 10일·20일 수출(11일·21일), 정기보고서 제출 기한
                                  휴장일이면 만기는 앞 거래일로, 보고서 기한은 다음 평일로 옮긴다
  3) 공급계약 기간 끝            : data/contracts.json · contracts_old.json 의 계약 종료일 (DART 공급계약 공시)
  4) IR 개최                     : data/ir_events.json (tools/ir_events.py 가 공시 원문에서 읽은 날짜)
  catalysts·실적 일정·이슈 다음 단계는 화면이 따로 읽어 합친다 (data/catalysts.json · earnings.json · issues.json).

  st: 확정(기관·회사가 정함) · 예정(잠정 일정) · 예상(관행·계산)
  python tools/cal_build.py
  python -m unittest test_calendar.py
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXED = ROOT / "config" / "calendar_fixed.json"
OUT = ROOT / "data" / "calendar.json"
PAST_DAYS = 14
AHEAD_DAYS = 420
QUARTER = (3, 6, 9, 12)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def D(s):
    return dt.date.fromisoformat(s)


def holidays(fixed, region):
    return {e["date"] for e in fixed.get("events") or [] if e.get("cat") == "market" and e.get("region") == region and "휴장 ·" in (e.get("what") or "")}


def nth_weekday(y, m, weekday, n):
    d = dt.date(y, m, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def prev_open(d, hol):
    while d.weekday() >= 5 or d.isoformat() in hol:
        d -= dt.timedelta(days=1)
    return d


def next_open(d, hol):
    while d.weekday() >= 5 or d.isoformat() in hol:
        d += dt.timedelta(days=1)
    return d


def months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def rule_events(start, end, kr_hol, us_hol):
    out = []
    for y, m in months(start, end):
        q = m in QUARTER
        d = prev_open(nth_weekday(y, m, 3, 2), kr_hol)                       # 둘째 목요일
        out.append({"date": d.isoformat(), "what": ("한국 선물·옵션 동시만기" if q else "한국 옵션 만기"), "cat": "market", "st": "확정", "region": "KR",
                    "note": "매달 둘째 목요일 (휴장이면 앞 거래일)", "rule": "kr_expiry"})
        d = prev_open(nth_weekday(y, m, 4, 3), us_hol)                       # 셋째 금요일
        out.append({"date": d.isoformat(), "what": ("미국 쿼드러플 위칭 (분기 만기)" if q else "미국 옵션 만기"), "cat": "market", "st": "확정", "region": "US",
                    "note": "매달 셋째 금요일 (휴장이면 앞 거래일)", "rule": "us_expiry"})
        pm = 12 if m == 1 else m - 1
        out.append({"date": dt.date(y, m, 1).isoformat(), "what": "%d월 수출입동향 발표 (산업통상부)" % pm, "cat": "macro", "st": "예정", "region": "KR",
                    "time": "오전", "note": "매달 1일. 반도체·자동차·선박 등 품목별 수출", "rule": "trade"})
        for day, part in ((11, "1~10일"), (21, "1~20일")):
            out.append({"date": dt.date(y, m, day).isoformat(), "what": "%d월 %s 수출 잠정치 (관세청)" % (m, part), "cat": "macro", "st": "예상", "region": "KR",
                        "note": "주말·휴일이면 날짜가 바뀔 수 있음", "rule": "customs"})
        # 정기보고서 제출 기한 (12월 결산): 분기·반기 = 분기 끝 + 45일, 사업보고서 = 3월 31일. 휴일이면 다음 평일
        if m in (3, 5, 8, 11):
            if m == 3:
                due, name = dt.date(y, 3, 31), "%d년 사업보고서" % (y - 1)
            else:
                qe = {5: dt.date(y, 3, 31), 8: dt.date(y, 6, 30), 11: dt.date(y, 9, 30)}[m]
                due, name = qe + dt.timedelta(days=45), {5: "1분기 보고서", 8: "반기 보고서", 11: "3분기 보고서"}[m]
            due = next_open(due, kr_hol)
            out.append({"date": due.isoformat(), "what": "%s 제출 기한 (12월 결산 상장사)" % name, "cat": "filing", "st": "확정", "region": "KR",
                        "note": "이 날까지 실적이 안 나온 회사는 정기보고서로 처음 나온다", "rule": "report_due"})
    return [e for e in out if start <= D(e["date"]) <= end]


def won(v):
    if not v:
        return ""
    if v >= 1e12:
        return "%.1f조원" % (v / 1e12)
    if v >= 1e8:
        return "%s억원" % format(round(v / 1e8), ",")
    return "%s원" % format(int(v), ",")


def contract_events(rows, start, end):
    out, seen = [], set()
    for r in rows:
        e = r.get("end") or ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e) or not (start <= D(e) <= end):
            continue
        k = (r.get("co"), r.get("party"), e, r.get("amt"))
        if k in seen:
            continue
        seen.add(k)
        what = "공급계약 기간 끝 · %s%s" % ((r.get("party") or "상대방 비공개") + " ", r.get("what") or "")
        note = " · ".join(x for x in (won(r.get("amt")), ("매출의 %.1f%%" % r["ratio"]) if r.get("ratio") else "", "계약 %s 시작" % r["start"] if r.get("start") else "") if x)
        out.append({"date": e, "what": what.strip()[:60], "cat": "deal", "st": "확정", "cos": [r["co"]], "note": note, "rule": "contract", "region": "KR",
                    "w": round(r.get("ratio") or 0, 1),
                    "src": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + r["id"] if re.fullmatch(r"\d{14}", str(r.get("id") or "")) else ""})
    return out


def ir_rows(ir, start, end):
    out = []
    for k, r in ((ir or {}).get("rows") or {}).items():
        d = r.get("date")
        if not d or not (start <= D(d) <= end):
            continue
        out.append({"date": d, "what": "기업설명회(IR)" + (" · " + r["what"] if r.get("what") else ""), "cat": "earn", "st": "확정", "cos": [r["co"]],
                    "time": r.get("time", ""), "src": r.get("url") or "", "rule": "ir"})
    return out


def contract_rows(root):
    rows = []
    for name in ("contracts.json", "contracts_old.json"):
        d = load(root / "data" / name, {}) or {}
        for k, r in (d.get("rows") or {}).items():
            rows.append(dict(r, id=k))
    return rows


def build(fixed, contracts, ir, today):
    t = D(today)
    start, end = t - dt.timedelta(days=PAST_DAYS), t + dt.timedelta(days=AHEAD_DAYS)
    ev = []
    for e in fixed.get("events") or []:
        last = D(e.get("end") or e["date"])
        if last >= start and D(e["date"]) <= end:
            ev.append(dict(e))
    ev += rule_events(start, end, holidays(fixed, "KR"), holidays(fixed, "US"))
    ev += contract_events(contracts, start, end)
    ev += ir_rows(ir, start, end)
    seen, out = set(), []
    for e in sorted(ev, key=lambda x: (x["date"], x.get("cat", ""), x["what"])):
        k = (e["date"], e["what"], tuple(e.get("cos") or ()))
        if k in seen:
            continue
        seen.add(k)
        e["id"] = "c%d" % len(out)
        for f in ("src", "note", "time", "rule"):
            if f in e and not e[f]:
                del e[f]
        out.append(e)
    return {"updated": today, "from": start.isoformat(), "to": end.isoformat(), "checked": fixed.get("checked", ""), "events": out}


def main():
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    res = build(load(FIXED, {}) or {}, contract_rows(ROOT), load(ROOT / "data" / "ir_events.json", {}), today)
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    by = {}
    for e in res["events"]:
        by[e["cat"]] = by.get(e["cat"], 0) + 1
    print("캘린더 %d건 %s" % (len(res["events"]), " ".join("%s %d" % kv for kv in sorted(by.items()))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
