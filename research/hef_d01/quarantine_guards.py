"""격리 원장과 누출 방지 검증 (HEF-D01 G5-AUDIT-002 A07·A12).

입력  L1_DIR(values/*.parquet), L2_DIR(l2_core_wide·core_selected·scope_switches·values), OUT_DIR
출력  OUT_DIR/
  accounting_quarantine.csv   자산=부채+자본 중대 불일치 키 (원화: 차이 >100만원 이고 >0.1%, 비원화: 정확 일치 아님)
  magnitude_quarantine.csv    원천 금액 단위 이상(MAGNITUDE_SUSPECT) 값의 원천 위치 (금액 없음)
  scope_transition_ledger.csv 연결·별도 전환 기간 원장
  unit_scan_quarantine.csv    인접 기간 비교로 찾은 기준 미만 단위 오류 의심 보고서 (값은 고치지 않고 격리) — unit_scan.py
  unit_scan_review.csv        단위 오류인지 확정할 수 없는 급변 보고서 (격리하지 않음, 검토 대상)
  core_strict_flags.parquet   core_selected 전 행 + acct_quarantined · scope_mixed · unit_quarantined 열. strict 표본은 셋 다 False 인 행만.
  leak_antijoin.json          격리 키가 strict 표본에 하나도 없음을 anti-join 으로 센 결과
규칙
  - 연결·별도 전환이 기간 s 에 있으면 s 이상 s+1년 미만의 기간은 전년동기·직전4분기(TTM) 특성에 범위가 섞이므로 scope_mixed.
  - 단위 이상 값은 build_l2 가 L2 에 넣지 않는다. 여기서는 그 사실을 원천 위치(l1_refs) 대조로 증명한다.
"""
import glob
import json
import os
import sys

import polars as pl

import unit_scan

KRW_MATERIAL_ABS = 10**6
# 이 모듈이 만드는 원장 파일 전체. build_store.LEDGER_WIRING 이 이 목록을 빠짐없이 다뤄야 한다(test_ledger_wiring).
LEDGER_FILES = ("accounting_quarantine.csv", "core_strict_flags.parquet", "leak_antijoin.json", "magnitude_quarantine.csv",
                "magnitude_report_quarantine.csv", "scope_transition_ledger.csv", "unit_scan_quarantine.csv", "unit_scan_review.csv")
FLAGGED = "MAGNITUDE"


