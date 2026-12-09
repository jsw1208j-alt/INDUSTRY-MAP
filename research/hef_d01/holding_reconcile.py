"""지주사 매출 행 수 대조표 (REAUDIT-FIX-001 의무 5 → CLOSEOUT-002 의무 1 반영).

집계 기준
  L2_COMPOSITE          L2 합성 매출 격리 구역(revenue_composite) 원천 줄 — 저장소 밖 (이전 보고의 '573')
  STORE_ALL             저장소 fact_version 의 지주사 매출 값, 전 기간
  STORE_POST_HOLDING    그중 근거 기간 이후(period_end >= holding_from_period) — 이전 보고의 '739'
  STORE_PRE_HOLDING     그중 근거 기간 이전 — 일반 기업 매출(이전 규칙에서는 전 기간 일괄 비적격이라 '748 = 731 + 17' 의 17)
  PIT_KNOWN@t           근거 기간 이후 값 중 t 이전에 공시됐고(available_at < t) 근거 공시도 t 이전(holding_known_from < t)인 값 → 시점 조회에서 제외
  PIT_NOT_YET_KNOWN@t   근거 기간 이후 값 중 t 이전에 공시됐으나 근거 공시는 t 이후 → 시점 조회에는 남고 사후 QC 조회에서만 제외
이전 규칙(전체 기간 지주사 목록으로 매출 전 기간을 use_restriction=REVENUE_DEFINITION_UNVERIFIED_HOLDING, pit_eligible=false)은 CLOSEOUT-002 에서 없앴다.
그 사유 코드 행 수(748·743·731)는 이제 0 이어야 한다(검사 항목).
사용: python holding_reconcile.py STORE.duckdb L2_DIR OUT.csv [ASOF ...]
"""
import csv
import glob
import sys

import duckdb
import polars as pl

OLD_CODE = "REVENUE_DEFINITION_UNVERIFIED_HOLDING"
DEFAULT_ASOF = ("2017-06-30", "2020-12-31", "2023-12-31", "2026-12-07")
BASE = "FROM fact_version f JOIN entity e ON e.corp_code=f.corp_key WHERE f.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL"
POST = BASE + " AND f.period_end >= e.holding_from_period"


