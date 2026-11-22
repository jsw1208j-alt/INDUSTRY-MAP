"""기업설명회(IR) 개최 공시에서 '언제 무엇을 설명하는지'를 읽어 캘린더 재료로 쌓는다 → data/ir_events.json

출처: tools/filings.py 와 같은 공시 목록(기업 카드의 최근 공시 + 보조 공시)에서 제목이 '기업설명회(IR)개최'인 것.
DART_API_KEY 가 있으면 공시 원문(OpenDART document.xml)을 한 번씩 받아 '일시'와 '개최목적'을 읽는다.
읽은 공시는 다시 받지 않는다. 날짜를 못 읽으면 fail 로 남기고 캘린더에 싣지 않는다 (추정하지 않는다).
개최일이 30일 넘게 지난 것은 지운다.

  python tools/ir_events.py [--max-docs 40]
  python -m unittest test_ir_events.py
"""
import datetime as dt
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filings  # noqa: E402  (공시 목록 모으기 · 원문 받기 · 저장을 같이 쓴다)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "ir_events.json"
TITLE = re.compile(r"기업설명회\s*\(?IR\)?\s*개최")
KEEP_PAST_DAYS = 30

DATE = re.compile(r"(20\d\d)\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})\s*일?")
TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3])\s*[:시]\s*([0-5]\d)?")
FIELD_END = re.compile(r"\s\d{1,2}\s*\.\s*[가-힣A-Za-z]")


def _after(text, label, n=160):
    m = re.search(label, text)
    return text[m.end():m.end() + n] if m else ""


def parse_ir(text):
    """IR 공시 본문 글 → {'date', 'time'?, 'what'?} 또는 {} (날짜를 못 읽으면)"""
    t = re.sub(r"\s+", " ", text or "")
    seg = _after(t, r"(개최\s*)?일\s*시\s*:?")
    m = DATE.search(seg)
    if not m:
        return {}
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        day = dt.date(y, mo, d).isoformat()
    except ValueError:
        return {}
    out = {"date": day}
    rest = seg[m.end():m.end() + 24]
    tm = TIME.search(rest)
    if tm and not DATE.match(rest.strip()):
        out["time"] = "%02d:%s" % (int(tm.group(1)), tm.group(2) or "00")
    what = _after(t, r"개최\s*목적\s*:?", 120)
    if what:
        e = FIELD_END.search(" " + what)
        what = (" " + what)[:e.start()] if e else what
        what = what.strip(" :-")[:60].strip()
        if len(what) >= 4:
            out["what"] = what
    return out


def build(old, raw, today, key=None, max_docs=40, sleep=0.25, fetch=filings.fetch_doc):
    rows = dict((old or {}).get("rows") or {})
    cut = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP_PAST_DAYS)).isoformat()
    fetched, errs = 0, []
    for k, cid, d, title, url, _src in raw:
        if not TITLE.search(title or "") or not re.fullmatch(r"\d{14}", k or ""):
            continue
        if k in rows or not key or fetched >= max_docs:
            continue
        try:
            x = parse_ir(fetch(key, k))
            fetched += 1
            time.sleep(sleep)
        except Exception as e:  # noqa: BLE001
            errs.append("%s %s" % (k, str(e)[:80]))
            if "020" in str(e) or "한도" in str(e):
                key = None
            continue
        r = {"co": cid, "filed": d, "url": url}
        if x:
            r.update(x)
        else:
            r["fail"] = 1
        rows[k] = r
    rows = {k: r for k, r in rows.items() if (r.get("date") or r.get("filed") or "") >= cut}
    return {"updated": today, "rows": rows}, fetched, errs


def main(argv):
    import os
    max_docs = 40
    for i, a in enumerate(argv):
        if a == "--max-docs" and i + 1 < len(argv):
            max_docs = int(argv[i + 1])
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    old = filings.load(OUT, {}) or {}
    res, n, errs = build(old, filings.gather(ROOT), today, os.environ.get("DART_API_KEY"), max_docs)
    filings.save(OUT, res)
    ok = sum(1 for r in res["rows"].values() if r.get("date"))
    print("IR 공시 %d건 (날짜 읽음 %d) · 이번에 원문 %d건 받음 · 오류 %d" % (len(res["rows"]), ok, n, len(errs)))
    for e in errs[:5]:
        print("  ✗", e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
