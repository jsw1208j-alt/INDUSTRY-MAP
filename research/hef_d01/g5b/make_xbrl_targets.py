"""원본 XBRL 전체 수집 대상 목록을 만든다 (호출 0회).

사용: python -I make_xbrl_targets.py RECEIPT_INDEX.csv.gz UNIVERSE.csv OUT.csv
- 접수 판본 색인에서 보고서코드가 확정된 사업보고서(11011)·반기보고서(11012)의 모든 판본(최초·정정·첨부)을 넣는다.
- 분기보고서는 1분기·3분기 보고서코드를 근거 없이 정하지 않으려고 넣지 않는다.
- 순서: 기존 수집 561곳 → 연결 확인 → 연결 미확정 → 주식코드만 있는 법인, 같은 법인 안에서는 접수번호 순.
"""
import csv, gzip, sys

idx, uni, out = sys.argv[1:4]
pri = {"EXISTING_COLLECTED_561": 0, "ADD_TARGET_VERIFIED_LINK": 1, "ADD_TARGET_LINK_UNCONFIRMED": 2,
       "ADD_TARGET_IDENTITY_CANDIDATE": 2, "ADD_TARGET_CORPCODE_STOCK_ONLY": 3}
cls = {r["corp_code"]: r["universe_class"] for r in csv.DictReader(open(uni, encoding="utf-8"))}
op = gzip.open if idx.endswith(".gz") else open
rows = [r for r in csv.DictReader(op(idx, "rt", encoding="utf-8")) if r["reprt_code"] in ("11011", "11012")]
rows.sort(key=lambda r: (pri.get(cls.get(r["corp_code"], ""), 9), r["corp_code"], r["rcept_no"]))
cols = ["corp_code", "rcept_no", "rcept_dt", "reprt_code", "is_original", "link_status"]
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
print(len(rows), "receipts", sum(r["is_original"] == "True" for r in rows), "originals")
