"""HEF-D01 L2 표준화 (bulk_latest, 비-PIT).

L1 values 에서 당기값(cur_balance·cur_cum·cur_3m)만 골라
키 (stock_code, scope, fy_end_month, period_end, report_type, statement, item_code, role) 당 값 하나로 만든다.
- 같은 키의 값이 여러 멤버(예: 손익계산서·포괄손익계산서)에 있고 모두 같으면 하나로, 다르면 L2_CONFLICT 로 격리.
- MAGNITUDE_SUSPECT 값은 L2 에서 제외(격리).
- 비교 열(전기·전전기)은 L2 에 넣지 않는다 (비교값은 별도 등급 C).
- source='bulk_latest', pit_eligible=False 고정. file_generated 는 원천파일 판 정보일 뿐 공개 시점이 아니다.
출력: L2_DIR/l2_values.parquet, l2_conflicts.parquet, l2_core_wide.parquet
사용: python build_l2.py L1_DIR L2_DIR
"""
import os
import sys

import polars as pl

L2_VERSION = "hef-d01-l2-0.1.2"
VALID_CODE = r"^[0-9A-Z]{6}$"  # 종목코드 형식. 'null'·빈칸은 식별 불가 → 격리 (이름만으로 연결하지 않음)
KEY = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "statement", "item_code", "role"]

