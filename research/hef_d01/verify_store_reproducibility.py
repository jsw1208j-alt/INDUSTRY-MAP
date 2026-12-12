"""HEF-D01 Gate 5-A P1-01: 정확한 저장소 재현성 검증기 (구분자 연결 SHA-256 미사용).

검증 범위:
1. 16개 기본 테이블(BASE TABLE)의 스키마·자료형·NULL 허용 여부 일치
2. 테이블별 행 수, 열별 NULL 개수, 중복 행 수 일치
3. 실제 타입 열 기반 정확한 다중집합 비교(양방향 EXCEPT ALL) — 대용량 테이블은 연도×법인 해시 버킷으로 분할
4. 모든 뷰(duckdb_views) 및 매크로(duckdb_functions) 정의 일치
5. 메모리 제한(memory_limit, threads, temp_directory) 및 분할별 체크포인트 저장/재개 지원
"""
import argparse
import json
import os
import sys
import tempfile

import duckdb


def _connect(mem_limit="2GB", threads=2, temp_dir=None):
    con = duckdb.connect(":memory:")
    con.execute(f"SET memory_limit='{mem_limit}'")
    con.execute(f"SET threads={int(threads)}")
    con.execute("SET preserve_insertion_order=false")
    if temp_dir:
        os.makedirs(temp_dir, exist_ok=True)
        con.execute(f"SET temp_directory='{temp_dir}'")
    return con


def _schema_of(con, catalog, table):
    rows = con.execute(
        f"SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        f"WHERE table_catalog={catalog!r} AND table_name={table!r} ORDER BY ordinal_position"
    ).fetchall()
    return [{"column": r[0], "type": r[1], "nullable": r[2]} for r in rows]


def _null_counts(con, catalog, table, cols):
    if not cols:
        return {}
    exprs = ", ".join(f'sum(CASE WHEN "{c}" IS NULL THEN 1 ELSE 0 END)' for c in cols)
    vals = con.execute(f'SELECT {exprs} FROM {catalog}."{table}"').fetchone()
    return {c: int(v or 0) for c, v in zip(cols, vals)}


def _dup_count(con, catalog, table, cols, where_clause=None):
    sel = ", ".join(f'"{c}"' for c in cols)
    w = f" WHERE {where_clause}" if where_clause else ""
    q = f'SELECT coalesce(sum(cnt - 1), 0) FROM (SELECT {sel}, count(*) AS cnt FROM {catalog}."{table}"{w} GROUP BY ALL HAVING count(*) > 1)'
    return int(con.execute(q).fetchone()[0])


def _except_all_diff(con, table, cols, where_clause=None):
    sel = ", ".join(f'"{c}"' for c in cols)
    w = f" WHERE {where_clause}" if where_clause else ""
    d1 = int(con.execute(f'SELECT count(*) FROM (SELECT {sel} FROM a."{table}"{w} EXCEPT ALL SELECT {sel} FROM b."{table}"{w})').fetchone()[0])
    d2 = int(con.execute(f'SELECT count(*) FROM (SELECT {sel} FROM b."{table}"{w} EXCEPT ALL SELECT {sel} FROM a."{table}"{w})').fetchone()[0])
    return d1, d2


def _definitions_of(store_path, l2_dir=None):
    con = duckdb.connect(store_path, read_only=True)
    l2_abs = os.path.abspath(l2_dir) if l2_dir else None
    try:
        views = sorted(
            [{"name": r[0], "sql": r[1], "sql_norm": r[1].replace(l2_abs, "<L2_DIR>") if l2_abs else r[1]}
             for r in con.execute("SELECT view_name, sql FROM duckdb_views() WHERE NOT internal ORDER BY view_name").fetchall()],
            key=lambda x: x["name"],
        )
        macros = sorted(
            [{"name": r[0], "type": r[1], "parameters": list(r[2] or []), "definition": r[3]}
             for r in con.execute(
                 "SELECT function_name, function_type, parameters, macro_definition FROM duckdb_functions() "
                 "WHERE function_type IN ('macro', 'table_macro') AND NOT internal ORDER BY function_name, function_type"
             ).fetchall()],
            key=lambda x: (x["name"], x["type"]),
        )
    finally:
        con.close()
    return {"views": views, "macros": macros}


