"""HEF-D01 Gate 2 검증 재현 스크립트 (감사 결함 D01-F07).

입력: L1 values Parquet(OUT_DIR/values), research/m1-data 의 research/m1/out (M1_DIR)
출력: OUT_DIR/verify/*.csv 와 summary.json
  - fshist_recon.csv       : 기존 fshist 와 일괄다운로드 당기값 대조 (12월 결산)
  - restore_case_check.csv : 원본 XBRL≠정정본 사례에서 일괄다운로드가 어느 쪽과 같은지
  - accounting.csv         : 회계식 검사 (자산=부채+자본, 매출총이익, 3Q 3개월=누적차)
  - universe.csv           : 기간별 기업 수·기존 561 포함 수·비12월 결산 수
사용: python verify_g2.py OUT_DIR M1_DIR
"""
import calendar
import gzip
import json
import os
import sys

import polars as pl

REPORT_CODE = {1: "11013", 2: "11012", 3: "11014", 4: "11011"}


def load_values(out_dir):
    return pl.scan_parquet(os.path.join(out_dir, "values", "*.parquet")).filter(~pl.col("flags").str.contains("MAGNITUDE"))


def fshist_recon(V, m1, periods):
    ci = json.load(open(os.path.join(m1, "company_info.json"), encoding="utf-8"))
    recs = []
    for slug, c in ci.items():
        p = os.path.join(m1, "fshist", f"{slug}.json.gz")
        if not os.path.exists(p):
            continue
        d = json.load(gzip.open(p))
        for y, q in periods:
            v = d.get(f"{y}_{REPORT_CODE[q]}")
            if not v or "std" not in v:
                continue
            for k, arr in v["std"].items():
                sj, item = k.split("|", 1)
                recs.append({"stock_code": c["stock_code"], "y": y, "q": q, "scope": v["fs"], "sj": sj,
                             "item_code": item, "v0": arr[0]})
    F = pl.DataFrame(recs, schema_overrides={"v0": pl.Int64}, infer_schema_length=None)
    B = (V.filter(pl.col("fy_end_month") == "12")
         .filter(pl.col("role").is_in(["cur_balance", "cur_cum", "cur_3m"]))
         .select([pl.col("file_year").alias("y"), pl.col("file_q").alias("q"), "stock_code", "scope", "item_code", "value_int"])
         .group_by(["y", "q", "stock_code", "scope", "item_code"]).agg(pl.col("value_int").unique().alias("bv")).collect())
    J = F.join(B, on=["y", "q", "stock_code", "scope", "item_code"], how="left")
    J = J.with_columns(
        pl.when(pl.col("v0").is_null()).then(pl.lit("FS_NULL"))
        .when(pl.col("bv").is_null()).then(pl.lit("NO_BULK"))
        .when(pl.col("bv").list.contains(pl.col("v0"))).then(pl.lit("EXACT"))
        .otherwise(pl.lit("DIFF")).alias("verdict"))
    return J.group_by(["y", "q", "sj", "verdict"]).len().sort(["y", "q", "sj", "verdict"])


def restore_check(V, m1):
    ci = json.load(open(os.path.join(m1, "company_info.json"), encoding="utf-8"))
    audit = [x for x in json.load(open(os.path.join(m1, "xbrl_restore_audit.json"), encoding="utf-8")) if x["판정"] == "실제 차이"]
    ids = {"op": ["dart_OperatingIncomeLoss"], "rev": ["ifrs-full_Revenue", "ifrs_Revenue", "ifrs-full_GrossProfit"]}
    need = []
    for x in audit:
        y, mth = int(x["period"][:4]), int(x["period"][4:])
        pe = f"{y}-{mth:02d}-{calendar.monthrange(y, mth)[1]:02d}"
        for f, v in x["fields"].items():
            need.append({"co": x["co"], "stock_code": ci[x["co"]]["stock_code"], "rcept_no": x["rcept_no"], "period_end": pe,
                         "scope": x["fs"], "field": f, "original": v["원본"], "corrected": v["정정본"]})
    codes = list({n["stock_code"] for n in need})
    C = (V.filter(pl.col("statement") == "PL").filter(pl.col("stock_code").is_in(codes))
         .filter(pl.col("item_code").is_in(sum(ids.values(), [])))
         .select(["stock_code", "scope", "period_end", "item_code", "role", "value_int"]).collect())
    out = []
    for n in need:
        kind = n["field"].split("_")
        role = "cur_3m" if kind[1] == "q" else "cur_cum"
        c = C.filter((pl.col("stock_code") == n["stock_code"]) & (pl.col("scope") == n["scope"]) &
                     (pl.col("period_end") == n["period_end"]) & pl.col("item_code").is_in(ids[kind[0]]))
        # 연간(사업보고서)은 3개월 열이 없고 '당기'(cur_cum)가 곧 연간값
        c = c.filter(pl.col("role").is_in([role, "cur_cum"] if role == "cur_3m" else [role]))
        vals = set(c["value_int"].to_list())
        verdict = ("NO_BULK_ROW" if not vals else "MATCH_CORRECTED" if n["corrected"] in vals and n["original"] not in vals
                   else "MATCH_ORIGINAL" if n["original"] in vals and n["corrected"] not in vals
                   else "BOTH" if n["original"] in vals else "NEITHER")
        out.append({**n, "bulk_verdict": verdict})
    return pl.DataFrame(out)


