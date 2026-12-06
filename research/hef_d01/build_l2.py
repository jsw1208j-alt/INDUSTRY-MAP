"""HEF-D01 L2 표준화 v0.2 (bulk_latest, 비-PIT).

L1 values 에서 당기값(cur_balance·cur_cum·cur_3m)만 골라
키 (stock_code, scope, fy_end_month, period_end, report_type, statement, item_code, role) 당 값 하나로 만든다.

중복 처리 규칙 (감사 3.2)
- 같은 키의 값이 모두 같으면 하나로 합치고, 근거 줄을 l1_refs 에 모두 남긴다.
- 값이 다르면 conflicts 로 격리 (자동 선택 없음).
- 핵심 계정 표(core): 같은 (기업, 범위, 기간, 지표, 역할)에 표준 ID 별칭(ifrs_ / ifrs-full_)이 둘 다 있으면
  값이 같을 때만 합치고 다르면 core_conflicts 로 격리. 'first' 선택 없음.
- 연결 우선 규칙은 select_scope() 한 곳에서만 적용하고, 선택 범위·근거를 기록한다.
- 같은 기업 시계열에서 선택 범위가 바뀐 기간은 scope_switches 로 따로 기록한다 (비교 가능성 검토 대상).

추적성 (감사 3.3)
- l1_refs: '원천sha256 앞16|멤버|줄|열' 목록 → L1 values·rows 로 원본까지 역추적
- item_code(원래) / item_std(표준), parser_version, l2_version, value_version, rcept_no='UNCONFIRMED',
  pit_eligible=False, use_restriction='BULK_LATEST_NON_PIT'

출력: L2_DIR/values/*.parquet, conflicts/, identity_unresolved/, core_long.parquet, core_conflicts.parquet,
      core_selected.parquet(연결 우선 적용 결과), scope_switches.parquet, l2_core_wide.parquet,
      revenue_composite/*.parquet (격리 원천 행; L2 values 및 핵심 표에서 제외)
사용: python build_l2.py L1_DIR L2_DIR
"""
import os
import sys

import polars as pl

L2_VERSION = "hef-d01-l2-0.2.1"
# Revenue tag alone is not proof of pure revenue. Keep source rows for review.
REVENUE_TAGS = ["ifrs-full_Revenue", "ifrs_Revenue"]
EQUITY_METHOD_LABEL = r"(?i)지\s*분\s*법|equity[\s_-]*method|share\s+of\s+(?:the\s+)?(?:profit|loss|earnings|results)"
REVENUE_QUARANTINE_REASON = "REVENUE_EQUITY_METHOD_COMPOSITE"
VALID_CODE = r"^[0-9A-Z]{6}$"  # 종목코드 형식. 'null'·빈칸은 식별 불가 → 격리 (이름만으로 연결하지 않음)
KEY = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "statement", "item_code", "role"]
PERIOD = ["stock_code", "fy_end_month", "period_end", "report_type"]

# 핵심 계정 (표준 ID). M1_FIELD_MAPPING §2 와 같은 ID.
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


def composite_revenue_expr() -> pl.Expr:
    """Conservative guard for explicitly equity-method-labelled revenue facts."""
    return (
        (pl.col("statement") == "PL")
        & pl.col("item_code").is_in(REVENUE_TAGS)
        & pl.col("item_name").str.contains(EQUITY_METHOD_LABEL)
    ).fill_null(False)


def partition_composite_revenue(V: pl.LazyFrame):
    """Run before grouping: L1 labels and complete source coordinates survive."""
    mask = composite_revenue_expr()
    quarantine = V.filter(mask).with_columns(
        pl.lit(REVENUE_QUARANTINE_REASON).alias("quarantine_reason"),
        pl.lit(L2_VERSION).alias("quarantine_version"),
    )
    return V.filter(~mask), quarantine


def l2_file(V: pl.LazyFrame) -> pl.DataFrame:
    V = V.with_columns(pl.concat_str([pl.col("src_sha256").str.slice(0, 16), pl.col("member"),
                                      pl.col("line_no").cast(pl.String), pl.col("col_index").cast(pl.String)],
                                     separator="|").alias("l1_ref"))
    return (V.group_by(KEY).agg(
        pl.col("value_int").n_unique().alias("n_vals"),
        pl.col("value_int").min().alias("value_int"),
        pl.col("value_int").max().alias("value_max"),
        pl.col("currency").n_unique().alias("n_cur"),
        pl.col("currency").min().alias("currency"),
        pl.col("corp_name").unique().sort().str.join("|").alias("corp_name"),
        pl.col("market").unique().sort().str.join("|").alias("market"),
        pl.col("ind_code").unique().sort().str.join("|").alias("ind_code"),
        pl.col("industry_variant").unique().sort().str.join("|").alias("industry_variant"),
        pl.col("file_year").min(), pl.col("file_q").min(), pl.col("file_generated").min(),
        pl.col("src_sha256").min(), pl.col("parser_version").min(),
        pl.col("flags").unique().sort().str.join("|").alias("flags"),
        pl.col("l1_ref").sort().str.join(";").alias("l1_refs"),
        pl.len().alias("n_sources")).collect())


