"""HANDARI Financial Version Store — 독립 시제품 (HEF-D01 Gate 4, 제5조).

기존 원장·파일을 읽기만 하고, 별도 DuckDB 파일 하나에 '추가 전용' 판 테이블과 조회 뷰를 만든다.
기준 틀: M1_VERSION_STORE_SPEC (판 등급 A1·A2·A2R·B·U, as-of = 공시일 < t 인 판 중 가장 늦은 판).

계층
  entity         법인·종목 식별 (corp_code 연결표 + 식별 등급 + 기존 561 slug)
  filing         정기보고서 공시 이력 (기존 26,658건)
  fact_version   원천 수치 판 (추가 전용):
                   api_latest      ← M1 fshist (표준계정 thstrm 값, 접수번호 있음)
                   xbrl_original   ← M1 원본 XBRL 복원 (A1, 매출·영업이익)
                   card_first_seen ← HEF-T01 fin_versions (억원·반올림, 처음 본 날 기준, DART·SEC)
                 + bulk_latest 는 L2 Parquet 를 그대로 참조하는 뷰 (복사하지 않음)
  quality        충돌·격리·범위 전환·식별 미해결
  뷰            latest_view (최신값; 출처 간 값이 다르면 자동 선택하지 않고 CONFLICT 표시)
                 value_asof(t) (strict: 접수번호·공시일이 확인된 판만, 공시일 < t 인 가장 늦은 판)

사용: python build_store.py STORE_PATH L2_DIR M1_DIR G3_DIR G4_DIR HEF_T01_FIN_VERSIONS_JSON
"""
import gzip
import json
import os
import sys

import duckdb
import polars as pl

STORE_VERSION = "hfvs-proto-0.1.0"
Q = {"11013": (1, "분기보고서", "03"), "11012": (2, "반기보고서", "06"), "11014": (3, "분기보고서", "09"),
     "11011": (4, "사업보고서", "12")}
LAST_DAY = {"03": "31", "06": "30", "09": "30", "12": "31"}


def grade_for(rcept, fil, y, rc):
    q, kind, mm = Q[rc]
    label = f"({y}.{mm})"
    same = sorted([f for f in fil if label in f[2] and kind in f[2]], key=lambda f: (f[1], f[0]))
    if not same:
        return "U", None, None
    orig = same[0][0]
    if rcept == orig:
        return ("A2R" if len(same) > 1 else "A2"), same[0][1], orig
    for f in same:
        if f[0] == rcept:
            return "B", f[1], orig
    return "U", None, orig


