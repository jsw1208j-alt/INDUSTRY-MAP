"""가격 기준(소급 조정) 원장 → data/pit/price_basis.json   — HEF-T01 F-003 (HEF-T01-PLN-001 §3.1)

저장된 주가는 원천이 분할·병합·무상증자·권리락 같은 사건을 과거 가격에 소급 반영한 수정주가다(배당은 반영 안 함).
과거 날짜 d 의 실제 가격 = d 의 수정주가 × F(d),  F(d) = d 다음에 효력이 생긴 가격 조정 비율 k 의 곱.

이 원장은 '가격 조정 사건'만 기록한다. 자본행위(실제 주식 수 변화)와 같은 것으로 보지 않는다 (CEO 조건 1):
  권리락(주주배정 유상증자)의 k 는 주식 수 비율이 아니다. 그래서 k 로 주식 수를 복원하지 않는다(pit_shares 참고).

감시: 주가를 받을 때마다 예전 저장값과 새 값을 같은 날짜끼리 비교한다 (detect).
  no_change : 겹치는 날짜가 모두 같음 (반올림 허용 안)
  adjust    : 어느 날(ex) 앞 날짜들이 모두 같은 비율 k 로 바뀌고 ex 부터 그대로 → {ex, k}. 크기 하한 없음
              (예전 MIN_MOVE 1% 하한 때문에 0.8% 조정이 '값 정정'으로 빠졌다 — 재감사 v1.3 003-subthreshold)
  correction: 몇몇 날짜만 다름 (같은 비율 구간이 아님) — 가격 기준은 그대로, 기록만
  unknown   : 판정할 수 없음 — 겹치는 날짜 없음 · 두 단계 이상 · 반올림 오차와 구별 안 되는 작은 비율.
              감시가 끊긴 것으로 기록(gaps)하고 감시 시작으로 치지 않는다 (예전엔 None 으로 '정상' 취급 → v1.3 003-no-overlap)

F(d) 를 쓸 수 있는 조건 (proven): 감시 시작일 ≤ d 이고, d 뒤에 끝나는 끊김(gap)이 없을 때.
  (d 다음 효력 조정은 모두 감시 중에 일어났어야 잡힌다)

  {"schema":2, "monitored_since": {cid: 날짜}, "checked": {cid: 마지막 판정 날짜},
   "events": {cid: [{ex, k, seen, src, n}]}, "gaps": {cid: [{from, to, why, seen}]}, "corrections": {cid: [...]}}
"""
import datetime as dt
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "price_basis.json"
SCHEMA = 2
MIN_RUN = 5          # 조정으로 보려면 ex 앞에 같은 비율인 날짜가 이만큼 있어야 (한두 날 값 정정과 구별)
TOL = 0.005          # (긴 기록 맞춤 등 옛 호출부용) 같은 비율로 보는 넓은 차이
REL_FLOOR = 1e-4     # 반올림 허용 하한 (상대)
KEYS = ("monitored_since", "checked", "events", "gaps", "corrections", "chain")


def load(path=None):
    path = path or PATH                     # 호출할 때 정한다 (시험에서 PATH 를 바꿀 수 있게)
    try:
        b = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        b = None
    if isinstance(b, dict) and b.get("schema") == 1:
        b["schema"] = SCHEMA                # 1 → 2: 칸만 늘어난다 (1판 감시 기록은 비어 있었다)
    if not isinstance(b, dict) or b.get("schema") != SCHEMA:
        b = {"schema": SCHEMA}
    for k in KEYS:
        b.setdefault(k, {})
    return b


def save(book, path=None, today=None):
    path = path or PATH
    book["updated"] = str(today or dt.date.today())
    book["about"] = ("HEF-T01 F-003 가격 기준 원장 (가격 조정 사건만 — 자본행위 아님): 원천이 과거 주가를 소급 조정한 사건"
                     "(ex 효력일, k = 예전 값/새 값). 실제 가격(d) = 수정주가(d) × (ex > d 인 k 의 곱). "
                     "감시 시작일 ≤ d 이고 d 뒤에 끝나는 끊김(gaps)이 없을 때만 쓴다")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def unit(x):
    """prices.rnd 의 반올림 단위 (≥1000 정수 · ≥100 소수 1자리 · ≥1 소수 2자리 · 그 아래 유효숫자 5자리)"""
    x = abs(x)
    if x >= 1000:
        return 1.0
    if x >= 100:
        return 0.1
    if x >= 1:
        return 0.01
    return x * 1e-4 if x else 1e-9


def tol(old, new):
    """두 저장값 비율의 반올림 허용: 양쪽 반올림 오차(각 반 단위)의 합 + 하한"""
    return max(REL_FLOOR, 0.5 * unit(old) / abs(old) + 0.5 * unit(new) / abs(new)) * 1.01