def verify_stores(store_a, store_b, state_dir=None, mem_limit="2GB", threads=2, large_threshold=200_000, corp_buckets=4, l2_a=None, l2_b=None):
    """두 DuckDB 저장소의 16개 기본 테이블 + 뷰/매크로 정의를 정확히 비교한다."""
    if state_dir:
        os.makedirs(state_dir, exist_ok=True)
    temp_dir = os.path.join(state_dir, "_duck_tmp") if state_dir else tempfile.mkdtemp(prefix="hef_repro_")
    con = _connect(mem_limit=mem_limit, threads=threads, temp_dir=temp_dir)
    con.execute(f"ATTACH {os.path.abspath(store_a)!r} AS a (READ_ONLY)")
    con.execute(f"ATTACH {os.path.abspath(store_b)!r} AS b (READ_ONLY)")

    ta = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog='a' AND table_type='BASE TABLE' ORDER BY table_name").fetchall()]
    tb = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog='b' AND table_type='BASE TABLE' ORDER BY table_name").fetchall()]

    report = {
        "method": "exact_typed_multiset_except_all_partitioned",
        "store_a": os.path.abspath(store_a),
        "store_b": os.path.abspath(store_b),
        "memory_limit": mem_limit,
        "threads": threads,
        "base_tables_a": len(ta),
        "base_tables_b": len(tb),
        "table_list_match": ta == tb,
        "schema_mismatches": 0,
        "null_count_mismatches": 0,
        "duplicate_count_mismatches": 0,
        "total_diff_rows": 0,
        "per_table": {},
    }

    for t in sorted(set(ta) | set(tb)):
        if t not in ta or t not in tb:
            report["per_table"][t] = {"missing_in": "a" if t not in ta else "b", "diff_rows": -1}
            report["schema_mismatches"] += 1
            continue

        t_ckpt = os.path.join(state_dir, f"table_{t}.json") if state_dir else None
        if t_ckpt and os.path.exists(t_ckpt):
            tinfo = json.load(open(t_ckpt, encoding="utf-8"))
        else:
            sa = _schema_of(con, "a", t)
            sb = _schema_of(con, "b", t)
            schema_match = sa == sb
            cols = [c["column"] for c in sa if not (t == "store_meta" and c["column"] == "built_at")]
            na = int(con.execute(f'SELECT count(*) FROM a."{t}"').fetchone()[0])
            nb = int(con.execute(f'SELECT count(*) FROM b."{t}"').fetchone()[0])

            tinfo = {
                "schema_match": schema_match,
                "columns": len(sa),
                "rows_a": na,
                "rows_b": nb,
                "null_counts_match": False,
                "dup_rows_a": 0,
                "dup_rows_b": 0,
                "diff_rows": 0,
                "partitions": [],
            }
            if schema_match:
                nca = _null_counts(con, "a", t, cols)
                ncb = _null_counts(con, "b", t, cols)
                tinfo["null_counts_match"] = (nca == ncb)
                if not tinfo["null_counts_match"]:
                    tinfo["null_counts_a"] = nca
                    tinfo["null_counts_b"] = ncb

                if max(na, nb) > large_threshold and "rcept_no" in cols and "corp_key" in cols:
                    yrs = sorted({
                        r[0] for r in con.execute(
                            f"SELECT DISTINCT coalesce(substr(rcept_no,1,4),'NULL') FROM a.\"{t}\" "
                            f"UNION SELECT DISTINCT coalesce(substr(rcept_no,1,4),'NULL') FROM b.\"{t}\""
                        ).fetchall()
                    })
                    part_dir = os.path.join(state_dir, f"parts_{t}") if state_dir else None
                    if part_dir:
                        os.makedirs(part_dir, exist_ok=True)
                    for y in yrs:
                        ycond = "rcept_no IS NULL" if y == "NULL" else f"substr(rcept_no,1,4)={y!r}"
                        for bk in range(corp_buckets):
                            pkey = f"{y}_b{bk}"
                            p_ckpt = os.path.join(part_dir, f"{pkey}.json") if part_dir else None
                            if p_ckpt and os.path.exists(p_ckpt):
                                pinfo = json.load(open(p_ckpt, encoding="utf-8"))
                            else:
                                cond = f"({ycond}) AND (abs(hash(coalesce(corp_key,''))) % {corp_buckets} = {bk})"
                                d1, d2 = _except_all_diff(con, t, cols, cond)
                                da = _dup_count(con, "a", t, cols, cond)
                                db = _dup_count(con, "b", t, cols, cond)
                                pinfo = {"partition": pkey, "only_a": d1, "only_b": d2, "diff_rows": d1 + d2, "dup_a": da, "dup_b": db}
                                if p_ckpt:
                                    with open(p_ckpt, "w", encoding="utf-8") as fh:
                                        json.dump(pinfo, fh, ensure_ascii=False)
                            tinfo["partitions"].append(pinfo)
                            tinfo["diff_rows"] += pinfo["diff_rows"]
                            tinfo["dup_rows_a"] += pinfo["dup_a"]
                            tinfo["dup_rows_b"] += pinfo["dup_b"]
                else:
                    d1, d2 = _except_all_diff(con, t, cols)
                    tinfo["only_a"] = d1
                    tinfo["only_b"] = d2
                    tinfo["diff_rows"] = d1 + d2
                    tinfo["dup_rows_a"] = _dup_count(con, "a", t, cols)
                    tinfo["dup_rows_b"] = _dup_count(con, "b", t, cols)
            else:
                tinfo["schema_a"] = sa
                tinfo["schema_b"] = sb
                tinfo["diff_rows"] = abs(na - nb) + 1

            if t_ckpt:
                with open(t_ckpt, "w", encoding="utf-8") as fh:
                    json.dump(tinfo, fh, indent=1, ensure_ascii=False)

        report["per_table"][t] = tinfo
        if not tinfo.get("schema_match"):
            report["schema_mismatches"] += 1
        if not tinfo.get("null_counts_match"):
            report["null_count_mismatches"] += 1
        if tinfo.get("dup_rows_a") != tinfo.get("dup_rows_b"):
            report["duplicate_count_mismatches"] += 1
        report["total_diff_rows"] += max(0, int(tinfo.get("diff_rows", 0)))

    con.close()

    defs_a = _definitions_of(store_a, l2_dir=l2_a)
    defs_b = _definitions_of(store_b, l2_dir=l2_b)
    report["views_count"] = len(defs_a["views"])
    report["macros_count"] = len(defs_a["macros"])
    report["views_match_raw"] = [{"name": v["name"], "sql": v["sql"]} for v in defs_a["views"]] == [{"name": v["name"], "sql": v["sql"]} for v in defs_b["views"]]
    report["views_match"] = [{"name": v["name"], "sql_norm": v["sql_norm"]} for v in defs_a["views"]] == [{"name": v["name"], "sql_norm": v["sql_norm"]} for v in defs_b["views"]]
    if l2_a or l2_b:
        report["view_path_normalization"] = {"l2_a": os.path.abspath(l2_a) if l2_a else None, "l2_b": os.path.abspath(l2_b) if l2_b else None}
    report["macros_match"] = defs_a["macros"] == defs_b["macros"]
    report["passed"] = (
        report["table_list_match"]
        and report["schema_mismatches"] == 0
        and report["null_count_mismatches"] == 0
        and report["duplicate_count_mismatches"] == 0
        and report["total_diff_rows"] == 0
        and report["views_match"]
        and report["macros_match"]
    )
    return report


