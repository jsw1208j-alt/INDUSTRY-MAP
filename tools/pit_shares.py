"""그날 기준 주식 수와 가격 기준 (HEF-T01 F-003 재개방 · HEF-T02 PIT-001·002·003·015)

과거 날짜 d 의 시가총액 = d 의 실제 가격 × d 의 주식 수.
저장된 주가는 분할·병합·무상증자처럼 주식 수가 바뀌는 사건을 소급 반영한 수정주가다(배당은 반영 안 함).
  d 의 실제 가격 = d 의 수정주가 × F(d),  F(d) = d 다음에 효력이 생긴 가격 조정 비율의 곱
그래서 basis(cid, d) 는 '수정주가에 곱할 주식 수' = N(d) × F(d) 를 돌려준다.

  N(d): d 전날까지 공시된 마지막 정기보고서·SEC 표지의 주식 수 (shares_hist.json). 미래 행은 보지 않는다
  F(d): 가격 기준 원장(price_basis.json)에 기록된 조정 사건으로만 — 감시 시작일(M) 이후 조정은 빠짐없이 기록됨
  M 이전 구간 (d < M): 원장이 그 사이 조정을 모르므로, d 의 보고서부터 M 까지 공시된 보고서의 주식 수로 입증한다.
      주식 수가 바뀐 적이 없거나 '가격 조정이 아닌' 작은 변화(DART 발행주식 단계 2% 이하, SEC 유통주식 단계 5% 이하
      — 자사주 매입·전환·옵션)뿐이면 F 에 그 구간 몫은 1. 그보다 큰 변화(분할·무상증자·유상증자일 수 있음)는
      종류와 비율을 입증할 원천이 없어 보류 (PIT_PRICE_BASIS_UNPROVEN).
      이 입증은 'M 이전에 이미 공시된' 자료만 쓰므로, M 뒤에 생기는 자료(미래 주입)로 결과가 바뀌지 않는다.

예전(2026-12-02) 방식은 N(d) 를 '지금' 주식 수와 비교해 2% 안이면 지금 주식 수를 썼다 → 미래 자료가 적격성과 값을
바꿨다 (재감사 HEF-T01-RPT-001 v1.2 반례). 그 구조를 없앴다.

보류 사유: PIT_SHARES_UNAVAILABLE (그날까지 공시된 주식 수 없음) · PIT_SHARES_STALE (너무 오래된 보고서뿐)
          PIT_PRICE_BASIS_UNPROVEN (M 이전 큰 주식 수 변화) · PIT_SHARE_CLASS_UNAVAILABLE (우선주 그때 값 없음, v2)
"""
import json
from pathlib import Path

import price_basis as PB

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "shares_hist.json"
STALE_DAYS = 400
STEP = {"dart": 0.02, "sec": 0.05}            # 가격 조정이 아닌 변화로 받아들이는 보고서 사이 한 단계 변화 폭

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


def _size(r):
    """가격 조정 여부를 볼 주식 수: DART 는 발행주식(자사주 매입·소각에 덜 흔들림), SEC 는 유통주식"""
    return r.get("issued") or r.get("n")


def basis(rows, day, pb=None, cid=None):
    """→ dict(ok, why, n=유통×F, issued=발행×F, treasury=자사주×F, pref, F, row)"""
    day = str(day)
    rows = sorted((r for r in rows or [] if r.get("t") and r.get("n")), key=lambda r: (r["t"], r.get("end", "")))
    then = [r for r in rows if r["t"] < day]
    if not then:
        return {"ok": False, "why": "PIT_SHARES_UNAVAILABLE"}
    r0 = then[-1]
    if _days(r0.get("end") or r0["t"], day) > STALE_DAYS:
        return {"ok": False, "why": "PIT_SHARES_STALE", "row": r0}
    pb = pb if pb is not None else PB.book_cached()
    m = (pb.get("monitored_since") or {}).get(cid) if cid else None
    # M 이전 구간 입증: r0 다음, M 전에 공시된 보고서들의 주식 수가 가격 조정 없이 설명되는가
    src = r0.get("src") or "dart"
    prev = r0
    for r in rows:
        if r["t"] <= r0["t"] or (r.get("end") or "") <= (r0.get("end") or ""):
            continue
        if m is None or r["t"] >= m:
            break                                     # M 이후 공시는 감시 원장이 맡는다 (여기서는 보지 않음)
        a, b = _size(prev), _size(r)
        if a and b and abs(b / a - 1) > STEP.get(r.get("src") or src, 0.02):
            if not _explained(pb, cid, prev, r, b / a):
                return {"ok": False, "why": "PIT_PRICE_BASIS_UNPROVEN", "row": r0, "at": r.get("end")}
        prev = r
    if m is None:
        return {"ok": False, "why": "PIT_PRICE_BASIS_UNPROVEN", "row": r0, "at": "감시 시작 전"}
    f = PB.factor_after(pb, cid, day)
    out = {"ok": True, "why": "", "F": f, "row": r0, "n": r0["n"] * f,
           "issued": (r0.get("issued") or r0["n"]) * f, "treasury": (r0.get("treasury") or 0) * f}
    if "pref" in r0:                                  # 우선주 유통 (발행 − 자사주), 그때 값
        out["pref"] = max(0, (r0.get("pref") or 0) - (r0.get("pref_treasury") or 0)) * f
    return out


def _explained(pb, cid, a, b, ratio):
    """두 보고서 사이 큰 변화가 원장의 조정 사건(같은 구간, 같은 비율)으로 설명되나"""
    for e in (pb.get("events") or {}).get(cid) or []:
        if (a.get("end") or a["t"]) < e["ex"] <= (b.get("end") or b["t"]) and abs(ratio / e["k"] - 1) <= 0.01:
            return True
    return False


def at(cid, day, path=PATH, pb=None):
    return basis(book(path).get(cid), day, pb=pb, cid=cid)
