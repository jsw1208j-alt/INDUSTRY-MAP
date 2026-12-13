"""HEF-D01 Gate 5-A 보완 측정 (Gate 4 측정 + 감사 G4-A03·A05·A06 반영). 보고서의 모든 수치는 이 스크립트 출력(OUT_DIR/*.csv, gate4_summary.json)에서만 인용한다.

사용: HEF_RUN_ID=<실행ID> python gate5a_metrics.py L1_DIR L2_DIR M1_DIR G3_DIR OUT_DIR
  - accounting.csv          회계식 검증 (전체 범위 / 연결우선 선택 범위 각각) + 허용오차 근거
  - core_coverage.csv       분기별 핵심 계정 보유율 (select_scope 결과 사용)
  - count_basis.csv         최신 분기 기업 수 기준별 집계와 차이 원인
  - identity_grades.csv     종목코드별 식별 등급·유형·근거·외부자료 필요 여부
  - pit_eligibility.csv     기존 561 / 신규 기업 × 구간별 PIT 적격 수
  - m1_sample_reuse.csv     기존 M1 진단의 Lite·Standard·Full 표본 (재사용, 기준 커밋 명시)
"""
import gzip
import json
import os
import re
import sys

import polars as pl

L1, L2, M1, G3, OUT = sys.argv[1:6]
os.makedirs(OUT, exist_ok=True)
SUMMARY = {}
WINDOWS = [("개발", 2015, 2019), ("보정", 2020, 2022), ("독립시험", 2023, 2025), ("운영후보", 2026, 2099)]


def window_of(year_col):
    e = pl.lit(None, dtype=pl.String)
    for name, a, b in reversed(WINDOWS):
        e = pl.when(year_col.is_between(a, b)).then(pl.lit(name)).otherwise(e)
    return e


