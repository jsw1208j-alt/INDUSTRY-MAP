"""HEF-D01 최종 표본 누수 검증 (G5A-FINAL-001 의무 7 → G5A-REAUDIT-FIX-001 의무 6 으로 재정의). DART 호출 없음, 읽기 전용.

두 표본을 따로 검사한다.
  PIT 표본  strict_listed_value_asof(t)     시점 t 에 알 수 있던 정보만으로 만든 표본. 누수 = t 에 알 수 없던 정보가 들어갔거나, t 에 알 수 있던 격리가 빠짐.
  QC  표본  qc_strict_listed_value_asof(t)  PIT 표본에 사후 원장(회계·범위·단위·크기·식별 미확정)을 더한 표본. 연구 표본 정리용. 누수 = 원장 대상이 남음.
항목마다 정의·대상·건수 0 의 뜻을 DEFINITIONS 에 적는다. 결과가 0이어야 하는 키는 leak_ 로 시작하고 하나라도 0이 아니면 종료 코드 3.
추가 항목(REAUDIT-FIX-001)
  leak_sample_selection_diff   t 이후 공시를 모두 뺀 저장소(격리 이력도 다시 계산)에서 만든 t 시점 표본과 전체 저장소의 t 시점 표본의 차이(대칭차 행 수). 표본 선택이 미래에 의존하면 0이 아니다.
  leak_source_currency_inherited  표본의 값이 원천(fshist.cur)에서 확인되지 않은 통화(이어받은·추정·미확인)에 의존하는 행 수, 그리고 저장소 전체 pit_eligible 값 중 같은 조건 행 수.
양성 대조(positive controls): 항목마다 위반을 일부러 넣은 표본에 같은 검사 SQL 을 돌려 건수가 0보다 크게 나오는지 확인한다. 못 잡는 항목이 있으면 '0 건'이 증거가 못 되므로 실패(종료 코드 3).
사용: final_sample_leak_check.py STORE OUT_JSON [ASOF ...]
"""
import json
import os
import sys

import duckdb

import pit_flags

DEFAULT_ASOF = ["2017-06-30", "2020-12-31", "2023-12-31", "2026-12-07"]
MACROS = ("value_asof", "entity_class_asof", "strict_value_asof", "listed_asof", "strict_listed_value_asof")
SAME_KEY = """f.corp_key=s.corp_key AND f.period_end=s.period_end AND f.scope=s.scope AND f.item_std=s.item_std AND f.value_kind=s.value_kind
  AND f.currency IS NOT DISTINCT FROM s.currency AND f.unit IS NOT DISTINCT FROM s.unit AND f.available_at=s.available_at AND list_contains(s.rcepts, f.rcept_no)"""
ACTIVE = "f.flagged_from < '{t}' AND (f.flagged_until IS NULL OR f.flagged_until >= '{t}')"