def reconcile(con, l2_dir, asofs=DEFAULT_ASOF):
    q = lambda sql: con.execute(sql).fetchone()[0]
    comp = glob.glob(f"{l2_dir}/revenue_composite/*.parquet")
    n_comp = sum(pl.scan_parquet(f).select(pl.len()).collect().item() for f in comp)
    rows = [
        ("L2_COMPOSITE", "L2 revenue_composite", "전 행", "원천 줄", n_comp, "저장소 밖. 합성 매출 계산에 쓰이던 원천 줄 — 저장소 값 행과 단위가 다름"),
        ("STORE_ALL", "fact_version", "지주사 매출, 전 기간", "값 행", q(f"SELECT count(*) {BASE}"), ""),
        ("STORE_POST_HOLDING", "fact_version", "지주사 매출, period_end >= holding_from_period", "값 행", q(f"SELECT count(*) {POST}"), "이전 보고의 '739' 기준"),
        ("STORE_PRE_HOLDING", "fact_version", "지주사 매출, period_end < holding_from_period", "값 행",
         q(f"SELECT count(*) {BASE} AND f.period_end < e.holding_from_period"), "일반 기업 기간의 매출 — 지주사 사유로 제외하지 않는다"),
        ("STORE_OLD_BLANKET_CODE", "fact_version", f"use_restriction={OLD_CODE}", "값 행",
         q(f"SELECT count(*) FROM fact_version WHERE use_restriction='{OLD_CODE}'"), "이전 일괄 비적격 사유 코드 — 0 이어야 한다"),
        ("ENTITY_HOLDING_FIRMS", "entity", "holding_from_period 있음", "기업", q("SELECT count(*) FROM entity WHERE holding_from_period IS NOT NULL"), ""),
        ("ENTITY_KNOWN_FROM_FILING", "entity", "holding_known_basis=FIRST_FILING_OF_EVIDENCE_PERIOD", "기업",
         q("SELECT count(*) FROM entity WHERE holding_known_basis='FIRST_FILING_OF_EVIDENCE_PERIOD'"), "근거 기간 정기보고서의 최초 접수일을 알려진 날로 쓴 기업"),
        ("ENTITY_NO_FILING_EVIDENCE", "entity", "holding_known_basis=NO_FILING_FOR_EVIDENCE_PERIOD", "기업",
         q("SELECT count(*) FROM entity WHERE holding_known_basis='NO_FILING_FOR_EVIDENCE_PERIOD'"), "공시 목록에 근거 기간 보고서가 없어 시점상 알려진 날이 없음 — 사후 QC 에서만 제외"),
    ]
    by = con.execute(f"""SELECT CASE WHEN f.period_end >= e.holding_from_period THEN 'POST' ELSE 'PRE' END, f.source,
                                coalesce(f.use_restriction, 'NONE'), f.pit_eligible, count(*) {BASE} GROUP BY ALL ORDER BY ALL""").fetchall()
    for side, src, code, elig, n in by:
        rows.append((f"{side}_HOLDING:{src}:{code}:{'eligible' if elig else 'ineligible'}", "fact_version",
                     f"{side} 기간, source={src}, use_restriction={code}, pit_eligible={elig}", "값 행", n,
                     "지주사 사유가 아닌 다른 원천 제한(통화 미확인·판 근거 등)" if not elig else ""))
    checks = [("이전 일괄 비적격 사유 코드 0", rows[4][4] == 0),
              ("전 기간 = 근거 기간 이후 + 이전", rows[1][4] == rows[2][4] + rows[3][4]),
              ("사유별 분해 합 = 전 기간", sum(r[4] for r in by) == rows[1][4])]
    has_macro = con.execute("SELECT count(*) FROM duckdb_functions() WHERE function_name='qc_strict_value_asof'").fetchone()[0] > 0
    for t in asofs:
        known = q(f"SELECT count(*) {POST} AND f.available_at < '{t}' AND e.holding_known_from < '{t}'")
        unknown = q(f"SELECT count(*) {POST} AND f.available_at < '{t}' AND (e.holding_known_from IS NULL OR e.holding_known_from >= '{t}')")
        rows.append((f"PIT_KNOWN@{t}", "fact_version", f"근거 기간 이후, available_at < t, holding_known_from < t", "값 행", known, "시점 조회에서 제외"))
        rows.append((f"PIT_NOT_YET_KNOWN@{t}", "fact_version", "근거 기간 이후, available_at < t, 근거 공시가 t 이후", "값 행", unknown,
                     "시점 조회에는 남고 사후 QC 조회에서만 제외"))
        if has_macro:
            left_pit = q(f"""SELECT count(*) FROM strict_value_asof('{t}') v JOIN entity e ON e.corp_code=v.corp_key
                             WHERE v.item_std='ifrs-full_Revenue' AND e.holding_known_from < '{t}' AND v.period_end >= e.holding_from_period""")
            left_qc = q(f"""SELECT count(*) FROM qc_strict_value_asof('{t}') v JOIN entity e ON e.corp_code=v.corp_key
                            WHERE v.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL AND v.period_end >= e.holding_from_period""")
            checks.append((f"{t} 시점 조회에 알려진 지주사 근거 기간 이후 매출 0", left_pit == 0))
            checks.append((f"{t} 사후 QC 조회에 지주사 근거 기간 이후 매출 0", left_qc == 0))
    cols = ["basis_id", "table", "filter", "unit", "count", "note"]
    return cols, rows, checks


def main():
    con = duckdb.connect(sys.argv[1], read_only=True)
    cols, rows, checks = reconcile(con, sys.argv[2], tuple(sys.argv[4:]) or DEFAULT_ASOF)
    with open(sys.argv[3], "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(rows)
    for label, ok in checks:
        print(("OK  " if ok else "FAIL"), label)
    return 0 if all(ok for _, ok in checks) else 3


if __name__ == "__main__":
    sys.exit(main())
