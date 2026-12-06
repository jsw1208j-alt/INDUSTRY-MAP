"""지주회사 분리 목록 (HEF-D01 G5-A, CEO 지시: 지주사는 일반 기업 표본과 분리).

판정 근거 두 가지를 모두 남기고 하나라도 해당하면 HOLDING 으로 분리한다. 이름이나 추측으로는 판정하지 않는다.
  E1  원천 업종 코드 715 ('회사본부, 지주회사 및 경영컨설팅 서비스업') 가 한 번이라도 붙은 적이 있다.
  E2  손익계산서 매출 표준 태그 행의 계정명에 지분법이 들어 있다 (build_l2.EQUITY_METHOD_LABEL 과 같은 규칙).
금액은 출력하지 않는다. 종목·근거·기간 범위·행 수만 기록한다.
사용: python holding_split.py L1_DIR OUT_CSV
"""
import glob
import json
import os
import sys
from datetime import date, timedelta

import polars as pl

from build_l2 import EQUITY_METHOD_LABEL, REVENUE_TAGS, VALID_CODE

HOLDING_IND_CODE = "715"
KNOWN_LAG_DAYS = 120  # 근거가 처음 나온 회계기간의 공시 마감(사업보고서 90일)을 넘긴 보수적 여유. 이 날짜 전의 as-of 조회에는 지주사로 알려지지 않았다고 본다.


def known_from(period_end: str) -> str:
    y, m, d = (int(x) for x in period_end[:10].split("-"))
    return (date(y, m, d) + timedelta(days=KNOWN_LAG_DAYS)).isoformat()


def scan_file(path):
    V = pl.scan_parquet(path).filter(pl.col("stock_code").str.contains(VALID_CODE))
    e1 = (V.filter(pl.col("ind_code") == HOLDING_IND_CODE)
          .group_by("stock_code").agg(pl.col("corp_name").first(), pl.col("period_end").min().alias("e1_from"),
                                      pl.col("period_end").max().alias("e1_to")))
    e2 = (V.filter((pl.col("statement") == "PL") & pl.col("item_code").is_in(REVENUE_TAGS)
                   & pl.col("item_name").str.contains(EQUITY_METHOD_LABEL))
          .group_by("stock_code").agg(pl.col("corp_name").first(), pl.col("period_end").min().alias("e2_from"),
                                      pl.col("period_end").max().alias("e2_to"), pl.len().alias("e2_rows")))
    return e1.collect(), e2.collect()


def build(l1_values_glob):
    a, b = [], []
    for f in sorted(glob.glob(l1_values_glob)):
        e1, e2 = scan_file(f)
        a.append(e1)
        b.append(e2)
    E1 = (pl.concat(a).group_by("stock_code").agg(pl.col("corp_name").first(), pl.col("e1_from").min(), pl.col("e1_to").max())
          if a else pl.DataFrame(schema={"stock_code": pl.String, "corp_name": pl.String, "e1_from": pl.String, "e1_to": pl.String}))
    E2 = (pl.concat(b).group_by("stock_code").agg(pl.col("corp_name").first(), pl.col("e2_from").min(), pl.col("e2_to").max(),
                                                  pl.col("e2_rows").sum())
          if b else pl.DataFrame(schema={"stock_code": pl.String, "corp_name": pl.String, "e2_from": pl.String,
                                         "e2_to": pl.String, "e2_rows": pl.UInt32}))
    out = E1.join(E2.drop("corp_name"), on="stock_code", how="full", coalesce=True)
    names = pl.concat([E1.select("stock_code", "corp_name"), E2.select("stock_code", "corp_name")]).unique("stock_code")
    out = out.drop("corp_name").join(names, on="stock_code", how="left")
    out = out.with_columns(
        pl.col("e1_from").is_not_null().alias("e1_ind715"),
        pl.col("e2_from").is_not_null().alias("e2_revenue_equity_method"),
        pl.lit("HOLDING").alias("entity_class"),
        pl.min_horizontal("e1_from", "e2_from").alias("holding_from_period"))
    return out.with_columns(
        pl.col("holding_from_period").map_elements(known_from, return_dtype=pl.String).alias("holding_known_from")
    ).sort("stock_code")


def main():
    l1, out = sys.argv[1], sys.argv[2]
    df = build(os.path.join(l1, "values", "*.parquet"))
    df.write_csv(out)
    print(json.dumps({"holding_firms": df.height, "e1_only": df.filter(pl.col("e1_ind715") & ~pl.col("e2_revenue_equity_method")).height,
                      "e2_only": df.filter(~pl.col("e1_ind715") & pl.col("e2_revenue_equity_method")).height,
                      "both": df.filter(pl.col("e1_ind715") & pl.col("e2_revenue_equity_method")).height}, ensure_ascii=False))


if __name__ == "__main__":
    main()
