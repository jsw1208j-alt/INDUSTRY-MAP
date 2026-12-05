"""시점 가격 원장 (추가 전용) → data/pit/price_obs.json   — HEF-T01 F-003 경로 A (HEF-T01-PLN-001 §3.1)

수정주가는 나중에 일어난 조정이 과거 값에 소급 반영된다. 그런데 '장 마감 뒤 ~ 다음 장 시작 전' 에 받은 그날 종가는
아직 어떤 조정도 소급되지 않은 실제 체결 종가다 (조정은 다음 장 시작 시점 효력부터 생긴다).
이 원장은 그 관측을 관측 시각과 함께 남긴다. 그러면 과거 날짜 d 의 실제 가격 = 관측 종가(d) 이고,
조정 계수 F(d) 를 추론할 필요가 없다 (F = 관측 종가 / 지금 수정주가 로 직접 측정된다).

  {"schema":1, "cos": {cid: {날짜: {"c": 종가, "at": 관측 UTC 시각, "src": 원천, "cc": 시장}}},
   "conflicts": {cid: [{d, kept, seen, at}]}}

  · 같은 날짜를 두 번 관측하면 처음 값을 남긴다 (값이 다르면 conflicts 에 기록. 처음 값은 바꾸지 않는다)
  · cs = 그 관측 회차의 연속 감시 시작 (price_basis chain). 관측과 함께 고정된다
  · 창 밖(장중·다음 장 시작 뒤)에 받은 값은 기록하지 않는다 → 그날은 관측 없음 (보류), 틀린 값이 되지 않는다
  · 예약 실행이 건너뛴 날도 관측 없음
  · 시장별 창은 서머타임까지 넣어 보수적으로 잡았다 (마감은 늦은 쪽, 개장은 이른 쪽)
"""
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "price_obs.json"
SCHEMA = 1
# 시장: (마감 UTC 시:분, 다음 개장 UTC 시:분). 마감 뒤 10분 여유
WINDOW = {
    "KR": ((6, 30), (0, 0)),       # 15:30 KST · 09:00 KST
    "JP": ((6, 30), (0, 0)),       # 15:30 JST · 09:00 JST
    "TW": ((5, 30), (1, 0)),       # 13:30 · 09:00 (UTC+8)
    "HK": ((8, 10), (1, 30)),      # 16:10 · 09:30 (UTC+8)
    "CN": ((7, 0), (1, 30)),       # 15:00 · 09:30 (UTC+8)
    "US": ((21, 0), (13, 30)),     # 16:00 ET (EST 21:00Z / EDT 20:00Z → 늦은 쪽) · 09:30 ET (EDT 13:30Z → 이른 쪽)
}
GRACE = dt.timedelta(minutes=10)


def load(path=None):
    path = path or PATH
    try:
        b = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        b = None
    if not isinstance(b, dict) or b.get("schema") != SCHEMA:
        b = {"schema": SCHEMA}
    b.setdefault("cos", {})
    b.setdefault("conflicts", {})
    return b


def save(book, path=None, today=None):
    path = path or PATH
    book["updated"] = str(today or dt.date.today())
    book["about"] = ("HEF-T01 F-003 시점 가격 원장: 장 마감 뒤 ~ 다음 장 시작 전에 관측한 그날 종가(소급 조정 전 실제 가격)와 "
                     "관측 시각, 그 회차의 연속 감시 시작(cs). 추가 전용. 같은 날짜 값이 다르게 관측되면 conflicts 에 기록만")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def _next_weekday(d):
    d = d + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def window(cc, day):
    """(관측 가능 시작, 끝) UTC. 모르는 시장이면 None"""
    w = WINDOW.get(cc)
    if not w:
        return None
    d = dt.date.fromisoformat(str(day))
    (ch, cm), (oh, om) = w
    close = dt.datetime(d.year, d.month, d.day, ch, cm, tzinfo=dt.timezone.utc) + GRACE
    n = _next_weekday(d)
    opn = dt.datetime(n.year, n.month, n.day, oh, om, tzinfo=dt.timezone.utc)   # 다음 평일 개장 (휴장일이면 더 일찍 닫혀 보수적)
    return close, opn


def eligible(cc, day, now):
    w = window(cc, day)
    return bool(w) and w[0] <= now < w[1]


def observe(book, cid, cc, day, close, now, src, chain_since=None):
    """그날 종가 관측 하나. 창 안이고 값이 있으면 기록 → True
    chain_since: 이 관측 회차에서 가격 기준 원장의 연속 감시 시작 (price_basis.chain_since) — 관측과 함께 고정해 둔다.
    나중 회차의 감시 기록으로 이 날의 판정이 바뀌지 않게 (미래 정보 불변)"""
    if not close or not day or not eligible(cc, day, now):
        return False
    day = str(day)
    rows = book["cos"].setdefault(cid, {})
    at = now.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    if day in rows:
        if abs(rows[day]["c"] / close - 1) > 1e-9:
            book["conflicts"].setdefault(cid, []).append({"d": day, "kept": rows[day]["c"], "seen": close, "at": at})
        return False
    rows[day] = {"c": close, "at": at, "src": src, "cc": cc}
    if chain_since:
        rows[day]["cs"] = str(chain_since)
    return True


def entry(book, cid, day):
    """day 의 관측 기록 (처음 관측한 값 그대로). 없으면 None. 나중 관측과 값이 달랐던 기록은 conflicts 에만 남는다
    (처음 값을 바꾸거나 지우지 않는다 — 나중 기록으로 과거 판정이 바뀌지 않게)"""
    return ((book.get("cos") or {}).get(cid) or {}).get(str(day))


def at(book, cid, day):
    """day 의 관측 종가 (처음 관측값). 없으면 None"""
    r = entry(book, cid, day)
    return r["c"] if r else None


_BOOK = {}


def book_cached(path=None):
    p = str(path or PATH)
    if p not in _BOOK:
        _BOOK[p] = load(path)
    return _BOOK[p]