def select_scope(core: pl.DataFrame) -> pl.DataFrame:
    """연구 규칙: 기업·기간마다 연결(CFS) 핵심값이 하나라도 있으면 연결, 없으면 별도(OFS). 범위를 섞지 않는다."""
    avail = core.group_by(PERIOD).agg((pl.col("scope") == "CFS").any().alias("has_cfs"))
    sel = avail.with_columns(
        pl.when(pl.col("has_cfs")).then(pl.lit("CFS")).otherwise(pl.lit("OFS")).alias("scope_selected"),
        pl.when(pl.col("has_cfs")).then(pl.lit("RULE_CFS_FIRST:CFS_AVAILABLE"))
        .otherwise(pl.lit("RULE_CFS_FIRST:NO_CFS_USE_OFS")).alias("scope_reason"))
    return core.join(sel, on=PERIOD).filter(pl.col("scope") == pl.col("scope_selected")).drop("has_cfs")


def scope_switches(selected: pl.DataFrame) -> pl.DataFrame:
    p = (selected.select(PERIOD + ["scope_selected"]).unique().sort(["stock_code", "period_end", "report_type"])
         .with_columns(pl.col("scope_selected").shift(1).over("stock_code").alias("prev_scope")))
    return p.filter(pl.col("prev_scope").is_not_null() & (pl.col("prev_scope") != pl.col("scope_selected")))


def suspect_report_keys(l1: str) -> pl.DataFrame:
    """MAGNITUDE_SUSPECT 행이 하나라도 있는 보고서 (회사·기간·보고서종류). 단위 오류는 보고서 전체에 걸리므로
    기준(2,000조원)을 넘지 않은 같은 보고서의 나머지 행도 100만 배 부풀려져 있다 (G5A2 단위 이상 13개사 검토)."""
    parts = []
    for f in sorted(os.listdir(os.path.join(l1, "values"))):
        if f.endswith(".parquet"):
            parts.append(pl.scan_parquet(os.path.join(l1, "values", f))
                         .filter(pl.col("flags").str.contains("MAGNITUDE"))
                         .select(["stock_code", "period_end", "report_type"]).unique().collect())
    if not parts:
        return pl.DataFrame(schema={"stock_code": pl.String, "period_end": pl.String, "report_type": pl.String})
    return pl.concat(parts).unique()


def mem(tag):
    import resource
    print(tag, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "MB", flush=True)


