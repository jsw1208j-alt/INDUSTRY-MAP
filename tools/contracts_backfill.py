"""지난 수주 공시를 OpenDART 에서 거꾸로 채운다 → data/contracts_old.json

data/contracts.json 장부는 매시간 data/deals.json(최근 120일)에서 쌓인다. 그 전의 계약은 여기서 한 번 채운다.
손으로 돌리는 작업이다 (.github/workflows/backfill.yml). 이미 받은 접수번호는 다시 받지 않으므로
하루 요청 한도에 걸려 멈춰도 다음에 이어서 돌리면 된다.

  DART_API_KEY=... python tools/contracts_backfill.py [--years 3] [--max-docs 3000] [--only skh,sec]

순서
  1. corpCode.xml 로 종목코드 → DART 고유번호
  2. 지도에 있는 한국 상장사마다 list.json (거래소 공시, 기간 제한 없음) 에서 단일판매ㆍ공급계약 체결·해지만 고른다
  3. 장부에 없는 접수번호만 document.xml 원문을 받아 tools/filings.py 와 같은 방법으로 읽는다
"""
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filings as F  # noqa: E402
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
API = "https://opendart.fss.or.kr/api/"
OUT = ROOT / "data/contracts_old.json"


class Limit(Exception):
    """하루 요청 한도 초과"""


def get(path, key, **q):
    q["crtfc_key"] = key
    req = urllib.request.Request(API + path + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "industry-map/1.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def corp_codes(key, fetch=get):
    body = fetch("corpCode.xml", key)
    if not body.startswith(b"PK"):
        raise RuntimeError(body[:200].decode("utf-8", "ignore"))
    z = zipfile.ZipFile(io.BytesIO(body))
    xml = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    out = {}
    for m in re.finditer(r"<list>(.*?)</list>", xml, re.S):
        blk = m.group(1)
        cc = re.search(r"<corp_code>\s*(\d{8})\s*</corp_code>", blk)
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", blk)
        if cc and sc:
            out[sc.group(1)] = cc.group(1)
    return out


def contract_list(key, corp, bgn, end, fetch=get, sleep=0.15):
    """한 회사의 거래소 공시 가운데 수주 체결·해지 → [(접수번호, 날짜, 제목, 갈래)]"""
    out, page = [], 1
    while True:
        j = json.loads(fetch("list.json", key, corp_code=corp, bgn_de=bgn, end_de=end, pblntf_ty="I",
                             page_no=page, page_count=100).decode("utf-8", "ignore"))
        st = j.get("status")
        if st == "020":
            raise Limit(j.get("message"))
        if st != "000":
            break
        for it in j.get("list") or []:
            g, kind, _ = F.classify(it.get("report_nm"))
            if kind in W.KINDS:
                d = it.get("rcept_dt") or ""
                out.append((it.get("rcept_no"), "%s-%s-%s" % (d[:4], d[4:6], d[6:8]), it.get("report_nm") or "", kind))
        if page >= int(j.get("total_page") or 1):
            break
        page += 1
        time.sleep(sleep)
    return out


def row_of(cid, rcp, date, title, kind, x):
    r = {"id": rcp, "co": cid, "date": date, "kind": kind, "title": title}
    if "정정" in title:
        r["fix"] = 1
    if x is not None:
        r["x"] = F.clean_x(kind, x)
    return W.slim(r)


def run(key, companies, have, years=3, max_docs=3000, only=None, today=None, fetch=get, fetch_doc=F.fetch_doc,
        sleep=0.2, log=print):
    today = today or dt.date.today().isoformat()
    bgn = (dt.date.fromisoformat(today) - dt.timedelta(days=int(365 * years))).strftime("%Y%m%d")
    end = today.replace("-", "")
    codes = corp_codes(key, fetch)
    targets = [(cid, c["code"]) for cid, c in companies.items()
               if c.get("country") == "KR" and re.fullmatch(r"\d{6}", str(c.get("code") or ""))
               and (not only or cid in only)]
    new, docs, listed, stop = {}, 0, 0, None
    for i, (cid, code) in enumerate(targets):
        corp = codes.get(code)
        if not corp:
            continue
        try:
            items = contract_list(key, corp, bgn, end, fetch)
        except Limit as e:
            stop = "한도: %s" % e
            break
        except Exception as e:  # noqa: BLE001
            log("  목록 실패 %s %s" % (cid, str(e)[:80]))
            continue
        listed += len(items)
        for rcp, date, title, kind in items:
            if rcp in have or rcp in new:
                continue
            x = None
            if kind in W.KINDS and docs < max_docs:      # 해지 공시도 원문을 읽는다 (원래 계약과 잇는 최초 공시일·상대방)
                try:
                    x = F.parse_doc(fetch_doc(key, rcp), kind)
                    docs += 1
                    time.sleep(sleep)
                except Exception as e:  # noqa: BLE001
                    if "020" in str(e) or "한도" in str(e):
                        stop = "한도: 원문"
                        break
                    log("  원문 실패 %s %s" % (rcp, str(e)[:80]))
                    continue
            elif kind in W.KINDS:
                continue  # 이번엔 원문 몫을 다 썼다: 다음 실행에서 받는다
            new[rcp] = row_of(cid, rcp, date, title, kind, x)
        if stop:
            break
        if (i + 1) % 50 == 0:
            log("  %d/%d 회사 · 공시 %d건 · 새로 %d건 · 원문 %d건" % (i + 1, len(targets), listed, len(new), docs))
    return new, {"companies": len(targets), "listed": listed, "new": len(new), "docs": docs, "stop": stop}


def main(argv):
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        print("DART_API_KEY 가 없어 건너뜀")
        return 0
    years, max_docs, only = 3, 3000, None
    for i, a in enumerate(argv):
        if a == "--years" and i + 1 < len(argv):
            years = float(argv[i + 1])
        if a == "--max-docs" and i + 1 < len(argv):
            max_docs = int(argv[i + 1])
        if a == "--only" and i + 1 < len(argv):
            only = set(argv[i + 1].split(","))
    companies = W.load(ROOT / "config/companies.json", {}) or {}
    old = W.load(OUT, {}) or {}
    rows = dict(old.get("rows") or {})
    ledger = (W.load(ROOT / "data/contracts.json", {}) or {}).get("rows") or {}
    have = set(rows) | set(ledger)
    # 2026-11-28: 원문을 안 읽고 쌓인 해지 공시(상대방·최초 공시일 없음)는 다시 받는다
    redo = {k for k, r in W.merge_rows(rows, ledger).items()
            if r.get("kind") == "수주 해지" and not r.get("original_date")}
    have -= redo
    if redo:
        print("원문을 다시 읽을 해지 공시 %d건" % len(redo))
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    new, st = run(key, companies, have, years, max_docs, only, today)
    rows.update(new)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    W.save(OUT, {"updated": now, "years": years, "rows": rows})
    print("지난 수주 공시: 회사 %(companies)d곳 · 목록 %(listed)d건 · 새로 %(new)d건 · 원문 %(docs)d건" % st,
          "· 멈춤(%s)" % st["stop"] if st["stop"] else "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