# (키, 표본, 정의, SQL). SQL 의 {S} 는 검사 대상 표본 테이블, {t} 는 시점. 반환값이 0 이어야 한다.
PIT_ITEMS = [
    ("leak_future_available_at", "표본 값의 공시 가능 시점(available_at)이 t 이후(같은 날 포함)인 행", "SELECT count(*) FROM {S} s WHERE s.available_at >= '{t}'"),
    ("leak_future_rcept_date", "표본 값을 만든 접수번호의 접수일(앞 8자리)이 t 이후인 행", "SELECT count(*) FROM {S} s, unnest(s.rcepts) AS x(rc) WHERE substr(rc,1,8) >= replace('{t}','-','')"),
    ("leak_status_not_ok", "상태가 OK 가 아니거나(충돌·정정 미복원 차단) 값이 비어 있는 행", "SELECT count(*) FROM {S} s WHERE s.status <> 'OK' OR s.value IS NULL"),
    ("leak_u_grade", "판 근거 불확실(U) 등급이 들어 있는 행", "SELECT count(*) FROM {S} s, unnest(s.grades) AS x(g) WHERE g = 'U'"),
    ("leak_not_pit_eligible", "값을 만든 판이 저장소에서 pit_eligible=false 인 행", f"SELECT count(*) FROM {{S}} s JOIN fact_version f ON {SAME_KEY} WHERE NOT f.pit_eligible"),
    ("leak_source_currency_inherited", "값을 만든 판의 통화가 원천(currency_basis=fshist.cur)이 아니거나 통화가 비어 있거나 통화 관련 제한(CURRENCY_*)이 걸린 행",
     f"SELECT count(*) FROM {{S}} s JOIN fact_version f ON {SAME_KEY} WHERE f.currency IS NULL OR f.currency_basis IS DISTINCT FROM 'fshist.cur' OR f.use_restriction LIKE 'CURRENCY%'"),
    ("leak_pit_flag_active", "t 시점에 이미 알 수 있던 시점별 격리(pit_flag_history: 회계 불일치·단위 오류·크기 이상·범위 혼합)가 걸려 있는 키가 남은 행",
     "SELECT count(*) FROM {S} s JOIN pit_flag_history f ON f.corp_key=s.corp_key AND f.period_end=s.period_end AND (f.scope='*' OR f.scope=s.scope) AND (f.currency='*' OR f.currency=s.currency) AND " + ACTIVE),
    ("leak_holding_revenue_known_asof", "t 에 이미 지주사로 알려진(holding_known_from < t) 기업의 매출 행", "SELECT count(*) FROM {S} s JOIN entity e ON e.corp_code=s.corp_key WHERE s.item_std='ifrs-full_Revenue' AND e.holding_known_from IS NOT NULL AND e.holding_known_from < '{t}'"),
    ("leak_not_listed_asof", "t 시점 KRX 상장 목록에 없는 종목의 행", "SELECT count(*) FROM {S} s WHERE s.stock_code NOT IN (SELECT stock_code FROM listed_asof('{t}'))"),
]
QC_ITEMS = [
    ("leak_qc_accounting", "사후 회계 불일치 원장(범위·기간·통화 일치) 대상이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_accounting a ON a.stock_code=s.stock_code AND a.scope=s.scope AND a.period_end=s.period_end AND a.currency=s.currency"),
    ("leak_qc_scope_mixed", "사후 범위 혼합 원장 대상 기간이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_scope_mixed m ON m.stock_code=s.stock_code AND m.period_end=s.period_end"),
    ("leak_qc_unit_scan", "사후 단위 오류 원장(범위·통화 일치) 대상이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_unit_scan u ON u.stock_code=s.stock_code AND u.period_end=s.period_end AND u.scope=s.scope AND u.currency=s.currency"),
    ("leak_qc_magnitude_report", "크기 이상 보고서 원장 대상이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_magnitude_report g ON g.stock_code=s.stock_code AND g.period_end=s.period_end"),
    ("leak_qc_identity_open", "법인 동일성 미확정(IDENTITY_OPEN) 종목이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s WHERE s.stock_code IN (SELECT stock_code FROM q_identity_open)"),
]
DEFINITIONS = {k: d for k, d, _ in PIT_ITEMS + QC_ITEMS}
DEFINITIONS["leak_sample_selection_diff"] = "t 이후 공시를 뺀 저장소(격리 이력 재계산)에서 만든 t 시점 표본과 전체 저장소 표본의 대칭차 행 수"
DEFINITIONS["leak_currency_basis_global"] = "저장소 전체에서 pit_eligible 인데 통화 근거가 원천(fshist.cur)이 아니거나 통화가 비어 있는 값 행 수"
COLS = ("corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at, value, status, grades, rcepts, sources, latest_filed, stock_code")


def count(con, sql, S, t):
    return con.execute(sql.format(S=S, t=t)).fetchone()[0]


def make_sample(con, name, macro, t):
    con.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS SELECT v.*, en.stock_code FROM {macro}('{t}') v JOIN entity en ON en.corp_code=v.corp_key")


def sample_keys(con, macro, t):
    return sorted(tuple(r) for r in con.execute(
        f"SELECT corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at, value, status FROM {macro}('{t}')").fetchall())


def selection_diff(a, b):
    """두 표본(키 목록)의 대칭차 행 수."""
    sa, sb = set(a), set(b)
    return len(sa ^ sb)


