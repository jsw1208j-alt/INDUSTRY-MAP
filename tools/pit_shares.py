"""그날 기준 주식 수와 가격 기준 (HEF-T01 F-003 · HEF-T01-PLN-001 §3.1 · HEF-T02 PIT-001·002·003·015)

과거 날짜 d 의 시가총액 = d 의 실제 가격 × d 의 주식 수.
저장된 주가는 원천이 소급 조정한 수정주가다. 그래서 basis(cid, d) 는 '수정주가에 곱할 주식 수' = N × F 를 돌려준다.
  F = d 의 실제 가격 / d 의 수정주가 = 시점 가격 원장의 d 관측 종가 / 호출부가 준 d 의 수정주가 (측정값, 추론 아님)
  N = d 전날까지 공시된 마지막 정기보고서·SEC 표지의 주식 수 (shares_hist.json, 기준일 end). 미래 행은 보지 않는다.
  → 시가총액 = 관측 종가 × N. 수정주가가 나중에 다시 조정돼도 값이 같다.

d 에 쓸 수 있는 조건은 d 의 관측 기록에 함께 고정된 것만 본다 (나중 기록으로 판정이 바뀌지 않게):
  · d 의 관측 종가가 있다 (장 마감 뒤 ~ 다음 장 시작 전 관측)
  · 그 관측 회차의 연속 감시 시작(cs) ≤ N 의 기준일 → 기준일 ~ d 사이 효력의 소급 조정은 모두 원장에 잡혔다
  · 그 사이(기준일 < ex ≤ d) 가격 조정 사건이 그 관측 전에 잡힌 것이 없다
가격 조정 사건과 자본행위를 섞지 않는다 (CEO 조건 1): 사이에 사건이 있으면 k 로 주식 수를 고치지 않고 보류.

예전 방식(감시 시작 전 구간을 '중간 보고서에 설명 안 되는 계단이 없으면 통과', 허용 폭 DART 2%·SEC 5%)은 삭제했다
  (재감사 v1.3 003-pre-monitor · 003-small-unproven-adjustment). '원장 사건 k 의 곱' 길(감시 원장만으로 F)도 쓰지 않는다:
  그 길은 d 뒤에 생기는 감시 끊김·감시 회차로 d 의 적격성이 바뀌었다 (무작위 미래 주입 시험에서 확인, 2026-12-05).

보류 사유: PIT_SHARES_UNAVAILABLE · PIT_SHARES_STALE · PIT_PRICE_BASIS_UNPROVEN · PIT_SHARES_CAPITAL_EVENT
          PIT_SHARES_UNIT_SUSPECT (직전 보고서 대비 20배 넘는 변화 — 실측: SEC 표지 ×1,000,000, DART ×1,000 행)
          PIT_SHARE_CLASS_UNAVAILABLE (우선주 그때 값 없음 — screen_eval_v2)
"""
import json
from pathlib import Path

import price_basis as PB
import price_obs as PO

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "shares_hist.json"
STALE_DAYS = 400
UNIT_JUMP = 20.0              # 직전 보고서 대비 이만큼(또는 1/이만큼) 넘게 변하면 단위 오류 의심 (×1,000·×1,000,000 실측)

_BOOK = {}


def book(path=PATH):
    if path not in _BOOK:
        try:
            _BOOK[path] = (json.loads(Path(path).read_text(encoding="utf-8")) or {}).get("cos") or {}
        except (OSError, ValueError):
            _BOOK[path] = {}
    return _BOOK[path]


def _days(a, b):
    import datetime as dt
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def basis(rows, day, pb=None, cid=None, po=None, adj=None):
    """→ dict(ok, why, route, n=유통×F, issued=발행×F, treasury=자사주×F, pref(있을 때만), F, row)
    adj: day 의 수정주가 (없으면 F 를 잴 수 없어 보류)"""
    day = str(day)
    rows = sorted((r for r in rows or [] if r.get("t") and r.get("n")), key=lambda r: (r["t"], r.get("end", "")))
    then = [r for r in rows if r["t"] < day]
    if not then:
        return {"ok": False, "why": "PIT_SHARES_UNAVAILABLE"}
    r0 = then[-1]
    base = str(r0.get("end") or r0["t"])[:10]
    if _days(base, day) > STALE_DAYS:
        return {"ok": False, "why": "PIT_SHARES_STALE", "row": r0}
    prev = [r for r in then[:-1] if (r.get("end") or r["t"]) < (r0.get("end") or r0["t"])]
    if prev:                                          # 그날 전 두 보고서끼리만 비교 (미래 행 안 봄)
        a, b = (prev[-1].get("issued") or prev[-1]["n"]), (r0.get("issued") or r0["n"])
        if a and b and (b / a >= UNIT_JUMP or a / b >= UNIT_JUMP):
            return {"ok": False, "why": "PIT_SHARES_UNIT_SUSPECT", "row": r0, "at": round(b / a, 4)}
    pb = pb if pb is not None else PB.book_cached()
    po = po if po is not None else PO.book_cached()
    ob = PO.entry(po, cid, day) if adj else None
    if not ob:
        return {"ok": False, "why": "PIT_PRICE_BASIS_UNPROVEN", "row": r0, "at": "그날 관측 종가 없음"}
    cs = ob.get("cs")
    if not cs or cs > base:
        return {"ok": False, "why": "PIT_PRICE_BASIS_UNPROVEN", "row": r0,
                "at": "보고서 기준일(%s)이 그 관측 회차의 연속 감시(%s) 밖" % (base, cs)}
    seen_by = str(ob.get("at") or "")[:10]
    evs = [e for e in PB.events_between(pb, cid, base, day) if str(e.get("seen") or "") <= seen_by]   # 언제 잡혔는지 모르면 보수적으로 포함
    if evs:                                           # 조건 1: k 로 주식 수를 고치지 않는다
        return {"ok": False, "why": "PIT_SHARES_CAPITAL_EVENT", "row": r0, "at": [e["ex"] for e in evs]}
    f, route = ob["c"] / adj, "obs"
    out = {"ok": True, "why": "", "route": route, "F": f, "row": r0, "n": r0["n"] * f,
           "issued": (r0.get("issued") or r0["n"]) * f, "treasury": (r0.get("treasury") or 0) * f}
    if "pref" in r0:                                  # 우선주 유통 (발행 − 자사주), 그때 값
        out["pref"] = max(0, (r0.get("pref") or 0) - (r0.get("pref_treasury") or 0)) * f
    return out


def at(cid, day, path=PATH, pb=None, po=None, adj=None):
    return basis(book(path).get(cid), day, pb=pb, cid=cid, po=po, adj=adj)
