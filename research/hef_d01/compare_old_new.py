"""제6조 기존(fshist) ↔ 신규(L2 bulk_latest) 대조 — 전 기간, 12월 결산, 기존 561개사.

값 대응: fshist std 배열 0번(thstrm) ↔ L2 역할
  BS → cur_balance, CF → cur_cum, IS/CIS 1~3분기 → cur_3m, IS/CIS 사업보고서 → cur_cum
계정 키는 양쪽 모두 item_std(ifrs_ → ifrs-full_ 별칭) 로 맞춘다. 연결/별도는 fshist 가 고른 범위와 같은 범위만 비교.
사용: python compare_old_new.py L2_DIR M1_DIR OUT_DIR
"""
import gzip
import json
import os
import sys

import polars as pl

L2, M1, OUT = sys.argv[1:4]
Q = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}


def main():
    ci = json.load(open(os.path.join(M1, "company_info.json"), encoding="utf-8"))
    recs, slots = [], []
    for slug, c in ci.items():
        if c.get("acc_mt") != "12":
            continue
        p = os.path.join(M1, "fshist", f"{slug}.json.gz")
        if not os.path.exists(p):
            continue
        for k, v in json.load(gzip.open(p)).items():
            y, rc = k.split("_")
            filled = isinstance(v, dict) and "std" in v
            slots.append({"stock_code": c["stock_code"], "y": int(y), "q": Q[rc], "fs_filled": filled,
                          "fs_scope": v.get("fs") if filled else None})
            if not filled:
                continue
            for key, arr in v["std"].items():
                sj, item = key.split("|", 1)
                role = "cur_balance" if sj == "BS" else "cur_cum" if sj == "CF" else ("cur_3m" if Q[rc] < 4 else "cur_cum")
                recs.append({"stock_code": c["stock_code"], "y": int(y), "q": Q[rc], "scope": v["fs"], "sj": sj,
                             "item_std": item.replace("ifrs_", "ifrs-full_", 1) if item.startswith("ifrs_") else item,
                             "role": role, "old": arr[0]})
    F = pl.DataFrame(recs, schema_overrides={"old": pl.Int64}, infer_schema_length=None).unique(
        ["stock_code", "y", "q", "scope", "item_std", "role", "old"])
    S = pl.DataFrame(slots)
    codes = S["stock_code"].unique().to_list()
    N = (pl.scan_parquet(os.path.join(L2, "values", "*.parquet"))
         .filter(pl.col("stock_code").is_in(codes) & (pl.col("fy_end_month") == "12"))
         .select([pl.col("file_year").alias("y"), pl.col("file_q").alias("q"), "stock_code", "scope", "statement",
                  "item_std", "role", pl.col("value_int").alias("new")])
         .group_by(["stock_code", "y", "q", "scope", "item_std", "role"])
         .agg(pl.col("new").unique().alias("new_vals"), pl.col("statement").first())
         .collect(engine="streaming"))
    # 기존이 고른 범위와 같은 범위만 (기존 범위가 없는 기간은 신규 쪽 전체)
    scope_pick = S.filter(pl.col("fs_filled")).select(["stock_code", "y", "q", "fs_scope"])
    J = F.join(N, on=["stock_code", "y", "q", "scope", "item_std", "role"], how="full", coalesce=True)
    J = J.join(scope_pick, on=["stock_code", "y", "q"], how="left")
    J = J.filter(pl.col("fs_scope").is_null() | (pl.col("scope") == pl.col("fs_scope")))
    J = J.with_columns(
        pl.when(pl.col("old").is_null() & pl.col("new_vals").is_null()).then(pl.lit("NONE"))
        .when(pl.col("new_vals").is_null()).then(pl.lit("ONLY_OLD"))
        .when(pl.col("old").is_null() & pl.col("fs_scope").is_null()).then(pl.lit("ONLY_NEW_PERIOD_MISSING_IN_OLD"))
        .when(pl.col("old").is_null()).then(pl.lit("ONLY_NEW_ITEM"))
        .when(pl.col("new_vals").list.contains(pl.col("old"))).then(pl.lit("EXACT"))
        .when(((pl.col("new_vals").list.first() - pl.col("old")).abs() <= pl.max_horizontal(
            pl.lit(10**6), pl.col("old").abs() // 10**6))).then(pl.lit("NEAR"))
        .otherwise(pl.lit("DIFF")).alias("verdict"))
    J = J.with_columns(pl.coalesce(pl.col("sj"), pl.col("statement")).alias("stmt"))
    summ = J.group_by(["stmt", "verdict"]).len().sort(["stmt", "verdict"])
    summ.write_csv(os.path.join(OUT, "old_new_compare.csv"))
    both = J.filter(pl.col("verdict").is_in(["EXACT", "NEAR", "DIFF"]))
    common_fp = both.select(["stock_code", "y", "q"]).unique().height
    common_items = both.select("item_std").unique().height
    # 기존 결측 보완: fshist 에 기간 자체가 비었는데(slot none) 신규에 매출·영업이익이 있는 기업·기간
    gap = S.filter(~pl.col("fs_filled")).select(["stock_code", "y", "q"])
    core_new = (N.filter(pl.col("item_std").is_in(["ifrs-full_Revenue", "dart_OperatingIncomeLoss"]))
                .select(["stock_code", "y", "q"]).unique())
    fill = gap.join(core_new, on=["stock_code", "y", "q"], how="inner")
    out = {"firms_compared": S["stock_code"].n_unique(), "common_firm_periods": common_fp, "common_items": common_items,
           "verdicts": {r["verdict"]: r["len"] for r in J.group_by("verdict").len().to_dicts()},
           "old_empty_slots": gap.height, "old_empty_slots_filled_by_new_core": fill.height,
           "fill_by_year": fill.group_by("y").len().sort("y").to_dicts()}
    diff = J.filter(pl.col("verdict") == "DIFF")
    diff.select(["stock_code", "y", "q", "scope", "stmt", "item_std", "role", "old",
                 pl.col("new_vals").cast(pl.List(pl.String)).list.join("|")]).write_csv(os.path.join(OUT, "old_new_diff_rows.csv"))
    out["diff_by_stmt_year"] = diff.group_by(["stmt", "y"]).len().sort(["stmt", "y"]).to_dicts()
    json.dump(out, open(os.path.join(OUT, "old_new_compare.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False)[:3000])
    print(summ)


if __name__ == "__main__":
    main()