def accounting_keys(W: pl.DataFrame) -> pl.DataFrame:
    idx = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "currency"]
    b = W.drop_nulls(["assets__cur_balance", "liabilities__cur_balance", "equity__cur_balance"])
    gap = (b["assets__cur_balance"] - b["liabilities__cur_balance"] - b["equity__cur_balance"]).abs()
    b = b.with_columns(gap.alias("gap"))
    krw = (pl.col("currency") == "KRW") & (pl.col("gap") > KRW_MATERIAL_ABS) & (pl.col("gap") > pl.col("assets__cur_balance").abs() // 1000)
    non = (pl.col("currency") != "KRW") & (pl.col("gap") > 0)
    return (b.filter(krw | non)
            .with_columns(pl.when(pl.col("currency") == "KRW").then(pl.lit("KRW_MATERIAL")).otherwise(pl.lit("NONKRW_EXACT")).alias("kind"))
            .select(idx + ["gap", "kind"]))


def scope_windows(selected: pl.DataFrame, switches: pl.DataFrame) -> pl.DataFrame:
    """전환 기간 s 마다 s <= q < s+1년 인 같은 회사의 기간 q 를 scope_mixed 로 표시한다."""
    per = (selected.select("stock_code", "fy_end_month", "period_end", "report_type").unique()
           .with_columns(pl.col("period_end").str.to_date().alias("q")))
    sw = (switches.select("stock_code", "period_end").unique()
          .with_columns(pl.col("period_end").str.to_date().alias("s")).drop("period_end"))
    sw = sw.with_columns(pl.col("s").dt.offset_by("1y").alias("s_end"))
    j = per.join(sw, on="stock_code")
    j = j.filter((pl.col("q") >= pl.col("s")) & (pl.col("q") < pl.col("s_end")))
    return j.select("stock_code", "fy_end_month", "period_end", "report_type").unique().with_columns(pl.lit(True).alias("scope_mixed"))


def main():
    l1, l2, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    W = (pl.scan_parquet(os.path.join(l2, "l2_core_wide.parquet"))
         .select("stock_code", "scope", "fy_end_month", "period_end", "report_type", "currency",
                 "assets__cur_balance", "liabilities__cur_balance", "equity__cur_balance").collect())
    sel_idx = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "currency"]
    # core_selected 는 l1_refs 같은 긴 열이 있어 통째로 읽으면 메모리가 크다 → 키별 행 수만 센다 (열 선택)
    K = (pl.scan_parquet(os.path.join(l2, "core_selected.parquet")).group_by(sel_idx).agg(pl.len().alias("n_rows")).collect())
    SW = pl.read_parquet(os.path.join(l2, "scope_switches.parquet"))

    acct = accounting_keys(W)
    del W
    # 행 순서는 실행마다 달라질 수 있어(unique·group_by) 정렬해서 써야 같은 입력에서 같은 바이트가 나온다
    acct.sort(["stock_code", "period_end", "report_type", "scope", "currency"]).write_csv(os.path.join(out, "accounting_quarantine.csv"))
    acct_sel = K.select(sel_idx).join(acct.select(sel_idx), on=sel_idx, how="semi")

    ledger = SW.sort("stock_code", "period_end")
    ledger.write_csv(os.path.join(out, "scope_transition_ledger.csv"))
    pkey = ["stock_code", "fy_end_month", "period_end", "report_type"]
    mixed = scope_windows(K, SW)

    uq, ur = unit_scan.scan(os.path.join(l2, "core_long.parquet"))
    unit_scan.write(uq, os.path.join(out, "unit_scan_quarantine.csv"))
    unit_scan.write(ur, os.path.join(out, "unit_scan_review.csv"))
    ukey = ["stock_code", "scope", "currency", "period_end", "report_type"]
    UQ = pl.DataFrame({k: [r[k] for r in uq] for k in ukey},
                      schema={k: pl.String for k in ukey}).with_columns(pl.lit(True).alias("unit_quarantined"))
    flags = (K.join(acct.select(sel_idx).with_columns(pl.lit(True).alias("acct_quarantined")), on=sel_idx, how="left")
             .join(mixed, on=pkey, how="left")
             .join(UQ, on=ukey, how="left")
             .with_columns(pl.col("acct_quarantined").fill_null(False), pl.col("scope_mixed").fill_null(False), pl.col("unit_quarantined").fill_null(False)))
    flags.write_parquet(os.path.join(out, "core_strict_flags.parquet"))
    strict = flags.filter(~pl.col("acct_quarantined") & ~pl.col("scope_mixed") & ~pl.col("unit_quarantined"))
    S_rows = int(K["n_rows"].sum())
    strict_rows = int(strict["n_rows"].sum())
    removed_acct = int(flags.filter(pl.col("acct_quarantined"))["n_rows"].sum())
    removed_mixed = int(flags.filter(pl.col("scope_mixed"))["n_rows"].sum())
    removed_unit = int(flags.filter(pl.col("unit_quarantined"))["n_rows"].sum())

    # 단위 이상: L1 의 MAGNITUDE 행 위치와 L2 values 의 l1_refs 를 대조
    mag_rows = []
    for f in sorted(glob.glob(os.path.join(l1, "values", "*.parquet"))):
        d = (pl.scan_parquet(f).filter(pl.col("flags").str.contains(FLAGGED))
             .select(pl.concat_str([pl.col("src_sha256").str.slice(0, 16), pl.col("member"), pl.col("line_no").cast(pl.String),
                                    pl.col("col_index").cast(pl.String)], separator="|").alias("l1_ref"),
                     "stock_code", "corp_name", "scope", "period_end", "report_type", "statement", "item_code", "role").collect())
        if d.height:
            mag_rows.append(d)
    M = pl.concat(mag_rows) if mag_rows else pl.DataFrame(schema={"l1_ref": pl.String})
    M.write_csv(os.path.join(out, "magnitude_quarantine.csv"))
    refs = M["l1_ref"].to_list()
    present = 0
    for f in sorted(glob.glob(os.path.join(l2, "values", "*.parquet"))):
        present += pl.scan_parquet(f).filter(pl.col("l1_refs").is_in(refs)).select(pl.len()).collect().item()
    # 보고서 단위: 기준 초과 행이 있는 보고서(회사·기간·보고서종류)의 어떤 행도 L2 values·핵심표에 없어야 한다
    rep = M.select(["stock_code", "corp_name", "period_end", "report_type"]).filter(pl.col("stock_code").is_not_null()).unique() if M.height else pl.DataFrame(schema={"stock_code": pl.String, "corp_name": pl.String, "period_end": pl.String, "report_type": pl.String})
    rep.sort(["stock_code", "period_end", "report_type"]).write_csv(os.path.join(out, "magnitude_report_quarantine.csv"))
    rkey = ["stock_code", "period_end", "report_type"]
    rep_l2 = 0
    for f in sorted(glob.glob(os.path.join(l2, "values", "*.parquet"))):
        rep_l2 += pl.scan_parquet(f).select(rkey).join(rep.select(rkey).lazy(), on=rkey, how="semi").select(pl.len()).collect().item()
    rep_core = K.join(rep.select(rkey), on=rkey, how="semi").height
    CUR = ["cur_balance", "cur_cum", "cur_3m"]  # L2 가 읽는 역할. 나머지(전기 등)는 L2 에 들어오지 않는다.
    Mc = M.filter(pl.col("role").is_in(CUR)) if M.height else M

    chk = {
        "accounting_quarantine_keys_all_scope": acct.height,
        "accounting_quarantine_keys_selected_scope": acct_sel.height,
        "accounting_quarantine_selected_by_kind": {r["kind"]: r["len"] for r in acct_sel.join(acct.select(sel_idx + ["kind"]), on=sel_idx).group_by("kind").len().iter_rows(named=True)},
        "accounting_quarantine_by_kind": {r["kind"]: r["len"] for r in acct.group_by("kind").len().iter_rows(named=True)},
        "scope_transition_periods": ledger.height,
        "scope_transition_firms": ledger["stock_code"].n_unique(),
        "scope_mixed_period_keys": mixed.height,
        "core_selected_rows": S_rows,
        "core_selected_keys": K.height,
        "strict_rows": strict_rows,
        "strict_rows_removed_acct": removed_acct,
        "strict_rows_removed_scope_mixed": removed_mixed,
        "unit_scan_quarantine_reports": len(uq),
        "unit_scan_review_reports": len(ur),
        "strict_rows_removed_unit_scan": removed_unit,
        "strict_unit_scan_antijoin_leak": strict.join(UQ, on=ukey, how="semi").height,
        "strict_acct_antijoin_leak": strict.join(acct.select(sel_idx), on=sel_idx, how="semi").height,
        "strict_scope_mixed_antijoin_leak": strict.join(mixed, on=pkey, how="semi").height,
        "magnitude_values_all_roles": M.height,
        "magnitude_firms_all_roles": M["stock_code"].n_unique() if M.height else 0,
        "magnitude_values_cur_roles": Mc.height,
        "magnitude_firms_cur_roles": Mc["stock_code"].n_unique() if Mc.height else 0,
        "magnitude_values_present_in_l2": present,
        "magnitude_reports": rep.height,
        "magnitude_report_rows_present_in_l2_values": rep_l2,
        "magnitude_report_keys_present_in_core_selected": rep_core,
    }
    json.dump(chk, open(os.path.join(out, "leak_antijoin.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(chk, ensure_ascii=False))


if __name__ == "__main__":
    main()
