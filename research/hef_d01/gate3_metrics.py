"""HEF-D01 Gate 3 측정 (전체 파싱 결과). 재현 가능한 단일 스크립트.

사용: python gate3_metrics.py L1_DIR L2_DIR M1_DIR OUT_DIR
출력 (OUT_DIR):
  parse_summary.json        파일·멤버 상태, 값·격리·원본줄 수, 실패율
  coverage_by_quarter.csv   분기별 기업 수(재무제표·범위별), 기존 561 포함 수
  core_coverage.csv         분기별 핵심 계정 보유율 (연결 우선, 없으면 별도 — 기업당 하나의 범위)
  accounting_full.csv       자산=부채+자본, 매출총이익 전수 (허용오차 0/1천/100만원)
  identity_ledger.csv       종목코드별 회사명 구간(valid_from/valid_to), 근거, 신뢰도
  entries_exits.csv         분기별 신규 등장·마지막 등장(퇴출 후보) 수
"""
import json
import os
import sys

import polars as pl

L1, L2, M1, OUT = sys.argv[1:5]
os.makedirs(OUT, exist_ok=True)


def parse_summary():
    last = {}
    for line in open(os.path.join(L1, "checkpoint_ledger.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        last[(r["sha256"], r["parser_version"], r.get("schema_version"))] = r
    rs = [r for r in last.values() if r["parser_version"] == "hef-d01-bulk-0.2.0"]
    st, ms = {}, {}
    for r in rs:
        st[r["status"]] = st.get(r["status"], 0) + 1
        for m in r.get("members", []):
            k = m["schema_status"].split(":")[0]
            ms[k] = ms.get(k, 0) + 1
    s = {"files": len(rs), "file_status": st, "member_status": ms,
         "values": sum(r.get("values", 0) for r in rs), "quarantine": sum(r.get("quarantine", 0) for r in rs),
         "raw_lines": sum(r.get("rows", 0) for r in rs), "failed": st.get("FAILED", 0),
         "secs": round(sum(r.get("secs", 0) for r in rs)), "peak_mb": max(r.get("peak_mb", 0) for r in rs)}
    q = pl.scan_parquet(os.path.join(L1, "quarantine", "*.parquet")).group_by("reason").len().collect()
    s["quarantine_reasons"] = {r["reason"]: r["len"] for r in q.to_dicts()}
    json.dump(s, open(os.path.join(OUT, "parse_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return s


def coverage(ours):
    L = pl.scan_parquet(os.path.join(L2, "values", "*.parquet"))
    base = L.select(["file_year", "file_q", "statement", "scope", "stock_code"]).unique().collect(engine="streaming")
    cov = base.group_by(["file_year", "file_q", "statement"]).agg(
        pl.col("stock_code").n_unique().alias("firms"),
        pl.col("stock_code").filter(pl.col("scope") == "CFS").n_unique().alias("firms_cfs"),
        pl.col("stock_code").filter(pl.col("scope") == "OFS").n_unique().alias("firms_ofs"),
        pl.col("stock_code").filter(pl.col("stock_code").is_in(ours)).n_unique().alias("in561"),
    ).sort(["file_year", "file_q", "statement"])
    cov.write_csv(os.path.join(OUT, "coverage_by_quarter.csv"))
    return base, cov


def core_coverage():
    W = pl.read_parquet(os.path.join(L2, "l2_core_wide.parquet"))
    # 기업·기간당 범위 하나: 연결이 있으면 연결, 없으면 별도 (합산 금지)
    W = W.with_columns((pl.col("scope") == "CFS").alias("is_cfs"))
    pick = W.sort("is_cfs", descending=True).unique(["stock_code", "period_end", "report_type"], keep="first")
    metrics = {"revenue": ["revenue__cur_cum"], "op_income": ["op_income__cur_cum"], "net_income": ["net_income__cur_cum"],
               "assets": ["assets__cur_balance"], "equity": ["equity__cur_balance"], "cash": ["cash__cur_balance"],
               "cfo": ["cfo__cur_cum"], "capex_ppe": ["capex_ppe__cur_cum"], "inventories": ["inventories__cur_balance"],
               "receivables": ["receivables__cur_balance"], "ppe": ["ppe__cur_balance"]}
    exprs = [pl.len().alias("firm_periods")]
    for m, cols in metrics.items():
        c = [x for x in cols if x in pick.columns]
        if c:
            exprs.append(pl.col(c[0]).is_not_null().mean().round(4).alias(m))
    cc = pick.group_by(["file_year", "file_q"]).agg(exprs).sort(["file_year", "file_q"])
    cc.write_csv(os.path.join(OUT, "core_coverage.csv"))
    return cc


def accounting_full():
    W = pl.read_parquet(os.path.join(L2, "l2_core_wide.parquet"))
    out = []
    b = W.drop_nulls(["assets__cur_balance", "liabilities__cur_balance", "equity__cur_balance"])
    gap = (b["assets__cur_balance"] - b["liabilities__cur_balance"] - b["equity__cur_balance"]).abs()
    for tol in (0, 10**3, 10**6):
        out.append({"check": "A=L+E", "n": b.height, "tol_won": tol, "pass_rate": round(float((gap <= tol).mean()), 6)})
    mat = b.filter((gap > 10**6) & (gap > b["assets__cur_balance"].abs() // 1000))
    out.append({"check": "A=L+E material", "n": b.height, "tol_won": None, "pass_rate": None, "count": mat.height})
    p = W.drop_nulls(["revenue__cur_cum", "cogs__cur_cum", "gross_profit__cur_cum"])
    g = (p["revenue__cur_cum"] - p["cogs__cur_cum"] - p["gross_profit__cur_cum"]).abs()
    for tol in (0, 10**6):
        out.append({"check": "GP=Rev-COGS", "n": p.height, "tol_won": tol, "pass_rate": round(float((g <= tol).mean()), 6)})
    pd = pl.DataFrame(out, infer_schema_length=None)
    pd.write_csv(os.path.join(OUT, "accounting_full.csv"))
    mat.select(["stock_code", "corp_name", "scope", "period_end", "assets__cur_balance", "liabilities__cur_balance",
                "equity__cur_balance"]).write_csv(os.path.join(OUT, "accounting_material_gaps.csv"))
    return pd


def identity_and_exits(base, ours):
    L = pl.scan_parquet(os.path.join(L2, "values", "*.parquet"))
    names = (L.filter(pl.col("statement") == "BS").select(["stock_code", "corp_name", "market", "file_year", "file_q", "period_end"])
             .unique().collect(engine="streaming"))
    qidx = names.with_columns((pl.col("file_year") * 4 + pl.col("file_q") - 1).alias("qi"))
    seg = (qidx.group_by(["stock_code", "corp_name"]).agg(
        pl.col("qi").min().alias("qi_from"), pl.col("qi").max().alias("qi_to"), pl.col("qi").n_unique().alias("n_quarters"),
        pl.col("period_end").min().alias("valid_from"), pl.col("period_end").max().alias("valid_to"),
        pl.col("market").unique().sort().str.join("|").alias("markets")).sort(["stock_code", "qi_from"]))
    per_code = seg.group_by("stock_code").agg(pl.len().alias("n_names"))
    span = qidx.group_by("stock_code").agg(pl.col("qi").min().alias("a"), pl.col("qi").max().alias("b"),
                                            pl.col("qi").n_unique().alias("n"))
    span = span.with_columns(((pl.col("b") - pl.col("a") + 1) > pl.col("n")).alias("has_gap"))
    seg = seg.join(per_code, on="stock_code").join(span.select(["stock_code", "has_gap"]), on="stock_code")
    # 신뢰도: 이름 하나·공백 없음 = HIGH, 이름 변경만 = MEDIUM(동일 법인 미확정), 공백 후 재등장 = LOW(코드 재사용 가능성)
    seg = seg.with_columns(
        pl.when(pl.col("has_gap")).then(pl.lit("LOW"))
        .when(pl.col("n_names") > 1).then(pl.lit("MEDIUM")).otherwise(pl.lit("HIGH")).alias("confidence"),
        pl.lit("bulk 파일 종목코드·회사명 동시 관측 (corp_code 없음)").alias("evidence"),
        pl.col("stock_code").is_in(ours).alias("in561"))
    seg.drop(["qi_from", "qi_to"]).write_csv(os.path.join(OUT, "identity_ledger.csv"))
    pres = qidx.select(["stock_code", "qi"]).unique()
    fl = pres.group_by("stock_code").agg(pl.col("qi").min().alias("first"), pl.col("qi").max().alias("last"))
    qmax, qmin = pres["qi"].max(), pres["qi"].min()
    ent = fl.filter(pl.col("first") > qmin).group_by("first").len().rename({"first": "qi", "len": "entries"})
    ext = fl.filter(pl.col("last") < qmax).group_by("last").len().rename({"last": "qi", "len": "last_seen_exits"})
    allq = pres.group_by("qi").agg(pl.col("stock_code").n_unique().alias("firms"))
    ee = (allq.join(ent, on="qi", how="left").join(ext, on="qi", how="left").fill_null(0)
          .with_columns((pl.col("qi") // 4).alias("year"), (pl.col("qi") % 4 + 1).alias("q")).sort("qi").drop("qi"))
    ee.write_csv(os.path.join(OUT, "entries_exits.csv"))
    conf = seg.unique("stock_code").group_by("confidence").len()
    return seg, ee, conf, fl, qmax


def main():
    ci = json.load(open(os.path.join(M1, "company_info.json"), encoding="utf-8"))
    ours = [c["stock_code"] for c in ci.values()]
    ps = parse_summary()
    base, cov = coverage(ours)
    cc = core_coverage()
    acc = accounting_full()
    seg, ee, conf, fl, qmax = identity_and_exits(base, ours)
    latest = fl.filter(pl.col("last") == qmax)
    summary = {
        "parse": ps,
        "unique_codes_all": fl.height,
        "unique_codes_latest_quarter": latest.height,
        "latest_in561": latest.filter(pl.col("stock_code").is_in(ours)).height,
        "latest_new_candidates": latest.filter(~pl.col("stock_code").is_in(ours)).height,
        "ever_new_candidates": fl.filter(~pl.col("stock_code").is_in(ours)).height,
        "codes_last_seen_before_latest": fl.filter(pl.col("last") < qmax).height,
        "identity_confidence": {r["confidence"]: r["len"] for r in conf.to_dicts()},
        "accounting": acc.to_dicts(),
    }
    json.dump(summary, open(os.path.join(OUT, "gate3_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    main()
