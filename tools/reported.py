"""이번 분기 실적이 나온 회사와 아직 안 나온 회사를 가른다 → data/reported.json ('다음 차례' 화면용).

인터넷 없이, 저장소에 이미 있는 자료만 본다.
  나온 곳(done)   : 기업 카드의 마지막 분기가 이번 분기인 회사(card),
                    공시 목록(data/public_news.json)에 실적 공시가 있는 회사(filing)
  안 나온 곳(pending): 기업 카드에 분기 숫자가 있는데 마지막 분기가 이번 분기보다 앞인 회사
                    (지난 분기 표시와 분기보고서 제출 기한을 같이 적는다)
이번 분기는 data/earnings.json 의 quarter("2026년 3분기")를 따른다.
공시 목록은 며칠치만 남으므로, 같은 분기 동안에는 지난번에 찾은 filing 을 그대로 이어 간다.
실적 성적표(data/earnings.json)에 있는 회사는 화면이 따로 '나온 곳'으로 친다.

  python tools/reported.py
"""
import datetime as dt
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/reported.json"
QUARTER = re.compile(r"(\d{4})년\s*(\d)분기")
PERIOD = re.compile(r"^(\d)Q(\d{2})$")
FILING = re.compile(r"잠정\)\s*실적|실적\s*발표|분기보고서|반기보고서|사업보고서|10-Q|10-K")
DUE = re.compile(r"분기보고서 제출 기한|반기보고서 제출 기한|사업보고서 제출 기한")


def target_of(quarter_text):
    """'2026년 3분기' → '3Q26'"""
    m = QUARTER.search(quarter_text or "")
    return f"{m.group(2)}Q{m.group(1)[2:]}" if m else ""


def period_key(p):
    """'3Q26' → (26, 3). 형식이 다르면 None"""
    m = PERIOD.match(p or "")
    return (int(m.group(2)), int(m.group(1))) if m else None


def build(cards, public_news, quarter_text, prev=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    target = target_of(quarter_text)
    tkey = period_key(target)
    done, pending = {}, {}
    if not tkey:
        return {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "quarter": quarter_text or "", "target": "",
                "done": {}, "pending": {}}
    if prev and prev.get("target") == target:                 # 같은 분기면 지난번에 찾은 공시를 이어 간다
        done.update({k: v for k, v in (prev.get("done") or {}).items() if v == "filing"})
    for items in ((public_news or {}).get("chains") or {}).values():
        for it in items:
            if FILING.search(it.get("title") or ""):
                for co in it.get("companies") or []:
                    done[co] = "filing"
    for c in cards:
        rows = (c.get("quarters") or {}).get("rows") or []
        last = period_key(rows[-1].get("p")) if rows else None
        if not last:
            continue
        cid = c["id"]
        if last >= tkey:
            done[cid] = "card"
        elif cid not in done:
            row = {"last": rows[-1]["p"]}
            for x in c.get("calendar") or []:
                m = re.match(r"^(\d{4})\.(\d{2})\.(\d{2})$", x.get("date") or "")
                if m and DUE.search(x.get("text") or ""):
                    row["due"] = "-".join(m.groups())
                    break
            pending[cid] = row
    for cid in done:
        pending.pop(cid, None)
    return {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "quarter": quarter_text, "target": target,
            "done": dict(sorted(done.items())), "pending": dict(sorted(pending.items()))}


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def main():
    cards = []
    for p in sorted(glob.glob(str(ROOT / "data/cards/*.json"))):
        if p.endswith("index.json"):
            continue
        cards.append(load(p))
    ea = load(ROOT / "data/earnings.json", {}) or {}
    res = build(cards, load(ROOT / "data/public_news.json", {}), ea.get("quarter", ""), load(OUT))
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{res['quarter']} ({res['target']}): 나온 곳 {len(res['done'])} · 아직 {len(res['pending'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
