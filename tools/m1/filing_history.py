"""DART 정기보고서 공시 이력(2015~) + 기업개황(KSIC) — 회사별 1~2회 호출. 중간 저장·재개.
출력: research/m1/out/filings_periodic.json {id: [[rcept_no, rcept_dt, report_nm], ...]}, company_info.json"""
import json, os, time, datetime as dt
from pathlib import Path
import build_cards as bc
OUT = Path("research/m1/out")

def main(job):
    d = bc.Dart(os.environ["DART_API_KEY"], pause=0.12)          # 분당 약 500회: 운영 수집보다 느리게
    m = bc.read_map()
    cc = d.corp_codes()
    ids = [c for c in bc.companies(m) if bc.stock_code(m, c) and bc.stock_code(m, c) in cc]
    fp, cp = OUT / "filings_periodic.json", OUT / "company_info.json"
    hist = json.loads(fp.read_text()) if fp.exists() else {}
    info = json.loads(cp.read_text()) if cp.exists() else {}
    t0, calls0 = time.monotonic(), d.calls
    seen_at = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
    for n, cid in enumerate(ids):
        corp = cc[bc.stock_code(m, cid)]
        if cid not in hist:
            rows, page = [], 1
            while True:
                r = d.get("list.json", corp_code=corp, bgn_de="20150101", end_de="20261231", pblntf_ty="A",
                          last_reprt_at="N", page_no=page, page_count=100)
                rows += [[x["rcept_no"], x["rcept_dt"], x["report_nm"].strip()] for x in r.get("list", [])]
                if page >= int(r.get("total_page") or 1):
                    break
                page += 1
            hist[cid] = rows
        if cid not in info:
            r = d.get("company.json", corp_code=corp)
            info[cid] = {k: r.get(k) for k in ("corp_code", "corp_name", "stock_code", "corp_cls", "induty_code", "acc_mt", "est_dt")}
            info[cid]["seen_at"] = seen_at
        if n % 50 == 0:
            fp.write_text(json.dumps(hist, ensure_ascii=False)); cp.write_text(json.dumps(info, ensure_ascii=False))
            print("%d/%d  호출 %d  %.0f초" % (n, len(ids), d.calls - calls0, time.monotonic() - t0))
    fp.write_text(json.dumps(hist, ensure_ascii=False)); cp.write_text(json.dumps(info, ensure_ascii=False))
    print("끝: 회사 %d, 호출 %d, %.0f초" % (len(ids), d.calls - calls0, time.monotonic() - t0))
