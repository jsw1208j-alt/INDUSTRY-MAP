"""기존(api_latest) ↔ 신규(bulk_latest) 대조 v0.2 — 통일 비교키 (감사 G4-A04, A07).

비교키 = 통합 저장소 조회 키와 동일: (corp_key, period_end, scope, item_std, value_kind, currency, unit)
양쪽 모두 키별 후보 값 목록을 만든 뒤 versioning.compare_verdict 로 판정:
  양쪽 중 어느 한쪽이라도 서로 다른 후보가 둘 이상이면 MULTI_CANDIDATE (하나만 맞아도 EXACT 아님)
  원화만 반올림 허용오차, 그 외 통화는 정확 일치만.
대상: 기존 561 중 12월 결산·통화 확인된 판. 신규 쪽은 같은 법인 키(corp_key)로만 연결 (검증 안 된 종목코드는 UNRESOLVED 키라 연결 안 됨).
사용: python compare_old_new.py STORE.duckdb OUT_DIR
"""
import json
import os
import sys

import duckdb
import polars as pl

from versioning import compare_verdict

KEY = ["corp_key", "period_end", "scope", "item_std", "value_kind", "currency", "unit"]


def main():
    store, out = sys.argv[1], sys.argv[2]
    con = duckdb.connect(store, read_only=True, config={"memory_limit": "2500MB", "threads": 2,
                                                         "preserve_insertion_order": False})
    k = ", ".join(KEY)
    q = f"""
      WITH a AS (SELECT {k}, list(DISTINCT value) AS old_vals, min(statement_raw) AS stmt
                 FROM fact_version WHERE source='api_latest' AND period_end IS NOT NULL AND currency IS NOT NULL GROUP BY ALL),
           keys AS (SELECT DISTINCT corp_key FROM a),
           b AS (SELECT {k}, list(DISTINCT value) AS new_vals, min(statement) AS bstmt
                 FROM bulk_latest WHERE corp_key IN (SELECT corp_key FROM keys) GROUP BY ALL)
      SELECT {k}, old_vals, new_vals, coalesce(stmt, bstmt) AS stmt
      FROM a FULL OUTER JOIN b USING ({k})"""
    J = pl.from_arrow(con.execute(q).to_arrow_table())

    def verdict(r):
        ov, nv = r["old_vals"] or [], r["new_vals"] or []
        if len(set(ov)) > 1:
            return "MULTI_CANDIDATE_OLD"
        return compare_verdict(ov[0] if ov else None, nv, r["currency"])

    J = J.with_columns(pl.struct(["old_vals", "new_vals", "currency"]).map_elements(verdict, return_dtype=pl.String).alias("verdict"))
    summ = J.group_by(["stmt", "verdict"]).len().sort(["stmt", "verdict"])
    summ.write_csv(os.path.join(out, "old_new_compare_v2.csv"))
    nonsce = J.filter(pl.col("stmt") != "SCE")
    res = {"compare_key": KEY, "total_keys": J.height,
           "verdicts_all": {r["verdict"]: r["len"] for r in J.group_by("verdict").len().to_dicts()},
           "verdicts_excl_SCE": {r["verdict"]: r["len"] for r in nonsce.group_by("verdict").len().to_dicts()},
           "by_currency_excl_SCE": nonsce.group_by(["currency", "verdict"]).len().sort(["currency", "verdict"]).to_dicts()}
    J.filter(pl.col("verdict").is_in(["DIFF", "NEAR", "MULTI_CANDIDATE", "MULTI_CANDIDATE_OLD"])).with_columns(
        pl.col("old_vals").cast(pl.List(pl.String)).list.join("|"), pl.col("new_vals").cast(pl.List(pl.String)).list.join("|")
    ).write_csv(os.path.join(out, "old_new_mismatch_v2.csv"))
    json.dump(res, open(os.path.join(out, "old_new_compare_v2.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False)[:2500])
    print(summ)


if __name__ == "__main__":
    main()