def detect(old_d, old_c, new_rows):
    """예전 저장값과 새로 받은 값 비교 →
       ('no_change',) | ('adjust', ex, k) | ('correction', [날짜…]) | ('unknown', 사유, [날짜…])
    저장된 마지막 이틀은 장중 값이 바뀔 수 있어 '1 이어야 하는' 쪽 검사에서는 뺀다."""
    old = {d: c for d, c in zip(old_d or [], old_c or []) if c}
    if not old:
        return ("unknown", "no_history", [])
    last_old = max(old)
    noisy = set(sorted(old)[-2:])
    trip = sorted((d, old[d] / c, tol(old[d], c)) for d, c in new_rows if c and d in old)
    if not trip:
        return ("unknown", "no_overlap", [])
    same = lambda r, t: abs(r - 1) <= t          # noqa: E731
    if all(same(r, t) or d in noisy for d, r, t in trip):
        return ("no_change",)
    for j in range(len(trip) + 1):
        before, after = trip[:j], trip[j:]
        if len(before) < MIN_RUN or any(not same(r, t) and d not in noisy for d, r, t in after):
            continue
        k = statistics.median(r for _, r, _ in before)
        if any(abs(r / k - 1) > t for _, r, t in before):
            continue
        big = statistics.median(t for _, _, t in before)
        if abs(k - 1) <= 2 * big:
            return ("unknown", "below_rounding", [d for d, _, _ in before][:20])   # 반올림 오차와 구별 못 함
        firm_after = [d for d, r, t in after if d not in noisy]
        if firm_after:
            ex = firm_after[0]
        else:                                           # 저장 날짜가 전부 ex 앞 (마지막 이틀도 k 면 거기까지 포함)
            if any(abs(r / k - 1) > t for d, r, t in after):
                return ("unknown", "tail_ambiguous", [d for d, _, _ in after])
            later = sorted(d for d, _ in new_rows if d > last_old)
            ex = later[0] if later else (dt.date.fromisoformat(last_old) + dt.timedelta(days=1)).isoformat()
        return ("adjust", ex, round(k, 8))
    off = [d for d, r, t in trip if not same(r, t) and d not in noisy]
    # 같은 비율 구간이 아닌데 바뀐 날이 많으면 (두 단계 조정 등) 판정할 수 없다
    if len(off) >= MIN_RUN and len(off) * 2 >= len(trip):
        return ("unknown", "multi_step", off[:20])
    return ("correction", off) if off else ("no_change",)


def record(book, cid, found, today, src="source_readjust", prev_check=None, last_stored=None):
    """detect 결과를 원장에 남긴다. → 감시 판정이 결정적이었나 (no_change·adjust·correction = True, unknown = False)
    연속 감시(chain): 결정적 판정이 끊김 없이 이어진 구간의 시작. 결정적 회차는 (지난 저장 마지막 날, 오늘] 의
    소급 조정을 모두 본다 → 처음 이어질 때 since = 지난 저장 마지막 날(last_stored). 판정 불가면 사슬이 끊긴다"""
    today = str(today)
    if not found:
        found = ("unknown", "none", [])
    kind = found[0]
    ch = book.setdefault("chain", {})
    if kind == "unknown":
        ch[cid] = {"since": None, "at": today}
    else:
        cur = ch.get(cid) or {}
        if not cur.get("since"):
            since = last_stored or prev_check or book["checked"].get(cid)
            ch[cid] = {"since": str(since) if since else None, "at": today}
        else:
            ch[cid] = dict(cur, at=today)
    if kind == "adjust":
        _, ex, k = found
        evs = book["events"].setdefault(cid, [])
        if not any(e["ex"] == ex and abs(e["k"] / k - 1) <= REL_FLOOR for e in evs):
            evs.append({"ex": ex, "k": k, "seen": today, "src": src, "n": len(evs)})
    elif kind == "correction":
        cs = book["corrections"].setdefault(cid, [])
        cs.append({"seen": today, "dates": found[1][:20], "count": len(found[1])})
        del cs[:-20]                                     # 회사당 최근 20번만
    elif kind == "unknown":
        since = prev_check or book["checked"].get(cid) or book["monitored_since"].get(cid)
        book["gaps"].setdefault(cid, []).append({"from": since, "to": today, "why": found[1], "seen": today})
        return False
    book["checked"][cid] = today
    return True


def start(book, cids, today, decisive=True):
    """감시 시작일 — 판정이 결정적이었던 회차에서만, 처음 감시하는 회사만 오늘로 (이미 있으면 그대로).
    미리 날짜를 넣거나 판정 불가 회차에 넣으면 감시하지 않은 기간을 감시했다고 주장하게 된다"""
    if not decisive:
        return
    for c in cids:
        book["monitored_since"].setdefault(c, str(today))


def chain_since(book, cid):
    """지금 이어지고 있는 연속 감시의 시작 (이 날 뒤 효력의 소급 조정은 모두 잡혔다). 끊겼거나 없으면 None"""
    return ((book.get("chain") or {}).get(cid) or {}).get("since")


def proven(book, cid, day):
    """F(day) 를 원장만으로 확정할 수 있나 → (bool, 사유)"""
    m = (book.get("monitored_since") or {}).get(cid)
    if not m:
        return False, "감시 시작 전"
    if str(day) < m:
        return False, "감시 시작(%s) 전" % m
    for g in (book.get("gaps") or {}).get(cid) or []:
        if str(g.get("to") or "") > str(day):
            return False, "감시 끊김 %s~%s (%s)" % (g.get("from"), g.get("to"), g.get("why"))
    return True, ""


def events_between(book, cid, a, b):
    """a < ex ≤ b 인 가격 조정 사건"""
    return [e for e in (book.get("events") or {}).get(cid) or [] if str(a) < e["ex"] <= str(b)]


def factor_after(book, cid, day):
    """day 다음에 효력이 생긴 조정 비율의 곱 (수정주가 → 그날 실제 가격). proven 일 때만 의미가 있다"""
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