def accounting(V):
    key = ["file_year", "file_q", "stock_code", "scope", "industry_variant"]
    res = []
    bs = (V.filter((pl.col("statement") == "BS") & (pl.col("role") == "cur_balance"))
          .filter(pl.col("item_code").is_in(["ifrs-full_Assets", "ifrs-full_Liabilities", "ifrs-full_Equity"]))
          .group_by(key + ["item_code"]).agg(pl.col("value_int").first()).collect()
          .pivot(on="item_code", index=key, values="value_int").drop_nulls())
    gap = (bs["ifrs-full_Assets"] - bs["ifrs-full_Liabilities"] - bs["ifrs-full_Equity"]).abs()
    mat = ((gap > 10**6) & (gap > bs["ifrs-full_Assets"].abs() // 1000)).sum()
    for tol in (0, 10**3, 10**6):
        res.append({"check": "A=L+E", "n": bs.height, "tol_won": tol, "pass_rate": float((gap <= tol).mean())})
    res.append({"check": "A=L+E material(>1e6 & >0.1%)", "n": bs.height, "tol_won": None, "pass_rate": None, "count": int(mat)})
    p = (V.filter((pl.col("statement") == "PL") & (pl.col("role") == "cur_cum"))
         .filter(pl.col("item_code").is_in(["ifrs-full_Revenue", "ifrs-full_CostOfSales", "ifrs-full_GrossProfit"]))
         .group_by(key + ["item_code"]).agg(pl.col("value_int").first()).collect()
         .pivot(on="item_code", index=key, values="value_int").drop_nulls())
    g = (p["ifrs-full_Revenue"] - p["ifrs-full_CostOfSales"] - p["ifrs-full_GrossProfit"]).abs()
    res.append({"check": "GP=Rev-COGS", "n": p.height, "tol_won": 0, "pass_rate": float((g == 0).mean())})
    k2 = ["stock_code", "scope", "item_code"]
    P = V.filter((pl.col("statement") == "PL") & (pl.col("file_year") == 2022) & (pl.col("fy_end_month") == "12") &
                 pl.col("item_code").is_in(["ifrs-full_Revenue", "dart_OperatingIncomeLoss"]))
    m3 = P.filter((pl.col("file_q") == 3) & (pl.col("role") == "cur_3m")).group_by(k2).agg(pl.col("value_int").first().alias("m3")).collect()
    c3 = P.filter((pl.col("file_q") == 3) & (pl.col("role") == "cur_cum")).group_by(k2).agg(pl.col("value_int").first().alias("c3")).collect()
    c2 = P.filter((pl.col("file_q") == 2) & (pl.col("role") == "cur_cum")).group_by(k2).agg(pl.col("value_int").first().alias("c2")).collect()
    c = m3.join(c3, on=k2).join(c2, on=k2)
    d = (c["m3"] - (c["c3"] - c["c2"])).abs()
    res.append({"check": "2022 3Q 3m = 3Q cum - H1 cum", "n": c.height, "tol_won": 0, "pass_rate": float((d == 0).mean()),
                "count": int((d > 10**6).sum())})
    return pl.DataFrame(res, infer_schema_length=None)


def universe(V, m1):
    ci = json.load(open(os.path.join(m1, "company_info.json"), encoding="utf-8"))
    ours = [c["stock_code"] for c in ci.values()]
    bs = V.filter(pl.col("statement") == "BS").select(["file_year", "file_q", "stock_code", "fy_end_month"]).unique().collect()
    return (bs.group_by(["file_year", "file_q"]).agg(
        pl.col("stock_code").n_unique().alias("firms"),
        pl.col("stock_code").filter(pl.col("stock_code").is_in(ours)).n_unique().alias("in561"),
        pl.col("stock_code").filter(pl.col("fy_end_month") != "12").n_unique().alias("non_dec")).sort(["file_year", "file_q"]))


def main():
    out_dir, m1 = sys.argv[1], sys.argv[2]
    V = load_values(out_dir)
    vd = os.path.join(out_dir, "verify")
    os.makedirs(vd, exist_ok=True)
    periods = [(2015, 4), (2016, 1), (2022, 1), (2022, 2), (2022, 3), (2022, 4), (2026, 3)]
    R = fshist_recon(V, m1, periods)
    R.write_csv(os.path.join(vd, "fshist_recon.csv"))
    X = restore_check(V, m1)
    X.write_csv(os.path.join(vd, "restore_case_check.csv"))
    A = accounting(V)
    A.write_csv(os.path.join(vd, "accounting.csv"))
    U = universe(V, m1)
    U.write_csv(os.path.join(vd, "universe.csv"))
    tot = R.group_by(["sj", "verdict"]).agg(pl.col("len").sum()).sort(["sj", "verdict"])
    summary = {"fshist": tot.to_dicts(), "restore": X.group_by("bulk_verdict").len().to_dicts(),
               "accounting": A.to_dicts(), "universe": U.to_dicts()}
    json.dump(summary, open(os.path.join(vd, "summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
