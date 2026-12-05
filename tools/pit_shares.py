"""그날 기준 주식 수와 가격 기준 (HEF-T01 F-003 · HEF-T01-PLN-001 §3.1 · HEF-T02 PIT-001·002·003·015)

과거 날짜 d 의 시가총액 = d 의 실제 가격 × d 의 주식 수.
저장된 주가는 원천이 소급 조정한 수정주가다. 그래서 basis(cid, d) 는 '수정주가에 곱할 주식 수' = N × F 를 돌려준다.
  F = d 의 실제 가격 / d 의 수정주가.  두 길로만 정한다 (둘 다 안 되면 보류):
    경로 A (route='obs')    : 시점 가격 원장(price_obs.json)에 d 의 관측 종가가 있으면 F = 관측 종가 / 수정주가 (측정값)
    경로 B (route='events') : 가격 기준 원장이 d 를 덮으면 (감시 시작 ≤ d, d 뒤에 끝나는 끊김 없음) F = d 뒤 조정 k 의 곱
  N = d 전날까지 공시된 마지막 정기보고서·SEC 표지의 주식 수 (shares_hist.json, 기준일 end). 미래 행은 보지 않는다.

가격 조정 사건과 자본행위를 섞지 않는다 (CEO 조건 1):
  N 의 기준일(end) 과 d 사이에 가격 조정 사건이 있으면 보고서 주식 수는 그 사건 전 값이다. 조정 비율 k 로 주식 수를
  늘리거나 줄이지 않는다(권리락의 k 는 주식 수 비율이 아니다) → 보류 (PIT_SHARES_CAPITAL_EVENT).
  그 구간에 사건이 없었다는 것도 원장이 덮을 때만 안다 → 덮지 못하면 보류 (PIT_PRICE_BASIS_UNPROVEN).

예전 방식(감시 시작 전 구간을 '중간 보고서에 설명 안 되는 계단이 없으면 통과', 허용 폭 DART 2%·SEC 5%)은 삭제했다.
  기록이 없다는 사실을 증거로 썼고(재감사 v1.3 003-pre-monitor: 미래 보고서 하나로 판정이 바뀜),
  1~5% 주식배당이 허용 폭 안에 숨었다(003-small-unproven-adjustment).
  지금은 통과 여부가 원장의 커버리지(감시 시작일·끊김·관측일)로만 정해지므로 기준일 뒤 자료로 바뀌지 않는다.

보류 사유: PIT_SHARES_UNAVAILABLE · PIT_SHARES_STALE · PIT_PRICE_BASIS_UNPROVEN · PIT_SHARES_CAPITAL_EVENT
          PIT_SHARE_CLASS_UNAVAILABLE (우선주 그때 값 없음 — screen_eval_v2)
"""
import json
from pathlib import Path

import price_basis as PB
import price_obs as PO

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "shares_hist.json"
STALE_DAYS = 400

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
    adj: day 의 수정주가 (경로 A 에 필요. 없으면 경로 A 를 쓰지 않는다)"""
    day = str(day)
    rows = sorted((r for r in rows or [] if r.get("t") and r.get("n")), key=lambda r: (r["t"], r.get("end", "")))
    then = [r for r in rows if r["t"] < day]
    if not then:
        return {"ok": False, "why": "PIT_SHARES_UNAVAILABLE"}
    r0 = then[-1]
    base = str(r0.get("end") or r0["t"])[:10]
    if _days(base, day) > STALE_DAYS:
        return {"ok": False, "why": "PIT_SHARES_STALE", "row": r0}
    pb = pb if pb is not None else PB.book_cached()
    # 보고서 주식 수 기준일 ~ d 사이에 가격 조정 사건이 없었음을 원장이 덮는가 (조건 1: k 로 주식 수를 고치지 않는다)
    cover, why = PB.proven(pb, cid, base)
    if not cover:
        return {"ok": False, "why": "PIT_PRICE_BASIS_UNPROVEN", "row": r0, "at": why}
    if PB.events_between(pb, cid, base, day):
        return {"ok": False, "why": "PIT_SHARES_CAPITAL_EVENT", "row": r0,
                "at": [e["ex"] for e in PB.events_between(pb, cid, base, day)]}
    f, route = None, ""
    po = po if po is not None else PO.book_cached()
    obs = PO.at(po, cid, day) if adj else None
    if obs and adj:
        f, route = obs / adj, "obs"
    else:
        ok, why = PB.proven(pb, cid, day)
        if ok:
            f, route = PB.factor_after(pb, cid, day), "events"
    if f is None:
        return {"ok": False, "why": "PIT_PRICE_BASIS_UNPROVEN", "row": r0, "at": why or "관측 없음"}
    out = {"ok": True, "why": "", "route": route, "F": f, "row": r0, "n": r0["n"] * f,
           "issued": (r0.get("issued") or r0["n"]) * f, "treasury": (r0.get("treasury") or 0) * f}
    if "pref" in r0:                                  # 우선주 유통 (발행 − 자사주), 그때 값
        out["pref"] = max(0, (r0.get("pref") or 0) - (r0.get("pref_treasury") or 0)) * f
    return out


def at(cid, day, path=PATH, pb=None, po=None, adj=None):
    return basis(book(path).get(cid), day, pb=pb, cid=cid, po=po, adj=adj)