def truncated_keys(store, t, tmp_dir=None):
    """t 이후 공시를 모두 뺀 저장소를 메모리에 다시 만들어 t 시점 PIT 표본 키를 돌려준다. 격리 이력도 잘린 데이터로 다시 계산한다."""
    full = duckdb.connect(store, read_only=True)
    defs = {n: full.execute("SELECT macro_definition FROM duckdb_functions() WHERE function_name=? AND function_type='table_macro'", [n]).fetchone()[0] for n in MACROS}
    full.close()
    tc = duckdb.connect()
    tc.execute("SET memory_limit='3GB'")
    tc.execute("SET threads=2")
    tc.execute(f"ATTACH '{store}' AS src_store (READ_ONLY)")
    for tb in ("entity", "krx_listing", "krx_identity"):
        tc.execute(f"CREATE TABLE {tb} AS SELECT * FROM src_store.{tb}")
    tc.execute(f"CREATE TABLE fact_version AS SELECT * FROM src_store.fact_version WHERE available_at IS NULL OR available_at < '{t}'")
    tc.execute(f"CREATE TABLE filing AS SELECT * FROM src_store.filing WHERE filed_date < '{t}'")
    tc.execute("DETACH src_store")
    pit_flags.build(tc)
    for n in MACROS:
        params = "t"
        tc.execute(f"CREATE MACRO {n}({params}) AS TABLE {defs[n]}")
    keys = sample_keys(tc, "strict_listed_value_asof", t)
    tc.close()
    return keys


# ---- 양성 대조: 위반을 일부러 넣은 표본에서 같은 검사가 0 이상을 내는지 ----
def _base_row(con, t):
    r = con.execute(f"SELECT {COLS} FROM s LIMIT 1").fetchone()
    return dict(zip([c.strip() for c in COLS.split(",")], r)) if r else None