def iso(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d else None


FV_SCHEMA = {k: pl.String for k in [
    "source", "stock_code", "corp_code", "period_end", "scope", "statement_raw", "item_code", "item_std", "value_kind",
    "unit", "rcept_no", "original_rcept_no", "published_at", "available_at", "grade", "use_restriction", "source_ref",
    "ingested_at", "transform_version"]}
FV_SCHEMA.update({"fiscal_year": pl.Int32, "fiscal_q": pl.Int8, "value": pl.Int64, "pit_eligible": pl.Boolean})


def flush(con, rows, table):
    if not rows:
        return
    df = pl.DataFrame(rows, schema=FV_SCHEMA)
    con.register("batch_df", df.to_arrow())
    try:
        con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM batch_df")
    except duckdb.CatalogException:
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM batch_df")
    con.unregister("batch_df")
    rows.clear()


def main():
    store, L2, M1, G3, G4, FV = sys.argv[1:7]
    if os.path.exists(store):
        raise SystemExit(f"{store} exists — 시제품은 새 경로에 재생성한다 (기존 파일 덮어쓰기 금지)")
    con = duckdb.connect(store)
    ci = json.load(open(os.path.join(M1, "company_info.json"), encoding="utf-8"))
    fp = json.load(open(os.path.join(M1, "filings_periodic.json"), encoding="utf-8"))

    # entity
    links = pl.read_csv(os.path.join(G3, "corp_code_links.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
    grades = pl.read_csv(os.path.join(G4, "identity_grades.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
    m561 = pl.DataFrame([{"stock_code": c["stock_code"], "slug": s, "corp_code_561": c["corp_code"], "acc_mt": c.get("acc_mt")}
                         for s, c in ci.items()])
    entity = (links.select(["stock_code", "corp_code", pl.col("corp_name").alias("dart_name"), "bulk_latest_name", "bulk_last_seen"])
              .join(grades.select(["stock_code", "grade", "types"]), on="stock_code", how="left")
              .join(m561, on="stock_code", how="full", coalesce=True))
    con.register("entity_df", entity.to_arrow())
    con.execute("CREATE TABLE entity AS SELECT * FROM entity_df")

    # filing
    frows = []
    for slug, lst in fp.items():
        for r in lst:
            frows.append({"slug": slug, "stock_code": ci.get(slug, {}).get("stock_code"), "rcept_no": r[0],
                          "filed_date": iso(r[1]), "title": r[2], "is_amendment": r[2].startswith("[")})
    con.register("filing_df", pl.DataFrame(frows).to_arrow())
    con.execute("CREATE TABLE filing AS SELECT * FROM filing_df")

    # fact_version: api_latest (fshist)
    rows = []
    for slug, c in ci.items():
        p = os.path.join(M1, "fshist", f"{slug}.json.gz")
        if not os.path.exists(p):
            continue
        d = json.load(gzip.open(p))
        fil = fp.get(slug, [])
        for k, v in d.items():
            if not isinstance(v, dict) or "std" not in v:
                continue
            y, rc = k.split("_")
            q = Q[rc][0]
            dec = c.get("acc_mt") == "12"
            g, filed, orig = grade_for(v["rcept_no"], fil, y, rc) if dec else ("U", None, None)
            pe = f"{y}-{Q[rc][2]}-{LAST_DAY[Q[rc][2]]}" if dec else None
            for key, arr in v["std"].items():
                sj, item = key.split("|", 1)
                if arr[0] is None:
                    continue
                role = "cur_balance" if sj == "BS" else "cur_cum" if sj == "CF" else ("cur_3m" if q < 4 else "cur_cum")
                rows.append({"source": "api_latest", "stock_code": c["stock_code"], "corp_code": c["corp_code"],
                             "fiscal_year": int(y), "fiscal_q": q, "period_end": pe, "scope": v["fs"], "statement_raw": sj,
                             "item_code": item, "item_std": item.replace("ifrs_", "ifrs-full_", 1) if item.startswith("ifrs_") else item,
                             "value_kind": role, "value": arr[0], "unit": "KRW_won", "rcept_no": v["rcept_no"],
                             "original_rcept_no": orig, "published_at": iso(filed) if filed else None,
                             "available_at": iso(filed) if filed else None, "grade": g,
                             "pit_eligible": g in ("A2", "A2R", "B"),
                             "use_restriction": None if g in ("A2", "A2R", "B") else ("NON_DEC_FY" if not dec else "RCEPT_NOT_IN_FILING_HISTORY"),
                             "source_ref": f"research/m1-data:research/m1/out/fshist/{slug}.json.gz#{k}/{key}",
                             "ingested_at": v.get("fetched"), "transform_version": STORE_VERSION})
        if len(rows) > 200_000:
            flush(con, rows, "fact_version")
    # xbrl_original (A1)
    xr = json.load(open(os.path.join(M1, "xbrl_restored.json"), encoding="utf-8"))
    for key, v in xr.items():
        slug, per = key.split("|")
        c = ci.get(slug)
        if not c or not v.get("rcept_no"):
            continue
        y, mm = per[:4], per[4:]
        rc = {"03": "11013", "06": "11012", "09": "11014", "12": "11011"}.get(mm)
        if rc is None or c.get("acc_mt") != "12":
            continue
        g, filed, orig = grade_for(v["rcept_no"], fp.get(slug, []), y, rc)
        for scope, facts in (v.get("facts") or {}).items():
            for f, val in (facts or {}).items():
                if val is None:
                    continue
                item = {"rev": "ifrs-full_Revenue", "op": "dart_OperatingIncomeLoss"}[f.split("_")[0]]
                kind = "cur_3m" if f.endswith("_q") and mm != "12" else "cur_cum"
                rows.append({"source": "xbrl_original", "stock_code": c["stock_code"], "corp_code": c["corp_code"],
                             "fiscal_year": int(y), "fiscal_q": Q[rc][0], "period_end": f"{y}-{mm}-{LAST_DAY[mm]}",
                             "scope": scope, "statement_raw": "IS", "item_code": item, "item_std": item, "value_kind": kind,
                             "value": val, "unit": "KRW_won", "rcept_no": v["rcept_no"], "original_rcept_no": orig,
                             "published_at": iso(filed) if filed else None, "available_at": iso(filed) if filed else None,
                             "grade": "A1" if g in ("A2", "A2R") else "U", "pit_eligible": g in ("A2", "A2R"),
                             "use_restriction": None if g in ("A2", "A2R") else "RCEPT_NOT_ORIGINAL",
                             "source_ref": f"research/m1-data:research/m1/out/xbrl_restored.json#{key}/{scope}/{f}; Release m1-raw",
                             "ingested_at": None, "transform_version": STORE_VERSION})
    flush(con, rows, "fact_version")

    # card_first_seen (HEF-T01) — 단위가 억원·반올림이라 원 단위 사실값과 같은 열에 섞지 않는다
    t = json.load(open(FV, encoding="utf-8"))
    crow = []
    for slug, vers in t["cos"].items():
        for r in vers:
            src, scope_lbl, cur = r["key"].split("|")
            for m, val in (r.get("x") or {}).items():
                crow.append({"source": "card_first_seen", "slug": slug, "period_label": r["p"], "origin_source": src,
                             "scope": {"연결": "CFS", "별도": "OFS"}.get(scope_lbl, scope_lbl), "currency": cur,
                             "metric": m, "value_eok_rounded": val, "available_at": r.get("available_at"),
                             "published_at": r.get("published_at"), "basis": r.get("basis"),
                             "revision_id": r.get("revision_id"), "content_hash": r.get("content_hash"),
                             "source_ref": f"hef-t01/reopen-pit:data/pit/fin_versions.json#{r.get('revision_id')}",
                             "use_restriction": "CARD_UNITS_EOK_ROUNDED; FIRST_SEEN_ONLY"})
    con.register("card_df", pl.DataFrame(crow, infer_schema_length=None).to_arrow())
    con.execute("CREATE TABLE card_version AS SELECT * FROM card_df")

    # bulk_latest: L2 Parquet 참조 뷰 (복사 없음)
    l2v = os.path.join(os.path.abspath(L2), "values", "*.parquet")
    con.execute(f"""CREATE VIEW bulk_latest AS
      SELECT 'bulk_latest' AS source, v.stock_code, e.corp_code, v.file_year, v.file_q, v.period_end, v.fy_end_month,
             v.report_type, v.scope, v.statement, v.item_code, v.item_std, v.role AS value_kind, v.value_int AS value,
             v.currency, v.rcept_no, NULL::VARCHAR AS published_at, NULL::VARCHAR AS available_at,
             'BULK' AS grade, v.pit_eligible, v.use_restriction, v.value_version, v.src_sha256, v.l1_refs AS source_ref,
             v.parser_version, v.l2_version AS transform_version
      FROM read_parquet('{l2v}') v LEFT JOIN entity e USING (stock_code)""")

    # quality
    q = {}
    for name, path in [("core_conflicts", "core_conflicts.parquet"), ("scope_switches", "scope_switches.parquet")]:
        q[name] = os.path.join(os.path.abspath(L2), path)
        con.execute(f"CREATE VIEW q_{name} AS SELECT * FROM read_parquet('{q[name]}')")
    con.execute(f"CREATE VIEW q_identity_unresolved AS SELECT * FROM read_parquet('{os.path.abspath(L2)}/identity_unresolved/*.parquet')")
    con.execute(f"CREATE VIEW q_old_new_diff AS SELECT * FROM read_csv_auto('{os.path.abspath(G4)}/old_new_diff_rows.csv')")

    # latest_view: 12월 결산 기간 키로 api_latest 와 bulk_latest 를 모은다. 값이 다르면 CONFLICT (자동 선택 없음)
    con.execute("""CREATE VIEW latest_view AS
      WITH u AS (
        SELECT stock_code, period_end, scope, item_std, value_kind, value, source FROM fact_version WHERE source='api_latest' AND period_end IS NOT NULL
        UNION ALL
        SELECT stock_code, period_end, scope, item_std, value_kind, value, source FROM bulk_latest)
      SELECT stock_code, period_end, scope, item_std, value_kind,
             CASE WHEN count(DISTINCT value)=1 THEN min(value) END AS value,
             CASE WHEN count(DISTINCT value)=1 THEN 'OK' ELSE 'CONFLICT' END AS status,
             list(DISTINCT source ORDER BY source) AS sources, list(DISTINCT value) AS candidate_values
      FROM u GROUP BY ALL""")
    # as-of (strict): 공시일이 확인된 판 중 available_at < t 인 가장 늦은 판. 같은 날 판은 A1 원본 우선이 아니라
    # 같은 접수번호이므로 값이 같아야 함 → 다르면 CONFLICT
    con.execute("""CREATE MACRO value_asof(t) AS TABLE
      WITH e AS (SELECT * FROM fact_version WHERE pit_eligible AND available_at IS NOT NULL AND available_at < t),
           m AS (SELECT stock_code, period_end, scope, item_std, value_kind, max(available_at) AS a FROM e GROUP BY ALL)
      SELECT e.stock_code, e.period_end, e.scope, e.item_std, e.value_kind, m.a AS available_at,
             CASE WHEN count(DISTINCT e.value)=1 THEN min(e.value) END AS value,
             CASE WHEN count(DISTINCT e.value)=1 THEN 'OK' ELSE 'CONFLICT' END AS status,
             list(DISTINCT e.grade) AS grades, list(DISTINCT e.rcept_no) AS rcepts, list(DISTINCT e.source) AS sources
      FROM e JOIN m USING (stock_code, period_end, scope, item_std, value_kind)
      WHERE e.available_at = m.a GROUP BY ALL""")
    con.execute("CREATE TABLE store_meta AS SELECT ? AS store_version, now() AS built_at", [STORE_VERSION])
    stats = {r[0]: r[1] for r in con.execute(
        "SELECT source, count(*) FROM fact_version GROUP BY 1 UNION ALL SELECT 'card_first_seen', count(*) FROM card_version "
        "UNION ALL SELECT 'entity', count(*) FROM entity UNION ALL SELECT 'filing', count(*) FROM filing").fetchall()}
    stats["bulk_latest_view_rows"] = con.execute("SELECT count(*) FROM bulk_latest").fetchone()[0]
    stats["grade_api_latest"] = dict(con.execute("SELECT grade, count(*) FROM fact_version WHERE source='api_latest' GROUP BY 1").fetchall())
    con.close()
    print(json.dumps(stats, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
