"""그날 기준 주식 수 판정 (HEF-T01 F-003 · HEF-T02 PIT-001)

과거 성적표의 시가총액은 '그날 가격 × 주식 수'다. 우리 주가(네이버 차트)는 분할·무상증자 등을 소급 반영한
수정주가로 확인됐다 (HEF-T02 research/t02-pit price_basis: 국내 2·미국 3종목 모두 수정). 그래서
  · 수정주가 × '지금' 주식 수  = 분할·무상증자처럼 가격이 소급 조정되는 사건에는 정확하다
  · 자사주 소각·제3자 유상증자·전환처럼 가격이 조정되지 않는 주식 수 변화가 있으면 틀린다
판정: 그날까지 공시된 마지막 주식 수 N(t) 와 지금 이력의 마지막 N(now) 을 같은 원천에서 비교해서
  |N(t)/N(now) − 1| ≤ TOL 이면 지금 카드 주식 수를 쓴다 (그 사이 의미 있는 변화 없음 = 수정주가와 같은 기준)
  아니면 보류 (PIT_SHARES_CHANGED — 사건 원장 없이는 어느 쪽이 가격 조정 사건인지 모른다)
  그날까지 공시된 이력이 없으면 보류 (PIT_SHARES_UNAVAILABLE)
분할처럼 가격이 조정되는 사건도 지금은 '변화'로 보아 보류한다 (보수적). 사건 원장(T02 I2)이 생기면 풀 수 있다.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "shares_hist.json"
TOL = 0.02

_BOOK = {}


def book(path=PATH):
    if path not in _BOOK:
        try:
            _BOOK[path] = (json.loads(Path(path).read_text(encoding="utf-8")) or {}).get("cos") or {}
        except (OSError, ValueError):
            _BOOK[path] = {}
    return _BOOK[path]


def check(rows, day, tol=TOL):
    """(ok, 사유). rows: [{t, n, ...}] 공시일 순. day 당일 공시는 아직 모른다"""
    rows = [r for r in rows or [] if r.get("t") and r.get("n")]
    if not rows:
        return False, "PIT_SHARES_UNAVAILABLE"
    then = [r for r in rows if r["t"] < day]
    if not then:
        return False, "PIT_SHARES_UNAVAILABLE"
    n_then, n_now = then[-1]["n"], rows[-1]["n"]
    if n_now <= 0 or abs(n_then / n_now - 1) > tol:
        return False, "PIT_SHARES_CHANGED"
    return True, ""


def ok_at(cid, day, path=PATH):
    return check(book(path).get(cid), day)