def accounting():
    """금액은 원천 통화 기본 단위 정수. 원화(KRW)만 반올림 허용오차(1천원·100만원) — 천원·백만원 단위 작성사의 환산
    반올림 오차가 항목당 단위의 절반, 3항목 식 최대 약 1.5배 단위이므로. 원화 외 통화는 정확 일치만 (감사 G4-A06)."""
    rows = []
    for basis, path in (("all_scopes", "l2_core_wide.parquet"), ("selected_scope", None)):
        if path:
            W = pl.read_parquet(os.path.join(L2, path))
        else:
            S = pl.read_parquet(os.path.join(L2, "core_selected.parquet"))
            idx = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "currency"]
            W = (S.with_columns(pl.concat_str([pl.col("metric"), pl.col("role")], separator="__").alias("mr"))
                 .pivot(on="mr", index=idx, values="value_int"))
        for cur_grp, filt in (("KRW", pl.col("currency") == "KRW"), ("non-KRW", pl.col("currency") != "KRW")):
            Wc = W.filter(filt)
            tols = (0, 10**3, 10**6) if cur_grp == "KRW" else (0,)
            b = Wc.drop_nulls(["assets__cur_balance", "liabilities__cur_balance", "equity__cur_balance"])
            gap = (b["assets__cur_balance"] - b["liabilities__cur_balance"] - b["equity__cur_balance"]).abs()
            for tol in tols:
                rows.append({"basis": basis, "currency": cur_grp, "check": "A=L+E", "n": b.height, "tol": tol,
                             "pass": int((gap <= tol).sum()), "rate": round(float((gap <= tol).mean()), 6) if b.height else None})
            if cur_grp == "KRW":
                mat = int(((gap > 10**6) & (gap > b["assets__cur_balance"].abs() // 1000)).sum())
                rows.append({"basis": basis, "currency": cur_grp, "check": "A=L+E material(>1e6 KRW & >0.1%)", "n": b.height,
                             "tol": None, "pass": None, "rate": None, "material": mat})
            p = Wc.drop_nulls(["revenue__cur_cum", "cogs__cur_cum", "gross_profit__cur_cum"])
            g = (p["revenue__cur_cum"] - p["cogs__cur_cum"] - p["gross_profit__cur_cum"]).abs()
            for tol in tols:
                rows.append({"basis": basis, "currency": cur_grp, "check": "GP=Rev-COGS", "n": p.height, "tol": tol,
                             "pass": int((g <= tol).sum()), "rate": round(float((g <= tol).mean()), 6) if p.height else None})
    df = pl.DataFrame(rows, infer_schema_length=None)
    df.write_csv(os.path.join(OUT, "accounting.csv"))
    SUMMARY["accounting"] = df.to_dicts()


def core_coverage():
    S = pl.read_parquet(os.path.join(L2, "core_selected.parquet"))
    fp = S.select(["stock_code", "period_end", "report_type", "file_year", "file_q"]).unique()
    out = fp.group_by(["file_year", "file_q"]).agg(pl.len().alias("firm_periods"))
    for m, role in [("revenue", "cur_cum"), ("op_income", "cur_cum"), ("net_income", "cur_cum"), ("assets", "cur_balance"),
                    ("cfo", "cur_cum"), ("capex_ppe", "cur_cum"), ("inventories", "cur_balance"),
                    ("receivables", "cur_balance"), ("ppe", "cur_balance")]:
        has = (S.filter((pl.col("metric") == m) & (pl.col("role") == role))
               .group_by(["file_year", "file_q"]).agg(pl.col("stock_code").n_unique().alias(m)))
        out = out.join(has, on=["file_year", "file_q"], how="left")
    out = out.fill_null(0).sort(["file_year", "file_q"])
    for c in out.columns[3:]:
        out = out.with_columns((pl.col(c) / pl.col("firm_periods")).round(4).alias(c))
    out.write_csv(os.path.join(OUT, "core_coverage.csv"))
    sw = pl.read_parquet(os.path.join(L2, "scope_switches.parquet"))
    SUMMARY["scope"] = {"selected_reason": S.select(["stock_code", "period_end", "report_type", "scope_reason"]).unique()
                        .group_by("scope_reason").len().to_dicts(),
                        "scope_switch_periods": sw.height, "firms_with_switch": sw["stock_code"].n_unique()}


def count_basis():
    B = (pl.scan_parquet(os.path.join(L2, "values", "*.parquet")).filter(pl.col("statement") == "BS")
         .select(["stock_code", "file_year", "file_q", "period_end", "fy_end_month", "market"]).unique().collect())
    a = set(B.filter((pl.col("file_year") == 2026) & (pl.col("file_q") == 3))["stock_code"])
    b = set(B.filter(pl.col("period_end") == "2026-09-30")["stock_code"])
    led = pl.read_csv(os.path.join(G3, "corp_code_links.csv"), schema_overrides={"stock_code": pl.String})
    c = set(led.filter(pl.col("bulk_last_seen") == led["bulk_last_seen"].max())["stock_code"])
    # Select the most recent observed period, with an explicit deterministic
    # tie-break on source file quarter and fiscal month (diagnostic only).
    fy = (B.sort(["stock_code", "period_end", "file_year", "file_q", "fy_end_month"],
                 descending=[False, True, True, True, False], nulls_last=True)
          .group_by("stock_code", maintain_order=True).agg(pl.col("fy_end_month").first()))
    def fymix(codes):
        return fy.filter(pl.col("stock_code").is_in(list(codes))).group_by("fy_end_month").len().sort("fy_end_month").to_dicts()
    rows = [
        {"basis": "A_file_2026_3Q (원천파일 분기)", "firms": len(a)},
        {"basis": "B_period_end_2026-09-30 (실제 회계기간 종료일, 모든 파일)", "firms": len(b)},
        {"basis": "C_last_period_end_max (Gate3 고유번호 연결표 기준)", "firms": len(c)},
    ]
    detail = {"A_minus_B": len(a - b), "B_minus_A": len(b - a), "C_minus_A": len(c - a), "A_minus_C": len(a - c),
              "C_minus_A_fy_months": fymix(c - a), "A_minus_C_fy_months": fymix(a - c),
              "A_minus_B_fy_months": fymix(a - b)}
    # C-A 의 원인 분해: 2026_3Q 파일에 없고 다른 파일에서 결산기준일 2026-09-30 인 행이 있는가 (비12월 결산사)
    inC = B.filter(pl.col("stock_code").is_in(list(c - a)))
    detail["C_minus_A_where"] = (inC.filter(pl.col("period_end") == "2026-09-30").group_by(["file_year", "file_q"]).len()
                                 .to_dicts())
    mk = B.filter((pl.col("file_year") == 2026) & (pl.col("file_q") == 3)).group_by("market").agg(pl.col("stock_code").n_unique())
    detail["A_by_market (시장구분 = 해당 시점 상장 상태의 근거)"] = mk.to_dicts()
    pl.DataFrame(rows).write_csv(os.path.join(OUT, "count_basis.csv"))
    SUMMARY["count_basis"] = {"rows": rows, "detail": detail}


def norm(s):
    return re.sub(r"\(주\)|주식회사|㈜|\s", "", s or "")


def identity():
    seg = pl.read_csv(os.path.join(G3, "identity_ledger.csv"), schema_overrides={"stock_code": pl.String})
    led = pl.read_csv(os.path.join(G3, "corp_code_links.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
    last_q = led["bulk_last_seen"].max()
    # 종목코드별 시장 집합(상장시장 이전 판별)
    mk = (seg.with_columns(pl.col("markets").str.split("|")).explode("markets")
          .group_by("stock_code").agg(pl.col("markets").unique().sort().alias("mkts")))
    names = seg.sort("valid_from").group_by("stock_code").agg(pl.col("corp_name").alias("names"),
                                                               pl.col("valid_from").alias("froms"))
    J = led.join(mk, on="stock_code", how="left").join(names, on="stock_code", how="left")
    out = []
    for r in J.iter_rows(named=True):
        listed = [m for m in (r["mkts"] or []) if m in ("유가증권시장상장법인", "코스닥시장상장법인", "코넥스시장상장법인")]
        types, grade, ext = [], None, ""
        nm_unique = list(dict.fromkeys(norm(n) for n in r["names"]))
        if r["link_status"] == "VERIFIED":
            grade = "VERIFIED_CURRENT_LINK"
            types.append("현재 고유번호 연결 충족(역사적 동일성은 단일 이름·연속 관측으로만 뒷받침)")
        else:
            if len(nm_unique) > 1:
                types.append("회사명 변경")
            if r["has_gap"]:
                types.append("공백 분기 존재")
            if len(set(listed)) > 1:
                types.append("시장 이전")
            if r["has_gap"] and len(nm_unique) > 1:
                types.append("공백 전후 이름 다름(코드 재사용·합병·재상장 가능)")
            cur_ok = norm(r["bulk_latest_name"]) == norm(r["corp_name"])
            if not cur_ok:
                types.append("최신 관측 이름≠현재 DART 이름(관측 이후 변경 또는 다른 법인)")
            if r["has_gap"] and len(nm_unique) > 1:
                grade, ext = "CONFLICT", "KRX 상장·폐지·재상장 이력, 합병 공시"
            elif r["has_gap"]:
                grade, ext = "PROVISIONAL", "KRX 상장 이력(거래정지·폐지 후 재상장 여부)"
            elif cur_ok and len(nm_unique) > 1:
                grade, ext = "PROVISIONAL", "상호변경 공시(선택) — 연속 관측이므로 저위험"
            elif not cur_ok:
                grade, ext = "UNRESOLVED", "상호변경·합병 공시 또는 KRX 종목 이력"
            else:
                grade, ext = "UNRESOLVED", "추가 확인"
        out.append({"stock_code": r["stock_code"], "corp_code": r["corp_code"], "dart_name": r["corp_name"],
                    "bulk_names": " → ".join(r["names"]), "bulk_last_seen": r["bulk_last_seen"],
                    "in_latest_quarter": r["bulk_last_seen"] == last_q, "markets": "|".join(r["mkts"] or []),
                    "grade": grade, "types": "; ".join(types), "external_evidence_needed": ext,
                    "scope_note": "식별 등급은 종목코드↔고유번호 현재 연결과 일괄다운로드 관측에 한정. 법인 동일성의 독립 입증 아님"})
    df = pl.DataFrame(out)
    df.write_csv(os.path.join(OUT, "identity_grades.csv"))
    df.filter(pl.col("external_evidence_needed").str.contains("KRX")).write_csv(os.path.join(OUT, "identity_needs_krx.csv"))
    cand = df.filter(pl.col("grade") != "VERIFIED_CURRENT_LINK")
    tcount = {}
    for t in cand["types"].to_list():
        for x in t.split("; "):
            tcount[x] = tcount.get(x, 0) + 1
    SUMMARY["identity"] = {"grades": df.group_by("grade").len().sort("grade").to_dicts(),
                           "candidate_types": tcount,
                           "needs_krx": df.filter(pl.col("external_evidence_needed").str.contains("KRX")).height}


def pit():
    """기존 561: fshist 각 기간 값의 판(접수번호)을 공시 이력과 맞대어 등급. 12월 결산만 (M1 v0 규칙, 비12월 제외).
    A2 = 원본 접수번호·이후 정정 없음, A2R = 원본이나 이후 정정 있음, B = 정정본 값(available_at=정정 공시일),
    A1 = 원본 XBRL 복원값 보유. 적격(strict) = 접수번호가 그 기간 공시 이력에서 확인됨.
    신규 기업: 접수 이력·판 증거 없음 → 0 (bulk_latest 는 비-PIT)."""
    ci = json.load(open(os.path.join(M1, "company_info.json"), encoding="utf-8"))
    fp = json.load(open(os.path.join(M1, "filings_periodic.json"), encoding="utf-8"))
    restored = set()
    try:
        xr = json.load(open(os.path.join(M1, "xbrl_restored.json"), encoding="utf-8"))
        items = xr.items() if isinstance(xr, dict) else enumerate(xr)
        for k, v in items:
            rc = (v or {}).get("rcept_no") if isinstance(v, dict) else None
            if rc:
                restored.add(rc)
            if isinstance(v, dict):
                for vv in v.values():
                    if isinstance(vv, dict) and vv.get("rcept_no"):
                        restored.add(vv["rcept_no"])
    except Exception:
        pass
    from versioning import currency_unit, grade_version
    rows = []
    for slug, c in ci.items():
        if c.get("acc_mt") != "12":
            continue
        p = os.path.join(M1, "fshist", f"{slug}.json.gz")
        if not os.path.exists(p):
            continue
        d = json.load(gzip.open(p))
        fil = fp.get(slug, [])
        for k, v in d.items():
            if not isinstance(v, dict) or "rcept_no" not in v:
                continue
            y, rc = k.split("_")
            g = grade_version(v["rcept_no"], fil, y, rc)
            inc = v.get("inc") or {}
            rows.append({"stock_code": c["stock_code"], "year": int(y), "rc": rc, "grade": g["grade"],
                         "grade_reason": g["reason"], "currency": v.get("cur"),
                         "a1_restored": (g["original_rcept_no"] in restored) if g["original_rcept_no"] else False,
                         "available_at": g["available_at"],
                         "rev_ok": (inc.get("rev") or {}).get("q") is not None,
                         "op_ok": (inc.get("op") or {}).get("q") is not None})
    P = pl.DataFrame(rows, infer_schema_length=None).with_columns(window_of(pl.col("year")).alias("window"),
                                        (pl.col("grade").is_in(["A2", "A2R", "B"]) & pl.col("currency").map_elements(lambda c: currency_unit(c)[2] is None, return_dtype=pl.Boolean)).alias("pit_eligible"))
    agg = P.group_by("window").agg(
        pl.col("stock_code").filter(pl.col("pit_eligible")).n_unique().alias("eligible_firms"),
        pl.col("pit_eligible").sum().alias("eligible_firm_quarters"),
        (pl.col("pit_eligible") & pl.col("rev_ok")).sum().alias("eligible_revenue_obs"),
        (pl.col("pit_eligible") & pl.col("op_ok")).sum().alias("eligible_opincome_obs"),
        pl.len().alias("firm_quarters_total"),
        (pl.col("grade") == "A2").sum().alias("A2"), (pl.col("grade") == "A2R").sum().alias("A2R"),
        (pl.col("grade") == "B").sum().alias("B"), (pl.col("grade") == "U").sum().alias("U"),
        pl.col("a1_restored").sum().alias("A1_original_restored")).with_columns(pl.lit("기존561(12월결산)").alias("group"))
    tot = P.select(pl.lit("전체").alias("window"),
                   pl.col("stock_code").filter(pl.col("pit_eligible")).n_unique().alias("eligible_firms"),
                   pl.col("pit_eligible").sum().alias("eligible_firm_quarters"),
                   (pl.col("pit_eligible") & pl.col("rev_ok")).sum().alias("eligible_revenue_obs"),
                   (pl.col("pit_eligible") & pl.col("op_ok")).sum().alias("eligible_opincome_obs"),
                   pl.len().alias("firm_quarters_total"),
                   (pl.col("grade") == "A2").sum().alias("A2"), (pl.col("grade") == "A2R").sum().alias("A2R"),
                   (pl.col("grade") == "B").sum().alias("B"), (pl.col("grade") == "U").sum().alias("U"),
                   pl.col("a1_restored").sum().alias("A1_original_restored"), pl.lit("기존561(12월결산)").alias("group"))
    new = pl.DataFrame([{"window": w, "eligible_firms": 0, "eligible_firm_quarters": 0, "eligible_revenue_obs": 0,
                         "eligible_opincome_obs": 0, "group": "신규(561 밖)"} for w, _, _ in WINDOWS + [("전체", 0, 0)]])
    res = pl.concat([agg, tot], how="vertical_relaxed").sort("window")
    pl.concat([res, new], how="diagonal_relaxed").write_csv(os.path.join(OUT, "pit_eligibility.csv"))
    n_nondec = sum(1 for c in ci.values() if c.get("acc_mt") != "12")
    SUMMARY["pit"] = {"existing": res.to_dicts(), "new": "0 (접수 이력·판 증거 없음; bulk_latest 비-PIT)",
                      "existing_non_dec_excluded": n_nondec,
                      "a1_rcepts_loaded": len(restored)}
    # 기존 M1 진단의 모형별 표본 (재사용). fshist 입력·판정 규칙 변경 없음 → 재계산 불필요
    H = pl.read_csv(os.path.join(M1, "M1_HISTORY_COVERAGE.csv"), encoding="utf8-lossy", infer_schema_length=0)
    H = H.filter(pl.col("변형") == "공시본")  # Lite(K=1)·Standard(K=2)·Full(K=3) 모두 (감사 G4-A05)
    H.select(["모형", "성장률 개수 K", "구간", "h", "채점 가능 행", "Dataset S(입력·정답 모두 U·C·R 제외) 행", "Dataset S 기업 수"]).write_csv(
        os.path.join(OUT, "m1_sample_reuse.csv"))
    SUMMARY["m1_samples_note"] = ("적격 관측치(pit_eligibility)는 기업·분기 단위 판 적격 수. M1 Dataset S 행은 연속 이력(성장률 K개·TTM)과 "
                                  "정답 공개까지 갖춘 실제 전망 가능 행 — 둘은 다른 개념. m1_samples 는 기존 M1 진단의 재사용 값이며 "
                                  "같은 날 정정·미확인 태그·통화 검증 규칙(G5-AUDIT A01·A02·A09) 반영 전 값이다 → 최종 표본으로 쓰지 않는다. "
                                  "M1 진단 재실행 전까지 참고용.")
    SUMMARY["m1_samples_reused_before_G5_rules"] = True
    # A09: U 로 격리된 기간 원장 (금액 없음). 사유별 112·29 같은 수는 이 파일에서 센다.
    P.filter(pl.col("grade") == "U").select("stock_code", "year", "rc", "grade_reason").sort("stock_code", "year", "rc").write_csv(
        os.path.join(OUT, "pit_u_ledger.csv"))
    P2 = P.filter(pl.col("grade") == "U").group_by("grade_reason").len()
    SUMMARY["pit_U_reasons"] = P2.to_dicts()
    SUMMARY["m1_samples"] = H.select(["모형", "성장률 개수 K", "구간", "h", "Dataset S(입력·정답 모두 U·C·R 제외) 행", "Dataset S 기업 수"]).to_dicts()


def main():
    accounting()
    core_coverage()
    count_basis()
    identity()
    pit()
    SUMMARY["run_id"] = os.environ.get("HEF_RUN_ID", "UNSET")
    json.dump(SUMMARY, open(os.path.join(OUT, "gate5a_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(SUMMARY, ensure_ascii=False)[:6000])


if __name__ == "__main__":
    main()