def main():
    l1, l2 = sys.argv[1], sys.argv[2]
    for sub in ("values", "conflicts", "identity_unresolved", "revenue_composite", "magnitude_report"):
        os.makedirs(os.path.join(l2, sub), exist_ok=True)
    files = sorted(f for f in os.listdir(os.path.join(l1, "values")) if f.endswith(".parquet"))
    n_ok = n_conf = excluded = n_unres = n_composite = n_mag_report = 0
    suspects = suspect_report_keys(l1).lazy()
    for f in files:  # 같은 키는 한 원천파일 안에서만 생긴다 → 파일 단위로 처리해 바로 저장
        V = (pl.scan_parquet(os.path.join(l1, "values", f))
             .filter(pl.col("role").is_in(["cur_balance", "cur_cum", "cur_3m"])))
        excluded += V.filter(pl.col("flags").str.contains("MAGNITUDE")).select(pl.len()).collect().item()
        unres = V.filter(~pl.col("stock_code").str.contains(VALID_CODE)).collect()
        if unres.height:
            unres.write_parquet(os.path.join(l2, "identity_unresolved", f))
            n_unres += unres.height
        V = V.filter(pl.col("stock_code").str.contains(VALID_CODE) & ~pl.col("flags").str.contains("MAGNITUDE"))
        # 기준 초과 행이 있는 보고서의 나머지 행도 격리 (증거는 magnitude_report 에 남긴다; 빈 파티션도 쓴다)
        mag_rep = V.join(suspects, on=["stock_code", "period_end", "report_type"], how="semi").with_columns(
            pl.lit("MAGNITUDE_REPORT_UNIT_SUSPECT").alias("quarantine_reason"), pl.lit(L2_VERSION).alias("quarantine_version")).collect()
        mag_rep.write_parquet(os.path.join(l2, "magnitude_report", f))
        n_mag_report += mag_rep.height
        del mag_rep
        V = V.join(suspects, on=["stock_code", "period_end", "report_type"], how="anti")
        V, composite = partition_composite_revenue(V)
        quarantined = composite.collect()
        # Write empty partitions too, so re-running a file cannot leave stale evidence.
        quarantined.write_parquet(os.path.join(l2, "revenue_composite", f))
        n_composite += quarantined.height
        del quarantined
        g = l2_file(V)
        g = g.with_columns(pl.col("item_code").str.replace(r"^ifrs_", "ifrs-full_").alias("item_std"))
        bad = (pl.col("n_vals") > 1) | (pl.col("n_cur") > 1)
        ok = g.filter(~bad).drop(["value_max", "n_vals", "n_cur"]).with_columns(
            pl.lit("bulk_latest").alias("source"),
            (pl.lit("bulk_latest@") + pl.col("file_generated")).alias("value_version"),
            pl.lit("UNCONFIRMED").alias("rcept_no"),
            pl.lit(False).alias("pit_eligible"),
            pl.lit("BULK_LATEST_NON_PIT").alias("use_restriction"),
            pl.lit(L2_VERSION).alias("l2_version"))
        ok.write_parquet(os.path.join(l2, "values", f))
        conf = g.filter(bad)
        if conf.height:
            conf.write_parquet(os.path.join(l2, "conflicts", f))
        n_ok += ok.height
        n_conf += conf.height
    mem("per-file done")
    L = pl.scan_parquet(os.path.join(l2, "values", "*.parquet"))
    # 키 유일성: 64비트 해시 기준 (메모리 절약). 해시 수 < 행 수면 실제 중복 또는 충돌 → 오류로 멈춤
    hs = L.select(pl.struct(KEY).hash().alias("h")).collect(engine="streaming")["h"]
    dup = hs.len() - hs.n_unique()
    del hs
    mem("dup check")
    if dup:
        raise RuntimeError(f"same L2 key from more than one source file: {dup}")
    cmap = pl.DataFrame({"metric": list(CORE), "statement": [v[0] for v in CORE.values()],
                         "item_std": [v[1] for v in CORE.values()]}).lazy()
    need = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "statement", "item_std", "item_code",
            "role", "value_int", "l1_refs", "corp_name", "market", "currency", "file_year", "file_q",
            "value_version", "src_sha256"]
    raw = (L.select(need).filter(pl.col("item_std").is_in([v[1] for v in CORE.values()]))
           .join(cmap, on=["statement", "item_std"], how="inner").collect(engine="streaming"))
    mem("raw core " + str(raw.height))
    ck = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "metric", "role"]
    # 대부분 키에 값이 하나 → 단일 행은 그대로, 여러 행인 키만 묶는다 (메모리 절약)
    raw = raw.with_columns(pl.len().over(ck).alias("_n"))
    single = raw.filter(pl.col("_n") == 1).drop("_n").with_columns(
        pl.lit(1, dtype=pl.UInt32).alias("n_vals"), pl.col("item_code").alias("item_codes"))
    multi = raw.filter(pl.col("_n") > 1).drop("_n")
    del raw
    multi = multi.group_by(ck).agg(
        pl.col("value_int").n_unique().alias("n_vals"), pl.col("value_int").min().alias("value_int"),
        pl.col("item_code").unique().sort().str.join("|").alias("item_codes"),
        pl.col("l1_refs").sort().str.join(";").alias("l1_refs"),
        pl.col("corp_name").min(), pl.col("market").min(), pl.col("currency").min(),
        pl.col("file_year").min(), pl.col("file_q").min(), pl.col("value_version").min(),
        pl.col("src_sha256").min())
    cols = ck + ["n_vals", "value_int", "item_codes", "l1_refs", "corp_name", "market", "currency", "file_year",
                 "file_q", "value_version", "src_sha256"]
    core = pl.concat([single.select(cols), multi.select(cols)], how="vertical_relaxed")
    del single, multi
    core_conf = core.filter(pl.col("n_vals") > 1)
    core = core.filter(pl.col("n_vals") == 1).drop("n_vals").with_columns(
        pl.lit(L2_VERSION).alias("l2_version"), pl.lit(False).alias("pit_eligible"),
        pl.lit("BULK_LATEST_NON_PIT").alias("use_restriction"))
    core.write_parquet(os.path.join(l2, "core_long.parquet"))
    core_conf.write_parquet(os.path.join(l2, "core_conflicts.parquet"))
    selected = select_scope(core)
    selected.write_parquet(os.path.join(l2, "core_selected.parquet"))
    sw = scope_switches(selected)
    sw.write_parquet(os.path.join(l2, "scope_switches.parquet"))
    idx = ["stock_code", "scope", "fy_end_month", "period_end", "report_type"]
    meta = core.group_by(idx).agg(pl.col("corp_name").min(), pl.col("market").min(), pl.col("currency").min(),
                                  pl.col("file_year").min(), pl.col("file_q").min())
    wide = (core.with_columns(pl.concat_str([pl.col("metric"), pl.col("role")], separator="__").alias("mr"))
            .pivot(on="mr", index=idx, values="value_int"))  # 키가 유일 → 집계 함수 없음 (중복이면 오류)
    wide = wide.join(meta, on=idx)
    wide.write_parquet(os.path.join(l2, "l2_core_wide.parquet"))
    print({"l2_values": n_ok, "l2_conflicts": n_conf, "magnitude_excluded": excluded, "identity_unresolved": n_unres,
           "revenue_composite_quarantined": n_composite, "magnitude_report_quarantined": n_mag_report,
           "core_long": core.height, "core_conflicts": core_conf.height, "core_selected": selected.height,
           "scope_switches": sw.height, "core_wide_rows": wide.height})


if __name__ == "__main__":
    main()
