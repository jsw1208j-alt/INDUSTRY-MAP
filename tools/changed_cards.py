"""오늘 기업 카드 숫자를 새로 받아야 할 회사 → 표준 출력 한 줄

매일 1,100곳 숫자를 모두 다시 받으면 Actions 를 하루 30분 가까이 쓴다. 숫자는 공시가 나와야 바뀌므로
  - 일요일(한국 시각) 또는 --full: ALL (전체를 받는다)
  - 그 밖의 날: 최근 2일 안에 공시가 나온 회사만 쉼표로 (없으면 빈 줄)
      · DART 정기공시(사업·반기·분기보고서) 목록: 시장 전체를 한 번에 받아 지도의 한국 종목과 맞춘다 (DART_API_KEY 필요)
      · data/public_news.json 의 공시(DART 주요 공시·SEC 8-K/6-K)
      · data/deals.json·holdings.json (수주·투자·지분·배당 공시)
나머지 회사는 build_cards.py --offline 이 지난번 숫자로 카드를 다시 만든다(지도·뉴스는 새로).

  python tools/changed_cards.py [--full]
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contracts_backfill as B  # noqa: E402
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KST = dt.timezone(dt.timedelta(hours=9))
DAYS = 2


def dart_periodic(key, bgn, end, fetch=B.get):
    """기간 안에 정기보고서를 낸 회사의 종목코드"""
    codes, page = set(), 1
    while True:
        j = json.loads(fetch("list.json", key, bgn_de=bgn, end_de=end, pblntf_ty="A", page_no=page,
                             page_count=100).decode("utf-8", "ignore"))
        if j.get("status") != "000":
            break
        for it in j.get("list") or []:
            if it.get("stock_code"):
                codes.add(it["stock_code"].strip())
        if page >= int(j.get("total_page") or 1) or page >= 30:
            break
        page += 1
    return codes


def changed(today, companies, public, deals, holds, kr_codes=()):
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=DAYS)).isoformat()
    out = set()
    by_code = {str(c.get("code")): cid for cid, c in companies.items() if c.get("country") == "KR"}
    out |= {by_code[c] for c in kr_codes if c in by_code}
    for items in ((public or {}).get("chains") or {}).values():
        for it in items:
            if it.get("kind") == "공시" and (it.get("first_seen") or "")[:10] >= since:
                out |= set(it.get("companies") or [])
    for src in (deals, holds):
        for r in (src or {}).get("rows") or []:
            if (r.get("date") or "") >= since and r.get("co"):
                out.add(r["co"])
    return sorted(c for c in out if c in companies)


def main(argv):
    now = dt.datetime.now(KST)
    if "--full" in argv or now.weekday() == 6:
        print("ALL")
        return 0
    today = now.date().isoformat()
    key = os.environ.get("DART_API_KEY", "").strip()
    codes = set()
    if key:
        try:
            codes = dart_periodic(key, (now.date() - dt.timedelta(days=DAYS)).strftime("%Y%m%d"), now.strftime("%Y%m%d"))
        except Exception as e:  # noqa: BLE001
            print("정기공시 목록 실패: %s" % e, file=sys.stderr)
    ids = changed(today, W.load(ROOT / "config/companies.json", {}) or {}, W.load(ROOT / "data/public_news.json", {}),
                  W.load(ROOT / "data/deals.json", {}), W.load(ROOT / "data/holdings.json", {}), codes)
    print("공시가 나온 회사 %d곳" % len(ids), file=sys.stderr)
    print(",".join(ids))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
