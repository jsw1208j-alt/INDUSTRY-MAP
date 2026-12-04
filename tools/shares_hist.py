"""시점별 주식 수 이력 → data/pit/shares_hist.json (HEF-T01 F-003 · HEF-T02 share_capital_history 최소판)

과거 성적표(조건 검색 가치 축)가 '지금 주식 수'를 과거 날짜에 쓰지 않게, 정기보고서마다 그때의 주식 수와
그 보고서가 공시된 날(이때부터 알 수 있었음)을 쌓는다.

  DART (한국): 정기보고서 주식총수현황(stockTotqySttus) — 보고서 접수번호(rcept_no) 앞 8자리가 공시일
               보통주 발행·자기주식·유통(발행 − 자기주식) 주식 수, 기준일(stlm_dt)
  SEC (미국 상장): companyfacts dei:EntityCommonStockSharesOutstanding — 표지 기준일(end)과 제출일(filed)
  나머지 해외: 원천 없음 → 이력 없음 (성적표는 가치 축을 '산정 보류')

이미 받은 보고서는 다시 받지 않는다 (tried 에 남김). 한 번에 부르는 상한은 --max-calls.

  python tools/shares_hist.py [--years 2023-2026] [--max-calls 6000] [--only id,id]
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "pit" / "shares_hist.json"
REPORTS = ("11013", "11012", "11014", "11011")          # 1분기·반기·3분기·사업
DUE = {"11013": (5, 20), "11012": (8, 20), "11014": (11, 20), "11011": (3, 31)}   # 이 날 전이면 아직 안 나왔을 수 있어 건너뜀


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def ymd(s):
    s = re.sub(r"\D", "", str(s or ""))
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else ""


def dart_row(rows, rcp_hint=""):
    """주식총수현황 목록 → 한 줄 {end, t, rcp, issued, treasury, n}. 보통주(없으면 합계)만"""
    import build_cards as bc
    st = bc.stock_from(rows)
    if not st:
        return None
    c = st.get("보통주") or {}
    if not c.get("issued"):
        return None
    rcp = next((str(r.get("rcept_no") or "") for r in rows if r.get("rcept_no")), "") or rcp_hint
    if not re.fullmatch(r"\d{14}", rcp):
        return None                                      # 공시일을 증명할 수 없으면 싣지 않는다
    tr = c.get("treasury") or 0
    n = c.get("float") or (c["issued"] - tr)
    pf = st.get("우선주") or {}                         # HEF-T01 F-003: 우선주도 그때 값으로 (v2 보통주 몫 비율). 없으면 0 을 명시
    return {"end": ymd(st.get("_date")), "t": ymd(rcp[:8]), "rcp": rcp, "issued": int(c["issued"]),
            "treasury": int(tr), "n": int(n), "src": "dart",
            "pref": int(pf.get("issued") or 0), "pref_treasury": int(pf.get("treasury") or 0)}


def due_ok(year, rc, today):
    m, d = DUE[rc]
    y = int(year) + (1 if rc == "11011" else 0)
    return dt.date(y, m, d) <= today


def collect_dart(book, tried, companies, years, max_calls, only, log, refetch_pref=False):
    import build_cards as bc
    key = os.environ.get("DART_API_KEY")
    if not key:
        log("DART_API_KEY 없음 — 한국 건너뜀")
        return 0
    d = bc.Dart(key, pause=0.12)
    corp = d.corp_codes()
    today = dt.date.today()
    for cid, c in sorted(companies.items()):
        if c.get("country") != "KR" or (only and cid not in only) or c.get("code") not in corp:
            continue
        for y in years:
            for rc in REPORTS:
                k = "%s:%s:%s" % (cid, y, rc)
                if not due_ok(y, rc, today):
                    continue
                if k in tried and not (refetch_pref and tried[k] == "000" and need_pref(book.get(cid), y, rc)):
                    continue
                if d.calls >= max_calls:
                    return d.calls
                try:
                    res = d.get("stockTotqySttus.json", corp_code=corp[c["code"]], bsns_year=str(y), reprt_code=rc)
                except Exception as e:  # noqa: BLE001
                    log("  %s %s %s 실패: %s" % (cid, y, rc, type(e).__name__))
                    continue
                tried[k] = res.get("status", "")
                row = dart_row(res.get("list") or [])
                if row:
                    rows = book.setdefault(cid, [])
                    old = next((r for r in rows if r.get("rcp") == row["rcp"]), None)
                    if old is None:
                        rows.append(row)
                    elif "pref" not in old:                 # 같은 보고서: 우선주 칸만 채운다 (다른 값은 그대로)
                        old["pref"], old["pref_treasury"] = row["pref"], row["pref_treasury"]
    return d.calls


def need_pref(rows, y, rc):
    """그 해·그 보고서 줄에 우선주 칸이 아직 없으면 True (예전 수집분)"""
    y = int(y) + (1 if rc == "11011" else 0)
    return any("pref" not in r and str(r.get("t", ""))[:4] in (str(y), str(y + 1)) for r in rows or [] if r.get("src") == "dart")


def sec_cik(card):
    for f in ((card or {}).get("_fin") or {}).get("filings") or []:
        m = re.search(r"/edgar/data/(\d+)/", f.get("url") or "")
        if m:
            return int(m.group(1))
    return None


def sec_rows(facts):
    """companyfacts → [{end, t, n, src}] (보통주 합계: 같은 제출의 여러 클래스는 더함)"""
    ent = (((facts or {}).get("facts") or {}).get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}
    by = {}
    for e in (ent.get("units") or {}).get("shares") or []:
        if e.get("val") is None or not e.get("filed") or not e.get("end"):
            continue
        k = (e["end"][:10], e.get("accn") or "")
        b = by.setdefault(k, {"end": e["end"][:10], "t": e["filed"][:10], "n": 0, "src": "sec", "accn": e.get("accn") or ""})
        b["n"] += int(e["val"])
        b["t"] = max(b["t"], e["filed"][:10])
    rows = {}
    for b in by.values():                                # 같은 기준일이면 먼저 제출된 것 (그날 알려진 값)
        if b["end"] not in rows or b["t"] < rows[b["end"]]["t"]:
            rows[b["end"]] = b
    return sorted(rows.values(), key=lambda r: (r["t"], r["end"]))


def collect_sec(book, tried, only, log, since):
    import build_cards as bc
    s = bc.Sec(os.environ.get("SEC_USER_AGENT", "").strip() or None)       # cards.yml 과 같은 연락처 (없으면 기본값 — SEC 가 막을 수 있음)
    n = 0
    for p in sorted((ROOT / "data" / "cards").glob("*.json")):
        card = load(p) or {}
        cid = card.get("id")
        if not cid or (only and cid not in only) or ((card.get("_fin") or {}).get("src") != "sec"):
            continue
        cik = sec_cik(card)
        if not cik:
            continue
        try:
            facts = s.facts(cik)
            n += 1
        except Exception as e:  # noqa: BLE001
            log("  %s SEC 실패: %s" % (cid, type(e).__name__))
            continue
        rows = [r for r in sec_rows(facts) if r["t"] >= since]
        if rows:
            book[cid] = rows                            # SEC 는 매번 전체 이력을 다시 받는다 (한 번 호출)
        tried["%s:sec" % cid] = len(rows)
    return n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="2023-%d" % dt.date.today().year)
    ap.add_argument("--max-calls", type=int, default=6000)
    ap.add_argument("--only", default="")
    ap.add_argument("--no-sec", action="store_true")
    ap.add_argument("--no-dart", action="store_true")
    ap.add_argument("--refetch-pref", action="store_true", help="우선주 칸 없는 예전 DART 줄을 다시 받아 채움 (HEF-T01 F-003)")
    a = ap.parse_args(argv)
    y0, y1 = (int(x) for x in a.years.split("-"))
    only = set(x for x in a.only.split(",") if x)
    prev = load(OUT, {}) or {}
    book, tried = prev.get("cos") or {}, prev.get("tried") or {}
    companies = load(ROOT / "config" / "companies.json", {}) or {}
    log = print
    nd = 0 if a.no_dart else collect_dart(book, tried, companies, range(y0, y1 + 1), a.max_calls, only, log, a.refetch_pref)
    ns = 0 if a.no_sec else collect_sec(book, tried, only, log, "%d-01-01" % (y0 - 1))
    for rows in book.values():
        rows.sort(key=lambda r: (r["t"], r.get("end", "")))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT.write_text(json.dumps({"updated": now, "about": "회사별 정기보고서·SEC 표지의 보통주 유통 주식 수(n)와 그 공시일(t). "
                                                      "t 다음 날부터 그 값을 알 수 있었다 (tools/shares_hist.py, HEF-T01 F-003)",
                               "cos": book, "tried": tried}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("주식 수 이력: 회사 %d곳 · 줄 %d · DART 호출 %d · SEC 호출 %d" % (len(book), sum(len(v) for v in book.values()), nd, ns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
