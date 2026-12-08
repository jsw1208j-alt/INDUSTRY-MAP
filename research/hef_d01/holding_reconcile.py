"""지주사 매출 행 수 대조표 — 573·739·743·748 (HEF-D01 G5A-REAUDIT-FIX-001 의무 5).

네 숫자는 서로 다른 테이블·필터·단위의 집계다. 같은 것을 다르게 센 것이 아니다.
  573  L2 합성 매출 격리 구역(l2 revenue_composite) 원천 행 — 저장소에 들어오지 않은 L2 쪽 행
  739  저장소 fact_version 의 지주사 매출 값 중 보유 시작 기간 이후(period_end >= holding_from_period)
  748  저장소 fact_version 에서 use_restriction=REVENUE_DEFINITION_UNVERIFIED_HOLDING 인 전 기간 값
  743  제외 원장 요약의 NOT_PIT_ELIGIBLE:REVENUE_DEFINITION_UNVERIFIED_HOLDING — 한 행에 사유가 둘이면 grade_reason 이 우선(coalesce)이라 748 에서 빠진 행
통화 규칙(G5A-REAUDIT-FIX-001 의무 2) 적용 뒤에는 XBRL 지주사 매출 값 64개가 CURRENCY_NOT_IN_SOURCE 를 먼저 달아 제한 코드 기준 숫자가 731/748/743 → 667/684/679 로 줄지만,
739 행 모두 비적격인 점은 같다(POST_HOLDING_RESTRICTION 행으로 사유별 분해).
사용: python holding_reconcile.py STORE.duckdb L2_DIR OUT.csv
"""
import csv
import glob
import sys

import duckdb
import polars as pl

HOLD = "REVENUE_DEFINITION_UNVERIFIED_HOLDING"
BASE = "FROM fact_version f JOIN entity e ON e.corp_code=f.corp_key WHERE f.item_std='ifrs-full_Revenue' AND e.holding_known_from IS NOT NULL"


def reconcile(con, l2_dir):
    q = lambda sql: con.execute(sql).fetchone()[0]
    comp = glob.glob(f"{l2_dir}/revenue_composite/*.parquet")
    n_comp = sum(pl.scan_parquet(f).select(pl.len()).collect().item() for f in comp)
    rows = [
        ("L2_COMPOSITE", "L2 revenue_composite (합성 매출 격리 구역)", "전 행", "원천 행", n_comp, "저장소 밖. 지주사 합성 매출 계산에 쓰이던 원천 줄 — 저장소의 값 행과 단위가 다름"),
        ("STORE_ALL", "fact_version", "지주사 매출, 전 기간·전 사유", "값 행", q(f"SELECT count(*) {BASE}"), "지주사 102사의 매출 값 전부"),
        ("STORE_POST_HOLDING", "fact_version", "지주사 매출, period_end >= holding_from_period", "값 행", q(f"SELECT count(*) {BASE} AND f.period_end >= e.holding_from_period"), "지시서·보고서의 '739' 기준"),
        ("STORE_POST_HOLDING_WITH_REASON", "fact_version", "위 + use_restriction=" + HOLD, "값 행", q(f"SELECT count(*) {BASE} AND f.period_end >= e.holding_from_period AND f.use_restriction='{HOLD}'"), "보고서의 '사유 코드 731' 기준"),
        ("STORE_RESTRICTION_ALL_PERIODS", "fact_version", "use_restriction=" + HOLD + ", 전 기간", "값 행", q(f"SELECT count(*) FROM fact_version WHERE use_restriction='{HOLD}'"), "설명문의 '748' 기준"),
        ("STORE_RESTRICTION_BEFORE_HOLDING", "fact_version", "use_restriction=" + HOLD + " 이면서 period_end < holding_from_period", "값 행", q(f"SELECT count(*) {BASE} AND f.period_end < e.holding_from_period AND f.use_restriction='{HOLD}'"), "748 − 731 = 보유 시작 이전 기간에도 같은 제한을 건 행"),
        ("LEDGER_REASON_COALESCE", "fact_version (제외 원장 계산식)", "비적격 값을 coalesce(grade_reason, use_restriction) 로 집계해 이 사유로 나온 행", "값 행",
         q(f"SELECT count(*) FROM fact_version WHERE NOT pit_eligible AND coalesce(grade_reason, use_restriction, 'UNSPECIFIED')='{HOLD}'"), "제외 원장 요약의 '743' 기준. grade_reason 이 먼저 잡힌 행은 다른 사유 줄로 간다"),
        ("LEDGER_REASON_SHADOWED", "fact_version", "use_restriction=" + HOLD + " 인데 grade_reason 이 있어 원장에서 다른 사유로 집계된 행", "값 행",
         q(f"SELECT count(*) FROM fact_version WHERE use_restriction='{HOLD}' AND grade_reason IS NOT NULL"), "748 − 743"),
        ("STORE_DISTINCT_KEYS_POST_HOLDING", "fact_version", "위 739 의 (corp, period_end, value_kind, scope) 고유 키", "고유 키",
         q(f"SELECT count(*) FROM (SELECT DISTINCT f.corp_key, f.period_end, f.value_kind, f.scope {BASE} AND f.period_end >= e.holding_from_period)"), "같은 키에 api_latest·xbrl_original 두 판이 있어 행 수보다 적다"),
    ]
    # 보유 시작 이후 739 행이 모두 비적격인지, 각 행이 어떤 제한 사유를 달고 있는지(통화 제한이 지주사 제한을 덮은 행 포함)
    by = con.execute(f"SELECT coalesce(f.use_restriction, 'NONE'), f.pit_eligible, count(*) {BASE} AND f.period_end >= e.holding_from_period GROUP BY 1, 2 ORDER BY 3 DESC").fetchall()
    for code, elig, n in by:
        rows.append((f"POST_HOLDING_RESTRICTION:{code}:{'eligible' if elig else 'ineligible'}", "fact_version", f"739 행 중 use_restriction={code}, pit_eligible={elig}", "값 행", n,
                     "다른 제한 사유(통화 미확인 등)가 먼저 걸린 행도 비적격이라 엄격 표본에 들어가지 않는다" if not elig and code != HOLD else ""))
    cols = ["basis_id", "table", "filter", "unit", "count", "note"]
    ids = {r[0]: r[4] for r in rows}
    n_post = ids["STORE_POST_HOLDING"]
    n_elig = sum(n for code, elig, n in by if elig)
    checks = [("보유 시작 이후 지주사 매출 739 행 중 적격 값 0", n_elig == 0),
              ("제한 사유별 합 = 보유 시작 이후 행 수", sum(n for _, _, n in by) == n_post),
              ("제한 전 기간 = 보유 시작 이후 제한 + 보유 시작 이전 제한", ids["STORE_RESTRICTION_ALL_PERIODS"] == ids["STORE_POST_HOLDING_WITH_REASON"] + ids["STORE_RESTRICTION_BEFORE_HOLDING"]),
              ("제한 전 기간 = 원장 coalesce 집계 + 그림자 행", ids["STORE_RESTRICTION_ALL_PERIODS"] == ids["LEDGER_REASON_COALESCE"] + ids["LEDGER_REASON_SHADOWED"])]
    return cols, rows, checks


def main():
    con = duckdb.connect(sys.argv[1], read_only=True)
    cols, rows, checks = reconcile(con, sys.argv[2])
    with open(sys.argv[3], "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(rows)
    for label, ok in checks:
        print(("OK  " if ok else "FAIL"), label)
    return 0 if all(ok for _, ok in checks) else 3


if __name__ == "__main__":
    sys.exit(main())
