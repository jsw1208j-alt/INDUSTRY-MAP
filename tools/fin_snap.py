"""재무 v2 '그때 알던 값' 장부 → data/fin_snap.json

기업 카드에는 현금흐름 TTM·차입금·선수금·재무상태가 '지금 값' 하나만 있어서 과거 검증(tools/screen_eval_v2.py)에 못 쓴다.
카드를 만들 때마다 이 값들을 회사별로 쌓아 두면, 몇 달 뒤부터는 그날 알 수 있었던 값으로 재무 체력 전체를 다시 잴 수 있다.

  · 같은 회사·같은 기준 분기(ttm.end)에 값이 그대로면 다시 쓰지 않는다
  · 값이 바뀌면(정정 공시, 또는 수집기가 나중에 더 읽어 낸 칸) 예전 줄은 그대로 두고 새 줄을 덧붙인다 (2026-12-01, 덮어쓰기 금지)
      v    = 그 분기의 몇 번째 기록 (1부터)
      seen = 이 장부가 그 값을 처음 본 날
      why  = "filing" (접수일이 바뀜 = 새 공시·정정) | "collect" (같은 공시를 수집기가 더 읽음)
      diff = 바뀐 칸 이름
    과거 검증은 그날 기준으로 t ≤ 그날 인 줄 가운데 기준 분기마다 마지막 것을 쓴다 (as_of()).
    "collect" 줄은 공시에는 그날 있었지만 우리가 늦게 읽은 값이다 — 보수적으로 보려면 seen 을 기준일로 쓴다 (as_of(strict=True)).
  · t = 그 값을 알 수 있게 된 날: 공시 접수일(_fin.filed, 없으면 마지막 분기 접수일 f), 그것도 없으면 오늘
  · 회사당 최근 60개 기준 분기 (약 15년). 버전 줄은 그 분기와 함께 남는다

  python tools/fin_snap.py
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "fin_snap.json"
KEEP = 60


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def snap_of(fin, today):
    """카드 _fin → 장부 한 줄 (TTM 이 없으면 None)"""
    if not isinstance(fin, dict):
        return None
    tt = fin.get("ttm")
    if not isinstance(tt, dict) or not tt.get("end"):
        return None
    qh = fin.get("qhist") or []
    last_f = next((r.get("f") for r in reversed(qh) if isinstance(r, dict) and r.get("p") == tt["end"] and r.get("f")), None)
    row = {"t": fin.get("filed") or last_f or today, "end": tt["end"], "src": fin.get("src"), "cur": fin.get("cur"),
           "ttm": {k: v for k, v in tt.items() if k != "end"}}
    for k, key in (("bs_x", "bx"), ("bs", "bs"), ("shares", "sh")):
        if isinstance(fin.get(k), dict) and fin[k]:
            row[key] = fin[k]
    return row


VALUE_KEYS = ("ttm", "bx", "bs", "sh", "src", "cur")
META_KEYS = ("v", "seen", "why", "diff")


def _changed(old, new):
    return [k for k in VALUE_KEYS if old.get(k) != new.get(k)]


def update(book, cards, today):
    """book: {id: [줄…]} 에 새 기준 분기, 또는 같은 분기의 바뀐 값을 덧붙인다(예전 줄은 건드리지 않음). 더한 줄 수를 돌려준다"""
    added = 0
    for cid, card in cards.items():
        row = snap_of((card or {}).get("_fin"), today)
        if not row:
            continue
        rows = book.setdefault(cid, [])
        same = [r for r in rows if r.get("end") == row["end"]]
        if same:
            last = max(same, key=lambda r: (r.get("v") or 1, r.get("seen") or ""))
            diff = _changed(last, row)
            if not diff:
                continue
            row.update(v=(last.get("v") or 1) + 1, seen=today, diff=diff,
                       why="filing" if row["t"] != last.get("t") else "collect")
            if row["t"] < last.get("t", ""):
                row["t"] = last["t"]                     # 새 값이 예전 값보다 먼저 알려졌을 수는 없다
        else:
            row["seen"] = today
        rows.append(row)
        rows.sort(key=lambda r: (r["t"], r.get("v") or 1))
        keep = sorted({r["end"] for r in rows}, key=lambda e: min(r["t"] for r in rows if r["end"] == e))[-KEEP:]
        rows[:] = [r for r in rows if r["end"] in keep]
        added += 1
    return added


def as_of(rows, day, strict=False):
    """그날(day) 알 수 있었던 줄들: 기준 분기마다 마지막 판. strict 면 우리가 실제로 본 날(seen)도 day 이전이어야 한다.
    strict: seen 이 없는 줄(2026-12-01 전 기록, 1,192줄 중 842줄)은 쓰지 않는다 — 가용 시점을 증명할 수 없다 (PIT_UNKNOWN_AVAILABILITY).
    예전에는 t 를 본 날로 대신 써서, 나중에 고친 값이 그 날짜로 과거에 들어갈 수 있었다 (HEF-T01 F-007)."""
    best = {}
    for r in rows or []:
        if strict and not r.get("seen"):
            continue                                      # HEF-T01 F-007: 우리가 언제 봤는지 모르는 줄은 엄격 모드에서 쓰지 않는다
        known = max(r["t"], r["seen"]) if strict else r["t"]
        if known >= day:                                  # 접수일 당일은 아직 모른다 (screen_eval_v2 와 같은 규칙)
            continue
        cur = best.get(r["end"])
        if cur is None or (r.get("v") or 1) > (cur.get("v") or 1):
            best[r["end"]] = r
    return sorted(best.values(), key=lambda r: r["t"])


def main(argv=None):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    book = (load(OUT, {}) or {}).get("cos") or {}
    cards = {}
    for p in (ROOT / "data" / "cards").glob("*.json"):
        c = load(p)
        if isinstance(c, dict) and c.get("id"):
            cards[c["id"]] = c
    n = update(book, cards, today)
    OUT.write_text(json.dumps({"updated": today, "about": "재무 v2 검증용: 회사별로 그때 알던 현금흐름 TTM·차입금·재무상태",
                               "cos": book}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("재무 장부: %d줄 추가 (새 분기 또는 바뀐 값, 전체 %d곳)" % (n, len(book)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