def _insert_ctrl(con, row):
    con.execute(f"CREATE OR REPLACE TEMP TABLE s_ctrl AS SELECT {COLS} FROM s LIMIT 0")
    cols = [c.strip() for c in COLS.split(",")]
    con.execute(f"INSERT INTO s_ctrl VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])


def _from_fv(con, where):
    r = con.execute(f"""SELECT f.corp_key, f.period_end, f.scope, f.item_std, f.value_kind, f.currency, f.unit, f.available_at, f.value, 'OK',
                               [f.grade], [f.rcept_no], [f.source], NULL, e.stock_code
                        FROM fact_version f JOIN entity e ON e.corp_code=f.corp_key WHERE {where} LIMIT 1""").fetchone()
    return dict(zip([c.strip() for c in COLS.split(",")], r)) if r else None


def positive_controls(con, t):
    """항목별로 (감지 건수 또는 'SKIPPED:사유'). 감지 건수가 0 이면 그 항목의 0 건 결과는 증거가 아니다."""
    out = {}
    make_sample(con, "s", "strict_listed_value_asof", t)
    base = _base_row(con, t)
    if base is None:
        return {k: "SKIPPED:표본 비어 있음" for k, _, _ in PIT_ITEMS + QC_ITEMS}

    def run(key, sql, row, tt=t):
        if row is None:
            out[key] = "SKIPPED:대조에 쓸 원천 행 없음"
            return
        _insert_ctrl(con, row)
        out[key] = count(con, sql, "s_ctrl", tt)

    nxt = lambda d: con.execute(f"SELECT (DATE '{d}' + 1)::VARCHAR").fetchone()[0]
    sqls = {k: s for k, _, s in PIT_ITEMS + QC_ITEMS}
    run("leak_future_available_at", sqls["leak_future_available_at"], {**base, "available_at": t})
    run("leak_future_rcept_date", sqls["leak_future_rcept_date"], {**base, "rcepts": [t.replace("-", "") + "000001"]})
    run("leak_status_not_ok", sqls["leak_status_not_ok"], {**base, "status": "BLOCKED_AMENDMENT_NOT_RESTORED", "value": None})
    run("leak_u_grade", sqls["leak_u_grade"], {**base, "grades": ["U"]})
    run("leak_not_pit_eligible", sqls["leak_not_pit_eligible"], _from_fv(con, "NOT f.pit_eligible AND f.available_at IS NOT NULL AND f.rcept_no IS NOT NULL AND f.value IS NOT NULL"))
    run("leak_source_currency_inherited", sqls["leak_source_currency_inherited"], _from_fv(con, "f.currency_basis IS DISTINCT FROM 'fshist.cur' AND f.available_at IS NOT NULL AND f.rcept_no IS NOT NULL"))
    fl = con.execute("SELECT corp_key, period_end, scope, currency, flagged_from FROM pit_flag_history LIMIT 1").fetchone()
    if fl:
        tt = nxt(fl[4])
        run("leak_pit_flag_active", sqls["leak_pit_flag_active"],
            {**base, "corp_key": fl[0], "period_end": fl[1], "scope": base["scope"] if fl[2] == "*" else fl[2], "currency": base["currency"] if fl[3] == "*" else fl[3]}, tt)
    else:
        out["leak_pit_flag_active"] = "SKIPPED:pit_flag_history 비어 있음"
    hd = con.execute("SELECT corp_code, stock_code, holding_known_from FROM entity WHERE holding_known_from IS NOT NULL LIMIT 1").fetchone()
    if hd:
        run("leak_holding_revenue_known_asof", sqls["leak_holding_revenue_known_asof"], {**base, "corp_key": hd[0], "stock_code": hd[1], "item_std": "ifrs-full_Revenue"}, nxt(hd[2]))
    else:
        out["leak_holding_revenue_known_asof"] = "SKIPPED:지주사 없음"
    run("leak_not_listed_asof", sqls["leak_not_listed_asof"], {**base, "stock_code": "999999"})
    for key, tb, cols in (("leak_qc_accounting", "q_accounting", "stock_code, scope, period_end, currency"), ("leak_qc_scope_mixed", "q_scope_mixed", "stock_code, period_end"),
                          ("leak_qc_unit_scan", "q_unit_scan", "stock_code, scope, currency, period_end"), ("leak_qc_magnitude_report", "q_magnitude_report", "stock_code, period_end"),
                          ("leak_qc_identity_open", "q_identity_open", "stock_code")):
        r = con.execute(f"SELECT {cols} FROM {tb} LIMIT 1").fetchone()
        if not r:
            out[key] = "SKIPPED:원장 비어 있음"
            continue
        run(key, sqls[key], {**base, **dict(zip([c.strip() for c in cols.split(",")], r))})
    return out


def run_check(store, asofs, ctl_t=None):
    con = duckdb.connect(store, read_only=True)
    con.execute("SET memory_limit='3GB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    res = {"definitions": DEFINITIONS, "asof": {}, "global": {}, "positive_controls": {}}
    res["global"]["leak_currency_basis_global"] = con.execute(
        "SELECT count(*) FROM fact_version WHERE pit_eligible AND (currency IS NULL OR currency_basis IS DISTINCT FROM 'fshist.cur')").fetchone()[0]
    bad = res["global"]["leak_currency_basis_global"]
    for t in asofs:
        make_sample(con, "s", "strict_listed_value_asof", t)
        make_sample(con, "sq", "qc_strict_listed_value_asof", t)
        r = {"pit_rows": count(con, "SELECT count(*) FROM {S}", "s", t), "qc_rows": count(con, "SELECT count(*) FROM {S}", "sq", t)}
        r["info_future_informed_exclusions"] = r["pit_rows"] - r["qc_rows"]
        for k, _, sql in PIT_ITEMS:
            r[k] = count(con, sql, "s", t)
        for k, _, sql in QC_ITEMS:
            r[k] = count(con, sql, "sq", t)
        r["leak_sample_selection_diff"] = selection_diff(sample_keys(con, "strict_listed_value_asof", t), truncated_keys(store, t))
        bad += sum(v for k, v in r.items() if k.startswith("leak_"))
        res["asof"][t] = r
    ctl_t = ctl_t or (asofs[-2] if len(asofs) > 1 else asofs[-1])
    res["positive_controls"] = positive_controls(con, ctl_t)
    res["positive_controls_asof"] = ctl_t
    full_keys = sample_keys(con, "strict_listed_value_asof", ctl_t)
    res["positive_controls"]["leak_sample_selection_diff"] = selection_diff(full_keys, full_keys + [("X",) * 10])
    res["controls_undetected"] = sorted(k for k, v in res["positive_controls"].items() if v == 0)
    res["controls_skipped"] = sorted(k for k, v in res["positive_controls"].items() if isinstance(v, str))
    res["total_leaks"] = bad
    con.close()
    return res


def main():
    store, out = sys.argv[1:3]
    res = run_check(store, sys.argv[3:] or DEFAULT_ASOF)
    json.dump(res, open(out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in res.items() if k != "definitions"}, indent=1, ensure_ascii=False))
    sys.exit(0 if res["total_leaks"] == 0 and not res["controls_undetected"] else 3)


if __name__ == "__main__":
    main()