def main():
    p = argparse.ArgumentParser(description="Exact resumable DuckDB store reproducibility verifier (P1-01)")
    p.add_argument("store_a")
    p.add_argument("store_b")
    p.add_argument("--out", required=True)
    p.add_argument("--state-dir")
    p.add_argument("--l2-a")
    p.add_argument("--l2-b")
    p.add_argument("--memory-limit", default="2GB")
    p.add_argument("--threads", type=int, default=2)
    args = p.parse_args()

    res = verify_stores(args.store_a, args.store_b, state_dir=args.state_dir, mem_limit=args.memory_limit,
                        threads=args.threads, l2_a=args.l2_a, l2_b=args.l2_b)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=2, ensure_ascii=False)
    print(json.dumps({
        "passed": res["passed"],
        "base_tables": res["base_tables_a"],
        "schema_mismatches": res["schema_mismatches"],
        "null_count_mismatches": res["null_count_mismatches"],
        "duplicate_count_mismatches": res["duplicate_count_mismatches"],
        "total_diff_rows": res["total_diff_rows"],
        "views_match": res["views_match"],
        "views_match_raw": res["views_match_raw"],
        "macros_match": res["macros_match"],
    }, ensure_ascii=False))
    return 0 if res["passed"] else 3


if __name__ == "__main__":
    sys.exit(main())