# 핵심 계정 (표준 ID만. 회사 자체 계정 매핑은 후속). M1_FIELD_MAPPING §2 와 같은 ID.
CORE = {
    "revenue": ("PL", "ifrs-full_Revenue"),
    "cogs": ("PL", "ifrs-full_CostOfSales"),
    "gross_profit": ("PL", "ifrs-full_GrossProfit"),
    "sga": ("PL", "dart_TotalSellingGeneralAdministrativeExpenses"),
    "op_income": ("PL", "dart_OperatingIncomeLoss"),
    "pretax_income": ("PL", "ifrs-full_ProfitLossBeforeTax"),
    "net_income": ("PL", "ifrs-full_ProfitLoss"),
    "ni_parent": ("PL", "ifrs-full_ProfitLossAttributableToOwnersOfParent"),
    "assets": ("BS", "ifrs-full_Assets"),
    "liabilities": ("BS", "ifrs-full_Liabilities"),
    "equity": ("BS", "ifrs-full_Equity"),
    "equity_parent": ("BS", "ifrs-full_EquityAttributableToOwnersOfParent"),
    "cash": ("BS", "ifrs-full_CashAndCashEquivalents"),
    "current_assets": ("BS", "ifrs-full_CurrentAssets"),
    "current_liabilities": ("BS", "ifrs-full_CurrentLiabilities"),
    "receivables": ("BS", "ifrs-full_TradeAndOtherCurrentReceivables"),
    "inventories": ("BS", "ifrs-full_Inventories"),
    "ppe": ("BS", "ifrs-full_PropertyPlantAndEquipment"),
    "intangibles": ("BS", "ifrs-full_IntangibleAssetsOtherThanGoodwill"),
    "cfo": ("CF", "ifrs-full_CashFlowsFromUsedInOperatingActivities"),
    "cfi": ("CF", "ifrs-full_CashFlowsFromUsedInInvestingActivities"),
    "cff": ("CF", "ifrs-full_CashFlowsFromUsedInFinancingActivities"),
    "capex_ppe": ("CF", "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
    "capex_intangible": ("CF", "ifrs-full_PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"),
}


def main():
    l1, l2 = sys.argv[1], sys.argv[2]
    for sub in ("values", "conflicts", "identity_unresolved"):
        os.makedirs(os.path.join(l2, sub), exist_ok=True)
    files = sorted(f for f in os.listdir(os.path.join(l1, "values")) if f.endswith(".parquet"))
    n_ok = n_conf = excluded = n_unres = 0
    for f in files:  # 같은 키는 한 원천파일 안에서만 생긴다 → 파일 단위로 처리해 바로 저장
        V = (pl.scan_parquet(os.path.join(l1, "values", f))
             .filter(pl.col("role").is_in(["cur_balance", "cur_cum", "cur_3m"])))
        excluded += V.filter(pl.col("flags").str.contains("MAGNITUDE")).select(pl.len()).collect().item()
        unres = V.filter(~pl.col("stock_code").str.contains(VALID_CODE)).collect()
        if unres.height:
            unres.write_parquet(os.path.join(l2, "identity_unresolved", f))
            n_unres += unres.height
        V = V.filter(pl.col("stock_code").str.contains(VALID_CODE))
        g = (V.filter(~pl.col("flags").str.contains("MAGNITUDE")).group_by(KEY).agg(
            pl.col("value_int").n_unique().alias("n_vals"),
            pl.col("value_int").min().alias("value_int"),
            pl.col("value_int").max().alias("value_max"),
            pl.col("currency").n_unique().alias("n_cur"),
            pl.col("currency").first(),
            pl.col("corp_name").first(), pl.col("market").first(), pl.col("ind_code").first(),
            pl.col("industry_variant").unique().sort().str.join("|").alias("industry_variant"),
            pl.col("file_year").first(), pl.col("file_q").first(), pl.col("file_generated").first(),
            pl.col("src_sha256").first(),
            pl.col("flags").unique().sort().str.join("|").alias("flags"),
            pl.len().alias("n_sources")).collect())
        # 2018년 이전 택소노미는 'ifrs_' 접두어 → 표준 ID 'ifrs-full_' 로 별칭 (원래 item_code 는 보존)
        g = g.with_columns(pl.col("item_code").str.replace(r"^ifrs_", "ifrs-full_").alias("item_std"))
        bad = (pl.col("n_vals") > 1) | (pl.col("n_cur") > 1)
        ok = g.filter(~bad).drop(["value_max", "n_vals", "n_cur"]).with_columns(
            pl.lit("bulk_latest").alias("source"), pl.lit(False).alias("pit_eligible"), pl.lit(L2_VERSION).alias("l2_version"))
        ok.write_parquet(os.path.join(l2, "values", f))
        conf = g.filter(bad)
        if conf.height:
            conf.write_parquet(os.path.join(l2, "conflicts", f))
        n_ok += ok.height
        n_conf += conf.height
    L = pl.scan_parquet(os.path.join(l2, "values", "*.parquet"))
    dup = L.group_by(KEY).len().filter(pl.col("len") > 1).select(pl.len()).collect().item()
    if dup:
        raise RuntimeError(f"same L2 key from more than one source file: {dup}")
    k_std = [c for c in KEY if c != "item_code"] + ["item_std"]
    alias_clash = L.group_by(k_std).agg(pl.col("value_int").n_unique().alias("n")).filter(pl.col("n") > 1).select(pl.len()).collect().item()
    if alias_clash:
        print("WARN alias clash (ifrs_ vs ifrs-full_ different values):", alias_clash)
    rows = []
    for name, (st, item) in CORE.items():
        rows.append(L.filter((pl.col("statement") == st) & (pl.col("item_std") == item))
                    .with_columns(pl.lit(name).alias("metric")))
    core = (pl.concat(rows).unique(["stock_code", "scope", "period_end", "report_type", "metric", "role"], keep="first").select(["stock_code", "corp_name", "market", "scope", "fy_end_month", "period_end",
                                    "report_type", "file_year", "file_q", "metric", "role", "value_int", "currency"])
            .collect())
    core = core.with_columns(pl.concat_str([pl.col("metric"), pl.col("role")], separator="__").alias("mr"))
    wide = core.pivot(on="mr", index=["stock_code", "corp_name", "market", "scope", "fy_end_month", "period_end",
                                      "report_type", "file_year", "file_q", "currency"], values="value_int",
                      aggregate_function="first")
    wide.write_parquet(os.path.join(l2, "l2_core_wide.parquet"))
    print({"l2_values": n_ok, "l2_conflicts": n_conf, "magnitude_excluded": excluded, "identity_unresolved": n_unres, "core_wide_rows": wide.height})


if __name__ == "__main__":
    main()
