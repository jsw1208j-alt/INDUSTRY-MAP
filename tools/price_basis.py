"""가격 기준(자본행위) 원장 → data/pit/price_basis.json   — HEF-T01 F-003 (T02 share_capital_history·가격 원장의 최소판)

저장된 주가는 원천이 분할·병합·무상증자 같은 '주식 수가 바뀌는 사건'을 과거 가격에 소급 반영한 수정주가다
(배당은 반영하지 않음 — 삼성전자·애플·MS 2024-01-02 종가가 실제 종가와 같음, 2026-12-04 확인).
그래서 과거 날짜 d 의 시가총액 = d 의 수정주가 × F(d) × d 의 주식 수 이고,
F(d) = d 다음에 효력이 생긴 가격 조정 사건 비율의 곱이다. F 는 이 원장에 기록된 사건으로만 정한다.

원장이 사건을 아는 방법 (감시):
  주가를 받을 때마다 예전에 저장한 값과 새로 받은 값을 같은 날짜끼리 비교한다. 어느 날(ex) 앞의 날짜들이 모두 같은
  비율 k 로 바뀌고 ex 부터는 그대로면, 원천이 그날 효력의 조정을 소급 반영한 것 → {ex, k} 를 기록하고,
  긴 기록(long/)의 그 앞 날짜도 같은 기준으로 맞춘다. 감시를 시작한 날(monitored_since) 이후의 조정은 빠짐없이 잡힌다.
  감시 시작 전 구간은 이 원장이 모른다 → 과거 평가(pit_shares.basis)가 주식 수 연속성으로 따로 입증하고, 못 하면 보류.

  {"schema":1, "monitored_since": {cid: 날짜}, "events": {cid: [{ex, k, seen, src, n}]}, "corrections": {cid: [...]}}
"""
import datetime as dt
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "price_basis.json"
SCHEMA = 1
MIN_RUN = 5          # 조정으로 보려면 ex 앞에 같은 비율인 날짜가 이만큼 있어야 (한두 날 값 정정과 구별)
TOL = 0.005          # 같은 비율로 보는 차이
MIN_MOVE = 0.01      # 이보다 작은 비율 변화는 조정으로 보지 않음


def load(path=None):
    path = path or PATH                     # 호출할 때 정한다 (시험에서 PATH 를 바꿀 수 있게)
    try:
        b = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        b = None
    if not isinstance(b, dict) or b.get("schema") != SCHEMA:
        b = {"schema": SCHEMA, "monitored_since": {}, "events": {}, "corrections": {}}
    for k in ("monitored_since", "events", "corrections"):
        b.setdefault(k, {})
    return b


def save(book, path=None, today=None):
    path = path or PATH
    book["updated"] = str(today or dt.date.today())
    book["about"] = ("HEF-T01 F-003 가격 기준 원장: 원천이 과거 주가를 소급 조정한 사건(ex 효력일, k = 예전 값/새 값). "
                     "과거 시가총액 = 수정주가 × (ex > 그날 인 k 의 곱) × 그날 주식 수. monitored_since 이후 조정은 빠짐없이 기록")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def detect(old_d, old_c, new_rows):
    """예전 저장값과 새로 받은 값 비교 → ('adjust', ex, k) | ('correction', [날짜…]) | None
    원천이 ex 효력의 조정을 소급 반영하면 ex 앞 저장 날짜는 모두 같은 비율 k(= 예전/새 값)가 되고 ex 부터는 1 이다.
    분할 바로 다음 수집이면 저장된 날짜가 전부 ex 앞이라 모두 k → ex = 저장된 마지막 날 다음 첫 새 날짜.
    저장된 마지막 이틀은 장중 값이 바뀔 수 있어 '1 이어야 하는' 쪽 검사에서는 뺀다."""
    old = {d: c for d, c in zip(old_d or [], old_c or []) if c}
    if not old:
        return None
    last_old = max(old)
    noisy = set(sorted(old)[-2:])
    pairs = sorted((d, old[d] / c) for d, c in new_rows if c and d in old)
    if not pairs:
        return None
    if all(abs(r - 1) <= TOL or d in noisy for d, r in pairs):
        return None
    for j in range(len(pairs) + 1):
        before, after = pairs[:j], pairs[j:]
        if len(before) < MIN_RUN or any(abs(r - 1) > TOL and d not in noisy for d, r in after):
            continue
        k = statistics.median(r for _, r in before)
        if abs(k - 1) < MIN_MOVE or any(abs(r / k - 1) > TOL for _, r in before):
            continue
        firm_after = [d for d, r in after if d not in noisy]
        if firm_after:
            ex = firm_after[0]
        else:                                           # 저장 날짜가 전부 ex 앞 (마지막 이틀도 k 면 거기까지 포함)
            later = sorted(d for d, _ in new_rows if d > last_old)
            ex = later[0] if later else (dt.date.fromisoformat(last_old) + dt.timedelta(days=1)).isoformat()
            if any(abs(r / k - 1) > TOL for d, r in after):
                continue                                # 마지막 이틀이 k 도 1 도 아니면 판단 보류
        return ("adjust", ex, round(k, 6))
    off = [d for d, r in pairs if abs(r - 1) > TOL and d not in noisy]
    return ("correction", off) if off else None


def record(book, cid, found, today, src="source_readjust"):
    """detect 결과를 원장에 남긴다. 같은 (ex, k) 는 한 번만"""
    if not found:
        return False
    today = str(today)
    if found[0] == "adjust":
        _, ex, k = found
        if ex is None:
            book["corrections"].setdefault(cid, []).append({"seen": today, "why": "전 구간 비율 변화 (ex 없음)", "k": k})
            return True
        evs = book["events"].setdefault(cid, [])
        if any(e["ex"] == ex and abs(e["k"] / k - 1) <= TOL for e in evs):
            return False
        evs.append({"ex": ex, "k": k, "seen": today, "src": src, "n": len(evs)})
        return True
    cs = book["corrections"].setdefault(cid, [])
    cs.append({"seen": today, "dates": found[1][:20], "count": len(found[1])})
    del cs[:-20]                                         # 회사당 최근 20번만
    return True


def start(book, cids, today):
    """감시 시작일 — 처음 감시하는 회사만 오늘로 (이미 있으면 그대로).
    실제로 감시한 주가 회차만 부른다. 미리 날짜를 넣어 두면 감시하지 않은 기간을 감시했다고 주장하게 된다"""
    for c in cids:
        book["monitored_since"].setdefault(c, str(today))


def factor_after(book, cid, day):
    """day 다음에 효력이 생긴 조정 비율의 곱 (수정주가 → 그날 실제 가격)"""
    f = 1.0
    for e in (book.get("events") or {}).get(cid) or []:
        if e.get("ex") and e["ex"] > str(day):
            f *= e["k"]
    return f


def rescale_long(d, c, ex, k):
    """긴 기록(long/)이 아직 예전 기준이면 ex 앞 날짜를 1/k 로 맞춘다. 이미 맞으면 그대로. (바뀐 수)"""
    n = 0
    out = []
    for day, v in zip(d, c):
        if v and day < ex:
            out.append(round(v / k, 6))
            n += 1
        else:
            out.append(v)
    return out, n


_BOOK = {}


def book_cached(path=None):
    p = str(path or PATH)
    if p not in _BOOK:
        _BOOK[p] = load(path)
    return _BOOK[p]
