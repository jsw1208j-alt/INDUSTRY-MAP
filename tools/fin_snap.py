"""재무 v2 '그때 알던 값' 장부 → data/fin_snap.json

기업 카드에는 현금흐름 TTM·차입금·선수금·재무상태가 '지금 값' 하나만 있어서 과거 검증(tools/screen_eval_v2.py)에 못 쓴다.
카드를 만들 때마다 이 값들을 회사별로 쌓아 두면, 몇 달 뒤부터는 그날 알 수 있었던 값으로 재무 체력 전체를 다시 잴 수 있다.

  · 같은 회사·같은 기준 분기(ttm.end)면 다시 쓰지 않는다 (값은 분기마다 바뀐다)
  · t = 그 값을 알 수 있게 된 날: 공시 접수일(_fin.filed, 없으면 마지막 분기 접수일 f), 그것도 없으면 오늘
  · 회사당 최근 60개 (약 15년)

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


def update(book, cards, today):
    """book: {id: [줄…]} 에 새 기준 분기만 더한다. 더한 수를 돌려준다"""
    added = 0
    for cid, card in cards.items():
        row = snap_of((card or {}).get("_fin"), today)
        if not row:
            continue
        rows = book.setdefault(cid, [])
        if any(r.get("end") == row["end"] for r in rows):
            continue
        rows.append(row)
        rows.sort(key=lambda r: r["t"])
        del rows[:-KEEP]
        added += 1
    return added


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
    print("재무 장부: %d곳에 새 분기 추가 (전체 %d곳)" % (n, len(book)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
